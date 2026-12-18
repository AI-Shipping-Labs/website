"""Shared markdown rendering helpers for content and event models."""

import html as html_lib
import re

import markdown as markdown_lib
import nh3
from django.utils.html import strip_tags
from markdown_it import MarkdownIt

from content.markdown_extensions import (
    EventWidgetExtension,
    ExternalLinksExtension,
    MermaidExtension,
)
from content.utils import code_highlight
from content.utils.heading_ids import add_heading_ids
from content.utils.linkify import linkify_urls

# nh3 (ammonia) allowlist for sanitising rendered markdown HTML. It covers
# every element the platform renderer legitimately emits (headings, lists,
# tables, code/pre, blockquotes, links, images, and the mermaid/codehilite
# ``<div>``/``<span class=...>`` wrappers) while stripping anything else —
# notably ``<script>``/``<style>`` and inline event handlers — so a raw
# ``<script>`` in an untrusted description is removed rather than executed.
# Markdown-generated structure (a real ``<ul>``, an ``<a target rel>``) is
# preserved unchanged, so legitimate content renders identically.
_SANITIZE_TAGS = {
    'a', 'abbr', 'b', 'blockquote', 'br', 'code', 'details', 'div', 'em', 'h1', 'h2',
    'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'img', 'li', 'ol', 'p', 'pre', 'span',
    'strong', 'sub', 'summary', 'sup', 'table', 'tbody', 'td', 'th', 'thead', 'tr', 'ul',
}
_SANITIZE_ATTRIBUTES = {
    # ``class`` lets documented CTA button links (e.g. ``.email-btn``) survive
    # sanitization without permitting arbitrary inline ``style`` attributes.
    'a': {'href', 'title', 'target', 'rel', 'class'},
    # ``class`` and ``data-theme-figure`` carry the light/dark figure swap
    # emitted by the sync-time pairing pass (issue #1725). Workshop bodies
    # bypass ``sanitize_html`` today, but an allowlist that silently strips
    # the swap classes is a trap for the next surface that routes rendered
    # content back through it. Neither attribute carries execution risk,
    # and this matches how ``class`` is already allowed on div/span/code/pre.
    'img': {'src', 'alt', 'title', 'class', 'data-theme-figure'},
    # ``data-event-widget`` is the hydration hook for the claim widget
    # (issue #1070). It carries only a slug and is read by
    # ``static/js/event-widget.js`` to fetch per-user state; keeping it on
    # the allowlist means the placeholder survives sanitisation on article
    # surfaces that run rendered HTML back through ``sanitize_html``.
    'div': {'class', 'data-event-widget'},
    'span': {'class'},
    'code': {'class'},
    'pre': {'class'},
    'td': {'align'},
    'th': {'align'},
    # Section anchors (issue #1833): headings keep their slug ``id`` so a
    # ``#fragment`` link lands on an event description or homework step
    # section. ``id`` is allowed on headings only.
    **{f'h{level}': {'id'} for level in range(1, 7)},
}


# Matches a line of the form ``<lead>: - <item1> - <item2>[ - <itemN>]`` where
# the colon is immediately followed by ` - ` (space, hyphen, space). ``lead`` is
# captured non-greedily so it ends at the *first* colon that is trailed by the
# ` - ` marker, and ``rest`` holds the dash-run of items. The mandatory spaces
# around the hyphen mean hyphenated words (``domain-specific``), em/en dashes
# (``—``/``–``), and colons that are not followed by ` - ` never match.
_INLINE_BULLET_RE = re.compile(r'^(?P<lead>.*?:) - (?P<rest>.+)$')


# A markdown list item on its own line: a bullet (``-``, ``*``, ``+``) or an
# ordered marker (``1.`` / ``1)``) followed by whitespace and content. The
# mandatory whitespace means hyphenated words, ``3 - 1`` scores, ``1.5``
# versions, and ``---``/``***`` rules never match.
_LIST_BULLET_RE = re.compile(r'^\s*[-*+]\s+\S')
_LIST_ORDERED_RE = re.compile(r'^\s*\d{1,9}[.)]\s+\S')

# Fenced code blocks: list-looking lines inside them are literal code, never
# lists, so the blank-line pass tracks fence state and leaves them alone.
_FENCE_RE = re.compile(r'^\s*(`{3,}|~{3,})')


def _is_list_item(line):
    """Check whether a single line opens (or continues) a markdown list."""
    if _LIST_BULLET_RE.match(line):
        return True
    return bool(_LIST_ORDERED_RE.match(line))


def _expand_inline_dash_runs(text):
    """Expand single-line ``lead: - a - b`` dash-runs into real list items.

    Issue #1126: event / email descriptions are frequently authored with the
    whole list on one line, which Python-Markdown renders as a single run-on
    paragraph with literal ``-`` characters. This pass converts such a line
    into a lead paragraph, a blank line, and one ``-`` item per line, so the
    parser emits a clean ``<ul>``. It is deliberately conservative: the
    separator is ` - `, the line needs a colon directly followed by ` - `,
    and the run must hold two or more non-empty items. Already-correct
    multiline lists contain no matching lines, so the pass is a no-op on
    them and is idempotent.
    """
    out = []
    for line in text.split('\n'):
        match = _INLINE_BULLET_RE.match(line)
        if match:
            items = [item.strip() for item in match.group('rest').split(' - ')]
            if len(items) >= 2 and all(items):
                if out and out[-1].strip():
                    out.append('')
                out.append(match.group('lead'))
                out.append('')
                out.extend(f'- {item}' for item in items)
                out.append('')
                continue
        out.append(line)
    return '\n'.join(out)


def _ensure_blank_line_before_lists(text):
    """Insert a missing blank line before a list glued to a paragraph line.

    Authors frequently write the list directly under the intro line::

        What we will cover:
        - What MCP is
        - Build a server

    Python-Markdown only forms a list when a blank line precedes it, so this
    renders as one paragraph with literal ``-`` characters (the MCP server
    workshop report). This pass inserts that blank line before any bullet
    (``- ``) or ordered (``1.``) item whose previous line is non-blank prose,
    so the parser emits a real ``<ul>``/``<ol>``. It is a no-op on
    already-correct lists, on nested items (the previous line is itself a
    list item), and inside fenced code blocks, and it is idempotent.
    """
    if not text:
        return text
    out = []
    in_fence = False
    for line in text.split('\n'):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence or not _is_list_item(line):
            out.append(line)
            continue
        if out and out[-1].strip() and not _is_list_item(out[-1]):
            out.append('')
        out.append(line)
    return '\n'.join(out)


def normalize_inline_bullets(text):
    """Normalize authoring shortcuts into real markdown lists at render time.

    Two passes, both idempotent, neither mutates the stored source text:

    - ``_expand_inline_dash_runs``: a single-line ``lead: - a - b`` run
      becomes one ``-`` item per line (issue #1126).
    - ``_ensure_blank_line_before_lists``: a ``-`` / ``1.`` list written
      directly under a paragraph line gets the blank line Python-Markdown
      requires, so it renders as a real ``<ul>``/``<ol>`` instead of a
      paragraph with literal dashes.

    Already-correct lists pass through both passes unchanged.

    The stored source text is never mutated; this runs only at render time.
    """
    if not text:
        return text
    if ' - ' in text:
        text = _expand_inline_dash_runs(text)
    return _ensure_blank_line_before_lists(text)


def sanitize_html(html):
    """Strip dangerous HTML (``<script>``, event handlers, etc.) from already
    rendered markdown while preserving the platform's legitimate output tags.
    """
    return nh3.clean(
        html,
        tags=_SANITIZE_TAGS,
        attributes=_SANITIZE_ATTRIBUTES,
        link_rel=None,  # keep the rel emitted by ExternalLinksExtension as-is
    )

# Fenced ``markdown`` blocks highlight leading YAML frontmatter as YAML.
code_highlight.install()

MARKDOWN_CORE_EXTENSIONS = [
    'fenced_code',
    'codehilite',
    'tables',
    'attr_list',
    'md_in_html',
]

MARKDOWN_EXTENSIONS = [
    MermaidExtension,
    EventWidgetExtension,
    ExternalLinksExtension,
    *MARKDOWN_CORE_EXTENSIONS,
]

MARKDOWN_EXTENSION_CONFIGS = {
    'codehilite': {
        'css_class': 'codehilite',
        'guess_lang': False,
    },
}

# Plain-text email bodies need Markdown semantics (especially link targets and
# list boundaries), not an HTML document with its tags removed. markdown-it's
# syntax tree gives us those source-level semantics before HTML rendering.
_EMAIL_PLAIN_TEXT_MARKDOWN = MarkdownIt(
    'commonmark', {'html': True},
).enable('table')


def _build_extensions(
    *,
    include_mermaid=True,
    include_external_links=True,
    include_codehilite=True,
    include_event_widget=True,
    render_event_widget_placeholder=True,
):
    extensions = []
    if include_mermaid:
        extensions.append(MermaidExtension())
    if include_event_widget:
        extensions.append(EventWidgetExtension(
            render_placeholder=render_event_widget_placeholder,
        ))
    if include_external_links:
        extensions.append(ExternalLinksExtension())
    for name in MARKDOWN_CORE_EXTENSIONS:
        if name == 'codehilite' and not include_codehilite:
            continue
        extensions.append(name)
    return extensions


def _build_extension_configs(*, codehilite_guess_lang=False, include_codehilite=True):
    configs = {
        name: config.copy()
        for name, config in MARKDOWN_EXTENSION_CONFIGS.items()
        if include_codehilite or name != 'codehilite'
    }
    if include_codehilite:
        configs['codehilite']['guess_lang'] = codehilite_guess_lang
    return configs


def render_markdown(
    text,
    *,
    include_mermaid=True,
    include_external_links=True,
    include_codehilite=True,
    include_event_widget=True,
    render_event_widget_placeholder=True,
    codehilite_guess_lang=False,
    include_heading_ids=True,
):
    """Convert markdown to HTML with the platform's runtime extension set.

    ``include_codehilite=False`` drops the codehilite extension entirely, so
    fenced code blocks render as plain ``<pre><code>`` without the syntax-
    highlight CSS classes. Email callers use this because inboxes have no
    codehilite stylesheet (issue #989).

    ``include_heading_ids=True`` (the default) gives every heading a slug
    ``id`` via ``content.utils.heading_ids.add_heading_ids`` so sections can
    be linked with a ``#fragment`` (issue #1833). Email rendering turns it
    off.
    """
    html = markdown_lib.markdown(
        text,
        extensions=_build_extensions(
            include_mermaid=include_mermaid,
            include_external_links=include_external_links,
            include_codehilite=include_codehilite,
            include_event_widget=include_event_widget,
            render_event_widget_placeholder=render_event_widget_placeholder,
        ),
        extension_configs=_build_extension_configs(
            codehilite_guess_lang=codehilite_guess_lang,
            include_codehilite=include_codehilite,
        ),
    )
    if include_heading_ids:
        html = add_heading_ids(html)
    return html


def markdown_to_plain_text(text):
    """Derive readable prose from markdown while dropping semantic widgets.

    This is the canonical path for descriptions, metadata, and excerpts. It
    parses markdown instead of slicing or regex-replacing source text, so
    links, emphasis, headings, and custom ``eventwidget`` directive blocks
    are handled according to their meaning. Widget directives are consumed
    without emitting the browser-only loading placeholder.
    """
    if not text:
        return ''
    rendered = render_markdown(
        str(text),
        include_mermaid=False,
        include_external_links=False,
        include_codehilite=False,
        render_event_widget_placeholder=False,
        include_heading_ids=False,
    )
    plain_text = html_lib.unescape(strip_tags(rendered))
    return re.sub(r'\s+', ' ', plain_text).strip()


def render_email_markdown(text):
    """Render markdown for email using the canonical renderer (issue #989).

    Email is the same parser as the website (lists, tables, links, emphasis,
    escaping) but with the two browser-only features disabled:

    - ``include_mermaid=False`` — emails cannot run the mermaid JS that turns
      the placeholder into a diagram.
    - ``include_codehilite=False`` — inboxes ship no codehilite stylesheet, so
      the highlight classes would be dead markup.

    External-link handling stays on so a bare external link still opens in a
    new tab with ``rel="noopener"``. This is the single email-markdown entry
    point; no email path should call the ``markdown`` library directly.
    """
    return render_markdown(
        normalize_inline_bullets(text),
        include_mermaid=False,
        include_codehilite=False,
        # The claim widget needs the site's JS hydration runtime, which an
        # inbox can't run — consume the directive without a placeholder.
        render_event_widget_placeholder=False,
        # Fragment targets are useless in an inbox; email HTML stays as it
        # was before section anchors (issue #1833).
        include_heading_ids=False,
    )


def _email_plain_link(label, destination):
    """Keep a Markdown link destination unless its label already is the URL."""
    label = label.strip()
    destination = html_lib.unescape(destination).strip()
    if not destination:
        return label
    comparable_destination = (
        destination.removeprefix('mailto:')
        if destination.lower().startswith('mailto:')
        else destination
    )
    if label in {destination, comparable_destination}:
        return label
    if not label:
        return destination
    return f'{label} ({destination})'


def _email_plain_inline(node):
    if node.type in {'text', 'code_inline'}:
        return node.content
    if node.type in {'softbreak', 'hardbreak'}:
        return '\n'
    if node.type == 'html_inline':
        return html_lib.unescape(strip_tags(node.content))
    if node.type == 'image':
        label = ''.join(_email_plain_inline(child) for child in node.children or [])
        return _email_plain_link(label, node.attrs.get('src', ''))

    rendered = ''.join(
        _email_plain_inline(child) for child in node.children or []
    )
    if node.type == 'link':
        return _email_plain_link(rendered, node.attrs.get('href', ''))
    return rendered


def _email_plain_table(node):
    rows = []
    for section in node.children or []:
        for row in section.children or []:
            cells = [
                _email_plain_block(cell).strip()
                for cell in row.children or []
            ]
            rows.append(' | '.join(cells))
    return '\n'.join(rows)


def _email_plain_list(node, depth=0):
    lines = []
    start = int(node.attrs.get('start', 1))
    ordered = node.type == 'ordered_list'
    for offset, item in enumerate(node.children or []):
        prefix = f'{start + offset}. ' if ordered else '- '
        indentation = '  ' * depth
        first_line = True
        for child in item.children or []:
            if child.type in {'bullet_list', 'ordered_list'}:
                lines.append(_email_plain_list(child, depth + 1))
                continue
            rendered = _email_plain_block(child, depth=depth).strip()
            if not rendered:
                continue
            rendered_lines = rendered.splitlines()
            if first_line:
                lines.append(f'{indentation}{prefix}{rendered_lines[0]}')
                first_line = False
            else:
                lines.append(f'{indentation}  {rendered_lines[0]}')
            lines.extend(
                f'{indentation}  {line}' for line in rendered_lines[1:]
            )
        if first_line:
            lines.append(f'{indentation}{prefix.rstrip()}')
    return '\n'.join(lines)


def _email_plain_children(node, depth=0):
    rendered_children = []
    for child in node.children or []:
        rendered = _email_plain_block(child, depth=depth).strip()
        if rendered:
            rendered_children.append(rendered)
    return '\n\n'.join(rendered_children)


def _email_plain_block(node, depth=0):
    if node.type in {'paragraph', 'heading', 'inline', 'th', 'td'}:
        return ''.join(
            _email_plain_inline(child) for child in node.children or []
        )
    if node.type in {'fence', 'code_block'}:
        return node.content.rstrip('\n')
    if node.type in {'bullet_list', 'ordered_list'}:
        return _email_plain_list(node, depth)
    if node.type == 'blockquote':
        rendered = _email_plain_children(node, depth)
        return '\n'.join(
            f'> {line}' if line else '>' for line in rendered.splitlines()
        )
    if node.type == 'table':
        return _email_plain_table(node)
    if node.type == 'hr':
        return '---'
    if node.type == 'html_block':
        return html_lib.unescape(strip_tags(node.content)).strip()
    return _email_plain_children(node, depth)


def render_description_html(text):
    """Render an event / event-series description to safe display HTML.

    Issue #988: events and series descriptions render through the same
    markdown + bare-URL-linkify pipeline as courses/articles, then through
    ``sanitize_html`` so a raw ``<script>`` in an untrusted description is
    stripped rather than executed (an event detail page is a public surface).
    Returns ``''`` for empty input.
    """
    if not text:
        return ''
    return sanitize_html(linkify_urls(render_markdown(normalize_inline_bullets(text))))
