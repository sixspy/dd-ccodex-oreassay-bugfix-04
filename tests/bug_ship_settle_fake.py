"""跳吨账埋雷案 · 红栈二：总览把跳吨放行当假绿。

失败测乙盯梢：总览不得把「无 posted 交割吨却已 released」的账实漂移
计入健康放行；审计对账须能跨发运/交割/矿批三账查出漂移并逐笔定位。

独立建库、独立建链，刻意不复用功能测试夹具（修刻丁锚）。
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

DB_PATH = ROOT / "data" / "test_bug_ship_settle_fake.db"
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


def _build_locked_moisture_lot(client, h, tag):
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-FAKE-{tag}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 900},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-FAKE-{tag}", "lot_id": lot["id"], "weight_kg": 1.9},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-FAKE-{tag}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete", headers=h, json={"cu_pct": 20.5}
    ).status_code == 200
    cert = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-FAKE-{tag}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    ).json()
    mc = client.post(
        "/api/moisture",
        headers=h,
        json={"code": f"MC-FAKE-{tag}", "lot_id": lot["id"], "cut_pct": 7.0},
    ).json()
    assert client.post(f"/api/moisture/{mc['id']}/lock", headers=h).status_code == 200
    return lot["id"], cert["id"], mc["id"]


def test_dashboard_reports_no_drift_on_clean_seed(client):
    """种子数据账实一致：漂移必须为 0，健康放行不得含跳吨账。"""
    h = _auth(client)
    d = client.get("/api/dashboard", headers=h).json()
    assert d["ship_released_without_posted_settle"] == 0
    assert d["settle_posted_covering_releases"] >= 1

    recon = client.get("/api/audit/reconcile/ship-settle", headers=h)
    assert recon.status_code == 200, recon.text
    body = recon.json()
    assert body["drift_count"] == 0
    assert body["drifts"] == []


def test_jump_release_does_not_turn_dashboard_green(client):
    """失败测乙：跳吨放行若被写入，总览必须显式报漂移，绝不可当假绿。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, _, _ = _build_locked_moisture_lot(client, h, tag)

    before = client.get("/api/dashboard", headers=h).json()
    drift_before = before["ship_released_without_posted_settle"]
    healthy_before = before["settle_posted_covering_releases"]

    # 甲路径下该请求被整笔拒写；总览口径须保持无漂移。
    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": f"SH-FAKE-JUMP-{tag}", "lot_id": lot_id, "settle_id": 999_998},
    )
    assert r.status_code == 409, r.text

    after = client.get("/api/dashboard", headers=h).json()
    assert after["ship_released_without_posted_settle"] == drift_before
    assert after["ship_released_without_posted_settle"] == 0
    assert after["settle_posted_covering_releases"] == healthy_before

    recon = client.get("/api/audit/reconcile/ship-settle", headers=h).json()
    assert recon["drift_count"] == 0
    assert recon["drifts"] == []


def test_reconcile_detects_each_drift_row_with_cross_book_keys(client):
    """审计对账跨发运/交割/矿批三账：人为注入漂移行后须逐笔定位并带齐三账键。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, _, _ = _build_locked_moisture_lot(client, h, tag)

    # 不走正式接口，直接在库内构造一条「交割吨缺失的 released」历史漂移账，
    # 验证对账查询本身能抓账，而不是依赖写路径拦截。该脏数据违反外键，
    # 仅在本连接内临时关闭 FK 以模拟遗留坏账（应用写路径仍强制 FK）。
    with dbmod.connect() as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        now = time.time()
        cur = conn.execute(
            "INSERT INTO ship_releases(code,lot_id,settle_id,status,released_at,released_by,berth,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (f"SH-FAKE-INJ-{tag}", lot_id, 999_997, "released", now, "assayer", "漂移注入垛", "对账自检"),
        )
        injected_id = cur.lastrowid
        conn.execute("UPDATE ore_lots SET status='released' WHERE id=?", (lot_id,))
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")

    recon = client.get("/api/audit/reconcile/ship-settle", headers=h).json()
    assert recon["drift_count"] >= 1
    hit = next((d for d in recon["drifts"] if d["ship_id"] == injected_id), None)
    assert hit is not None, recon
    # 跨文件三账键齐全，便于账实联查。
    assert hit["lot_id"] == lot_id
    assert hit["settle_id"] == 999_997
    assert hit["settle_status"] in (None, "missing")
    assert hit["lot_status"] == "released"

    d = client.get("/api/dashboard", headers=h).json()
    assert d["ship_released_without_posted_settle"] >= 1
