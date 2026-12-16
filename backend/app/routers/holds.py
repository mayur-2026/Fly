from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.deps import BookingActor, get_booking_actor, get_db
from app.schemas import HoldIn, HoldOut, SeatMapOut
from app.services.holds import create_hold, current_hold, release_hold, seat_map
from app.services.schedules import InventoryError

router = APIRouter(tags=["holds"])


def _call(action):
    try:
        return action()
    except InventoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/schedules/{schedule_id}/seats", response_model=SeatMapOut)
def schedule_seats(
    schedule_id: int,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(lambda: seat_map(db, actor, schedule_id))


@router.get("/holds/current", response_model=HoldOut | None)
def my_hold(db: Session = Depends(get_db), actor: BookingActor = Depends(get_booking_actor)) -> dict | None:
    return _call(lambda: current_hold(db, actor))


@router.post("/holds", response_model=HoldOut, status_code=201)
def hold(
    payload: HoldIn,
    response: Response,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    result = _call(
        lambda: create_hold(
            db,
            actor,
            payload.schedule_id,
            payload.seat_ids,
            payload.boarding_point,
            payload.drop_point,
            payload.guest_name,
            payload.guest_email,
        )
    )
    if result.get("guest_token"):
        response.headers["X-Guest-Token"] = result["guest_token"]
    return result


@router.delete("/holds/{booking_id}", response_model=HoldOut)
def release(booking_id: int, db: Session = Depends(get_db), actor: BookingActor = Depends(get_booking_actor)) -> dict:
    return _call(lambda: release_hold(db, actor, booking_id))
