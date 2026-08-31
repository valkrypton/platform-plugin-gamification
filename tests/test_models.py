#!/usr/bin/env python
"""
Tests for the `platform-plugin-gamification` models module.
"""
import pytest
from django.contrib.auth import get_user_model
from opaque_keys.edx.keys import CourseKey

from gamification.models import Badge, BadgeAward, LearnerStreak, PointsBalance, RankingProfile

User = get_user_model()

COURSE_ID = CourseKey.from_string('course-v1:Org+Course+Run')


@pytest.fixture
def user(db):  # pylint: disable=unused-argument
    """A plain learner."""
    return User.objects.create_user(username='learner', password='pw')


@pytest.mark.django_db
class TestStaleFlag:
    """
    `stale` marks a row as belonging to a course the learner is no longer enrolled in --
    set by `receivers.handle_course_unenrollment_completed`, read by the v1 API views.
    """

    def test_badge_award_queryset_mark_stale(self, user):
        badge = Badge.objects.create(
            slug='first-step', name='First Step', trigger_rule=Badge.TriggerRule.FIRST_INTERACTION,
        )
        award = BadgeAward.objects.create(user=user, badge=badge, course_id=COURSE_ID)

        BadgeAward.objects.filter(pk=award.pk).mark_stale()

        award.refresh_from_db()
        assert award.stale is True

    def test_learner_streak_mark_stale_persists(self, user):
        streak = LearnerStreak.objects.create(user=user, course_id=COURSE_ID)
        streak.mark_stale()
        streak.refresh_from_db()
        assert streak.is_stale() is True

    def test_points_balance_mark_stale_persists(self, user):
        balance = PointsBalance.objects.create(user=user, course_id=COURSE_ID)
        balance.mark_stale()
        balance.refresh_from_db()
        assert balance.is_stale() is True

    def test_ranking_profile_mark_stale_persists(self, user):
        profile = RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01')
        profile.mark_stale()
        profile.refresh_from_db()
        assert profile.is_stale() is True
