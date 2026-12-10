from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db, require_admin
from app.models import City, Schedule, User
from app.schemas import CityIn, CityOut
from app.services.schedules import InventoryError, validate_timezone

router = APIRouter(prefix="/cities", tags=["cities"])


def _raise(exc: InventoryError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("", response_model=list[CityOut])
def list_cities(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[City]:
    return list(db.scalars(select(City).order_by(City.name.asc())))


@router.post("", response_model=CityOut, status_code=201)
def create_city(payload: CityIn, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> City:
    try:
        validate_timezone(payload.timezone)
    except InventoryError as exc:
        _raise(exc)
    city = City(name=payload.name, code=payload.code, timezone=payload.timezone)
    db.add(city)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A city with that name or code already exists") from exc
    db.refresh(city)
    return city


@router.patch("/{city_id}", response_model=CityOut)
def update_city(
    city_id: int,
    payload: CityIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> City:
    city = db.get(City, city_id)
    if city is None:
        raise HTTPException(status_code=404, detail="City not found")
    try:
        validate_timezone(payload.timezone)
    except InventoryError as exc:
        _raise(exc)
    city.name = payload.name
    city.code = payload.code
    city.timezone = payload.timezone
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A city with that name or code already exists") from exc
    db.refresh(city)
    return city


@router.delete("/{city_id}", status_code=204)
def delete_city(city_id: int, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> None:
    city = db.get(City, city_id)
    if city is None:
        raise HTTPException(status_code=404, detail="City not found")
    in_use = db.scalar(
        select(Schedule.id).where((Schedule.origin_city_id == city.id) | (Schedule.destination_city_id == city.id)).limit(1)
    )
    if in_use is not None:
        raise HTTPException(status_code=409, detail="This city is used by a schedule and cannot be removed")
    db.delete(city)
    db.commit()
