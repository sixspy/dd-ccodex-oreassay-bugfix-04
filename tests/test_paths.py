"""关键路径：扣湿、交割、发运与退样。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

dbmod.DB_PATH = ROOT / "data" / "test_paths.db"
if dbmod.DB_PATH.exists():
    dbmod.DB_PATH.unlink()

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def auth(client, user="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_settle_requires_moisture_lock(client):
    h = auth(client, "assayer", "assay123")
    r = client.post(
        "/api/settle/post",
        headers=h,
        json={
            "code": f"ST-BAD-{int(time.time())}",
            "lot_id": 1,
            "grade_cert_id": 1,
            "moisture_cut_id": 3,
        },
    )
    assert r.status_code == 409


def test_settle_post_after_lock(client):
    h = auth(client, "assayer", "assay123")
    # 用矿批3/证2：与退样作废样1证互不串扰（pytest-randomly 同模块共享库）
    lot_id, cert_id = 3, 2
    mcode = f"MC-T-{int(time.time())}"
    mc = client.post(
        "/api/moisture",
        headers=h,
        json={"code": mcode, "lot_id": lot_id, "cut_pct": 7.5},
    ).json()
    client.post(f"/api/moisture/{mc['id']}/lock", headers=h)
    scode = f"ST-OK-{int(time.time())}"
    r = client.post(
        "/api/settle/post",
        headers=h,
        json={
            "code": scode,
            "lot_id": lot_id,
            "grade_cert_id": cert_id,
            "moisture_cut_id": mc["id"],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "posted"


def test_ship_requires_settle(client):
    h = auth(client, "assayer", "assay123")
    r = client.post(
        "/api/ship/release",
        headers=h,
        json={
            "code": f"SH-BAD-{int(time.time())}",
            "lot_id": 2,
            "settle_id": 1,
        },
    )
    assert r.status_code == 409


def test_reject_voids_official(client):
    h = auth(client, "assayer", "assay123")
    r = client.post(
        "/api/rejects",
        headers=h,
        json={
            "code": f"RJ-T-{int(time.time())}",
            "sample_id": 1,
            "reason": "封签破损",
        },
    )
    assert r.status_code == 200, r.text
    cert = client.get("/api/grades/1", headers=h).json()
    assert cert["status"] == "voided"


def test_lock_acquire_contention(client):
    h = auth(client, "assayer", "assay123")
    key = f"bench:test-{int(time.time())}"
    assert client.post(
        "/api/locks/acquire",
        headers=h,
        json={"resource_key": key, "reason": "pytest"},
    ).status_code == 200
    h2 = auth(client, "admin", "admin123")
    r = client.post(
        "/api/locks/acquire",
        headers=h2,
        json={"resource_key": key},
    )
    assert r.status_code == 409