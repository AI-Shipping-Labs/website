"""About page Team section driven by the top-level ``team/`` files (#2177)."""

import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from api.tests.test_openapi import _dockerignore_excludes
from content.services.team import (
    is_safe_photo_path,
    load_team,
    name_initials,
    parse_team_file,
    resolve_photo_url,
    team_entry_files,
)

REPO_ROOT = Path(settings.BASE_DIR)
TEAM_DIR = REPO_ROOT / 'team'
MANIFEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}
VOID_TAGS = {'img', 'br', 'hr', 'input', 'meta', 'link', 'source'}

ALEXEY_BIO_OPENINGS = (
    'Software engineer and machine learning practitioner with 15+ years',
    "I'm the founder of DataTalks.Club, a free community that connects tens of thousands",
    "At AI Shipping Labs, I'm building the kind of environment that would have accelerated",
)


class _TeamSectionParser(HTMLParser):
    """Collect every element (tag, attrs, text) inside ``<div id="team">``."""

    def __init__(self):
        super().__init__()
        self.elements = []
        self._open = []
        self._div_depth = 0

    def handle_starttag(self, tag, attrs):
        self._record(tag, dict(attrs), push=tag not in VOID_TAGS)

    def handle_startendtag(self, tag, attrs):
        self._record(tag, dict(attrs), push=False)

    def _record(self, tag, attrs, *, push):
        if self._div_depth == 0:
            if tag != 'div' or attrs.get('id') != 'team':
                return
        if tag == 'div' and push:
            self._div_depth += 1
        element = {'tag': tag, 'attrs': attrs, 'text': ''}
        self.elements.append(element)
        if push:
            self._open.append(element)

    def handle_endtag(self, tag):
        if self._div_depth == 0:
            return
        while self._open:
            element = self._open.pop()
            if element['tag'] == tag:
                break
        if tag == 'div':
            self._div_depth -= 1

    def handle_data(self, data):
        for element in self._open:
            element['text'] += data


def _team_section(response):
    parser = _TeamSectionParser()
    parser.feed(response.content.decode())
    for element in parser.elements:
        element['text'] = ' '.join(element['text'].split())
    return parser.elements


def _by_tag(elements, tag):
    found = []
    for element in elements:
        if element['tag'] == tag:
            found.append(element)
    return found


def _with_attr(elements, name, value):
    found = []
    for element in elements:
        if element['attrs'].get(name) == value:
            found.append(element)
    return found


def _get_about(client):
    """GET ``/about`` around the anonymous page cache.

    ``about`` is wrapped in ``cache_anonymous_page``; clearing before and
    after keeps each request reading the current ``team/`` files and keeps a
    temporary team from leaking into another test's cached page.
    """
    cache.clear()
    response = client.get('/about')
    cache.clear()
    return response


def _write(directory, name, text):
    (Path(directory) / name).write_text(text, encoding='utf-8')


def _entry(name, order=1, body='', extra=''):
    return (
        f'---\nname: {name}\nrole: Helper\n'
        f'order: {order}\n{extra}---\n\n{body}\n'
    )


class RealTeamFilesTest(SimpleTestCase):
    """Every committed ``team/*.md`` file is a valid entry (runs in CI)."""

    def test_every_real_team_file_is_valid(self):
        files = team_entry_files(TEAM_DIR)
        self.assertTrue(files, 'team/ has no entry files')
        seen = {}
        for path in files:
            with self.subTest(file=path.name):
                entry = parse_team_file(path)
                self.assertNotIn(
                    entry.order, seen,
                    f'{path.name} duplicates order {entry.order} of '
                    f'{seen.get(entry.order)}',
                )
                seen[entry.order] = path.name

    def test_readme_is_not_a_team_entry(self):
        self.assertTrue((TEAM_DIR / 'README.md').is_file())
        names = [path.name for path in team_entry_files(TEAM_DIR)]
        self.assertNotIn('README.md', names)

    def test_team_directory_ships_in_the_docker_image(self):
        lines = (REPO_ROOT / '.dockerignore').read_text(encoding='utf-8').splitlines()
        patterns = []
        for line in lines:
            if line.strip() and not line.strip().startswith('#'):
                patterns.append(line.strip())
        for target in ('team', 'team/README.md', 'team/vancesca-dinh.md'):
            with self.subTest(target=target):
                self.assertFalse(_dockerignore_excludes(patterns, target))


class TeamLoaderRulesTest(SimpleTestCase):
    def test_initials_use_first_and_last_word(self):
        self.assertEqual(name_initials('Vancesca Dinh'), 'VD')
        self.assertEqual(name_initials('Mary Ann de Vries'), 'MV')
        self.assertEqual(name_initials('Plato'), 'P')

    def test_photo_path_must_stay_under_static_root(self):
        self.assertTrue(is_safe_photo_path('team/vancesca-dinh.jpg'))
        self.assertFalse(is_safe_photo_path('/etc/passwd'))
        self.assertFalse(is_safe_photo_path('../secrets.jpg'))
        self.assertFalse(is_safe_photo_path('team/../../x.jpg'))

    def test_unsafe_linkedin_and_photo_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            _write(directory, 'js.md', _entry('Js Link', extra='linkedin: javascript:alert(1)\n'))
            _write(directory, 'up.md', _entry('Up Path', order=2, extra='photo: ../x.png\n'))
            with self.assertLogs('content.services.team', 'WARNING'):
                team = load_team(Path(directory))
        self.assertEqual(team, [])

    def test_originals_subdirectory_is_not_read(self):
        with tempfile.TemporaryDirectory() as directory:
            _write(directory, 'top.md', _entry('Top Level'))
            (Path(directory) / 'originals').mkdir()
            _write(Path(directory) / 'originals', 'nested.md', _entry('Nested Person', order=2))
            team = load_team(Path(directory))
        self.assertEqual([member.name for member in team], ['Top Level'])

    def test_missing_directory_yields_empty_team(self):
        self.assertEqual(load_team(TEAM_DIR / 'does-not-exist'), [])

    def test_sort_by_order_then_name(self):
        with tempfile.TemporaryDirectory() as directory:
            _write(directory, 'c.md', _entry('Carol Zed', order=1))
            _write(directory, 'b.md', _entry('Bob Young', order=1))
            _write(directory, 'a.md', _entry('Alice Xu', order=2))
            team = load_team(Path(directory))
        self.assertEqual(
            [member.name for member in team],
            ['Bob Young', 'Carol Zed', 'Alice Xu'],
        )

    def test_bio_html_is_sanitized(self):
        with tempfile.TemporaryDirectory() as directory:
            body = 'Hello <script>alert(1)</script> world'
            _write(directory, 'x.md', _entry('Xavier Script', body=body))
            team = load_team(Path(directory))
        self.assertNotIn('<script', team[0].bio_html)
        self.assertIn('Hello', team[0].bio_html)


@override_settings(DEBUG=False, STORAGES=MANIFEST_STORAGES)
class PhotoResolutionUnderManifestStorageTest(SimpleTestCase):
    """``{% static %}`` raises for manifest misses; the resolver must not."""

    def test_nonexistent_photo_returns_none_without_raising(self):
        self.assertIsNone(resolve_photo_url('team/does-not-exist.jpg'))

    def test_file_missing_from_manifest_returns_none_without_raising(self):
        with tempfile.TemporaryDirectory() as static_dir, tempfile.TemporaryDirectory() as root:
            (Path(static_dir) / 'team').mkdir()
            (Path(static_dir) / 'team' / 'ghost.jpg').write_bytes(b'jpg')
            with override_settings(STATICFILES_DIRS=[static_dir], STATIC_ROOT=root):
                with self.assertLogs('content.services.team', 'WARNING'):
                    self.assertIsNone(resolve_photo_url('team/ghost.jpg'))


class AboutTeamSectionTest(TestCase):
    """The real ``team/`` files rendered on ``/about``."""

    def setUp(self):
        self.response = _get_about(self.client)
        self.section = _team_section(self.response)

    def _cards(self):
        """Elements of each card keyed by its ``h3`` name, in page order."""
        cards = []
        for element in self.section:
            if element['attrs'].get('data-testid') == 'team-member-card':
                cards.append([])
            if cards:
                cards[-1].append(element)
        named = {}
        for elements in cards:
            named[_by_tag(elements, 'h3')[0]['text']] = elements
        return named

    def test_heading_is_team_and_anchor_is_kept(self):
        wrapper = self.section[0]
        self.assertEqual(wrapper['attrs']['id'], 'team')
        self.assertIn('scroll-mt-24', wrapper['attrs']['class'].split())
        self.assertEqual([h2['text'] for h2 in _by_tag(self.section, 'h2')], ['Team'])
        self.assertNotContains(self.response, 'Founders')

    def test_three_team_cards_in_order_with_roles(self):
        names = [h3['text'] for h3 in _by_tag(self.section, 'h3')]
        self.assertEqual(names, ['Alexey Grigorev', 'Vancesca Dinh', 'Valeriia Kuka'])
        roles = []
        for element in _with_attr(self.section, 'data-testid', 'team-member-role'):
            roles.append(element['text'])
        self.assertEqual(
            roles,
            ['Co-founder', 'Teaching Assistant & Community Lead', 'Co-founder'],
        )
        self.assertEqual(_with_attr(self.section, 'data-testid', 'team-cofounder-credit'), [])

    def test_every_card_shows_its_photo(self):
        images = {}
        for image in _by_tag(self.section, 'img'):
            images[image['attrs']['alt']] = image['attrs']['src']
        self.assertEqual(list(images), ['Alexey Grigorev', 'Vancesca Dinh', 'Valeriia Kuka'])
        self.assertTrue(images['Alexey Grigorev'].endswith('alexey.png'))
        self.assertTrue(images['Vancesca Dinh'].endswith('team/vancesca-dinh.jpg'))
        self.assertTrue(images['Valeriia Kuka'].endswith('valeriia.png'))
        self.assertEqual(_with_attr(self.section, 'data-testid', 'team-member-initials'), [])

    def test_alexey_bio_is_rendered(self):
        card = self._cards()['Alexey Grigorev']
        paragraphs = [p['text'] for p in _by_tag(card, 'p')][1:]
        speaker_url = 'https://alexeygrigorev.com/speaker/'
        self.assertEqual(
            paragraphs[0],
            'Founder of DataTalks.Club. I teach AI engineering (AI agents, coding agents, '
            'evals, guardrails) and run DataTalksClub Consulting, a small AI consulting '
            f'practice for companies. Speaker profile: {speaker_url}',
        )
        self.assertEqual(
            [link['text'] for link in _with_attr(card, 'href', speaker_url)], [speaker_url],
        )
        for opening in ALEXEY_BIO_OPENINGS:
            with self.subTest(opening=opening):
                matches = []
                for text in paragraphs:
                    if text.startswith(opening):
                        matches.append(text)
                self.assertEqual(len(matches), 1)

    def test_vancesca_bio_is_rendered(self):
        bio = ' '.join(p['text'] for p in _by_tag(self._cards()['Vancesca Dinh'], 'p'))
        for phrase in ('statistics and data science from KU Leuven', 'no one builds alone', 'run live sessions'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, bio)

    def test_only_valeriia_is_marked_no_longer_active(self):
        cards = self._cards()
        valeriia = _with_attr(cards['Valeriia Kuka'], 'data-testid', 'team-member-status')
        self.assertEqual([badge['text'] for badge in valeriia], ['No longer active'])
        for name in ('Alexey Grigorev', 'Vancesca Dinh'):
            with self.subTest(name=name):
                self.assertEqual(_with_attr(cards[name], 'data-testid', 'team-member-status'), [])
        self.assertNotContains(self.response, 'currently inactive')
        bio = ' '.join(p['text'] for p in _by_tag(cards['Valeriia Kuka'], 'p'))
        self.assertIn('I worked alongside Alexey', bio)

    def test_linkedin_links_are_safe_and_only_for_entries_with_linkedin(self):
        links = _by_tag(_with_attr(self.section, 'aria-label', 'LinkedIn'), 'a')
        self.assertEqual(
            [link['attrs']['href'] for link in links],
            ['https://linkedin.com/in/agrigorev', 'https://linkedin.com/in/valeriia-kuka'],
        )
        for link in links:
            with self.subTest(href=link['attrs']['href']):
                self.assertEqual(link['attrs']['target'], '_blank')
                self.assertEqual(link['attrs']['rel'], 'noopener noreferrer')
        self.assertEqual(len(_by_tag(self.section, 'svg')), len(links))


class AboutTeamFromTemporaryDirectoryTest(TestCase):
    """View behavior against a temporary ``team/`` directory."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)
        patcher = mock.patch('content.services.team.team_directory', return_value=self.directory)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_malformed_files_are_skipped_and_named_in_warnings(self):
        _write(self.directory, 'good.md', _entry('Good Person', body='Valid bio.'))
        _write(self.directory, 'bad-yaml.md', '---\nname: [unclosed\n---\nBody\n')
        _write(self.directory, 'no-name.md', '---\nrole: Helper\norder: 2\n---\n')
        _write(self.directory, 'bad-status.md', _entry('Bad Status', order=3, extra='status: [a, b]\n'))
        _write(self.directory, 'bad-order.md', _entry('Bad Order', order='first'))
        with self.assertLogs('content.services.team', 'WARNING') as logs:
            response = _get_about(self.client)
        self.assertContains(response, 'Valid bio.')
        joined = '\n'.join(logs.output)
        for name in ('bad-yaml.md', 'no-name.md', 'bad-status.md', 'bad-order.md'):
            with self.subTest(file=name):
                self.assertIn(name, joined)
        names = [h3['text'] for h3 in _by_tag(_team_section(response), 'h3')]
        self.assertEqual(names, ['Good Person'])

    def test_missing_photo_shows_initials_placeholder(self):
        _write(self.directory, 'no-photo.md', _entry('Nora Photoless'))
        _write(self.directory, 'ghost.md', _entry('Gus Ghost', order=2, extra='photo: team/ghost.jpg\n'))
        section = _team_section(_get_about(self.client))
        self.assertEqual(_by_tag(section, 'img'), [])
        placeholders = _with_attr(section, 'data-testid', 'team-member-initials')
        self.assertEqual(
            [(p['attrs']['aria-label'], p['text']) for p in placeholders],
            [('Nora Photoless', 'NP'), ('Gus Ghost', 'GG')],
        )

    def test_status_label_comes_from_the_file(self):
        _write(self.directory, 'plain.md', _entry('Plain Person'))
        _write(self.directory, 'away.md', _entry('Away Person', order=2, extra='status: On sabbatical\n'))
        section = _team_section(_get_about(self.client))
        badges = _with_attr(section, 'data-testid', 'team-member-status')
        self.assertEqual([badge['text'] for badge in badges], ['On sabbatical'])
        self.assertNotIn('No longer active', ' '.join(e['text'] for e in section))

    def test_editing_a_bio_changes_the_rendered_bio(self):
        _write(self.directory, 'person.md', _entry('Edit Person', body='First version of the bio.'))
        first = _get_about(self.client)
        self.assertContains(first, 'First version of the bio.')
        _write(self.directory, 'person.md', _entry('Edit Person', body='Second version of the bio.'))
        second = _get_about(self.client)
        self.assertContains(second, 'Second version of the bio.')
        self.assertNotContains(second, 'First version of the bio.')

    def test_no_valid_entries_shows_coming_soon(self):
        _write(self.directory, 'broken.md', '---\nname: Nobody\n---\n')
        with self.assertLogs('content.services.team', 'WARNING'):
            response = _get_about(self.client)
        section = _team_section(response)
        self.assertEqual(_by_tag(section, 'h3'), [])
        empty = _with_attr(section, 'data-testid', 'team-empty-state')
        self.assertEqual(len(empty), 1)
        self.assertIn('Team details are coming soon.', empty[0]['text'])
        self.assertContains(response, 'Why AI Shipping Labs?')
