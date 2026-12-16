from django.db import models


class ProjectCriteriaSet(models.Model):
    course = models.ForeignKey(
        'cb_curriculum.Course', on_delete=models.CASCADE,
        related_name='project_criteria_sets',
    )
    slug = models.SlugField(max_length=100)
    title = models.CharField(max_length=200)
    criteria = models.JSONField()

    class Meta:
        ordering = ['title', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['course', 'slug'], name='project_criteria_set_course_slug_unique'),
        ]

    def __str__(self):
        return self.title
