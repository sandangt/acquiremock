# Tasks

Run Python tests with `.direnv/python-3.13/bin/python -m pytest`.

## 1. Revive operation

- [x] 1.1 Add `revive_payment_if_needed(db, payment) -> bool` to `app/services/payments/lifecycle.py` as a single guarded `UPDATE` (status `pending`, `expires_at = now + PAYMENT_TTL_MINUTES`, OTP code/expiry/attempts/resends cleared) matching only `expired` payments or `pending`/`waiting_for_otp` payments past their deadline, then refresh the instance; verify with unit tests that it revives an `expired` row and an overdue `waiting_for_otp` row (OTP cleared, deadline about `PAYMENT_TTL_MINUTES` ahead) and returns `False` without changes for `paid`, `failed`, and in-time `pending` rows

## 2. Checkout route

- [x] 2.1 In `app/api/routes/checkout.py`, drop `expired` from the already-processed list and replace the `expire_payment_if_needed` call with `revive_payment_if_needed`; verify with tests that `GET /checkout/{id}` returns 200 for an `expired` payment and for an overdue `pending` payment (both now `pending` with a fresh deadline), and 409 `PAYMENT_ALREADY_PROCESSED` for an overdue `paid` payment with the row unchanged
- [x] 2.2 Add an end-to-end test: an `expired` payment is revived by opening its checkout link, then `4444 4444 4444 4444` and the correct OTP make it `paid` with `webhook_status` `pending`; verify it passes
- [x] 2.3 Rewrite the checkout part of `tests/test_payment_flow.py::test_expired_payment_rejected_across_endpoints` to expect revival (200), keeping its `/otp/{id}` 410 assertion for an overdue `waiting_for_otp` payment; verify the file passes
- [x] 2.4 Add a test that a revived payment whose new deadline passes is expired by `expire_overdue_payments` and is revived again by a second checkout open; verify it passes

## 3. Documentation and in-app copy

- [x] 3.1 Update `docs/api-reference.md` (Hosted Checkout Page) to say opening the link revives an expired payment with a fresh `PAYMENT_TTL_MINUTES` deadline while paid/failed payments return 409, and `README.md` (scenario testing row) so `410 PAYMENT_EXPIRED` is attributed to the pay and OTP endpoints; verify by reading the changed lines
- [x] 3.2 Update `frontend/src/features/homepage/LifecycleStage.tsx` ("Expires automatically after 15 minutes if unpaid") to mention that reopening the checkout link revives it; verify the frontend tests pass (`npx vitest run` in `frontend/`)

## 4. Integration check

- [x] 4.1 Run the full Python test suite and verify it passes
- [x] 4.2 Against a running instance, open the checkout link of an expired payment and complete card + OTP; verify the payment ends `paid` and the merchant webhook is delivered
