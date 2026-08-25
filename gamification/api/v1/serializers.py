"""
DRF serializers for the gamification v1 API.
"""
from rest_framework import serializers

from gamification.models import Badge, LearnerStreak, RankingProfile


class PointsSummarySerializer(serializers.Serializer):
    """Total points and this week's delta -- see ``GET .../points/summary``."""

    total_points = serializers.IntegerField()
    week_points = serializers.IntegerField()


class StreakSerializer(serializers.ModelSerializer):
    """Current streak, longest streak, and last active date -- see ``GET .../streak``."""

    class Meta:
        model = LearnerStreak
        fields = ('current_streak', 'longest_streak', 'last_active_date')


class BadgeCatalogSerializer(serializers.ModelSerializer):
    """One badge from the pilot catalog, annotated with the requesting learner's own state."""

    earned = serializers.BooleanField()
    awarded_at = serializers.DateTimeField(allow_null=True)

    class Meta:
        model = Badge
        fields = ('slug', 'name', 'description', 'points_bonus', 'earned', 'awarded_at')


class LeaderboardEntrySerializer(serializers.Serializer):
    """One anonymized leaderboard row -- a handle and a point band, never an exact score."""

    handle = serializers.CharField()
    points_band = serializers.CharField()


class LeaderboardSerializer(serializers.Serializer):
    """The top handles for one course, plus the viewer's own position as a band."""

    entries = LeaderboardEntrySerializer(many=True)
    viewer_band = serializers.CharField(allow_null=True)


class RankingOptInRequestSerializer(serializers.Serializer):
    """Body of ``POST .../ranking/opt-in``."""

    course_id = serializers.CharField()
    opted_in = serializers.BooleanField()
    regenerate_handle = serializers.BooleanField(required=False, default=False)


class RankingProfileSerializer(serializers.ModelSerializer):
    """The learner's own ranking state for one course, returned after an opt-in change."""

    course_id = serializers.CharField()

    class Meta:
        model = RankingProfile
        fields = ('course_id', 'handle', 'opted_in', 'opted_in_at', 'handle_generated_at', 'handle_regenerated')
