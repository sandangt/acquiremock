from datetime import timedelta

import pytest

import app.core.config as config
from app.core.time import utcnow
from app.functional.main_functions import get_payment
from app.models.main_models import Payment, PaymentStatus
from app.services.payments.lifecycle import revive_payment_if_needed


async def _payment(db_session, payment_id: str, status: str, expires_delta: timedelta, **extra) -> Payment:
    payment = Payment(
        id=payment_id,
        amount=1200,
        reference=f"ORD-{payment_id}",
        webhook_url="https://example.com/hook",
        redirect_url="https://example.com/done",
        status=status,
        expires_at=utcnow() + expires_delta,
        **extra,
    )
    db_session.add(payment)
    await db_session.commit()
    return payment


def _assert_fresh_deadline(payment: Payment, before):
    expected = before + timedelta(minutes=config.PAYMENT_TTL_MINUTES)
    assert abs((payment.expires_at - expected).total_seconds()) < 5


async def test_revive_expired_payment(db_session):
    payment = await _payment(db_session, "rv-expired", PaymentStatus.EXPIRED.value, timedelta(minutes=-30))
    before = utcnow()

    assert await revive_payment_if_needed(db_session, payment) is True

    db_session.expire_all()
    stored = await get_payment(db_session, "rv-expired")
    assert stored.status == PaymentStatus.PENDING
    _assert_fresh_deadline(stored, before)


async def test_revive_overdue_waiting_for_otp_clears_otp(db_session):
    payment = await _payment(
        db_session,
        "rv-otp",
        PaymentStatus.WAITING_FOR_OTP.value,
        timedelta(minutes=-1),
        otp_code="hashed-otp",
        otp_expires_at=utcnow() - timedelta(minutes=1),
        otp_attempts=3,
        otp_resend_count=2,
        otp_email="otp@example.com",
    )
    before = utcnow()

    assert await revive_payment_if_needed(db_session, payment) is True

    db_session.expire_all()
    stored = await get_payment(db_session, "rv-otp")
    assert stored.status == PaymentStatus.PENDING
    assert stored.otp_code is None
    assert stored.otp_expires_at is None
    assert stored.otp_attempts == 0
    assert stored.otp_resend_count == 0
    _assert_fresh_deadline(stored, before)


@pytest.mark.parametrize(
    ("status", "delta"),
    [
        (PaymentStatus.PAID.value, timedelta(minutes=-30)),
        (PaymentStatus.FAILED.value, timedelta(minutes=-30)),
        (PaymentStatus.PENDING.value, timedelta(minutes=10)),
    ],
)
async def test_revive_leaves_other_payments_untouched(db_session, status, delta):
    payment = await _payment(db_session, "rv-noop", status, delta)
    original_expires_at = payment.expires_at

    assert await revive_payment_if_needed(db_session, payment) is False

    db_session.expire_all()
    stored = await get_payment(db_session, "rv-noop")
    assert stored.status == status
    assert stored.expires_at == original_expires_at


@pytest.fixture
def no_outbound(monkeypatch):
    async def fake_dispatch_webhook(payment_id: str, timeout: int = 10) -> bool:
        return True

    async def fake_send(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.webhook_service.dispatch_webhook", fake_dispatch_webhook)
    monkeypatch.setattr("app.services.smtp_service.send_otp_email", fake_send)
    monkeypatch.setattr("app.services.smtp_service.send_receipt_email", fake_send)
    monkeypatch.setattr("app.api.routes.pages.send_otp_email", fake_send)


@pytest.mark.parametrize(
    "status",
    [PaymentStatus.EXPIRED.value, PaymentStatus.PENDING.value],
)
async def test_checkout_revives_expired_or_overdue_payment(client, db_session, status):
    await _payment(db_session, "rv-route", status, timedelta(minutes=-20))
    before = utcnow()

    resp = await client.get("/checkout/rv-route")

    assert resp.status_code == 200
    assert "csrf_token" in resp.cookies
    db_session.expire_all()
    stored = await get_payment(db_session, "rv-route")
    assert stored.status == PaymentStatus.PENDING
    _assert_fresh_deadline(stored, before)


async def test_checkout_does_not_reopen_paid_payment(client, db_session):
    payment = await _payment(db_session, "rv-paid", PaymentStatus.PAID.value, timedelta(minutes=-20))
    original_expires_at = payment.expires_at

    resp = await client.get("/checkout/rv-paid")

    assert resp.status_code == 409
    assert resp.json()["error"] == "PAYMENT_ALREADY_PROCESSED"
    db_session.expire_all()
    stored = await get_payment(db_session, "rv-paid")
    assert stored.status == PaymentStatus.PAID
    assert stored.expires_at == original_expires_at


async def _pay_with_otp(client, db_session, payment_id: str):
    checkout = await client.get(f"/checkout/{payment_id}")
    assert checkout.status_code == 200
    pay = await client.post(
        f"/api/pay/{payment_id}",
        data={
            "card_number": "4444 4444 4444 4444",
            "expiry": "12/30",
            "email": "revive@example.com",
            "csrf_token": checkout.cookies["csrf_token"],
        },
        follow_redirects=False,
    )
    assert pay.status_code == 303
    assert pay.headers["location"] == f"/otp/{payment_id}"

    otp_page = await client.get(f"/otp/{payment_id}")
    assert otp_page.status_code == 200
    db_session.expire_all()
    otp_code = (await get_payment(db_session, payment_id)).otp_code
    verify = await client.post(
        f"/otp/verify/{payment_id}",
        data={"otp_code": otp_code, "csrf_token": otp_page.cookies["csrf_token"]},
        follow_redirects=False,
    )
    assert verify.status_code == 303
    assert verify.headers["location"] == f"/success/{payment_id}"


async def test_revived_payment_completes_happy_path(client, db_session, no_outbound):
    await _payment(db_session, "rv-happy", PaymentStatus.EXPIRED.value, timedelta(minutes=-60))

    await _pay_with_otp(client, db_session, "rv-happy")

    db_session.expire_all()
    stored = await get_payment(db_session, "rv-happy")
    assert stored.status == PaymentStatus.PAID
    assert stored.webhook_status == "pending"


async def test_revived_payment_expires_again_and_can_be_revived_again(client, db_session):
    from app.services.payments.lifecycle import expire_overdue_payments

    await _payment(db_session, "rv-again", PaymentStatus.EXPIRED.value, timedelta(minutes=-60))
    assert (await client.get("/checkout/rv-again")).status_code == 200

    # Let the fresh deadline pass, then run the background sweep.
    db_session.expire_all()
    stored = await get_payment(db_session, "rv-again")
    stored.expires_at = utcnow() - timedelta(seconds=1)
    db_session.add(stored)
    await db_session.commit()
    assert await expire_overdue_payments(db_session) == 1

    db_session.expire_all()
    assert (await get_payment(db_session, "rv-again")).status == PaymentStatus.EXPIRED

    before = utcnow()
    assert (await client.get("/checkout/rv-again")).status_code == 200
    db_session.expire_all()
    revived = await get_payment(db_session, "rv-again")
    assert revived.status == PaymentStatus.PENDING
    _assert_fresh_deadline(revived, before)
