# Routing Unification Audit — two scoring systems, one silent fork

**Auditor role:** independent architectural audit (no production code modified).
**Scope:** `backend/app/services/ranking.py:rank()` as used by
`GET /intelligence/rankings` vs `backend/app/services/router.py:ModelRouter.route()`
as used by production dispatch (`backend/app/api/executions.py:_route`).
**Probe suite:** `backend/tests/test_routing_consistency_probe.py` (37 tests:
7 passed characterization/landscape tests, 30 `xfail(strict=True)` defect probes).
**Existing suites run:** `test_ranking.py` + `test_ranking_calibration.py` +
`test_router_verification.py` = **52 passed**;
`test_routing_v2.py` + `test_eligibility.py` + `test_system_load.py` +
`test_intelligence_api.py` = **64 passed**. No regressions introduced (audit-only).

## 0. Verdict

The recommendations endpoint and the dispatch router are **not two views of one
pipeline**. They share a load-snapshot helper and a policy *vocabulary*, and
almost nothing else: different candidate builders, different evidence defaults,
different eligibility rules, different strategy resolution, different factor
sets, different weights, different thresholds, and different meanings for the
same policy names (`MAX_QUALITY`, `MAX_EFFICIENCY`, `FASTEST`, `MANUAL`).

Measured on identical-evidence fixtures (§3), top-1 agreement is only
**68.8% (165/240)** function-to-function and **63.8% (153/240)** for the
wiring users actually get (endpoint vs default dispatch). That is not a
tie-breaking nuance; in roughly **1 of every 3** tradeoff-rich decisions the
model an admin is shown as "ranked #1 for policy X" is not the model that
would execute under policy X, with no signal anywhere that the two differ.

Beyond scoring, dispatch silently (a) prices unknown-price models at **$0 and
selects them under a $0.001 budget**, (b) inflates every dispatch cost estimate
**1000×** through a price-unit mislabel, (c) fabricates `bench=0.7 / lat=500ms`
evidence in the candidate builder, and (d) can never apply org routing policy
or measured history in production, because `_route` passes neither a session,
an org id, nor `observed_stats` to the router. The rankings endpoint, for its
part, never calls eligibility at all and passes no history, so its
reliability/speed factors are structurally always absent there.

Severity key: **Critical** = wrong model executes / money or eligibility
safety violated silently. **High** = recommendation ≠ execution for a named
policy. **Medium** = divergence in edge cases or auditability loss.
**Low** = cosmetic/config drift. Effort: S ≲ ½ day, M ≲ 3 days, L > 3 days
(single engineer, incl. tests). Risk = regression risk of the fix.

---

## 1. The two pipelines as wired today (not as documented)

| Stage | Rankings endpoint (`/intelligence/rankings`) | Production dispatch (`executions._route`) |
|---|---|---|
| Candidates | `build_profiles(db, org)` — all visible models incl. disabled/deprecated (`model_profile.py:159`) | Raw SQL `WHERE m.is_enabled=1 AND p.is_enabled=1` (`executions.py:440-444`), dicts from `_routing_candidates` (`executions.py:433`) |
| Load attach | `system_load.enrich_profiles` (`intelligence.py:441`) | `snapshot_from_db` inside `_routing_candidates` (`executions.py:457`) — the one genuinely shared piece |
| Eligibility | **none** — `rank()` is called on every profile (`intelligence.py:445`) | SQL pre-filter + router `_hard_filter_reasons` (`router.py:714`) |
| History | **none** (`rank(..., history=None)` default) → reliability & speed always `None` | **none reach the router** — no `observed_stats`, no session (`executions.py:554`) |
| Strategy | `?policy=` query param straight into `rank()` (`intelligence.py:417,445`); unknown → silently `BALANCED` (`ranking.py:496`) | `payload.strategy` only; `resolve_strategy()` result **discarded** (`executions.py:547-548`); org never passed |
| Scoring | `ranking.rank`: 6 factors, renormalized over present factors, dedupe, uncertainty penalty, retry-inflated cost (`ranking.py:513`) | `router.route`: legacy profile weights (`router.py:179`) or strategy composite `bench/observed/cost/latency` (`router.py:188`), pure sort keys per strategy (`router.py:909`) |
| Thresholds | none (BALANCED); quality ≥0.55 filter only for MAX_EFFICIENCY, kept-best fallback (`ranking.py:701`) | profile threshold rejects before scoring: BALANCED 0.60 / QUALITY 0.80 / ECONOMY·SPEED 0.50 (`router.py:172,1252`) |
| Persisted audit | n/a (live recompute) | only `candidates/rationale/estimated_cost` saved (`executions.py:596-605`); breakdown, receipt, `is_assumption` dropped |

A third decision also fires in dispatch — `strategy.select_strategy` chooses the
execution *mode* (SINGLE/MULTI…) in `_enqueue_execution` (`executions.py:717`)
and again inside the router's `_finalize_v3` (`router.py:1044`). It does not
choose the model, but it consumes the same fabricated candidate evidence
(RU-19), so mode estimates inherit the same input defects.

---

## 2. What already agrees (so unification does not break it)

- Load mathematics is identical: latency inflation `1+2·(1−load)` and score
  multiplier `0.6+0.4·load` (`ranking.py:313,645` ≡ `router.py:852,856`), and
  both paths attach snapshots from `system_load.snapshot_from_db`.
- Eligibility *verdicts* already agree for: declared-empty capabilities,
  provider disabled/unhealthy, known-too-small context window, declared
  `supports_tools=False` when tools required, and rate-limited/circuit-open
  snapshots (probe `test_eligibility_agreements_already_hold` passes).
- On simple, non-tradeoff fixtures the systems agree (e.g. every policy on
  `hand/tradeoff3` and `hand/cheap_vs_strong` under identical evidence).
  Divergence concentrates exactly where policies are supposed to matter:
  quality↔cost↔latency↔reliability tradeoffs.

---

## 3. Quantified divergence (probe-measured, not opinion)

Fixtures: 8 hand-built tradeoff scenarios + a deterministic pseudo-random grid
(seed `20261213`, 60 trials × 4 models, bench∈[0.45,0.98], prices/latency/
success drawn independently) × 4 policies. Identical evidence is supplied to
both systems (see probe module docstring for the mapping; token basis aligned
2000 in / 768 out). "Prod-strategy" = endpoint wiring (`rank(history=None)`)
vs dispatch with `strategy=` set but no observed stats/session (today's
`_route`); "prod-legacy" = endpoint vs dispatch **without** `strategy=`
(the default when `payload.strategy` is null → legacy profile path).

### 3.1 Random grid — top-1 divergences per policy (of 60 per cell)

| Policy | Identical-evidence (func) | Prod-strategy | Prod-legacy (default dispatch) |
|---|---|---|---|
| BALANCED | 14 (23.3%) | 11 (18.3%) | 19 (31.7%) |
| MAX_QUALITY | 17 (28.3%) | 12 (20.0%) | 20 (33.3%) |
| MAX_EFFICIENCY | 21 (35.0%) | 15 (25.0%) | 18 (30.0%) |
| FASTEST | 23 (38.3%) | 26 (43.3%) | 30 (50.0%) |
| **Total** | **75/240 (31.3%)** | **64/240 (26.7%)** | **87/240 (36.3%)** |

### 3.2 Hand scenarios — top-1 agreements (of 8 per policy, identical evidence)

| Policy | Agreements | Diverging scenarios |
|---|---|---|
| BALANCED | 6/8 | allbelow_eachother, lowbench_cheap |
| MAX_QUALITY | 5/8 | allbelow_eachother, load_saturated_best, reliability_split |
| MAX_EFFICIENCY | 6/8 | load_saturated_best, lowbench_cheap |
| FASTEST | 5/8 | efficiency_trap, fast_vs_quality, lowbench_cheap |

Totals: identical-evidence 22/32 agree (31% diverge); prod-strategy 21/32;
prod-legacy 24/32. Locked in by
`test_landscape_hand_scenarios_top1_agreement_counts` and
`test_landscape_random_grid_top1_agreement_counts` — **update these counts
deliberately as defects are fixed.**

*Bias disclosure:* independent uniform draws overstate tradeoff conflict vs a
real registry where attributes correlate. Treat 31–36% as "divergence rate on
tradeoff-rich fixtures", not a production-traffic estimate. The qualitative
finding — every policy diverges structurally — does not depend on the draw.

---

## 4. Divergence catalogue

Each item: probe result · code location · severity · recommended fix (effort/risk).

### RU-01 — BALANCED is two different formulas — **High**
Probe: `allbelow_eachother` BALANCED — ranking picks `c` (bench .70, cheapest,
fastest), router picks `a` (bench .85). Ranking BALANCED = weighted mean of
quality .35 / task_fit .20 / cost .20 / speed .10 / reliability .10 /
availability .05, renormalized over *present* factors with dedupe halving and
an uncertainty penalty (`ranking.py:70,627-639`). Router BALANCED = 
`.40·bench + .30·observed − .20·cost_norm − .10·latency` (strategy path,
`router.py:188,1465`) or profile weights `.40/.20/.20/.20` (legacy,
`router.py:1419`). No availability, no distinct task_fit, no penalty in the
router; no observed-blend in ranking. *Fix:* single scoring function (router
as authority, §5 Phase 3); ranking reimplemented on top of it. **Effort L, risk M.**

### RU-02 — Quality thresholds differ per system, per policy — **High**
Ranking BALANCED has **no** quality floor; MAX_EFFICIENCY filters at 0.55 with
keep-best fallback (`ranking.py:701-720`). Router rejects below the *profile*
threshold before scoring (BALANCED 0.60 even when strategy=MAX_EFFICIENCY,
`router.py:1252`). Probes: bench-0.50 `cheaplow` is ranking's BALANCED #1 but
router-rejected (`lowbench_cheap`); bench-0.57 `q57` is ranking MAX_EFFICIENCY
#1 but router-rejected. The same user-visible policy therefore has different
eligible sets. *Fix:* one threshold table keyed by strategy, applied in the
shared eligibility stage. **Effort S, risk L.**

### RU-03 — Ranking `MAX_QUALITY` does not mean maximum quality — **High**
MAX_QUALITY in ranking merely doubles quality/task_fit weights
(`ranking.py:498-500`); cost/speed/reliability can still outvote quality.
Probe `reliability_split`: ranking MAX_QUALITY picks `flaky` (bench .85,
success .40, cheap, fast) over `reliable` (success .99); router MAX_QUALITY
sorts by `quality_combined` (bench+observed blend, `router.py:923`) and picks
`reliable`. `allbelow_eachother` MAX_QUALITY also diverges (`.70` model beats
`.85`). A policy whose name promises an ordering invariant is broken.
*Fix:* define MAX_QUALITY as pure `quality_combined` sort in the single
pipeline (router semantics). **Effort S (in shared scorer), risk M** (visible
ranking changes — intended).

### RU-04 — `MAX_EFFICIENCY`: weighted blend vs pure cheapest — **High**
Ranking: cost weight ×2 inside the weighted score + 0.55 quality floor
(§RU-02). Router: sort key `(cost, −quality, …)` — cheapest eligible, full
stop (`router.py:926-928`). Probe `lowbench_cheap`: ranking picks `top`
(bench .9, 4× price of `mid`), router picks `mid`. These are different
products sharing one label; an admin choosing "efficiency" to save money can
be shown the expensive model while dispatch buys the cheap one (or vice versa
via prod-legacy ECONOMY threshold 0.50, which picks the .50-bench model both
others reject). *Fix:* pick one semantics (recommend: cheapest among
quality≥floor, floor from RU-02 table) in shared scorer. **Effort S, risk M.**

### RU-05 — `FASTEST` in ranking is not fastest — **High**
Ranking triples speed weight (`ranking.py:503-504`) but still returns the
weighted-score winner. Probe `fast_vs_quality`: ranking FASTEST picks
`slowstrong` (200 ms, bench .98) over `fastweak` (100 ms); router FASTEST is
pure min-latency (`router.py:929`). Random-grid FASTEST is the worst cell in
every wiring (38–50% divergence). *Fix:* FASTEST = argmin latency_used in
shared scorer. **Effort S, risk L.**

### RU-06 — FASTEST latency *source* differs (p95 vs avg vs e2e vs candidate) — **High**
Ranking latency = history `p95_latency_ms` → `p95` → `avg_latency_ms`
(`ranking.py:346-351`), overridden by `expected_end_to_end_latency_s` when
present (`ranking.py:571`). Router observed latency = `avg_latency_ms` only
(`router.py:1455`); candidate fallback = `latency_ms` key-order
(`router.py:272`). Probe: `p95fast_avgslow` (p95 100 / avg 1000) vs
`p95slow_avgfast` (1000/100) — ranking picks the first, router the second,
on identical numbers. The e2e override has no router equivalent at all
(passing characterization probe). *Fix:* one `latency_used` definition
(recommend p95 if present else avg else candidate, e2e honoured in both),
computed once in shared evidence attach. **Effort M, risk M.**

### RU-07 — Router FASTEST ignores its own observed latency in the sort — **High**
`used_latency` (observed avg × inflation) feeds the composite score and
`latency_ms_used`, but `CandidateScore.latency_estimate` is set from the
*candidate* latency (`router.py:1516-1520`) and the FASTEST sort key reads
`latency_estimate` (`router.py:930`). Probe: candidate latencies tied at
500 ms, observed avgs 5000 ms vs 50 ms → router selects the 5000 ms model
(by id tiebreak) while its own breakdown says 50 ms. Internal inconsistency,
independent of ranking. *Fix:* sort FASTEST by `latency_ms_used`; set
`latency_estimate = latency_ms_used`. **Effort S, risk L.**

### RU-08 — `MANUAL` means opposite things — **High**
Ranking: `manual → BALANCED` alias, no target concept (`ranking.py:92-95`);
the endpoint happily returns a "top-1" for `?policy=MANUAL`. Router:
MANUAL requires `manual_model_id`, validates hard filters only (bench
threshold bypassed via `hard_ok`, `router.py:1278`), never substitutes
(`router.py:1271`). Probe: user pick `weak` (bench .50) executes under
MANUAL while ranking MANUAL still crowns `top`. There is no way to express
the same MANUAL request to both systems. *Fix:* rankings endpoint accepts
`manual_model_id`; without it, MANUAL returns `selected=null,
manual_required=true` instead of a fake top-1. **Effort S, risk L.**

### RU-09 — Load discounts apply everywhere except where the router sorts — **High**
Ranking discounts final score ×(0.6+0.4·load) for every policy
(`ranking.py:640-649`). Router multiplies the composite score
(`router.py:1468`) but its MAX_QUALITY/MAX_EFFICIENCY sort keys use load only
as a tiebreak (`router.py:923-928`), and MANUAL annotates load without
penalizing (`router.py:1312`). Probe `load_saturated_best` (best model at
load_score 0.0): ranking picks `idleweak` under MAX_QUALITY/MAX_EFFICIENCY;
router picks the saturated `bestbusy`. *Fix:* apply load multiplier to the
sort-relevant quantity per strategy (or fold into latency_used/cost_used),
inside the shared scorer. **Effort S, risk M.**

### RU-10 — Lifecycle status: eligibility rejects deprecated/discovered; router ignores them — **Critical**
`filter_eligible` rejects any status outside `active/experimental/degraded`
(`eligibility.py:87,116-123`). Router `_normalize_candidate` only forces
`enabled=False` for DISABLED/INACTIVE/BROKEN (`router.py:489`); a deprecated
or discovered-but-enabled model passes hard filters and can execute.
Dispatch SQL also has no lifecycle filter (`executions.py:444`). Probes:
both statuses keep in router, reject in eligibility. Conversely the endpoint
*ranks* deprecated models (availability 0.2, `ranking.py:103`) with no
rejection — three different treatments of the same row.
*Fix:* shared eligibility (§5 Phase 1) with status allow-list; SQL pre-filter
removed in favour of the shared check so rejections are recorded.
**Effort M, risk M.**

### RU-11 — Model-level unhealthiness is invisible to the router — **High**
Eligibility rejects `profile.healthy=False` (`eligibility.py:110`, where
model_profile sets `healthy = provider_enabled AND provider_healthy`,
`model_profile.py:298`). Router candidates have no model-health field at
all; only provider health is checked (`router.py:531`). Probe: model
unhealthy + provider healthy → eligibility rejects, router keeps.
*Fix:* candidate builder carries model health (or shared eligibility on
profiles makes the question moot). **Effort S, risk L.**

### RU-12 — Undeclared capabilities pass the router, fail eligibility — **High**
Router skips the capability check entirely when the key is absent
(`capabilities_declared`, `router.py:724`). Eligibility treats empty set as
missing (`eligibility.py:132`). Probe: profile with no caps vs candidate
with no `capabilities` key → eligibility rejects, router keeps. Any producer
that omits the key (a bug, a new registry source) silently disables a hard
filter in dispatch. *Fix:* undeclared = reject when capabilities are
required (shared check). **Effort S, risk M** (may newly reject malformed
candidates — intended, but surface counts first).

### RU-13 — Capability semantics: exact-match vs canonical-alias — **Medium**
Eligibility: literal membership (`eligibility.py:133`). Router: canonicalizes
via `CAPABILITY_ALIASES`, plus `general` satisfies chat/qa/reasoning and `all`
satisfies anything (`router.py:396-402`). Probes: `{"code"}` vs required
`coding` (router keeps, eligibility rejects); `{"general"}` vs `chat` (same
split). DB capability rows are free-text (`model_profile.py:196`), so alias
spelling is a real-world trigger. *Fix:* single canonical capability function
(router's) used by shared eligibility. **Effort S, risk L.**

### RU-14 — Unknown context window passes the router — **Medium**
Eligibility rejects `None < min_context` (`eligibility.py:139-146`). Router
checks `if candidate["context_window"] and …` — 0/unknown always passes
(`router.py:729`). Executions builder emits `context_window or 0`
(`executions.py:490`), manufacturing "unknown" for every NULL row.
*Fix:* shared check: unknown rejects when a minimum is required.
**Effort S, risk M.**

### RU-15 — Over-budget verdicts use different token assumptions — **Medium**
Eligibility estimates at fixed 2000 in / 800 out (`eligibility.py:25,158`).
Router estimates at analysis `needed_tokens` and `complexity*256` out
(`router.py:1170`). Probe: $10/$20-per-1M model, budget $0.05 — eligibility
est. $0.036 keeps; router at 100k-token context est. $1.015 rejects.
Same model, same budget, opposite verdicts, both "correct" locally.
*Fix:* eligibility takes the caller's token estimate (thread it through);
budget_guard token constants become the fallback only. **Effort M, risk M.**

### RU-16 — Unknown pricing is $0.00 in the router (selects under tiny budgets) — **Critical**
Eligibility with `hard_budget=True` rejects with `"unknown pricing with hard
budget"` (`eligibility.py:165`, `budget_guard.py:83`). The router has no
hard-budget concept: missing prices normalize to `0.0`
(`router.py:483`), cost estimate 0.0 passes any budget
(`router.py:753`), and the model becomes the cheapest — i.e. it *wins*
MAX_EFFICIENCY/ECONOMY. Probe: executions-shaped mystery candidate is
selected at $0.00 under a $0.001 budget with strategy=MAX_EFFICIENCY.
Production mitigations exist **outside** the router (create-endpoint guard
`executions.py:918`, reachable only when `payload.hard_budget` or an org
policy sets it), so the router — the supposed authority — is unsafe by
default and every other caller (worker reroute, tests, future endpoints)
inherits the hole. Ranking treats unknown price as `cost=None`, excluded
component (`ranking.py:253`) — a third behaviour.
*Fix:* cost `None` propagation in router (exclude from budget-pass and from
cheapest-wins; reject under hard budget in shared eligibility).
**Effort M, risk M.**

### RU-17 — Saturated load: hard reject upstream, discount-only in dispatch — **Medium**
Eligibility rejects `saturated=True` snapshots outright
(`eligibility.py:189`); router merges only rate-limit/quota/circuit into
hard filters (`router.py:507`) and merely discounts saturated models
(`router.py:500` comment states this is deliberate so a sole option remains
selectable). Probe agrees with the code comment: eligibility rejects,
router keeps. Either behaviour may be right for MANUAL; for automatic
strategies they cannot both be. *Fix:* decide per-strategy (saturated =
hard reject for AUTOMATIC/…, allowed-with-warning for MANUAL) in shared
eligibility. **Effort S, risk M.**

### RU-18 — Strategy resolution exists only in documentation for both endpoints — **High**
Intended precedence user > org > default lives in `policy.resolve_strategy`
(`policy.py:200`). Reality:
- Rankings: `?policy=` goes straight to `rank()`; unknown values silently
  become BALANCED (`ranking.py:496`, characterization-probed), while
  `resolve_strategy("NONSENSE", org=MAX_QUALITY)` correctly falls through to
  the org row. The endpoint never consults org policy.
- Dispatch: `_route` calls `resolve_strategy(preference=strategy, db_session=db)`
  **and discards the return value** (`executions.py:547-548`), then calls
  `ModelRouter.route(..., candidates, strategy=…)` with no `db_session`,
  no `organization_id`, no `observed_stats` (`executions.py:554`). Inside
  `route()`, org lookup therefore always sees `session=None`
  (`policy.py:150`) and measured history always resolves to `{}`.
  `test_org_policy_override_order` passes only because it calls the router
  directly with a session — a wiring production never uses.
*Fix:* endpoint resolves via `resolve_strategy(user?policy, db, org)` and
returns `strategy_source`; `_route` passes `db_session=db,
organization_id=org, observed_stats=<shared attach>`. **Effort M, risk M**
(org policies will start taking effect — that is the point; shadow first).

### RU-19 — Dispatch candidate builder fabricates evidence (0.7 / 500 ms) — **Critical**
`_routing_candidates` emits `"bench_score": float(extra.get("bench_score") or 0.7)`
and `"latency_ms": float(extra.get("latency_ms") or 500.0)`
(`executions.py:494-495`). Consequences, all probed:
1. Every model without those scalar extra keys routes on invented
   bench 0.7 (passes the 0.60 BALANCED threshold!) and latency 500 ms.
2. A *real* `bench_score=0.0` is overridden to 0.7 by `or`.
3. The domain benchmark dict that `build_profiles` reads
   (`extra["benchmark"]`, `model_profile.py:256`) and measured
   `BenchmarkResult` aggregates (`intelligence.py:167`) never reach dispatch;
   one scalar must serve every task category.
4. Because the key is present, `bench_unmeasured` is False
   (`router.py:522`) — the router's own uncertainty penalty never fires, and
   `latency_assumed` is False. The fabrication is laundered into "measured".
*Fix:* builder emits `None`/absent for unknown bench/latency (router then
flags assumptions honestly), carries the benchmark dict, and both endpoints
share one candidate builder. **Effort M, risk M.**

### RU-20 — Receipts/persistence label assumptions away — **High**
The router breakdown does flag `is_assumption` and sets
`benchmark_snapshot[model]=None` when bench was assumed
(`router.py:1054`). But the receipt's candidate components present the
assumed numbers as measurements (`bench_score 0.7, reliability 0.9,
expected_cost 0.0`, `receipt.py:151`) with confidence derived from them
(`receipt.py:230`), and no latency/success assumption is recorded anywhere.
Worse, `_route` persists only `candidates/rationale/estimated_cost`
(`executions.py:596`) — breakdown and receipt are dropped, so the stored
`RoutingDecision` cannot reconstruct what was assumed. Probe
`test_assumed_evidence_characterization_…` pins all three facts.
*Fix:* persist receipt+breakdown (additive column/JSON), receipt candidates
carry `assumptions` per factor, confidence computed only from measured
factors. **Effort M, risk L.**

### RU-21 — Price-unit mislabel inflates dispatch costs 1000× — **Critical**
`_routing_candidates` selects `input_cost_per_1m` (USD per **1M**) and emits
it as `"input_price"` (`executions.py:473,499`). Router `_price_per_1k`
treats `input_price` as per-**1k** (only keys containing `million`/`1m` get
divided, `router.py:405`). Probe: same $10/$20-per-1M prices estimate
$35.36 via `input_price` vs $0.03536 via `input_cost_per_million` — exactly
**1000.0×**. Ordering survives (common factor) but budget hard-filters,
`estimated_cost`, receipts, and `select_strategy` mode economics are all
wrong by three orders of magnitude in production dispatch. The builder also
picks `ORDER BY id DESC LIMIT 1` ignoring currency/effective-date, unlike
`_select_pricing` (`model_profile.py:121`). *Fix:* emit per-1M keys (or
divide at build), reuse `_select_pricing` semantics. **Effort S, risk L**
(estimates will drop 1000× — communicate, don't "fix" silently in reports).

### RU-22 — Two disjoint env-weight namespaces — **Medium**
Ranking reads `ROUTER_W_{QUALITY,TASK_FIT,COST,SPEED,RELIABILITY,AVAILABILITY}`
(`ranking.py:162`); router reads `ROUTER_W_{BENCH,OBSERVED,COST,LAT}`
(`router.py:194`). Only `ROUTER_W_COST` overlaps (with different meaning).
An operator tuning `ROUTER_W_BENCH` (documented in `router.py:15`) changes
dispatch and not recommendations, and vice versa. *Fix:* one weight config
object; legacy env names aliased with deprecation log. **Effort S, risk L.**

### RU-23 — No-evidence models score 0.88 in ranking — **Medium**
With present-factors-only renormalization, a model with benchmark/pricing/
history all absent has base = availability 1.0, minus capped penalty =
**0.88** BALANCED (`ranking.py:627-639`); MAX_EFFICIENCY then keeps it via the
all-below-threshold fallback (`ranking.py:709`) despite unknown quality
treating as 0. Router scores the same evidence 0.47 and (via RU-16) selects
it for other wrong reasons. Unknown must not outscore measured mediocrity.
*Fix:* missing-quality ≠ below-threshold in the efficiency floor; consider
penalizing denominator shrinkage by missing mass, not only the capped term.
**Effort S, risk M** (ranking calibration tests will move).

### RU-24 — Production wiring diverges even where the functions could agree — **High**
§3 "prod-*" columns: stripping history from ranking (as the endpoint does)
and observed stats from the router (as dispatch does) moves agreement by
−4 to +9 points per policy vs identical-evidence — e.g. `tradeoff3`
BALANCED: m2 (endpoint) vs m3 (dispatch); `cheap_vs_strong` FASTEST:
`strong` (endpoint, speed absent) vs `cheap` (dispatch). The endpoint's
FASTEST is structurally speed-blind (speed factor always `None` →
renormalized away), while dispatch FASTEST is latency-pure. *Fix:* shared
evidence attach (§5 Phase 2) makes this row disappear by construction.
**Effort M, risk M.**

### RU-25 — (folded into RU-09) Router strategy sorts ignore the load multiplier — see RU-09.

### RU-26 — Eligibility feature sets are disjoint — **Medium**
Eligibility-only: modalities, streaming, structured output, allowed
model/provider ids (`eligibility.py:135,150,125`). Router-only: tier/
entitlement and mode-tier gates (`router.py:738`). Probe: model with
`supports_streaming=False` is rejected by eligibility when streaming is
required and kept by the router; `min_tier=ULTRA` vs BASIC user is the
mirror image. A streaming-required task can dispatch to a non-streaming
model today. *Fix:* shared eligibility carries both feature sets.
**Effort M, risk M.**

### RU-27 — Rankings endpoint includes ineligible models by construction — **High**
No `filter_eligible` call, no status filter, no budget: deprecated,
disabled-provider, saturated, and over-budget models all appear ranked
(`intelligence.py:433-445`). Combined with RU-23 they can even rank *high*.
Users reasonably read this list as "what would run". *Fix:* §5 Phase 3 —
endpoint returns router decision incl. `rejected[]` with reasons.
**Effort M, risk L** (additive fields; top-1 will change where it was wrong).

---

## 5. Minimal-risk unification plan (router as authority)

**Principle:** `ModelRouter.route()` already has hard filters, load handling,
MANUAL semantics, receipts, and strategy resolution. Make it the single
authority; demote `ranking.rank` to an offline-calibration library (or
reimplement it as a thin adapter over the router's scoring). Sequence matters:
each phase is independently shippable and leaves the system no worse off.

**Phase 0 — Stop lying (S, risk L).** Label `/intelligence/rankings` responses
as simulation with `strategy_source="query"`, `eligible/rejected` fields
(empty until Phase 3), and persist the dispatch receipt+breakdown additively
(RU-20). No behaviour change; auditability fixed first so later phases are
measurable.

**Phase 1 — One candidate builder + shared eligibility (M, risk M).** Replace
`_routing_candidates` internals with `build_profiles`→dict conversion (single
builder for both endpoints): benchmark dict (RU-19), per-1M price keys via
`_select_pricing` (RU-21), model health + lifecycle (RU-10, RU-11), `None`
instead of fabricated 0.7/500 (RU-19). Extract one pure eligibility function
(canonical capabilities RU-13, unknown-context RU-14, caller's token basis
RU-15, unknown-pricing RU-16, saturated-per-strategy RU-17, union of feature
sets RU-26) called by both router (replacing `_hard_filter_reasons`) and the
old `filter_eligible` shim. Shadow-log verdict diffs for one release.

**Phase 2 — One evidence attach (M, risk M).** Single helper builds, from the
DB, per-model `{history_for_ranking, observed_for_router, system_load}` from
`feedback.model_stats`/`HistoryStore` + `snapshot_from_db`; both endpoints
call it (fixes RU-24, RU-06 partially, and the missing-history half of RU-18).
Wire `observed_stats`+`db_session`+`organization_id` through `_route` and the
discarded `resolve_strategy` result (RU-18).

**Phase 3 — Endpoint uses the router (M, risk M).** `/intelligence/rankings`
calls `ModelRouter.route` in dry-run mode with
`resolve_strategy(?policy as user preference, db, org)` and returns
`selected_model_id, candidates[], rejected[], strategy_source, receipt`.
Keep `rank()` exported for calibration tests; mark deprecated in its
docstring. This single change closes RU-01–05, RU-08, RU-09, RU-24, RU-27
at the API level. Ship behind shadow comparison (log top-1 agreement rate;
expect §3 prod columns → ~100%).

**Phase 4 — Canonical policy semantics (S–M, risk M).** Ratify router
semantics as definitions: MAX_QUALITY=pure quality_combined (RU-03),
MAX_EFFICIENCY=cheapest above one floor (RU-04, RU-02), FASTEST=argmin
`latency_ms_used` with one latency source (RU-05–07), BALANCED=one weight set
(RU-01). Merge env namespaces with aliases (RU-22), fix no-evidence scoring
(RU-23) in the calibration library. Update landscape counts in the probe
suite as each lands; remove xfail markers per defect.

**Phase 5 — MANUAL parity (S, risk L).** Endpoint accepts `manual_model_id`;
MANUAL without it returns no selection (RU-08). Load annotation stays
informational for MANUAL in both (RU-09 decision recorded in Phase 4).

**Verification gates per phase:** probe suite (xfail count must only shrink;
landscape counts updated in the same PR), `test_ranking*`,
`test_router_verification`, `test_routing_v2`, `test_eligibility`,
`test_system_load`, `test_intelligence_api`. Backend-wide suite before Phase 3
flip. Rollback = feature-flag the endpoint back to `rank()` (Phase 0 fields
make the diff observable either way).

---

## 6. Probe inventory (defect → test)

Landscape: `test_landscape_hand_scenarios_top1_agreement_counts`,
`test_landscape_random_grid_top1_agreement_counts`.
Characterization (passing): manual alias/requires-id, FASTEST e2e override,
eligibility agreements, unknown-policy handling, assumed-evidence flagging.
Defects: RU-01 `test_ru01_balanced_top1_agrees`; RU-02
`test_ru02_balanced_quality_threshold_agrees`,
`test_ru02_max_efficiency_threshold_agrees`; RU-03
`test_ru03_max_quality_means_max_quality`; RU-04
`test_ru04_max_efficiency_semantics_agree`; RU-05
`test_ru05_fastest_means_fastest`; RU-06
`test_ru06_fastest_latency_source_agrees`; RU-07
`test_ru07_router_fastest_uses_observed_latency`; RU-08
`test_ru08_manual_semantics_agree_on_user_pick`; RU-09
`test_ru09_load_handling_agrees`; RU-10
`test_ru10_lifecycle_status_rejected_by_both` (×2); RU-11
`test_ru11_model_unhealthy_rejected_by_both`; RU-12
`test_ru12_undeclared_capabilities_rejected_by_both`; RU-13
`test_ru13_capability_alias_agrees`, `test_ru13_general_capability_agrees`;
RU-14 `test_ru14_unknown_context_rejected_by_both`; RU-15
`test_ru15_over_budget_token_basis_agrees`; RU-16
`test_ru16_unknown_pricing_hard_budget_agrees`; RU-17
`test_ru17_saturated_load_agrees`; RU-18
`test_ru18_rankings_endpoint_resolves_strategy`,
`test_ru18_dispatch_passes_session_org_and_history`; RU-19
`test_ru19_routing_candidates_do_not_fabricate_evidence`; RU-20
`test_ru20_receipt_labels_assumed_evidence`; RU-21
`test_ru21_input_price_unit_matches_per_million`; RU-22
`test_ru22_single_weight_knob`; RU-23
`test_ru23_no_evidence_model_not_inflated`; RU-24
`test_ru24_production_wiring_top1_agrees`; RU-26
`test_ru26_eligibility_only_and_router_only_filters`; RU-27
`test_ru27_rankings_endpoint_filters_and_passes_history`.
(RU-25 is folded into RU-09; numbers kept stable for cross-reference.)

*Environment note:* the first probe run was blocked by an unrelated syntax
error in a concurrently-created untracked `mailer.py`; it was fixed outside
this audit and all results above are from clean reruns.
