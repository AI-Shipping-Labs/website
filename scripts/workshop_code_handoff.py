#!/usr/bin/env python3
"""Commit verified workshop code to a review branch and record the review draft.

Run by the Hub workshop-preparation job after stage-2 drafts exist (intake
2bbe5d11, parent 1f596393 AC 13). The DataOps template step
``prepare-workshop-repo`` names the target: ``AI-Shipping-Labs/workshops``,
folder ``YYYY/YYYY-MM-DD-slug`` plus a root ``README.md`` index entry
(``templates/workshop-readme.md`` in that repo).

Order is fixed and deterministic:

1. Clone the code repository, start from the existing review branch
   ``workshop-review/<folder>`` or from ``origin/main``.
2. Copy the verified code folder in and add the index entry.
3. Run every verification check: the template rules below plus every ``run:``
   step of the repository's own CI workflows.
4. Only when all checks pass: commit and push the review branch (never
   ``main``, never ``--force``). A replay with the same content pushes nothing.
5. Report to ``POST /api/events/<slug>/workshop-draft``; the website creates or
   returns the unpublished linked workshop draft and, for a blocked hand-off,
   raises the staff alert.

Exit codes: 0 pushed (or already up to date), 2 blocked by a check, 1 error.
Nothing is published, merged to main or emailed here.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_REPO = 'git@github.com:AI-Shipping-Labs/workshops.git'
PUBLIC_TREE = 'https://github.com/AI-Shipping-Labs/workshops/tree/'
FOLDER_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*$')
PLACEHOLDER_RE = re.compile(r'<(?!/?(?:picture|source|img|a|br|details|summary|p|div|sub|sup|kbd)\b)[A-Za-z][^<>\n]*\s[^<>\n]*>')
FORBIDDEN_NAMES = {'.env', 'id_rsa', 'id_ed25519', '.git', '.venv', 'node_modules', '__pycache__', '.DS_Store'}
FORBIDDEN_SUFFIXES = ('.pem', '.key', '.p12', '.sqlite3', '.pyc')
MAX_FILE_BYTES = 5 * 1024 * 1024
SITE_RE = re.compile(r'https://aishippinglabs\.com/(?:events|workshops)/')


class Blocked(Exception):
    pass


def git(repo, *args, check=True):
    return subprocess.run(['git', '-C', str(repo), *args], check=check, capture_output=True, text=True)


def template_checks(code_dir: Path, folder: str):
    """The DataOps prepare-workshop-repo / workshop README template rules."""
    failures = []
    if not FOLDER_RE.match(folder):
        failures.append(f'folder {folder!r} is not YYYY-MM-DD-slug')
    else:
        try:
            dt.date(*map(int, FOLDER_RE.match(folder).groups()))
        except ValueError:
            failures.append(f'folder {folder!r} has an invalid date')
    readme = code_dir / 'README.md'
    if not readme.is_file():
        failures.append('README.md is missing from the code folder')
    else:
        text = readme.read_text(encoding='utf-8')
        if PLACEHOLDER_RE.search(text):
            failures.append(f'README.md keeps a template placeholder: {PLACEHOLDER_RE.search(text).group(0)}')
        if not SITE_RE.search(text):
            failures.append('README.md does not link the AI Shipping Labs event or workshop page')
    code_files = 0
    for path in code_dir.rglob('*'):
        rel = path.relative_to(code_dir)
        if any(part in FORBIDDEN_NAMES for part in rel.parts) or path.name.endswith(FORBIDDEN_SUFFIXES):
            failures.append(f'forbidden file in code folder: {rel}')
        elif path.is_file():
            code_files += 1
            if path.stat().st_size > MAX_FILE_BYTES:
                failures.append(f'file over 5 MiB: {rel}')
    if code_files < 2:
        failures.append('code folder has no code besides README.md')
    return failures


def ci_run_steps(repo: Path):
    """Every ``run:`` step of the repository's own CI workflows."""
    import yaml

    steps = []
    for workflow in sorted((repo / '.github' / 'workflows').glob('*.y*ml')):
        data = yaml.safe_load(workflow.read_text(encoding='utf-8')) or {}
        for job_name, job in (data.get('jobs') or {}).items():
            for step in job.get('steps') or []:
                if 'run' in step:
                    steps.append((f'{workflow.name}:{job_name}:{step.get("name") or step["run"].splitlines()[0]}', step['run']))
    return steps


def run_repo_checks(repo: Path):
    failures = []
    for name, script in ci_run_steps(repo):
        result = subprocess.run(['bash', '-eo', 'pipefail', '-c', script], cwd=repo, capture_output=True, text=True)
        if result.returncode != 0:
            tail = (result.stdout + result.stderr).strip().splitlines()[-3:]
            failures.append(f'{name} failed: {" | ".join(tail)}')
    return failures


def add_index_entry(repo: Path, year: str, folder: str, entry: str):
    readme = repo / 'README.md'
    text = readme.read_text(encoding='utf-8')
    if f'({year}/{folder})' in text:
        return False
    entry = entry.strip()
    if f'({year}/{folder})' not in entry:
        raise Blocked(f'index entry must link ({year}/{folder})')
    blocks = re.split(r'(?m)^(?=## \[)', text)
    head, entries = blocks[0], blocks[1:]
    position = len(entries)
    for index, block in enumerate(entries):
        match = re.search(r'\((\d{4})/(\d{4}-\d{2}-\d{2})', block)
        if match and match.group(2) > folder[:10]:
            position = index
            break
    entries.insert(position, entry)
    body = ''.join(block.rstrip('\n') + '\n\n' for block in entries)
    readme.write_text(head + body.rstrip('\n') + '\n', encoding='utf-8')
    return True


def prepare_branch(repo_url: str, work: Path, branch: str):
    repo = work / 'workshops'
    subprocess.run(['git', 'clone', '--quiet', repo_url, str(repo)], check=True, capture_output=True, text=True)
    remote = git(repo, 'ls-remote', '--heads', 'origin', branch).stdout.strip()
    if remote:
        git(repo, 'fetch', '--quiet', 'origin', f'refs/heads/{branch}:refs/remotes/origin/{branch}')
        git(repo, 'checkout', '--quiet', '-b', branch, f'origin/{branch}')
    else:
        git(repo, 'checkout', '--quiet', '-b', branch, 'origin/main')
    return repo, bool(remote)


def handoff(args):
    code_dir = Path(args.code_dir).resolve()
    folder = args.folder
    year = folder[:4]
    branch = f'workshop-review/{folder}'
    report = {'status': 'blocked', 'branch': branch, 'folder': f'{year}/{folder}', 'checks': [], 'commit': None}
    failures = template_checks(code_dir, folder) if code_dir.is_dir() else [f'code folder {code_dir} does not exist']
    work = Path(tempfile.mkdtemp(prefix='workshop-handoff-', dir=args.work_dir))
    try:
        repo, branch_exists = prepare_branch(args.repo_url, work, branch)
        on_main = git(repo, 'ls-tree', '--name-only', 'origin/main', f'{year}/{folder}').stdout.strip()
        if on_main:
            failures.append(f'{year}/{folder} already exists on main; refusing to overwrite published code')
        if not failures:
            target = repo / year / folder
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(code_dir, target)
            try:
                add_index_entry(repo, year, folder, Path(args.index_entry).read_text(encoding='utf-8'))
            except Blocked as exc:
                failures.append(str(exc))
        if not failures:
            git(repo, 'add', '-A')
            failures.extend(run_repo_checks(repo))
        report['checks'] = failures or ['template rules passed', *[name for name, _ in ci_run_steps(repo)]]
        if failures:
            report['detail'] = '; '.join(failures)
            return report
        git(repo, 'add', '-A')
        if git(repo, 'diff', '--cached', '--quiet', check=False).returncode == 0:
            report['status'] = 'pushed'
            report['commit'] = git(repo, 'rev-parse', 'HEAD').stdout.strip()
            report['note'] = 'review branch already holds this code; nothing pushed'
        else:
            message = (
                f'Add {folder} workshop code for review\n\n'
                f'Verified by the AISL recording preparation hand-off.\n'
                f'Event: {args.event_slug}\nDelivery: {args.delivery_id}\n'
            )
            git(repo, '-c', f'user.name={args.author_name}', '-c', f'user.email={args.author_email}',
                'commit', '--quiet', '-m', message)
            if not args.no_push:
                git(repo, 'push', '--quiet', 'origin', f'HEAD:refs/heads/{branch}')
            report['status'] = 'pushed'
            report['commit'] = git(repo, 'rev-parse', 'HEAD').stdout.strip()
            report['pushed'] = not args.no_push
        report['code_repo_url'] = f'{PUBLIC_TREE}{branch}/{year}/{folder}'
        report['branch_existed'] = branch_exists
        return _verified_report(report, args.no_push)
    finally:
        if not args.keep_work:
            shutil.rmtree(work, ignore_errors=True)


def _verified_report(report, no_push):
    if no_push:
        report['status'] = 'verified'
    return report


def report_to_website(args, report):
    body = {'delivery_id': args.delivery_id, 'code_handoff': {'status': report['status'], 'detail': report.get('detail', '')}}
    if args.draft_json:
        draft = json.loads(Path(args.draft_json).read_text(encoding='utf-8'))
        body.update({k: draft[k] for k in ('slug', 'title', 'description') if k in draft})
    if report['status'] == 'pushed':
        body['code_repo_url'] = report['code_repo_url']
        body['code_handoff']['commit'] = report['commit']
    command = [*shlex.split(args.api_cmd), 'raw', 'POST', f'/api/events/{args.event_slug}/workshop-draft',
               '--data', json.dumps(body), '--format', 'json']
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f'website draft API failed: {result.stderr.strip()[-500:]}')
    return json.loads(result.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--event-slug', required=True)
    parser.add_argument('--delivery-id', required=True)
    parser.add_argument('--code-dir', required=True, help='verified workshop code folder, README.md included')
    parser.add_argument('--folder', required=True, help='YYYY-MM-DD-slug')
    parser.add_argument('--index-entry', required=True, help='markdown file with the root README entry')
    parser.add_argument('--draft-json', help='optional {slug,title,description} for the website draft')
    parser.add_argument('--repo-url', default=DEFAULT_REPO)
    parser.add_argument('--api-cmd', default='asl', help='asl CLI command prefix; empty to skip the website call')
    parser.add_argument('--work-dir', default=None)
    parser.add_argument('--report-file')
    parser.add_argument('--author-name', default='AISL workshop hand-off')
    parser.add_argument('--author-email', default='dev@dtcdev.click')
    parser.add_argument('--no-push', action='store_true')
    parser.add_argument('--keep-work', action='store_true')
    args = parser.parse_args(argv)
    report = {'status': 'error'}
    try:
        report = handoff(args)
        if args.api_cmd and not args.no_push:
            report['website'] = report_to_website(args, report)
    except Exception as exc:  # noqa: BLE001 - reported as a hard error
        report['handoff_status'] = report.get('status')
        report['status'] = 'error'
        report['detail'] = f'{type(exc).__name__}: {exc}'
    output = json.dumps(report, indent=2, sort_keys=True)
    if args.report_file:
        Path(args.report_file).write_text(output + '\n', encoding='utf-8')
    print(output)
    return {'pushed': 0, 'verified': 0, 'blocked': 2}.get(report['status'], 1)


if __name__ == '__main__':
    sys.exit(main())
