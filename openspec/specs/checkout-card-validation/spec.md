# checkout-card-validation Specification

## Purpose

Defines which card numbers the sandbox checkout accepts, how a non-sandbox card is rejected and shown to the customer, and the guarantee that a rejected attempt leaves all persisted payment state unchanged.

## Requirements

### Requirement: Only the sandbox card is accepted
The payment submission endpoint SHALL accept a typed card number only when, after removing spaces, it is exactly `4444444444444444`. Any other value SHALL be rejected with HTTP 400, error code `INVALID_TEST_CARD`, and a message instructing the customer to use `4444 4444 4444 4444`.

#### Scenario: Sandbox card with spaces is accepted
- **WHEN** a customer submits card number `4444 4444 4444 4444` for a pending payment
- **THEN** the submission proceeds to OTP verification (or completes payment for a verified session) as before

#### Scenario: Other card number is rejected
- **WHEN** a customer submits card number `5555 5555 5555 5555` for a pending payment
- **THEN** the response is HTTP 400 with error `INVALID_TEST_CARD`
- **AND** the message tells the customer to use `4444 4444 4444 4444`

#### Scenario: Near-miss card number is rejected
- **WHEN** a customer submits `4444 4444 4444 444` (15 digits) or `4444-4444-4444-4444`
- **THEN** the response is HTTP 400 with error `INVALID_TEST_CARD`

### Requirement: Saved card must be the sandbox card
When a customer pays with a saved card, the system SHALL accept it only if the saved card corresponds to the sandbox card; otherwise it SHALL reject the submission with the same `INVALID_TEST_CARD` error.

#### Scenario: Saved non-sandbox card is rejected
- **GIVEN** a verified customer whose saved card does not correspond to `4444444444444444`
- **WHEN** the customer submits the payment with that saved card
- **THEN** the response is HTTP 400 with error `INVALID_TEST_CARD`

### Requirement: Rejected card attempt changes no persisted state
A submission rejected with `INVALID_TEST_CARD` SHALL NOT modify any persisted data: the payment's status, error fields, card mask, OTP fields and idempotency key binding remain as before, no saved card is created, and no OTP email or webhook is sent.

#### Scenario: Payment stays pending after a wrong card
- **GIVEN** a payment in status `pending`
- **WHEN** a customer submits a non-sandbox card with "save card" checked
- **THEN** the payment is still `pending` with no error code or error message
- **AND** no saved card record exists for that customer
- **AND** no OTP email or webhook is sent

#### Scenario: Customer can retry with the right card
- **GIVEN** a submission for a payment was rejected with `INVALID_TEST_CARD`
- **WHEN** the customer then submits `4444 4444 4444 4444` for the same payment
- **THEN** the submission proceeds to OTP verification

### Requirement: Rejected attempt does not consume the idempotency key
When a submission carrying an `Idempotency-Key` is rejected with `INVALID_TEST_CARD`, the system SHALL NOT store that outcome against the key, so a later request with the same key is processed afresh.

#### Scenario: Same key retried with the sandbox card
- **GIVEN** a submission with `Idempotency-Key: k1` was rejected with `INVALID_TEST_CARD`
- **WHEN** a new submission with `Idempotency-Key: k1` and card `4444 4444 4444 4444` is sent
- **THEN** it is processed normally and redirects to OTP verification

### Requirement: Checkout warns about a non-sandbox card
The checkout page SHALL show a localized warning next to the card number field telling the customer to use `4444 4444 4444 4444` when the entered card is not the sandbox card, both before submitting and when the server rejects with `INVALID_TEST_CARD`; it SHALL NOT display a raw error response.

#### Scenario: Warning shown before submit
- **WHEN** a customer enters `5555 5555 5555 5555` and presses Pay
- **THEN** the form is not submitted
- **AND** a warning telling them to use `4444 4444 4444 4444` appears next to the card field

#### Scenario: Warning shown after server rejection
- **GIVEN** client-side validation is bypassed or unavailable
- **WHEN** the server rejects the submission with `INVALID_TEST_CARD`
- **THEN** the customer remains on (or returns to) the checkout page and sees the same warning, not a JSON body

#### Scenario: Warning clears when corrected
- **GIVEN** the warning is displayed
- **WHEN** the customer edits the card number or uses "Fill test card"
- **THEN** the warning is hidden
