from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db, require_admin
from app.models import City, Schedule, User
from app.schemas import ScheduleListItem, ScheduleOut, ScheduleWrite, SummaryOut
from app.services.holds import expire_due_holds
from app.services.schedules import InventoryError
from app.services.schedules import (
    cancel_schedule,
    create_schedule,
    get_schedule,
    list_schedules,
    publish_schedule,
    refuse_delete,
    update_schedule,
)

router = APIRouter(tags=["schedules"])


def _call(action):
    try:
        return action()
    except InventoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/admin/summary", response_model=SummaryOut)
def summary(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> SummaryOut:
    counts = {status: count for status, count in db.execute(select(Schedule.status, func.count()).group_by(Schedule.status))}
    flights = db.scalar(select(func.count()).select_from(Schedule).where(Schedule.schedule_type == "flight")) or 0
    buses = db.scalar(select(func.count()).select_from(Schedule).where(Schedule.schedule_type == "bus")) or 0
    cities = db.scalar(select(func.count()).select_from(City)) or 0
    return SummaryOut(
        cities=int(cities),
        flights=int(flights),
        buses=int(buses),
        by_status={
            "draft": int(counts.get("draft", 0)),
            "published": int(counts.get("published", 0)),
            "cancelled": int(counts.get("cancelled", 0)),
        },
    )


@router.get("/schedules", response_model=list[ScheduleListItem])
def admin_schedules(
    schedule_type: str | None = Query(default=None, pattern="^(flight|bus)$"),
    status: str | None = Query(default=None, pattern="^(draft|published|cancelled)$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[dict]:
    return list_schedules(db, admin=True, schedule_type=schedule_type, status=status)


@router.get("/schedules/published", response_model=list[ScheduleListItem])
def published_schedules(
    schedule_type: str | None = Query(default=None, pattern="^(flight|bus)$"),
    origin_city_id: int | None = None,
    destination_city_id: int | None = None,
    journey_date: date | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[dict]:
    if expire_due_holds(db):
        db.commit()
    return list_schedules(
        db,
        admin=False,
        schedule_type=schedule_type,
        origin_city_id=origin_city_id,
        destination_city_id=destination_city_id,
        journey_date=journey_date,
    )


@router.post("/schedules", response_model=ScheduleOut, status_code=201)
def create(payload: ScheduleWrite, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    return _call(lambda: create_schedule(db, payload))


@router.get("/schedules/{schedule_id}", response_model=ScheduleOut)
def detail(
    schedule_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return _call(lambda: get_schedule(db, schedule_id, admin=user.role == "admin"))


@router.put("/schedules/{schedule_id}", response_model=ScheduleOut)
def update(
    schedule_id: int,
    payload: ScheduleWrite,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict:
    return _call(lambda: update_schedule(db, schedule_id, payload))


@router.post("/schedules/{schedule_id}/publish", response_model=ScheduleOut)
def publish(schedule_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    return _call(lambda: publish_schedule(db, schedule_id))


@router.post("/schedules/{schedule_id}/cancel", response_model=ScheduleOut)
def cancel(schedule_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    return _call(lambda: cancel_schedule(db, schedule_id))


@router.delete("/schedules/{schedule_id}", status_code=409)
def delete_schedule(schedule_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> None:
    _call(lambda: refuse_delete(db, schedule_id))
