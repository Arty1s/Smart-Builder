# Intelligent Model Router v3 — Implementation Report (2026-12-12)

Baseline `a463f0f` → this pass.

## Credential status
Still **no authorized inference credential** (no env key, no `auth.json`). Real-model benchmarks and live acceptance remain blocked; routing evidence is demonstrated on declared fixture profiles and is labelled as such. Unblock: `opencode auth login` → `export OPENCODE_API_KEY=...` → `python scripts/activate_provider.py --discover`.

## What was implemented

### Task Intelligence (`task_profile.py`, `analyzer.py`)
- Strict `TaskProfile` with 16 domains, complexity 1–5, deliverable, capabilities/tools, modalities, context estimate, reasoning/accuracy/creativity requirements, freshness, privacy, latency/budget sensitivity, decomposability, validation need, risk, classification provenance/cost.
- Deterministic detectors for every field (domain lexicons, modality, freshness, privacy, creativity, latency, budget, validation, risk). Simple tasks clamp to complexity ≤2 so planning is skipped.
- `analyze()` remains backward compatible; new `analyze_profile()` returns the typed profile.

### Registry & eligibility (`model_profile.py`, `eligibility.py`)
- `ModelProfile` (status, capabilities, modalities, context/output, tool/streaming/structured flags, pricing + verified date, per-domain benchmarks with sample counts, health).
- Hard filters with specific rejection reasons: capability, modality, context capacity, tools/streaming/structured, budget (never rejects on unknown price), provider/model disabled, deprecated status.
- Migration `0010`: `models.lifecycle_status`, `capability_tags`, `release_info`, `verified_at`, and a `model_outcomes` feedback table.

### Ranking (`ranking.py`) — the core of §6
- Normalized factors: quality, task-fit (domain benchmark else benchmark mean else None), expected cost (tokens × price × retry penalty from observed success), speed (p95 latency), reliability (decayed success), availability (status/health/enabled).
- Configurable weights (`ROUTER_W_*`, default .35/.20/.20/.10/.10/.05) and policy adjustments: MAX_QUALITY doubles quality+fit, MAX_EFFICIENCY doubles cost weight with a 0.55 quality floor, FASTEST triples speed, BALANCED neutral.
- Uncertainty penalty (−0.10 × missing-factor ratio − 0.05 × (1−confidence)) so unmeasured models rank conservatively. Deterministic `model_id` tie-break. Full component breakdown exposed for inspection.

### Strategy selection (`strategy.py`, §8)
- Compares SINGLE / SAME_MODEL_MULTI / MULTI_MODEL_MULTI utility using expected quality gain vs cost/latency multipliers and coordination risk; policy-aware; picks SINGLE when validation isn't needed or complexity ≤2; multi-model only with ≥2 domains + validation need.

### Decision receipts (`receipt.py`, §13)
- Structured receipt: task type, complexity, capabilities, policy, strategy, selected models/roles, candidate scores, rejections with reasons, estimates, confidence, trade-offs, `router_version=3.0`, benchmark snapshot. Human explanation generated from the data (no chain-of-thought, no secrets).

### Feedback loop (`feedback.py`, §12)
- `model_outcomes` append-only store; decayed success (30-day half-life), p50/p95 latency, average cost, **cost per successful task**, confidence from sample size; provider errors excluded from quality but counted toward availability; `recompute_aggregates` snapshots stats into `models.extra["stats"]`.

### Admin intelligence (`/intelligence/*`, §19)
- Summary, model profiles with pricing/benchmarks/stats, domain rankings by policy, routing decision history, policy weights with version bump + audit, discovery queue, lifecycle state changes. Honest empty states (live check returned empty for the owner org — no invented numbers).

## Reproducible routing demonstration (evidence)
Fixtures: 5 declared models; real analyzer → eligibility → ranking → strategy. Output (`backend/scripts/router_demo.py`):

| Task | Domain | Strategy | Selected | Est. cost |
|---|---|---|---|---|
| Translate "good morning" to German | translation | SINGLE | cheap-fast (1) | $0.000078 |
| Fix KeyError in billing handler | debugging | SINGLE | strong-code (2) | $0.009267 |
| EU plant-based bakery market report | multi | **MULTI_MODEL_MULTI** | strong-code (2) | $0.006204 |
| Integrate (x²+3x)/x | math | SINGLE | math-reasoner (4, bench .95) | $0.003087 |
| Bakery launch announcement, 120 words | marketing | SINGLE | cheap-fast (1) | $0.000155 |
| Responsive website + contact form | software | SINGLE | strong-code (2) | $0.009267 |

Distinct models selected: `1, 2, 4` — different tasks, different models, different strategies, explainable reasons, and real cost differentiation (translation 100× cheaper than debugging). Hard filters rejected capability-missing models in math (`missing capability: reasoning`) — constraints beat price.

## Tests & verification
- Backend: **588 passed, 7 skipped, 2 xfailed** (was 493) — +44 routing/profile, +37 registry/eligibility/ranking/feedback, +14 intelligence API.
- Frontend: 33 vitest; `tsc` clean; build clean; **Playwright 6/6** against the live app.
- Migrations: `0001→0010` verified on scratch SQLite (46 tables, `model_outcomes`, `lifecycle_status`); live DB healed to 0010.
- Live: `/intelligence/*` endpoints 200 with the owner auto-session; routing history shows v3 rationales.

## Preserved
All prior routers, auth/CSRF/session behavior, execution modes, deliverables, retrieval, billing, storage, observability. No provider favoritism: fixtures include cheap/fast vs strong/expensive and the router chooses per task.

## Known limitations / blockers
1. No real inference → benchmarks and accuracy metrics unmeasured; benchmark-dependent quality is `None` and penalized (never faked).
2. Real benchmark data requires the credential plus a budget cap; the engine and scheduling exist (`/benchmarks/run`).
3. Per-agent routing hook: graph tasks carry model assignment from the router, but dynamic mid-run rerouting is bounded to existing failure/escalation paths.
4. Admin ranking table shows empty for orgs without registered models — correct, but a "register model" shortcut would improve first-run UX.
5. `model_stats` confidence uses a 30-sample ramp — tune with real traffic.
