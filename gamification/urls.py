"""
URLs for gamification.

Mounted at ``api/gamification/`` inside the LMS via the ``plugin_app`` URL
config in ``apps.py`` -- these patterns supply the ``v1/...`` suffix. See
the API surface section of the design spec for the full path list.
"""
from django.urls import path

from gamification.api.v1 import views

app_name = 'gamification'

urlpatterns = [
    path('v1/points/summary', views.PointsSummaryView.as_view(), name='points-summary'),
    path('v1/streak', views.StreakView.as_view(), name='streak'),
    path('v1/badges', views.BadgesView.as_view(), name='badges'),
    path('v1/leaderboard/<str:course_id>', views.LeaderboardView.as_view(), name='leaderboard'),
    path('v1/ranking/status', views.RankingStatusView.as_view(), name='ranking-status'),
    path('v1/ranking/opt-in', views.RankingOptInView.as_view(), name='ranking-opt-in'),
]
