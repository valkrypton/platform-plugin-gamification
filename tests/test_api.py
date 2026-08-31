"""
Tests for the gamification v1 REST API.
"""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from opaque_keys.edx.keys import CourseKey
from rest_framework.test import APIClient

from gamification.models import Badge, BadgeAward, LearnerStreak, PointsBalance, PointsEvent, RankingProfile

User = get_user_model()

COURSE_ID = CourseKey.from_string('course-v1:Org+Course+Run')
OTHER_COURSE_ID = CourseKey.from_string('course-v1:Org+Other+Run')


@pytest.fixture
def api_client():
    """A DRF test client, unauthenticated by default."""
    return APIClient()


@pytest.fixture
def user(db):  # pylint: disable=unused-argument
    """A plain learner, with no gamification state of their own yet."""
    return User.objects.create_user(username='learner', password='pw')


@pytest.mark.django_db
class TestAuthRequired:
    """Every endpoint requires an authenticated learner."""

    @pytest.mark.parametrize('method, url_name, kwargs', [
        ('get', 'points-summary', {}),
        ('get', 'streak', {}),
        ('get', 'badges', {}),
        ('get', 'ranking-status', {}),
        ('post', 'ranking-opt-in', {}),
        ('get', 'leaderboard', {'course_id': str(COURSE_ID)}),
    ])
    def test_anonymous_request_is_rejected(self, api_client, method, url_name, kwargs):
        response = getattr(api_client, method)(reverse(url_name, kwargs=kwargs))
        assert response.status_code in (401, 403)


@pytest.mark.django_db
class TestPointsSummaryView:
    """`GET /v1/points/summary`."""

    def test_requires_course_id(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'))
        assert response.status_code == 400

    def test_rejects_invalid_course_id(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': 'not-a-course-id'})
        assert response.status_code == 400

    def test_zero_when_no_balance_yet(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data == {'total_points': 0, 'week_points': 0}

    def test_total_and_week_delta(self, api_client, user):
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=42)
        now = timezone.now()
        PointsEvent.objects.create(
            user=user, course_id=COURSE_ID, event_type=PointsEvent.EventType.VIDEO_COMPLETED,
            points=5, occurred_at=now, dedup_key='recent',
        )
        PointsEvent.objects.create(
            user=user, course_id=COURSE_ID, event_type=PointsEvent.EventType.VIDEO_COMPLETED,
            points=5, occurred_at=now - timedelta(days=10), dedup_key='old',
        )

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': str(COURSE_ID)})

        assert response.data == {'total_points': 42, 'week_points': 5}

    def test_scoped_to_course(self, api_client, user):
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=10)
        PointsBalance.objects.create(user=user, course_id=OTHER_COURSE_ID, total_points=999)

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': str(COURSE_ID)})

        assert response.data['total_points'] == 10


@pytest.mark.django_db
class TestStreakView:
    """`GET /v1/streak`."""

    def test_zero_when_no_streak_yet(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('streak'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data == {'current_streak': 0, 'longest_streak': 0, 'last_active_date': None}

    def test_returns_existing_streak(self, api_client, user):
        LearnerStreak.objects.create(
            user=user, course_id=COURSE_ID, current_streak=3, longest_streak=5,
            last_active_date=timezone.now().date(),
        )

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('streak'), {'course_id': str(COURSE_ID)})

        assert response.data['current_streak'] == 3
        assert response.data['longest_streak'] == 5


@pytest.mark.django_db
class TestBadgesView:
    """`GET /v1/badges`."""

    def test_earned_and_locked(self, api_client, user):
        earned_badge = Badge.objects.create(
            slug='first-step', name='First Step',
            trigger_rule=Badge.TriggerRule.FIRST_INTERACTION, points_bonus=25,
        )
        Badge.objects.create(
            slug='on-a-roll', name='On a Roll',
            trigger_rule=Badge.TriggerRule.STREAK_THRESHOLD, trigger_value=7, points_bonus=100,
        )
        Badge.objects.create(
            slug='retired', name='Retired',
            trigger_rule=Badge.TriggerRule.GRADE_PASSED, points_bonus=250, is_active=False,
        )
        BadgeAward.objects.create(user=user, badge=earned_badge, course_id=COURSE_ID)

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('badges'), {'course_id': str(COURSE_ID)})

        assert response.status_code == 200
        by_slug = {entry['slug']: entry for entry in response.data}
        assert set(by_slug) == {'first-step', 'on-a-roll'}  # the inactive badge never appears
        assert by_slug['first-step']['earned'] is True
        assert by_slug['first-step']['awarded_at'] is not None
        assert by_slug['on-a-roll']['earned'] is False
        assert by_slug['on-a-roll']['awarded_at'] is None


@pytest.mark.django_db
class TestLeaderboardView:
    """`GET /v1/leaderboard/{course_id}`."""

    def test_requires_viewer_to_have_opted_in(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('leaderboard', args=[str(COURSE_ID)]))
        assert response.status_code == 403

    def test_only_opted_in_handles_are_shown(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True)
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=80)

        opted_in_other = User.objects.create_user(username='opted-in-other', password='pw')
        RankingProfile.objects.create(
            user=opted_in_other, course_id=COURSE_ID, handle='Bold Otter 02', opted_in=True,
        )
        PointsBalance.objects.create(user=opted_in_other, course_id=COURSE_ID, total_points=120)

        opted_out = User.objects.create_user(username='opted-out', password='pw')
        RankingProfile.objects.create(user=opted_out, course_id=COURSE_ID, handle='Sunny Wolf 03', opted_in=False)
        PointsBalance.objects.create(user=opted_out, course_id=COURSE_ID, total_points=500)

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('leaderboard', args=[str(COURSE_ID)]))

        assert response.status_code == 200
        handles_shown = {entry['handle'] for entry in response.data['entries']}
        assert handles_shown == {'Quiet Falcon 01', 'Bold Otter 02'}
        assert 'Sunny Wolf 03' not in handles_shown  # opted out -- never shown, even with the top score

        # Viewer has the lowest of the three balances, so their own band reflects the
        # opted-out learner's score even though that learner's handle stays hidden.
        assert response.data['viewer_band'] == 'bottom 50%'

    def test_leaderboard_never_exposes_a_raw_score(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True)
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=463)

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('leaderboard', args=[str(COURSE_ID)]))

        entry = response.data['entries'][0]
        assert entry['points_band'] == '450-499'
        assert 'total_points' not in entry
        assert '463' not in str(response.data)

    def test_scoped_to_course(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True)
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=10)
        # Opted in for a *different* course -- must not leak into this course's leaderboard.
        RankingProfile.objects.create(user=user, course_id=OTHER_COURSE_ID, handle='Bold Otter 02', opted_in=True)
        PointsBalance.objects.create(user=user, course_id=OTHER_COURSE_ID, total_points=999)

        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('leaderboard', args=[str(COURSE_ID)]))

        assert [entry['handle'] for entry in response.data['entries']] == ['Quiet Falcon 01']


@pytest.mark.django_db
class TestRankingStatusView:
    """`GET /v1/ranking/status`."""

    def test_requires_course_id(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'))
        assert response.status_code == 400

    def test_opted_out_defaults_when_no_profile_yet(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data == {
            'course_id': str(COURSE_ID),
            'handle': None,
            'opted_in': False,
            'opted_in_at': None,
            'handle_generated_at': None,
            'handle_regenerated': False,
        }

    def test_returns_existing_profile(self, api_client, user):
        RankingProfile.objects.create(
            user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True,
            handle_regenerated=True,
        )
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data['handle'] == 'Quiet Falcon 01'
        assert response.data['opted_in'] is True
        assert response.data['handle_regenerated'] is True

    def test_scoped_to_course(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(OTHER_COURSE_ID)})
        assert response.data['opted_in'] is False
        assert response.data['handle'] is None


@pytest.mark.django_db
class TestRankingOptInView:
    """`POST /v1/ranking/opt-in`."""

    def test_requires_valid_course_id(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.post(
            reverse('ranking-opt-in'), {'course_id': 'nope', 'opted_in': True}, format='json',
        )
        assert response.status_code == 400

    def test_requires_opted_in_field(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.post(reverse('ranking-opt-in'), {'course_id': str(COURSE_ID)}, format='json')
        assert response.status_code == 400

    def test_first_opt_in_generates_a_handle(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.post(
            reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': True}, format='json',
        )

        assert response.status_code == 200
        assert response.data['opted_in'] is True
        assert response.data['handle']
        assert response.data['opted_in_at'] is not None
        assert RankingProfile.objects.get(user=user, course_id=COURSE_ID).handle_regenerated is False

    def test_opting_out_keeps_the_handle(self, api_client, user):
        api_client.force_authenticate(user=user)
        api_client.post(reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': True}, format='json')

        response = api_client.post(
            reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': False}, format='json',
        )

        assert response.status_code == 200
        assert response.data['opted_in'] is False
        assert response.data['handle']  # kept, not cleared -- it's the learner's own history

    def test_one_free_regeneration_then_blocked(self, api_client, user):
        api_client.force_authenticate(user=user)
        api_client.post(reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': True}, format='json')

        regenerated = api_client.post(
            reverse('ranking-opt-in'),
            {'course_id': str(COURSE_ID), 'opted_in': True, 'regenerate_handle': True},
            format='json',
        )
        assert regenerated.status_code == 200
        profile = RankingProfile.objects.get(user=user, course_id=COURSE_ID)
        assert profile.handle_regenerated is True

        blocked = api_client.post(
            reverse('ranking-opt-in'),
            {'course_id': str(COURSE_ID), 'opted_in': True, 'regenerate_handle': True},
            format='json',
        )
        assert blocked.status_code == 400
        assert RankingProfile.objects.get(user=user, course_id=COURSE_ID).handle == profile.handle

    def test_scoped_to_course(self, api_client, user):
        api_client.force_authenticate(user=user)
        api_client.post(reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': True}, format='json')

        response = api_client.post(
            reverse('ranking-opt-in'), {'course_id': str(OTHER_COURSE_ID), 'opted_in': True}, format='json',
        )

        assert response.status_code == 200
        assert RankingProfile.objects.filter(user=user).count() == 2
        first_handle = RankingProfile.objects.get(user=user, course_id=COURSE_ID).handle
        second_handle = RankingProfile.objects.get(user=user, course_id=OTHER_COURSE_ID).handle
        assert first_handle != second_handle


@pytest.mark.django_db
class TestNotEnrolledWhenStale:
    """
    Every endpoint reports "not enrolled" instead of its usual data once its row is stale.

    A row only goes stale via ``receivers.handle_course_unenrollment_completed`` after a
    ``COURSE_UNENROLLMENT_COMPLETED`` event; these tests set the flag directly to isolate
    the view behavior from that receiver.
    """

    def test_points_summary(self, api_client, user):
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=42, stale=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 403
        assert response.data['detail'] == 'You are not currently enrolled in this course.'

    def test_streak(self, api_client, user):
        LearnerStreak.objects.create(user=user, course_id=COURSE_ID, current_streak=3, stale=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('streak'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 403

    def test_badges(self, api_client, user):
        badge = Badge.objects.create(
            slug='first-step', name='First Step', trigger_rule=Badge.TriggerRule.FIRST_INTERACTION,
        )
        BadgeAward.objects.create(user=user, badge=badge, course_id=COURSE_ID, stale=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('badges'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 403

    def test_leaderboard(self, api_client, user):
        RankingProfile.objects.create(
            user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True, stale=True,
        )
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('leaderboard', args=[str(COURSE_ID)]))
        assert response.status_code == 403
        assert response.data['detail'] == 'You are not currently enrolled in this course.'

    def test_ranking_status(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', stale=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 403

    def test_ranking_opt_in(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', stale=True)
        api_client.force_authenticate(user=user)
        response = api_client.post(
            reverse('ranking-opt-in'), {'course_id': str(COURSE_ID), 'opted_in': True}, format='json',
        )
        assert response.status_code == 403

    def test_other_courses_are_unaffected(self, api_client, user):
        """Going stale in one course must not affect a learner's state in another."""
        PointsBalance.objects.create(user=user, course_id=COURSE_ID, total_points=42, stale=True)
        PointsBalance.objects.create(user=user, course_id=OTHER_COURSE_ID, total_points=7)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('points-summary'), {'course_id': str(OTHER_COURSE_ID)})
        assert response.status_code == 200
        assert response.data['total_points'] == 7
