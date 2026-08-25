"""
Seed the pilot badge catalog.

Idempotent -- safe to run on every ``tutor local do initdb``. Only ever
creates a badge that's missing by slug; never overwrites one that already
exists, so an admin's own retuning through the Django admin (see the
"Rules are data, not code" framing in badges.py) survives a reseed.
"""
from django.core.management.base import BaseCommand

from gamification.models import Badge

TriggerRule = Badge.TriggerRule

# The three pilot badges from the design spec's "Pilot badges" section.
# `description` carries the learner-facing copy from the spec -- it's what
# the badges API (and eventually the MFE's badge case) surfaces as-is.
PILOT_BADGES = [
    {
        'slug': 'first-step',
        'name': 'First Step',
        'description': "You've taken your first step in {course}. Nice work -- keep it going.",
        'trigger_rule': TriggerRule.FIRST_INTERACTION,
        'trigger_value': None,
        'points_bonus': 25,
    },
    {
        'slug': 'on-a-roll',
        'name': 'On a Roll',
        'description': "7 days in a row. You're on a roll -- day 8 is waiting.",
        'trigger_rule': TriggerRule.STREAK_THRESHOLD,
        'trigger_value': 7,
        'points_bonus': 100,
    },
    {
        'slug': 'finisher',
        'name': 'Finisher',
        'description': "You finished {course}. That's the Finisher badge -- well earned.",
        'trigger_rule': TriggerRule.GRADE_PASSED,
        'trigger_value': None,
        'points_bonus': 250,
    },
]


class Command(BaseCommand):
    """Create the pilot badge catalog rows if they don't already exist."""

    help = 'Seed the three pilot badges (First Step, On a Roll, Finisher). Safe to run repeatedly.'

    def handle(self, *args, **options):
        for badge in PILOT_BADGES:
            _obj, created = Badge.objects.get_or_create(slug=badge['slug'], defaults=badge)
            verb = 'Created' if created else 'Already exists, left as-is'
            self.stdout.write(f"{verb}: {badge['slug']}")
