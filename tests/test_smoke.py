"""冒烟：登录、健康检查、封样与品位证主链路。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

dbmod.DB_PATH = ROOT / "data" / "test_app.db"
if dbmod.DB_PATH.exists():
    dbmod.DB_PATH.unlink()

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def _login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["domain"] == "其它垂类行业"
    assert "化验" in body["sub_direction"]
    assert body["mines"] >= 1


def test_login_and_dashboard(client):
    h = _login(client)
    r = client.get("/api/dashboard", headers=h)
    assert r.status_code == 200
    assert r.json()["product"] == "矿样化验封批台"


def test_grade_blocked_before_seal(client):
    h = _login(client, "assayer", "assay123")
    # sample 2 is draft on lot 2
    before = client.get("/api/grades", headers=h).json()
    official_before = sum(1 for g in before if g["cert_kind"] == "official" and g["status"] == "active")
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": f"GC-FAIL-{int(time.time())}",
            "sample_id": 2,
            "assay_run_id": 5,
            "cu_grade": 20.0,
        },
    )
    assert r.status_code == 409, r.text
    after_list = client.get("/api/grades", headers=h).json()
    official_after = sum(1 for g in after_list if g["cert_kind"] == "official" and g["status"] == "active")
    assert official_after == official_before


def test_seal_then_official_grade(client):
    h = _login(client, "assayer", "assay123")
    code = f"SMP-T-{int(time.time())}"
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-T-{int(time.time())}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 1000},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": code, "lot_id": lot["id"], "weight_kg": 2.1},
    ).json()
    client.post(f"/api/samples/{sample['id']}/seal", headers=h)
    acode = f"ASY-T-{int(time.time())}"
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": acode, "sample_id": sample["id"], "bench_id": 1},
    ).json()
    client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 23.1, "fe_pct": 16.0},
    )
    gcode = f"GC-T-{int(time.time())}"
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": gcode,
            "sample_id": sample["id"],
            "assay_run_id": assay["id"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["cert_kind"] == "official"


def test_stubs_501(client):
    r = client.post("/api/stubs/satellite_grade_bridge/push")
    assert r.status_code == 501
    r = client.post("/api/stubs/customs_manifest_bridge/submit")
    assert r.status_code == 501