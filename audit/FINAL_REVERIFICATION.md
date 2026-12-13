# Final Re-Verification — the canonical engine is unified; its adapters are not

**Role:** independent verifier (audit only; no production code modified).
**Scope:** the NEW canonical pipeline — `backend/app/services/canonical_routing.py`
(`canonical_eligibility`, `canonical_scoring`, `normalize_from_profile`,
`normalize_from_candidate`, `decide_manual`); `ranking.rank()` and
`ModelRouter.route()` now delegate to it; eligibility is unified via
`eligibility.filter_eligible` → canonical; feedback `quality_history` /
`user_affinity` (P1) are blended inside `canonical_scoring` via
`quality_history=`/`user_affinity=` params; the router computes those
histories when a session is present (`router.py:1533-1601`).
Re-checked against `audit/ROUTING_UNIFICATION_AUDIT.md` (RU-01..27) and
`audit/ROUTING_REVERIFICATION.md` (ND-1..12).
**Probe suite:** `backend/tests/test_final_reverification.py` (new, 54 tests:
**30 passed, 24 `xfail(strict=True)`** — every xfail is a measured genuine
defect with its context difference named; a fix XPASS-fails loudly).
Builders reused by import from `test_routing_consistency_probe` (identical-
evidence fixtures, hand scenarios, seed `20261213` grid) and
`test_feedback_learning` (DB feedback seeds).

**Suite counts (standalone, final run; combined run in last row):**

| Suite | Result |
|---|---|
| `test_final_reverification` (new) | 30 passed, 24 xfailed |
| `test_routing_consistency_probe` | 21 passed, **1 failed**, 15 xfailed |
| `test_routing_reverification` | 18 passed, **10 failed** |
| `test_canonical_routing` + `test_ranking` + `test_ranking_calibration` + `test_feedback_learning` | 51 passed |
| `test_router_verification` | 28 passed, **1 failed** (analyzer classification, §6) |
| All of the above combined | **148 passed, 12 failed, 39 xfailed** |

The 11 predecessor failures are classified in §6: 9 are stale expectations
whose load-bearing assertions now pass in the opposite (improved) direction,
1 is a concurrent working-tree change (§7), 1 is unrelated classification.

> **Moving-tree note.** During this audit the parent session was actively
> editing `backend/app/api/executions.py` (an always-pass-`db_session` block
> and a per-dispatch `WARNING` debug log appeared mid-audit, §7/FD-9) and
> `analyzer.py`. All numbers below are from the final combined run; two
> predecessor source-string probes now fail on *words* introduced by those
> edits, not on changed semantics (verified by reading the code).

## 0. Blunt verdict

**The "one authoritative engine" claim is earned for the scoring/eligibility
core, and not earned end-to-end.** When both adapters supply equivalent
evidence, `rank()` and `route()` now produce identical top-1s on every
identical-evidence fixture we have — 240/240 random-grid and 32/32 hand
decisions (audit baseline 165/240 and 22/32) — and, with candidate `status`
made explicit, bit-identical scores (§2). Eligibility verdicts converged for
lifecycle status, undeclared capabilities, unknown context, and saturated
load. The feedback blend math is correct when a benchmark exists
(confidence-weighted, capped at 0.6; provider errors and regeneration-only
rows excluded; org-scoped when an org is actually passed).

But the adapters feeding the core still manufacture, drop, or misread
evidence differently per side, and production dispatch does not even supply
the shape the tests use:

- the real dispatch candidate shape (`id`=name, `_model_db_id`=int) loses
  its numeric id in canonical recovery, so **feedback/history joins are dead
  in production dispatch** while the test shape (`id`=int) flips correctly
  (FD-1, measured at route level);
- the candidate adapter still fabricates bench 0.7 / success 0.9 / latency
  1000 defaults, reads latency from observed **avg** where the profile
  adapter reads **p95**, drops the e2e override, defaults status `""` to
  availability 0.5 (a constant −0.0278 score gap vs rank), and extracts
  quality/task_fit from multi-domain benchmarks differently (FD-2, FD-3);
- budget/threshold semantics remain caller-contextual: rank hard-demotes
  bench <0.60 for *every* policy and keeps unknown pricing under budget;
  route thresholds by caller profile and hard-rejects unknown pricing;
- MANUAL still cannot be expressed to `rank()` at all;
- two feedback adversarial holes remain: a no-benchmark model gets the full
  historical score at confidence 0.25 (FD-6), and a provider-error storm
  flips the pick via the load snapshot path even though the quality blend
  correctly ignores it (FD-4); session-without-org leaks cross-org history
  into routing (FD-5).

So: **one scorer, two evidence adapters, three wiring contexts** (endpoint
simulation, strategy dispatch, legacy/default dispatch). Ship the core claim;
do not ship the end-to-end claim until FD-1…FD-4 are closed.

---

## 1. Equivalence landscape (identical evidence, probe-measured)

Same fixtures as audit §3 (8 hand scenarios; seed `20261213` grid 60×4;
token basis 2000in/768out aligned; "prod-*" rows = the predecessor probe's
no-history/no-observed simulations — approximations of wiring, **not**
current production wiring, see §5).

### 1.1 Random grid — top-1 agreements (of 60 per policy / 240)

| Policy | Identical-evidence: audit → reverification → **now** | Prod-sim: audit → rever. → **now** | Legacy-sim: audit → rever. → **now** |
|---|---|---|---|
| BALANCED | 46 → 46 → **60** | 49 → 49 → **47** | 41 → 41 → **47** |
| MAX_QUALITY | 43 → 38 → **60** | 48 → 60 → **38** | 40 → 47 → **34** |
| MAX_EFFICIENCY | 39 → 39 → **60** | 45 → 45 → **50** | 42 → 42 → **43** |
| FASTEST | 37 → 38 → **60** | 34 → 20 → **34** | 30 → 22 → **26** |
| **Total** | 165 → 161 → **240** | 176 → 174 → **169** | 153 → 152 → **150** |

### 1.2 Hand scenarios — agreements (of 8/policy; 32 total)

Identical-evidence 22 → 26 → **32** (8/8 every policy).
Prod-simulation 21 → 25 → **28**; legacy-simulation 24 → 28 → **27**.

Reading: identical-evidence equivalence is now exact on these fixtures.
Prod-simulation *fell* (188→169 on the grid) because the simulation strips
history from rank (`reliability=None`, `latency=None`) while route still
sees candidate scalars (assumed success 0.9 when absent, candidate latency,
`success_rate` when present) — i.e. the remaining divergence is adapter
evidence manufacture (§4/FD-2), not scorer disagreement. MAX_QUALITY
prod-sim dropped 60→38 for exactly that reason (§4, MAXQ probe).

*Bias disclosure (carried from both predecessors): uniform independent draws
overstate tradeoff conflict; per-cell changes and the hand fixtures are the
load-bearing numbers. The grid builders supply p95==avg==candidate latency
and single-key benchmarks, so latency-source and task-fit-provenance
defects (§4) are invisible to the landscape counts and are probed separately.*

### 1.3 Predecessor probe xfails: 15 remaining, classified

`test_routing_consistency_probe`: 21 passed / 1 failed / **15 xfailed**
(was 7/30 at audit, 11/26 at reverification).

| Xfail | Verdict now |
|---|---|
| RU-01 BALANCED `=="a"` | **Stale.** Both now pick `"c"` (canonical weighted BALANCED). Agreement holds; only the expected winner name is obsolete (`test_ru01_agreement_now_holds_but_winner_is_c_not_a`). |
| RU-06 FASTEST latency source | **Justified xfail (genuine).** Rank p95-fast wins; route avg-fast wins on identical numbers (FD-2). |
| RU-08 MANUAL | **Justified (genuine API gap).** `rank()` has no manual target; route honours weak pick (§4). |
| RU-09 load | **Half stale.** Automatic-policy half now agrees (saturated rejected/demoted both sides, `idleweak`); MANUAL half still fails for the RU-08 reason. |
| RU-11 model unhealthy | **Justified (genuine adapter loss).** Candidate shape has no model-health field; `_normalize_candidate` drops top-level `healthy` (FD-11). |
| RU-13 capability alias | **Justified (genuine).** Profile caps stored raw + required not canonicalized on the profile path (FD-11). |
| RU-15 token basis | **Justified (genuine wiring).** Profile style hard-codes 2000/800; canonical supports caller tokens, adapter never threads them (FD-3). |
| RU-26 feature asymmetry | **Justified (genuine wiring).** Streaming eligibility-only; tier router-only; canonical supports both, callers expose disjoint subsets (FD-11). |
| RU-18 endpoint `resolve_strategy` | **Justified.** Endpoint still forwards `?policy=` (default `BALANCED`) straight to `rank()` and as user strategy to the dry-run; org policy is shadowed by the query default. |
| RU-27 endpoint filters/history | **Justified in form, improved in fact.** Still no `filter_eligible` call and no observed `history=` to `rank()`; but `rank()` internally canonical-demotes ineligible models and endpoint now passes `quality_history` — deprecated no longer ranks #1 (§6). |
| RU-18b dispatch session/org/history | **Stale surface, mostly fixed in fact.** Source-string probe still fails (`observed_stats` literal absent), but `_route` now passes `db_session`+`organization_id`+`user_id` (and, since the concurrent edit, session unconditionally, §7), enabling router-internal observed/history lookup when the strategy pipeline engages. |
| RU-19 builder fabricates | **Justified residue only.** `or 0.7`/`or 500` fabrication is gone (0.0 preserved, absents stay absent); the domain `benchmark` dict still never reaches dispatch (scalar `bench_score` only), and SQL still filters only `is_enabled`. |
| RU-20 receipt labels | **Justified.** With a budget the mystery candidate is now rejected (probe form raises); with no budget it is selected at $0.00 and the receipt still presents bench 0.7/reliability 0.9/cost 0.0 with no assumption text (§4). |
| RU-22 single weight knob | **Partially stale.** Canonical scoring reads both namespaces (`default_weights()` aliases BENCH→quality+task_fit, OBSERVED→reliability, LAT→speed); legacy public helpers `ranking.default_weights()`/`router.routing_weights()` remain disjoint (measured, §2). Probe measures the legacy helpers. |
| RU-23 no-evidence 0.88 | **Justified (genuine).** Still exactly 0.88 BALANCED and kept-best under MAX_EFFICIENCY (§2). |

---

## 2. Math spot-checks (hand-recomputed in test code; helpers not called for expected values)

All in `test_final_reverification.py` §2; expected values computed with plain
arithmetic inline.

- **tradeoff3 BALANCED (cost/speed/retry/dedupe).** Hand: retry `1/0.9`,
  costs `[0.0478222, 0.0056356, 0.0239111]`, `cost_unit=cheapest/cost`,
  `speed_unit=100/latency`, dedupe halves task_fit weight (0.20→0.10, sum
  0.90 renormalized), penalty 0 (all present, conf 1, n=30). Hand scores:
  m2 **0.788889**, m1 **0.653965**, m3 **0.627375** — matches `rank()`
  exactly, and `route()` exactly **when candidates carry `status="active"`**.
  Without a status key route scores are each exactly **−0.027778** lower
  (availability 0.5 vs 1.0 × normalized weight 0.0556) — FD-2 score-parity
  defect, xfail pinned; with status explicit the probe passes.
- **Load inflation + multiplier + availability (load_score 0.5 fixture).**
  Hand: inflation `1+2(1−.5)=2.0` (latencies 200/600), availability
  `0.3+0.7·.5=0.65`, score multiplier `0.6+0.4·.5=0.8`. Hand scores A
  **0.735556**, B **0.507407** — match `rank()` (expected_costs, inflated
  latencies, components verified). ✓
- **Uncertainty penalty decay.** Fixture missing 3/6, n=10: hand penalty
  `max(−(0.10·.5+0.05·(1−10/30)), −0.12)/(1+10/10) = −0.041667`, base from
  present renormalized weights 0.82 → score **0.778333** — matches
  `canonical_scoring` exactly (cap not binding; decay halves at n=10). ✓
  The no-evidence extreme of the same formula is RU-23: base 1.0 (availability
  only) − capped 0.12 = **0.88** — hand-consistent, product-wrong (§1.3).
- **MAX_QUALITY combined 0.571/0.429.** Hand: reliable
  `.571·.75+.429·.99=0.8530` > flaky `.571·.85+.429·.40=0.6569` — both
  systems pick `reliable` under identical evidence. ✓ (No-observed context
  diverges, §4/FD-7.)
- **MAX_EFFICIENCY floor = max(env 0.55, profile threshold).** Direct
  canonical probes: profile 0.6 → q57 (cheapest, bench .57) excluded, q90
  picked; no profile (floor .55) → q57 picked; env
  `MAX_EFFICIENCY_QUALITY_THRESHOLD=0.7` + profile 0.6 → floor 0.7, q57
  excluded. ✓ Note the *system* floor nevertheless differs rank-vs-route
  (§3/FD-3): rank passes no profile threshold and instead hard-demotes
  <0.60 in its adapter.
- **FASTEST no-evidence guard.** Hand rule verified on the rank side:
  history=None → all latencies `None` → guard orders by score (strongexp
  0.8369 > cheapweak 0.6660 in the probe fixture). On the route side the
  guard is unreachable: `_normalize_candidate` manufactures latency 1000
  when absent, canonical sees ties, cost tiebreak picks cheapweak despite
  its lower score (0.7586 vs strongexp 0.8674 recorded). Xfail pinned (FD-2).

Legacy env namespaces (RU-22): `ROUTER_W_BENCH=0.9` moves canonical quality
(and task_fit) but not `ranking.default_weights()`; `ROUTER_W_QUALITY=0.9`
moves canonical + ranking but not legacy `routing_weights()["bench"]`;
`ROUTER_W_OBSERVED=0.7` moves canonical reliability + legacy routing but
not ranking. Scoring paths (rank/route non-manual) both use canonical, so
the *scorer* is unified; the two legacy helper APIs are not.

---

## 3. Equivalence beyond the landscape (context-difference probes)

Each row: identical underlying registry evidence, different *named* context.

| Probe | Measured | Classification |
|---|---|---|
| Profile threshold (bench .57 cheapest/fastest) | rank → slow90 (all policies); route profile=ECONOMY/SPEED (thr 0.50) → fast57; route BALANCED (0.60) → slow90 | **Genuine parity defect.** Context diff = route-only `profile` threshold param; rank has instead a hard <0.60 demotion for every policy (`ranking.py:575-578`, unconditional second loop). A caller cannot express one threshold semantics to both. |
| All bench <0.60 (.50/.55) | rank returns a pick every policy (a50/b55); route raises `ValueError: No eligible model` every policy | **Genuine.** Demote-and-return vs reject-and-raise. |
| Budget, unknown pricing ($0.01) | rank: mystery #1 score **0.921** (cost excluded, renormalized); route: mystery rejected `unknown pricing with budget limit`, priced picked | **Genuine (FD-3).** Context diff = `hard_budget=False`/profile-style in rank eligibility vs router-style any-budget-hard. |
| Budget, all over budget ($0.001) | rank returns top (a, 0.717); route raises no-eligible | **Genuine.** Same demote-vs-raise split. With aligned tokens and ≥1 in-budget model, top-1s agree. |
| Budget token basis (endpoint-realistic) | $10/$20-per-1M, budget .0355: rank (defaults 2000/**800**) est .0360 demotes; route (complexity 3 → **768** out) est .03536 keeps `edge` | **Legitimately different context, genuinely risky wiring.** Scorer agrees under aligned tokens (2000/768 both keep); divergence is the endpoint calling `rank()` with default tokens (`intelligence.py:460-465` passes none) vs dispatch analysis tokens. |
| FASTEST latency source (p95 100/avg 1000 vs inverse) | rank → p95fast_avgslow; route → p95slow_avgfast | **Genuine (FD-2).** Adapter extraction differs; canonical scorer is innocent. |
| FASTEST e2e (5.0s vs 0.2s) | rank honours e2e → p95slow (200ms); route ignores (no e2e key survives normalization) → p95fast (100ms) | **Genuine (FD-2).** |
| MAX_QUALITY, no observed stats | rank(history=None) → flaky (qc=bench: .85>.75); route(observed=None, candidate succ .99/.40) → reliable (canonical qc .853>.657) **while its own breakdown qc shows flaky .85 > reliable .75** (observed_component=bench fallback) | **Genuine (FD-7).** Three qc definitions by context; breakdown certifies the loser. With candidate `success_rate` absent route reliability defaults to assumed 0.9 both sides and picks flaky — pick then matches rank, mechanism still manufactured evidence. |
| Score parity, status emission | route−rank = −0.027778/candidate when candidates omit `status`; exact equality when `status="active"`; mixed emission (only m1 carries status) boosts only m1 by +0.0278 | **Genuine (FD-2).** Eligibility maps `""`→active; `_availability_for` maps `""`→0.5 factor. Top-1 unaffected on homogeneous fixtures; close calls with mixed-status producers flip on emission shape alone. |
| Multi-domain benchmark `{coding:.95, math:.55}` | profile ev: quality **0.75** (mean) / task_fit **0.95** (coding); candidate ev (route category bench): quality **0.95** / task_fit **0.95**. With `{coding:.95, overall:.5}`: profile quality **0.5** (overall wins) vs route bench **0.95** (coding wins) | **Genuine (FD-3taskfit).** `quality_unit` (overall/general/mean) vs `_bench_for(category)` (category→overall→scalar) extract different quality from the same registry dict; candidate adapter also sets task_fit=quality unconditionally, profile adapter computes a distinct domain task_fit. Single-key fixtures hide this. |

---

## 4. Feedback learning (P1) — math verified, three adversarial holes

Producer (`feedback.py:_quality_events`, `quality_history`) and scorer
(`canonical_scoring` blend) probed separately and end-to-end through the
router with a live session.

**Correct, measured:**

- Blend: `quality ← (1−0.6·conf)·quality + 0.6·conf·raw_score`, clamped.
  Direct: challenger .80 + single-fake history (raw 1, conf .25, w=.15) →
  component **0.83**, score 0.8905 < incumbent .9-model 0.9389 — **a single
  fake 5-star cannot flip a strong incumbent** (direct and route-level
  probes pass). Cap: conf 1, raw 0 on .9 → **0.36** exactly (max weight 0.6). ✓
- Producer shrinkage: one user 5-star → weight_sum 1, raw 1.0,
  confidence `1/(1+3)=` **0.25**, shrunk `quality_score` **0.70** = hand
  `(1·1 + 2·0.55)/3`. ✓
- Provider errors excluded from quality: validation-pass + 30
  `provider_error` failures → raw/confidence/n unchanged (n=1). ✓
  Regeneration/correction-only rows (no rating/acceptance verdict) → n=0,
  raw `None`. ✓
- Org scoping (direct): org1 pass / org2 fail rows → org1 raw 1.0 n=1;
  rows bound to unknown executions (999999) invisible under org filter. ✓
  Route with explicit org: other-org rejections invisible (existing suite
  and this suite's direct probes). ✓
- Affinity producer: <2 own events → `None`; two accepts → **1.0**; other
  user's accepts invisible (`None`). Canonical scorer at producer range:
  aff 0 → ×0.95, aff 1 → ×1.05 exactly (baseline 0.8889 fixture). ✓

**Genuine holes (xfail-pinned):**

- **FD-6 — No-benchmark replacement bypasses shrinkage.** When `quality is
  None`, canonical sets `quality = hist_score` outright (1.0 at conf 0.25)
  while logging "weight 0.150". Measured: ghost model scores **0.983** and
  beats a measured 0.9 incumbent. Bench-present path is correct; the
  fallback is an adversarial lever for any unbenchmarked model with one
  friendly rating. (Side effect also pinned: honest blending breaks
  quality==task_fit, so dedupe halving silently turns off for blended
  candidates — `dedupe_adjusted` False vs True for the incumbent.)
- **FD-4 — Provider-error storm flips the route pick via load, not quality.**
  Quality blend is clean (`quality_history_score=None` both models), but
  router session load-attach calls `system_load.snapshot_from_db`, which
  counts **all** `model_outcomes` rows in its 60s window as `recent_rpm`
  with no `provider_error` filter (`system_load.py:334`). At 20 storm rows:
  benchking load_score ≈0.83 → latency ×1.33 (500→666.7ms), availability
  and score discounts → **0.7748 vs steady 0.8111, pick flips**. At 6 rows
  (existing suite) the effect is sub-threshold and the pick survives —
  "cannot lower quality" is true of the blend and false of the decision.
- **FD-5 — Session without org leaks cross-org history.** Router passes
  `organization_id=effective_org` (possibly `None`) to
  `quality_history_for_models`; `None` means unscoped global history. Same
  seed that is correctly invisible under explicit org1 flips the pick when
  routed with `db_session` and no `organization_id`. Reachable in
  production whenever the executions-row org lookup yields None while a
  session is passed (now: always, §7).
- **FD-8 (low) — Affinity ±5% is producer-enforced only.** Direct canonical
  callers can pass aff=10 → ×1.95 (score clamped 1.0); aff −5 → ×0.45.
  `feedback.user_affinity` can only return [0,1] means today, so production
  dispatch/endpoint paths are bounded; the scorer does not enforce its own
  claimed bound.
- Endpoint note: `get_intelligence_rankings` passes `quality_history`
  (org-scoped, or global for cross-org admins where `org_id=None`) but no
  observed `history=` and no `user_affinity` to `rank()`; dispatch passes
  both when a session+user are present. Simulation-vs-dispatch feedback
  contexts therefore differ by construction even where the blend is shared.

---

## 5. Regression hunt in the canonical adapters

- **FD-1 Name-keyed dispatch id recovery (the serious one).**
  `executions._routing_candidates` emits `model_id=name, id=name,
  _model_db_id=<int>` (`executions.py:490-504`). Router normalization keeps
  `raw` = that dict; canonical `normalize_from_candidate` recovery tries
  `int(model_id)` (fails), then `raw["id"]` (= name, fails) — **`_model_db_id`
  is never read** (`canonical_routing.py:504-516`). Measured:
  `ev.model_id_int is None` for the production shape, `201` for the
  test-feedback shape (`id=201`). End-to-end with a live session and 6×
  rejection history: test shape flips benchking→steady (breakdown
  `quality_history_score=0.0`); **production shape does not flip and shows
  `quality_history_score=None`**. Same miss applies to affinity (int-keyed
  lookup against `model_id_int=None` ev) and to router load-attach aliasing
  (`raw["id"]` is the name). Builder-attached load snapshots still arrive
  (builder keys by DB id directly), masking the breakage. Xfail-pinned at
  both unit and route level; control test passes.
- **Task-fit provenance:** see §3 table (quality 0.75 vs 0.95; overall-key
  variant 0.5 vs 0.95). Genuine adapter defect; also relevant: dispatch
  builder carries only scalar `extra["bench_score"]`, never the benchmark
  dict, so production route quality is category-blind scalar while endpoint
  rank quality is dict-derived — another context the landscape cannot see.
- **MANUAL bypass scope (measured):** canonical `manual_mode` suspends
  saturated-load and unknown-pricing rejections only. Verified:
  saturated+weak manual → eligible (`manual_eligibility` ok, router picks
  weak bench .50 via hard_ok threshold bypass); unknown pricing under
  $0.001 budget → router MANUAL picks weak; **known over-budget**
  ($0.003536 > $0.001) → `ManualModelRejected` (xfail-pinned as
  scope-ambiguous: consistent with the canonical comment "bypasses
  pricing-unknown + saturated", inconsistent with a broad "pricing bypass"
  reading); missing capability → rejected (`ManualModelRejected`, canonical
  `decide_manual` raises); deprecated → `decide_manual` raises. Router
  MANUAL does not use `canonical_scoring`/`decide_manual` at all (legacy
  composite path) and feedback never applies to a manual pick — by design,
  but it means MANUAL decisions are outside the "one engine" claim.
  `rank()` MANUAL remains a BALANCED alias with the <0.60 demotion (§1.3).
- **Eligibility-before-scoring ordering (unchanged ✓).** Route: hard
  filters → `hard_ok` → profile-threshold → eligible → observations/feedback
  (eligible ids only) → canonical scoring. Probes: a capability-rejected
  cheapest model (bench .99, $0.1) and a threshold-rejected cheap model
  neither appear in `candidates` nor shift eligible scores — eligible-pair
  scores and pick are identical with/without the rejected models present.
  Rank computes eligibility first too, but then scores eligible and
  ineligible subsets *separately* (relative cost/speed units are
  subset-local) and concatenates eligible-then-ineligible; `ScoredCandidate`
  exposes no eligibility flag, so tail membership is the only signal.
- **Budget hard semantics parity:** §3 — genuinely divergent (unknown-pricing
  kept in rank / rejected in route; all-over-budget returns vs raises;
  token-basis boundary at endpoint defaults). `filter_eligible` soft-budget
  path (unknown pricing kept + assumption recorded) matches neither rank
  (kept, no assumption surfaced on the candidate) nor route (rejected).
- **FD-11 Eligibility caller-disjoint features (canonical supports all; adapters thread subsets):**
  RU-13 alias (profile caps raw `{"code"}`, required `coding` not
  canonicalized on profile path → reject; candidate path canonicalizes both
  → keep); RU-11 model health (profile `healthy=False` rejects; candidate
  normalization retains only provider health); RU-15 tokens (profile style
  overrides `needed_tokens` to 2000/800 inside canonical eligibility);
  RU-26 streaming/tier one-sided. Each xfail-pinned with the precise
  missing thread named. Fixed and verified passing: RU-10 (deprecated/
  discovered rejected both), RU-12 (undeclared caps rejected both), RU-14
  (unknown context rejected both), RU-17 (saturated rejected both,
  automatic strategies), RU-02/RU-04 threshold/top-1 agreement under
  aligned contexts.

---

## 6. Predecessor suite failures, classified (10 + 1 + 1)

`test_routing_reverification` failures — in every case the *load-bearing*
assertions pass in the improved direction; the failing line is a stale
pin of old behaviour:

1. `test_ru16_..._only_when_budget_present` — no-budget residue pin
   (mystery wins MAX_EFFICIENCY at $0) now reversed: priced peer wins
   (canonical cost `None`→inf). Improvement; mystery alone still selectable.
2. `test_ru18_org_automatic_row...` — expects AUTOMATIC-composite pick
   `mid`; canonical AUTOMATIC/BALANCED weighted pick is now `cheapweak`
   (bench .55 admitted by the ECONOMY profile threshold 0.50 context).
3. `test_newdefect_endpoint_dry_run...` — all policies now produce a
   non-`None` `router_pick_model_id` (assertions pass); fails only on the
   trailing `out[0].name == "deprecatedbest"` (now `cheapweak`).
4. `test_newdefect_manual_without_model_id...` — ND-8 assertions pass;
   same stale first-row assert.
5. `test_landscape_hand_scenario_counts` — pinned (27,22,25); now (32,28,27).
6. `test_landscape_random_grid_counts...` — pinned (183,188,160) and the
   old-ranking reconstruction asserts; now (240,169,150) (§1.1).
7. `test_still_open_policy_divergences...` — bundled still-open asserts;
   fails at the first (RU-01 now agrees on `c`). RU-06 inside the same
   bundle still diverges (§3) but is no longer reached.
8. `test_still_open_eligibility_divergences...` — router now rejects
   deprecated/discovered etc. through canonical eligibility (reasons
   non-empty where the pin expects `[]`).
9. `test_still_open_ru27_endpoint_ranks_deprecated_first` — deprecated now
   demoted by canonical eligibility inside `rank()`; endpoint functional
   probe in this suite confirms: not first, not the router pick, exactly
   one `is_router_pick` per policy.
10. `test_ru18_db_session_sqlite_transaction...` — **concurrent-change
    regression (§7):** `_route` now always passes `db_session`, so legacy
    candidates report strategy-path `history_status` ("insufficient
    history (0 samples < 5 required)") instead of `""`. Pick and
    transaction assertions still pass.

`test_routing_consistency_probe` failure:
`test_assumed_evidence_characterization...` — fails only on the
source-string assert `"score_breakdown" not in src`; the string now appears
in a concurrent debug-log line (`executions.py:664`). Semantics unchanged:
`RoutingDecision` persistence still stores only
candidates/rationale/estimated_cost (`executions.py:778-781` at audit time).

`test_router_verification` failure:
`test_classification_accuracy_recomputed_manually` — analyzer dataset
accuracy 0.8 vs pinned 1.0 (40 cases). Unrelated to routing/scoring;
present standalone and combined in the final run. Flagged, not chased.

---

## 7. Concurrent working-tree changes observed mid-audit

The parent session edited `executions.py` while this audit ran (final-state
evidence): (a) `route_kwargs.setdefault("db_session", db)` unconditionally
(lines 612-619) — every dispatch now takes the router's session path
(observed-history lookup per candidate, strategy resolution to AUTOMATIC
when no org row exists, feedback computation when ids recover), partially
reversing the ND-4 legacy-preservation gate in `_route`; (b) a
`WARNING`-level debug log of the raw decision on every dispatch (line 664).
Effects measured above: FD-5's reachability widened, predecessor failures
#10 and the probe source-string failure appeared. These may be transient
parent edits — re-verify before ship; they are not canonical-core behaviour
and no finding in §0 depends on them (FD-1 holds with or without (a)).

---

## 8. Remaining-defect list, ranked

| # | Defect | Sev. | Evidence |
|---|---|---|---|
| FD-1 | Production dispatch shape loses numeric model id → feedback/affinity/history joins dead in real dispatch | **Critical** | `model_id_int=None` prod shape vs 201 test shape; route flip control passes, prod shape `quality_history_score=None`, no flip (§5) |
| FD-2 | Candidate adapter manufactures evidence: bench .7 / success .9 / latency 1000 defaults; latency avg-vs-p95; e2e dropped; status `""`→availability .5 | **High** | RU-06, e2e, FASTEST-guard, score-parity probes (§2/§3) |
| FD-3 | Budget/threshold caller contexts diverge rank-vs-route (hard semantics, token basis, profile threshold, all-below-threshold returns-vs-raises) | **High** | §3 probes with measured scores/prices |
| FD-3b | task_fit/quality extraction differs for multi-domain & overall-key benchmarks; dispatch builder scalar-only | **High** | 0.75/0.95 vs 0.95/0.95; 0.5 vs 0.95 (§3) |
| FD-4 | Provider-error storm flips route pick via load snapshot recent_rpm | **High** | 20 rows: 0.7748 vs 0.8111 flip; quality blend clean (§4) |
| FD-5 | No-org session routing leaks cross-org quality history | **High** | Flip under `db_session`+no-org; invisible under explicit org (§4) |
| FD-6 | No-benchmark candidates get full historical quality at low confidence | **Medium** | Ghost 0.983 > measured .9 incumbent (§4) |
| FD-7 | MAX_QUALITY breakdown `quality_combined` ≠ canonical sort key without observed stats | **Medium** | Breakdown qc flaky .85 > reliable .75, reliable selected (§3) |
| FD-8 | MANUAL inexpressible in `rank()`; router MANUAL outside canonical scorer; known-over-budget scope ambiguous | **Medium** | §5 probes |
| FD-9 | RU-23 no-evidence inflation (0.88, kept-best) + RU-20 receipt unlabelled & breakdown not persisted by `_route` | **Medium** | §1.3/§2; persistence lines cited §6 |
| FD-10 | Endpoint simulation context ≠ dispatch: no observed history/user_affinity/token args to `rank()`, dry-run budget `None`, dry-run candidates latency-free | **Medium** | `intelligence.py:460-532` reading + §3 token probe; frontend labels now consumed (reverification ND-2 test passes) |
| FD-11 | Eligibility features caller-disjoint despite one function (RU-11/13/15/26) | **Medium** | §5 xfail probes |
| FD-12 | Affinity bound producer-only; dedupe silently off after blending; legacy env helpers disjoint | **Low** | §4/§2 measurements |

**Bottom line:** the unification is real where it counts most — one
eligibility function and one scoring function now decide both surfaces under
equivalent evidence (240/240, 32/32, hand-math exact). The claim "one
authoritative engine" will be earned end-to-end when the adapters stop
inventing/dropping evidence (FD-1…FD-4), the budget/threshold contexts are
threaded identically (FD-3), and MANUAL/feedback edge cases above are
closed. Until then, treat identical-evidence agreement as proven and
production-wiring agreement as unproven — with FD-1, production dispatch
feedback learning specifically is inert despite passing tests.

*Environment:* all results from clean reruns in
`C:\Users\nutel\Documents\Default Project\ai-orchestrator-platform\backend`;
warnings are the pre-existing SAWarning drop-cycle and unknown
`pytest.mark.regression` marks in predecessor probes.
