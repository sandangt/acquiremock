# payment-expiry Specification

## Purpose

Defines how a payment's deadline is enforced and how opening its checkout link revives an expired payment that was never completed, so the customer can pay through the normal flow.

## Requirements

### Requirement: Opening the checkout link revives an expired payment
When `GET /checkout/{payment_id}` is requested for a payment whose status is `expired`, the system SHALL set its status to `pending`, set its deadline to `PAYMENT_TTL_MINUTES` from now, invalidate any outstanding OTP, and return the normal checkout page.

#### Scenario: Expired payment link shows checkout
- **GIVEN** a payment with status `expired`
- **WHEN** the customer opens `/checkout/{payment_id}`
- **THEN** the response is HTTP 200 with the checkout page
- **AND** the payment's status is `pending`
- **AND** its deadline is `PAYMENT_TTL_MINUTES` after the request time

#### Scenario: Revived payment completes the happy path
- **GIVEN** an expired payment that was revived by opening its checkout link
- **WHEN** the customer submits `4444 4444 4444 4444` and then the correct OTP
- **THEN** the payment becomes `paid`
- **AND** the merchant webhook is scheduled as for any paid payment

### Requirement: Overdue unfinished payment is revived, not expired, by the checkout link
When `GET /checkout/{payment_id}` is requested for a payment in `pending` or `waiting_for_otp` whose deadline has passed, the system SHALL revive it as for an expired payment instead of expiring it.

#### Scenario: Overdue pending payment
- **GIVEN** a payment with status `pending` and a deadline in the past
- **WHEN** the customer opens `/checkout/{payment_id}`
- **THEN** the response is HTTP 200 with the checkout page and the payment is `pending` with a fresh deadline

#### Scenario: Overdue payment waiting for OTP
- **GIVEN** a payment with status `waiting_for_otp`, an issued OTP, and a deadline in the past
- **WHEN** the customer opens `/checkout/{payment_id}`
- **THEN** the payment is `pending` with a fresh deadline
- **AND** the previously issued OTP can no longer be used

### Requirement: Completed payments are not reopened
`GET /checkout/{payment_id}` SHALL NOT change a payment whose status is `paid` or `failed`; it SHALL respond with HTTP 409 and error `PAYMENT_ALREADY_PROCESSED`.

#### Scenario: Paid payment link
- **GIVEN** a payment with status `paid` whose deadline has passed
- **WHEN** the customer opens `/checkout/{payment_id}`
- **THEN** the response is HTTP 409 with error `PAYMENT_ALREADY_PROCESSED`
- **AND** the payment is unchanged

### Requirement: Payments still expire when the deadline passes
The system SHALL keep expiring `pending` and `waiting_for_otp` payments whose deadline has passed, and the payment submission and OTP endpoints SHALL respond with HTTP 410 and error `PAYMENT_EXPIRED` for such payments.

#### Scenario: Background expiry
- **GIVEN** a `pending` payment whose deadline has passed
- **WHEN** the background expiry sweep runs
- **THEN** the payment's status is `expired`

#### Scenario: OTP page for an overdue payment
- **GIVEN** a `waiting_for_otp` payment whose deadline has passed
- **WHEN** the customer opens `/otp/{payment_id}`
- **THEN** the response is HTTP 410 with error `PAYMENT_EXPIRED`

#### Scenario: Revived payment expires again
- **GIVEN** a revived payment that is not completed within its new deadline
- **WHEN** the deadline passes
- **THEN** the payment becomes `expired` again and can be revived again by opening its checkout link
