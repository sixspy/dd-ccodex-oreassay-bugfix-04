"""交割吨位回写。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from policies import require_moisture_locked, require_official_grade

router = APIRouter(prefix="/api/settle", tags=["settle"])


class SettleBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    lot_id: int
    grade_cert_id: int
    moisture_cut_id: int
    note: str = ""


@router.get("")
def list_settle(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute(
                "SELECT st.*, l.code lot_code FROM settle_tonnes st "
                "JOIN ore_lots l ON l.id=st.lot_id ORDER BY st.id DESC"
            ).fetchall()
        )


@router.post("/post")
def post_settle_tonnes(body: SettleBody, user=Depends(require_roles("assayer", "admin"))):
    """须扣湿已锁且存在正式品位证，否则拒写。"""
    with connect() as conn:
        lot = conn.execute("SELECT * FROM ore_lots WHERE id=?", (body.lot_id,)).fetchone()
        if not lot:
            raise HTTPException(404, "矿批不存在")
        mc = conn.execute(
            "SELECT * FROM moisture_cuts WHERE id=? AND lot_id=?", (body.moisture_cut_id, body.lot_id)
        ).fetchone()
        if not mc or mc["status"] != "locked":
            require_moisture_locked(conn, body.lot_id)
        cert = conn.execute("SELECT * FROM grade_certs WHERE id=?", (body.grade_cert_id,)).fetchone()
        if not cert or cert["cert_kind"] != "official" or cert["status"] != "active":
            require_official_grade(conn, body.lot_id)
        if conn.execute("SELECT id FROM settle_tonnes WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "交割单号重复")
        dry = lot["gross_tonnes"] * (1 - mc["cut_pct"] / 100.0)
        payable_cu = dry * (cert["cu_grade"] / 100.0)
        cur = conn.execute(
            "INSERT INTO settle_tonnes(code,lot_id,grade_cert_id,moisture_cut_id,dry_tonnes,payable_cu_t,"
            "status,posted_at,posted_by,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.lot_id,
                body.grade_cert_id,
                body.moisture_cut_id,
                dry,
                payable_cu,
                "posted",
                time.time(),
                user["username"],
                body.note,
            ),
        )
        sid = cur.lastrowid
        conn.execute("UPDATE ore_lots SET status='settling' WHERE id=?", (body.lot_id,))
        record_change(conn, "settle_tonnes", sid, "status", "", "posted", user["username"])
        audit(conn, user["username"], "settle.post", body.code, f"干吨 {dry:.2f}")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM settle_tonnes WHERE id=?", (sid,)).fetchone())