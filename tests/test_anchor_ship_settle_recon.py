"""修刻丁锚 · 跨文件对账独篇（勿复用功能枪）。

独立建库、独立客户端、独立建链，专门校验发运/交割/矿批三账在
同窗回滚后的账实一致：跳吨放行整笔拒写后，三账与锁表、审计、变更史
全部回到放行前状态，无半笔残留。

与功能测试 tests/test_paths.py 物理隔离：不共享夹具、不共享库文件。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_PATH = ROOT / "data" / "test_anchor_ship_settle_recon.db"
if DB_PATH.exists():
    DB_PATH.unlink()

from app import app  # noqa: E402


def _new_tag() -> str:
    return f"{int(time.time()) % 100000:05d}{os.urandom(2).hex()}"


@pytest.fixture(scope="module")
def client(isolated_db):
    with TestClient(app) as c:
        yield c


def _auth(client, username="assayer", password="assay123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _one(sql: str, args=()):
    with dbmod.connect() as conn:
        return conn.execute(sql, args).fetchone()


def _build_locked_lot(client, h, tag):
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-ANC-{tag}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 640},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-ANC-{tag}", "lot_id": lot["id"], "weight_kg": 1.6},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-ANC-{tag}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete", headers=h, json={"cu_pct": 19.8}
    ).status_code == 200
    cert = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-ANC-{tag}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    ).json()
    mc = client.post(
        "/api/moisture",
        headers=h,
        json={"code": f"MC-ANC-{tag}", "lot_id": lot["id"], "cut_pct": 5.5},
    ).json()
    assert client.post(f"/api/moisture/{mc['id']}/lock", headers=h).status_code == 200
    return lot["id"], cert["id"], mc["id"]


def test_anchor_rejected_jump_release_leaves_three_books_identical(client):
    """跨文件联查：拒写回滚后，发运账/交割吨账/矿批账 + 审计/变更/锁表零漂移。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, _, _ = _build_locked_lot(client, h, tag)
    # 刻意不回写 posted 交割吨：矿批停留在扣湿已锁、吨账未 posted。

    ship_code = f"SH-ANC-JUMP-{tag}"
    snap = {
        "ship": _one("SELECT COUNT(*) c FROM ship_releases WHERE lot_id=?", (lot_id,))["c"],
        "settle": _one("SELECT COUNT(*) c FROM settle_tonnes WHERE lot_id=?", (lot_id,))["c"],
        "audit_ship": _one(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='ship.release' AND target=?",
            (ship_code,),
        )["c"],
        "change_ship": _one(
            "SELECT COUNT(*) c FROM change_history WHERE entity_type='ship_releases'"
        )["c"],
        "lot_status": _one("SELECT status FROM ore_lots WHERE id=?", (lot_id,))["status"],
    }
    assert snap["ship"] == 0
    assert snap["settle"] == 0

    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": ship_code, "lot_id": lot_id, "settle_id": 999_996},
    )
    assert r.status_code == 409, r.text

    # 三账联查：回滚后与放行前完全一致。
    assert _one("SELECT COUNT(*) c FROM ship_releases WHERE lot_id=?", (lot_id,))["c"] == snap["ship"]
    assert _one("SELECT COUNT(*) c FROM settle_tonnes WHERE lot_id=?", (lot_id,))["c"] == snap["settle"]
    assert (
        _one(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='ship.release' AND target=?",
            (ship_code,),
        )["c"]
        == snap["audit_ship"]
    )
    assert (
        _one("SELECT COUNT(*) c FROM change_history WHERE entity_type='ship_releases'")["c"]
        == snap["change_ship"]
    )
    assert _one("SELECT status FROM ore_lots WHERE id=?", (lot_id,))["status"] == snap["lot_status"]

    # 审计对账接口对该矿批零漂移。
    recon = client.get("/api/audit/reconcile/ship-settle", headers=h).json()
    assert recon["drift_count"] == 0
    assert [d for d in recon["drifts"] if d["lot_id"] == lot_id] == []


def test_anchor_posted_then_released_chain_stays_consistent(client):
    """正向链：posted 交割吨后放行，三账与对账接口始终一致（账实不漂）。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, cert_id, mc_id = _build_locked_lot(client, h, f"{tag}-ok")
    posted = client.post(
        "/api/settle/post",
        headers=h,
        json={
            "code": f"ST-ANC2-{tag}",
            "lot_id": lot_id,
            "grade_cert_id": cert_id,
            "moisture_cut_id": mc_id,
        },
    )
    assert posted.status_code == 200, posted.text
    settle_id = posted.json()["id"]

    ship_code = f"SH-ANC2-{tag}"
    rel = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": ship_code, "lot_id": lot_id, "settle_id": settle_id},
    )
    assert rel.status_code == 200, rel.text

    # 跨文件联查：released 必有同源 posted 交割吨，矿批态与发运态一致。
    row = _one(
        """
        SELECT sr.id ship_id, sr.lot_id, sr.settle_id, st.status settle_status, l.status lot_status
        FROM ship_releases sr
        JOIN settle_tonnes st ON st.id = sr.settle_id
        JOIN ore_lots l ON l.id = sr.lot_id
        WHERE sr.code=?
        """,
        (ship_code,),
    )
    assert row is not None
    assert row["settle_status"] == "posted"
    assert row["lot_status"] == "released"

    recon = client.get("/api/audit/reconcile/ship-settle", headers=h).json()
    assert [d for d in recon["drifts"] if d["lot_id"] == lot_id] == []
