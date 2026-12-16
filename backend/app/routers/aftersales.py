from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import BookingActor, get_booking_actor, get_current_user, get_db, require_admin
from app.models import User
from app.schemas import (
    AdminBookingOut,
    AuditOut,
    CancelResult,
    CancellationQuote,
    NoticeListOut,
    RefundAmountIn,
    RefundPolicyIn,
    RefundPolicyOut,
    RefundResultOut,
)
from app.services.aftersales import (
    apply_refund_webhook,
    cancel_ticket,
    cancellation_quote,
    demo_refund,
    initiate_refund,
    request_refund,
    list_audit,
    list_bookings,
    list_notices,
    mark_notices_read,
    policy_out,
    policy_row,
    update_policy,
)
from app.services.schedules import InventoryError

router = APIRouter(tags=["aftersales"])


def _call(action):
    try:
        return action()
    except InventoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/admin/refund-policy", response_model=RefundPolicyOut)
def read_policy(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    return policy_out(policy_row(db))


@router.put("/admin/refund-policy", response_model=RefundPolicyOut)
def write_policy(
    payload: RefundPolicyIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict:
    return _call(lambda: update_policy(db, user, payload.full_hours, payload.partial_hours, payload.partial_percent))


@router.get("/admin/bookings", response_model=list[AdminBookingOut])
def bookings(
    status: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[dict]:
    return list_bookings(db, status)


@router.get("/admin/activity", response_model=list[AuditOut])
def activity(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> list[dict]:
    return list_audit(db)


@router.post("/admin/bookings/{booking_code}/refund", response_model=CancelResult)
def send_refund(
    booking_code: str,
    payload: RefundAmountIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict:
    return _call(lambda: initiate_refund(db, user, booking_code, payload.amount))


@router.post("/admin/bookings/{booking_code}/cancel", response_model=CancelResult)
def operator_cancel(
    booking_code: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict:
    return _call(lambda: cancel_ticket(db, user, booking_code, operator=True))


@router.get("/tickets/{booking_code}/cancellation", response_model=CancellationQuote)
def quote(
    booking_code: str,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(lambda: cancellation_quote(db, actor, booking_code, operator=False))


@router.post("/tickets/{booking_code}/cancel", response_model=CancelResult)
def cancel(
    booking_code: str,
    db: Session = Depends(get_db),
    actor: BookingActor = Depends(get_booking_actor),
) -> dict:
    return _call(lambda: request_refund(db, actor, booking_code))


@router.post("/refunds/webhook", response_model=RefundResultOut)
async def refund_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    body = await request.body()
    signature = request.headers.get("x-fly-signature", "")
    return _call(lambda: apply_refund_webhook(db, body, signature))


@router.post("/refunds/{provider_ref}/demo", response_model=RefundResultOut)
def refund_demo(provider_ref: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return _call(lambda: demo_refund(db, user, provider_ref))


@router.get("/notices", response_model=NoticeListOut)
def notices(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return list_notices(db, user)


@router.post("/notices/read", response_model=NoticeListOut)
def read_notices(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return mark_notices_read(db, user)
