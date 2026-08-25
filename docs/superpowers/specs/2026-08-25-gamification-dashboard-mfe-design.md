# Gamification Dashboard MFE — design

**Date:** 2026-08-25
**Status:** Approved, ready for implementation plan
**Repos touched:**
- `platform-plugin-gamification` (this repo) — one small backend addendum
- `frontend-app-gamification` (sibling repo, `../frontend-app-gamification`) — the new MFE, currently a fresh, uncommitted-past-scaffold `frontend-template-application` checkout (single "Initial commit")

**Context:** This is Phase 4 ("Dashboard MFE") of `openedx-gamification-pilot-design.md`'s Rollout plan — the only remaining unbuilt piece besides the pilot cohort rollout itself. Read that doc first; this spec only covers the MFE's own architecture, not the badge/points/streak rules it displays (those are already implemented and are the source of truth this MFE reads from).

---

## Scope

Full learner dashboard in one pass: points summary, streak tracker, badge case, ranking card with opt-in — all four cards from the design spec's [Learner dashboard](../../../openedx-gamification-pilot-design.md#learner-dashboard) section. Badge icons use a Paragon placeholder icon for this pass; real SVGs (spec: "provided externally") drop in later as a one-file swap, not a redesign.

Out of scope for this pass: wiring the MFE into `frontend-app-learning`'s course header nav (a `tutor-contrib-gamification` / plugin-slot concern, separate repo) and the pilot cohort rollout itself (Rollout plan Phase 5).

---

## Backend addendum: `GET /api/gamification/v1/ranking/status`

The existing API has `POST /ranking/opt-in` (mutates + returns state) but no read-only endpoint, so the Ranking card has no way to learn the learner's current opt-in/handle state on page load without submitting a mutation. Add:

- `GET /api/gamification/v1/ranking/status?course_id=...`
- Same auth/permission setup as the other views (`GamificationAPIView`).
- Returns `RankingProfileSerializer` shape: `{course_id, handle, opted_in, opted_in_at, handle_generated_at}`.
- No `RankingProfile` row yet → opted-out defaults: `{course_id, handle: null, opted_in: false, opted_in_at: null, handle_generated_at: null}` — same "no row yet" pattern `StreakView` already uses, not a 404.
- New `RankingStatusView` in `gamification/api/v1/views.py`, one `path()` entry in `gamification/urls.py` named `ranking-status`, test additions in `tests/test_api.py` following that file's existing per-endpoint class pattern.

This is a small, bounded addition to an existing module — implement and test it first, ahead of the MFE work that depends on it.

---

## App shell

`src/index.tsx`: replace the scaffold's direct `<ExamplePage />` render with a router:

```
AppProvider
  QueryClientProvider (new QueryClient())
    BrowserRouter
      Header
      Routes
        Route path="/course/:courseId" element={<DashboardPage />}
      FooterSlot
```

Single route. No in-app course picker — the MFE is always entered via a course-scoped link (e.g. from the course's own nav once wired up in `tutor-contrib-gamification`), matching every other per-course Open edX MFE. `src/example/` (the template's placeholder page + test) is deleted; nothing references it once `DashboardPage` replaces it.

---

## Data layer — `src/dashboard/`

- **`types.ts`** — TS interfaces mirroring the six DRF serializers 1:1: `PointsSummary`, `Streak`, `Badge`, `RankingStatus`, `LeaderboardEntry`, `Leaderboard`.
- **`api.ts`** — one function per endpoint (`getPointsSummary`, `getStreak`, `getBadges`, `getRankingStatus`, `getLeaderboard`, `postRankingOptIn`), each using `getAuthenticatedHttpClient()` from `@edx/frontend-platform/auth` and returning typed data. No client-side point math or business logic here — purely a typed HTTP layer, mirroring `points.py`'s "one way in" pattern on the backend.
- **`hooks.ts`** — one `useQuery` per read endpoint, keyed `['gamification', <resource>, courseId]`:
  - `usePointsSummary(courseId)`, `useStreak(courseId)`, `useBadges(courseId)`, `useRankingStatus(courseId)`
  - `useLeaderboard(courseId, { enabled })` — caller passes `enabled: rankingStatus.opted_in` so it's never called for an opted-out learner (matches the backend's 403-if-not-opted-in rule; the MFE simply never fires the request rather than surfacing that 403).
  - `useOptIn()` — a `useMutation` wrapping `postRankingOptIn`, invalidating the `ranking-status` and `leaderboard` query keys for that `courseId` on success.

## Data-fetching architecture

Each card owns its own query and its own loading/error UI (not one aggregate page-level fetch). A slow or failing endpoint (e.g. leaderboard) degrades only its own card, not the whole page — matches the spec's framing of four semi-independent cards, and is the idiomatic `react-query` usage for a dashboard-of-widgets layout.

---

## The four cards

All under `src/dashboard/`, each in its own folder:

- **`PointsSummaryCard/`** — `usePointsSummary(courseId)`. Total points + "+N this week" delta. Loading skeleton, error `Alert`.
- **`StreakCard/`** — `useStreak(courseId)`. Current + longest streak numbers, plus a 7-day activity strip (`ActivityStrip.tsx`) derived client-side from `last_active_date` and `current_streak` (no separate per-day-activity endpoint exists): the last 7 UTC calendar days, each lit if it falls within `[last_active_date - (current_streak - 1), last_active_date]`.
- **`BadgeCase/`** — `useBadges(courseId)`. `BadgeTile.tsx` per catalog badge (3 for the pilot). Earned → lit placeholder icon + name + `awarded_at` date. Locked → dimmed silhouette + the `description` field as the one-line trigger hint.
- **`RankingCard/`** — `useRankingStatus(courseId)` on mount drives a Paragon `Form.Switch` wired to `useOptIn()`. When `opted_in`: shows handle, a "regenerate" button disabled once `handle_regenerated` is true (mirrors the backend's one-regeneration rule), and `LeaderboardList.tsx` fed by `useLeaderboard(courseId, { enabled: true })` — top-10 handle/band rows + viewer's own band. When not opted in: toggle + explanatory copy only, no leaderboard fetch.

All learner-facing copy — including the exact badge-earned strings from the design spec ("You've taken your first step in {course}...", etc.) — goes through `react-intl` (`defineMessages` / `FormattedMessage`), registered in the existing `src/i18n/index.ts` pipeline. No hardcoded UI strings.

---

## Error / empty / edge states

- **Loading:** small inline Paragon `Spinner` per card while its query is pending.
- **Error:** inline Paragon `Alert` (`variant="danger"`), generic "couldn't load" copy, scoped to the failing card. No manual retry button this pass — react-query's default refetch-on-remount covers a page refresh.
- **Zero state:** real data, not a separate empty UI — the API already returns sensible zero defaults (0 points, 0 streak, all badges locked) for a learner with no history.
- **Malformed/unauthorized `course_id`:** backend 400/403 surfaces as the same inline card-level `Alert`, not a page-level crash.

---

## Testing

- `fedx-scripts jest` + RTL, following the scaffold's existing `ExamplePage.test.tsx` pattern.
- One `.test.tsx` per card: `jest.mock` on `api.ts`, wrapped in `QueryClientProvider` + `IntlProvider`, asserting loading → loaded → error render paths.
- `DashboardPage.test.tsx`: routing smoke test at `/course/course-v1:x`, asserts all four cards mount.
- Backend addendum: new test class in `tests/test_api.py` for `RankingStatusView`, following that file's existing per-endpoint structure.

---

## File structure

```
src/dashboard/
  DashboardPage.tsx (+ .test.tsx)
  types.ts
  api.ts
  hooks.ts
  PointsSummaryCard/{PointsSummaryCard.tsx, .test.tsx}
  StreakCard/{StreakCard.tsx, ActivityStrip.tsx, .test.tsx}
  BadgeCase/{BadgeCase.tsx, BadgeTile.tsx, .test.tsx}
  RankingCard/{RankingCard.tsx, LeaderboardList.tsx, .test.tsx}
```

`src/example/` removed. `src/index.tsx` updated per the App shell section above.

---

## Sequencing

1. Backend addendum (`ranking/status`) in `platform-plugin-gamification` — small, bounded, own tests, own commit.
2. MFE data layer (`types.ts`, `api.ts`, `hooks.ts`) in `frontend-app-gamification`.
3. App shell (router wiring, delete `src/example/`).
4. Four cards, one at a time, each with its test.
5. `DashboardPage` assembly + routing smoke test.
