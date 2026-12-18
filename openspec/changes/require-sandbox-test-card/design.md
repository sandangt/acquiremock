# Design

## Context

See proposal.md - Why. Requirements are in `specs/checkout-card-validation/spec.md`.

Current shape of `POST /api/pay/{payment_id}` (`app/api/routes/payments.py`):

```
CSRF check -> claim idempotency key (writes in_progress row)
  -> process_payment_submission (app/services/payments/processing.py)
       not found / already processed / expired checks
       payment.idempotency_key = claimed_key        <- mutation before card check
       saved card lookup or typed-card compare
         typed 4444 + save_card -> SavedCard insert + commit
       valid   -> OTP or finalize
       invalid -> status=FAILED, error_code=INSUFFICIENT_FUNDS, commit, raise 402
  -> on 402: complete_idempotency_key (outcome stored)
```

The checkout form (`templates/pages/checkout.html`) is a native HTML POST with no submit handler, so any error response is rendered by the browser as raw JSON. API clients (tests, merchant integrations, `scripts/manual_payment_test.py`) post the same form fields and read the JSON error body.

## Goals / Non-Goals

**Goals:**
- Reject non-sandbox cards before any mutation of the payment or any insert.
- Give browser users a readable warning on the checkout page, with and without JavaScript.
- Keep the JSON error contract for API clients.

**Non-Goals:**
- Luhn, expiry or CVV validation (unchanged).
- Adding a different way to simulate a declined payment.
- Deleting `InsufficientFundsError` or its idempotency replay mapping; they stay so that outcomes already stored under existing idempotency keys still replay correctly.

## Decisions

### 1. Validate the card as a pure step before any mutation
Move the card decision to right after the not-found / already-processed / expired checks and **before** `payment.idempotency_key = claimed_key`, the `SavedCard` insert, and any status change. The saved-card branch only performs a read (`select SavedCard`) before deciding. If the card is not the sandbox card, raise a new `InvalidTestCardError` (`code="INVALID_TEST_CARD"`, `status_code=400`, message `"Use the sandbox card 4444 4444 4444 4444"`) in `app/models/errors.py`. The old `FAILED` / `INSUFFICIENT_FUNDS` branch is deleted.

The expiry check stays ahead of the card check: expiring an overdue payment is a time-driven transition unrelated to the card entered.

*Alternative considered:* keep the existing flow and roll back on failure. Rejected: the saved-card insert commits mid-flow, so a rollback cannot undo it, and ordering makes the "no writes" guarantee obvious.

### 2. Release, don't complete, the idempotency key
In the route, `InvalidTestCardError` falls into the release path (like other non-terminal errors) rather than the `complete_idempotency_key` path used for `PaymentExpiredError`. `release_idempotency_key` already rolls back the session and deletes the `in_progress` row, so the key row disappears and a corrected retry with the same key is processed afresh.

*Alternative considered:* store the 400 against the key. Rejected: the spec requires a corrected retry with the same key to succeed.

### 3. Browser vs API response: content negotiation in the route
On `InvalidTestCardError`:
- If the request's `Accept` header includes `text/html` (a browser form POST), respond `303` to `/checkout/{payment_id}?card_error=INVALID_TEST_CARD`.
- Otherwise, let the existing `PaymentError` handler return the JSON body `{"error": "INVALID_TEST_CARD", "message": ..., "payment_id": ...}` with status 400.

The checkout GET already issues a fresh CSRF cookie and token, so the redirected page can be submitted again. The template reads `card_error` from the query string and shows the warning on load.

*Alternative considered:* convert the form to a `fetch` submit and render the JSON error. Rejected as the only mechanism because it fails with JS disabled, which the spec covers; the client-side check below handles the JS case without a round trip anyway.

### 4. Client-side pre-submit check
Add a `submit` listener on `#paymentForm`: when `#savedCardId` is empty and the card digits are not exactly `4444444444444444`, call `preventDefault()` and show an inline warning element under the card field. Hide the warning on `input` in the card field, in `fillSandboxCard()`, and when a saved card is chosen. Saved-card submissions skip the client check (the masked value cannot be verified client-side) and rely on the server path.

Warning text uses a new i18n key (e.g. `card_invalid_warning`) added to every language block in `app/static/js/i18n.js`, applied through the existing `data-i18n` mechanism. The element reuses the existing inline-error styling used by `showInlineError`.

## Risks / Trade-offs

- [Merchants relying on the 5555 decline lose that path] → Called out as **BREAKING** in the proposal; docs and in-app copy updated in the same change.
- [`Accept` sniffing misclassifies a client] → Only `text/html` triggers the redirect; httpx/curl/fetch defaults (`*/*` or `application/json`) keep the JSON response. Tests cover both.
- [Rate limit `5/minute` on `/api/pay` counts wrong-card attempts] → Acceptable; the client-side check prevents most wrong submissions from reaching the server.
- [Old idempotency records with `INSUFFICIENT_FUNDS` still replay as 402] → Intentional for consistency of already-issued keys; no new ones are created.

## Migration Plan

No schema or data migration. Payments already marked `failed` by the old behavior stay `failed`. Deploy as a normal code release; rollback is reverting the commit.
