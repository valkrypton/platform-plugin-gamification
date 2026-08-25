"""
Tests for gamification.points.
"""
from gamification.models import PointsEvent


class TestDedupKeyLength:
    """
    Real block/usage keys are long -- dedup_key must have room for them.

    sqlite (this repo's test backend) doesn't enforce CharField max_length,
    so a too-long dedup_key never fails a test here -- it only fails against
    a real MySQL-backed devstack (see CLAUDE.md's Gotchas). This test checks
    the length invariant directly instead of relying on the database to catch it.
    """

    def test_a_realistic_completion_dedup_key_fits(self):
        # A real course-scoped block usage key, taken from an actual failure:
        # "Data too long for column 'dedup_key'" against a live MySQL devstack,
        # for gamification.receivers.handle_block_completion_changed's dedup_key.
        block_key = 'block-v1:OpenedX+DemoX+DemoCourse+type@video+block@078de40d92a54047b951a2e7a8e2a348'
        dedup_key = f'completion:4:{block_key}:2026-08-25T14:48:54.630016+00:00'
        max_length = PointsEvent._meta.get_field('dedup_key').max_length
        assert len(dedup_key) <= max_length
