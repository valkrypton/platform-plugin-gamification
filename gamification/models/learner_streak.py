from django.conf import settings
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.django.models import CourseKeyField


class LearnerStreak(TimeStampedModel):
    """
    A learner's current and longest daily active-learning streak in a course.

    Day boundary is UTC. Updated on every qualifying ``PointsEvent`` --
    see the streak-increment rule in the design spec.

    .. pii: Stores a foreign key to the user whose streak this is.
    .. pii_types: id
    .. pii_retirement: local_api
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gamification_streaks',
    )
    course_id = CourseKeyField(max_length=255, db_index=True)
    current_streak = models.PositiveIntegerField(default=0)
    longest_streak = models.PositiveIntegerField(default=0)
    last_active_date = models.DateField(null=True, blank=True)
    stale = models.BooleanField(default=False)

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'course_id')

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<LearnerStreak, user={self.user_id}, course={self.course_id}, current={self.current_streak}>'

    def mark_stale(self):
        self.stale = True
        self.save()

    def is_stale(self):
        return self.stale
