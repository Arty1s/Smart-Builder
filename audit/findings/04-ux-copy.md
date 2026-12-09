# UX Journey Audit — Beam Agent 4

## Scope
Journeys walked in code + live HTTP (backend): landing ? register/login ? first project ? first chat ? submit ? strategy select ? progress ? result ? artifacts ? continue work ? manage ? settings ? admin. Personas: developer, marketer, business owner.

## Findings

### UX-001 — No guided first task after auth
- Severity: P1
- Evidence: `frontend/app/page.tsx` CTAs point to `/login`; final CTA "Open chat" points to `/chat` but there is no onboarding, empty-state guidance beyond "Create your first project".
- Impact: New user lands in chat with no explanation of modes, artifacts, or what to type.

### UX-002 — Sidebar recent conversations do not reopen
- Severity: P1
- Evidence: `frontend/components/layout/Sidebar.tsx` `ConvItem` `onOpen={() => router.push("/chat")}`; sidebar never sets conversation id.
- Impact: Past work cannot be resumed from sidebar; dead navigation.

### UX-003 — Project chat never shows execution result
- Severity: P1
- Evidence: `frontend/components/projects/ProjectChat.tsx` `send()` posts execution then only appends `Started execution #${exec.id}`; no streaming, no artifacts.
- Impact: Project workspace chat is a dead end for results.

### UX-004 — Execution detail hides orchestration value by default
- Severity: P1
- Evidence: `frontend/app/executions/[id]/page.tsx` `showDetails` defaults false; RoutingTransparency only in collapsed "Show details"; live events render `JSON.stringify(ev.payload)`.
- Impact: Users see raw JSON, not an understandable progress/result narrative.

### UX-005 — Dashboard latency stats button cannot work
- Severity: P1
- Evidence: `frontend/app/dashboard/page.tsx` `loadLatencyStats()` calls `api.get('/executions/${id}/events')` expecting JSON; backend `stream_events` returns SSE (`backend/app/api/executions.py:771`).
- Impact: "Load latency & verification stats" always fails (swallowed).

### UX-006 — Attachment controls are permanently disabled
- Severity: P2
- Evidence: `frontend/components/chat/PromptBar.tsx` lines ~185-196 attachment buttons `disabled` with title "Attachments coming soon", despite file validation code above.
- Impact: Misleading controls; advertised capability unavailable.

### UX-007 — Settings contains dead/disabled controls
- Severity: P2
- Evidence: `frontend/app/settings/page.tsx:281-282` "Upgrade plan" disabled; `:302-303` "Change password" disabled; `:331` "Invite member (Coming soon)" disabled; `:298` "Per-session revoke ... Coming soon".
- Impact: Users hit dead ends; internal gap text exposed.

### UX-008 — Strategy select does not change reachable capability
- Severity: P1
- Evidence: `frontend/app/chat/page.tsx` hardcodes `mode = "SINGLE"` and `profile = "BALANCED"`; `RoutingSelect` offers auto/quality/balanced/efficiency/speed/manual but backend entitlements gate modes separately.
- Impact: User cannot actually reach multi-agent modes from chat; strategy labels imply capability not delivered.

### UX-009 — Raw event jargon in progress area
- Severity: P2
- Evidence: `frontend/app/chat/page.tsx` appends `${msg.event}: ${content}` where content is `JSON.stringify(payload)`; stage labels exist but messages are event names + JSON.
- Impact: Non-technical personas cannot interpret progress.

### UX-010 — Duplicate empty-state render
- Severity: P3
- Evidence: `frontend/app/executions/[id]/page.tsx` renders `{!execution && !error && <EmptyState .../>}` twice.

### UX-011 — Sidebar search shortcut is global and surprising
- Severity: P3
- Evidence: `frontend/components/layout/Sidebar.tsx` listens for "/" globally to focus search.
- Impact: Typing "/" in other contexts can steal focus.

### UX-012 — Admin actions use browser alerts
- Severity: P2
- Evidence: `frontend/app/admin/page.tsx` `testProvider`, `testModel`, `triggerBenchmark` use `alert()`.
- Impact: Poor feedback, blocking.

### UX-013 — Models page unexplained evidence labels
- Severity: P2
- Evidence: `frontend/app/models/page.tsx` renders `EvidenceBadge` with SIMULATED/UNVERIFIED/MEASURED/DECLARED/UNKNOWN without explanation.
- Impact: Marketer/business owner cannot interpret.

### UX-014 — Login exposes transport implementation details
- Severity: P3
- Evidence: `frontend/app/login/page.tsx` paragraph: "Authentication is cookie-aware: ... HttpOnly cookie and CSRF token...".
- Impact: Technical jargon on auth screen.

### UX-015 — Pricing CTAs do not start purchase
- Severity: P2
- Evidence: `frontend/app/pricing/page.tsx` and `frontend/app/page.tsx` tier CTAs link to `/login`; pricing page says billing runs in test mode.
- Impact: No conversion path; expectations unclear.

## Persona summary
- Developer: can navigate, but progress/result surfaces are raw JSON; sidebar resume broken.
- Marketer: mode labels and evidence badges unexplained; dead attachment/settings controls.
- Business owner: pricing provisional and no purchase path; subscription state unclear.

## Prioritized fix list
1. Make project chat stream and show results/artifacts (UX-003).
2. Fix sidebar conversation reopen (UX-002).
3. Make execution detail default to human-readable summary + routing transparency (UX-004).
4. Remove/replace dead controls (UX-006, UX-007, UX-015) or label them clearly.
5. Fix dashboard stats endpoint usage (UX-005).
6. Replace raw event JSON with plain-language progress (UX-009).
7. Explain evidence labels and modes (UX-013, UX-008).

## Verdict
Comprehension is poor for non-developers: first task can be submitted, but progress/result and capability boundaries are not understandable without reading code. The orchestration value is asserted, not demonstrated in the main chat flow.
