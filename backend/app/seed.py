from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import City, RefundPolicy, Schedule, User, utcnow
from app.security import hash_password

CITIES = [
    ("New York", "NYC", "America/New_York"),
    ("Los Angeles", "LAX", "America/Los_Angeles"),
    ("Chicago", "ORD", "America/Chicago"),
    ("Miami", "MIA", "America/New_York"),
    ("Dallas", "DFW", "America/Chicago"),
    ("Seattle", "SEA", "America/Los_Angeles"),
    ("Denver", "DEN", "America/Denver"),
    ("Atlanta", "ATL", "America/New_York"),
    ("Boston", "BOS", "America/New_York"),
    ("San Francisco", "SFO", "America/Los_Angeles"),
]

RETIRED_CITY_CODES = ("DEL", "BOM", "BLR", "HYD", "MAA", "CCU", "AMD", "JAI", "PNQ", "GOI")

ADMIN_EMAIL = "admin@fly.local"
ADMIN_PASSWORD = "Admin@12345"
ADMIN_NAME = "Fly Admin"


def seed(db: Session) -> None:
    existing_admin = db.scalar(select(User).where(User.email == ADMIN_EMAIL))
    if existing_admin is None:
        db.add(
            User(
                email=ADMIN_EMAIL,
                full_name=ADMIN_NAME,
                password_hash=hash_password(ADMIN_PASSWORD),
                role="admin",
            )
        )

    for code in RETIRED_CITY_CODES:
        city = db.scalar(select(City).where(City.code == code))
        if city is None:
            continue
        in_use = db.scalar(
            select(Schedule.id).where(or_(Schedule.origin_city_id == city.id, Schedule.destination_city_id == city.id))
        )
        if in_use is None:
            db.delete(city)

    existing_codes = set(db.scalars(select(City.code)))
    for name, code, timezone_name in CITIES:
        if code not in existing_codes:
            db.add(City(name=name, code=code, timezone=timezone_name))
    if db.get(RefundPolicy, 1) is None:
        db.add(RefundPolicy(id=1, full_hours=24, partial_hours=2, partial_percent=50, updated_at=utcnow()))
    db.commit()
