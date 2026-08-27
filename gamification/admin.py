"""
Django admin for gamification.

Everything here is browse-only, except the ``Badge`` catalog: the ledger,
balances, streaks, and badge awards are all system-computed (written only
by ``points.award_points``, ``streaks.update_streak``, and
``badges.evaluate_badges``), so the admin gives visibility into that state
without a second, competing way to edit it. ``Badge`` is config, not
computed state, so it's editable here -- adding, retiring, or re-tuning a
pilot badge is meant to be a data change, not a deploy.

``RankingProfile`` gets special handling: the ``user`` field is the only
thing in this whole app that can turn an anonymous leaderboard handle back
into a real identity, so per the design spec's privacy-safe ranking rules
it's hidden from the admin entirely unless the requesting staff user holds
the dedicated ``gamification.reveal_identity`` permission, and every such
reveal is logged.
"""
import logging

from django.contrib import admin

from gamification.models import Badge, BadgeAward, LearnerStreak, PointsBalance, PointsEvent, RankingProfile

audit_logger = logging.getLogger('gamification.audit')


class ReadOnlyAdminMixin:
    """
    A ModelAdmin mixin for tables this app never expects a human to edit by hand.

    Staff with the model's standard Django ``view`` permission can still
    browse and search; add/change/delete are switched off unconditionally
    so the admin can never become a second write path around the code in
    ``points.py``, ``streaks.py``, and ``badges_triggers.py``.
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):  # pylint: disable=unused-argument
        return False

    def has_delete_permission(self, request, obj=None):  # pylint: disable=unused-argument
        return False


@admin.register(PointsEvent)
class PointsEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """The append-only points ledger."""

    list_display = ('user', 'course_id', 'event_type', 'points', 'occurred_at')
    list_filter = ('event_type',)
    search_fields = ('user__username', 'user__email', 'course_id', 'dedup_key')
    date_hierarchy = 'occurred_at'
    ordering = ('-occurred_at',)


@admin.register(PointsBalance)
class PointsBalanceAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Materialized per-learner, per-course point totals."""

    list_display = ('user', 'course_id', 'total_points', 'modified')
    search_fields = ('user__username', 'user__email', 'course_id')
    ordering = ('-total_points',)


@admin.register(LearnerStreak)
class LearnerStreakAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Current and longest daily active-learning streak per learner, per course."""

    list_display = ('user', 'course_id', 'current_streak', 'longest_streak', 'last_active_date')
    search_fields = ('user__username', 'user__email', 'course_id')
    ordering = ('-current_streak',)


@admin.register(BadgeAward)
class BadgeAwardAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """Record of which learners have earned which badges, in which courses."""

    list_display = ('user', 'badge', 'course_id', 'created')
    list_filter = ('badge',)
    search_fields = ('user__username', 'user__email', 'course_id')
    ordering = ('-created',)


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    """The pilot badge catalog -- the one gamification table meant to be edited here."""

    list_display = ('slug', 'name', 'trigger_rule', 'trigger_value', 'points_bonus', 'is_active')
    list_filter = ('trigger_rule', 'is_active')
    search_fields = ('slug', 'name')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(RankingProfile)
class RankingProfileAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    """
    Opt-in state and anonymized handle for privacy-safe ranking.

    By default this shows only the handle and opt-in state -- exactly what
    a leaderboard itself shows. The ``user`` column and search-by-identity
    are added only for staff holding ``gamification.reveal_identity``, and
    granting that permission is the intended audit boundary: every listing
    or detail view that actually exposes an identity is logged through
    ``audit_logger`` so a reveal is always traceable to who did it and when.
    """

    list_display = ('handle', 'course_id', 'opted_in', 'opted_in_at', 'handle_generated_at')
    list_filter = ('opted_in',)
    search_fields = ('handle', 'course_id')

    def _can_reveal_identity(self, request):
        return request.user.has_perm('gamification.reveal_identity')

    def get_list_display(self, request):
        if self._can_reveal_identity(request):
            audit_logger.info(
                'gamification.reveal_identity: %s listed ranking profiles with identity shown',
                request.user.get_username(),
            )
            return ('user',) + self.list_display
        return self.list_display

    def get_search_fields(self, request):
        if self._can_reveal_identity(request):
            return self.search_fields + ('user__username', 'user__email')
        return self.search_fields

    def get_fields(self, request, obj=None):
        fields = ['handle', 'course_id', 'opted_in', 'opted_in_at', 'handle_generated_at']
        if self._can_reveal_identity(request):
            fields.insert(0, 'user')
        return fields

    # Every staff user with the model's standard `view` permission can browse handles
    # and opt-in state as-is; identity is the part gated separately, above.

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if self._can_reveal_identity(request):
            audit_logger.info(
                'gamification.reveal_identity: %s viewed the identity behind ranking profile pk=%s',
                request.user.get_username(), object_id,
            )
        return super().change_view(request, object_id, form_url, extra_context=extra_context)
