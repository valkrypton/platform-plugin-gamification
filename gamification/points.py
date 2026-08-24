"""
Point values, daily caps, and the single entry point for awarding points.

Values mirror the Points model table in the design spec. Nothing else in
this app should create a ``PointsEvent`` or touch ``PointsBalance``
directly -- go through :func:`award_points` so idempotency and the daily
caps are enforced in exactly one place.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Sum

from gamification.models import PointsBalance, PointsEvent

EventType = PointsEvent.EventType

# Point value for each event type.
POINTS = {
    EventType.PROBLEM_FIRST_CORRECT: 5,
    EventType.PROBLEM_REPEAT_CORRECT: 1,
    EventType.VIDEO_COMPLETED: 5,
    EventType.BLOCK_COMPLETED: 10,
    # BADGE_BONUS has no fixed value -- it's always passed explicitly,
    # taken from the awarding Badge's own points_bonus field.
}

# Event types that share one daily cap. A problem's first-correct and
# repeat-correct points both count against the same pool, per the spec.
CAP_GROUPS = {
    EventType.PROBLEM_FIRST_CORRECT: 'problem',
    EventType.PROBLEM_REPEAT_CORRECT: 'problem',
    EventType.VIDEO_COMPLETED: 'video',
    # BLOCK_COMPLETED and BADGE_BONUS are uncapped -- absent here on purpose.
}

DAILY_CAPS = {
    'problem': 50,
    'video': 30,
}


def award_points(*, user, course_id, event_type, occurred_at, dedup_key, points=None):
    """
    Record a points event and update the learner's balance, exactly once.

    Returns the created ``PointsEvent``, or ``None`` if ``dedup_key`` was
    already recorded (a retried request for the same interaction) or the
    event type's daily cap was already reached for that learner and day.
    """
    if points is None:
        points = POINTS[event_type]

    cap_group = CAP_GROUPS.get(event_type)

    with transaction.atomic():
        if cap_group is not None and not _under_daily_cap(user, course_id, cap_group, occurred_at):
            return None

        try:
            event = PointsEvent.objects.create(
                user=user,
                course_id=course_id,
                event_type=event_type,
                points=points,
                occurred_at=occurred_at,
                dedup_key=dedup_key,
            )
        except IntegrityError:
            # dedup_key already recorded -- this exact interaction was already scored.
            return None

        balance, _created = PointsBalance.objects.get_or_create(user=user, course_id=course_id)
        PointsBalance.objects.filter(pk=balance.pk).update(total_points=F('total_points') + points)

        return event


def _under_daily_cap(user, course_id, cap_group, occurred_at):
    """Whether awarding another point in this cap group would still respect the daily cap."""
    day_start = occurred_at.replace(hour=0, minute=0, second=0, microsecond=0)
    event_types = [event_type for event_type, group in CAP_GROUPS.items() if group == cap_group]
    awarded_today = PointsEvent.objects.filter(
        user=user,
        course_id=course_id,
        event_type__in=event_types,
        occurred_at__gte=day_start,
        occurred_at__lt=day_start + timedelta(days=1),
    ).aggregate(total=Sum('points'))['total'] or 0
    return awarded_today < DAILY_CAPS[cap_group]
