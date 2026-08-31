from django.conf import settings
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.django.models import CourseKeyField


class PointsBalance(TimeStampedModel):
    """
    A learner's materialized point total in a course.

    Kept in sync from ``PointsEvent`` -- this is the table the dashboard
    and API actually read on every page load, so it never has to sum the
    ledger live.

    .. pii: Stores a foreign key to the user whose balance this is.
    .. pii_types: id
    .. pii_retirement: local_api
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gamification_points_balances',
    )
    course_id = CourseKeyField(max_length=255, db_index=True)
    total_points = models.PositiveIntegerField(default=0)
    stale = models.BooleanField(default=False)

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'course_id')
        verbose_name_plural = 'Points balances'

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<PointsBalance, user={self.user_id}, course={self.course_id}, total={self.total_points}>'

    def mark_stale(self):
        self.stale = True
        self.save()

    def is_stale(self):
        return self.stale
