from django.db import transaction
from django.utils import timezone

from gamification import points
from gamification.badge_triggers import TriggerRegistry
from gamification.models import Badge, BadgeAward, PointsEvent


def evaluate_badges(user, course_id, *, is_passing=False):
    """
    Check every active badge's trigger against the learner's current state.

    ``is_passing`` is supplied by the caller for the ``GRADE_PASSED`` rule
    only. Whether a learner has passed a course is not is app's state, so
    it can't be re-derived here the way a streak or a first interaction can.
    See ``receivers.handle_course_passing_status_updated`` and
    ``receivers.handle_certificate_created``, the only two callers that
    ever pass ``is_passing=True``.
    """
    for badge in Badge.objects.filter(is_active=True):
        if _is_satisfied(badge, user, course_id, is_passing=is_passing):
            _maybe_award(badge, user, course_id)


def _is_satisfied(badge, user, course_id, *, is_passing):
    evaluator = TriggerRegistry.get_evaluator(badge.trigger_rule)
    return bool(evaluator) and evaluator.is_satisfied(badge, user, course_id, is_passing=is_passing)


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
