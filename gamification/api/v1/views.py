"""
DRF views for the gamification v1 API -- see the API surface section of the design spec.

Every view requires an authenticated learner and reads/writes only that
learner's own state; nothing here accepts a ``user`` from the client. Auth
mirrors the standard Open edX combination: a JWT for service-to-service or
MFE-via-gateway calls, session auth for same-origin browser calls.
"""
from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone
from edx_rest_framework_extensions.auth.jwt.authentication import JwtAuthentication
from edx_rest_framework_extensions.auth.session.authentication import SessionAuthenticationAllowInactiveUser
from opaque_keys import InvalidKeyError
from opaque_keys.edx.keys import CourseKey
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from gamification import handles
from gamification.api.v1.serializers import (BadgeCatalogSerializer, LeaderboardSerializer, PointsSummarySerializer,
                                             RankingOptInRequestSerializer, RankingProfileSerializer, StreakSerializer)
from gamification.models import Badge, BadgeAward, LearnerStreak, PointsBalance, PointsEvent, RankingProfile

WEEK = timedelta(days=7)

# Leaderboard point bands are fixed-width buckets -- wide enough that two
# learners can't use an exact score to cross-reference and re-identify each
# other, per the design spec's privacy-safe ranking rules.
POINTS_BAND_WIDTH = 50

# The viewer's own position is shown as a percentile band, never a numeric
# rank, for the same reason. Ordered narrowest-first; the first threshold
# a learner's percentile falls at or under is their band.
PERCENTILE_BANDS = (
    (0.10, 'top 10%'),
    (0.25, 'top 25%'),
    (0.50, 'top 50%'),
    (1.00, 'bottom 50%'),
)

# Shown instead of a learner's normal gamification state once a
# COURSE_UNENROLLMENT_COMPLETED receiver has marked their row stale for this
# course (see receivers.handle_course_unenrollment_completed).
NOT_ENROLLED_MESSAGE = 'You are not currently enrolled in this course.'


def _parse_course_id(value):
    """Parse a course id from a request, or raise the 400 DRF expects for a bad one."""
    if not value:
        raise ValidationError({'course_id': 'This field is required.'})
    try:
        return CourseKey.from_string(value)
    except InvalidKeyError as exc:
        raise ValidationError({'course_id': 'Not a valid course id.'}) from exc


def _points_band(total_points):
    floor = (total_points // POINTS_BAND_WIDTH) * POINTS_BAND_WIDTH
    return f'{floor}-{floor + POINTS_BAND_WIDTH - 1}'


def _raise_if_stale(instance):
    """Raise the standard "not enrolled" error if unenrollment has marked ``instance`` stale."""
    if instance is not None and instance.is_stale():
        raise PermissionDenied(NOT_ENROLLED_MESSAGE)


def _percentile_band(rank, total):
    """``rank`` is the learner's 1-based position from the top of ``total`` balances."""
    if not rank or total <= 0:
        return None
    fraction = rank / total
    for threshold, label in PERCENTILE_BANDS:
        if fraction <= threshold:
            return label
    return PERCENTILE_BANDS[-1][1]


class GamificationAPIView(APIView):
    """Shared auth/permission setup for every endpoint in this API."""

    authentication_classes = (JwtAuthentication, SessionAuthenticationAllowInactiveUser)
    permission_classes = (IsAuthenticated,)


class PointsSummaryView(GamificationAPIView):
    """``GET /api/gamification/v1/points/summary`` -- total points and this week's delta."""
    serializer_class = PointsSummarySerializer

    def get(self, request):
        course_id = _parse_course_id(request.query_params.get('course_id'))

        balance = PointsBalance.objects.filter(user=request.user, course_id=course_id).first()
        _raise_if_stale(balance)
        total_points = balance.total_points if balance else 0

        # "This week" is a rolling 7 days, consistent with the daily caps in points.py
        # rather than a calendar week.
        week_points = PointsEvent.objects.filter(
            user=request.user, course_id=course_id, occurred_at__gte=timezone.now() - WEEK,
        ).aggregate(total=Sum('points'))['total'] or 0

        serializer = PointsSummarySerializer({'total_points': total_points, 'week_points': week_points})
        return Response(serializer.data)


class StreakView(GamificationAPIView):
    """``GET /api/gamification/v1/streak`` -- current streak, longest streak, last active date."""

    def get(self, request):
        course_id = _parse_course_id(request.query_params.get('course_id'))
        streak = LearnerStreak.objects.filter(user=request.user, course_id=course_id).first()
        _raise_if_stale(streak)
        if streak is None:
            data = {'current_streak': 0, 'longest_streak': 0, 'last_active_date': None}
        else:
            data = StreakSerializer(streak).data
        return Response(data)


class BadgesView(GamificationAPIView):
    """``GET /api/gamification/v1/badges`` -- earned and locked badges for the pilot catalog."""

    def get(self, request):
        course_id = _parse_course_id(request.query_params.get('course_id'))
        awards = BadgeAward.objects.filter(user=request.user, course_id=course_id)
        if awards.filter(stale=True).exists():
            raise PermissionDenied(NOT_ENROLLED_MESSAGE)
        awarded_at_by_badge_id = dict(awards.values_list('badge_id', 'created'))
        badges = [
            {
                'slug': badge.slug,
                'name': badge.name,
                'description': badge.description,
                'points_bonus': badge.points_bonus,
                'earned': badge.id in awarded_at_by_badge_id,
                'awarded_at': awarded_at_by_badge_id.get(badge.id),
            }
            for badge in Badge.objects.filter(is_active=True).order_by('id')
        ]
        serializer = BadgeCatalogSerializer(badges, many=True)
        return Response(serializer.data)


class LeaderboardView(GamificationAPIView):
    """
    ``GET /api/gamification/v1/leaderboard/{course_id}`` -- top handles + bands.

    Only visible to learners who have themselves opted in to ranking for
    this course: per the design spec, nobody sees a leaderboard without
    having agreed to appear on one.
    """

    def get(self, request, course_id):
        course_key = _parse_course_id(course_id)

        viewer_profile = RankingProfile.objects.filter(user=request.user, course_id=course_key).first()
        _raise_if_stale(viewer_profile)
        if viewer_profile is None or not viewer_profile.opted_in:
            raise PermissionDenied('Opt in to ranking for this course to view its leaderboard.')

        balances = list(PointsBalance.objects.filter(course_id=course_key).order_by('-total_points', 'id'))
        handle_by_user_id = dict(
            RankingProfile.objects.filter(course_id=course_key, opted_in=True).values_list('user_id', 'handle'),
        )

        entries = [
            {'handle': handle_by_user_id[balance.user_id], 'points_band': _points_band(balance.total_points)}
            for balance in balances
            if balance.user_id in handle_by_user_id
        ][:10]

        viewer_rank = next(
            (position for position, balance in enumerate(balances, start=1) if balance.user_id == request.user.id),
            None,
        )
        viewer_band = _percentile_band(viewer_rank, len(balances))

        serializer = LeaderboardSerializer({'entries': entries, 'viewer_band': viewer_band})
        return Response(serializer.data)


class RankingStatusView(GamificationAPIView):
    """``GET /api/gamification/v1/ranking/status`` -- the learner's own ranking state for one course."""

    def get(self, request):
        course_id = _parse_course_id(request.query_params.get('course_id'))
        profile = RankingProfile.objects.filter(user=request.user, course_id=course_id).first()
        _raise_if_stale(profile)
        if profile is None:
            data = {
                'course_id': str(course_id),
                'handle': None,
                'opted_in': False,
                'opted_in_at': None,
                'handle_generated_at': None,
                'handle_regenerated': False,
            }
        else:
            data = RankingProfileSerializer(profile).data
        return Response(data)


class RankingOptInView(GamificationAPIView):
    """``POST /api/gamification/v1/ranking/opt-in`` -- toggles opt-in; (re)generates the handle."""

    def post(self, request):
        body = RankingOptInRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        course_id = _parse_course_id(body.validated_data['course_id'])
        opted_in = body.validated_data['opted_in']
        regenerate_handle = body.validated_data['regenerate_handle']

        _raise_if_stale(RankingProfile.objects.filter(user=request.user, course_id=course_id).first())

        profile, _created = RankingProfile.objects.get_or_create(user=request.user, course_id=course_id)
        now = timezone.now()

        if not profile.handle:
            profile.handle = self._new_handle(course_id, exclude=profile)
            profile.handle_generated_at = now
        elif regenerate_handle:
            if profile.handle_regenerated:
                raise ValidationError({
                    'regenerate_handle': (
                        'The one allowed handle regeneration for this course has already been used.'
                    ),
                })
            profile.handle = self._new_handle(course_id, exclude=profile)
            profile.handle_generated_at = now
            profile.handle_regenerated = True

        if opted_in and not profile.opted_in:
            profile.opted_in_at = now
        profile.opted_in = opted_in

        profile.save()
        return Response(RankingProfileSerializer(profile).data)

    @staticmethod
    def _new_handle(course_id, *, exclude):
        """Generate a handle unique among this course's other ranking profiles."""
        return handles.generate_handle(
            is_taken=lambda candidate: RankingProfile.objects.filter(
                course_id=course_id, handle=candidate,
            ).exclude(pk=exclude.pk).exists(),
        )
