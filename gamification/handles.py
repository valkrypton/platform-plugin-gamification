"""
Auto-generated, anonymized handles for privacy-safe ranking.

Every handle is ``"{Adjective} {Animal} {2-digit number}"`` -- never free
text, so it can never carry a real name or be used to impersonate someone
(see the Privacy-safe ranking section of the design spec). The word lists
are curated specifically to keep the risk of an unfortunate pairing low,
since the pilot has no dedicated moderation flow.
"""
import random

ADJECTIVES = [
    'Quiet', 'Bright', 'Swift', 'Bold', 'Calm', 'Eager', 'Gentle', 'Happy',
    'Jolly', 'Keen', 'Lively', 'Merry', 'Nimble', 'Proud', 'Sunny', 'Witty',
    'Brave', 'Curious', 'Daring', 'Friendly', 'Golden', 'Humble', 'Kind',
    'Lucky', 'Mighty', 'Noble', 'Patient', 'Radiant', 'Steady', 'Vivid',
]

ANIMALS = [
    'Falcon', 'Otter', 'Panda', 'Heron', 'Fox', 'Wolf', 'Hawk', 'Lynx',
    'Robin', 'Sparrow', 'Badger', 'Beaver', 'Dolphin', 'Eagle', 'Finch',
    'Gecko', 'Ibex', 'Jaguar', 'Koala', 'Marten', 'Newt', 'Osprey',
    'Puffin', 'Quokka', 'Raven', 'Swan', 'Tapir', 'Urchin', 'Wren',
]

# ~26,100 combinations -- comfortably more than any pilot course's roster,
# so a handful of retries on a collision is always enough in practice.
MAX_ATTEMPTS = 20


def generate_handle(is_taken):
    """
    Generate an anonymized handle not already claimed, per ``is_taken``.

    ``is_taken`` is a callable of one string argument, returning whether
    that candidate handle is already in use -- the caller decides the
    scope (e.g. unique within one course run's ``RankingProfile`` rows).

    Raises ``RuntimeError`` if no free handle turns up within
    ``MAX_ATTEMPTS`` tries, which should only happen if ``is_taken`` is
    wired up wrong.
    """
    for _ in range(MAX_ATTEMPTS):
        candidate = f'{random.choice(ADJECTIVES)} {random.choice(ANIMALS)} {random.randint(0, 99):02d}'
        if not is_taken(candidate):
            return candidate
    raise RuntimeError(f'Could not generate a unique ranking handle after {MAX_ATTEMPTS} attempts')
