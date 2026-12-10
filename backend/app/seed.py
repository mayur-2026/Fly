from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import City, RefundPolicy, User, utcnow
from app.security import hash_password

CITIES = [
    ("Delhi", "DEL", "Asia/Kolkata"),
    ("Mumbai", "BOM", "Asia/Kolkata"),
    ("Bengaluru", "BLR", "Asia/Kolkata"),
    ("Hyderabad", "HYD", "Asia/Kolkata"),
    ("Chennai", "MAA", "Asia/Kolkata"),
    ("Kolkata", "CCU", "Asia/Kolkata"),
    ("Ahmedabad", "AMD", "Asia/Kolkata"),
    ("Jaipur", "JAI", "Asia/Kolkata"),
    ("Pune", "PNQ", "Asia/Kolkata"),
    ("Goa", "GOI", "Asia/Kolkata"),
]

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

    existing_codes = set(db.scalars(select(City.code)))
    for name, code, timezone_name in CITIES:
        if code not in existing_codes:
            db.add(City(name=name, code=code, timezone=timezone_name))
    if db.get(RefundPolicy, 1) is None:
        db.add(RefundPolicy(id=1, full_hours=24, partial_hours=2, partial_percent=50, updated_at=utcnow()))
    db.commit()
