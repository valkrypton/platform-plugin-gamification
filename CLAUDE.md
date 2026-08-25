# CLAUDE.md

## What this repo is

`platform-plugin-gamification` — an Open edX Django plugin app: points, streaks, badges,
and a privacy-safe opt-in leaderboard for a learner gamification pilot. It's built to
`pip install` into an edx-platform LMS (via `tutor-contrib-gamification`, a sibling repo
that installs and configures it in a Tutor devstack) and run in-process there — no separate
service, no Event Bus.

**The design spec is the source of truth for intent and decisions:**
`openedx-gamification-pilot-design.md` — read it before making architectural changes.
It documents *why* (agreed decisions, resolved questions) and tracks build status
(Rollout plan section) separately from what's below, which documents *how the code works*.

## How it plugs into Open edX

- Registered via setuptools entry points (`[project.entry-points."lms.djangoapp"]` /
  `"cms.djangoapp"` in `pyproject.toml`) pointing at `gamification.apps:GamificationConfig`
  — this is how edx-platform's plugin loader discovers the app once installed.
- `apps.py`'s `plugin_app` dict (keyed via `edx_django_utils.plugins.constants.PluginURLs.CONFIG`,
  not the raw string `'url_config'`) mounts `gamification/urls.py` at `api/gamification/`
  under the `gamification` namespace inside a real LMS.
- Everything is gated behind the `gamification.enabled` `CourseWaffleFlag` (`toggles.py`) —
  the kill switch, checked in every signal receiver before it does anything.
- Signal receivers (`receivers.py`) attach to edx-platform/openedx-events signals that only
  exist inside the real platform (grades, completion, openedx_events). They're wired up in
  `apps.py`'s `ready()` inside a deferred, `ImportError`-guarded import specifically so this
  repo's own standalone tests can run without edx-platform installed.

## Repo layout

```
gamification/
  models.py          PointsEvent (append-only ledger), LearnerStreak, PointsBalance,
                      Badge (catalog), BadgeAward, RankingProfile (per user+course)
  points.py           award_points() -- the ONLY way anything should write a PointsEvent
                      or touch PointsBalance; enforces dedup_key idempotency + daily caps
  streaks.py          update_streak() -- the one agreed streak rule, UTC day boundary
  badges.py           evaluate_badges() -- re-derives trigger state, awards what's newly met
  handles.py          generate_handle() -- "{Adjective} {Animal} {NN}" anonymized handles
  receivers.py        signal receivers -> award_points() sync, then queue a Celery task
  tasks.py            Celery tasks: update streak + evaluate badges (kept off the request path)
  toggles.py          gamification.enabled CourseWaffleFlag
  admin.py            Django admin -- browse-only for system-computed tables; Badge catalog
                      is editable; RankingProfile hides `user` unless the staff member holds
                      the gamification.reveal_identity permission (audit-logged on reveal)
  urls.py             v1/... URL patterns (mounted at api/gamification/ by apps.py)
  api/v1/
    serializers.py    DRF serializers for the v1 API
    views.py           points/summary, streak, badges, leaderboard/{course_id}, ranking/opt-in
  migrations/          0001_initial.py is still being amended in place (see Gotchas)
tests/                 pytest, one file per module under test
test_settings.py       standalone Django settings so this repo's tests don't need edx-platform
```

## Data model notes

- `PointsEvent` is append-only; never update or delete a row. `dedup_key` is the idempotency
  guard (unique) -- always go through `points.award_points()`, never create one directly.
- `PointsBalance`, `LearnerStreak` are materialized/computed state, kept in sync by
  `points.py`/`streaks.py`. Nothing else should write to them (the admin enforces this too).
- `RankingProfile` is scoped `(user, course_id)`, **not** global per user -- a learner's handle
  in one course carries no relationship to their handle in another, by design (privacy: no
  cross-course trackable profile). `handle` is unique per course, not globally.
- `BadgeAward`'s `unique_together(user, badge, course_id)` is what makes badge awarding safe
  to re-run/race -- `badges.evaluate_badges()` has no other idempotency guard.

## Commands

- `uv sync --group dev` — install everything (equivalent to `make requirements`)
- `python -m pytest` (or `make test`) — run tests; picks up `DJANGO_SETTINGS_MODULE=test_settings`
  automatically from `tox.ini`'s `[pytest]` section
- `python manage.py check` / `makemigrations` / `migrate` — also default to `test_settings`
  (see `manage.py`)
- `tox -e quality` (or `make quality`) — the **real** lint gate (pycodestyle + pylint via
  edx-lint's pinned deps) — see Gotchas below before trusting a bare `pylint` run
- `uv add <package>` — add a runtime dependency (updates `pyproject.toml` + `uv.lock` together)

## Testing conventions

- Model/business-logic tests: plain pytest + `@pytest.mark.django_db`, direct ORM calls.
- Admin tests (`tests/test_admin.py`): unit-test `ModelAdmin` methods directly via
  `django.test.RequestFactory` + `request.user = <user>` — no need to hit real admin URLs.
- API tests (`tests/test_api.py`): `rest_framework.test.APIClient` +
  `api_client.force_authenticate(user=user)`, `reverse('<url-name>')` (bare name, see Gotchas).
- No factory_boy in this repo yet -- construct test fixtures with plain `User.objects.create_user`
  / model `.objects.create(...)` calls.

## Gotchas

- **The sqlite backend this repo's tests run against does not enforce `CharField`
  `max_length`** -- a value longer than the column allows is silently accepted here but
  raises `django.db.utils.DataError` ("Data too long for column") against a real
  MySQL-backed devstack. Caught `dedup_key` (built by concatenating a course-scoped block
  usage key plus a timestamp) overflowing its old 128-char limit this way -- the whole test
  suite stayed green while it broke every real completion event. Any `CharField` built from
  concatenated identifiers needs its real-world worst-case length checked by hand, or a
  test asserting on `Model._meta.get_field('x').max_length` directly rather than trusting
  the test DB to catch an overflow.
- **`toggles.py`'s `.. toggle_name: / .. toggle_implementation: / ...` annotation block above
  `GAMIFICATION_ENABLED` is required by edx-toggles' annotation tooling** (same category as
  the `.. pii:` annotations) — don't drop it when touching that file.
- **A bare `pylint` run from `.venv` does not honor `pylintrc`'s `disable` list or its
  `max-line-length = 120`** -- it flags things pylintrc explicitly disables (e.g.
  `abstract-method` on DRF serializers, `protected-access`, `redefined-outer-name`,
  `attribute-defined-outside-init`) and reports line-too-long at 100 chars instead of 120.
  Check `pylintrc` before treating a `pylint` finding as real; trust `tox -e quality` instead.
- **`DJANGO_SETTINGS_MODULE` isn't ambient outside `pytest`/`manage.py`** -- an ad-hoc
  `python -c ...` script needs it exported plus an explicit `django.setup()` call, or imports
  like `edx_rest_framework_extensions` fail with a confusing `ImproperlyConfigured`.
- **`ROOT_URLCONF` in `test_settings.py` points straight at `gamification.urls` with no
  namespace wrapper**, so tests reverse URLs by bare name (`reverse('points-summary')`), not
  `reverse('gamification:points-summary')`. The `gamification:` namespace only exists once a
  real LMS mounts this app via `plugin_app`.
- **`migrations/0001_initial.py` is still being edited in place** rather than getting new
  migration files stacked on top, because nothing has shipped to a real deployment yet (no
  pilot cohort turned on, per the design spec's "no historical backfill" decision). Once this
  is actually deployed somewhere, switch to normal additive migrations.
- `gamification/templates/gamification/base.html` and the i18n `conf/locale/config.yaml` are
  unmodified cookiecutter-openedx-django-app boilerplate -- not part of any real feature yet.
- `README.rst` and `docs/decisions/0001-purpose-of-this-repo.rst` are still cookiecutter
  TODO placeholders, not real documentation -- don't treat their contents as authoritative.

## Code style observed in this repo

- Single quotes for strings, 120-char lines (pycodestyle-enforced).
- Every class and non-trivial function gets a one-line (or short) docstring; `test_*`,
  `setUp`, and `Meta` are exempt by convention (see `pylintrc`'s `no-docstring-rgx`).
- Model docstrings carry `.. pii:` / `.. pii_types:` / `.. pii_retirement:` (or `.. no_pii:`)
  annotations -- required by the `pii_check` tox env; add them to any new model field that
  touches user data.
- Deferred, `ImportError`-guarded imports are the established pattern for anything that only
  exists inside real edx-platform (see `apps.py.ready()`, `receivers.connect_receivers()`) --
  follow it for any new edx-platform-only integration rather than importing at module level.
