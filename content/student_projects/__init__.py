"""Public showcase of student capstone projects across Buildcamp cohorts."""
from urllib.parse import urlsplit

from .cohort1_part1 import COHORT_1_PART_1
from .cohort1_part2 import COHORT_1_PART_2
from .cohort2_part1 import COHORT_2_PART_1
from .cohort2_part2 import COHORT_2_PART_2
from .cohort3_part1 import COHORT_3_PART_1
from .cohort3_part2 import COHORT_3_PART_2
from .cohort3_part3 import COHORT_3_PART_3
from .cohort4 import COHORT_4_PART_1
from .cohort4_part2 import COHORT_4_PART_2
from .cohort4_part3 import COHORT_4_PART_3
from .models import (
    COHORT_NAME,
    COHORT_ORDER,
    COURSE_NAME,
    COURSE_SLUG,
    COURSE_URL,
    LEGACY_COHORT_1_PROJECT_SLUGS,
    Fact,
    StudentProject,
)

COHORT_3_PROJECTS = COHORT_3_PART_1 + COHORT_3_PART_2 + COHORT_3_PART_3
COHORT_2_PROJECTS = COHORT_2_PART_1 + COHORT_2_PART_2
COHORT_1_PROJECTS = COHORT_1_PART_1 + COHORT_1_PART_2
COHORT_4_PROJECTS = COHORT_4_PART_1 + COHORT_4_PART_2 + COHORT_4_PART_3

STUDENT_PROJECTS = (
    COHORT_4_PROJECTS
    + COHORT_3_PROJECTS
    + COHORT_2_PROJECTS
    + COHORT_1_PROJECTS
)

_PROJECTS_BY_SLUG = {p.slug: p for p in STUDENT_PROJECTS}


def normalize_repo_url(url):
    """Canonical repository key matching ``github.com/owner/repo`` across branches."""
    cleaned = (url or '').strip().rstrip('/')
    if not cleaned:
        return ''
    parts = urlsplit(cleaned)
    host = (parts.hostname or '').lower()
    segments = [seg for seg in parts.path.split('/') if seg]
    if host in ('github.com', 'www.github.com') and len(segments) >= 2:
        owner = segments[0].lower()
        repo = segments[1].lower()
        if repo.endswith('.git'):
            repo = repo[:-4]
        return f'github.com/{owner}/{repo}'
    return cleaned.lower()


def filter_opted_out_projects(projects, opted_out_repos):
    """Exclude showcase projects whose learner opted out of public sharing."""
    if not opted_out_repos:
        return projects
    visible = []
    for project in projects:
        repo_key = normalize_repo_url(project.repo_url)
        if repo_key and repo_key in opted_out_repos:
            continue
        visible.append(project)
    return tuple(visible)


def get_student_project(slug):
    return _PROJECTS_BY_SLUG.get(slug)


def get_projects_by_cohort(projects=None):
    """Return ordered list of (cohort_name, tuple_of_projects) groups."""
    source = STUDENT_PROJECTS
    if projects is not None:
        source = projects
    groups = []
    for cohort in COHORT_ORDER:
        items = []
        for project in source:
            if project.cohort == cohort:
                items.append(project)
        if items:
            groups.append((cohort, tuple(items)))
    return groups


def get_related_student_projects(project, limit=4, projects=None):
    """Return up to ``limit`` other projects, preferring the same cohort."""
    source = STUDENT_PROJECTS
    if projects is not None:
        source = projects
    same_cohort = []
    other_cohorts = []
    for candidate in source:
        if candidate.slug == project.slug:
            continue
        if candidate.cohort == project.cohort:
            same_cohort.append(candidate)
        else:
            other_cohorts.append(candidate)
    combined = same_cohort + other_cohorts
    return combined[:limit]


__all__ = [
    'COHORT_1_PROJECTS',
    'COHORT_2_PROJECTS',
    'COHORT_3_PROJECTS',
    'COHORT_4_PROJECTS',
    'COHORT_NAME',
    'COHORT_ORDER',
    'COURSE_NAME',
    'COURSE_SLUG',
    'COURSE_URL',
    'Fact',
    'LEGACY_COHORT_1_PROJECT_SLUGS',
    'STUDENT_PROJECTS',
    'StudentProject',
    'filter_opted_out_projects',
    'get_projects_by_cohort',
    'get_related_student_projects',
    'get_student_project',
    'normalize_repo_url',
]
