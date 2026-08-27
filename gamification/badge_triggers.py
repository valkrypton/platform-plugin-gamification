"""
Badge trigger evaluation.

Re-derives each active badge's condition from currently stored state and
awards anything newly satisfied. Safe to call repeatedly and from more than
one place -- ``BadgeAward``'s ``unique_together`` is the idempotency guard,
not this function.
"""
from abc import ABC, abstractmethod

from gamification.models import Badge

TriggerRule = Badge.TriggerRule

from gamification.models import PointsEvent, LearnerStreak


class BaseBadgeTriggerEvaluator(ABC):
    """Base class for Badge trigger evaluators."""

    @abstractmethod
    def is_satisfied(self, badge, user, course_id, *, is_passing):
        """Return whether ``badge``'s trigger condition is satisfied or not for a ``user``."""


class TriggerRegistry:
    """Registry mapping to a trigger rule trigger that evaluates it."""

    _evaluators: dict[str, type[BaseBadgeTriggerEvaluator]] = {}

    @classmethod
    def register(cls, trigger_rule: str):
        """Register a trigger rule for a decorated class"""

        def decorator(evaluator_class: type[BaseBadgeTriggerEvaluator]):
            if trigger_rule not in TriggerRule.values:
                raise ValueError(f"'{trigger_rule}' is not a valid trigger rule")
            cls._evaluators[trigger_rule] = evaluator_class
            return evaluator_class

        return decorator

    @classmethod
    def get_evaluator(cls, trigger_rule: str):
        evaluator_class = cls._evaluators.get(trigger_rule)
        return evaluator_class() if evaluator_class else None


@TriggerRegistry.register(TriggerRule.FIRST_INTERACTION)
class FirstInteractionEvaluator(BaseBadgeTriggerEvaluator):
    """Completed on learners first interaction with a course."""

    def is_satisfied(self, badge, user, course_id, *, is_passing):
        return PointsEvent.objects.filter(user=user, course_id=course_id).exclude(
            event_type=PointsEvent.EventType.BADGE_BONUS
        ).exists()


@TriggerRegistry.register(TriggerRule.STREAK_THRESHOLD)
class StreakThresholdEvaluator(BaseBadgeTriggerEvaluator):
    """Completed on learners streak thresholding."""

    def is_satisfied(self, badge, user, course_id, *, is_passing):
        if badge.trigger_rule is None:
            return False
        streak = LearnerStreak.objects.filter(user=user, course_id=course_id).first()
        return bool(streak) and streak.current_streak >= badge.trigger_value


@TriggerRegistry.register(TriggerRule.GRADE_PASSED)
class GradePassedEvaluator(BaseBadgeTriggerEvaluator):
    """Completed on learners grade passed."""

    def is_satisfied(self, badge, user, course_id, *, is_passing):
        return is_passing
