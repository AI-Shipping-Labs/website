"""Public hub, entry points and copy guard for the Product Shipping with AI course."""

import json
import re
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings

from content.models import Article
from integrations.config import clear_config_cache

HUB_PATH = '/courses/product-shipping-with-ai'
HUB_TEMPLATE = 'content/product_shipping_hub.html'
SITE_URL = 'https://aishippinglabs.com'
TITLE = 'Product Shipping with AI: From Idea to Real Users'
META_DESCRIPTION = (
    'Product Shipping with AI is a live cohort course by Alexey Grigorev, '
    '11 January to 21 March 2027, on building and launching a product with AI.'
)
ANSWER = (
    'Product Shipping with AI is a cohort course by Alexey Grigorev for people who built a prototype with AI '
    'coding tools and want first users and first customers. You pick one product, keep the first version '
    'small, launch it, and learn from real user feedback with peer reviews. Cohort 1 runs 11 January to '
    '21 March 2027, live sessions Tuesdays 17:00 Berlin, 20 places, 10 still open. You can join for $1,599 '
    'with no equity, $799 plus 5% equity, or $100 plus 10% equity if you form a qualifying company. Direct '
    'enrollment on Maven is $3,000. Materials and communication live in AI Shipping Labs.'
)
LEAD = (
    'Product Shipping with AI is a live cohort course by Alexey Grigorev on building and launching a product '
    'with an AI coding assistant, from idea to real users. Cohort 1 runs from 11 January to 21 March 2027, '
    'with live sessions at 17:00 Europe/Berlin. There are 20 places by application, and checkout is on Maven.'
)
H2_HEADINGS = (
    'Who it is for', 'How the cohort works', 'The six modules', 'What you work on', 'Places and price',
    'What you need to start', 'Frequently asked questions', 'Your instructor',
    'Cohort 1 starts on 11 January 2027',
)
SECTION_TESTIDS = (
    'product-shipping-audience', 'product-shipping-cohort', 'product-shipping-modules',
    'product-shipping-outputs', 'product-shipping-price', 'product-shipping-required',
    'product-shipping-recommended', 'product-shipping-not-required', 'product-shipping-faq',
    'product-shipping-instructor', 'product-shipping-closing', 'product-shipping-last-updated',
)
HERO_TESTIDS = (
    'product-shipping-title', 'product-shipping-answer', 'product-shipping-lead', 'product-shipping-facts',
    'product-shipping-apply-cta', 'product-shipping-maven-cta', 'product-shipping-apply-cta-closing',
    'product-shipping-maven-cta-closing', 'product-shipping-instructor-profile',
)
FACTS = (
    ('Dates:', '11 January to 21 March 2027'),
    ('Live sessions:', '17:00 Europe/Berlin'),
    ('Places:', '20, by application'),
    ('Checkout:', 'Maven'),
)
COHORT_STATEMENTS = (
    'Alexey reviews every submitted midterm and final project in group office hours', 'Monday 11 January',
    'Sunday 21 March 2027', 'ten one-hour live sessions', '17:00 Europe/Berlin', '19 January to 16 March 2027',
    'about 1 hour of live sessions', '4 hours of project work', '1 hour for notes and recordings',
    '7 February 2027', '14 February 2027', 'launch report', "private one-to-one coaching isn't included",
)
MODULES = (
    'Choose a problem and a small first version',
    'Build and deploy the first version',
    'Prepare your product for other people to try',
    'Choose improvements from real feedback',
    'Track usage, errors, and running costs',
    'Launch your product and decide what to do next',
)
PRICE_ROWS = (
    ('Direct enrollment on Maven, no application', '$3,000', 'None'),
    ('Selected place, option 1', '$1,599', 'None'),
    ('Selected place, option 2', '$799', '5% with an advisory commitment'),
    ('Selected place, option 3', '$100', '10% with an advisory commitment'),
)
REQUIRED = (
    'Be able to install and run an AI coding assistant.',
    'Budget US$20 to US$500 per month for the assistant and cloud services, separate from tuition.',
    'Make time to build regularly and test peer projects.',
)
RECOMMENDED = ('Bring a product idea, a prototype or an unfinished project.',)
NOT_REQUIRED = (
    'Prior coding experience or the ability to read and change code.',
    'Running a project locally.',
    'Git or command-line experience.',
    'AI features in the product itself.',
)
FAQ_QUESTIONS = (
    'Do I need to know how to code?', 'Does my product need AI features?', 'How do I get a place?',
    'Where are the course materials?', 'Is this course part of DataTalks.Club?', 'Do I get one-to-one coaching?', 'Are the live sessions recorded?', 'What if I never form a company?',
    'Will I get customers or revenue?', 'What if I need a refund?',
)
APPLY_URL = 'https://forms.gle/F3ZiLzq8i2nip2VP6'
MAVEN_URL = 'https://maven.com/alexey-grigorev/product-shipping'
CTAS = {
    'product-shipping-apply-cta': (APPLY_URL, 'Apply for a place'),
    'product-shipping-apply-cta-closing': (APPLY_URL, 'Apply for a place'),
    'product-shipping-maven-cta': (MAVEN_URL, 'Enroll directly on Maven'),
    'product-shipping-maven-cta-closing': (MAVEN_URL, 'Enroll directly on Maven'),
}
CTA_VARIANTS = {
    'product-shipping-apply-cta': 'primary',
    'product-shipping-apply-cta-closing': 'primary',
    'product-shipping-maven-cta': 'secondary',
    'product-shipping-maven-cta-closing': 'secondary',
    'product-shipping-course-link': 'secondary',
}
NEW_TEMPLATES = (
    'product_shipping_hub.html', '_product_shipping_course_block.html', '_product_shipping_link.html',
)
LINK_LABEL = 'See the Product Shipping with AI course'
HOME_BLOCK = (
    'Course',
    'Build and launch a product with an AI coding assistant',
    'Product Shipping with AI is a live cohort course by Alexey Grigorev. It runs from 11 January to '
    '21 March 2027 and has 20 places by application.',
)
ABOUT_BLOCK = (
    'Product Shipping with AI',
    'This live cohort course on building and launching a product with an AI coding assistant is run by '
    'Alexey Grigorev. Checkout is on Maven, and the course materials and communication are on AI Shipping Labs.',
)
BLOG_SENTENCE = (
    'Alexey Grigorev also teaches a live cohort course on building and launching a product with an AI '
    'coding assistant.'
)
COURSE_NODE = {
    '@context': 'https://schema.org',
    '@type': 'Course',
    'name': TITLE,
    'description': META_DESCRIPTION,
    'provider': {'@type': 'Person', 'name': 'Alexey Grigorev', 'url': 'https://maven.com/alexey-grigorev'},
    'url': f'{SITE_URL}{HUB_PATH}',
    'offers': {
        '@type': 'Offer',
        'name': 'Direct enrollment on Maven, no application',
        'price': '3000',
        'priceCurrency': 'USD',
        'url': MAVEN_URL,
    },
    'hasCourseInstance': {
        '@type': 'CourseInstance',
        'name': 'Cohort 1',
        'startDate': '2027-01-11',
        'endDate': '2027-03-21',
    },
}

# Section 5 of the spec: forbidden-phrase list. Matching is case-insensitive.
OUTCOME_PROMISES = (
    'guaranteed results', 'guaranteed success', 'results are guaranteed', 'we guarantee', 'guaranteed to',
    'you will get', "you'll get", 'you will earn', "you'll earn", 'product-market fit', 'product market fit',
    "you'll get customers", 'you will get customers', 'attract customers', 'win customers', 'get users',
    'make money', 'six figures', '6 figures', 'passive income', 'land a job', 'job offer', 'get hired', 'roi',
    'testimonials', 'success stories', 'graduates', 'alumni', 'students say',
)
STALE_WORDING = (
    'closes on', '29 nov', 'november', 'revenue share', 'revenue-share', 'prerequisite', 'early bird',
    'discount', 'bonus', 'limited time', 'last chance', 'hurry',
)
BRANDING = ('datatalks.club course', 'datatalks course', "datatalks.club's", 'by datatalks', 'from datatalks',
            'a datatalks.club')
GENERIC_ADJECTIVES = (
    'powerful', 'seamless', 'unlock', 'transform', 'supercharge', 'revolutionary', 'cutting-edge',
    'game-changer', 'effortless', 'empower', 'level up', 'next level', 'dive deep',
)
FORBIDDEN_PHRASES = OUTCOME_PROMISES + STALE_WORDING + BRANDING + GENERIC_ADJECTIVES
FORBIDDEN_CHARACTERS = {
    'em dash': '\u2014', 'en dash': '\u2013', 'spaced hyphen': ' - ', 'semicolon': ';', 'middle dot': '\u00b7',
}
FORBIDDEN_PATTERNS = (
    ('not X, it is Y', re.compile(r"\bnot\b[^.!?]{0,60},\s*(it'?s|it is|they'?re|they are)\b")),
    ('all caps label', re.compile(r'\b[A-Z]{4,}\b')),
)
BOLD_RE = re.compile(r'<(?:b|strong)\b')
FIRST_PERSON_RE = re.compile(r'\b(I|my|we|our)\b')
BROKEN_COPY = (
    ('em dash', 'a \u2014 b'), ('en dash', 'a \u2013 b'), ('spaced hyphen', 'a - b'), ('semicolon', 'a; b'),
    ('middle dot', 'a \u00b7 b'), ('ascii only', 'caf\u00e9'), ('forbidden phrase', 'Get users fast'),
    ('not X, it is Y', 'It is not a course, it is a cohort.'), ('all caps label', 'SAVE now'),
    ('bold in body copy', '<strong>Buy</strong>'),
)

TAG_RE = re.compile(r'<[^>]+>')
MAIN_RE = re.compile(r'<main\b.*?</main>', re.DOTALL)


def _html(response):
    return response.content.decode()


def _text(fragment):
    """Return the visible text: tags stripped, entities decoded, whitespace collapsed."""
    return ' '.join(unescape(TAG_RE.sub(' ', fragment)).split())


def _main(html):
    return MAIN_RE.search(html).group(0)


def _fragment(html, testid):
    """Return the outer HTML of the element that carries ``data-testid=testid``."""
    marker = f'data-testid="{testid}"'
    start = html.rfind('<', 0, html.index(marker))
    tag = re.match(r'[a-z0-9]+', html[start + 1:]).group(0)
    depth = 0
    for match in re.finditer(rf'</?{tag}\b[^>]*>', html[start:]):
        if match.group(0).startswith('</'):
            depth -= 1
        else:
            depth += 1
        if depth == 0:
            return html[start:start + match.end()]
    raise AssertionError(f'<{tag}> with {marker} never closes')


def _enclosing_section(html, testid):
    """Return the ``<section>`` that holds the element carrying ``data-testid=testid``."""
    start = html.rfind('<section', 0, html.index(f'data-testid="{testid}"'))
    return html[start:html.index('</section>', start)]


def _opening_tags(source, testid):
    """Return every opening ``<a>`` tag in ``source`` that carries ``data-testid=testid``."""
    return re.findall(rf'<a\b(?=[^>]*\bdata-testid="{re.escape(testid)}")[^>]*>', source)


def _template_source(name):
    return Path(settings.BASE_DIR, 'templates', 'content', name).read_text(encoding='utf-8')


def _head(response):
    """Return the parsed head: ``title``, ``canonicals`` and ``meta`` name or property to content list."""
    parser = _HeadParser()
    parser.feed(_html(response))
    parser.title = parser.title.strip()
    return parser


class _HeadParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonicals = []
        self.meta = {}
        self.title = ''
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'link' and attributes.get('rel') == 'canonical':
            self.canonicals.append(attributes.get('href', ''))
        if tag == 'meta':
            key = attributes.get('property') or attributes.get('name')
            if key:
                self.meta.setdefault(key, []).append(attributes.get('content', ''))
        if tag == 'title':
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _copy_findings(fragment):
    """Return the section 5 rules that ``fragment`` breaks, as (rule, detail) pairs."""
    text = _text(fragment)
    lowered = text.lower()
    findings = []
    for rule, needle in FORBIDDEN_CHARACTERS.items():
        if needle in text:
            findings.append((rule, needle))
    if not text.isascii():
        findings.append(('ascii only', text))
    for phrase in FORBIDDEN_PHRASES:
        if phrase in lowered:
            findings.append(('forbidden phrase', phrase))
    for rule, pattern in FORBIDDEN_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            findings.append((rule, match.group(0)))
    if BOLD_RE.search(fragment) is not None:
        findings.append(('bold in body copy', BOLD_RE.search(fragment).group(0)))
    return findings


class _PageTestCase(TestCase):
    def get_page(self, path):
        """Fetch ``path`` and fail unless it rendered an HTML page with HTTP 200."""
        response = self.client.get(path)
        self.assertContains(response, '<html')
        return response


class _TwoOpenArticlesMixin:
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.articles = (
            _article('shipping-course-first', 'First article'),
            _article('shipping-course-second', 'Second article'),
        )


def _article(slug, title):
    return Article.objects.create(
        title=title, slug=slug, description=f'{title} description.', content_markdown='Article body.',
        date=date(2026, 11, 1), tags=['shipping'], published=True,
    )


class ProductShippingHubTest(_PageTestCase):
    def test_hero_answers_the_course_question_first(self):
        response = self.get_page(HUB_PATH)
        self.assertTemplateUsed(response, HUB_TEMPLATE)
        html = _html(response)
        self.assertEqual(_text(_fragment(html, 'product-shipping-title')), TITLE)
        self.assertEqual(_text(_fragment(html, 'product-shipping-answer')), ANSWER)
        lead = _fragment(html, 'product-shipping-lead')
        self.assertEqual(_text(lead), LEAD)
        after_h1 = _main(html).split('</h1>', 1)[1]
        first_paragraphs = re.findall(r'<p\b[^>]*>', after_h1)[:2]
        self.assertIn('data-testid="product-shipping-answer"', first_paragraphs[0])
        self.assertIn('data-testid="product-shipping-lead"', first_paragraphs[1])
        facts = _fragment(html, 'product-shipping-facts')
        pairs = re.findall(r'<dt\b[^>]*>(.*?)</dt>\s*<dd\b[^>]*>(.*?)</dd>', facts)
        self.assertEqual([(_text(label), _text(value)) for label, value in pairs], list(FACTS))

    def test_page_lists_every_section_in_order(self):
        response = self.get_page(HUB_PATH)
        headings = re.findall(r'<h2\b[^>]*>(.*?)</h2>', _main(_html(response)))
        self.assertEqual([_text(heading) for heading in headings], list(H2_HEADINGS))
        for testid in (*SECTION_TESTIDS, *HERO_TESTIDS):
            with self.subTest(testid=testid):
                self.assertContains(response, f'data-testid="{testid}"', count=1)

    def test_cohort_section_states_schedule_time_and_milestones(self):
        cohort = _fragment(_html(self.get_page(HUB_PATH)), 'product-shipping-cohort')
        headings = re.findall(r'<h3\b[^>]*>(.*?)</h3>', cohort)
        self.assertEqual([_text(heading) for heading in headings],
                         ['Format', 'Schedule', 'Time commitment', 'Milestones'])
        text = _text(cohort)
        for statement in COHORT_STATEMENTS:
            with self.subTest(statement=statement):
                self.assertIn(statement, text)

    def test_modules_list_shows_the_six_titles_in_order(self):
        modules = _fragment(_html(self.get_page(HUB_PATH)), 'product-shipping-modules')
        self.assertTrue(modules.startswith('<ol'))
        items = re.findall(r'<li\b[^>]*>(.*?)</li>', modules)
        self.assertEqual([_text(item) for item in items], list(MODULES))

    def test_price_table_shows_all_four_routes_with_equity_terms(self):
        html = _html(self.get_page(HUB_PATH))
        rows = re.findall(r'<th scope="row"[^>]*>.*?</tr>', _fragment(html, 'product-shipping-price'), re.DOTALL)
        self.assertEqual(len(rows), len(PRICE_ROWS))
        for (route, price, equity), row in zip(PRICE_ROWS, rows):
            with self.subTest(route=route):
                for expected in (route, price, equity):
                    self.assertIn(expected, _text(row))
        text = _text(_enclosing_section(html, 'product-shipping-price'))
        self.assertIn('within 12 months after finishing', text)
        self.assertIn('no equity is owed', text)

    def test_requirements_keep_not_required_items_out_of_the_required_list(self):
        html = _html(self.get_page(HUB_PATH))
        names = ('required', 'recommended', 'not-required')
        lists = {name: _text(_fragment(html, f'product-shipping-{name}')) for name in names}
        for item in REQUIRED:
            self.assertIn(item, lists['required'])
        for item in NOT_REQUIRED:
            self.assertIn(item, lists['not-required'])
            self.assertNotIn(item, lists['required'])
        self.assertEqual(lists['recommended'], ' '.join(RECOMMENDED))
        section = _text(_enclosing_section(html, 'product-shipping-required'))
        self.assertIn('None of the items under Not required is an admission requirement.', section)

    def test_faq_answers_are_plain_html_with_no_disclosure_widget(self):
        response = self.get_page(HUB_PATH)
        faq = _fragment(_html(response), 'product-shipping-faq')
        questions = re.findall(r'<h3\b[^>]*>(.*?)</h3>', faq)
        self.assertEqual([_text(question) for question in questions], list(FAQ_QUESTIONS))
        answers = re.findall(r'</h3>\s*<p\b[^>]*>(.*?)</p>', faq)
        self.assertEqual(len(answers), len(FAQ_QUESTIONS))
        self.assertTrue(all(_text(answer) for answer in answers))
        for marker in ('<details', '<button', 'aria-expanded'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, faq)
        self.assertTemplateNotUsed(response, 'includes/_accordion.html')

    def test_ctas_link_to_the_application_form_and_maven(self):
        html = _html(self.get_page(HUB_PATH))
        for testid, (url, label) in CTAS.items():
            with self.subTest(testid=testid):
                anchor = _fragment(html, testid)
                self.assertIn(f'href="{url}"', anchor)
                self.assertIn('rel="noopener noreferrer"', anchor)
                self.assertEqual(_text(anchor), label)

    def test_instructor_section_names_alexey_and_links_his_maven_profile(self):
        html = _html(self.get_page(HUB_PATH))
        text = _text(_fragment(html, 'product-shipping-instructor'))
        for statement in ("I'm Alexey Grigorev", 'six years', 'AI Engineering Buildcamp'):
            with self.subTest(statement=statement):
                self.assertIn(statement, text)
        profile = _fragment(html, 'product-shipping-instructor-profile')
        self.assertIn('href="https://maven.com/alexey-grigorev"', profile)
        self.assertEqual(_text(profile), 'my Maven profile')

    def test_page_shows_the_last_updated_date(self):
        updated = _fragment(_html(self.get_page(HUB_PATH)), 'product-shipping-last-updated')
        self.assertEqual(_text(updated), 'Last updated 14 December 2026')
        self.assertIn('<time datetime="2026-12-14">', updated)

    def test_ctas_use_the_button_owner(self):
        source = '\n'.join(_template_source(name) for name in NEW_TEMPLATES)
        for testid, variant in CTA_VARIANTS.items():
            tags = _opening_tags(source, testid)
            self.assertTrue(tags, f'no anchor carries data-testid="{testid}"')
            for tag in tags:
                with self.subTest(testid=testid, tag=tag):
                    self.assertEqual(tag.count('{% button_classes '), 1)
                    self.assertIn(f"{{% button_classes '{variant}' size='lg'", tag)

    def test_hub_template_has_no_script_or_accordion(self):
        source = _template_source('product_shipping_hub.html')
        for marker in ('<script', 'includes/_accordion.html'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, source)


@override_settings(SITE_BASE_URL=SITE_URL)
class ProductShippingSeoTest(_PageTestCase):
    def setUp(self):
        super().setUp()
        clear_config_cache()

    def tearDown(self):
        clear_config_cache()
        super().tearDown()

    def test_head_has_the_title_description_and_self_canonical(self):
        head = _head(self.get_page(HUB_PATH))
        expected_url = f'{SITE_URL}{HUB_PATH}'
        self.assertEqual(head.title, f'{TITLE} | AI Shipping Labs')
        self.assertEqual(head.meta['description'], [META_DESCRIPTION])
        self.assertEqual(len(META_DESCRIPTION), 142)
        self.assertEqual(head.canonicals, [expected_url])
        self.assertEqual(head.meta['og:url'], [expected_url])

    def test_hub_is_indexable(self):
        response = self.get_page(HUB_PATH)
        head = _head(response)
        self.assertEqual(head.meta['robots'], ['max-snippet:-1, max-image-preview:large, max-video-preview:-1'])
        self.assertFalse(response.has_header('X-Robots-Tag'))
        self.assertIn('msvalidate.01', head.meta)

    def test_sitemap_lists_the_hub_once(self):
        response = self.client.get('/sitemap.xml')
        self.assertContains(response, '<urlset')
        locations = re.findall(r'<loc>(.*?)</loc>', _html(response))
        self.assertEqual(locations.count(f'{SITE_URL}{HUB_PATH}'), 1)

    def test_jsonld_is_one_course_node_matching_the_page(self):
        response = self.get_page(HUB_PATH)
        nodes = re.findall(r'<script type="application/ld\+json">(.*?)</script>', _html(response), re.DOTALL)
        self.assertEqual([json.loads(node) for node in nodes], [COURSE_NODE])
        self.assertNotContains(response, 'FAQPage')


class ProductShippingEntryPointTest(_TwoOpenArticlesMixin, _PageTestCase):
    def test_homepage_block_links_to_the_hub_after_workshops(self):
        html = _html(self.get_page('/'))
        block = _fragment(html, 'product-shipping-course-block')
        self.assertEqual(_text(_fragment(block, 'product-shipping-course-link')), LINK_LABEL)
        eyebrow, heading, body = HOME_BLOCK
        self.assertEqual(_text(re.search(r'<p\b[^>]*>.*?</p>', block, re.DOTALL).group(0)), eyebrow)
        self.assertEqual(_text(re.search(r'<h2\b[^>]*>.*?</h2>', block, re.DOTALL).group(0)), heading)
        self.assertEqual(_text(re.search(r'</h2>\s*<p\b[^>]*>(.*?)</p>', block, re.DOTALL).group(1)), body)
        self.assertIn(f'href="{HUB_PATH}"', block)
        block_start = html.index('data-testid="product-shipping-course-block"')
        self.assertLess(html.index('id="workshops"'), block_start)
        self.assertLess(block_start, html.index('id="faq"'))
        self.assertEqual(html.count(f'href="{HUB_PATH}"'), 1)

    def test_about_block_links_to_the_hub_before_the_membership_cta(self):
        html = _html(self.get_page('/about'))
        block = _fragment(html, 'product-shipping-course-block')
        self.assertEqual(_text(_fragment(block, 'product-shipping-course-link')), LINK_LABEL)
        heading, body = ABOUT_BLOCK
        self.assertEqual(_text(re.search(r'<h2\b[^>]*>.*?</h2>', block, re.DOTALL).group(0)), heading)
        self.assertEqual(_text(re.search(r'</h2>\s*<p\b[^>]*>(.*?)</p>', block, re.DOTALL).group(1)), body)
        block_start = html.index('data-testid="product-shipping-course-block"')
        self.assertLess(html.index('id="team"'), block_start)
        self.assertLess(block_start, html.index('data-testid="about-pricing-cta"'))
        self.assertEqual(html.count(f'href="{HUB_PATH}"'), 1)

    def test_blog_list_ends_with_the_hub_link(self):
        html = _html(self.get_page('/blog'))
        link = _fragment(html, 'product-shipping-link')
        self.assertEqual(_text(link), f'{BLOG_SENTENCE} {LINK_LABEL}')
        self.assertIn(f'href="{HUB_PATH}"', link)
        self.assertLess(html.rindex('data-testid="blog-card"'), html.index('data-testid="product-shipping-link"'))
        empty = _html(self.get_page('/blog?tag=no-such-tag'))
        self.assertEqual(empty.count('data-testid="product-shipping-link"'), 1)
        self.assertLess(empty.index('data-testid="member-empty-state"'),
                        empty.index('data-testid="product-shipping-link"'))

    def test_blog_article_shows_the_hub_link_after_the_related_rail(self):
        html = _html(self.get_page(f'/blog/{self.articles[0].slug}'))
        self.assertEqual(html.count(f'href="{HUB_PATH}"'), 1)
        self.assertLess(html.index('data-testid="related-content-rail"'),
                        html.index('data-testid="product-shipping-link"'))


class ProductShippingCopyGuardTest(_TwoOpenArticlesMixin, _PageTestCase):
    def assert_clean_copy(self, label, fragment):
        """Run every section 5 rule on one checked fragment, one subTest per broken rule."""
        for rule, detail in _copy_findings(fragment):
            with self.subTest(fragment=label, rule=rule):
                self.fail(f'Forbidden {rule}: {detail!r}')

    def test_copy_guard_detects_each_rule(self):
        for rule, fragment in BROKEN_COPY:
            with self.subTest(rule=rule):
                rules_found = [found for found, _ in _copy_findings(fragment)]
                self.assertIn(rule, rules_found)
        self.assertIsNotNone(FIRST_PERSON_RE.search('I teach'))

    def test_hub_copy_has_no_forbidden_phrases_or_punctuation(self):
        response = self.get_page(HUB_PATH)
        main = _main(_html(response))
        self.assert_clean_copy('hub main', main)
        head = _head(response)
        self.assert_clean_copy('title', head.title)
        self.assert_clean_copy('meta description', ' '.join(head.meta['description']))
        questions = _fragment(main, 'product-shipping-faq')
        factual = main.replace(questions, '').replace(_fragment(main, 'product-shipping-instructor'), '')
        self.assertIsNone(FIRST_PERSON_RE.search(_text(factual)))
        self.assertEqual(_text(main).count('?'), len(FAQ_QUESTIONS))
        for heading in ('h1', 'h2'):
            texts = [_text(item) for item in re.findall(rf'<{heading}\b[^>]*>(.*?)</{heading}>', main)]
            for text in texts:
                with self.subTest(heading=heading, text=text):
                    self.assertNotIn('?', text)

    def test_entry_point_copy_has_no_forbidden_phrases_or_punctuation(self):
        pages = (
            ('home block', '/', 'product-shipping-course-block'),
            ('about block', '/about', 'product-shipping-course-block'),
            ('blog list link', '/blog', 'product-shipping-link'),
            ('article link', f'/blog/{self.articles[0].slug}', 'product-shipping-link'),
        )
        for label, path, testid in pages:
            with self.subTest(fragment=label):
                self.assert_clean_copy(label, _fragment(_html(self.get_page(path)), testid))
