"""
The single agreed streak rule.

Day boundary is UTC -- agreed as the permanent boundary in the design spec,
not a pilot-only default.
"""
from datetime import timedelta

from gamification.models import LearnerStreak


def update_streak(user, course_id, occurred_at):
    """
    Apply the streak rule for one qualifying event.

    A missed calendar day resets the streak to 1 on the next qualifying
    event; a second event on the same day is a no-op; a consecutive day
    increments it. Returns the (possibly unchanged) ``LearnerStreak``.
    """
    day = occurred_at.date()
    streak, _created = LearnerStreak.objects.get_or_create(user=user, course_id=course_id)

    if streak.last_active_date == day:
        return streak  # already counted today

    if streak.last_active_date == day - timedelta(days=1):
        streak.current_streak += 1
    else:
        streak.current_streak = 1  # reset, or the learner's first day

    streak.longest_streak = max(streak.longest_streak, streak.current_streak)
    streak.last_active_date = day
    streak.save(update_fields=['current_streak', 'longest_streak', 'last_active_date', 'modified'])
    return streak
