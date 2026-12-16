import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import SessionLocal, init_db
from app.routers import aftersales, auth, cities, holds, payments, schedules
from app.seed import seed

log = logging.getLogger(__name__)


def _sweep_holds(stop: threading.Event) -> None:
    from app.services.holds import expire_due_holds

    while not stop.wait(15):
        db = SessionLocal()
        try:
            if expire_due_holds(db):
                db.commit()
            else:
                db.rollback()
        except Exception:
            db.rollback()
            log.exception("Hold sweeper failed")
        finally:
            db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
    stop = threading.Event()
    sweeper = None
    if settings.hold_sweeper:
        sweeper = threading.Thread(target=_sweep_holds, args=(stop,), name="hold-sweeper", daemon=True)
        sweeper.start()
    yield
    stop.set()
    if sweeper is not None:
        sweeper.join(timeout=2)


app = FastAPI(title="Fly API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router, prefix="/api")
app.include_router(cities.router, prefix="/api")
app.include_router(schedules.router, prefix="/api")
app.include_router(holds.router, prefix="/api")
app.include_router(payments.router, prefix="/api")
app.include_router(aftersales.router, prefix="/api")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/.well-known/zivva.json")
def zivva_well_known() -> dict[str, str]:
    return {
        "site_id": "site_Ct4fGNwxhUiPPoas",
        "verification": "zvc_s8_XnVn_kKTDr95jwToO221y6t_1qsnJ",
        "openapi": "https://fly-ldwj.onrender.com:443/openapi.json",
    }
