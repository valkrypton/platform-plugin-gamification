from django.conf import settings
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.django.models import CourseKeyField


class PointsEvent(TimeStampedModel):
    """
    A single, append-only points award for one learner in one course.

    Rows here are never updated or deleted after creation -- ``PointsBalance``
    is the materialized total kept in sync from this ledger. ``dedup_key`` is
    what makes scoring idempotent: a retried request for the same underlying
    interaction (e.g. the same problem attempt) can never double-award.

    .. pii: Stores a foreign key to the user who triggered the event.
    .. pii_types: id
    .. pii_retirement: local_api
    """

    class EventType(models.TextChoices):
        """The scored interactions that feed the points ledger."""

        PROBLEM_FIRST_CORRECT = 'problem_first_correct', 'Problem attempt (first correct)'
        PROBLEM_REPEAT_CORRECT = 'problem_repeat_correct', 'Problem attempt (repeat correct)'
        VIDEO_COMPLETED = 'video_completed', 'Video completed (>=90% watched)'
        BLOCK_COMPLETED = 'block_completed', 'Unit or subsection completed'
        BADGE_BONUS = 'badge_bonus', 'Badge award bonus'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gamification_points_events',
    )
    course_id = CourseKeyField(max_length=255, db_index=True)
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    points = models.SmallIntegerField()
    occurred_at = models.DateTimeField()
    dedup_key = models.CharField(max_length=255, unique=True)

    class Meta:
        """Model metadata."""

        indexes = [
            models.Index(fields=['user', 'course_id', 'occurred_at']),
        ]

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<PointsEvent, user={self.user_id}, course={self.course_id}, {self.event_type}: {self.points:+d}>'
