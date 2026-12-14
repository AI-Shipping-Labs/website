"""Public hub for the Product Shipping with AI course, Cohort 1.

Every fact, link and string on the hub and in the course blocks lives in this
module. Copy uses only the fact set verified on 12 December 2026 (answer block
facts re-verified on 14 December 2026) and makes no outcome promises. The dates go stale when the cohort ends, so a later change
must update this module.
"""
HUB_PATH = '/courses/product-shipping-with-ai'
SITE_NAME = 'AI Shipping Labs'
TITLE = 'Product Shipping with AI: From Idea to Real Users'
SHORT_NAME = 'Product Shipping with AI'
INSTRUCTOR = 'Alexey Grigorev'
COHORT_NAME = 'Cohort 1'

PAGE_TITLE = f'{TITLE} | {SITE_NAME}'
META_DESCRIPTION = (
    'Product Shipping with AI is a live cohort course by Alexey Grigorev, '
    '11 January to 21 March 2027, on building and launching a product with AI.'
)
EYEBROW = f'A course by {INSTRUCTOR}'
LEAD = (
    'Product Shipping with AI is a live cohort course by Alexey Grigorev on building and launching a product '
    'with an AI coding assistant, from idea to real users. Cohort 1 runs from 11 January to 21 March 2027, '
    'with live sessions at 17:00 Europe/Berlin. There are 20 places by application, and checkout is on Maven.'
)
# Answer block from the 14 December 2026 AI-visibility audit (section 2), approved by Alexey. The
# "10 still open" count is Alexey's 13 December 2026 instruction. Update it when places fill.
ANSWER = (
    'Product Shipping with AI is a cohort course by Alexey Grigorev for people who built a prototype with AI '
    'coding tools and want first users and first customers. You pick one product, keep the first version '
    'small, launch it, and learn from real user feedback with peer reviews. Cohort 1 runs 11 January to '
    '21 March 2027, live sessions Tuesdays 17:00 Berlin, 20 places, 10 still open. You can join for $1,599 '
    'with no equity, $799 plus 5% equity, or $100 plus 10% equity if you form a qualifying company. Direct '
    'enrollment on Maven is $3,000. Materials and communication live in AI Shipping Labs.'
)
APPLY_URL = 'https://forms.gle/F3ZiLzq8i2nip2VP6'
APPLY_LABEL = 'Apply for a place'
MAVEN_URL = 'https://maven.com/alexey-grigorev/product-shipping'
MAVEN_LABEL = 'Enroll directly on Maven'
PROFILE_URL = 'https://maven.com/alexey-grigorev'
COURSE_LINK_LABEL = 'See the Product Shipping with AI course'

HERO = {
    'eyebrow': EYEBROW,
    'title': TITLE,
    'answer': ANSWER,
    'lead': LEAD,
    'apply_url': APPLY_URL,
    'apply_label': APPLY_LABEL,
    'maven_url': MAVEN_URL,
    'maven_label': MAVEN_LABEL,
    'facts': (
        {'label': 'Dates:', 'value': '11 January to 21 March 2027'},
        {'label': 'Live sessions:', 'value': '17:00 Europe/Berlin'},
        {'label': 'Places:', 'value': '20, by application'},
        {'label': 'Checkout:', 'value': 'Maven'},
    ),
}

AUDIENCE = {
    'heading': 'Who it is for',
    'body': (
        'The course is for people who want to build their own product with an AI coding assistant. It also suits '
        'people who have an idea, a prototype or an unfinished product and want structure and feedback. Data and '
        'AI practitioners who are turning a useful idea into an application are also a good fit.'
    ),
}

COHORT = {
    'heading': 'How the cohort works',
    'groups': (
        {
            'heading': 'Format',
            'paragraphs': (
                'Teaching is practical and applies to one product throughout the course. You improve the same '
                'product from the first session to the launch.',
                'The course has live teaching and group office hours for submitted project reviews. Alexey reviews '
                'every submitted midterm and final project in group office hours. Reviews happen in a group, and '
                "private one-to-one coaching isn't included.",
                "At each milestone you test three other participants' products and receive feedback on yours.",
                'Your homework is to build, test peer projects, act on feedback and prepare project submissions.',
                'You choose your own AI coding assistant and the cloud services for your product.',
            ),
        },
        {
            'heading': 'Schedule',
            'paragraphs': (
                "Cohort 1 runs from Monday 11 January to Sunday 21 March 2027. There's no break in the schedule.",
                'There are ten one-hour live sessions at 17:00 Europe/Berlin. The first is on Monday 11 January. '
                'The rest are on Tuesdays, from 19 January to 16 March 2027.',
            ),
        },
        {
            'heading': 'Time commitment',
            'paragraphs': (
                'Each teaching week, plan for about 1 hour of live sessions, 4 hours of project work and 1 hour '
                'for notes and recordings.',
            ),
        },
        {
            'heading': 'Milestones',
            'paragraphs': (
                'For the midterm, you submit the first version of your product by 7 February 2027 and test three '
                'peer products by 14 February 2027.',
                'The final project is your product and a launch report.',
            ),
        },
    ),
}

MODULES = {
    'heading': 'The six modules',
    'intro': 'The course has six modules.',
    'items': (
        'Choose a problem and a small first version',
        'Build and deploy the first version',
        'Prepare your product for other people to try',
        'Choose improvements from real feedback',
        'Track usage, errors, and running costs',
        'Launch your product and decide what to do next',
    ),
}

OUTPUTS = {
    'heading': 'What you work on',
    'intro': 'The course is built around three pieces of work.',
    'items': (
        'A deployed product other people can try.',
        'Personal and peer feedback that you use to improve the product.',
        'A launch attempt and a decision about what to do next.',
    ),
}

PRICE = {
    'heading': 'Places and price',
    'intro': (
        'There are 20 places, and each one is invite-only and requires an application. The limit gives each '
        'participant and their product enough attention.',
        'You can also enroll directly on Maven without applying.',
    ),
    'caption': 'Upfront tuition and equity for each way to join',
    'columns': {'route': 'Route', 'tuition': 'Upfront tuition', 'equity': 'Equity in a qualifying company'},
    'rows': (
        {'route': 'Direct enrollment on Maven, no application', 'price': '$3,000', 'equity': 'None'},
        {'route': 'Selected place, option 1', 'price': '$1,599', 'equity': 'None'},
        {'route': 'Selected place, option 2', 'price': '$799', 'equity': '5% with an advisory commitment'},
        {'route': 'Selected place, option 3', 'price': '$100', 'equity': '10% with an advisory commitment'},
    ),
    'currency_note': 'All prices are in USD.',
    'notes': (
        "Direct enrollment has no equity commitment and doesn't add private coaching. It's for people who skip "
        'the application process.',
        'Selected applicants receive an invitation after completing the application form. You receive full equity '
        'and advisory terms before accepting a place or paying.',
        'Equity applies to a qualifying company formed during the course or within 12 months after finishing. If '
        'no qualifying company is formed, the upfront amount is the total tuition and no equity is owed.',
    ),
}

REQUIREMENTS = {
    'heading': 'What you need to start',
    'intro': 'To start, you need three things.',
    'required_label': 'Required',
    'required': (
        'Be able to install and run an AI coding assistant.',
        'Budget US$20 to US$500 per month for the assistant and cloud services, separate from tuition.',
        'Make time to build regularly and test peer projects.',
    ),
    'recommended_label': 'Recommended',
    'recommended': ('Bring a product idea, a prototype or an unfinished project.',),
    'not_required_label': 'Not required',
    'not_required': (
        'Prior coding experience or the ability to read and change code.',
        'Running a project locally.',
        'Git or command-line experience.',
        'AI features in the product itself.',
    ),
    'closing': 'None of the items under Not required is an admission requirement.',
}

FAQ = {
    'heading': 'Frequently asked questions',
    'items': (
        {
            'question': 'Do I need to know how to code?',
            'answer': (
                "You don't need prior coding experience or the ability to read and change code. You do need to "
                'be able to install and run an AI coding assistant.'
            ),
        },
        {
            'question': 'Does my product need AI features?',
            'answer': "Your product doesn't need AI features. You use AI to help build it.",
        },
        {
            'question': 'How do I get a place?',
            'answer': (
                "Fill in the application form. Selected applicants receive an invitation after completing the "
                "form, and you get the full equity and advisory terms before accepting a place or paying. If you'd "
                'rather skip the application, you can enroll directly on Maven.'
            ),
        },
        {
            'question': 'Where are the course materials?',
            'answer': (
                'Checkout is on Maven. The course materials and communication are on AI Shipping Labs.'
            ),
        },
        {
            'question': 'Is this course part of DataTalks.Club?',
            'answer': (
                "No. This is Alexey's personal course, independent of DataTalks.Club. He founded DataTalks.Club "
                'and co-founded AI Shipping Labs.'
            ),
        },
        {
            'question': 'Do I get one-to-one coaching?',
            'answer': (
                "Private one-to-one coaching isn't included. Reviews happen in a group, and Alexey reviews every "
                'submitted midterm and final project in group office hours.'
            ),
        },
        {
            'question': 'Are the live sessions recorded?',
            'answer': (
                'The core teaching sessions are planned to be recorded. Access is confirmed before the course '
                'starts. Recording permissions for project reviews and guest sessions are agreed with participants.'
            ),
        },
        {
            'question': 'What if I never form a company?',
            'answer': (
                'If no qualifying company is formed during the course or within 12 months after finishing, the '
                'upfront amount is the total tuition and no equity is owed.'
            ),
        },
        {
            'question': 'Will I get customers or revenue?',
            'answer': "Customers and revenue aren't guaranteed.",
        },
        {
            'question': 'What if I need a refund?',
            'answer': 'Purchases are backed by the Maven Guarantee.',
        },
    ),
}

INSTRUCTOR_SECTION = {
    'heading': 'Your instructor',
    'bio': (
        "I'm Alexey Grigorev, and this is my personal course, independent of DataTalks.Club. I've run my own business for six years, launching communities, courses and "
        'products. I founded DataTalks.Club, co-founded AI Shipping Labs and created the Zoomcamp series and '
        'AI Engineering Buildcamp.'
    ),
    'profile_lead': 'Read more on ',
    'profile_link_text': 'my Maven profile',
    'profile_url': PROFILE_URL,
    'profile_tail': '.',
}

CLOSING = {
    'heading': f'{COHORT_NAME} starts on 11 January 2027',
    'body': 'Apply for one of the 20 places, or enroll directly on Maven.',
}
LAST_UPDATED = {'prefix': 'Last updated ', 'iso_date': '2026-12-14', 'date': '14 December 2026'}

HOME_BLOCK = {
    'eyebrow': 'Course',
    'heading': 'Build and launch a product with an AI coding assistant',
    'body': (
        'Product Shipping with AI is a live cohort course by Alexey Grigorev. It runs from 11 January to '
        '21 March 2027 and has 20 places by application.'
    ),
    'link_label': COURSE_LINK_LABEL,
}
ABOUT_BLOCK = {
    'heading': SHORT_NAME,
    'body': (
        'This live cohort course on building and launching a product with an AI coding assistant is run by '
        'Alexey Grigorev. Checkout is on Maven, and the course materials and communication are on AI Shipping '
        'Labs.'
    ),
    'link_label': COURSE_LINK_LABEL,
}
BLOG_LINK = {
    'sentence': 'Alexey Grigorev also teaches a live cohort course on building and launching a product with an '
                'AI coding assistant.',
    'link_label': COURSE_LINK_LABEL,
}
BLOCKS = {'home': HOME_BLOCK, 'about': ABOUT_BLOCK}


def build_hub_context():
    """Return the template context of the hub page."""
    return {
        'page_title': PAGE_TITLE,
        'meta_description': META_DESCRIPTION,
        'canonical_path': HUB_PATH,
        'hero': HERO,
        'audience': AUDIENCE,
        'cohort': COHORT,
        'modules': MODULES,
        'outputs': OUTPUTS,
        'price': PRICE,
        'requirements': REQUIREMENTS,
        'faq': FAQ,
        'instructor': INSTRUCTOR_SECTION,
        'closing': CLOSING,
        'last_updated': LAST_UPDATED,
    }


def course_block_context(placement):
    """Return the course block context for the ``home`` or ``about`` placement."""
    if placement not in BLOCKS:
        raise ValueError(f'Unknown course block placement: {placement!r}')
    return {'placement': placement, 'hub_url': HUB_PATH, **BLOCKS[placement]}


def blog_link_context():
    """Return the context of the compact course link used on the blog."""
    return {'hub_url': HUB_PATH, **BLOG_LINK}
