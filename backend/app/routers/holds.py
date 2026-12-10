from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models import User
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
    user: User = Depends(get_current_user),
) -> dict:
    return _call(lambda: seat_map(db, user, schedule_id))


@router.get("/holds/current", response_model=HoldOut | None)
def my_hold(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict | None:
    return _call(lambda: current_hold(db, user))


@router.post("/holds", response_model=HoldOut, status_code=201)
def hold(payload: HoldIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(
        lambda: create_hold(
            db,
            user,
            payload.schedule_id,
            payload.seat_ids,
            payload.boarding_point,
            payload.drop_point,
        )
    )


@router.delete("/holds/{booking_id}", response_model=HoldOut)
def release(booking_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: release_hold(db, user, booking_id))
