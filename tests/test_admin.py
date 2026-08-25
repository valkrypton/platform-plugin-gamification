"""
Tests for gamification/admin.py.
"""
import logging

import pytest
from django.contrib import admin as django_admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.test import RequestFactory

from gamification import admin
from gamification.models import BadgeAward, LearnerStreak, PointsBalance, PointsEvent, RankingProfile

User = get_user_model()

# Every table this app writes to itself, and so never expects a human to edit by hand.
READ_ONLY_ADMINS = [
    (PointsEvent, admin.PointsEventAdmin),
    (PointsBalance, admin.PointsBalanceAdmin),
    (LearnerStreak, admin.LearnerStreakAdmin),
    (BadgeAward, admin.BadgeAwardAdmin),
    (RankingProfile, admin.RankingProfileAdmin),
]


@pytest.fixture
def anonymous_request():
    """A bare request, sufficient for the mixin methods below since none of them inspect it."""
    request = RequestFactory().get('/admin/')
    request.user = AnonymousUser()
    return request


@pytest.mark.parametrize('model, admin_class', READ_ONLY_ADMINS)
def test_registered_with_django_admin(model, admin_class):
    """Every gamification model is registered under its dedicated ModelAdmin."""
    assert isinstance(django_admin.site._registry[model], admin_class)


@pytest.mark.parametrize('model, admin_class', READ_ONLY_ADMINS)
def test_system_computed_tables_cannot_be_edited_via_admin(model, admin_class, anonymous_request):
    """PointsEvent, PointsBalance, LearnerStreak, BadgeAward, and RankingProfile are browse-only."""
    model_admin = admin_class(model, django_admin.site)
    assert model_admin.has_add_permission(anonymous_request) is False
    assert model_admin.has_change_permission(anonymous_request) is False
    assert model_admin.has_delete_permission(anonymous_request) is False


def test_badge_catalog_is_editable():
    """Unlike every other table, the Badge catalog is meant to be edited in the admin."""
    assert not issubclass(admin.BadgeAdmin, admin.ReadOnlyAdminMixin)


@pytest.mark.django_db
class TestRankingProfileIdentityGate:
    """The `user` field is hidden from the admin unless `gamification.reveal_identity` is granted."""

    @pytest.fixture(autouse=True)
    def setup_users(self):
        """Give every test in this class a plain staff user and one holding `reveal_identity`."""
        self.model_admin = admin.RankingProfileAdmin(RankingProfile, django_admin.site)
        self.staff = User.objects.create_user(username='staff', password='pw', is_staff=True)
        self.revealer = User.objects.create_user(username='revealer', password='pw', is_staff=True)
        self.revealer.user_permissions.add(
            Permission.objects.get(codename='reveal_identity', content_type__app_label='gamification'),
        )

    def _request_for(self, user):
        request = RequestFactory().get('/admin/gamification/rankingprofile/')
        request.user = user
        return request

    def test_identity_hidden_without_permission(self):
        request = self._request_for(self.staff)
        assert 'user' not in self.model_admin.get_list_display(request)
        assert 'user' not in self.model_admin.get_fields(request)
        assert 'user__username' not in self.model_admin.get_search_fields(request)

    def test_identity_shown_with_reveal_permission(self):
        request = self._request_for(self.revealer)
        assert self.model_admin.get_list_display(request)[0] == 'user'
        assert self.model_admin.get_fields(request)[0] == 'user'
        assert 'user__username' in self.model_admin.get_search_fields(request)

    def test_reveal_is_audit_logged(self, caplog):
        with caplog.at_level(logging.INFO, logger='gamification.audit'):
            self.model_admin.get_list_display(self._request_for(self.revealer))
        assert any(
            'reveal_identity' in record.message and self.revealer.username in record.message
            for record in caplog.records
        )

    def test_no_permission_means_no_audit_log_entry(self, caplog):
        with caplog.at_level(logging.INFO, logger='gamification.audit'):
            self.model_admin.get_list_display(self._request_for(self.staff))
        assert not caplog.records
