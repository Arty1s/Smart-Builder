# Pricing Assumptions — UNVALIDATED BUSINESS ASSUMPTIONS

> **Status: UNVALIDATED.** Every monetary figure in this document and in the
> codebase's finance/billing modules is an UNVALIDATED BUSINESS ASSUMPTION.
> None of these numbers has been verified against real provider costs, market
> research, or customer willingness-to-pay. Do **not** quote them to customers
> or use them for revenue recognition until the decisions below are resolved.

## 1. Subscription tier prices (EUR / month) — UNVALIDATED

| Tier | Assumed price | Source flag |
| --- | --- | --- |
| BASIC | 9.99 EUR | UNVALIDATED BUSINESS ASSUMPTION |
| PRO | 19.99 EUR | UNVALIDATED BUSINESS ASSUMPTION |
| ULTRA | 39.99 EUR | UNVALIDATED BUSINESS ASSUMPTION |

Configured via `SKEPT_BASIC_EUR`, `SKEPT_PRO_EUR`, `SKEPT_ULTRA_EUR` env vars
(defaults above). Tagged unvalidated in `backend/app/services/billing.py`.

## 2. Entitlement mapping — UNVALIDATED

- BASIC -> SINGLE only.
- PRO -> SINGLE + SAME_MODEL_MULTI.
- ULTRA -> all modes (including AUTO / multi-model multi-agent).

Whether these mode gates match customer value perception is unvalidated.

## 3. Usage / routing unit costs — UNVALIDATED

Per-token routing costs used by `backend/finance/simulate.py` (EUR per 1k tokens)
are planning placeholders (economy/balanced/quality tiers). They are NOT measured
provider costs. No unlimited-usage promise is made: every plan is subject to hard
caps and quotas.

## 4. No unlimited-usage promises

- All tiers are subject to per-user / per-org / per-provider cost and token caps.
- Hard caps (`HARD_CAP_USD` etc.) are enforced before enqueue and raise on breach.
- Spending alerts fire at 80% and 100% of configured monthly caps.
- Billing runs in test mode only (`BILLING_ENABLED=false` by default); real
  billing provider integration is not wired.

## 5. What must be decided before launch

1. Final subscription prices and currency (EUR vs USD) with market validation.
2. Real provider cost tables (input/output/cached per model) from verified sources.
3. Per-tier included allowance (tokens/requests) and overage rates.
4. Hard-cap values per tier and per organisation.
5. Overage billing model (metered vs. blocked) and invoice cadence.
6. Whether AUTO / multi-model multi-agent mode is included in PRO or ULTRA only.
7. Refund / cancellation / proration policy.
8. Tax / VAT handling and invoicing jurisdiction.
9. SLA / uptime commitments tied to paid tiers.
10. Whether any "unlimited" marketing claim will ever be made (default: no).

## 6. Tagging rule

Any new monetary figure added to code or docs MUST be tagged
`UNVALIDATED BUSINESS ASSUMPTION` until verified. Verified figures require a
source URL and verification date (see `COST_METHODOLOGY.md`).
