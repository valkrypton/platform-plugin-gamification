# Learner Points, Streaks, Badges & a Privacy-Safe Ranking Experience

**Architecture & design spec — draft for review**
Platform: Open edX on Tutor · Status: In build — models, points, streaks & badges done (see Rollout plan) · Prepared: 24 Aug 2026

A working design for a new Open edX instance run on Tutor: what gets built, how events become points and streaks, how the three pilot badges get awarded, and exactly what "privacy-safe" means when a learner sees a leaderboard.

---

## Contents

1. [What the brief becomes](#what-the-brief-becomes)
2. [Agreed decisions](#agreed-decisions)
3. [Pilot badges](#pilot-badges)
4. [Architecture](#architecture)
5. [Data model](#data-model)
6. [Event collection](#event-collection)
7. [Points model](#points-model)
8. [Streak logic](#streak-logic)
9. [Badge award engine](#badge-award-engine)
10. [Privacy-safe ranking](#privacy-safe-ranking)
11. [Learner dashboard](#learner-dashboard)
12. [Tutor plugin](#tutor-plugin)
13. [API surface](#api-surface)
14. [Rollout plan](#rollout-plan)
15. [Resolved questions](#open-questions)

---

## What the brief becomes

The request came in as five lines of intent rather than a spec. Read literally against Open edX's architecture, they resolve to five concrete build items:

- **"Learner progress, accountability dashboard"** → a new learner-facing MFE showing points, streak, badges and (if opted in) ranking — see [Learner dashboard](#learner-dashboard).
- **"Points, one agreed streak model"** → a single streak definition, not several competing ones — see [Streak logic](#streak-logic).
- **"Badges and an agreed privacy-safe ranking experience"** → three pilot badges plus an opt-in, anonymized leaderboard with a concrete privacy floor — see [Pilot badges](#pilot-badges) and [Privacy-safe ranking](#privacy-safe-ranking).
- **"Event collection for points, streaks and badges"** → in-process signal receivers writing an append-only points ledger — see [Event collection](#event-collection).
- **"Badges are awarded according to the approved triggers"** → an idempotent, asynchronous trigger-evaluation engine — see [Badge award engine](#badge-award-engine).

---

## Agreed decisions

Six choices this design leans on. All six are now agreed, including the badge triggers below.

| Decision | Choice | Status | Why |
|---|---|---|---|
| Streak definition | Daily *active-learning* streak — a real interaction, not a login | **Agreed** | Rewards learning behavior, matching the "accountability" framing in the brief. |
| Ranking privacy model | Anonymized handle, opt-in, off by default | **Agreed** | No real name ever surfaces; nobody appears on a leaderboard without asking to. |
| Event source | In-process Django app inside edx-platform — no event bus for the pilot | **Agreed** | Fastest path to a working pilot; no Kafka/Aspects infrastructure to stand up and operate yet. |
| Learner-facing surface | New standalone MFE, not a fork of the existing learner dashboard | **Agreed** | Keeps the pilot isolated — easy to theme, disable, or remove without patching an upstream MFE. |
| Pilot badge count | 3 badges | **Agreed** | Directly from the brief: "up to three pilot badges." |
| Badge triggers | First Step · On a Roll · Finisher (below) | **Agreed** | Drafted here on request and approved — the award engine can be built against these as-is. |

---

## Pilot badges

Three triggers, chosen so each fires off an event Open edX already emits, and so together they cover the three moments worth recognizing: starting, sticking with it, and finishing.

### 1 · First Step — *Activation*

- **Trigger:** Learner's first scored or completion-bearing interaction in the course: a problem attempt, a video watched to ≥90%, or a unit marked complete — whichever happens first.
- **Signal consumed:** `problem_check` or `edx.completion.block_completion.changed`
- **Points bonus:** +25
- **Learner copy:** *"You've taken your first step in {course}. Nice work — keep it going."*

### 2 · On a Roll — *Engagement*

- **Trigger:** Current streak reaches 7 consecutive active-learning days.
- **Signal consumed:** Computed from `LearnerStreak` after any qualifying event (see [Streak logic](#streak-logic)).
- **Points bonus:** +100
- **Learner copy:** *"7 days in a row. You're on a roll — day 8 is waiting."*

### 3 · Finisher — *Outcome*

- **Trigger:** Course grade crosses the passing cutoff, or a certificate is issued — whichever the course actually uses.
- **Signal consumed:** `COURSE_PASSING_STATUS_UPDATED` (Open edX Event), with `CERTIFICATE_CREATED` as fallback
- **Points bonus:** +250
- **Learner copy:** *"You finished {course}. That's the Finisher badge — well earned."*

Icon assets are provided externally, in SVG — matches what the badge case in the MFE expects.

---

## Architecture

Everything runs inside the existing LMS process for the pilot — no new service to deploy or operate. Badge and streak evaluation is pushed onto Celery so it never adds latency to a learner's click.

```mermaid
flowchart LR
    subgraph proc["Tutor plugin — same Python process"]
        LMS["edx-platform (LMS)"] -- "signal" --> GA["Gamification Django app"]
    end
    GA -- "writes event" --> PG[("Postgres\npoints · streak · badges")]
    PG -- "new events" --> CW["Celery worker\nstreak + badge rules"]
    CW -- "awards badge" --> PG
    PG -- "reads state" --> API["REST API (DRF)"]
    API -- "JSON / HTTPS" --> MFE["Gamification MFE"]
```

The gamification logic lives inside the LMS process and shares its database; only badge/streak evaluation is pushed to an async worker so scoring never blocks a request. Nothing here requires the Event Bus — that's a Phase 2+ option, not a pilot dependency.

---

## Data model

An append-only ledger for points (so every award is auditable and re-computable), plus small materialized tables for the numbers the dashboard actually reads on every page load.

**Points ledger & streak state** — `openedx_gamification/models.py`

```python
class PointsEvent(models.Model):
    """Append-only. Never updated, never deleted."""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    course_id = CourseKeyField(max_length=255)
    event_type = models.CharField(max_length=64)   # e.g. "problem_correct"
    points = models.SmallIntegerField()
    occurred_at = models.DateTimeField()
    dedup_key = models.CharField(max_length=128, unique=True)  # idempotency

class LearnerStreak(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    course_id = CourseKeyField(max_length=255)
    current_streak = models.PositiveIntegerField(default=0)
    longest_streak = models.PositiveIntegerField(default=0)
    last_active_date = models.DateField(null=True)

    class Meta:
        unique_together = ("user", "course_id")
```

**Catalog & ranking tables**

| Table | Key fields | Notes |
|---|---|---|
| PointsBalance | `user, course_id, total_points` | Materialized from `PointsEvent`; what the dashboard actually queries. |
| Badge | `slug, name, trigger_rule, points_bonus, is_active` | The catalog — 3 rows for the pilot. `trigger_rule` is a small enum, not free-form code. |
| BadgeAward | `user, badge_slug, course_id, awarded_at` | `unique_together(user, badge_slug, course_id)` — the idempotency guard. |
| RankingProfile | `user, handle, opted_in, opted_in_at` | See [Privacy-safe ranking](#privacy-safe-ranking) for how `handle` is generated and used. |

---

## Event collection

Four sources feed the ledger — each identifier below verified against the actual edx-platform / openedx-events source rather than assumed.

| Signal / event | Source | Feeds | Notes |
|---|---|---|---|
| `problem_check` | Tracking log — capa xblock | Points, Streak | Deduped per (user, block, attempt) via `dedup_key`. |
| `edx.completion.block_completion.changed` | Tracking log — `openedx/completion` | Points, Streak | Fires for any completable block reaching "complete" — video past its watch-ratio threshold, a unit, or a subsection. `block_type` in the payload distinguishes which. |
| `COURSE_PASSING_STATUS_UPDATED` | Open edX Event — `openedx_events.learning.signals` | Badge (Finisher), bonus points | Public, versioned event; filter for a transition into `is_passing=True`. Covers self-paced courses that never issue a certificate. |
| `CERTIFICATE_CREATED` | Open edX Event — Event Bus, certificates app | Badge (Finisher) fallback | Only fires if `SEND_CERTIFICATE_CREATED_SIGNAL` is enabled on the instance — confirm before relying on it. |

**Login is not in this table on purpose.** Per the agreed streak model, a login carries no learning signal, so nothing here listens for `user_logged_in` — there's no receiver to build for it. Open edX's own auth/session logs already cover login auditing if that's ever needed separately.

Sources: [Tracking Log Event List](https://docs.openedx.org/en/latest/developers/references/internal_data_formats/tracking_log_event_list.html) · [openedx/completion – models.py](https://github.com/openedx/completion/blob/master/completion/models.py) · [Open edX Events reference](https://docs.openedx.org/projects/openedx-events/en/latest/reference/events.html) · [openedx/credentials – event_bus.rst](https://github.com/openedx/credentials/blob/master/docs/event_bus.rst)

---

## Points model

Values are config, not code — tunable per instance without a deploy. Daily caps exist so a learner can't grind trivial repeat actions into an unbounded score.

| Event | Points | Daily cap |
|---|---:|---:|
| Problem attempt — first correct | +5 | 50 |
| Problem attempt — repeat correct | +1 | included above |
| Video completed (≥90%) | +5 | 30 |
| Unit / subsection completed | +10 | bounded by course structure |
| Badge bonus — On a Roll | +100 | once per streak |
| Badge bonus — Finisher | +250 | once per course |

Every value is computed server-side from stored state — the client never submits a point total, and every `PointsEvent` row is keyed by a `dedup_key` so a retried request can never double-award.

---

## Streak logic

One rule, applied on every qualifying event. Day boundary is UTC — agreed as the permanent boundary, not just a pilot default.

```python
# on each qualifying event
day = occurred_at.date()  # UTC
streak = LearnerStreak.get_or_create(user, course)

if streak.last_active_date == day:
    return                                   # already counted today
elif streak.last_active_date == day - 1:
    streak.current_streak += 1               # continued
else:
    streak.current_streak = 1                # reset (or first day)

streak.longest_streak = max(streak.longest_streak, streak.current_streak)
streak.last_active_date = day
streak.save()

if streak.current_streak == 7:
    award_badge.delay(user, course, "on-a-roll")
```

---

## Badge award engine

Signal receivers stay thin — they queue a Celery task and return immediately. The task re-checks the learner's current state against every active badge's `trigger_rule` and awards anything newly satisfied.

- **Idempotent by construction:** the `unique_together(user, badge_slug, course_id)` constraint on `BadgeAward` means a re-run or a race can never award the same badge twice.
- **Rules are data, not code:** each `Badge.trigger_rule` is one of a small closed set (first-interaction, streak-threshold, grade-passed) — a fourth pilot badge later is a config row, not a deploy.
- **Learner sees it fast, not instantly:** awarded on the next dashboard poll or a lightweight in-app notification — no requirement for a live push channel in the pilot.

---

## Privacy-safe ranking

This is the part of the brief with the most room for interpretation, so here's exactly what "privacy-safe" means mechanically:

| Mechanism | Rule |
|---|---|
| Handle | Auto-generated — `"{Adjective} {Animal} {2-digit number}"` (e.g. *Quiet Falcon 47*). Never free text, so it can't carry a real name or be used to impersonate someone. One regeneration allowed per course. |
| Moderation | No dedicated flow for the pilot. The curated word list keeps the risk of a bad pairing low, and the regeneration option above is the self-service fix if one slips through. |
| Opt-in | Off by default. Opting out removes the handle from every leaderboard view within one refresh cycle — history is kept for the learner's own record, not shown to anyone else. |
| Scope | Per course run, never cross-course or platform-wide — a learner is never aggregated into a single trackable profile. |
| Retention | Indefinite for now — no automatic expiry on a handle or its leaderboard history. |
| What's shown | Top 10 handles with a point *band*, plus the viewer's own position as a band ("top 25%") — never an exact numeric rank, which would let two learners cross-reference and re-identify each other. |
| Reverse lookup | Mapping handle → identity requires a dedicated, audit-logged admin permission (`gamification.reveal_identity`). It is never exposed through any API. |

---

## Learner dashboard

A standalone MFE, not a patch to the existing learner dashboard, linked from its header nav.

- **Points summary** — running total and this week's delta.
- **Streak tracker** — current and longest streak, with a 7-day activity strip.
- **Badge case** — earned pilot badges shown lit; unearned ones shown as a locked silhouette with a one-line hint at the trigger.
- **Ranking card** — the opt-in toggle, handle, and band position; the whole card is simply absent for anyone who hasn't opted in.

---

## Tutor plugin

Ships as `tutor-contrib-gamification`, a normal pip-installed Tutor plugin:

- Patches `lms.env` to add `openedx_gamification` to `INSTALLED_APPS`; ships its own migrations, run via `tutor local do initdb`.
- Registers the Gamification MFE through the standard `tutor-mfe` plugin pattern — no change to how existing MFEs are built or deployed.
- Everything gated behind a Waffle flag, `gamification.enabled`, with course-level override for the pilot cohort — instant kill switch if something needs to come back off.
- Point values and streak thresholds are plugin config in `config.yml` (e.g. `GAMIFICATION_POINTS_PROBLEM_CORRECT`) — tunable per instance without a code change.

---

## API surface

| Method & path | Returns |
|---|---|
| `GET /api/gamification/v1/points/summary` | Total points, this week's delta |
| `GET /api/gamification/v1/streak` | Current streak, longest streak, last active date |
| `GET /api/gamification/v1/badges` | Earned and locked badges for the pilot catalog |
| `GET /api/gamification/v1/leaderboard/{course_id}` | Top handles + bands — only for learners who've opted in |
| `POST /api/gamification/v1/ranking/opt-in` | Toggles opt-in; (re)generates the handle |

---

## Rollout plan

Six phases, each shippable on its own and reversible via the waffle flag.

Build status: models, the points ledger, streak logic, and all three badge triggers are implemented and smoke-tested in `platform-plugin-gamification`. Not yet started: the Django admin (including the `gamification.reveal_identity` permission), the REST API, the Tutor-side wiring in `tutor-contrib-gamification`, and the MFE.

0. **Scaffold** — `Partial.` Schema, models, and the waffle flag are done. Plugin wiring on the Tutor side (pip install into the image) is not.
1. **Points ledger** — `Done.` Event collection and the points ledger are live and smoke-tested. No historical backfill — every learner starts at zero from launch day. Admin visibility not yet built.
2. **Streaks** — `Done.` Streak computation implemented and verified against the UTC-boundary rule. Not yet surfaced via API.
3. **Pilot badges** — `Done.` All three triggers wired into the award engine and confirmed end-to-end in a smoke test. Still admin-visible only.
4. **Dashboard MFE** — `Not started.` The learner-facing MFE ships. Ranking stays opted-out for everyone by default.
5. **Pilot cohort** — `Not started.` Waffle flag turned on for the pilot cohort; weekly review against engagement data.

---

## Resolved questions

Everything that was open in the previous draft has been decided. Kept here as a record of what was asked and what was settled — the actual rules now live in their respective sections above.

| Question | Resolution |
|---|---|
| Streak timezone | UTC — agreed as the permanent day boundary. |
| Historical backfill | None — every learner starts at zero from launch day. |
| Badge icon assets | Provided externally, in SVG — matches what the MFE expects. |
| Ranking data retention | Indefinite for now — no automatic expiry. |
| Handle moderation | No dedicated flow for the pilot — curated word list plus self-service regeneration is the safety valve. |

---

*Learner Gamification Pilot · in build · Phases 0–3 in progress, see Rollout plan*
