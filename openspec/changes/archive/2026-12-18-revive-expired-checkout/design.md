# Design

## Context

See proposal.md - Why. Requirements are in `specs/payment-expiry/spec.md`.

Today a payment's deadline (`expires_at`, set to `PAYMENT_TTL_MINUTES` after creation) is enforced in several places, all of which converge on the final status `expired`:

```
worker sweep (every 30 s)      expire_overdue_payments()      pending|waiting_for_otp -> expired
GET  /checkout/{id}            status == expired -> 409; else expire_payment_if_needed() -> 410
POST /api/pay/{id}             expired -> 409; expire_payment_if_needed() -> 410
GET  /otp/{id}, POST /otp/*    expire_payment_if_needed() -> 410
finalize_successful_payment    refuses expired; guarded UPDATE requires expires_at > now
```

Expiry only changes the row (status, OTP fields); it never sends a webhook.

## Goals / Non-Goals

**Goals:**
- Make the checkout link the single place where an expired, never-completed payment is brought back.
- Keep every other expiry rule (sweep, pay/OTP 410, finalize guard) as it is, so a revived payment runs the existing happy path untouched.

**Non-Goals:**
- Reopening `paid` or `failed` payments.
- A configuration switch for revival; it is always on.
- Changing `PAYMENT_TTL_MINUTES` or the sweep interval.

## Decisions

### 1. Revive only in `GET /checkout/{payment_id}`
The checkout page is where a customer (re)starts paying, and it issues the CSRF token every later step needs. Reviving there means pay, OTP and finalize see an ordinary `pending` payment with a valid deadline, so none of them change. The OTP page and pay endpoint keep returning `410` for an overdue payment; the customer recovers by opening the checkout link again.

*Alternative considered:* also revive in `POST /api/pay` and `/otp/*`. Rejected: it would bypass the checkout page (and its fresh CSRF token), weaken the finalize guard, and spread the rule across four places.

### 2. Atomic revive operation in the lifecycle module
Add `revive_payment_if_needed(db, payment) -> bool` to `app/services/payments/lifecycle.py`, next to `expire_payment_if_needed`, as one guarded `UPDATE`:

```
UPDATE payments
SET    status = 'pending',
       expires_at = now + PAYMENT_TTL_MINUTES,
       otp_code = NULL, otp_expires_at = NULL,
       otp_attempts = 0, otp_resend_count = 0,
       updated_at = now
WHERE  id = :id
  AND (status = 'expired'
       OR (status IN ('pending','waiting_for_otp') AND expires_at <= now))
```

then refresh the instance. The `WHERE` clause makes it safe against the worker sweep or a concurrent request: a payment that was paid in the meantime is never matched. `otp_email` and `card_mask` are left as-is; the next card submission overwrites them.

*Alternative considered:* set the fields on the ORM object and commit. Rejected: a non-guarded write could resurrect a payment that another request just finalized.

### 3. Checkout route order
```
not found            -> 404
paid / failed        -> 409 PAYMENT_ALREADY_PROCESSED
revive_payment_if_needed (expired, or overdue pending/waiting_for_otp)
render checkout
```
The `"expired"` entry is removed from the already-processed list, and the `expire_payment_if_needed` call in this route is replaced by the revive call.

## Risks / Trade-offs

- [A `GET` now writes] → Link previews or prefetchers can revive a payment just by fetching the URL. Acceptable for a sandbox: the only effect is a fresh deadline on a payment nobody completed.
- [Integrator already gave up on the order] → A service with its own abandonment timeout may receive a `paid` webhook later. Called out in the proposal; nothing was ever sent on expiry, so there is no conflicting webhook.
- [Stale idempotency records] → An `Idempotency-Key` used before expiry still replays its recorded outcome (e.g. a redirect to `/otp/{id}`, which then answers 404 for a `pending` payment). Browsers do not send this header; API clients should use a new key after reopening.
- [`410` from the checkout link disappears] → Expiry testing moves to the pay and OTP endpoints, which still return `410`; the README scenario row and tests are updated.

## Migration Plan

No schema or data migration. Payments already `expired` (for example the 13 in the integrated `payment` database) become payable as soon as their checkout link is opened. Rollback is reverting the commit; revived payments then simply expire again after their new deadline.
