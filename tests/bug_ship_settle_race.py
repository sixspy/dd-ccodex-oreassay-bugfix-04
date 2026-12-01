"""跳吨账埋雷案 · 红栈三：放行吨检修锁的双路争用。

并发位「放行吨检修锁」：同一矿批的放行写路径须串行化。
双路争用的败者必须：
  1) 不产生正式 ship_releases；
  2) 不产生 ship.release 成功审计（不得成功审计）；
  3) 在 lock_events 锁表留下争用败痕。

压测标：race_bug_ship_settle（禁止跳过）。
独立建库、独立建链，刻意不复用功能测试夹具（修刻丁锚）。
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_PATH = ROOT / "data" / "test_bug_ship_settle_race.db"
if DB_PATH.exists():
    DB_PATH.unlink()

from app import app  # noqa: E402

pytestmark = pytest.mark.race_bug_ship_settle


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


def _post_full_chain(client, h, tag):
    """建链并回写 posted 交割吨，返回可放行的 (lot_id, settle_id)。"""
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-RACE-{tag}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 1500},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-RACE-{tag}", "lot_id": lot["id"], "weight_kg": 2.7},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-RACE-{tag}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete", headers=h, json={"cu_pct": 22.3}
    ).status_code == 200
    cert = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-RACE-{tag}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    ).json()
    mc = client.post(
        "/api/moisture",
        headers=h,
        json={"code": f"MC-RACE-{tag}", "lot_id": lot["id"], "cut_pct": 6.4},
    ).json()
    assert client.post(f"/api/moisture/{mc['id']}/lock", headers=h).status_code == 200
    posted = client.post(
        "/api/settle/post",
        headers=h,
        json={
            "code": f"ST-RACE-{tag}",
            "lot_id": lot["id"],
            "grade_cert_id": cert["id"],
            "moisture_cut_id": mc["id"],
        },
    )
    assert posted.status_code == 200, posted.text
    return lot["id"], posted.json()["id"]


def _lock_key(lot_id: int) -> str:
    return f"lot:{lot_id}-ship-release"


def _count(table, where="", args=()):
    with dbmod.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) c FROM {table} {where}", args).fetchone()["c"]


def test_loser_when_lock_preheld_writes_nothing_and_leaves_lock_trace(client):
    """确定性争用：他者已持「放行吨检修锁」，败者 409、零正式、零成功审计、锁表留痕。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, settle_id = _post_full_chain(client, h, f"{tag}-pre")
    key = _lock_key(lot_id)

    # 他者（admin）预先持有该矿批的放行吨检修锁。
    h_other = _auth(client, "admin", "admin123")
    acq = client.post(
        "/api/locks/acquire", headers=h_other, json={"resource_key": key, "reason": "他路在检"}
    )
    assert acq.status_code == 200, acq.text

    ships_before = _count("ship_releases")
    audits_before = _count("audit_logs", "WHERE action='ship.release'")
    denies_before = _count("lock_events", "WHERE resource_key=? AND action='deny'", (key,))

    r = client.post(
        "/api/ship/release",
        headers=h,
        json={"code": f"SH-RACE-PRE-{tag}", "lot_id": lot_id, "settle_id": settle_id},
    )
    assert r.status_code == 409, r.text

    # 败者不得成功审计、不得写正式发运。
    assert _count("ship_releases") == ships_before
    assert _count("audit_logs", "WHERE action='ship.release'") == audits_before
    # 痕留锁表：争用败痕可查。
    assert _count("lock_events", "WHERE resource_key=? AND action='deny'", (key,)) == denies_before + 1


def test_dual_workers_only_one_release_succeeds(client):
    """双工抢锁：两线程同窗并发放行同一矿批，恰一成一败，正式发运恰增一。"""
    h = _auth(client)
    tag = _new_tag()
    lot_id, settle_id = _post_full_chain(client, h, f"{tag}-dual")
    key = _lock_key(lot_id)

    ships_before = _count("ship_releases")
    release_audits_before = _count("audit_logs", "WHERE action='ship.release'")

    barrier = threading.Barrier(2)
    results: dict[str, int] = {}
    errors: dict[str, str] = {}

    def worker(name: str, code: str) -> None:
        try:
            local = TestClient(app)
            hh = _auth(local, "assayer", "assay123")
            barrier.wait(timeout=10)
            rr = local.post(
                "/api/ship/release",
                headers=hh,
                json={"code": code, "lot_id": lot_id, "settle_id": settle_id},
            )
            results[name] = rr.status_code
        except Exception as exc:  # pragma: no cover - 仅用于暴露线程内失败
            errors[name] = repr(exc)

    code1, code2 = f"SH-RACE-D1-{tag}", f"SH-RACE-D2-{tag}"
    t1 = threading.Thread(target=worker, args=("w1", code1))
    t2 = threading.Thread(target=worker, args=("w2", code2))
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)

    assert not errors, errors
    assert set(results.values()) == {200, 409}, results

    # 正式发运恰增一；成功审计恰一条；败者留锁表败痕。
    assert _count("ship_releases", "WHERE lot_id=?", (lot_id,)) == 1
    assert _count("ship_releases") == ships_before + 1
    assert _count("audit_logs", "WHERE action='ship.release'") == release_audits_before + 1
    assert _count("lock_events", "WHERE resource_key=? AND action='deny'", (key,)) >= 1

    # 败者单号绝无正式落账。
    loser_code = code2 if results["w1"] == 200 else code1
    assert _count("ship_releases", "WHERE code=?", (loser_code,)) == 0
