# Strategy & Copy Audit — Beam Agent 8

## Findings

### ST-001 — Internal execution-mode identifiers shown to users
- Severity: P1
- Evidence: `frontend/app/page.tsx` tier features ("Single-model execution (SINGLE)", etc.); `frontend/app/pricing/page.tsx` same; `frontend/app/faq/page.tsx` "Basic includes single-model execution (SINGLE)...".
- Issue: Ordinary users see enum-like tokens instead of outcomes.

### ST-002 — Claims exceed implementation: quota enforcement
- Severity: P1
- Evidence: `frontend/app/pricing/page.tsx` says "Hard caps and quotas enforced before enqueue"; backend `_check_quota`/`_enforce_entitlement` swallow exceptions (`backend/app/api/executions.py:100-124`, `74-98`).
- Issue: Enforcement can silently fail, contradicting the claim.

### ST-003 — Claims exceed implementation: routing transparency default-hidden
- Severity: P2
- Evidence: Pricing/landing promise "Routing transparency for each execution"; UI hides RoutingTransparency behind "Show details" (`frontend/app/executions/[id]/page.tsx`).
- Issue: Promise not delivered in default view.

### ST-004 — Subscription state lacks clarity and upgrade path
- Severity: P2
- Evidence: `frontend/app/settings/page.tsx` Subscription section shows tier/allowed modes but "Upgrade plan" disabled "Coming soon"; budget writes via admin limits; "Subscription prices are provisional...".
- Issue: User cannot understand or change plan.

### ST-005 — Billing/test-mode internal status exposed
- Severity: P3
- Evidence: `frontend/app/pricing/page.tsx` "Billing runs in test mode by default; real billing provider integration is not wired."; FAQ says "Billing runs in test mode".
- Issue: Appropriate honesty, but presented as product copy; could be relegated to status page.

### ST-006 — Jargon in auth/settings surfaces
- Severity: P2
- Evidence: `frontend/app/login/page.tsx` "cookie-aware... HttpOnly cookie and CSRF token"; `frontend/app/settings/page.tsx` "Per-session revoke ... Not exposed by backend (gap)".
- Issue: Implementation details exposed to ordinary users.

### ST-007 — Grammar/encoding defect
- Severity: P3
- Evidence: `frontend/components/efficiency/EfficiencyReport.tsx:209` contains `\xef\xbf\xbd` (replacement char) in "Range: ... ?".
- Issue: Visible mojibake.

### ST-008 — Buzzword-heavy positioning
- Severity: P3
- Evidence: Landing hero: "We challenge your blind loyalty towards AIs."; footer same.
- Issue: Marketing phrasing without concrete proof.

### ST-009 — Pricing consistency
- Severity: P3 (pass)
- Evidence: `frontend/app/page.tsx` and `frontend/app/pricing/page.tsx` both show €9.99/€19.99/€39.99 and "Provisional — subject to change" tags.
- Issue: Consistent; good.

### ST-010 — Weakest persuasion point
- Severity: P1
- Evidence: Default chat hardcodes SINGLE mode (`frontend/app/chat/page.tsx`); multi-agent modes only via admin entitlements; demo uses mock provider (`backend/seed.py`); no side-by-side flagship comparison in product flow.
- Issue: A $20 buyer is asked to believe orchestration beats one model, but cannot experience or verify it in the default path. The core value proposition is unproven in-product.

## Prioritized fix list
1. Replace mode enum labels with user-facing outcomes (ST-001).
2. Fix or qualify quota-enforcement claim (ST-002).
3. Make orchestration value demonstrable in default chat flow (ST-010).
4. Clarify subscription state and upgrade path (ST-004).
5. Remove internal transport/gap jargon from user copy (ST-006).
6. Fix encoding defect (ST-007).

## Verdict
Copy is honest about provisional pricing and mock data, but the central persuasion ("beats one flagship model") is not substantiated in the default user journey; internal identifiers and implementation details leak into user-facing text.
