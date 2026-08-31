from django.conf import settings
from django.db import models
from model_utils.models import TimeStampedModel
from opaque_keys.edx.django.models import CourseKeyField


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
    stale = models.BooleanField(default=False)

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

    def mark_stale(self):
        self.stale = True
        self.save()

    def is_stale(self):
        return self.stale
