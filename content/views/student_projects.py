"""Public showcase pages for student capstone projects."""
from django.http import Http404
from django.shortcuts import render
from django.templatetags.static import static

from content.student_projects import (
    COHORT_NAME,
    COURSE_NAME,
    COURSE_URL,
    STUDENT_PROJECTS,
    filter_opted_out_projects,
    get_projects_by_cohort,
    get_related_student_projects,
    get_student_project,
    normalize_repo_url,
)
from content.student_projects.visibility import opted_out_repo_urls
from integrations.config import site_base_url

_COURSE_CONTEXT = {
    'course_name': COURSE_NAME,
    'cohort_name': COHORT_NAME,
    'course_url': COURSE_URL,
}


BADGE_ALT = 'Built in AI Shipping Labs'
BADGE_WIDTH = 180
BADGE_HEIGHT = 40
# Unhashed static paths: WhiteNoise keeps the original filename next to the
# manifest-hashed copy, so these URLs stay stable for students' READMEs.
BADGE_SVG_PATH = '/static/images/badges/built-in-ai-shipping-labs.svg'
BADGE_PNG_PATH = '/static/images/badges/built-in-ai-shipping-labs.png'


def _badge_context(project):
    """Copy-paste badge snippets that link back to the project's own page."""
    base = site_base_url().rstrip('/')
    page_url = f'{base}{project.get_absolute_url()}'
    svg_url = f'{base}{BADGE_SVG_PATH}'
    png_url = f'{base}{BADGE_PNG_PATH}'
    return {
        'badge_alt': BADGE_ALT,
        'badge_page_url': page_url,
        'badge_svg_url': svg_url,
        'badge_png_url': png_url,
        'badge_preview_src': static('images/badges/built-in-ai-shipping-labs.svg'),
        'badge_width': BADGE_WIDTH,
        'badge_height': BADGE_HEIGHT,
        'badge_html': (
            f'<a href="{page_url}">'
            f'<img src="{svg_url}" alt="{BADGE_ALT}" '
            f'width="{BADGE_WIDTH}" height="{BADGE_HEIGHT}"></a>'
        ),
        'badge_markdown': f'[![{BADGE_ALT}]({svg_url})]({page_url})',
    }


def student_projects_list(request):
    visible_projects = filter_opted_out_projects(
        STUDENT_PROJECTS, opted_out_repo_urls(),
    )
    return render(request, 'content/student_projects_list.html', {
        'projects': visible_projects,
        'cohort_groups': get_projects_by_cohort(visible_projects),
        **_COURSE_CONTEXT,
    })


def student_project_detail(request, slug):
    project = get_student_project(slug)
    if project is None:
        raise Http404('Student project not found')
    opted_out = opted_out_repo_urls()
    repo_key = normalize_repo_url(project.repo_url)
    if repo_key and repo_key in opted_out:
        raise Http404('Student project not found')
    visible_projects = filter_opted_out_projects(STUDENT_PROJECTS, opted_out)
    others = get_related_student_projects(project, projects=visible_projects)
    return render(request, 'content/student_project_detail.html', {
        'project': project,
        'other_projects': others,
        **_badge_context(project),
        **_COURSE_CONTEXT,
        'cohort_name': project.cohort,
    })
