"""
The gamification.enabled waffle flag.

This is the pilot's kill switch: everything the app does is gated behind
it, with a course-level override so it can be turned on for the pilot
cohort without a platform-wide rollout.

"""
from openedx.core.djangoapps.waffle_utils import CourseWaffleFlag

# .. toggle_name: gamification.enabled
# .. toggle_implementation: CourseWaffleFlag
# .. toggle_default: False
# .. toggle_description: Enables points, streaks, badges, and privacy-safe ranking for a course.
# .. toggle_use_cases: opt_in, open_edx
# .. toggle_creation_date: 2026-08-24
# .. toggle_target_removal_date: None
# .. toggle_tickets: n/a -- learner gamification pilot design spec
GAMIFICATION_ENABLED = CourseWaffleFlag('gamification.enabled', __name__)


def gamification_enabled_for_course(course_id):
    """Whether the gamification pilot is turned on for this course."""
    return GAMIFICATION_ENABLED.is_enabled(course_id)
