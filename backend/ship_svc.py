"""发运放行。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from locks import release_ship_release_lock
from policies import guard_ship_release, require_settle_posted

router = APIRouter(prefix="/api/ship", tags=["ship"])


class ShipBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    lot_id: int
    settle_id: int
    berth: str = ""
    note: str = ""


@router.get("")
def list_ship(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute(
                "SELECT sr.*, l.code lot_code, st.status settle_status "
                "FROM ship_releases sr "
                "JOIN ore_lots l ON l.id=sr.lot_id "
                "LEFT JOIN settle_tonnes st ON st.id=sr.settle_id "
                "ORDER BY sr.id DESC"
            ).fetchall()
        )


@router.post("/release")
def release_ship(body: ShipBody, user=Depends(require_roles("assayer", "admin"))):
    """甲路径：放行必核 posted 交割吨；跳吨整笔拒写回滚，正式放行零增、未账不得先放。

    并发位「放行吨检修锁」按矿批串行化（ship_release_locks 原子 CAS）：
    双路争用败者 409、零正式写入，deny 败痕独立提交留 lock_events；
    胜者放行后保留持锁，杜绝后到者排队二次成功。
    """
    holder = user["username"]
    with connect() as conn:
        # 同窗立即取写锁，保证「检锁→核吨→写正式账」原子串行。
        conn.execute("BEGIN IMMEDIATE")
        # 败者在此独立提交 deny 败痕并抛 409，尚未触碰任何正式账。
        key = guard_ship_release(conn, body.lot_id, holder)
        try:
            settle = conn.execute(
                "SELECT * FROM settle_tonnes WHERE id=? AND lot_id=? AND status='posted'",
                (body.settle_id, body.lot_id),
            ).fetchone()
            if not settle:
                # 吨账门卫回 hook：放行必核交割吨，禁止未账先放（缺记录或未 posted 均 409）。
                require_settle_posted(conn, body.lot_id)
            if conn.execute(
                "SELECT id FROM ship_releases WHERE code=?", (body.code,)
            ).fetchone():
                raise HTTPException(409, "放行单号重复")
            cur = conn.execute(
                "INSERT INTO ship_releases(code,lot_id,settle_id,status,released_at,released_by,berth,note) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    body.code,
                    body.lot_id,
                    body.settle_id,
                    "released",
                    time.time(),
                    holder,
                    body.berth,
                    body.note,
                ),
            )
            rid = cur.lastrowid
            conn.execute("UPDATE ore_lots SET status='released' WHERE id=?", (body.lot_id,))
            record_change(conn, "ship_releases", rid, "status", "", "released", holder)
            audit(conn, holder, "ship.release", body.code, body.berth or "泊位待填")
        except Exception:
            # 整笔拒写回滚：正式发运、矿批态、审计、变更史全部零增。
            conn.rollback()
            # 业务失败后释放本路持有的检修锁（独立短事务，避免占用资源）。
            with connect() as aux:
                release_ship_release_lock(aux, key, holder)
                aux.commit()
            raise
        # 原子提交：持锁行、正式发运、审计同生共死；提交后保留持锁以拒绝后到争用者。
        conn.commit()
        return row_to_dict(
            conn.execute("SELECT * FROM ship_releases WHERE id=?", (rid,)).fetchone()
        )
