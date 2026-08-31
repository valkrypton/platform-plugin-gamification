"""
Signal receivers that feed the points ledger and kick off async evaluation.

The design spec's event-collection table names four sources by their
tracking-log or Open edX Events identity. Two of them --
``problem_check`` and ``edx.completion.block_completion.changed`` -- are
tracking-log event *names*, not importable Django signals, so there's
nothing to `.connect()` to under those names directly. These receivers
attach to the Django-connectable signal that fires for the same underlying
interaction instead:

    spec event                               actual hook used here
    ----------------------------------------  ------------------------------------------------
    problem_check                             PROBLEM_WEIGHTED_SCORE_CHANGED (grades signals)
    edx.completion.block_completion.changed    post_save on completion.models.BlockCompletion
    COURSE_PASSING_STATUS_UPDATED              same (Open edX Event)
    CERTIFICATE_CREATED                        same (Open edX Event)

Points are written synchronously, in-process, right here -- that's cheap
and keeps the ledger's ``dedup_key`` uniqueness doing its job immediately.
Only streak and badge evaluation are pushed onto Celery (see tasks.py),
per the architecture in the design spec.
"""
from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.utils import timezone
from opaque_keys.edx.keys import CourseKey
from openedx_events.learning.data import CourseEnrollmentData

from gamification import points, tasks
from gamification.models import PointsEvent, BadgeAward, LearnerStreak, PointsBalance, RankingProfile
from gamification.toggles import gamification_enabled_for_course

User = get_user_model()

# Certificate statuses that count as "the learner has a certificate" for
# the Finisher badge's fallback trigger. `downloadable` is edx-platform's
# standard status for a generated, available certificate.
AWARDED_CERTIFICATE_STATUSES = {'downloadable'}


def connect_receivers():
    """
    Connect every receiver in this module to its signal.

    The imports below are deferred to inside this function -- rather than
    at module level -- so that ``gamification.apps`` can be imported (and
    this app's own tests can run) in an environment that doesn't have
    edx-platform's grades app, the completion library, or openedx_events
    installed, such as this repo's own standalone ``test_settings``.
    """
    from completion.models import BlockCompletion
    from lms.djangoapps.grades.signals.signals import PROBLEM_WEIGHTED_SCORE_CHANGED
    from openedx_events.learning.signals import CERTIFICATE_CREATED, COURSE_PASSING_STATUS_UPDATED, \
        COURSE_UNENROLLMENT_COMPLETED

    PROBLEM_WEIGHTED_SCORE_CHANGED.connect(
        handle_problem_weighted_score_changed, dispatch_uid='gamification.problem_score',
    )
    post_save.connect(
        handle_block_completion_changed, sender=BlockCompletion, dispatch_uid='gamification.block_completion',
    )
    COURSE_PASSING_STATUS_UPDATED.connect(
        handle_course_passing_status_updated, dispatch_uid='gamification.course_passed',
    )
    CERTIFICATE_CREATED.connect(
        handle_certificate_created, dispatch_uid='gamification.certificate_created',
    )
    COURSE_UNENROLLMENT_COMPLETED.connect(
        handle_course_unenrollment_completed, dispatch_uid='gamification.course_unenrollment_completed',
    )


def handle_problem_weighted_score_changed(sender, **kwargs):  # pylint: disable=unused-argument
    """Award points for a problem attempt that scored above zero."""
    if kwargs.get('score_deleted'):
        return
    weighted_earned = kwargs.get('weighted_earned') or 0
    if weighted_earned <= 0:
        return

    course_id = CourseKey.from_string(kwargs['course_id'])
    if not gamification_enabled_for_course(course_id):
        return

    user = User.objects.filter(pk=kwargs['user_id']).first()
    if user is None:
        return

    usage_id = kwargs['usage_id']
    occurred_at = kwargs.get('modified') or timezone.now()
    is_first = not PointsEvent.objects.filter(
        user=user, course_id=course_id, event_type=PointsEvent.EventType.PROBLEM_FIRST_CORRECT,
    ).exists()
    event_type = (
        PointsEvent.EventType.PROBLEM_FIRST_CORRECT if is_first
        else PointsEvent.EventType.PROBLEM_REPEAT_CORRECT
    )

    awarded = points.award_points(
        user=user,
        course_id=str(course_id),
        event_type=event_type,
        occurred_at=occurred_at,
        dedup_key=f'problem:{user.id}:{usage_id}:{occurred_at.isoformat()}',
    )
    if awarded is not None:
        tasks.process_learning_event.delay(user.id, str(course_id), occurred_at.isoformat())


def handle_block_completion_changed(sender, instance, **kwargs):  # pylint: disable=unused-argument
    """Award points when a video, unit, or subsection is fully completed."""
    if instance.completion < 1.0:
        return

    course_id = instance.context_key
    if not gamification_enabled_for_course(course_id):
        return

    if instance.block_type == 'video':
        event_type = PointsEvent.EventType.VIDEO_COMPLETED
    elif instance.block_type in ('vertical', 'sequential'):
        event_type = PointsEvent.EventType.BLOCK_COMPLETED
    else:
        return  # other block types don't score points in the pilot

    occurred_at = timezone.now()
    awarded = points.award_points(
        user=instance.user,
        course_id=course_id,
        event_type=event_type,
        occurred_at=occurred_at,
        dedup_key=f'completion:{instance.user_id}:{instance.block_key}:{instance.modified.isoformat()}',
    )
    if awarded is not None:
        tasks.process_learning_event.delay(instance.user_id, str(course_id), occurred_at.isoformat())


def handle_course_passing_status_updated(course_passing_status, **kwargs):  # pylint: disable=unused-argument
    """Queue the Finisher badge check once a learner passes a course."""
    if not course_passing_status.is_passing:
        return
    course_id = course_passing_status.course.course_key
    if not gamification_enabled_for_course(course_id):
        return
    tasks.process_course_passed.delay(course_passing_status.user.id, str(course_id))


def handle_certificate_created(certificate, **kwargs):  # pylint: disable=unused-argument
    """Queue the Finisher badge check as a fallback for courses that issue certificates."""
    if certificate.current_status not in AWARDED_CERTIFICATE_STATUSES:
        return
    course_id = certificate.course.course_key
    if not gamification_enabled_for_course(course_id):
        return
    tasks.process_course_passed.delay(certificate.user.id, str(course_id))


def handle_course_unenrollment_completed(enrollment: CourseEnrollmentData, **kwargs):  # pylint: disable=unused-argument
    """Mark a learner's gamification state for this course stale once they unenroll."""
    course_id = enrollment.course.course_key
    if not gamification_enabled_for_course(course_id):
        return
    user_id = enrollment.user.id

    # `.update()` rather than fetch-then-save: it's a no-op when the row doesn't exist yet
    # (a learner who unenrolls having never triggered points/streak/badge/ranking state),
    # and atomic when it does.
    BadgeAward.objects.filter(user=user_id, course_id=course_id).mark_stale()
    LearnerStreak.objects.filter(user=user_id, course_id=course_id).update(stale=True)
    PointsBalance.objects.filter(user=user_id, course_id=course_id).update(stale=True)
    RankingProfile.objects.filter(user=user_id, course_id=course_id).update(stale=True)
