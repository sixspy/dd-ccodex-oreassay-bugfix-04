"""跳吨账埋雷案 · 红栈一：release_ship 无 settle check 的整笔拒写回滚。

复现链（案签「放行跳吨账埋雷」）：
  封样 → 正式品位证 → 扣湿锁定，但不回写 posted 交割吨，
  直接调 /api/ship/release。正确口径（甲路径）必须整笔拒写并回滚：
  正式 ship_releases 零增、ore_lots 状态零改、审计零增。

本文件独立建库、独立登录与建链，刻意不复用任何功能测试夹具（修刻丁锚）。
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

# 独立库文件，勿与功能测试或其余红栈共用。
DB_PATH = ROOT / "data" / "test_bug_ship_settle_red.db"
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


def _build_chain_to_locked_moisture(client, h, tag):
    """建一条走到「扣湿已锁、交割吨未 posted」的完整矿批链，返回 lot 等三账 id。"""
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-RED-{tag}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 1200},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-RED-{tag}", "lot_id": lot["id"], "weight_kg": 2.4},
    ).json()
    seal = client.post(f"/api/samples/{sample['id']}/seal", headers=h)
    assert seal.status_code == 200, seal.text
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-RED-{tag}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    done = client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 21.7, "fe_pct": 15.2},
    )
    assert done.status_code == 200, done.text
    cert = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-RED-{tag}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    ).json()
    mc = client.post(
        "/api/moisture",
        headers=h,
        json={"code": f"MC-RED-{tag}", "lot_id": lot["id"], "cut_pct": 8.2},
    ).json()
    locked = client.post(f"/api/moisture/{mc['id']}/lock", headers=h)
    assert locked.status_code == 200, locked.text
    return lot["id"], cert["id"], mc["id"]


def _count(table, where="", args=()):
    # 直接查库钉死账实，不依赖功能测试封装。
    with dbmod.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) c FROM {table} {where}", args).fetchone()["c"]


def test_release_without_any_settle_is_rejected_and_fully_rolled_back(client):
    """失败测甲：从未过账交割吨仍写正式 release —— 埋雷复现点（release_ship 无 settle check）。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, _, _ = _build_chain_to_locked_moisture(client, h, tag)

    ships_before = _count("ship_releases")
    audits_before = _count("audit_logs")
    changes_before = _count("change_history")
    lot_before = client.get(f"/api/lots/{lot_id}", headers=h).json()

    # 复现链：release_ship 无 settle check —— settle_id 指向不存在的吨账。
    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": f"SH-RED-NOSETTLE-{tag}", "lot_id": lot_id, "settle_id": 999_999, "berth": "甲泊位"},
    )
    assert r.status_code == 409, r.text

    # 整笔拒写回滚：正式发运零增、审计零增、变更史零增。
    assert _count("ship_releases") == ships_before
    assert _count("audit_logs") == audits_before
    assert _count("change_history") == changes_before
    lot_after = client.get(f"/api/lots/{lot_id}", headers=h).json()
    assert lot_after["status"] == lot_before["status"]


def test_release_against_unposted_lot_is_rejected(client):
    """失败测甲：矿批仅走到扣湿锁定、从未回写 posted 交割吨，放行必须 409 且正式零增。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, _, _ = _build_chain_to_locked_moisture(client, h, tag)

    # 该矿批不存在任何交割吨记录（刻意不调 /api/settle/post）。
    assert _count("settle_tonnes", "WHERE lot_id=?", (lot_id,)) == 0

    ships_before = _count("ship_releases")
    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": f"SH-RED-UNPOST-{tag}", "lot_id": lot_id, "settle_id": 1, "berth": "乙泊位"},
    )
    assert r.status_code == 409, r.text
    assert _count("ship_releases") == ships_before
    assert _count("ship_releases", "WHERE lot_id=?", (lot_id,)) == 0


def test_release_succeeds_only_after_posted_settle_and_writes_everything(client):
    """对照：posted 交割吨回写后放行成功，且只在此时产生正式账（甲路径正向链路）。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, cert_id, mc_id = _build_chain_to_locked_moisture(client, h, tag)

    posted = client.post(
        "/api/settle/post",
        headers=h,
        json={
            "code": f"ST-RED-OK-{tag}",
            "lot_id": lot_id,
            "grade_cert_id": cert_id,
            "moisture_cut_id": mc_id,
        },
    )
    assert posted.status_code == 200, posted.text
    settle_id = posted.json()["id"]

    ships_before = _count("ship_releases")
    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": f"SH-RED-OK-{tag}", "lot_id": lot_id, "settle_id": settle_id, "berth": "丙泊位"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "released"
    assert body["settle_id"] == settle_id
    assert _count("ship_releases") == ships_before + 1
    assert client.get(f"/api/lots/{lot_id}", headers=h).json()["status"] == "released"
