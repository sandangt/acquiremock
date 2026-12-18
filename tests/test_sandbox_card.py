import pytest
from httpx import AsyncClient
from sqlmodel import select

from app.functional.main_functions import get_payment
from app.models.errors import InvalidTestCardError, PaymentError
from app.models.main_models import Payment, PaymentStatus, SavedCard
from app.security.crypto import create_signed_email_token, hash_sensitive_data

SANDBOX = "4444 4444 4444 4444"


@pytest.fixture
def outbound(monkeypatch):
    calls = {"otp": [], "webhook": []}

    async def fake_dispatch_webhook(payment_id: str, timeout: int = 10) -> bool:
        calls["webhook"].append(payment_id)
        return True

    async def fake_send_otp(to_email: str, otp_code: str):
        calls["otp"].append(to_email)

    async def fake_send_receipt(to_email: str, payment_data: dict):
        return None

    monkeypatch.setattr("app.services.webhook_service.dispatch_webhook", fake_dispatch_webhook)
    monkeypatch.setattr("app.services.smtp_service.send_otp_email", fake_send_otp)
    monkeypatch.setattr("app.services.smtp_service.send_receipt_email", fake_send_receipt)
    return calls


async def _pending_payment(db_session, payment_id: str) -> Payment:
    payment = Payment(
        id=payment_id,
        amount=1500,
        reference=f"ORD-{payment_id}",
        webhook_url="https://example.com/hook",
        redirect_url="https://example.com/done",
        status=PaymentStatus.PENDING.value,
    )
    db_session.add(payment)
    await db_session.commit()
    return payment


async def _csrf(client: AsyncClient, payment_id: str) -> str:
    checkout = await client.get(f"/checkout/{payment_id}")
    assert checkout.status_code == 200
    return checkout.cookies["csrf_token"]


async def _assert_untouched(db_session, payment_id: str):
    db_session.expire_all()
    payment = await get_payment(db_session, payment_id)
    assert payment.status == PaymentStatus.PENDING
    assert payment.error_code is None
    assert payment.error_message is None
    assert payment.card_mask is None
    assert payment.idempotency_key is None
    assert payment.otp_code is None


def test_invalid_test_card_error_contract():
    exc = InvalidTestCardError("pay-1")
    assert isinstance(exc, PaymentError)
    assert exc.code == "INVALID_TEST_CARD"
    assert exc.status_code == 400
    assert "4444 4444 4444 4444" in exc.message
    assert exc.payment_id == "pay-1"


async def test_wrong_card_rejected_without_db_changes(client: AsyncClient, db_session, outbound):
    await _pending_payment(db_session, "pay-wrong-1")
    csrf = await _csrf(client, "pay-wrong-1")

    resp = await client.post(
        "/api/pay/pay-wrong-1",
        data={
            "card_number": "5555 5555 5555 5555",
            "expiry": "12/30",
            "email": "wrong@example.com",
            "save_card": "true",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )

    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "INVALID_TEST_CARD"
    assert "4444 4444 4444 4444" in body["message"]

    await _assert_untouched(db_session, "pay-wrong-1")
    saved = (
        await db_session.execute(select(SavedCard).where(SavedCard.email == "wrong@example.com"))
    ).scalars().first()
    assert saved is None
    assert outbound["otp"] == []
    assert outbound["webhook"] == []


@pytest.mark.parametrize(
    "card_number",
    ["4444 4444 4444 444", "4444-4444-4444-4444", "44444444444444445", ""],
)
async def test_near_miss_cards_rejected(client: AsyncClient, db_session, outbound, card_number):
    await _pending_payment(db_session, "pay-near-1")
    csrf = await _csrf(client, "pay-near-1")

    resp = await client.post(
        "/api/pay/pay-near-1",
        data={
            "card_number": card_number,
            "expiry": "12/30",
            "email": "near@example.com",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )

    assert resp.status_code == 400
    assert resp.json()["error"] == "INVALID_TEST_CARD"
    await _assert_untouched(db_session, "pay-near-1")


async def test_saved_non_sandbox_card_rejected(client: AsyncClient, db_session, outbound):
    await _pending_payment(db_session, "pay-saved-bad")
    saved_card = SavedCard(
        email="saved@example.com",
        card_token="tok-bad",
        card_hash=hash_sensitive_data("5555555555555555"),
        cvv_hash="",
        expiry="12/30",
        card_mask="**** 5555",
        psp_provider="mock",
    )
    db_session.add(saved_card)
    await db_session.commit()

    csrf = await _csrf(client, "pay-saved-bad")
    client.cookies.set("user_session", create_signed_email_token("saved@example.com"))
    resp = await client.post(
        "/api/pay/pay-saved-bad",
        data={
            "saved_card_id": str(saved_card.id),
            "email": "saved@example.com",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )

    assert resp.status_code == 400
    assert resp.json()["error"] == "INVALID_TEST_CARD"
    await _assert_untouched(db_session, "pay-saved-bad")
    assert outbound["webhook"] == []


async def test_retry_with_sandbox_card_after_rejection(client: AsyncClient, db_session, outbound):
    await _pending_payment(db_session, "pay-retry-1")
    csrf = await _csrf(client, "pay-retry-1")
    form = {"expiry": "12/30", "email": "retry@example.com", "csrf_token": csrf}

    bad = await client.post(
        "/api/pay/pay-retry-1",
        data={**form, "card_number": "1234 5678 9012 3456"},
        follow_redirects=False,
    )
    assert bad.status_code == 400

    good = await client.post(
        "/api/pay/pay-retry-1",
        data={**form, "card_number": SANDBOX},
        follow_redirects=False,
    )
    assert good.status_code == 303
    assert good.headers["location"] == "/otp/pay-retry-1"

    db_session.expire_all()
    payment = await get_payment(db_session, "pay-retry-1")
    assert payment.status == PaymentStatus.WAITING_FOR_OTP
    assert outbound["otp"] == ["retry@example.com"]


async def test_rejected_card_releases_idempotency_key(client: AsyncClient, db_session, outbound):
    from app.models.main_models import IdempotencyRecord

    await _pending_payment(db_session, "pay-idem-bad")
    csrf = await _csrf(client, "pay-idem-bad")
    form = {"expiry": "12/30", "email": "idem@example.com", "csrf_token": csrf}

    bad = await client.post(
        "/api/pay/pay-idem-bad",
        data={**form, "card_number": "5555 5555 5555 5555"},
        headers={"Idempotency-Key": "k1"},
        follow_redirects=False,
    )
    assert bad.status_code == 400
    assert bad.json()["error"] == "INVALID_TEST_CARD"

    db_session.expire_all()
    record = (
        await db_session.execute(
            select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == "k1")
        )
    ).scalars().first()
    assert record is None
    await _assert_untouched(db_session, "pay-idem-bad")

    good = await client.post(
        "/api/pay/pay-idem-bad",
        data={**form, "card_number": SANDBOX},
        headers={"Idempotency-Key": "k1"},
        follow_redirects=False,
    )
    assert good.status_code == 303
    assert good.headers["location"] == "/otp/pay-idem-bad"


async def test_browser_form_post_redirects_back_to_checkout(client: AsyncClient, db_session, outbound):
    await _pending_payment(db_session, "pay-html-1")
    csrf = await _csrf(client, "pay-html-1")

    resp = await client.post(
        "/api/pay/pay-html-1",
        data={
            "card_number": "5555 5555 5555 5555",
            "expiry": "12/30",
            "email": "html@example.com",
            "csrf_token": csrf,
        },
        headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/checkout/pay-html-1?card_error=INVALID_TEST_CARD"
    await _assert_untouched(db_session, "pay-html-1")


async def test_api_client_gets_json_error(client: AsyncClient, db_session, outbound):
    await _pending_payment(db_session, "pay-json-1")
    csrf = await _csrf(client, "pay-json-1")

    resp = await client.post(
        "/api/pay/pay-json-1",
        data={
            "card_number": "5555 5555 5555 5555",
            "expiry": "12/30",
            "email": "json@example.com",
            "csrf_token": csrf,
        },
        headers={"Accept": "application/json"},
        follow_redirects=False,
    )

    assert resp.status_code == 400
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json() == {
        "error": "INVALID_TEST_CARD",
        "message": InvalidTestCardError().message,
        "payment_id": "pay-json-1",
    }


async def test_checkout_shows_warning_after_rejection(client: AsyncClient, db_session):
    await _pending_payment(db_session, "pay-page-1")

    plain = await client.get("/checkout/pay-page-1")
    assert 'id="cardError" class="inline-alert"' in plain.text

    flagged = await client.get("/checkout/pay-page-1?card_error=INVALID_TEST_CARD")
    assert flagged.status_code == 200
    assert 'id="cardError" class="inline-alert visible"' in flagged.text
    assert "4444 4444 4444 4444" in flagged.text
