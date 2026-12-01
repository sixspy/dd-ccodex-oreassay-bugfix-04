"""业务写路径策略 — 封样、品位证、扣湿、交割、发运。"""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from locks import (
    record_ship_release_deny,
    try_acquire,
    try_acquire_ship_release,
)


def require_lot_open(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM ore_lots WHERE id=?", (lot_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿批不存在")
    if row["status"] not in ("open", "assaying", "settling"):
        raise HTTPException(409, f"矿批状态为 {row['status']}，不可继续取样封样")
    return row


def require_sample_sealed(conn: sqlite3.Connection, sample_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sample_seals WHERE id=?", (sample_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿样不存在")
    if row["status"] != "sealed":
        raise HTTPException(409, "须先封样冻结方可出具正式品位证")
    return row


def count_official_certs(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) c FROM grade_certs WHERE cert_kind='official' AND status='active'"
    ).fetchone()["c"]


def require_moisture_locked(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM moisture_cuts WHERE lot_id=? AND status='locked' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先锁定扣湿系数方可回写交割吨位")
    return row


def require_official_grade(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT gc.* FROM grade_certs gc
        JOIN sample_seals ss ON ss.id = gc.sample_id
        WHERE ss.lot_id=? AND gc.cert_kind='official' AND gc.status='active'
        ORDER BY gc.id DESC LIMIT 1
        """,
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须有有效正式品位证方可交割")
    return row


def require_settle_posted(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    """吨账门卫：放行必须核到该矿批 status='posted' 的交割吨，缺记录或未 posted 一律拒。"""
    row = conn.execute(
        "SELECT * FROM settle_tonnes WHERE lot_id=? AND status='posted' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先回写 posted 交割吨位方可发运放行，禁止未账先放")
    return row


def ship_release_lock_key(lot_id: int) -> str:
    """并发位「放行吨检修锁」的资源键，按矿批串行化放行写路径。"""
    return f"lot:{lot_id}-ship-release"


def guard_ship_release(
    conn: sqlite3.Connection,
    lot_id: int,
    holder: str,
) -> str:
    """放行吨检修锁：事务内原子 CAS。败者留 deny 败痕后抛 409，不得写正式账。

    返回资源键，供调用方在提交后释放。
    """
    key = ship_release_lock_key(lot_id)
    if try_acquire_ship_release(conn, key, holder, "放行吨检修锁"):
        return key
    # 双路争用败者：deny 败痕独立短事务提交，确保随后业务回滚后败痕仍在。
    record_ship_release_deny(conn, key, holder, "争用失败：放行吨检修锁")
    conn.commit()
    raise HTTPException(409, f"写路径资源被占用：{key}")


def guard_write_path(
    conn: sqlite3.Connection,
    resource_key: str,
    holder: str,
    *,
    mandatory: bool = True,
    reason: str = "写路径守卫",
) -> bool:
    """通用写路径化验台锁（事件日志式），保留给非放行场景。"""
    if try_acquire(conn, resource_key, holder, reason):
        return True
    if mandatory:
        raise HTTPException(409, f"写路径资源被占用：{resource_key}")
    return False
