# Frontend Audit — Beam Agent 2

## Run results

- `npx tsc --noEmit` (frontend/): **PASS** (exit 0, no type errors).
- `npm test` (frontend/): **PASS** — 16 test files, 21 tests passed.
- Live HTTP checks (backend `:8000`, admin@example.com/admin123): `/health` 200; `/auth/login` 200 (returns `access_token` + `access_token`/`refresh_token`/`csrf_token` cookies); `/auth/me`, `/providers` (1), `/models` (3), `/conversations` (6), `/projects` (6), `/executions` (3), `/admin/*`, `/admin/orgs/1/usage` all 200; `/reports/monthly?month=2026-12` **404**; `/artifacts` 0; `/projects/1/preview` **404**; `/executions/1/events` returns an **SSE stream** (not JSON); execution 1 is `CREATED` and its stream terminates with `done: TIMEOUT`.

## Findings

### FE-001 — Dashboard latency/verification stats call an SSE endpoint as JSON
- Severity: P1
- Evidence: `frontend/app/dashboard/page.tsx:88` `api.get<any[]>(`/executions/${ex.id}/events`)`; `frontend/lib/api.ts:78` `apiFetch` calls `res.json()`; live check shows `/executions/1/events` is an SSE stream. Backend BE-001.
- Root cause: no JSON event-list endpoint exists; `apiFetch` throws while parsing the stream, caught and swallowed in `loadLatencyStats`, so latency/verification/escalation stats never populate.

### FE-002 — Project workspace artifacts tab is unscoped and misleading
- Severity: P2
- Evidence: `frontend/app/projects/[id]/page.tsx:78-84` fetches `api.get<any[]>("/artifacts")` (all artifacts) and stores them as project artifacts; live `/artifacts` returns `[]`.
- Root cause: frontend has no project-scoped artifact query and filters nothing; UI reports a global artifact list as if project-owned. Backend BE-004 also scans all artifacts server-side.

### FE-003 — Chat composer attachments are collected but never sent
- Severity: P2
- Evidence: `frontend/app/chat/page.tsx` keeps `attachments`/`attachmentErrors` state and passes them to `PromptBar`, but `send()` never references them; execution is created with only `prompt`, `mode`, `profile`, `strategy`, `conversation_id`, `metadata`.
- Root cause: upload path is not implemented; selected files are silently discarded.

### FE-004 — Composer text is cleared before the request resolves and retry can clobber new input
- Severity: P2
- Evidence: `frontend/app/chat/page.tsx:170-210` (`send`) calls `setPrompt("")` before conversation/execution creation; `lastUserPromptRef` is restored by the Retry button only when `!running`.
- Root cause: optimistic clear with no rollback of the draft on failure; if the user types while an error is shown, Retry overwrites the new draft.

### FE-005 — SSE client mishandles multi-line `data:` and has no resume/auth handling
- Severity: P2
- Evidence: `frontend/lib/sse.ts:35-52` trims and concatenates data lines without `\n`; no `Last-Event-ID`, no 401 handling, no content-type check.
- Root cause: partial SSE spec implementation; long/multi-line events are corrupted and expired tokens surface as generic stream failures.

### FE-006 — Auth token is stored in `localStorage` (XSS-exposed) in addition to cookies
- Severity: P1
- Evidence: `frontend/lib/api.ts` `getToken`/`setToken` use `localStorage.getItem("token")`; `frontend/lib/auth.tsx` `login` stores `res.access_token` there; `downloadArtifact`, `fetchProjectThumbnail`, `fetchArtifactBlob` also read `localStorage`.
- Root cause: bearer token in JS-accessible storage despite HttpOnly cookie support; any XSS can exfiltrate the session.

### FE-007 — Settings theme control bypasses `ThemeProvider`, so changes apply partially
- Severity: P2
- Evidence: `frontend/app/settings/page.tsx` `applyTheme` only toggles the `light` class and writes `localStorage`; `frontend/lib/theme.tsx` `ThemeProvider` manages `light`/`dark`/`system` and removes both classes before applying.
- Root cause: two independent theme systems; toggling only `light` can leave stale `dark` class and does not update provider state until reload.

### FE-008 — `AuthProvider` refetches `/auth/me` on every pathname change
- Severity: P3
- Evidence: `frontend/lib/auth.tsx:30-45` `useEffect` depends on `pathname` and calls `refresh()` (which calls `/auth/me` except on public routes).
- Root cause: no session cache/memoization; every navigation triggers an auth round-trip and can race with page-level fetches.

### FE-009 — Login success can bounce back to `/login` if refresh fails
- Severity: P2
- Evidence: `frontend/lib/auth.tsx:48-57` `login` sets the token then `await refresh()`; if `/auth/me` fails, `user` stays null; `frontend/app/login/page.tsx:24` then `router.push("/chat")`, and `frontend/app/chat/page.tsx:48` redirects to `/login` when `!user`.
- Root cause: login flow assumes refresh succeeds; no error propagation or retry.

### FE-010 — Sidebar fetches the entire model catalog it never renders
- Severity: P3
- Evidence: `frontend/components/layout/Sidebar.tsx:76-90` includes `api.get<Model[]>("/models")` in the initial `Promise.all`.
- Root cause: unused fan-out on every authenticated shell mount.

### FE-011 — `RoutingSelect` independently refetches models
- Severity: P3
- Evidence: `frontend/components/chat/RoutingSelect.tsx:22-33` calls `/models` whenever a user is present; also mounted via `TopBar`/`PromptBar`.
- Root cause: no shared model cache; duplicate `/models` requests across chat surfaces.

### FE-012 — Admin page fan-out has stale errors and no loading state
- Severity: P3
- Evidence: `frontend/app/admin/page.tsx:120-155` fires ~12 requests; `safe()` calls `setError` on failure but never clears it on later success; component renders tabs immediately with empty data.
- Root cause: all-or-nothing error handling and no pending state; one 403/500 leaves a stale banner and empty tables.

### FE-013 — Project edit rollback reads stale `projects` closure
- Severity: P2
- Evidence: `frontend/app/projects/page.tsx:185-190` rollback uses `projects.find(...)` from the render closure instead of the previous state.
- Root cause: optimistic update can restore an outdated snapshot after a failed patch.

### FE-014 — Execution detail renders the empty state twice
- Severity: P3
- Evidence: `frontend/app/executions/[id]/page.tsx:228-231` has two identical `{!execution && !error && <EmptyState .../>}` blocks.
- Root cause: duplicated JSX; harmless but noisy and double-mounts the mascot.

### FE-015 — `ProjectChat` never consumes execution output
- Severity: P2
- Evidence: `frontend/components/projects/ProjectChat.tsx:73-88` creates an execution then only appends `Started execution #${exec.id}`; no SSE consumption.
- Root cause: project chat is fire-and-forget, so users never see results/errors from runs started there.

### FE-016 — Settings calls admin endpoints for non-admin users
- Severity: P2
- Evidence: `frontend/app/settings/page.tsx:57-67` always calls `/admin/limits` and `/admin/entitlements`; `/admin/users` and `/admin/orgs` are guarded by `user.is_admin`.
- Root cause: non-admins trigger predictable 403s (swallowed) and see empty budget/entitlement state; budget save also writes through `/admin/limits`.

### FE-017 — “Revoke all sessions” only logs out the current client
- Severity: P3
- Evidence: `frontend/app/settings/page.tsx:106-113` calls `/auth/logout` then `logout()`; copy claims all devices.
- Root cause: backend exposes no global session revocation; UI overstates capability (documented gap).

### FE-018 — Several settings controls are placeholders
- Severity: P3
- Evidence: `frontend/app/settings/page.tsx` disabled “Upgrade plan”, “Change password”, “Invite member”; “Per-session revoke” marked coming soon.
- Root cause: features are unimplemented but still surfaced as settings rows.

### FE-019 — Selected category placeholder is dropped after the first message
- Severity: P3
- Evidence: `frontend/app/chat/page.tsx` sets `composerPlaceholder` from `handleCategory`, but the non-empty branch passes `placeholder="Ask anything..."` to `PromptBar`.
- Root cause: hardcoded placeholder overrides category-specific placeholder once chatting starts.

### FE-020 — `streamSSE` does not handle 401 or surface auth expiry
- Severity: P2
- Evidence: `frontend/lib/sse.ts:14-20` fetches with credentials but has no 401 branch (unlike `apiFetch`); chat/execution streams just fail and retry.
- Root cause: inconsistent auth handling between REST and SSE.

### FE-021 — `consumeSSE` can invoke `onDone` twice
- Severity: P3
- Evidence: `frontend/lib/sse.ts:62-75` calls `options.onDone()` on a `done` event and again after the loop exits.
- Root cause: missing guard for already-completed streams.

### FE-022 — Project preview object URLs are never revoked
- Severity: P3
- Evidence: `frontend/app/projects/[id]/page.tsx` creates blob URLs via `fetchArtifactBlob`/`URL.createObjectURL` and stores them in `previewUrl`/`thumbUrl` without cleanup on change/unmount.
- Root cause: missing effect cleanup; long sessions leak memory.

### FE-023 — Dashboard deferred stats are an N+1 fan-out (gated but still unbounded)
- Severity: P2
- Evidence: `frontend/app/dashboard/page.tsx:78-95` loops over the first 5 executions and calls `/executions/${id}/events` for each.
- Root cause: client-side aggregation requires per-execution requests; combined with FE-001 it also cannot parse the responses.

### FE-024 — Chat retries can duplicate non-sequenced events
- Severity: P2
- Evidence: `frontend/app/chat/page.tsx:80-110` dedups only when `msg.data.sequence` is present; `seen` is keyed by `${event}:${seq}`.
- Root cause: events without sequence numbers are re-added on every reconnect.

## Per-route wiring

| Route | Status | Notes |
|---|---|---|
| `/` | Fake | Static marketing content; no API calls. |
| `/pricing` | Fake | Static tiers/prices; no billing API. |
| `/faq` | Fake | Static FAQ. |
| `/login` | Fully-wired | `/auth/login`, `/auth/register`, `/auth/me` via `AuthProvider`. |
| `/chat` | Partially-wired | Execution + conversation endpoints work; attachments ignored (FE-003), composer rollback gap (FE-004), SSE issues (FE-005/FE-024). |
| `/models` | Fully-wired | Read-only `/models` + `/providers`; filters/compare client-side. |
| `/projects` | Fully-wired | CRUD + pin/archive via `/projects`; optimistic rollback bug (FE-013). |
| `/projects/[id]` | Partially-wired | Project/conversation/workspace endpoints work; artifacts unscoped (FE-002), preview 404 for seeded data, object-URL leaks (FE-022). |
| `/dashboard` | Partially-wired | Monthly/org usage endpoints work; latency stats broken (FE-001/FE-023). |
| `/reports/monthly` | Fully-wired | `/reports/monthly` with 404 → empty state (live 404 for 2026-12). |
| `/settings` | Partially-wired | Local prefs + some admin endpoints; many disabled/gap controls (FE-016/FE-017/FE-018). |
| `/admin` | Partially-wired | Real admin endpoints, but fan-out/stale-error issues (FE-012); mutating controls wired. |
| `/executions/[id]` | Partially-wired | REST + SSE wired; duplicate empty state (FE-014); retry uses derived strategy. |
