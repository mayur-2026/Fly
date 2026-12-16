import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.models import Booking, BookingSeat, SeatLock, User, utcnow
from app.services.holds import create_hold
from app.services.schedules import InventoryError
from tests.conftest import auth
from tests.test_phase1 import _bus, _cities, _flight


def _customer(client: TestClient) -> str:
    email = f"p2-{uuid.uuid4().hex[:8]}@fly.local"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": "Hold User", "password": "Customer@123"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def _publish(client: TestClient, admin_token: str, body: dict) -> dict:
    created = client.post("/api/schedules", json=body, headers=auth(admin_token))
    assert created.status_code == 201, created.text
    schedule_id = created.json()["id"]
    published = client.post(f"/api/schedules/{schedule_id}/publish", headers=auth(admin_token))
    assert published.status_code == 200, published.text
    return published.json()


def test_hold_reserves_a_seat_for_ten_minutes(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = schedule["seats"][2]
    token = _customer(client)
    response = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=auth(token),
    )
    assert response.status_code == 201, response.text
    hold = response.json()
    assert hold["status"] == "hold"
    assert hold["seats"] == [
        {"seat_id": seat["id"], "seat_number": seat["seat_number"], "seat_class": "economy", "price": "4500.00"}
    ]
    assert hold["total"] == "4500.00"
    expires = datetime.fromisoformat(hold["expires_at"].replace("Z", "+00:00"))
    remaining = expires - datetime.now(timezone.utc)
    assert timedelta(minutes=9, seconds=30) < remaining < timedelta(minutes=10, seconds=20)

    visible = client.get("/api/schedules/published", headers=auth(token)).json()
    listed = next(item for item in visible if item["id"] == schedule["id"])
    assert listed["seats_available"] == 7

    seat_map = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(token)).json()
    states = {row["seat_number"]: row["state"] for row in seat_map["seats"]}
    assert states[seat["seat_number"]] == "yours"
    assert seat_map["your_hold"]["booking_code"] == hold["booking_code"]


def test_a_second_customer_cannot_hold_the_same_seat(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    first, second = schedule["seats"][0], schedule["seats"][1]
    owner = _customer(client)
    other = _customer(client)
    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [first["id"]]},
        headers=auth(owner),
    )
    assert held.status_code == 201, held.text

    conflict = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [first["id"]]},
        headers=auth(other),
    )
    assert conflict.status_code == 409
    assert "taken" in conflict.json()["detail"].lower()

    other_seat = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [second["id"]]},
        headers=auth(other),
    )
    assert other_seat.status_code == 201, other_seat.text

    their_map = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(other)).json()
    states = {row["id"]: row["state"] for row in their_map["seats"]}
    assert states[first["id"]] == "held"
    assert states[second["id"]] == "yours"


def test_release_and_expiry_return_the_seat(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat_id = schedule["seats"][0]["id"]
    owner = _customer(client)
    other = _customer(client)
    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat_id]},
        headers=auth(owner),
    )
    assert held.status_code == 201, held.text
    released = client.delete(f"/api/holds/{held.json()['id']}", headers=auth(owner))
    assert released.status_code == 200
    assert released.json()["status"] == "cancelled"
    assert client.get("/api/holds/current", headers=auth(owner)).json() is None

    again = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat_id]},
        headers=auth(owner),
    )
    assert again.status_code == 201, again.text
    booking = db.scalar(select(Booking).where(Booking.booking_code == again.json()["booking_code"]))
    assert booking is not None
    booking.expires_at = utcnow() - timedelta(seconds=5)
    db.commit()

    opened = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(other)).json()
    assert next(row for row in opened["seats"] if row["id"] == seat_id)["state"] == "available"
    taken = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat_id]},
        headers=auth(other),
    )
    assert taken.status_code == 201, taken.text
    assert client.get("/api/holds/current", headers=auth(owner)).json() is None
    stranger = client.delete(f"/api/holds/{taken.json()['id']}", headers=auth(owner))
    assert stranger.status_code == 404


def test_one_customer_has_one_active_hold(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    token = _customer(client)
    first = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [schedule["seats"][0]["id"]]},
        headers=auth(token),
    )
    assert first.status_code == 201, first.text
    second = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [schedule["seats"][1]["id"]]},
        headers=auth(token),
    )
    assert second.status_code == 409
    assert "already have seats on hold" in second.json()["detail"].lower()


def test_hold_rules_for_drafts_buses_and_seat_counts(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    headers = auth(admin_token)
    draft = client.post("/api/schedules", json=_flight(origin, destination), headers=headers)
    assert draft.status_code == 201, draft.text
    token = _customer(client)
    hidden = client.post(
        "/api/holds",
        json={"schedule_id": draft.json()["id"], "seat_ids": [draft.json()["seats"][0]["id"]]},
        headers=auth(token),
    )
    assert hidden.status_code == 404
    assert client.get(f"/api/schedules/{draft.json()['id']}/seats", headers=auth(token)).status_code == 404

    flight = _publish(client, admin_token, _flight(origin, destination))
    boarding = client.post(
        "/api/holds",
        json={
            "schedule_id": flight["id"],
            "seat_ids": [flight["seats"][0]["id"]],
            "boarding_point": "City Center",
        },
        headers=auth(token),
    )
    assert boarding.status_code == 400

    too_many = client.post(
        "/api/holds",
        json={"schedule_id": flight["id"], "seat_ids": [seat["id"] for seat in flight["seats"][:7]]},
        headers=auth(token),
    )
    assert too_many.status_code == 422

    duplicate = client.post(
        "/api/holds",
        json={"schedule_id": flight["id"], "seat_ids": [flight["seats"][0]["id"], flight["seats"][0]["id"]]},
        headers=auth(token),
    )
    assert duplicate.status_code == 400

    bus = _publish(client, admin_token, _bus(origin, destination))
    missing = client.post(
        "/api/holds",
        json={"schedule_id": bus["id"], "seat_ids": [bus["seats"][0]["id"]]},
        headers=auth(token),
    )
    assert missing.status_code == 400
    seater = next(seat for seat in bus["seats"] if seat["seat_class"] == "seater")
    sleeper = next(seat for seat in bus["seats"] if seat["seat_class"] == "sleeper")
    held = client.post(
        "/api/holds",
        json={
            "schedule_id": bus["id"],
            "seat_ids": [seater["id"], sleeper["id"]],
            "boarding_point": "City Center",
            "drop_point": "Station Road",
        },
        headers=auth(token),
    )
    assert held.status_code == 201, held.text
    assert held.json()["total"] == "2300.00"
    assert held.json()["boarding_point"] == "City Center"
    other_sleeper = next(seat for seat in bus["seats"] if seat["seat_class"] == "sleeper" and seat["id"] != sleeper["id"])
    guest_held = client.post(
        "/api/holds",
        json={
            "schedule_id": bus["id"],
            "seat_ids": [other_sleeper["id"]],
            "boarding_point": "City Center",
            "drop_point": "Station Road",
        },
    )
    assert guest_held.status_code == 201, guest_held.text
    assert guest_held.json()["guest_token"]


def test_active_hold_blocks_edits_and_cancel_releases_it(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    token = _customer(client)
    held = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [schedule["seats"][0]["id"]]},
        headers=auth(token),
    )
    assert held.status_code == 201, held.text
    edited = client.put(
        f"/api/schedules/{schedule['id']}",
        json=_flight(origin, destination),
        headers=auth(admin_token),
    )
    assert edited.status_code == 409
    assert "on hold" in edited.json()["detail"].lower()

    cancelled = client.post(f"/api/schedules/{schedule['id']}/cancel", headers=auth(admin_token))
    assert cancelled.status_code == 200
    assert client.get("/api/holds/current", headers=auth(token)).json() is None
    assert client.get(f"/api/schedules/{schedule['id']}", headers=auth(token)).status_code == 404


def test_confirmed_seat_stays_booked(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat = schedule["seats"][0]
    booking = Booking(schedule_id=schedule["id"], status="confirmed", booking_code=f"BK{uuid.uuid4().hex[:10].upper()}")
    db.add(booking)
    db.flush()
    db.add(
        BookingSeat(
            booking_id=booking.id,
            seat_id=seat["id"],
            seat_number=seat["seat_number"],
            seat_class=seat["seat_class"],
            price="12000.00",
        )
    )
    db.add(SeatLock(seat_id=seat["id"], booking_id=booking.id, expires_at=None))
    db.commit()

    token = _customer(client)
    seat_map = client.get(f"/api/schedules/{schedule['id']}/seats", headers=auth(token)).json()
    assert next(row for row in seat_map["seats"] if row["id"] == seat["id"])["state"] == "booked"
    conflict = client.post(
        "/api/holds",
        json={"schedule_id": schedule["id"], "seat_ids": [seat["id"]]},
        headers=auth(token),
    )
    assert conflict.status_code == 409


def test_seat_lock_primary_key_rejects_a_second_lock(db, client: TestClient, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat_id = schedule["seats"][0]["id"]
    first = Booking(schedule_id=schedule["id"], status="confirmed", booking_code=f"BK{uuid.uuid4().hex[:10].upper()}")
    second = Booking(schedule_id=schedule["id"], status="confirmed", booking_code=f"BK{uuid.uuid4().hex[:10].upper()}")
    db.add(first)
    db.flush()
    db.add(SeatLock(seat_id=seat_id, booking_id=first.id, expires_at=None))
    db.flush()
    db.add(second)
    db.flush()
    db.add(SeatLock(seat_id=seat_id, booking_id=second.id, expires_at=None))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_concurrent_holds_for_one_seat_allow_a_single_winner(client: TestClient, db, admin_token: str):
    origin, destination = _cities(db)
    schedule = _publish(client, admin_token, _flight(origin, destination))
    seat_id = schedule["seats"][0]["id"]
    user_ids = []
    for _ in range(2):
        token = _customer(client)
        me = client.get("/api/auth/me", headers=auth(token))
        assert me.status_code == 200
        user_ids.append(me.json()["id"])

    barrier = threading.Barrier(2)
    results: list[tuple[str, int]] = []
    gate = threading.Lock()

    def attempt(user_id: int) -> None:
        session = SessionLocal()
        try:
            user = session.get(User, user_id)
            assert user is not None
            barrier.wait(timeout=5)
            try:
                create_hold(session, user, schedule["id"], [seat_id], None, None)
                outcome = ("ok", 201)
            except InventoryError as exc:
                outcome = ("err", exc.status_code)
            with gate:
                results.append(outcome)
        finally:
            session.close()

    threads = [threading.Thread(target=attempt, args=(user_id,)) for user_id in user_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()

    assert sorted(results) == [("err", 409), ("ok", 201)]
