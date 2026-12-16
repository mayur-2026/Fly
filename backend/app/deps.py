from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Booking, User
from app.security import decode_access_token

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class BookingActor:
    """Caller identity for booking flows: either a signed-in user or a guest session token."""

    user: User | None = None
    guest_token: str | None = None

    @property
    def user_id(self) -> int | None:
        return self.user.id if self.user is not None else None

    @property
    def is_admin(self) -> bool:
        return self.user is not None and self.user.role == "admin"

    def owns_booking(self, booking: Booking) -> bool:
        if self.user is not None:
            return booking.user_id == self.user.id
        if self.guest_token:
            return booking.user_id is None and booking.guest_token == self.guest_token
        return False


def as_actor(actor: BookingActor | User) -> BookingActor:
    if isinstance(actor, User):
        return BookingActor(user=actor)
    return actor


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User | None:
    if credentials is None:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Sign in required") from exc
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def get_current_user(user: User | None = Depends(get_optional_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def get_guest_token(
    x_guest_token: str | None = Header(default=None, alias="X-Guest-Token"),
) -> str | None:
    if x_guest_token is None:
        return None
    token = x_guest_token.strip()
    if not token:
        return None
    if len(token) > 80:
        raise HTTPException(status_code=400, detail="Guest session token is invalid")
    return token


def get_booking_actor(
    user: User | None = Depends(get_optional_user),
    guest_token: str | None = Depends(get_guest_token),
) -> BookingActor:
    if user is not None:
        return BookingActor(user=user)
    return BookingActor(guest_token=guest_token)


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access is required")
    return user
