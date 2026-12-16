from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

_BOOKING_STATUSES = (
    "'hold', 'pending_payment', 'confirmed', 'cancelled', 'refunded', 'expired'"
)


def init_db() -> None:
    from app import models  # noqa: F401

    models.Base.metadata.create_all(bind=engine)
    _upgrade_bookings()


def _upgrade_bookings() -> None:
    """Add hold columns on a database created before seat holds existed."""
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS guest_token VARCHAR(80)"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS guest_name VARCHAR(120)"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS guest_email VARCHAR(255)"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS boarding_point VARCHAR(80)"))
        conn.execute(text("ALTER TABLE bookings ADD COLUMN IF NOT EXISTS drop_point VARCHAR(80)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bookings_user_id ON bookings (user_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bookings_guest_token ON bookings (guest_token)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bookings_expires_at ON bookings (expires_at)"))
        conn.execute(text("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS ck_booking_status"))
        conn.execute(
            text(
                "ALTER TABLE bookings ADD CONSTRAINT ck_booking_status "
                f"CHECK (status IN ({_BOOKING_STATUSES}))"
            )
        )
        conn.execute(text("ALTER TABLE payments ALTER COLUMN user_id DROP NOT NULL"))
        conn.execute(text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS stripe_session_id VARCHAR(255)"))
        conn.execute(text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS stripe_payment_intent_id VARCHAR(255)"))
        conn.execute(text("ALTER TABLE payments ALTER COLUMN gateway_event_id TYPE VARCHAR(255)"))
        conn.execute(text("ALTER TABLE refunds DROP CONSTRAINT IF EXISTS ck_refund_status"))
        conn.execute(
            text(
                "ALTER TABLE refunds ADD CONSTRAINT ck_refund_status "
                "CHECK (status IN ('requested', 'pending', 'succeeded', 'failed'))"
            )
        )
