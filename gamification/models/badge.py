from django.conf import settings
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.django.models import CourseKeyField


class Badge(TimeStampedModel):
    """
    The pilot badge catalog -- up to three rows for the pilot.

    ``trigger_rule`` is a small closed set rather than free-form code, so a
    future badge is a config row, not a deploy. ``trigger_value`` holds the
    one parameter some rules need (e.g. the streak length for
    ``STREAK_THRESHOLD``); it's unused by the other rules.

    .. no_pii:
    """

    class TriggerRule(models.TextChoices):
        """The closed set of ways a badge can be earned."""

        FIRST_INTERACTION = 'first_interaction', 'First scored or completion-bearing interaction'
        STREAK_THRESHOLD = 'streak_threshold', 'Current streak reaches a threshold'
        GRADE_PASSED = 'grade_passed', 'Course grade crosses the passing cutoff'

    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    trigger_rule = models.CharField(max_length=32, choices=TriggerRule.choices)
    trigger_value = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text='The threshold a trigger rule needs, e.g. 7 for a 7-day streak. Unused by rules that need none.',
    )
    points_bonus = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<Badge, {self.slug}>'


class BadgeAwardQuerySet(models.QuerySet):
    """Queryset helpers for bulk badge-award operations."""

    def mark_stale(self):
        self.update(stale=True)


class BadgeAward(TimeStampedModel):
    """
    Records that a learner has earned a badge in a course.

    The ``unique_together`` constraint is the idempotency guard for the
    award engine: a re-run or a race can never award the same badge twice.

    .. pii: Stores a foreign key to the user who earned the badge.
    .. pii_types: id
    .. pii_retirement: local_api
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gamification_badge_awards',
    )
    badge = models.ForeignKey(
        Badge,
        on_delete=models.PROTECT,
        related_name='awards',
    )
    course_id = CourseKeyField(max_length=255, db_index=True)
    stale = models.BooleanField(default=False)

    objects = BadgeAwardQuerySet.as_manager()

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'badge', 'course_id')

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<BadgeAward, user={self.user_id}, badge={self.badge_id}, course={self.course_id}>'

    def mark_stale(self):
        self.stale = True
        self.save()

    def is_stale(self):
        return self.stale
