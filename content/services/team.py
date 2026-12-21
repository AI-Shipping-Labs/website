"""Load the About page team from one markdown file per person.

Each ``team/<slug>.md`` file in the repository root holds YAML frontmatter
(``name``, ``role``, ``section``, ``order``, optional ``photo``,
``linkedin``, ``credit``) and a markdown bio body. ``team/README.md`` is the
editing guide, not an entry. The files are edited directly in git; they are
not part of content sync. See ``team/README.md``.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import frontmatter
import yaml
from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage

from content.utils.markdown import render_markdown, sanitize_html

logger = logging.getLogger(__name__)

TEAM_SECTION = 'team'
COFOUNDER_SECTION = 'cofounder'
VALID_SECTIONS = (TEAM_SECTION, COFOUNDER_SECTION)
REQUIRED_TEXT_FIELDS = ('name', 'role')
README_FILENAME = 'README.md'


class TeamEntryError(ValueError):
    """A team file cannot be parsed or fails validation."""


@dataclass(frozen=True)
class TeamEntry:
    slug: str
    name: str
    role: str
    section: str
    order: int
    bio_html: str = ''
    photo_url: str | None = None
    linkedin: str = ''
    credit: str = ''

    @property
    def initials(self):
        return name_initials(self.name)


@dataclass
class Team:
    members: list = field(default_factory=list)
    cofounders: list = field(default_factory=list)


def team_directory():
    return Path(settings.BASE_DIR) / 'team'


def team_entry_files(directory):
    """Every ``*.md`` entry file in ``directory`` except the README."""
    if not directory.is_dir():
        return []
    entries = []
    for path in sorted(directory.glob('*.md')):
        if path.name != README_FILENAME:
            entries.append(path)
    return entries


def name_initials(name):
    """First letter of the first and last word: ``Vancesca Dinh`` -> ``VD``."""
    words = name.split()
    if not words:
        return ''
    if len(words) == 1:
        return words[0][0].upper()
    return (words[0][0] + words[-1][0]).upper()


def is_safe_photo_path(photo):
    """A static-root-relative path: not absolute and no ``..`` segment."""
    path = PurePosixPath(photo)
    if path.is_absolute() or photo.startswith('\\'):
        return False
    return '..' not in path.parts


def _static_file_exists(photo):
    if finders.find(photo):
        return True
    return staticfiles_storage.exists(photo)


def resolve_photo_url(photo):
    """Static URL for ``photo``, or ``None`` when it cannot be served.

    ``CompressedManifestStaticFilesStorage`` raises ``ValueError`` from
    ``url()`` for a file missing from the manifest, so existence is checked
    first and a manifest miss still degrades to the initials placeholder.
    """
    if not photo or not is_safe_photo_path(photo):
        return None
    if not _static_file_exists(photo):
        return None
    try:
        return staticfiles_storage.url(photo)
    except ValueError:
        logger.warning('Team photo %s is missing from the static manifest', photo)
        return None


def _read_metadata(path):
    try:
        post = frontmatter.load(path)
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError) as exc:
        raise TeamEntryError(f'cannot parse frontmatter: {exc}') from exc
    if not isinstance(post.metadata, dict):
        raise TeamEntryError('frontmatter is not a mapping')
    return post.metadata, post.content


def _validate_metadata(metadata):
    for key in REQUIRED_TEXT_FIELDS:
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            raise TeamEntryError(f'missing required field {key!r}')
    if metadata.get('section') not in VALID_SECTIONS:
        raise TeamEntryError(f'section must be one of {VALID_SECTIONS}')
    order = metadata.get('order')
    if isinstance(order, bool) or not isinstance(order, int):
        raise TeamEntryError('order must be an integer')
    linkedin = metadata.get('linkedin') or ''
    if linkedin and not str(linkedin).startswith('https://'):
        raise TeamEntryError('linkedin must start with https://')
    photo = metadata.get('photo') or ''
    if photo and not is_safe_photo_path(str(photo)):
        raise TeamEntryError('photo must be relative to the static root')


def render_bio(body):
    if not body.strip():
        return ''
    html = render_markdown(
        body,
        include_mermaid=False,
        include_event_widget=False,
        include_heading_ids=False,
    )
    return sanitize_html(html)


def parse_team_file(path):
    """Parse and validate one team file; raises :class:`TeamEntryError`."""
    metadata, body = _read_metadata(path)
    _validate_metadata(metadata)
    return TeamEntry(
        slug=path.stem,
        name=metadata['name'].strip(),
        role=metadata['role'].strip(),
        section=metadata['section'],
        order=metadata['order'],
        bio_html=render_bio(body),
        photo_url=resolve_photo_url(str(metadata.get('photo') or '')),
        linkedin=str(metadata.get('linkedin') or ''),
        credit=str(metadata.get('credit') or '').strip(),
    )


def _sort_key(entry):
    return (entry.order, entry.name)


def load_team(directory=None):
    """Return the valid entries split into active members and co-founders.

    A malformed file is skipped with a warning naming it, so one bad edit
    never takes down ``/about``. A missing directory yields an empty team.
    """
    if directory is None:
        directory = team_directory()
    team = Team()
    for path in team_entry_files(directory):
        try:
            entry = parse_team_file(path)
        except TeamEntryError as exc:
            logger.warning('Skipping team file %s: %s', path.name, exc)
            continue
        if entry.section == TEAM_SECTION:
            team.members.append(entry)
        else:
            team.cofounders.append(entry)
    team.members.sort(key=_sort_key)
    team.cofounders.sort(key=_sort_key)
    return team
