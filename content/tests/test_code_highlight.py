"""Frontmatter-aware highlighting of ``markdown`` fenced blocks."""

from django.test import SimpleTestCase
from pygments.token import Generic, Name

from content.utils.code_annotations import render_course_unit_body
from content.utils.code_highlight import FrontmatterMarkdownLexer, get_lexer
from content.utils.markdown import render_markdown

FRONTMATTER_FILE = (
    '---\n'
    'title: "Getting Started with AI"\n'
    'tags: ["ai", "tutorial"]\n'
    'difficulty: "beginner"\n'
    '---\n'
    '\n'
    '# Getting Started with AI\n'
    '\n'
    'This is **Markdown**.\n'
)


def _tokens(text):
    return list(FrontmatterMarkdownLexer().get_tokens(text))


class FrontmatterMarkdownLexerTest(SimpleTestCase):
    def test_last_frontmatter_line_is_a_yaml_key_not_a_heading(self):
        tokens = _tokens(FRONTMATTER_FILE)

        keys = [value for token, value in tokens if token is Name.Tag]
        self.assertEqual(keys, ['title', 'tags', 'difficulty'])
        subheadings = [value for token, value in tokens if token is Generic.Subheading]
        self.assertEqual(subheadings, [])

    def test_body_after_frontmatter_is_still_markdown(self):
        tokens = _tokens(FRONTMATTER_FILE)

        self.assertIn((Generic.Heading, '# Getting Started with AI'), tokens)
        self.assertIn((Generic.Strong, '**Markdown**'), tokens)

    def test_tokens_reproduce_the_source_text(self):
        for text in (FRONTMATTER_FILE, '---\na: 1\n---', '---\na: 1\n---\n'):
            with self.subTest(text=text):
                rebuilt = ''.join(value for _, value in _tokens(text))
                self.assertEqual(rebuilt.rstrip('\n'), text.rstrip('\n'))

    def test_markdown_without_leading_frontmatter_is_unchanged(self):
        text = 'Title\n---\n\nBody with a rule below.\n\n---\n'

        tokens = _tokens(text)

        self.assertIn((Generic.Subheading, 'Title'), tokens)
        self.assertEqual([v for t, v in tokens if t is Name.Tag], [])

    def test_only_markdown_names_use_the_frontmatter_lexer(self):
        self.assertIsInstance(get_lexer('markdown'), FrontmatterMarkdownLexer)
        self.assertIsInstance(get_lexer('md'), FrontmatterMarkdownLexer)
        self.assertNotIsInstance(get_lexer('yaml'), FrontmatterMarkdownLexer)
        self.assertNotIsInstance(get_lexer('python'), FrontmatterMarkdownLexer)
        self.assertNotIsInstance(get_lexer('no-such-language'), FrontmatterMarkdownLexer)


class FrontmatterFenceRenderingTest(SimpleTestCase):
    def test_fenced_markdown_block_highlights_frontmatter_as_yaml(self):
        rendered = render_markdown(f'```markdown\n{FRONTMATTER_FILE}```\n')

        self.assertIn('<span class="nt">difficulty</span>', rendered)
        self.assertNotIn('class="gu"', rendered)
        self.assertIn('<span class="gh"># Getting Started with AI</span>', rendered)

    def test_annotated_markdown_block_uses_the_same_lexer(self):
        body = (
            f'```markdown\n{FRONTMATTER_FILE}```\n'
            '<!--\nstructured: true\ncode_annotations:\n'
            '  - line: 4\n    text: The difficulty level.\n-->\n'
        )

        rendered = render_course_unit_body(body)

        self.assertIn('annotated-code-block', rendered)
        self.assertIn('<span class="nt">difficulty</span>', rendered)
        self.assertNotIn('class="gu"', rendered)

    def test_other_fences_keep_their_own_lexer(self):
        rendered = render_markdown('```yaml\nkey: value\n```\n')

        self.assertIn('<span class="nt">key</span>', rendered)
