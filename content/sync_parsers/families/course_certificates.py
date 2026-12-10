"""Seed approved certificate assignments for freshly imported AISL courses."""

from content.models.course import CourseExtension

PUBLISHED_CERTIFICATE_TEMPLATES = {
    ('AI-Shipping-Labs/ai-buildcamp-course', 'ai-buildcamp'): 'ai-buildcamp-certificate',
    ('AI-Shipping-Labs/content', 'aihero'): 'ai-hero-certificate',
}


def assign_initial_certificate_template(course, repo_name):
    template = PUBLISHED_CERTIFICATE_TEMPLATES.get((repo_name, course.slug))
    if template is None:
        return
    CourseExtension.objects.get_or_create(course=course, defaults={'certificate_template': template})
    CourseExtension.objects.filter(course=course, certificate_template='').update(certificate_template=template)
