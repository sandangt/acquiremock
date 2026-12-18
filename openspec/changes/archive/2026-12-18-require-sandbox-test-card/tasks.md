# Tasks

Run Python tests with `.direnv/python-3.13/bin/python -m pytest`.

## 1. Server-side rejection without database writes

- [x] 1.1 Add `InvalidTestCardError` (`INVALID_TEST_CARD`, HTTP 400, message telling the customer to use `4444 4444 4444 4444`) to `app/models/errors.py`; verify by importing it and checking `code`, `status_code` and `message` in a unit test
- [x] 1.2 In `app/services/payments/processing.py`, move the typed-card and saved-card checks before `payment.idempotency_key = claimed_key` and before any `SavedCard` insert, raise `InvalidTestCardError` for any non-sandbox card, and delete the `FAILED` / `INSUFFICIENT_FUNDS` branch; verify with a test that posts `5555 5555 5555 5555` with `save_card=true` and asserts HTTP 400 `INVALID_TEST_CARD`, payment still `pending` with null `error_code`/`error_message`/`card_mask`/`idempotency_key`, no `SavedCard` row, and no OTP email queued
- [x] 1.3 Add tests for near-miss input (15 digits, `4444-4444-4444-4444`) returning 400 `INVALID_TEST_CARD`, and for a saved card whose hash is not the sandbox card returning 400 with no DB change; verify the new tests pass
- [x] 1.4 Add a test that a wrong-card submission followed by `4444 4444 4444 4444` on the same payment redirects 303 to `/otp/{id}`; verify it passes
- [x] 1.5 Rewrite `tests/test_payment_flow.py` (the `pay-fail-1` case) to expect 400 `INVALID_TEST_CARD` with status `PENDING`; verify the file passes

## 2. Idempotency key handling

- [x] 2.1 In `app/api/routes/payments.py`, route `InvalidTestCardError` to `release_idempotency_key` instead of `complete_idempotency_key`; verify with a test that a rejected request with `Idempotency-Key: k1` leaves no `IdempotencyRecord` for `k1` and a second request with `k1` and the sandbox card redirects to `/otp/{id}`
- [x] 2.2 Rewrite the 5555 part of `tests/test_idempotency.py` (`idem-fail-1`) to the new behavior (400 on both calls, second call not a replay of a stored outcome); keep the `PAYMENT_EXPIRED` replay assertions unchanged; verify `tests/test_idempotency.py` passes

## 3. Browser response for rejected cards

- [x] 3.1 In `app/api/routes/payments.py`, when `InvalidTestCardError` is raised and the request `Accept` header contains `text/html`, return 303 to `/checkout/{payment_id}?card_error=INVALID_TEST_CARD`; otherwise keep the JSON 400; verify with two tests (one with `Accept: text/html` asserting the redirect location, one without asserting the JSON body)
- [x] 3.2 Add the `card_invalid_warning` string to every language block in `app/static/js/i18n.js`; verify each language object contains the key (e.g. `grep -c card_invalid_warning app/static/js/i18n.js` equals the number of languages)
- [x] 3.3 In `templates/pages/checkout.html`, add a hidden inline warning element under the card field using `data-i18n="card_invalid_warning"` and the existing inline-error styling, and show it on page load when the URL has `card_error=INVALID_TEST_CARD`; verify by loading `/checkout/{id}?card_error=INVALID_TEST_CARD` and seeing the warning
- [x] 3.4 Add a `submit` listener on `#paymentForm` that, when `#savedCardId` is empty and the card digits are not exactly `4444444444444444`, prevents submission and shows the warning; hide it on card input, in `fillSandboxCard()` and in `fillCard()`; verify manually in the browser: `5555 5555 5555 5555` shows the warning with no network request, editing hides it, the sandbox card submits

## 4. Documentation and in-app copy

- [x] 4.1 Update `README.md` (scenario testing row) and `docs/getting-started.md` (test-card table) to say non-sandbox cards return `400 INVALID_TEST_CARD` and leave the payment `pending`, and remove the 5555 decline; verify `grep -rn "5555\|INSUFFICIENT_FUNDS" README.md docs/` returns nothing
- [x] 4.2 Update `frontend/src/pages/HomePage.tsx`, `frontend/src/pages/TestingPage.tsx` and `frontend/src/features/homepage/LifecycleStage.tsx` copy to match; verify `grep -rn "INSUFFICIENT_FUNDS\|402" frontend/src` returns nothing and the frontend tests pass (`npm test` in `frontend/`)

## 5. Integration check

- [x] 5.1 Run the full Python test suite and verify it passes
- [x] 5.2 Run the app, open a checkout page, submit a wrong card with JS enabled and then with JS disabled; verify both show the warning, and the payment is still `pending` in the console at `/app/payments`
