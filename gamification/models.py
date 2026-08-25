"""
Database models for gamification.

Field names and semantics here follow the approved design spec
("Learner points, streaks, badges & a privacy-safe ranking experience").
"""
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
    dedup_key = models.CharField(max_length=128, unique=True)

    class Meta:
        """Model metadata."""

        indexes = [
            models.Index(fields=['user', 'course_id', 'occurred_at']),
        ]

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<PointsEvent, user={self.user_id}, course={self.course_id}, {self.event_type}: {self.points:+d}>'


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

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'course_id')

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<LearnerStreak, user={self.user_id}, course={self.course_id}, current={self.current_streak}>'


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

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'course_id')
        verbose_name_plural = 'Points balances'

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<PointsBalance, user={self.user_id}, course={self.course_id}, total={self.total_points}>'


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

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'badge', 'course_id')

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<BadgeAward, user={self.user_id}, badge={self.badge_id}, course={self.course_id}>'


class RankingProfile(TimeStampedModel):
    """
    A learner's opt-in state and anonymized handle for privacy-safe ranking, per course run.

    Scoped to ``(user, course_id)`` -- never cross-course or platform-wide -- so a
    learner is never aggregated into a single trackable profile: the same learner's
    handle in one course carries no relationship to their handle in another.

    ``handle`` is always auto-generated ("{Adjective} {Animal} {number}") --
    never free text -- so it can never carry a real name or be used to
    impersonate someone. Unique per course, not globally, since scope is per
    course run. ``handle_regenerated`` enforces the one free regeneration the
    design spec allows -- see ``gamification.handles``. Opting out
    (``opted_in=False``) removes the learner from that course's leaderboard;
    the row itself is kept, not deleted, so the learner's own history
    survives an opt-out/opt-in cycle.

    .. pii: Stores a foreign key to the user and a self-chosen anonymized handle;
        the handle is deliberately non-identifying by construction.
    .. pii_types: id
    .. pii_retirement: local_api
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gamification_ranking_profiles',
    )
    course_id = CourseKeyField(max_length=255, db_index=True)
    handle = models.CharField(max_length=64)
    opted_in = models.BooleanField(default=False)
    opted_in_at = models.DateTimeField(null=True, blank=True)
    handle_generated_at = models.DateTimeField(null=True, blank=True)
    handle_regenerated = models.BooleanField(
        default=False,
        help_text='Whether this course\'s one allowed handle regeneration has already been used.',
    )

    class Meta:
        """Model metadata."""

        unique_together = ('user', 'course_id')
        constraints = [
            models.UniqueConstraint(fields=['course_id', 'handle'], name='unique_handle_per_course'),
        ]
        permissions = [
            ('reveal_identity', 'Can reveal the real identity behind a ranking handle'),
        ]

    def __str__(self):
        """Get a string representation of this model instance."""
        return f'<RankingProfile, user={self.user_id}, course={self.course_id}, opted_in={self.opted_in}>'
