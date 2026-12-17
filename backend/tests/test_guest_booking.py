import json
import uuid

from fastapi.testclient import TestClient

from app.config import settings
from tests.conftest import auth
from tests.test_phase1 import _bus, _cities, _flight
from tests.test_phase2 import _publish


def _guest(token: str) -> dict[str, str]:
    return {"X-Guest-Token": token}


def test_guest_can_browse_published_trips_without_auth(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    draft = client.post("/api/schedules", json=_flight(origin, destination), headers=auth(admin_token))
    assert draft.status_code == 201
    published = _publish(client, admin_token, _flight(origin, destination))

    cities = client.get("/api/cities")
    assert cities.status_code == 200
    assert any(city["code"] == "NYC" for city in cities.json())

    catalog = client.get("/api/schedules/published")
    assert catalog.status_code == 200
    ids = {item["id"] for item in catalog.json()}
    assert published["id"] in ids
    assert draft.json()["id"] not in ids

    assert client.get(f"/api/schedules/{draft.json()['id']}").status_code == 404
    assert client.get(f"/api/schedules/{draft.json()['id']}/seats").status_code == 404

    detail = client.get(f"/api/schedules/{published['id']}")
    assert detail.status_code == 200
    seat_map = client.get(f"/api/schedules/{published['id']}/seats")
    assert seat_map.status_code == 200
    assert seat_map.json()["your_hold"] is None


def test_guest_hold_checkout_ticket_and_refund_flow(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    guest_a = f"gst_{uuid.uuid4().hex}"
    guest_b = f"gst_{uuid.uuid4().hex}"

    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=_guest(guest_a),
    )
    assert held.status_code == 201, held.text
    hold = held.json()
    assert hold["guest_token"] == guest_a
    assert held.headers["X-Guest-Token"] == guest_a

    # Guest A sees seat as "yours", Guest B sees it as "held"
    map_a = client.get(f"/api/schedules/{schedule['id']}/seats", headers=_guest(guest_a)).json()
    assert next(r for r in map_a["seats"] if r["id"] == seat["id"])["state"] == "yours"
    assert map_a["your_hold"]["booking_code"] == hold["booking_code"]

    map_b = client.get(f"/api/schedules/{schedule['id']}/seats", headers=_guest(guest_b)).json()
    assert next(r for r in map_b["seats"] if r["id"] == seat["id"])["state"] == "held"
    assert map_b["your_hold"] is None

    # Guest B cannot steal, release, or pay for Guest A's hold
    assert client.delete(f"/api/holds/{hold['id']}", headers=_guest(guest_b)).status_code == 404
    assert client.post("/api/payments", json={"booking_id": hold["id"]}, headers=_guest(guest_b)).status_code == 404
    assert client.post("/api/payments", json={"booking_id": hold["id"]}).status_code == 404

    # Guest A can release and re-hold
    released = client.delete(f"/api/holds/{hold['id']}", headers=_guest(guest_a))
    assert released.status_code == 200
    assert released.json()["status"] == "cancelled"

    held_again = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=_guest(guest_a),
    )
    assert held_again.status_code == 201
    hold = held_again.json()

    # Guest A checks out with optional passenger name and email
    checkout = client.post(
        "/api/payments",
        json={
            "booking_id": hold["id"],
            "guest_name": "Maya Guest",
            "guest_email": "maya@example.com",
        },
        headers=_guest(guest_a),
    )
    assert checkout.status_code == 201, checkout.text
    ref = checkout.json()["provider_ref"]

    # Guest B cannot demo-pay Guest A's payment
    assert client.post(f"/api/payments/{ref}/demo", headers=_guest(guest_b)).status_code == 404

    paid = client.post(f"/api/payments/{ref}/demo", headers=_guest(guest_a))
    assert paid.status_code == 200, paid.text
    ticket = paid.json()["ticket"]
    assert ticket["booking_code"] == hold["booking_code"]
    assert ticket["guest_name"] == "Maya Guest"
    assert ticket["guest_email"] == "maya@example.com"
    assert ticket["qr_token"]

    # Guest A lists and retrieves their ticket; Guest B does not see it
    assert len(client.get("/api/tickets", headers=_guest(guest_a)).json()) == 1
    assert client.get("/api/tickets", headers=_guest(guest_b)).json() == []
    assert client.get("/api/tickets").json() == []
    assert client.get(f"/api/tickets/{ticket['booking_code']}", headers=_guest(guest_a)).status_code == 200
    assert client.get(f"/api/tickets/{ticket['booking_code']}", headers=_guest(guest_b)).status_code == 404

    # Lookup requires matching email when guest_email was provided
    assert client.get("/api/tickets/lookup", params={"booking_code": ticket["booking_code"]}).status_code == 404
    assert (
        client.get(
            "/api/tickets/lookup",
            params={"booking_code": ticket["booking_code"], "email": "wrong@example.com"},
        ).status_code
        == 404
    )
    found = client.get(
        "/api/tickets/lookup",
        params={"booking_code": ticket["booking_code"], "email": "MAYA@EXAMPLE.COM"},
    )
    assert found.status_code == 200
    assert found.json()["booking_code"] == ticket["booking_code"]

    # QR verifies publicly
    assert client.get("/api/tickets/verify", params={"token": ticket["qr_token"]}).status_code == 200

    # Guest A requests refund; Admin sees guest info and processes refund
    cancel_req = client.post(f"/api/tickets/{ticket['booking_code']}/cancel", headers=_guest(guest_a))
    assert cancel_req.status_code == 200
    assert cancel_req.json()["refund_status"] == "requested"

    admin_rows = client.get("/api/admin/bookings", headers=auth(admin_token)).json()
    row = next(r for r in admin_rows if r["booking_code"] == ticket["booking_code"])
    assert row["customer_name"] == "Maya Guest"
    assert row["customer_email"] == "maya@example.com"
    assert row["refund_status"] == "requested"

    refunded = client.post(
        f"/api/admin/bookings/{ticket['booking_code']}/refund",
        json={"amount": "4500.00"},
        headers=auth(admin_token),
    )
    assert refunded.status_code == 200
    assert refunded.json()["booking_status"] == "refunded"


def test_guest_stripe_checkout_and_return_without_auth(client: TestClient, db, admin_token: str, monkeypatch):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_guest")
    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.create",
        lambda **kwargs: {"id": "cs_guest_1", "url": "https://checkout.stripe.com/c/pay/cs_guest_1", "expires_at": kwargs["expires_at"]},
    )

    held = client.post("/api/holds", json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]})
    assert held.status_code == 201, held.text
    guest_token = held.json()["guest_token"]
    assert guest_token

    checkout = client.post(
        "/api/payments",
        json={"booking_id": held.json()["id"]},
        headers=_guest(guest_token),
    )
    assert checkout.status_code == 201, checkout.text
    ref = checkout.json()["provider_ref"]

    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.retrieve",
        lambda session_id: {
            "id": session_id,
            "payment_status": "paid",
            "amount_total": 450000,
            "currency": "usd",
            "payment_intent": "pi_guest_1",
            "metadata": {"provider_ref": ref},
        },
    )
    status = client.get(f"/api/payments/{ref}", headers=_guest(guest_token))
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "succeeded"
    assert status.json()["booking_status"] == "confirmed"

    # Anonymous lookup works by booking_code when no email was given
    found = client.get("/api/tickets/lookup", params={"booking_code": held.json()["booking_code"]})
    assert found.status_code == 200
    assert found.json()["booking_code"] == held.json()["booking_code"]


def test_single_guest_checkout_api_demo_and_bus(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    bus = _publish(client, admin_token, _bus(origin, destination))
    seater = next(s for s in bus["seats"] if s["seat_class"] == "seater")

    res = client.post(
        "/api/guest/checkout",
        json={
            "schedule_id": bus["id"],
            "seat_ids": [seater["id"]],
            "boarding_point": "City Center",
            "drop_point": "Station Road",
            "guest_name": "Alex OneCall",
            "guest_email": "alex@example.com",
            "confirm_demo": True,
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "succeeded"
    assert body["amount"] == "900.00"
    assert body["guest_token"]
    assert res.headers["X-Guest-Token"] == body["guest_token"]
    assert body["ticket"]["booking_code"] == body["booking_code"]
    assert body["ticket"]["guest_name"] == "Alex OneCall"
    assert body["ticket"]["guest_email"] == "alex@example.com"
    assert body["ticket"]["qr_token"]

    tickets = client.get("/api/tickets", headers=_guest(body["guest_token"]))
    assert tickets.status_code == 200
    assert [t["booking_code"] for t in tickets.json()] == [body["booking_code"]]


def test_single_guest_checkout_api_card_and_failure_cleanup(client: TestClient, db, admin_token: str, monkeypatch):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    # Invalid card number fails and leaves the seat available (no orphaned hold)
    bad = client.post(
        "/api/guest/checkout",
        json={
            "schedule_id": schedule["id"],
            "seat_ids": [seat["id"]],
            "card": {"card_number": "4111111111111112", "exp_month": 12, "exp_year": 2029, "cvc": "123"},
        },
    )
    assert bad.status_code == 400
    seat_map = client.get(f"/api/schedules/{schedule['id']}/seats").json()
    assert next(r for r in seat_map["seats"] if r["id"] == seat["id"])["state"] == "available"

    # Valid card with Stripe PaymentIntent mocked confirms in a single call without creating a Checkout Session
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_single")
    monkeypatch.setattr(
        "app.services.payments.stripe.PaymentIntent.create",
        lambda **kwargs: {"id": "pi_single_1", "status": "succeeded"},
    )
    ok = client.post(
        "/api/guest/checkout",
        json={
            "schedule_id": schedule["id"],
            "seat_ids": [seat["id"]],
            "guest_name": "Card Guest",
            "card": {"card_number": "4242424242424242", "exp_month": 12, "exp_year": 2029, "cvc": "424"},
        },
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["status"] == "succeeded"
    assert ok.json()["checkout_url"] is None
    assert ok.json()["ticket"]["booking_code"] == ok.json()["booking_code"]


def test_single_guest_checkout_api_stripe_redirect_mode(client: TestClient, db, admin_token: str, monkeypatch):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = next(s for s in schedule["seats"] if s["seat_class"] == "economy")

    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_redirect")
    monkeypatch.setattr(
        "app.services.payments.stripe.checkout.Session.create",
        lambda **kwargs: {"id": "cs_single_1", "url": "https://checkout.stripe.com/c/pay/cs_single_1", "expires_at": kwargs["expires_at"]},
    )
    res = client.post(
        "/api/guest/checkout",
        json={
            "schedule_id": schedule["id"],
            "seat_ids": [seat["id"]],
            "guest_email": "redirect@example.com",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "pending"
    assert body["checkout_url"] == "https://checkout.stripe.com/c/pay/cs_single_1"
    assert body["ticket"] is None
    assert body["guest_token"]
