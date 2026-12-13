# Routing Fix Re-Verification — claims checked, regressions measured

**Role:** independent verifier (audit only; no production code modified).
**Scope:** the uncommitted fix set for RU-21, RU-16, RU-18, RU-19, RU-05/RU-07
(+ ranking half of RU-03) and the `/intelligence/rankings` router-labelling
endpoint, re-checked against `audit/ROUTING_UNIFICATION_AUDIT.md` (RU-01..RU-27).
**Probe suite:** `backend/tests/test_routing_reverification.py` (28 tests, all
passing against current code; `test_newdefect_*` / `test_still_open_*` pin
*current defective* behaviour so a future fix fails them loudly).
**Suites run:** reverification 28 passed; predecessor
`test_routing_consistency_probe.py` 11 passed / 26 xfailed (was 7/30 — the four
flipped xfails are RU-05, RU-07, RU-16, RU-21);
`test_ranking` + `test_ranking_calibration` + `test_router_verification` +
`test_routing_v2` + `test_eligibility` + `test_system_load` +
`test_intelligence_api` = 116 passed; additionally
`test_routing` + `test_router_v3` + `test_strategy_selection` +
`test_budget_guard` + `test_budget` + `test_dispatch_integration` +
`test_modes` + `test_lifecycle_e2e` = 72 passed.
Combined final run: **155 passed, 26 xfailed**.

## 0. Blunt verdict

**Simulation-vs-dispatch can still silently disagree in production — for
three independent reasons, any one of which is sufficient:**

1. **The endpoint labelling never fires.** The dry-run analysis dict omits
   `execution_budget_usd`, a required `TaskAnalysis` field
   (`analyzer.py:477`), so `ModelRouter.route` raises `ValidationError` for
   every policy and `router_pick_model_id` is **always `None`** (ND-1,
   functionally proven). The API returns the simulation with only a
   `"dispatch router dry-run unavailable: ValidationError"` note.
2. **No consumer reads the labels anyway.** The frontend ranking type has no
   `is_router_pick`/`router_pick_model_id`/`router_note` fields and the admin
   table renders rows in order with no marker (ND-2). Row 0 is still presented
   as the top model.
3. **Even if both were fixed, the dry-run wiring ≠ dispatch wiring:** no
   latency, no lifecycle status, benchmark-mean scalars, and the endpoint's
   `BALANCED` query default shadows org policy — so `router_pick` would still
   not reliably equal the dispatch pick (ND-12, measured §3).

Measured divergence has **not improved in aggregate**: random-grid top-1
agreement is 161/240 identical-evidence (was 165), 174/240 prod-strategy (was
176), 152/240 prod-legacy (was 153). Hand scenarios improved (22→26/32
identical-evidence). The two claimed unit fixes (RU-21 units, RU-07 sort) are
genuinely fixed; RU-16's budget-present half is fixed; everything else is
partial or still open, and two cells **regressed** (§4).

Verdict tally: **FIXED 2** (RU-07, RU-21) · **PARTIAL 7** (RU-03, RU-05, RU-08,
RU-16, RU-18, RU-19, RU-24) · **STILL OPEN 18** (RU-01, RU-02, RU-04, RU-06,
RU-09, RU-10, RU-11, RU-12, RU-13, RU-14, RU-15, RU-17, RU-20, RU-22, RU-23,
RU-25, RU-26, RU-27) · **REGRESSED** as standalone verdict: none — but measured
regressions inside RU-03 and RU-05 (ND-7).

---

## 1. The four hunted questions, answered directly

### 1a. `resolve_strategy(preference=None)` in dispatch — does org policy change behaviour? Does an AUTOMATIC org row break anything?

The `_route` call **always raises `TypeError`** before resolving anything:
`executions.py:566-568` passes `preference=strategy`, but the parameter is
named `user_preference` (`policy.py:201`). The exception is swallowed
(`except Exception`), and with `strategy=None` no fallback is installed
either. RU-18 works in dispatch **only by accident**: `_route` also passes
`db_session` + `organization_id` to `ModelRouter.route`, whose internal
re-resolution (`router.py:1229-1238`) applies org policy. Functionally proven
(real ORM rows through `_route`): org row `MAX_QUALITY` + profile `BALANCED`
+ no user strategy → `strongexp` picked, `strategy=MAX_QUALITY`,
source `organization` — where the AUTOMATIC default picks `mid`. So org
policy *does* now change dispatch (intended), via the router, not via the
dead `_route` resolver (ND-3).

An org row named `AUTOMATIC` breaks nothing (no exception, pick = `mid`,
source `organization`) — but it is a **no-op relative to no policy at all**,
because the default path is already AUTOMATIC. The real behaviour change is
ND-4: with `strategy=None` and *no* org policy, dispatch no longer follows
the legacy profile sorts at all — profile `ECONOMY` pre-fix picked the
cheapest eligible (`cheapweak`); post-fix it picks the AUTOMATIC composite
winner (`mid`). Profile now contributes only its quality *threshold*
(`router.py:1187-1191,1276`). Users who set `profile=ECONOMY/QUALITY/SPEED`
on `ExecutionCreate` silently get AUTOMATIC sorting.

### 1b. Does passing `db_session` into `route()` break sqlite in-memory transactions or history_status?

**No break.** Functional probe: `_route` with the live session persists a
`RoutingDecision` visible in the same transaction; `rollback()` leaves tables
queryable; a second `_route` call in the same session works. (Candidates are
still passed as a plain list; the session is only read — reflection via
`inspect(bind)`, `HistoryStore` selects.)

`history_status` **does change**: legacy `""` → strategy-path
`"insufficient history (0 samples < 5 required)"` for every candidate
(measured through `_route`). If measured rows exist in feedback/execution
tables they now *do* populate `observed_component` — that part of RU-18 is
real. Cost note: `_resolve_observed` calls `HistoryStore.observe()` per
candidate and each call re-reflects/re-scans (`router.py:825-834` →
`history.py:554`), now on every production dispatch (ND-11, code-evidence;
not timed).

### 1c. Does `pricing_known=False` falsely reject existing fixtures?

No existing suite regressed (116 + 72 tests pass). Legacy candidate shapes
carrying `cost` / `cost_per_task` / per-1k keys, or string prices, normalize
to `pricing_known=True` (matrix in `test_ru16_pricing_known_matrix`). The
rejection fires exactly when *no* price evidence of any recognized shape is
present **and** a budget is set — which is the intended RU-16 semantics, with
two sharp edges: (i) it fires under *any* budget, soft or hard, whereas
eligibility only rejects with `hard_budget=True` (ND-10); (ii) in production
that means an entirely unpriced registry + any budget → all rejected → ND-5
mock-echo substitution.

### 1d. Does lexicographic MAX_QUALITY diverge *more*?

**Yes, on the identical-evidence grid.** Ranking's lexicographic key is the
benchmark-only `quality` component (`ranking.py:210-217,707-715`); the
router's `quality_combined` blends bench + observed success
(`router.py:1493-1496`). Old weighted ranking partially compensated via its
reliability component. Measured (seed `20261213`, 60×4, router held at new
version; old ranking reconstructed from the unchanged `score` field):
MAX_QUALITY identical-evidence divergence **17/60 (audit §3.1) → 22/60**;
old-ranking-vs-new-router still agrees 43/60 vs new-ranking 38/60.
`reliability_split` still diverges (`flaky` bench .85/succ .40 vs `reliable`
.75/.99 — ranking picks flaky, router reliable). The ranking-internal
invariant "MAX_QUALITY returns the max-benchmark model first" now holds; the
cross-system claim does not (ND-7).

---

## 2. Per-RU verdicts

### Claimed fixes

- **RU-21 — FIXED (claimed routes).** `_price_per_1k` treats bare
  `input_price`/`output_price` as per-1M (`router.py:405-414`);
  `_routing_candidates` emits `input_price` + `input_cost_per_1m` +
  `input_cost_per_1k_tokens` consistently (`executions.py:511-522`).
  Measured: all four key spellings estimate $0.03536 for $10/$20-per-1M at
  2000/768 tokens (pre-fix bare key: $35.36); dispatch `mid` now estimates
  $0.01768 (was $17.68). Residue is ND-6 (mixed present-but-None per-1k key
  re-inflates 1000× for non-builder producers) and the unchanged
  `ORDER BY id DESC LIMIT 1` pricing-row selection (`executions.py:473-479`,
  currency/effective-date still ignored).
- **RU-16 — PARTIAL (budget-present half FIXED).** `pricing_known` tracked at
  normalize (`router.py:492-499`), hard filter rejects under any budget limit
  (`router.py:771-774`), breakdown exposes it (`router.py:1512`). Measured:
  unknown-pricing candidate rejected at $0.01 budget, priced peer selected.
  Residues: no budget → unknown-price still selected at $0.00 and *wins*
  MAX_EFFICIENCY (measured in probe); any-budget strictness vs eligibility's
  hard-only semantics (ND-10); unpriced-registry → mock-echo (ND-5).
- **RU-18 — PARTIAL.** Dispatch: strategy/org/session now reach the router
  and org policy demonstrably changes the pick; MANUAL forced when
  `manual_model` set (measured: explicit `MAX_QUALITY` + manual `cheapweak`
  → MANUAL/`cheapweak`; unknown manual → HTTP 400). But `_route`'s own
  resolver is dead code (ND-3, wrong kwarg, always `TypeError`), observed
  stats arrive only implicitly via session history lookup, and the endpoint
  half is untouched: no `resolve_strategy` in
  `get_intelligence_rankings`, and its `BALANCED` default is forwarded as a
  user preference that shadows org policy (measured at router level:
  `strategy=BALANCED` + org `MAX_QUALITY` → BALANCED/`user`).
- **RU-19 — PARTIAL.** Builder no longer fabricates: absent bench/latency →
  keys absent; genuine `0.0` preserved (functional ORM probe,
  `executions.py:499-510`). Residues: the domain `extra["benchmark"]` dict
  is still ignored (scalar-only, measured absent); the router still assumes
  bench 0.70 for absent evidence (`router.py:439`) — now flagged
  `is_assumption`/penalized, but 0.70 still passes the 0.60 BALANCED
  threshold; SQL still filters only `is_enabled` (no lifecycle).
- **RU-07 — FIXED (strategy path).** FASTEST sorts by `latency_ms_used`
  (`router.py:949-954`); measured: candidate-tied 500ms pair with observed
  avgs 5000/50 → picks the 50ms model. Residue: the legacy profile `SPEED`
  sort still uses candidate `latency_estimate` (`router.py:1581`) — reachable
  only by direct legacy callers, not via `_route` anymore.
- **RU-05 — PARTIAL.** Ranking FASTEST is now lexicographic on effective
  latency (`ranking.py:721-734`); `fast_vs_quality` fixed *with history*.
  Without history (the endpoint's actual wiring) every latency is `None` →
  `inf` → tiebreak degenerates to cheapest (ND-7: prod-wiring FASTEST
  agreement 34/60 → 20/60).
- **RU-03 — PARTIAL, grid REGRESSED.** See §1d. Ranking-internal semantics
  fixed wrt benchmark; cross-system still open; identical-evidence grid
  divergence worsened 17→22/60.
- **Endpoint labelling — REGRESSED-to-dead (claim does not hold).** Code
  exists (`intelligence.py:449-530`) and MANUAL-without-`model_id` correctly
  produces `router_pick_model_id=None` + note, but (a) the dry-run always
  dies with `ValidationError` (ND-1: `execution_budget_usd` missing from the
  analysis dict at `intelligence.py:495-503`), so no pick is ever labelled;
  (b) MANUAL-no-id still flags row 0 `is_ranking_pick=True` (ND-8);
  (c) the frontend ignores all four new fields (ND-2).

### Still open (measured current divergence; probes in suite)

- **RU-01 STILL OPEN** — BALANCED: `allbelow_eachother` ranking `c` vs router
  `a`; grid BALANCED divergence unchanged at 14/60.
- **RU-02 STILL OPEN** — thresholds: bench-.50 `cheaplow` is ranking BALANCED
  #1, router-rejected (0.60 profile threshold) → router `mid`.
- **RU-04 STILL OPEN** — MAX_EFFICIENCY: ranking `top` vs router cheapest
  `mid` (`lowbench_cheap`); grid cell unchanged 21/60.
- **RU-06 STILL OPEN** — latency source: p95-fast model wins ranking,
  avg-fast model wins router, identical numbers (both now lexicographic, on
  different sources). e2e override still ranking-only.
- **RU-08 STILL OPEN (unit level) / PARTIAL (endpoint)** — ranking MANUAL is
  still the BALANCED alias; endpoint MANUAL-without-id returns a flagged
  ranking pick (ND-8); dispatch MANUAL semantics unchanged and correct.
- **RU-09 / RU-25 STILL OPEN** — load: MAX_EFFICIENCY on
  `load_saturated_best` still ranking `idleweak` vs router `bestbusy`
  (MAX_QUALITY now coincidentally agrees via bench-lexicographic).
- **RU-10 STILL OPEN** — deprecated/discovered: eligibility rejects, router
  keeps (measured `reasons == []`); endpoint ranks deprecated #1 (§3) and
  endpoint-style router candidates would pick it (ND-12).
- **RU-11 STILL OPEN** — model-unhealthy/provider-healthy: eligibility
  rejects, router keeps.
- **RU-12 STILL OPEN** — undeclared capabilities: eligibility rejects,
  router skips the check when key absent.
- **RU-13 STILL OPEN** — `code`→`coding` alias: router keeps, eligibility
  rejects.
- **RU-14 STILL OPEN** — unknown context (0/None): eligibility rejects at
  min 8000, router keeps.
- **RU-15 STILL OPEN** — token basis: eligibility keeps $10/$20 model at
  $0.05 (est $0.036 @2000/800); router rejects (est $1.015 @100k).
- **RU-17 STILL OPEN** — saturated snapshot: eligibility hard-rejects,
  router discounts only.
- **RU-20 STILL OPEN** — receipt candidate components still present assumed
  bench 0.7 unlabelled (`is_assumption` absent from receipt candidate);
  `_route` still persists only `candidates/rationale/estimated_cost`
  (`executions.py:639-648`) — breakdown/receipt/`pricing_known` dropped.
- **RU-22 STILL OPEN** — env namespaces still disjoint (measured:
  `ROUTER_W_BENCH=0.9` moves router only; `ROUTER_W_QUALITY=0.9` ranking only).
- **RU-23 STILL OPEN** — no-evidence model still scores exactly **0.88**
  BALANCED and survives MAX_EFFICIENCY via kept-best fallback (re-measured).
- **RU-24 PARTIAL** — dispatch half improved (session history now reaches
  the router in production); endpoint half untouched (`rank(history=None)`,
  no latency) and its dry-run is dead (ND-1). Probe wiring
  `tradeoff3` BALANCED still diverges: endpoint-style `m2` vs dispatch-style
  `m3` (observed=None simulation of old wiring; new dispatch is closer to
  the identical-evidence rows, hence PARTIAL not STILL OPEN).
- **RU-26 STILL OPEN** — feature asymmetry re-measured (streaming:
  eligibility-only reject, router keeps).
- **RU-27 STILL OPEN (mitigation dead)** — endpoint still contains no
  `filter_eligible`/status filter/history; deprecated model ranked #1
  BALANCED (functional endpoint probe). The labelling that was meant to
  mitigate this never populates (ND-1).

---

## 3. New-defect list (introduced or newly reachable by the fixes)

- **ND-1 (Critical for the labelling claim) — Endpoint dry-run always
  `ValidationError`.** `intelligence.py:495-503` builds an analysis dict
  without `execution_budget_usd` (required, `analyzer.py:477`); `route()`
  `model_validate` raises before any candidate is examined. Functionally
  proven for BALANCED/MAX_QUALITY/MAX_EFFICIENCY/FASTEST/NONSENSE and
  MANUAL+`model_id`: every row `router_pick_model_id=None`,
  `is_router_pick=False`, note `"dispatch router dry-run unavailable:
  ValidationError"`. *Probe:*
  `test_newdefect_endpoint_dry_run_always_validationerror`.
- **ND-2 (High) — Frontend ignores the labels.**
  `frontend/lib/intelligence.ts:49-58` (`IntelligenceRanking` has no new
  fields); `frontend/components/admin/ModelIntelligence.tsx:405-412` renders
  name/score/cost/latency in order, no router marker/note; its policy
  selector offers only legacy `BALANCED/ECONOMY/QUALITY/SPEED`.
  *Probe:* `test_newdefect_frontend_does_not_consume_router_labels`.
- **ND-3 (High) — `_route` strategy resolution is dead code.**
  `resolve_strategy(preference=...)` (`executions.py:566-568`) vs parameter
  `user_preference` (`policy.py:201`): always `TypeError`, always swallowed.
  Dispatch works only because the router re-resolves from
  `db_session`/`organization_id`. Any future "fix" of the kwarg silently
  changes `strategy_source` provenance (`organization` → `user` shadowing)
  and must be regression-tested. *Probe:*
  `test_newdefect_route_resolve_strategy_kwarg_is_dead`.
- **ND-4 (High) — Default dispatch flipped to AUTOMATIC for everyone.**
  `strategy=None` + no org policy now resolves AUTOMATIC composite in the
  router; profile (`ECONOMY/QUALITY/SPEED`) only thresholds. Measured:
  ECONOMY/no-strategy picks `mid` (composite), pre-fix legacy picked
  cheapest `cheapweak`. Org AUTOMATIC row is therefore a no-op — the break
  is the default path, not the row. *Probes:*
  `test_ru18_dispatch_org_policy_changes_pick`,
  `test_ru18_org_automatic_row_does_not_break_anything`.
- **ND-5 (High) — Unpriced registry + any budget → mock-echo QUEUED.**
  RU-16 rejects all candidates; `_route`'s generic handler substitutes the
  flagged mock fallback with rationale "no eligible verified model"
  (model *exist* — they are unpriced) and the execution proceeds. Measured
  through `_route`: budget $0.01 → `mock-echo`; no budget → real model at
  $0.00. *Probe:* `test_newdefect_unpriced_registry_with_any_budget_routes_to_mock_echo`.
- **ND-6 (Medium) — Mixed None per-1k key re-inflates 1000×.**
  Key selection is by presence (`router.py:484`), value selection skips
  Nones (`_first`): `{input_cost_per_1k_tokens: None, input_price: 10, …}`
  estimates $35.36 vs correct $0.03536, `pricing_known=True`. Safe for the
  executions builder (never emits None per-1k), unsafe for any other
  producer mixing shapes. *Probe:* `test_newdefect_mixed_none_per1k_key_reinflates_1000x`.
- **ND-7 (Medium) — Measured aggregate regressions (§4).** MAX_QUALITY
  identical-evidence divergence 17→22/60; FASTEST prod-wiring agreement
  34→20/60 (no-history lexicographic degenerates to cheapest).
- **ND-8 (Medium) — MANUAL-no-id still flags a ranking pick.**
  `router_pick_model_id=None` ✓ but row 0 keeps `is_ranking_pick=True` on
  the BALANCED-alias top row; "no fake top-1" is only true of the router
  field. *Probe:* `test_newdefect_manual_without_model_id_still_flags_ranking_pick`.
- **ND-9 (Medium) — Cross-org policy leakage when org id is None.**
  `policy.py:175-179`: with `organization_id=None` no org condition is
  added and the first active policy row of *any* org is returned. Newly
  reachable: `_route` omits `organization_id` when its executions-row lookup
  fails/returns None yet still passes `db_session` (measured: router with
  session + no org applies another org's MAX_QUALITY row). The endpoint has
  the same shape when `_orgs` is empty. *Probe:*
  `test_newdefect_org_policy_lookup_without_org_id_matches_any_org`.
- **ND-10 (Low-Medium) — RU-16 strictness mismatch.** Router rejects
  unknown pricing under *any* budget; eligibility only under
  `hard_budget=True`. Soft-budget dispatches now lose unpriced candidates
  that eligibility would keep — the mirror image of the original RU-16
  divergence, and the trigger for ND-5.
- **ND-11 (Low) — Per-dispatch history reflection cost.** Session-passed
  routing calls `HistoryStore.observe()` per candidate, each re-reflecting
  all tables (`router.py:825-834`, `history.py:468-507,554-555`). Code
  evidence only; not timed in this audit.
- **ND-12 (Medium, latent behind ND-1) — Dry-run candidate builder drops
  status + latency.** If ND-1 were fixed as-is, measured router picks on
  endpoint-style candidates: BALANCED → deprecated model (status dropped),
  FASTEST → cheapest by cost tiebreak over assumed-1000ms latencies — i.e.
  the label would certify a pick production dispatch would not make.
  *Probe:* `test_newdefect_endpoint_style_candidates_would_pick_deprecated_if_analysis_fixed`.

---

## 4. Updated divergence landscape (probe-measured)

Same fixtures as audit §3 (8 hand scenarios; seed `20261213` grid, 60×4,
identical evidence; "prod-strategy" = endpoint `rank(history=None)` vs
`route(strategy, observed=None)` — note this now *understates* modern
dispatch, which passes a session; "prod-legacy" = endpoint vs legacy profile
route). Predecessor file's updated landscape assertions (26/25/28 hand,
161/174/152 grid) **reproduce exactly**.

### 4.1 Random grid — top-1 agreements per policy (of 60)

| Policy | Identical-evidence: audit → now | Prod-strategy: audit → now | Prod-legacy: audit → now |
|---|---|---|---|
| BALANCED | 46 → **46** | 49 → **49** | 41 → **41** |
| MAX_QUALITY | 43 → **38** (diverge 17→**22**) | 48 → **60** | 40 → **47** |
| MAX_EFFICIENCY | 39 → **39** | 45 → **45** | 42 → **42** |
| FASTEST | 37 → **38** | 34 → **20** (diverge 26→**40**) | 30 → **22** |
| **Total agree** | 165 → **161** | 176 → **174** | 153 → **152** |

(Old-ranking reconstruction for MAX_QUALITY/FASTEST identical-evidence:
old weighted ranking agrees 43/37 vs new router — i.e. pre-fix ranking was
closer to the router on MAX_QUALITY than the new lexicographic ranking is.
On this grid every candidate is priced and candidate latency == observed
avg, so old-vs-new router FASTEST behaviour is identical and the
reconstruction is faithful.)

### 4.2 Hand scenarios — agreements (of 8 per policy, identical-evidence)

Audit: BALANCED 6, MAX_QUALITY 5, MAX_EFFICIENCY 6, FASTEST 5 (total 22/32).
Now: BALANCED 6, MAX_QUALITY **7**, MAX_EFFICIENCY 6, FASTEST **7** (total
**26/32**); prod-strategy 25/32, prod-legacy 28/32 (audit 21/24).
Remaining identical-evidence hand divergences: `allbelow_eachother`
BALANCED, `lowbench_cheap` BALANCED/MAX_EFFICIENCY/FASTEST,
`load_saturated_best` MAX_EFFICIENCY, `reliability_split` MAX_QUALITY.

*Bias disclosure (carried from audit):* independent uniform draws overstate
tradeoff conflict vs a correlated real registry. The per-cell
*changes* (MAX_QUALITY −5, FASTEST-prod −14) are the load-bearing numbers,
not the absolute rates.

---

## 5. What to fix next (evidence-ordered, no code changed here)

1. ND-1: add `execution_budget_usd` to the endpoint analysis dict (and a
   functional endpoint test asserting a non-None `router_pick_model_id`) —
   until then the labelling claim is vacuous.
2. ND-3: rename `preference=` → `user_preference=` in `_route` *and* pin
   `strategy_source` provenance with a test before/after (expect
   `organization` → `user` relabelling; decide which is correct).
3. ND-4: decide explicitly whether profile-less dispatch should be
   AUTOMATIC-composite or profile-sorted; today that decision happened
   implicitly. If AUTOMATIC is intended, document that
   `ExecutionCreate.profile` is now threshold-only.
4. ND-5/ND-10: align router hard-reject with `hard_budget` semantics (or
   thread the flag through `_route`), and make the all-rejected path fail
   loudly instead of QUEUED mock substitution when models exist.
5. ND-2: consume `is_router_pick`/`router_note` in the frontend type +
   table (marker on the router pick, note banner), or the labels remain
   API-only trivia.
6. ND-7: for MAX_QUALITY, either rank by a bench+reliability composite
   mirroring `quality_combined`, or accept and document bench-purity as the
   definition divergence; protect the endpoint FASTEST no-history case
   (surface "latency unmeasured" rather than cheapest-by-tiebreak).
7. ND-6: select the pricing key by non-None value, not presence
   (`router.py:484-487`).

*Environment note:* all results from clean reruns in
`C:\Users\nutel\Documents\Default Project\ai-orchestrator-platform\backend`;
122 warnings are pre-existing SAWarnings (conftest drop_all FK cycle) plus
4 `pytest.mark.regression` unknown-mark warnings in the predecessor probe.
