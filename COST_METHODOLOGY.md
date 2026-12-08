# AI Cost & Performance Intelligence — Methodology

Public-facing benchmark methodology for the platform's cost and performance intelligence features. All figures in the UI cite an evidence level defined in `COST_INTELLIGENCE_CONTRACT.md`.

## 1. Scope and principles

- Available to all tiers, including free. Never gated behind entitlements.
- Never fabricate. A value without a defensible source is `UNKNOWN` and is rendered as "Not available" (never `$0`, never guessed).
- Currency is USD. Conversions to other currencies are not performed to avoid FX fabrication; any display in another currency must state the FX assumption.
- "Equal tokens != equal quality": cost parity does not imply quality parity. Every counterfactual carries this caveat.

## 2. Evidence taxonomy

Every figure carries one of:

| Level | Meaning |
| --- | --- |
| `MEASURED` | Observed from our own execution (tokens, latency, cost from registry pricing). |
| `VERIFIED_OFFICIAL` | Competitor price/limit copied from an official source URL with a verification date. |
| `CALCULATED_ESTIMATE` | Arithmetic from measured usage × verified price, with methodology, assumptions, and confidence (low/medium/high). |
| `OBSERVED` | Empirically observed subscription behavior, flagged as non-official, with notes. |
| `UNKNOWN` | No reliable data. Display "Unknown"/"Not available". |

## 3. Formulas

### 3.1 Actual (measured) cost

```
actual_cost_usd = sum over model calls of (input_tokens * input_rate + output_tokens * output_rate + cached_tokens * cache_rate) / 1e6
```

Rates come from the internal model registry pricing (verified). Token counts come from provider usage responses. Evidence: `MEASURED`.

### 3.2 Counterfactual (competitor) cost

For a given competitor price row and a measured `UsageBreakdown`:

```
base_input_cost  = input_tokens   * input_per_1m_usd  / 1e6
base_output_cost = output_tokens  * output_per_1m_usd / 1e6
cache_credit     = cached_tokens  * cache_read_per_1m_usd / 1e6  (only if verified; otherwise 0 with assumption line)
reasoning_cost   = reasoning_tokens * output_per_1m_usd / 1e6     (reasoning priced at output rate unless row states otherwise)
overhead         = explicit additive assumption lines (tool-call retries, agent overhead factor)
central          = (base_input_cost + base_output_cost + reasoning_cost - cache_credit) * tokenization_factor + overhead
```

If `price_row` is `None` or any required rate is `NULL`, all costs are `None` and evidence is `UNKNOWN`.

Tokenization factor defaults to `1.0` (adjustable per methodology).

### 3.3 Low / central / high bands

```
low    = central * 0.8
central = central
high   = central * 1.3
```

Band factors `0.8 / 1.0 / 1.3` reflect tokenization and pricing variance. They are documented here; any deviation must justify why in the report's assumptions. Ordering invariant: `low <= central <= high`.

### 3.4 Savings percentage

Only computed when a central estimate exists:

```
savings_pct = (competitor_central - actual_cost) / competitor_central * 100
```

If no central estimate exists, render "Unknown" (never a number, never `$0`).

### 3.5 Subscription impact

```
fraction_used      = measured_usage / allowance (only when allowance_model is known)
windows_equivalent = measured_usage / per_window_allowance (only when known)
```

If `allowance_model` is `unknown`, result is `UNKNOWN` with a "not defensible" note. Evidence for empirically observed behavior is `OBSERVED` and must carry a non-official disclaimer.

## 4. Adjustment table

| Adjustment | Default | Notes |
| --- | --- | --- |
| tokenization_factor | 1.0 | Accounts for tokenizer differences. Adjustable; document change. |
| reasoning pricing | output rate | Unless price row specifies otherwise. |
| cache credits | only if verified | Never assume cache discounts. |
| tool-call/retry overhead | explicit additive lines | Each overhead line must be listed in assumptions. |
| agent_overhead_factor | 1.0 | Multiplies task overhead for multi-agent runs. |

## 5. Source verification policy

- `VERIFIED_OFFICIAL` requires an official source URL **and** a verification date. Both must be present; missing either downgrades to `UNKNOWN` or `OBSERVED` as appropriate.
- Sources must be official vendor pricing/documentation pages. Third-party aggregators are not acceptable for `VERIFIED_OFFICIAL`.
- On rate change, a full snapshot is written to `competitor_price_history` with `changed_at` and `change_source`.
- Verification dates use ISO-8601 (`YYYY-MM-DD`).

## 6. Observed disclaimer policy

- `OBSERVED` data is empirically observed subscription behavior and is **not** official. Every `OBSERVED` figure must display a disclaimer: "Observed (non-official)".
- `OBSERVED` must never be presented as `VERIFIED_OFFICIAL`.
- Subscription limits derived from observation carry a "not defensible" note when allowance model is unknown.

## 7. Anti-fabrication rule

- Registries ship empty. No competitor prices, subscriptions, or reports are seeded as real data.
- A single clearly-labeled `DEMO` competitor row may be seeded only when `is_demo = true`; it must be tagged "Demonstration data" in the UI.
- Never synthesize monthly aggregations: `GET /reports/monthly` returns 404 when no data exists.
- Benchmark scores for competitors are only recorded when actually executed through the identical harness (`run_comparative_benchmark`); rival scores are never invented.
- Mock provider responses are flagged `is_mock = true` and never presented as real.

## 8. Confidence rubric

| Confidence | Criteria |
| --- | --- |
| high | Verified official rates, recent verification date (< 90 days), complete assumptions, no observed inputs. |
| medium | Verified rates but older verification or minor assumptions/estimates. |
| low | Observed inputs, incomplete assumptions, or verification date > 90 days. |
| unknown | Evidence is `UNKNOWN`. |

## 9. Assumptions table (defaults)

| Assumption | Default | Rationale |
| --- | --- | --- |
| tokenization_factor | 1.0 | Neutral starting point. |
| band factors | 0.8 / 1.0 / 1.3 | Tokenizer + pricing variance. |
| reasoning tokens | output rate | Conservative (reasoning usually billed as output). |
| cache credits | verified only | Avoid unverified discounts. |
| agent_overhead_factor | 1.0 | No inflation without evidence. |

## 10. Quality caveat

All counterfactuals carry the constant caveat: "Equal tokens != equal quality". Cost comparisons do not imply capability, safety, or quality equivalence between models.
