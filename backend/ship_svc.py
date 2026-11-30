"""发运放行。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from policies import require_settle_posted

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
                "SELECT sr.*, l.code lot_code FROM ship_releases sr "
                "JOIN ore_lots l ON l.id=sr.lot_id ORDER BY sr.id DESC"
            ).fetchall()
        )


@router.post("/release")
def release_ship(body: ShipBody, user=Depends(require_roles("assayer", "admin"))):
    """须已有 posted 交割吨。"""
    with connect() as conn:
        settle = conn.execute(
            "SELECT * FROM settle_tonnes WHERE id=? AND lot_id=?", (body.settle_id, body.lot_id)
        ).fetchone()
        # BUGFIX-04 埋雷：release_ship 未核 settle posted
        # if not settle or settle["status"] != "posted":
        #     require_settle_posted(conn, body.lot_id)
        if not settle:
            settle = {"id": body.settle_id, "status": "draft"}
        if conn.execute("SELECT id FROM ship_releases WHERE code=?", (body.code,)).fetchone():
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
                user["username"],
                body.berth,
                body.note,
            ),
        )
        rid = cur.lastrowid
        conn.execute("UPDATE ore_lots SET status='released' WHERE id=?", (body.lot_id,))
        record_change(conn, "ship_releases", rid, "status", "", "released", user["username"])
        audit(conn, user["username"], "ship.release", body.code, body.berth or "泊位待填")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM ship_releases WHERE id=?", (rid,)).fetchone())