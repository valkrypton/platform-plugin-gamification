# Gamification Dashboard MFE Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the learner-facing Gamification Dashboard MFE (Rollout plan Phase 4) — a per-course page showing points, streak, badges, and opt-in ranking — plus the one backend endpoint it needs that doesn't exist yet.

**Architecture:** A small read-only addendum to the existing `platform-plugin-gamification` REST API (`GET .../ranking/status`), then a new React page in `frontend-app-gamification` at route `/course/:courseId` composed of four independent cards, each owning its own `react-query` fetch against that API. See the spec for full rationale.

**Tech Stack:** Django/DRF (backend addendum) · React 18, TypeScript, `@tanstack/react-query`, `react-router-dom` 6, `@openedx/paragon`, `@edx/frontend-platform` (MFE) · pytest (backend tests) · `fedx-scripts jest` + Testing Library (frontend tests)

**Spec:** `docs/superpowers/specs/2026-08-25-gamification-dashboard-mfe-design.md`

## Global Constraints

- Backend: every endpoint requires `IsAuthenticated`; auth classes are `(JwtAuthentication, SessionAuthenticationAllowInactiveUser)` (`GamificationAPIView` base — reuse it, don't redeclare).
- Backend: `course_id` is always validated via `_parse_course_id()` in `gamification/api/v1/views.py` — 400 on missing/invalid, never a raw exception.
- Backend: single quotes, 120-char lines, one-line docstring on every new class/function (per `CLAUDE.md`).
- Frontend: TypeScript strict (`@edx/typescript-config`), single quotes, no default exports of anonymous functions — every component is `const Name = (...) => ...; export default Name;`.
- Frontend: all learner-facing copy goes through `@edx/frontend-platform/i18n` (`defineMessages`/`FormattedMessage`/`useIntl`) — never a hardcoded string in JSX.
- Frontend: each card fetches independently via its own `react-query` hook from `src/dashboard/hooks.ts`; no page-level aggregate fetch (approved design decision — see spec's "Data-fetching architecture").
- Frontend: TS types in `src/dashboard/types.ts` mirror the backend JSON verbatim (snake_case field names) — no camelCase transformation layer.
- Both repos: run the full existing test suite before each commit stays green, not just the new test.

---

### Task 1: Backend — `GET /api/gamification/v1/ranking/status`

**Files:**
- Modify: `gamification/api/v1/serializers.py` (`RankingProfileSerializer`)
- Modify: `gamification/api/v1/views.py` (new `RankingStatusView`)
- Modify: `gamification/urls.py` (new `path()` entry)
- Test: `tests/test_api.py` (new `TestRankingStatusView` class; one addition to `TestAuthRequired`)

**Interfaces:**
- Produces: `GET /api/gamification/v1/ranking/status?course_id=<id>` → 200 with body
  `{course_id: string, handle: string|null, opted_in: bool, opted_in_at: string|null, handle_generated_at: string|null, handle_regenerated: bool}`,
  or 400 if `course_id` is missing/invalid. URL name: `'ranking-status'`.
- Produces: `RankingProfileSerializer` now also serializes `handle_regenerated` — this field appears in the existing `POST /ranking/opt-in` response too (additive, non-breaking; no existing test asserts an exact dict there).
- Consumes: `RankingProfile` model (`gamification/models.py`) — no model changes.

- [ ] **Step 1: Write the failing tests**

In `tests/test_api.py`, add `'ranking-status'` to the existing anonymous-auth parametrize list:

```python
    @pytest.mark.parametrize('method, url_name, kwargs', [
        ('get', 'points-summary', {}),
        ('get', 'streak', {}),
        ('get', 'badges', {}),
        ('get', 'ranking-status', {}),
        ('post', 'ranking-opt-in', {}),
        ('get', 'leaderboard', {'course_id': str(COURSE_ID)}),
    ])
```

Then add a new test class (place it directly above `TestRankingOptInView`):

```python
@pytest.mark.django_db
class TestRankingStatusView:
    """`GET /v1/ranking/status`."""

    def test_requires_course_id(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'))
        assert response.status_code == 400

    def test_opted_out_defaults_when_no_profile_yet(self, api_client, user):
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data == {
            'course_id': str(COURSE_ID),
            'handle': None,
            'opted_in': False,
            'opted_in_at': None,
            'handle_generated_at': None,
            'handle_regenerated': False,
        }

    def test_returns_existing_profile(self, api_client, user):
        RankingProfile.objects.create(
            user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True,
            handle_regenerated=True,
        )
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(COURSE_ID)})
        assert response.status_code == 200
        assert response.data['handle'] == 'Quiet Falcon 01'
        assert response.data['opted_in'] is True
        assert response.data['handle_regenerated'] is True

    def test_scoped_to_course(self, api_client, user):
        RankingProfile.objects.create(user=user, course_id=COURSE_ID, handle='Quiet Falcon 01', opted_in=True)
        api_client.force_authenticate(user=user)
        response = api_client.get(reverse('ranking-status'), {'course_id': str(OTHER_COURSE_ID)})
        assert response.data['opted_in'] is False
        assert response.data['handle'] is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_api.py -k RankingStatus -v`
Expected: FAIL — `NoReverseMatch` (`'ranking-status'` isn't a registered URL name yet).

- [ ] **Step 3: Add the `handle_regenerated` field to the serializer**

In `gamification/api/v1/serializers.py`, update `RankingProfileSerializer.Meta.fields`:

```python
    class Meta:
        model = RankingProfile
        fields = ('course_id', 'handle', 'opted_in', 'opted_in_at', 'handle_generated_at', 'handle_regenerated')
```

- [ ] **Step 4: Add `RankingStatusView`**

In `gamification/api/v1/views.py`, add the new view class directly above `RankingOptInView`:

```python
class RankingStatusView(GamificationAPIView):
    """``GET /api/gamification/v1/ranking/status`` -- the learner's own ranking state for one course."""

    def get(self, request):
        course_id = _parse_course_id(request.query_params.get('course_id'))
        profile = RankingProfile.objects.filter(user=request.user, course_id=course_id).first()
        if profile is None:
            data = {
                'course_id': str(course_id),
                'handle': None,
                'opted_in': False,
                'opted_in_at': None,
                'handle_generated_at': None,
                'handle_regenerated': False,
            }
        else:
            data = RankingProfileSerializer(profile).data
        return Response(data)
```

- [ ] **Step 5: Register the URL**

In `gamification/urls.py`, add a new line inside `urlpatterns`, directly above the `ranking/opt-in` entry:

```python
    path('v1/ranking/status', views.RankingStatusView.as_view(), name='ranking-status'),
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `python -m pytest tests/test_api.py -v`
Expected: PASS — all of `tests/test_api.py`, including the new `TestRankingStatusView` class and the updated `TestAuthRequired` parametrization.

- [ ] **Step 7: Run the full backend suite**

Run: `python -m pytest`
Expected: PASS (same pass count as before, plus the new tests — no regressions in `test_admin.py`, `test_handles.py`, etc.)

- [ ] **Step 8: Commit**

```bash
git add gamification/api/v1/serializers.py gamification/api/v1/views.py gamification/urls.py tests/test_api.py
git commit -m "Add GET ranking/status endpoint for the dashboard MFE

Read-only counterpart to POST ranking/opt-in, so the MFE's Ranking
card can learn the learner's current opt-in state and handle without
submitting a mutation on page load. Also exposes handle_regenerated
(previously write-only) so the MFE can disable the regenerate control
once the one free regeneration has been used.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 2: Frontend — repo setup, types, and the API client

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/types.ts`
- Create: `../frontend-app-gamification/src/dashboard/api.ts`
- Test: `../frontend-app-gamification/src/dashboard/api.test.ts`

**Interfaces:**
- Produces (`types.ts`): `PointsSummary`, `Streak`, `Badge`, `RankingStatus`, `LeaderboardEntry`, `Leaderboard`, `OptInRequest` — used by every later task.
- Produces (`api.ts`): `getPointsSummary(courseId: string): Promise<PointsSummary>`, `getStreak(courseId: string): Promise<Streak>`, `getBadges(courseId: string): Promise<Badge[]>`, `getRankingStatus(courseId: string): Promise<RankingStatus>`, `getLeaderboard(courseId: string): Promise<Leaderboard>`, `postRankingOptIn(courseId: string, request: OptInRequest): Promise<RankingStatus>`.
- Consumes: Task 1's `ranking/status` endpoint shape; the other four endpoints already exist (see `gamification/api/v1/serializers.py` in this repo for the exact JSON shapes).

- [ ] **Step 1: Install dependencies**

Run (from `../frontend-app-gamification`): `npm ci`
Expected: completes with no errors; `node_modules/` populated.

- [ ] **Step 2: Write `types.ts`**

```ts
export interface PointsSummary {
  total_points: number;
  week_points: number;
}

export interface Streak {
  current_streak: number;
  longest_streak: number;
  last_active_date: string | null;
}

export interface Badge {
  slug: string;
  name: string;
  description: string;
  points_bonus: number;
  earned: boolean;
  awarded_at: string | null;
}

export interface RankingStatus {
  course_id: string;
  handle: string | null;
  opted_in: boolean;
  opted_in_at: string | null;
  handle_generated_at: string | null;
  handle_regenerated: boolean;
}

export interface LeaderboardEntry {
  handle: string;
  points_band: string;
}

export interface Leaderboard {
  entries: LeaderboardEntry[];
  viewer_band: string | null;
}

export interface OptInRequest {
  opted_in: boolean;
  regenerate_handle?: boolean;
}
```

- [ ] **Step 3: Write the failing test for `api.ts`**

```ts
import { getAuthenticatedHttpClient } from '@edx/frontend-platform/auth';
import {
  getBadges, getLeaderboard, getPointsSummary, getRankingStatus, getStreak, postRankingOptIn,
} from './api';

jest.mock('@edx/frontend-platform/auth');
jest.mock('@edx/frontend-platform', () => ({
  getConfig: () => ({ LMS_BASE_URL: 'http://localhost:18000' }),
}));

const mockGet = jest.fn();
const mockPost = jest.fn();
(getAuthenticatedHttpClient as jest.Mock).mockReturnValue({ get: mockGet, post: mockPost });

const BASE = 'http://localhost:18000/api/gamification/v1';

describe('api', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockPost.mockReset();
  });

  it('getPointsSummary requests the points summary endpoint with course_id', async () => {
    mockGet.mockResolvedValue({ data: { total_points: 10, week_points: 5 } });
    const result = await getPointsSummary('course-v1:x');
    expect(mockGet).toHaveBeenCalledWith(`${BASE}/points/summary`, { params: { course_id: 'course-v1:x' } });
    expect(result).toEqual({ total_points: 10, week_points: 5 });
  });

  it('getStreak requests the streak endpoint with course_id', async () => {
    mockGet.mockResolvedValue({ data: { current_streak: 1, longest_streak: 2, last_active_date: '2026-08-20' } });
    await getStreak('course-v1:x');
    expect(mockGet).toHaveBeenCalledWith(`${BASE}/streak`, { params: { course_id: 'course-v1:x' } });
  });

  it('getBadges requests the badges endpoint with course_id', async () => {
    mockGet.mockResolvedValue({ data: [] });
    await getBadges('course-v1:x');
    expect(mockGet).toHaveBeenCalledWith(`${BASE}/badges`, { params: { course_id: 'course-v1:x' } });
  });

  it('getRankingStatus requests the ranking status endpoint with course_id', async () => {
    mockGet.mockResolvedValue({
      data: {
        course_id: 'course-v1:x', handle: null, opted_in: false, opted_in_at: null,
        handle_generated_at: null, handle_regenerated: false,
      },
    });
    await getRankingStatus('course-v1:x');
    expect(mockGet).toHaveBeenCalledWith(`${BASE}/ranking/status`, { params: { course_id: 'course-v1:x' } });
  });

  it('getLeaderboard requests the leaderboard endpoint for the course', async () => {
    mockGet.mockResolvedValue({ data: { entries: [], viewer_band: null } });
    await getLeaderboard('course-v1:x');
    expect(mockGet).toHaveBeenCalledWith(`${BASE}/leaderboard/course-v1:x`);
  });

  it('postRankingOptIn posts course_id plus the request body', async () => {
    mockPost.mockResolvedValue({
      data: {
        course_id: 'course-v1:x', handle: 'Quiet Falcon 01', opted_in: true,
        opted_in_at: '2026-08-25T00:00:00Z', handle_generated_at: '2026-08-25T00:00:00Z', handle_regenerated: false,
      },
    });
    await postRankingOptIn('course-v1:x', { opted_in: true });
    expect(mockPost).toHaveBeenCalledWith(`${BASE}/ranking/opt-in`, { course_id: 'course-v1:x', opted_in: true });
  });
});
```

- [ ] **Step 4: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/api.test.ts`
Expected: FAIL — `Cannot find module './api'`.

- [ ] **Step 5: Write `api.ts`**

```ts
import { getConfig } from '@edx/frontend-platform';
import { getAuthenticatedHttpClient } from '@edx/frontend-platform/auth';
import type {
  Badge, Leaderboard, OptInRequest, PointsSummary, RankingStatus, Streak,
} from './types';

const baseUrl = () => `${getConfig().LMS_BASE_URL}/api/gamification/v1`;

export async function getPointsSummary(courseId: string): Promise<PointsSummary> {
  const { data } = await getAuthenticatedHttpClient()
    .get(`${baseUrl()}/points/summary`, { params: { course_id: courseId } });
  return data;
}

export async function getStreak(courseId: string): Promise<Streak> {
  const { data } = await getAuthenticatedHttpClient()
    .get(`${baseUrl()}/streak`, { params: { course_id: courseId } });
  return data;
}

export async function getBadges(courseId: string): Promise<Badge[]> {
  const { data } = await getAuthenticatedHttpClient()
    .get(`${baseUrl()}/badges`, { params: { course_id: courseId } });
  return data;
}

export async function getRankingStatus(courseId: string): Promise<RankingStatus> {
  const { data } = await getAuthenticatedHttpClient()
    .get(`${baseUrl()}/ranking/status`, { params: { course_id: courseId } });
  return data;
}

export async function getLeaderboard(courseId: string): Promise<Leaderboard> {
  const { data } = await getAuthenticatedHttpClient().get(`${baseUrl()}/leaderboard/${courseId}`);
  return data;
}

export async function postRankingOptIn(courseId: string, request: OptInRequest): Promise<RankingStatus> {
  const { data } = await getAuthenticatedHttpClient()
    .post(`${baseUrl()}/ranking/opt-in`, { course_id: courseId, ...request });
  return data;
}
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/api.test.ts`
Expected: PASS — all 6 tests.

- [ ] **Step 7: Commit**

```bash
git add src/dashboard/types.ts src/dashboard/api.ts src/dashboard/api.test.ts
git commit -m "Add gamification API client and types

One typed function per v1 endpoint using getAuthenticatedHttpClient;
types mirror the backend JSON verbatim (snake_case, no transform).

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

(Run from `../frontend-app-gamification` — this is a separate git repo from `platform-plugin-gamification`.)

---

### Task 3: Frontend — `react-query` hooks

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/hooks.ts`
- Test: `../frontend-app-gamification/src/dashboard/hooks.test.tsx`

**Interfaces:**
- Consumes: everything from Task 2's `api.ts` and `types.ts`.
- Produces: `usePointsSummary(courseId: string)`, `useStreak(courseId: string)`, `useBadges(courseId: string)`, `useRankingStatus(courseId: string)` — each a `useQuery` result (`.data`, `.isPending`, `.isError`). `useLeaderboard(courseId: string, opts: { enabled: boolean })` — same shape, gated by `opts.enabled`. `useOptIn(courseId: string)` — a `useMutation` result whose `.mutate` takes an `OptInRequest`; invalidates query keys `['gamification', 'ranking-status', courseId]` and `['gamification', 'leaderboard', courseId]` on success. Query key convention every later task must match: `['gamification', <resource>, courseId]` where `<resource>` is one of `'points-summary' | 'streak' | 'badges' | 'ranking-status' | 'leaderboard'`.

- [ ] **Step 1: Write the failing tests**

```tsx
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import * as api from './api';
import {
  useBadges, useLeaderboard, useOptIn, usePointsSummary, useRankingStatus, useStreak,
} from './hooks';

jest.mock('./api');

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}

describe.each([
  ['usePointsSummary', usePointsSummary, 'getPointsSummary', { total_points: 42, week_points: 5 }],
  ['useStreak', useStreak, 'getStreak', { current_streak: 3, longest_streak: 5, last_active_date: '2026-08-20' }],
  ['useBadges', useBadges, 'getBadges', [
    {
      slug: 'first-step', name: 'First Step', description: '', points_bonus: 25,
      earned: true, awarded_at: '2026-08-20T00:00:00Z',
    },
  ]],
  ['useRankingStatus', useRankingStatus, 'getRankingStatus', {
    course_id: 'course-v1:x', handle: 'Quiet Falcon 01', opted_in: true,
    opted_in_at: '2026-08-20T00:00:00Z', handle_generated_at: '2026-08-20T00:00:00Z', handle_regenerated: false,
  }],
])('%s', (_name, hook, apiFnName, fixture) => {
  it('fetches and returns data for the given course', async () => {
    (api[apiFnName as keyof typeof api] as jest.Mock).mockResolvedValue(fixture);
    const { result } = renderHook(() => (hook as (courseId: string) => ReturnType<typeof usePointsSummary>)('course-v1:x'), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(fixture);
    expect(api[apiFnName as keyof typeof api]).toHaveBeenCalledWith('course-v1:x');
  });
});

describe('useLeaderboard', () => {
  it('does not fetch when disabled', () => {
    const { result } = renderHook(() => useLeaderboard('course-v1:x', { enabled: false }), { wrapper });
    expect(result.current.fetchStatus).toBe('idle');
    expect(api.getLeaderboard).not.toHaveBeenCalled();
  });

  it('fetches when enabled', async () => {
    (api.getLeaderboard as jest.Mock).mockResolvedValue({ entries: [], viewer_band: null });
    const { result } = renderHook(() => useLeaderboard('course-v1:x', { enabled: true }), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.getLeaderboard).toHaveBeenCalledWith('course-v1:x');
  });
});

describe('useOptIn', () => {
  it('invalidates ranking-status and leaderboard queries for the course on success', async () => {
    (api.postRankingOptIn as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:x', handle: 'Quiet Falcon 01', opted_in: true,
      opted_in_at: '2026-08-25T00:00:00Z', handle_generated_at: '2026-08-25T00:00:00Z', handle_regenerated: false,
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = jest.spyOn(queryClient, 'invalidateQueries');
    const localWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useOptIn('course-v1:x'), { wrapper: localWrapper });
    result.current.mutate({ opted_in: true });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['gamification', 'ranking-status', 'course-v1:x'] });
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['gamification', 'leaderboard', 'course-v1:x'] });
  });
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npx fedx-scripts jest src/dashboard/hooks.test.tsx`
Expected: FAIL — `Cannot find module './hooks'`.

- [ ] **Step 3: Write `hooks.ts`**

```ts
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  getBadges, getLeaderboard, getPointsSummary, getRankingStatus, getStreak, postRankingOptIn,
} from './api';
import type { OptInRequest } from './types';

export const usePointsSummary = (courseId: string) => useQuery({
  queryKey: ['gamification', 'points-summary', courseId],
  queryFn: () => getPointsSummary(courseId),
});

export const useStreak = (courseId: string) => useQuery({
  queryKey: ['gamification', 'streak', courseId],
  queryFn: () => getStreak(courseId),
});

export const useBadges = (courseId: string) => useQuery({
  queryKey: ['gamification', 'badges', courseId],
  queryFn: () => getBadges(courseId),
});

export const useRankingStatus = (courseId: string) => useQuery({
  queryKey: ['gamification', 'ranking-status', courseId],
  queryFn: () => getRankingStatus(courseId),
});

export const useLeaderboard = (courseId: string, { enabled }: { enabled: boolean }) => useQuery({
  queryKey: ['gamification', 'leaderboard', courseId],
  queryFn: () => getLeaderboard(courseId),
  enabled,
});

export const useOptIn = (courseId: string) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: OptInRequest) => postRankingOptIn(courseId, request),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['gamification', 'ranking-status', courseId] });
      queryClient.invalidateQueries({ queryKey: ['gamification', 'leaderboard', courseId] });
    },
  });
};
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `npx fedx-scripts jest src/dashboard/hooks.test.tsx`
Expected: PASS — all cases (4 parametrized + 2 leaderboard + 1 opt-in).

- [ ] **Step 5: Commit**

```bash
git add src/dashboard/hooks.ts src/dashboard/hooks.test.tsx
git commit -m "Add react-query hooks for the gamification dashboard

One query hook per read endpoint, keyed ['gamification', resource,
courseId]; useLeaderboard is caller-gated via enabled so it's never
called for a learner who hasn't opted in. useOptIn invalidates the
ranking-status and leaderboard queries for the course on success.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 4: Frontend — app shell (routing)

**Files:**
- Modify: `../frontend-app-gamification/src/index.tsx`
- Delete: `../frontend-app-gamification/src/example/` (entire directory: `ExamplePage.tsx`, `ExamplePage.test.tsx`, `index.scss`, `data/README.rst`, `data/.gitkeep`)
- Test: `../frontend-app-gamification/src/dashboard/DashboardPage.test.tsx` (placeholder, filled in by Task 9 — this task only needs the route to exist; verified manually here, not via a new automated test, since `DashboardPage` itself doesn't exist until Task 9)

**Interfaces:**
- Produces: route `/course/:courseId` rendering `DashboardPage` (imported from `./dashboard/DashboardPage`, which Task 9 creates). Until Task 9, this import will fail to compile — so this task creates a temporary minimal `DashboardPage` stub, which Task 9 replaces (not appends to) with the real implementation.
- Consumes: `QueryClient` already instantiated in this file (unchanged from the scaffold).

- [ ] **Step 1: Delete the example page**

```bash
rm -rf src/example
```

- [ ] **Step 2: Add a temporary `DashboardPage` stub**

Create `src/dashboard/DashboardPage.tsx` (Task 9 replaces this file's contents entirely — this is scaffolding, not the final component):

```tsx
const DashboardPage = () => <main>Gamification dashboard placeholder</main>;

export default DashboardPage;
```

- [ ] **Step 3: Wire the router into `src/index.tsx`**

Replace the full contents of `src/index.tsx`:

```tsx
import 'core-js/stable';
import 'regenerator-runtime/runtime';

import {
  APP_INIT_ERROR, APP_READY, subscribe, initialize,
} from '@edx/frontend-platform';
import { AppProvider, ErrorPage } from '@edx/frontend-platform/react';
import { createRoot } from 'react-dom/client';
import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';

import Header from '@edx/frontend-component-header';
import { FooterSlot } from '@edx/frontend-component-footer';
import messages from './i18n';
import DashboardPage from './dashboard/DashboardPage';

import './index.scss';

const queryClient = new QueryClient();

const container = document.getElementById('root');
const root = createRoot(container!);

subscribe(APP_READY, () => {
  root.render(
    <AppProvider>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <Header />
          <Routes>
            <Route path="/course/:courseId" element={<DashboardPage />} />
          </Routes>
          <FooterSlot />
        </BrowserRouter>
      </QueryClientProvider>
    </AppProvider>,
    document.getElementById('root'),
  );
});

subscribe(APP_INIT_ERROR, (error: { message: any }) => {
  root.render(<ErrorPage message={error.message} />, document.getElementById('root'));
});

initialize({
  messages,
});
```

- [ ] **Step 4: Verify the app still builds and type-checks**

Run: `npm run types`
Expected: no errors (confirms the new import paths resolve and `DashboardPage`'s stub satisfies the `Route`'s `element` prop).

Run: `npx fedx-scripts jest`
Expected: PASS with no test files found for the deleted `src/example/` (its tests are gone with it) and no other regressions — `--passWithNoTests` is already set in `package.json`'s `test` script, but running the bare jest binary here should still report 0 failures.

- [ ] **Step 5: Commit**

```bash
git add -A src/index.tsx src/dashboard/DashboardPage.tsx
git commit -m "Wire course-scoped routing into the app shell

Route /course/:courseId now renders DashboardPage (stubbed here,
built out in a later commit). Removes the frontend-template-application
example page it replaces.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 5: Frontend — `PointsSummaryCard`

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/PointsSummaryCard/messages.ts`
- Create: `../frontend-app-gamification/src/dashboard/PointsSummaryCard/PointsSummaryCard.tsx`
- Test: `../frontend-app-gamification/src/dashboard/PointsSummaryCard/PointsSummaryCard.test.tsx`

**Interfaces:**
- Consumes: `usePointsSummary` from `../hooks` (Task 3).
- Produces: `PointsSummaryCard` — default export, props `{ courseId: string }`. Rendered card title text: `"Points"`.

- [ ] **Step 1: Write the failing test**

```tsx
import { render, screen } from '@testing-library/react';
import { IntlProvider } from '@edx/frontend-platform/i18n';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as api from '../api';
import PointsSummaryCard from './PointsSummaryCard';

jest.mock('../api');

function renderCard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <IntlProvider locale="en">
      <QueryClientProvider client={queryClient}>
        <PointsSummaryCard courseId="course-v1:x" />
      </QueryClientProvider>
    </IntlProvider>,
  );
}

describe('PointsSummaryCard', () => {
  it('renders the total and this week\'s delta once loaded', async () => {
    (api.getPointsSummary as jest.Mock).mockResolvedValue({ total_points: 42, week_points: 5 });
    renderCard();
    expect(await screen.findByText('42')).toBeInTheDocument();
    expect(screen.getByText('+5 this week')).toBeInTheDocument();
  });

  it('shows an error alert when the request fails', async () => {
    (api.getPointsSummary as jest.Mock).mockRejectedValue(new Error('network error'));
    renderCard();
    expect(await screen.findByText(/couldn't be loaded/i)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/PointsSummaryCard`
Expected: FAIL — `Cannot find module './PointsSummaryCard'`.

- [ ] **Step 3: Write `messages.ts`**

```ts
import { defineMessages } from '@edx/frontend-platform/i18n';

const messages = defineMessages({
  title: {
    id: 'gamification.pointsSummaryCard.title',
    defaultMessage: 'Points',
    description: 'Heading for the points summary card',
  },
  weekDelta: {
    id: 'gamification.pointsSummaryCard.weekDelta',
    defaultMessage: '+{weekPoints} this week',
    description: 'This week\'s point delta, shown under the total',
  },
  error: {
    id: 'gamification.pointsSummaryCard.error',
    defaultMessage: 'Points couldn\'t be loaded right now.',
    description: 'Error shown when the points summary fails to load',
  },
});

export default messages;
```

- [ ] **Step 4: Write `PointsSummaryCard.tsx`**

```tsx
import { Alert, Card, Spinner } from '@openedx/paragon';
import { FormattedMessage, useIntl } from '@edx/frontend-platform/i18n';
import { usePointsSummary } from '../hooks';
import messages from './messages';

interface Props {
  courseId: string;
}

const PointsSummaryCard = ({ courseId }: Props) => {
  const intl = useIntl();
  const { data, isPending, isError } = usePointsSummary(courseId);

  return (
    <Card>
      <Card.Header title={intl.formatMessage(messages.title)} />
      <Card.Section>
        {isPending && <Spinner animation="border" size="sm" screenReaderText="loading" />}
        {isError && <Alert variant="danger">{intl.formatMessage(messages.error)}</Alert>}
        {data && (
          <>
            <div className="h2 mb-0">{data.total_points}</div>
            <div className="text-muted">
              <FormattedMessage {...messages.weekDelta} values={{ weekPoints: data.week_points }} />
            </div>
          </>
        )}
      </Card.Section>
    </Card>
  );
};

export default PointsSummaryCard;
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/PointsSummaryCard`
Expected: PASS — both tests.

- [ ] **Step 6: Commit**

```bash
git add src/dashboard/PointsSummaryCard
git commit -m "Add PointsSummaryCard

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 6: Frontend — `StreakCard` + `ActivityStrip`

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/StreakCard/messages.ts`
- Create: `../frontend-app-gamification/src/dashboard/StreakCard/ActivityStrip.tsx`
- Create: `../frontend-app-gamification/src/dashboard/StreakCard/StreakCard.tsx`
- Test: `../frontend-app-gamification/src/dashboard/StreakCard/ActivityStrip.test.tsx`
- Test: `../frontend-app-gamification/src/dashboard/StreakCard/StreakCard.test.tsx`

**Interfaces:**
- Consumes: `useStreak` from `../hooks` (Task 3).
- Produces: `ActivityStrip` — default export, props `{ currentStreak: number; lastActiveDate: string | null; referenceDate?: Date }`, renders 7 `data-testid="activity-dot-active"` / `"activity-dot-inactive"` spans. `StreakCard` — default export, props `{ courseId: string }`. Rendered card title text: `"Streak"`.

- [ ] **Step 1: Write the failing test for `ActivityStrip`**

```tsx
import { render, screen } from '@testing-library/react';
import ActivityStrip from './ActivityStrip';

describe('ActivityStrip', () => {
  it('lights up exactly the last N days of a streak, ending on the reference date', () => {
    render(
      <ActivityStrip
        currentStreak={3}
        lastActiveDate="2026-08-20"
        referenceDate={new Date('2026-08-20T12:00:00Z')}
      />,
    );
    const dots = screen.getAllByTestId(/activity-dot/);
    expect(dots).toHaveLength(7);
    expect(screen.getAllByTestId('activity-dot-active')).toHaveLength(3);
    expect(dots.slice(-3).every((dot) => dot.dataset.testid === 'activity-dot-active')).toBe(true);
    expect(dots.slice(0, 4).every((dot) => dot.dataset.testid === 'activity-dot-inactive')).toBe(true);
  });

  it('lights up nothing when there is no streak yet', () => {
    render(<ActivityStrip currentStreak={0} lastActiveDate={null} />);
    expect(screen.queryAllByTestId('activity-dot-active')).toHaveLength(0);
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/StreakCard/ActivityStrip.test.tsx`
Expected: FAIL — `Cannot find module './ActivityStrip'`.

- [ ] **Step 3: Write `ActivityStrip.tsx`**

```tsx
interface Props {
  currentStreak: number;
  lastActiveDate: string | null;
  referenceDate?: Date;
}

const DAY_MS = 24 * 60 * 60 * 1000;

function activeDaySet(currentStreak: number, lastActiveDate: string | null): Set<string> {
  if (!lastActiveDate || currentStreak <= 0) {
    return new Set();
  }
  const last = new Date(`${lastActiveDate}T00:00:00Z`).getTime();
  const days = new Set<string>();
  for (let i = 0; i < currentStreak; i += 1) {
    days.add(new Date(last - i * DAY_MS).toISOString().slice(0, 10));
  }
  return days;
}

const ActivityStrip = ({ currentStreak, lastActiveDate, referenceDate = new Date() }: Props) => {
  const active = activeDaySet(currentStreak, lastActiveDate);
  const days = Array.from({ length: 7 }, (_unused, i) => {
    const d = new Date(Date.UTC(
      referenceDate.getUTCFullYear(), referenceDate.getUTCMonth(), referenceDate.getUTCDate(),
    ) - (6 - i) * DAY_MS);
    return d.toISOString().slice(0, 10);
  });

  return (
    <div className="d-flex" data-testid="activity-strip">
      {days.map((day) => (
        <span
          key={day}
          data-testid={active.has(day) ? 'activity-dot-active' : 'activity-dot-inactive'}
          className={active.has(day) ? 'bg-success' : 'bg-light'}
          style={{
            width: 12, height: 12, borderRadius: '50%', marginRight: 4, display: 'inline-block',
          }}
        />
      ))}
    </div>
  );
};

export default ActivityStrip;
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/StreakCard/ActivityStrip.test.tsx`
Expected: PASS — both tests.

- [ ] **Step 5: Write the failing test for `StreakCard`**

```tsx
import { render, screen } from '@testing-library/react';
import { IntlProvider } from '@edx/frontend-platform/i18n';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as api from '../api';
import StreakCard from './StreakCard';

jest.mock('../api');

function renderCard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <IntlProvider locale="en">
      <QueryClientProvider client={queryClient}>
        <StreakCard courseId="course-v1:x" />
      </QueryClientProvider>
    </IntlProvider>,
  );
}

describe('StreakCard', () => {
  it('renders current and longest streak, and the activity strip, once loaded', async () => {
    (api.getStreak as jest.Mock).mockResolvedValue({
      current_streak: 3, longest_streak: 5, last_active_date: '2026-08-20',
    });
    renderCard();
    expect(await screen.findByText('3')).toBeInTheDocument();
    expect(screen.getByText('5')).toBeInTheDocument();
    expect(screen.getByTestId('activity-strip')).toBeInTheDocument();
  });

  it('shows an error alert when the request fails', async () => {
    (api.getStreak as jest.Mock).mockRejectedValue(new Error('network error'));
    renderCard();
    expect(await screen.findByText(/couldn't be loaded/i)).toBeInTheDocument();
  });
});
```

- [ ] **Step 6: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/StreakCard/StreakCard.test.tsx`
Expected: FAIL — `Cannot find module './StreakCard'`.

- [ ] **Step 7: Write `messages.ts`**

```ts
import { defineMessages } from '@edx/frontend-platform/i18n';

const messages = defineMessages({
  title: {
    id: 'gamification.streakCard.title',
    defaultMessage: 'Streak',
    description: 'Heading for the streak card',
  },
  current: {
    id: 'gamification.streakCard.current',
    defaultMessage: 'Current streak',
    description: 'Label under the current streak number',
  },
  longest: {
    id: 'gamification.streakCard.longest',
    defaultMessage: 'Longest streak',
    description: 'Label under the longest streak number',
  },
  error: {
    id: 'gamification.streakCard.error',
    defaultMessage: 'Streak couldn\'t be loaded right now.',
    description: 'Error shown when the streak fails to load',
  },
});

export default messages;
```

- [ ] **Step 8: Write `StreakCard.tsx`**

```tsx
import { Alert, Card, Spinner } from '@openedx/paragon';
import { useIntl } from '@edx/frontend-platform/i18n';
import { useStreak } from '../hooks';
import ActivityStrip from './ActivityStrip';
import messages from './messages';

interface Props {
  courseId: string;
}

const StreakCard = ({ courseId }: Props) => {
  const intl = useIntl();
  const { data, isPending, isError } = useStreak(courseId);

  return (
    <Card>
      <Card.Header title={intl.formatMessage(messages.title)} />
      <Card.Section>
        {isPending && <Spinner animation="border" size="sm" screenReaderText="loading" />}
        {isError && <Alert variant="danger">{intl.formatMessage(messages.error)}</Alert>}
        {data && (
          <>
            <div className="d-flex gap-4 mb-3">
              <div>
                <div className="h2 mb-0">{data.current_streak}</div>
                <div className="text-muted">{intl.formatMessage(messages.current)}</div>
              </div>
              <div>
                <div className="h2 mb-0">{data.longest_streak}</div>
                <div className="text-muted">{intl.formatMessage(messages.longest)}</div>
              </div>
            </div>
            <ActivityStrip currentStreak={data.current_streak} lastActiveDate={data.last_active_date} />
          </>
        )}
      </Card.Section>
    </Card>
  );
};

export default StreakCard;
```

- [ ] **Step 9: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/StreakCard`
Expected: PASS — all 4 tests (`ActivityStrip` + `StreakCard`).

- [ ] **Step 10: Commit**

```bash
git add src/dashboard/StreakCard
git commit -m "Add StreakCard with a client-derived 7-day activity strip

No per-day-activity endpoint exists; the strip is derived from
current_streak and last_active_date, injected via a referenceDate
prop for deterministic testing.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 7: Frontend — `BadgeCase` + `BadgeTile`

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/BadgeCase/messages.ts`
- Create: `../frontend-app-gamification/src/dashboard/BadgeCase/BadgeTile.tsx`
- Create: `../frontend-app-gamification/src/dashboard/BadgeCase/BadgeCase.tsx`
- Test: `../frontend-app-gamification/src/dashboard/BadgeCase/BadgeCase.test.tsx`

**Interfaces:**
- Consumes: `useBadges` from `../hooks` (Task 3); `Badge` type from `../types` (Task 2).
- Produces: `BadgeTile` — default export, props `{ badge: Badge }`, root element `data-testid="badge-tile-{slug}"`. `BadgeCase` — default export, props `{ courseId: string }`. Rendered card title text: `"Badges"`.

- [ ] **Step 1: Write the failing test**

```tsx
import { render, screen } from '@testing-library/react';
import { IntlProvider } from '@edx/frontend-platform/i18n';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as api from '../api';
import BadgeCase from './BadgeCase';

jest.mock('../api');

function renderCase() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <IntlProvider locale="en">
      <QueryClientProvider client={queryClient}>
        <BadgeCase courseId="course-v1:x" />
      </QueryClientProvider>
    </IntlProvider>,
  );
}

describe('BadgeCase', () => {
  it('shows an earned badge lit and a locked badge with its trigger hint', async () => {
    (api.getBadges as jest.Mock).mockResolvedValue([
      {
        slug: 'first-step', name: 'First Step', description: 'Complete your first activity',
        points_bonus: 25, earned: true, awarded_at: '2026-08-20T00:00:00Z',
      },
      {
        slug: 'on-a-roll', name: 'On a Roll', description: 'Reach a 7-day streak',
        points_bonus: 100, earned: false, awarded_at: null,
      },
    ]);
    renderCase();

    const earned = await screen.findByTestId('badge-tile-first-step');
    expect(earned).toHaveTextContent('First Step');
    expect(earned).not.toHaveTextContent('Complete your first activity');

    const locked = screen.getByTestId('badge-tile-on-a-roll');
    expect(locked).toHaveTextContent('On a Roll');
    expect(locked).toHaveTextContent('Reach a 7-day streak');
  });

  it('shows an error alert when the request fails', async () => {
    (api.getBadges as jest.Mock).mockRejectedValue(new Error('network error'));
    renderCase();
    expect(await screen.findByText(/couldn't be loaded/i)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/BadgeCase`
Expected: FAIL — `Cannot find module './BadgeCase'`.

- [ ] **Step 3: Write `messages.ts`**

```ts
import { defineMessages } from '@edx/frontend-platform/i18n';

const messages = defineMessages({
  title: {
    id: 'gamification.badgeCase.title',
    defaultMessage: 'Badges',
    description: 'Heading for the badge case card',
  },
  error: {
    id: 'gamification.badgeCase.error',
    defaultMessage: 'Badges couldn\'t be loaded right now.',
    description: 'Error shown when the badge catalog fails to load',
  },
  earnedOn: {
    id: 'gamification.badgeCase.earnedOn',
    defaultMessage: 'Earned {date}',
    description: 'Shown under an earned badge with the date it was awarded',
  },
});

export default messages;
```

- [ ] **Step 4: Write `BadgeTile.tsx`**

```tsx
import { Icon } from '@openedx/paragon';
import { EmojiEvents, Lock } from '@openedx/paragon/icons';
import { FormattedMessage } from '@edx/frontend-platform/i18n';
import type { Badge } from '../types';
import messages from './messages';

interface Props {
  badge: Badge;
}

const BadgeTile = ({ badge }: Props) => (
  <div className={`text-center p-3 ${badge.earned ? '' : 'text-muted'}`} data-testid={`badge-tile-${badge.slug}`}>
    <Icon src={badge.earned ? EmojiEvents : Lock} className={badge.earned ? 'text-warning' : 'text-light-700'} />
    <div className="font-weight-bold">{badge.name}</div>
    {badge.earned ? (
      <div className="small text-muted">
        <FormattedMessage {...messages.earnedOn} values={{ date: badge.awarded_at }} />
      </div>
    ) : (
      <div className="small">{badge.description}</div>
    )}
  </div>
);

export default BadgeTile;
```

- [ ] **Step 5: Write `BadgeCase.tsx`**

```tsx
import { Alert, Card, Spinner } from '@openedx/paragon';
import { useIntl } from '@edx/frontend-platform/i18n';
import { useBadges } from '../hooks';
import BadgeTile from './BadgeTile';
import messages from './messages';

interface Props {
  courseId: string;
}

const BadgeCase = ({ courseId }: Props) => {
  const intl = useIntl();
  const { data, isPending, isError } = useBadges(courseId);

  return (
    <Card>
      <Card.Header title={intl.formatMessage(messages.title)} />
      <Card.Section>
        {isPending && <Spinner animation="border" size="sm" screenReaderText="loading" />}
        {isError && <Alert variant="danger">{intl.formatMessage(messages.error)}</Alert>}
        {data && (
          <div className="d-flex flex-wrap">
            {data.map((badge) => <BadgeTile key={badge.slug} badge={badge} />)}
          </div>
        )}
      </Card.Section>
    </Card>
  );
};

export default BadgeCase;
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/BadgeCase`
Expected: PASS — both tests.

- [ ] **Step 7: Commit**

```bash
git add src/dashboard/BadgeCase
git commit -m "Add BadgeCase and BadgeTile

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 8: Frontend — `RankingCard` + `LeaderboardList`

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/RankingCard/messages.ts`
- Create: `../frontend-app-gamification/src/dashboard/RankingCard/LeaderboardList.tsx`
- Create: `../frontend-app-gamification/src/dashboard/RankingCard/RankingCard.tsx`
- Test: `../frontend-app-gamification/src/dashboard/RankingCard/RankingCard.test.tsx`

**Interfaces:**
- Consumes: `useRankingStatus`, `useLeaderboard`, `useOptIn` from `../hooks` (Task 3); `Leaderboard` type from `../types` (Task 2).
- Produces: `LeaderboardList` — default export, props `{ leaderboard: Leaderboard }`, root list `data-testid="leaderboard-entries"`. `RankingCard` — default export, props `{ courseId: string }`. Rendered card title text: `"Ranking"`.

- [ ] **Step 1: Write the failing test**

```tsx
import {
  fireEvent, render, screen, waitFor,
} from '@testing-library/react';
import { IntlProvider } from '@edx/frontend-platform/i18n';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import * as api from '../api';
import RankingCard from './RankingCard';

jest.mock('../api');

function renderCard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <IntlProvider locale="en">
      <QueryClientProvider client={queryClient}>
        <RankingCard courseId="course-v1:x" />
      </QueryClientProvider>
    </IntlProvider>,
  );
}

describe('RankingCard', () => {
  it('shows only the toggle, with no leaderboard fetch, when not opted in', async () => {
    (api.getRankingStatus as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:x', handle: null, opted_in: false, opted_in_at: null,
      handle_generated_at: null, handle_regenerated: false,
    });
    renderCard();
    expect(await screen.findByRole('checkbox')).not.toBeChecked();
    expect(api.getLeaderboard).not.toHaveBeenCalled();
  });

  it('shows the handle and leaderboard, with regenerate disabled once used, when opted in', async () => {
    (api.getRankingStatus as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:x', handle: 'Quiet Falcon 01', opted_in: true,
      opted_in_at: '2026-08-20T00:00:00Z', handle_generated_at: '2026-08-20T00:00:00Z', handle_regenerated: true,
    });
    (api.getLeaderboard as jest.Mock).mockResolvedValue({
      entries: [{ handle: 'Quiet Falcon 01', points_band: '0-49' }], viewer_band: 'top 25%',
    });
    renderCard();
    expect(await screen.findByText('Quiet Falcon 01')).toBeInTheDocument();
    expect(await screen.findByTestId('leaderboard-entries')).toHaveTextContent('Quiet Falcon 01');
    expect(screen.getByRole('button', { name: /regenerate/i })).toBeDisabled();
  });

  it('toggles opt-in when the switch is changed', async () => {
    (api.getRankingStatus as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:x', handle: null, opted_in: false, opted_in_at: null,
      handle_generated_at: null, handle_regenerated: false,
    });
    (api.postRankingOptIn as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:x', handle: 'Quiet Falcon 01', opted_in: true,
      opted_in_at: '2026-08-25T00:00:00Z', handle_generated_at: '2026-08-25T00:00:00Z', handle_regenerated: false,
    });
    renderCard();
    const toggle = await screen.findByRole('checkbox');
    fireEvent.click(toggle);
    await waitFor(() => expect(api.postRankingOptIn).toHaveBeenCalledWith('course-v1:x', { opted_in: true }));
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/RankingCard`
Expected: FAIL — `Cannot find module './RankingCard'`.

- [ ] **Step 3: Write `messages.ts`**

```ts
import { defineMessages } from '@edx/frontend-platform/i18n';

const messages = defineMessages({
  title: {
    id: 'gamification.rankingCard.title',
    defaultMessage: 'Ranking',
    description: 'Heading for the ranking card',
  },
  loadError: {
    id: 'gamification.rankingCard.loadError',
    defaultMessage: 'Ranking status couldn\'t be loaded right now.',
    description: 'Error shown when the ranking status fails to load',
  },
  leaderboardError: {
    id: 'gamification.rankingCard.leaderboardError',
    defaultMessage: 'Leaderboard couldn\'t be loaded right now.',
    description: 'Error shown when the leaderboard fails to load',
  },
  optInLabel: {
    id: 'gamification.rankingCard.optInLabel',
    defaultMessage: 'Show me on the leaderboard',
    description: 'Label for the ranking opt-in toggle',
  },
  regenerate: {
    id: 'gamification.rankingCard.regenerate',
    defaultMessage: 'Get a new handle',
    description: 'Button to regenerate the anonymized ranking handle',
  },
  toggleError: {
    id: 'gamification.rankingCard.toggleError',
    defaultMessage: 'Couldn\'t update your ranking preference. Try again.',
    description: 'Error shown when the opt-in toggle fails to save',
  },
  regenerateError: {
    id: 'gamification.rankingCard.regenerateError',
    defaultMessage: 'Couldn\'t generate a new handle. Try again.',
    description: 'Error shown when regenerating the handle fails',
  },
  viewerBand: {
    id: 'gamification.rankingCard.viewerBand',
    defaultMessage: 'Your position: {band}',
    description: 'The viewer\'s own leaderboard band',
  },
});

export default messages;
```

- [ ] **Step 4: Write `LeaderboardList.tsx`**

```tsx
import { useIntl } from '@edx/frontend-platform/i18n';
import type { Leaderboard } from '../types';
import messages from './messages';

interface Props {
  leaderboard: Leaderboard;
}

const LeaderboardList = ({ leaderboard }: Props) => {
  const intl = useIntl();
  return (
    <div>
      <ol data-testid="leaderboard-entries">
        {leaderboard.entries.map((entry) => (
          <li key={entry.handle}>
            {entry.handle}
            {' · '}
            {entry.points_band}
          </li>
        ))}
      </ol>
      {leaderboard.viewer_band && (
        <div className="text-muted" data-testid="viewer-band">
          {intl.formatMessage(messages.viewerBand, { band: leaderboard.viewer_band })}
        </div>
      )}
    </div>
  );
};

export default LeaderboardList;
```

- [ ] **Step 5: Write `RankingCard.tsx`**

```tsx
import { useState } from 'react';
import {
  Alert, Button, Card, Form, Spinner,
} from '@openedx/paragon';
import { useIntl } from '@edx/frontend-platform/i18n';
import { useLeaderboard, useOptIn, useRankingStatus } from '../hooks';
import LeaderboardList from './LeaderboardList';
import messages from './messages';

interface Props {
  courseId: string;
}

const RankingCard = ({ courseId }: Props) => {
  const intl = useIntl();
  const status = useRankingStatus(courseId);
  const optIn = useOptIn(courseId);
  const leaderboard = useLeaderboard(courseId, { enabled: !!status.data?.opted_in });
  const [actionError, setActionError] = useState<string | null>(null);

  const handleToggle = (optedIn: boolean) => {
    setActionError(null);
    optIn.mutate({ opted_in: optedIn }, {
      onError: () => setActionError(intl.formatMessage(messages.toggleError)),
    });
  };

  const handleRegenerate = () => {
    setActionError(null);
    optIn.mutate({ opted_in: true, regenerate_handle: true }, {
      onError: () => setActionError(intl.formatMessage(messages.regenerateError)),
    });
  };

  return (
    <Card>
      <Card.Header title={intl.formatMessage(messages.title)} />
      <Card.Section>
        {status.isPending && <Spinner animation="border" size="sm" screenReaderText="loading" />}
        {status.isError && <Alert variant="danger">{intl.formatMessage(messages.loadError)}</Alert>}
        {actionError && <Alert variant="danger">{actionError}</Alert>}
        {status.data && (
          <>
            <Form.Switch
              checked={status.data.opted_in}
              onChange={(e) => handleToggle(e.target.checked)}
            >
              {intl.formatMessage(messages.optInLabel)}
            </Form.Switch>
            {status.data.opted_in && (
              <div className="mt-3">
                <div>{status.data.handle}</div>
                <Button
                  variant="tertiary"
                  size="sm"
                  disabled={optIn.isPending || status.data.handle_regenerated}
                  onClick={handleRegenerate}
                >
                  {intl.formatMessage(messages.regenerate)}
                </Button>
                {leaderboard.isPending && (
                  <Spinner animation="border" size="sm" screenReaderText="loading leaderboard" />
                )}
                {leaderboard.isError && (
                  <Alert variant="danger">{intl.formatMessage(messages.leaderboardError)}</Alert>
                )}
                {leaderboard.data && <LeaderboardList leaderboard={leaderboard.data} />}
              </div>
            )}
          </>
        )}
      </Card.Section>
    </Card>
  );
};

export default RankingCard;
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/RankingCard`
Expected: PASS — all 3 tests.

- [ ] **Step 7: Commit**

```bash
git add src/dashboard/RankingCard
git commit -m "Add RankingCard and LeaderboardList

Leaderboard only fetches once opted in (enabled: !!status.data?.opted_in).
Regenerate is disabled once handle_regenerated is true, mirroring the
backend's one-free-regeneration rule.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

### Task 9: Frontend — `DashboardPage` assembly

**Files:**
- Create: `../frontend-app-gamification/src/dashboard/messages.ts`
- Modify: `../frontend-app-gamification/src/dashboard/DashboardPage.tsx` (replaces Task 4's stub entirely)
- Test: `../frontend-app-gamification/src/dashboard/DashboardPage.test.tsx`

**Interfaces:**
- Consumes: `PointsSummaryCard` (Task 5), `StreakCard` (Task 6), `BadgeCase` (Task 7), `RankingCard` (Task 8) — all take `{ courseId: string }`. Reads `courseId` from the route via `useParams` (route registered in Task 4).
- Produces: `DashboardPage` — default export, no props (reads `:courseId` from the router).

- [ ] **Step 1: Write the failing test**

```tsx
import { render, screen } from '@testing-library/react';
import { IntlProvider } from '@edx/frontend-platform/i18n';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import * as api from './api';
import DashboardPage from './DashboardPage';

jest.mock('./api');

describe('DashboardPage', () => {
  it('mounts all four cards for the course in the route', async () => {
    (api.getPointsSummary as jest.Mock).mockResolvedValue({ total_points: 0, week_points: 0 });
    (api.getStreak as jest.Mock).mockResolvedValue({ current_streak: 0, longest_streak: 0, last_active_date: null });
    (api.getBadges as jest.Mock).mockResolvedValue([]);
    (api.getRankingStatus as jest.Mock).mockResolvedValue({
      course_id: 'course-v1:Org+Course+Run', handle: null, opted_in: false, opted_in_at: null,
      handle_generated_at: null, handle_regenerated: false,
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <IntlProvider locale="en">
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={['/course/course-v1:Org+Course+Run']}>
            <Routes>
              <Route path="/course/:courseId" element={<DashboardPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </IntlProvider>,
    );

    expect(await screen.findByText('Points')).toBeInTheDocument();
    expect(screen.getByText('Streak')).toBeInTheDocument();
    expect(screen.getByText('Badges')).toBeInTheDocument();
    expect(screen.getByText('Ranking')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx fedx-scripts jest src/dashboard/DashboardPage.test.tsx`
Expected: FAIL — the stub `DashboardPage` from Task 4 renders only the placeholder text, none of the four card titles.

- [ ] **Step 3: Write `messages.ts`**

```ts
import { defineMessages } from '@edx/frontend-platform/i18n';

const messages = defineMessages({
  title: {
    id: 'gamification.dashboardPage.title',
    defaultMessage: 'Gamification Dashboard',
    description: 'Page heading for the gamification dashboard',
  },
});

export default messages;
```

- [ ] **Step 4: Replace `DashboardPage.tsx`**

```tsx
import { Col, Container, Row } from '@openedx/paragon';
import { useParams } from 'react-router-dom';
import { useIntl } from '@edx/frontend-platform/i18n';
import PointsSummaryCard from './PointsSummaryCard/PointsSummaryCard';
import StreakCard from './StreakCard/StreakCard';
import BadgeCase from './BadgeCase/BadgeCase';
import RankingCard from './RankingCard/RankingCard';
import messages from './messages';

const DashboardPage = () => {
  const intl = useIntl();
  const { courseId } = useParams<{ courseId: string }>();

  if (!courseId) {
    return null;
  }

  return (
    <main>
      <Container className="py-5">
        <h1>{intl.formatMessage(messages.title)}</h1>
        <Row className="mt-4">
          <Col xs={12} md={6}><PointsSummaryCard courseId={courseId} /></Col>
          <Col xs={12} md={6}><StreakCard courseId={courseId} /></Col>
          <Col xs={12} md={6} className="mt-4"><BadgeCase courseId={courseId} /></Col>
          <Col xs={12} md={6} className="mt-4"><RankingCard courseId={courseId} /></Col>
        </Row>
      </Container>
    </main>
  );
};

export default DashboardPage;
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `npx fedx-scripts jest src/dashboard/DashboardPage.test.tsx`
Expected: PASS.

- [ ] **Step 6: Run the full frontend suite, lint, and type-check**

Run: `npx fedx-scripts jest --coverage`
Expected: PASS, all `src/dashboard/**` test files green.

Run: `npm run types`
Expected: no errors.

Run: `npm run lint`
Expected: no errors (fix any reported issues before continuing — do not commit with lint failing).

- [ ] **Step 7: Commit**

```bash
git add src/dashboard/DashboardPage.tsx src/dashboard/DashboardPage.test.tsx src/dashboard/messages.ts
git commit -m "Assemble DashboardPage from the four gamification cards

Reads courseId from the route (/course/:courseId) and passes it to
PointsSummaryCard, StreakCard, BadgeCase, and RankingCard, each
fetching independently.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Final verification (after Task 9)

- Backend: `python -m pytest` and `python manage.py check` in `platform-plugin-gamification` — both clean, same as the handoff doc's baseline (46 passed, 1 skipped) plus Task 1's new tests.
- Frontend: `npm test`, `npm run lint`, `npm run types` in `frontend-app-gamification` — all clean.
- Manual smoke check (optional but recommended before calling this done): `npm start` in `frontend-app-gamification`, visit `http://localhost:8080/course/course-v1:Org+Course+Run` against a running Tutor devstack with the backend addendum installed, confirm all four cards render against real API responses.
