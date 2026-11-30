"""扣湿系数。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change

router = APIRouter(prefix="/api/moisture", tags=["moisture"])


class MoistureBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    lot_id: int
    cut_pct: float
    note: str = ""


@router.get("")
def list_moisture(user=Depends(current_user), lot_id: int | None = Query(None)):
    with connect() as conn:
        q = (
            "SELECT m.*, l.code lot_code FROM moisture_cuts m "
            "JOIN ore_lots l ON l.id=m.lot_id WHERE 1=1"
        )
        args: list = []
        if lot_id:
            q += " AND m.lot_id=?"
            args.append(lot_id)
        q += " ORDER BY m.id DESC"
        return rows_to_list(conn.execute(q, args).fetchall())


@router.post("")
def create_moisture_draft(body: MoistureBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        lot = conn.execute("SELECT * FROM ore_lots WHERE id=?", (body.lot_id,)).fetchone()
        if not lot:
            raise HTTPException(404, "矿批不存在")
        if conn.execute("SELECT id FROM moisture_cuts WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "扣湿单号重复")
        cur = conn.execute(
            "INSERT INTO moisture_cuts(code,lot_id,status,cut_pct,note) VALUES(?,?,?,?,?)",
            (body.code, body.lot_id, "draft", body.cut_pct, body.note),
        )
        mid = cur.lastrowid
        audit(conn, user["username"], "moisture.draft", body.code, f"{body.cut_pct}%")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM moisture_cuts WHERE id=?", (mid,)).fetchone())


@router.post("/{cut_id}/lock")
def lock_moisture(cut_id: int, user=Depends(require_roles("assayer", "admin"))):
    """draft→locked。"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM moisture_cuts WHERE id=?", (cut_id,)).fetchone()
        if not row:
            raise HTTPException(404, "扣湿单不存在")
        if row["status"] != "draft":
            raise HTTPException(409, "仅草稿可锁定")
        now = time.time()
        conn.execute(
            "UPDATE moisture_cuts SET status='locked', locked_at=?, locked_by=? WHERE id=?",
            (now, user["username"], cut_id),
        )
        record_change(conn, "moisture_cuts", cut_id, "status", "draft", "locked", user["username"])
        audit(conn, user["username"], "moisture.lock", row["code"], "扣湿锁定")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM moisture_cuts WHERE id=?", (cut_id,)).fetchone())