"""
Badge trigger evaluation.

Re-derives each active badge's condition from currently stored state and
awards anything newly satisfied. Safe to call repeatedly and from more than
one place -- ``BadgeAward``'s ``unique_together`` is the idempotency guard,
not this function.
"""
from django.db import transaction
from django.utils import timezone

from gamification import points
from gamification.models import Badge, BadgeAward, LearnerStreak, PointsEvent

TriggerRule = Badge.TriggerRule


def evaluate_badges(user, course_id, *, is_passing=False):
    """
    Check every active badge's trigger against the learner's current state.

    ``is_passing`` is supplied by the caller for the ``GRADE_PASSED`` rule
    only -- whether a learner has passed a course isn't state this app
    stores itself, so it can't be re-derived here the way a streak or a
    first interaction can. See ``receivers.handle_course_passing_status_updated``
    and ``receivers.handle_certificate_created``, the only two callers that
    ever pass ``is_passing=True``.
    """
    for badge in Badge.objects.filter(is_active=True):
        if _is_satisfied(badge, user, course_id, is_passing=is_passing):
            _maybe_award(badge, user, course_id)


def _is_satisfied(badge, user, course_id, *, is_passing):
    if badge.trigger_rule == TriggerRule.FIRST_INTERACTION:
        return PointsEvent.objects.filter(user=user, course_id=course_id).exclude(
            event_type=PointsEvent.EventType.BADGE_BONUS,
        ).exists()

    if badge.trigger_rule == TriggerRule.STREAK_THRESHOLD:
        if badge.trigger_value is None:
            return False
        streak = LearnerStreak.objects.filter(user=user, course_id=course_id).first()
        return bool(streak) and streak.current_streak >= badge.trigger_value

    if badge.trigger_rule == TriggerRule.GRADE_PASSED:
        return is_passing

    return False


def _maybe_award(badge, user, course_id):
    """Award ``badge`` to ``user`` in ``course_id``, unless they already have it."""
    with transaction.atomic():
        _award, created = BadgeAward.objects.get_or_create(user=user, badge=badge, course_id=course_id)
        if created and badge.points_bonus:
            points.award_points(
                user=user,
                course_id=course_id,
                event_type=PointsEvent.EventType.BADGE_BONUS,
                occurred_at=timezone.now(),
                dedup_key=f'badge:{user.id}:{badge.slug}:{course_id}',
                points=badge.points_bonus,
            )
