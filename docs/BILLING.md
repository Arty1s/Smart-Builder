# Billing

> All prices in this document are **UNVALIDATED BUSINESS ASSUMPTIONS**. See
> `PRICING_ASSUMPTIONS.md`.

## Lifecycle (text diagram)

```
subscribe(plan) -> active (test receipt)
      |
      v
change-plan(new_plan) -> active + invoice 0.00 (test) + billing event
      |
      v
cancel(at_period_end=True) -> active, cancel_at_period_end=true
      |                          access remains until current_period_end
      v
  (period ends) -> expired flag set
      |
reactivate -> active, cancel_at_period_end=false
```

## Plans / entitlements (provisional)

| Plan  | Price (EUR/mo, unvalidated) | Modes |
| ----- | --------------------------- | ----- |
| BASIC | 9.99  | SINGLE |
| PRO   | 19.99 | SINGLE, SAME_MODEL_MULTI |
| ULTRA | 39.99 | SINGLE, SAME_MODEL_MULTI, MULTI_MODEL_MULTI, AUTO |

Every plan and the `/billing/plans` response is marked `provisional: true`.

## Test-mode behavior

- `BILLING_ENABLED=false` by default.
- All mutating billing operations return receipts containing `{"test_mode": true}`.
- No live provider is contacted; Stripe selection raises `NotImplementedError("configure Stripe credentials")`.
- Subscription state is still updated locally so entitlements can be exercised.

## Webhook contract

`POST /webhooks/billing`

Headers:
- `X-Billing-Signature`: HMAC-SHA256 hex digest of the canonical JSON payload
  using `BILLING_WEBHOOK_SECRET`.

Body (JSON): must include `event_id` (or `id`) and `type`. Supported types:
`subscription.updated`, `subscription.canceled`, `invoice.paid`, `invoice.payment_failed`.

Idempotency: a second call with the same `event_id` returns `{"duplicate": true}`
with HTTP 200 and performs no further processing.

Signature example (Python):

```python
import os, json, hmac, hashlib
secret = os.environ["BILLING_WEBHOOK_SECRET"]
payload = {"event_id": "evt_1", "type": "subscription.updated", "organization_id": 1}
sig = hmac.new(secret.encode(), json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(), hashlib.sha256).hexdigest()
```

## Not implemented

- Real payment processing / live Stripe integration.
- Proration on plan change.
- Dunning / retry schedules.
- Tax / VAT handling.
- Refunds beyond test receipts.

## Enabling a live provider later

1. Set `BILLING_PROVIDER=stripe` and provide Stripe credentials.
2. Implement a `StripeBillingProvider` satisfying `BillingProvider`.
3. Update `get_billing_provider()` to instantiate it (currently raises).
4. Set `BILLING_ENABLED=true`.
5. Run migration `0008_billing_lifecycle` and verify webhook signature sharing.