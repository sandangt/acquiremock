# Proposal

## Why

A customer who types any card other than the sandbox card `4444 4444 4444 4444` on the checkout page currently gets a raw JSON `402 INSUFFICIENT_FUNDS` page, and the payment is permanently marked `failed`. A typo should not burn the payment: the customer should be told to use the sandbox card and be able to try again, with nothing changed in the database.

## What Changes

- Any card number that is not exactly `4444444444444444` (spaces ignored) is rejected before any database write, with a new `400 INVALID_TEST_CARD` error whose message tells the customer to use `4444 4444 4444 4444`.
- A saved card whose stored hash does not match the sandbox card is rejected the same way.
- A rejected attempt leaves the payment untouched: status stays as it was (`pending`), no `error_code`/`error_message`, no `idempotency_key` bound, no saved card created, no OTP issued, no webhook.
- The idempotency key claimed for a rejected attempt is released, so a corrected retry with the same key is processed normally.
- The checkout page validates the card number before submitting and shows the warning inline next to the card field; if the server still returns `INVALID_TEST_CARD` (e.g. JS disabled or bypassed), the customer sees the warning on the checkout page instead of raw JSON. Warning text is localized in all checkout languages.
- **BREAKING**: The card-decline scenario is removed. `5555 5555 5555 5555` (and every other non-sandbox card) no longer produces `402 INSUFFICIENT_FUNDS` or a `failed` payment. Merchants can no longer trigger a declined payment from checkout. Docs, homepage and testing page copy are updated accordingly.

## Capabilities

### New Capabilities
- `checkout-card-validation`: Which card numbers the sandbox checkout accepts, how a non-sandbox card is rejected (API error and checkout warning), and the guarantee that a rejected attempt changes no persisted state.

### Modified Capabilities
<!-- None: the project has no existing specs. -->

## Impact

- **Backend**: `app/services/payments/processing.py` (card check moved before any mutation; `FAILED` branch removed), `app/models/errors.py` (new `InvalidTestCardError`), `app/api/routes/payments.py` (release idempotency key on the new error), `app/services/payments/idempotency.py` (replay mapping for `INSUFFICIENT_FUNDS` no longer reachable from checkout).
- **Checkout UI**: `templates/pages/checkout.html` (pre-submit validation, inline warning, server-error display), `app/static/js/i18n.js` (warning strings).
- **API contract**: `POST /api/pay/{payment_id}` returns `400 INVALID_TEST_CARD` instead of `402 INSUFFICIENT_FUNDS` for non-sandbox cards.
- **Docs/copy**: `README.md`, `docs/getting-started.md`, `frontend/src/pages/HomePage.tsx`, `frontend/src/pages/TestingPage.tsx`, `frontend/src/features/homepage/LifecycleStage.tsx`.
- **Tests**: `tests/test_payment_flow.py` and `tests/test_idempotency.py` cases built on the 5555 decline are rewritten.
