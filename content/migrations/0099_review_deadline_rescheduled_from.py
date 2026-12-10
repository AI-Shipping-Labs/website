from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('content', '0098_course_certificate_template')]

    operations = [
        migrations.AddField(
            model_name='courseproject',
            name='review_deadline_rescheduled_from',
            field=models.DateTimeField(null=True, blank=True, editable=False),
        ),
    ]
