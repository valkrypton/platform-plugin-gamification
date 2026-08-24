"""
Celery tasks for streak and badge evaluation.

Kept deliberately thin: points themselves are already written by the time
these run (see receivers.py) -- these tasks only update the streak and
re-evaluate badge triggers, which is the one part of the pipeline the
architecture pushes off the request/response cycle.
"""
from datetime import datetime

from celery import shared_task
from django.contrib.auth import get_user_model
from opaque_keys.edx.keys import CourseKey

from gamification import badges, streaks

User = get_user_model()


@shared_task(name='gamification.process_learning_event')
def process_learning_event(user_id, course_id_str, occurred_at_iso):
    """Update the learner's streak, then re-evaluate the first-interaction and streak badges."""
    user = User.objects.get(pk=user_id)
    course_id = CourseKey.from_string(course_id_str)
    occurred_at = datetime.fromisoformat(occurred_at_iso)
    streaks.update_streak(user, course_id, occurred_at)
    badges.evaluate_badges(user, course_id)


@shared_task(name='gamification.process_course_passed')
def process_course_passed(user_id, course_id_str):
    """Re-evaluate the Finisher badge once we know the learner has passed the course."""
    user = User.objects.get(pk=user_id)
    course_id = CourseKey.from_string(course_id_str)
    badges.evaluate_badges(user, course_id, is_passing=True)
