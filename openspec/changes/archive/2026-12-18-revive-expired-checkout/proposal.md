# Proposal

## Why

A payment that is not completed within `PAYMENT_TTL_MINUTES` (15 by default) becomes permanently `expired`, and its checkout link then only shows an error. In the sandbox this dead-ends testers and the services integrating with it, who keep using links from earlier sessions. Opening a checkout link for a payment that never completed should simply let the customer pay.

## What Changes

- Opening `GET /checkout/{payment_id}` for an expired payment revives it: status goes back to `pending`, it gets a fresh deadline of `PAYMENT_TTL_MINUTES` from now, any outstanding OTP is invalidated, and the normal checkout page is shown. The customer then pays through the usual flow (card → OTP → `paid` → webhook).
- The same applies to a payment still marked `pending` or `waiting_for_otp` whose deadline has passed: the checkout link revives it instead of expiring it.
- Paid and failed payments are unchanged: their checkout link still returns `409 PAYMENT_ALREADY_PROCESSED`. Paid payments are deliberately not reopened, to avoid charging the same order twice.
- **BREAKING**: `GET /checkout/{payment_id}` no longer returns `410 PAYMENT_EXPIRED` (nor `409` for an already-expired payment). Payments still expire automatically, and the pay and OTP endpoints still return `410 PAYMENT_EXPIRED` for an overdue payment; reopening the checkout link is how a customer recovers.

## Capabilities

### New Capabilities
- `payment-expiry`: How a payment's deadline is enforced (automatic expiry, `410 PAYMENT_EXPIRED` on the pay and OTP endpoints) and how opening the checkout link revives an expired, never-completed payment.

### Modified Capabilities
<!-- None: no existing spec covers payment expiry. -->

## Impact

- **Backend**: `app/api/routes/checkout.py` (revive instead of reject), `app/services/payments/lifecycle.py` (new atomic revive operation alongside `expire_payment_if_needed`).
- **API contract**: `GET /checkout/{payment_id}` returns the checkout page for expired payments instead of an error.
- **Unchanged**: worker expiry sweep, `/api/pay`, `/otp/*`, finalization, webhooks (expiry never sent a webhook, so nothing is retracted).
- **Docs/copy**: `README.md` (scenario testing row), `docs/api-reference.md` (hosted checkout page), `frontend/src/features/homepage/LifecycleStage.tsx` ("Expires automatically after 15 minutes if unpaid").
- **Tests**: `tests/test_payment_flow.py::test_expired_payment_rejected_across_endpoints` (checkout part) is rewritten; new tests cover revival.
- **Integrators**: a service that treats a payment as abandoned after its own timeout may now receive a `paid` webhook for it later, if the customer reopens the link and pays.
