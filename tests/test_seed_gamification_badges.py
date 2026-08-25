"""
Tests for the seed_gamification_badges management command.
"""
import pytest
from django.core.management import call_command

from gamification.management.commands.seed_gamification_badges import PILOT_BADGES
from gamification.models import Badge


@pytest.mark.django_db
def test_creates_the_three_pilot_badges():
    call_command('seed_gamification_badges')

    assert Badge.objects.count() == 3
    slugs = set(Badge.objects.values_list('slug', flat=True))
    assert slugs == {'first-step', 'on-a-roll', 'finisher'}


@pytest.mark.django_db
def test_on_a_roll_has_the_streak_threshold_from_the_spec():
    call_command('seed_gamification_badges')

    badge = Badge.objects.get(slug='on-a-roll')
    assert badge.trigger_rule == Badge.TriggerRule.STREAK_THRESHOLD
    assert badge.trigger_value == 7
    assert badge.points_bonus == 100


@pytest.mark.django_db
def test_is_idempotent():
    call_command('seed_gamification_badges')
    call_command('seed_gamification_badges')

    assert Badge.objects.count() == 3


@pytest.mark.django_db
def test_does_not_clobber_an_admin_retuned_badge():
    """A reseed must never overwrite fields an admin has since changed."""
    call_command('seed_gamification_badges')

    badge = Badge.objects.get(slug='first-step')
    badge.points_bonus = 999
    badge.is_active = False
    badge.save()

    call_command('seed_gamification_badges')

    badge.refresh_from_db()
    assert badge.points_bonus == 999
    assert badge.is_active is False


@pytest.mark.django_db
def test_seed_data_matches_the_command_module_constant():
    """Sanity check that the fixture data itself is internally consistent."""
    assert {b['slug'] for b in PILOT_BADGES} == {'first-step', 'on-a-roll', 'finisher'}
