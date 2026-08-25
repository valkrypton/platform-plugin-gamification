"""
Tests for gamification/handles.py.
"""
import re

import pytest

from gamification import handles

HANDLE_RE = re.compile(r'^[A-Za-z]+ [A-Za-z]+ \d{2}$')


def test_generated_handle_matches_the_spec_format():
    """"{Adjective} {Animal} {2-digit number}" -- never free text."""
    handle = handles.generate_handle(is_taken=lambda candidate: False)
    assert HANDLE_RE.match(handle)


def test_retries_past_a_taken_candidate():
    """A collision on the first try doesn't stop generation -- it just tries again."""
    seen = set()

    def is_taken(candidate):
        if candidate not in seen and len(seen) == 0:
            seen.add(candidate)
            return True  # force exactly one collision
        return False

    handle = handles.generate_handle(is_taken=is_taken)
    assert HANDLE_RE.match(handle)


def test_gives_up_after_max_attempts():
    """If every candidate is taken, generation fails loudly rather than looping forever."""
    with pytest.raises(RuntimeError):
        handles.generate_handle(is_taken=lambda candidate: True)
