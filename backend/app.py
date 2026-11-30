"""矿样化验封批台 — FastAPI 入口。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from assays_svc import router as assays_router
from audit_svc import router as audit_router
from auth import router as auth_router
from dashboard_svc import router as dashboard_router
from db import FRONTEND, PRODUCT_META, init_db
from grades_svc import router as grades_router
from history_svc import router as history_router
from labs_svc import router as labs_router
from locks import router as locks_router
from lots_svc import router as lots_router
from mine_svc import router as mines_router
from moisture_svc import router as moisture_router
from rejects_svc import router as rejects_router
from samples_svc import router as samples_router
from settle_svc import router as settle_router
from ship_svc import router as ship_router
from stubs_svc import router as stubs_router

PRODUCT = PRODUCT_META["name"]
SKELETON = PRODUCT_META["skeleton"]

app = FastAPI(title=PRODUCT, description=SKELETON)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (
    auth_router,
    dashboard_router,
    mines_router,
    lots_router,
    samples_router,
    assays_router,
    grades_router,
    moisture_router,
    settle_router,
    rejects_router,
    ship_router,
    labs_router,
    history_router,
    locks_router,
    audit_router,
    stubs_router,
):
    app.include_router(r)


@app.on_event("startup")
def _startup() -> None:
    init_db()


@app.get("/api/health")
def health():
    from db import DB_PATH, connect

    with connect() as conn:
        mines = conn.execute("SELECT COUNT(*) c FROM mines").fetchone()["c"]
        lots = conn.execute("SELECT COUNT(*) c FROM ore_lots").fetchone()["c"]
        sealed = conn.execute(
            "SELECT COUNT(*) c FROM sample_seals WHERE status='sealed'"
        ).fetchone()["c"]
        tables = conn.execute(
            "SELECT COUNT(*) c FROM sqlite_master WHERE type='table'"
        ).fetchone()["c"]
    return {
        "ok": True,
        "product": PRODUCT,
        "domain": PRODUCT_META["domain"],
        "sub_direction": PRODUCT_META["sub"],
        "skeleton": SKELETON,
        "mines": mines,
        "ore_lots": lots,
        "sealed_samples": sealed,
        "tables": tables,
        "db": str(DB_PATH),
    }


app.mount("/assets", StaticFiles(directory=str(FRONTEND)), name="assets")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")