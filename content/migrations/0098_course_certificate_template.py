from django.db import migrations, models


def assign_course_templates(apps, schema_editor):
    alias = schema_editor.connection.alias
    courses = apps.get_model('cb_curriculum', 'Course').objects.using(alias)
    extensions = apps.get_model('content', 'CourseExtension').objects.using(alias)
    assignments = (
        ('ai-buildcamp', 'ai-buildcamp-certificate'),
        ('aihero', 'ai-hero-certificate'),
    )
    for course_slug, template in assignments:
        course_id = courses.filter(slug=course_slug).values_list('pk', flat=True).first()
        if course_id is None:
            continue
        extensions.get_or_create(course_id=course_id, defaults={'certificate_template': template})
        extensions.filter(course_id=course_id, certificate_template='').update(certificate_template=template)


class Migration(migrations.Migration):
    dependencies = [('content', '0097_certificate_email_batch')]

    operations = [
        migrations.AddField(
            model_name='courseextension',
            name='certificate_template',
            field=models.SlugField(
                max_length=100, blank=True, default='', db_default='',
                help_text='Published Banner Generator template with a certificate PDF size.',
            ),
        ),
        migrations.RunPython(assign_course_templates, migrations.RunPython.noop),
    ]
