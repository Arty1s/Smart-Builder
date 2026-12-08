# AI Cost & Performance Intelligence — Shared Contracts (addendum to ARCHITECTURE.md)

Available to ALL tiers including free. Never gate behind entitlements. Never fabricate.

## Evidence taxonomy (MUST use everywhere, backend + frontend labels)
- MEASURED: observed from our own execution (tokens, latency, cost from registry pricing).
- VERIFIED_OFFICIAL: competitor price/limit copied from an official source URL + verification_date.
- CALCULATED_ESTIMATE: arithmetic from measured usage × verified price, with methodology + assumptions + confidence (low/medium/high).
- OBSERVED: empirically observed subscription behavior, flagged as non-official, with notes.
- UNKNOWN: no reliable data. Display as "Unknown" / "Not available". Never $0, never guessed.

## New tables (Beam-Data owns; append to backend/app/models.py, new alembic revision 0002)
- competitor_prices: id, competitor (claude|openai_codex|gemini|other), model_match, input_per_1m_usd NULLABLE, output_per_1m_usd NULLABLE, cache_read_per_1m_usd NULL, reasoning_pricing_note NULL, source_url, verification_date, confidence (low|medium|high), is_current bool, notes. NULL price = unknown, must stay NULL.
- competitor_price_history: id, price_id FK, full snapshot of rates + changed_at + change_source.
- competitor_subscriptions: id, competitor, plan_name, price_monthly_usd NULLABLE, usage_limit_desc, limit_window, allowance_model (messages|tokens|windows|unknown), source_url NULLABLE, verification_date NULLABLE, evidence (VERIFIED_OFFICIAL|OBSERVED|UNKNOWN), notes.
- efficiency_reports: id, execution_id FK unique, actual_cost_usd (MEASURED), duration_s, models_used JSON, agents_used JSON, validation_summary JSON, counterfactuals JSON (list per competitor), subscription_impacts JSON, methodology_version, created_at.
- monthly_reports: id, organization_id FK, user_id FK NULLABLE, year_month (YYYY-MM), tasks_completed, models_used JSON, total_cost_usd, savings_vs_reference JSON, aggregates JSON, created_at. Unique (org, user, month).

## Calculation service interface (HY4 owns: backend/app/services/intelligence/*)
- evidence.py: EvidenceLevel str-enum (MEASURED, VERIFIED_OFFICIAL, CALCULATED_ESTIMATE, OBSERVED, UNKNOWN) + label helpers.
- counterfactual.py: UsageBreakdown pydantic (input_tokens, output_tokens, cached_tokens, reasoning_tokens, tool_calls, retries, agent_overhead_factor, duration_s). CounterfactualEstimate pydantic (competitor, cost_low_usd|None, cost_central_usd|None, cost_high_usd|None, evidence, methodology: str, assumptions: list[str], source_url|None, verification_date|None, confidence, quality_caveat: str const "Equal tokens != equal quality").
  estimate_counterfactual(usage: UsageBreakdown, price_row: dict|None, competitor: str) -> CounterfactualEstimate. If price_row None or rates NULL -> all costs None, evidence UNKNOWN. Adjustments: tokenization_factor default 1.0 param, reasoning tokens priced at output rate unless row says otherwise, cache credits only if verified, tool-call/retry overhead as explicit additive assumption lines. Return LOW/CENTRAL/HIGH band (factors 0.8/1.0/1.3) unless methodology justifies otherwise; document why.
- subscription_impact.py: estimate_allowance_impact(usage, sub_row|None) -> {fraction_used|None, windows_equivalent|None, evidence, notes}. Only when allowance_model known; else UNKNOWN with "not defensible" note.
- methodology.py: METHODOLOGY_VERSION = "1.0"; build_methodology() -> dict stored on every report (version, formula steps, adjustment defaults, quality caveat, transparency statement).
- report_builder.py: build_efficiency_report(execution_record: dict, usage: UsageBreakdown, price_rows: list, sub_rows: list, validation: dict) -> dict matching efficiency_reports columns. Pure function, no DB.
- benchmark_compare.py: run_comparative_benchmark(task_cases, chat_fn_per_model: dict) -> per-model {score, latency, tokens, cost, evidence MEASURED for ours, others only if actually executed}. Identical tasks, same harness. Never invent rival scores.

## API (Beam-Data owns; register routers in main.py; NO entitlement checks on these routes)
- GET /executions/{id}/efficiency -> report or 404 (auto-build on the fly from execution+usage if missing, methodology v1.0)
- GET /executions/{id}/efficiency/detailed -> full counterfactuals + methodology + assumptions + sources
- GET /reports/monthly?month=YYYY-MM -> aggregated; 404 if no data (never synthesize)
- Admin CRUD: /admin/competitor-prices, /admin/competitor-subscriptions (+/{id}), history auto-written on rate change; responses include evidence + verification metadata.

## Frontend (Beam-UI owns: frontend/components/efficiency/*, monthly section, docs)
- <EfficiencyReport executionId> collapsible card below execution detail: actual cost (MEASURED), duration, models/agents, per-competitor bars (central estimate) with evidence badges, savings % vs reference ONLY when central estimate exists (else "Unknown"), validation summary, "why these models" (routing explanation passthrough), "Explore detailed comparison" -> detailed view (methodology, assumptions, sources, confidence, quality caveat).
- Monthly view: tasks, models count, total cost, savings vs reference, model-mix donut; empty state when no data; "Demonstration data" tag iff seeded demo.
- Every figure carries evidence label. Competitor names: Claude, OpenAI/Codex, Gemini. Currency: USD primary (screenshots show EUR; use USD to avoid FX fabrication, note FX assumption if converting).

## Rules
- Ship registries EMPTY. Seed adds nothing but one clearly-labeled DEMO competitor row only if flagged is_demo=true (prefer empty + docs).
- Do not break the 3 execution modes; read-only integration (report built from stored execution/usage rows).
- Tests (Beam-Data): counterfactual UNKNOWN when no price; band ordering low<=central<=high; history written on update; efficiency endpoint 404-without-data vs built-with-data; monthly aggregation math; evidence labels present in responses.
