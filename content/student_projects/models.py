"""Data types for the public showcase of student capstone projects.

Each entry is built only from what the learner published: the public GitHub
repository README, a public demo URL or Demo Day recording, published cohort
showcase notes, and the name shown on their course submission. No emails,
scores, or review text appear here.
"""
from dataclasses import dataclass, field

COURSE_SLUG = 'ai-buildcamp'
COURSE_NAME = 'AI Engineering Buildcamp'
COHORT_NAME = 'Cohort 4'
COURSE_URL = f'/courses/{COURSE_SLUG}'

COHORT_ORDER = (
    'Cohort 4',
    'Cohort 3',
    'Cohort 2',
    'Cohort 1',
)

LEGACY_COHORT_1_PROJECT_SLUGS = (
    'cybersecurity-disclosure-agent',
    'habit-builder-agent',
    'intelligent-email-agent',
    'user-satisfaction-analyst-agent',
)


@dataclass(frozen=True)
class Fact:
    value: str
    label: str


@dataclass(frozen=True)
class Screenshot:
    width: int
    height: int
    alt: str


@dataclass(frozen=True)
class StudentProject:
    slug: str
    title: str
    tagline: str
    author: str
    problem: str
    built: tuple
    how: tuple
    stack: tuple
    facts: tuple
    standout: str
    repo_url: str = ''
    demo_url: str = ''
    demo_label: str = 'Live demo'
    tags: tuple = field(default_factory=tuple)
    cohort: str = COHORT_NAME
    source: str = ''
    screenshot: Screenshot | None = None

    def get_absolute_url(self):
        return f'/student-projects/{self.slug}'

    @property
    def screenshot_path(self):
        cohort_directory = self.cohort.lower().replace(' ', '-')
        return f'images/student-projects/{cohort_directory}/{self.slug}.webp'
