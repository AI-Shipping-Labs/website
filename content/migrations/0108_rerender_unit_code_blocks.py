"""Re-render stored lesson HTML for the new code-block markup.

``Unit.body_html`` is rendered when a unit is saved, and content sync skips
units whose source did not change. Two renderer changes therefore reach
existing lessons only if their stored HTML is rebuilt:

- annotated code blocks now render as one container with aligned lines and
  attached notes;
- ``markdown`` fences that start with YAML frontmatter highlight that
  frontmatter as YAML.

Only units with one of those two kinds of block are touched. The live
renderer is imported on purpose (same trade-off as
``0045_backfill_workshop_rendered_html``): the historical model has no
rendering code. A unit whose annotations no longer validate keeps its stored
HTML instead of failing the deploy. The reverse is a no-op.
"""

from django.db import migrations
from django.db.models import Q


def rerender_unit_code_blocks(apps, schema_editor):
    from content.utils.code_annotations import (
        CodeAnnotationError,
        render_course_unit_body,
    )
    from content.utils.h1 import strip_leading_title_h1

    Unit = apps.get_model('cb_curriculum', 'Unit')
    units = Unit.objects.filter(
        Q(body__contains='code_annotations')
        | Q(body__contains='```markdown')
        | Q(body__contains='```md')
    ).only('id', 'title', 'body', 'body_html')

    updated = 0
    skipped = 0
    for unit in units.iterator():
        try:
            body_html = render_course_unit_body(
                strip_leading_title_h1(unit.body, unit.title)
            )
        except CodeAnnotationError:
            skipped += 1
            continue
        if body_html != unit.body_html:
            Unit.objects.filter(pk=unit.pk).update(body_html=body_html)
            updated += 1
    print(
        f'  [rerender_unit_code_blocks] updated {updated} units, '
        f'skipped {skipped} with invalid annotations',
        flush=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ('content', '0107_course_landing_blocks'),
        ('cb_curriculum', '0006_courseenrollment'),
    ]

    operations = [
        migrations.RunPython(
            rerender_unit_code_blocks,
            migrations.RunPython.noop,
        ),
    ]
