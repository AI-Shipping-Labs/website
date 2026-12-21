"""Publication consent for the public student-project showcase."""

from django.db.models import Q

from content.models.peer_review import ProjectSubmission
from content.student_projects import normalize_repo_url


def opted_out_repo_urls():
    """Normalized repository keys whose latest learner submission opted out."""
    rows = ProjectSubmission.objects.filter(
        Q(publish_opted_out_at__isnull=False)
        | Q(publish_consent=True, publish_consent_at__isnull=False),
    ).order_by('submitted_at', 'pk').values_list(
        'project_url', 'publish_consent', 'publish_opted_out_at',
    )
    opted_out = set()
    for project_url, publish_consent, publish_opted_out_at in rows:
        repo_key = normalize_repo_url(project_url)
        if not repo_key:
            continue
        if publish_consent:
            opted_out.discard(repo_key)
        elif publish_opted_out_at is not None:
            opted_out.add(repo_key)
    return opted_out
