"""Pick the Pygments lexer for a fenced code block.

A ``markdown`` fence often shows a whole file, YAML frontmatter included.
The stock Markdown lexer reads the last frontmatter line followed by the
closing ``---`` as a setext heading, so that line and the marker come out in
the heading colour while the rest of the frontmatter stays plain. The lexer
here hands a leading frontmatter block to the YAML lexer and only the rest
to the Markdown lexer. Markdown without leading frontmatter is tokenized
exactly as before.

Both render paths use ``get_lexer``: the codehilite extension (through
``install``) and the annotated-block renderer in ``code_annotations``.
"""

import re

from markdown.extensions import codehilite
from pygments.lexer import Lexer
from pygments.lexers import MarkdownLexer, TextLexer, YamlLexer
from pygments.lexers import get_lexer_by_name as pygments_get_lexer_by_name
from pygments.util import ClassNotFound

MARKDOWN_ALIASES = frozenset({'markdown', 'md'})

# A frontmatter block is the very first thing in the file: an opening ``---``
# line, then the nearest closing ``---`` line.
_FRONTMATTER_RE = re.compile(
    r'\A---[ \t]*\r?\n(?:.*\r?\n)*?---[ \t]*(?:\r?\n|\Z)'
)


class FrontmatterMarkdownLexer(Lexer):
    """Markdown whose leading ``---`` block is tokenized as YAML."""

    name = 'Markdown with YAML frontmatter'
    aliases = []
    filenames = []

    def get_tokens_unprocessed(self, text):
        match = _FRONTMATTER_RE.match(text)
        if match is None:
            yield from MarkdownLexer().get_tokens_unprocessed(text)
            return
        frontmatter = match.group(0)
        yield from YamlLexer().get_tokens_unprocessed(frontmatter)
        offset = len(frontmatter)
        body = text[offset:]
        if not body:
            return
        for index, token, value in MarkdownLexer().get_tokens_unprocessed(body):
            yield index + offset, token, value


def get_lexer_by_name(language, **options):
    """``pygments.lexers.get_lexer_by_name`` with the frontmatter-aware lexer."""
    if language and language.lower() in MARKDOWN_ALIASES:
        return FrontmatterMarkdownLexer(**options)
    return pygments_get_lexer_by_name(language, **options)


def get_lexer(language):
    """Lexer for a fence language; unknown or missing languages are plain text."""
    if not language:
        return TextLexer()
    try:
        return get_lexer_by_name(language)
    except ClassNotFound:
        return TextLexer()


def install():
    """Make the codehilite extension resolve lexers through this module.

    Python-Markdown gives codehilite no lexer hook: ``CodeHilite.hilite``
    calls the ``get_lexer_by_name`` its module imported. Rebinding that one
    name is the smallest change that reaches every fenced block, and it only
    changes what the ``markdown`` and ``md`` names resolve to.
    """
    codehilite.get_lexer_by_name = get_lexer_by_name
