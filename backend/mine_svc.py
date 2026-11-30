"""矿山主数据。"""
from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change

router = APIRouter(prefix="/api/mines", tags=["mines"])


class MineBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str
    region: str
    ore_kind: str
    capacity_tpy: float = 0
    status: str = "active"
    note: str = ""


@router.get("")
def list_mines(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(conn.execute("SELECT * FROM mines ORDER BY id").fetchall())


@router.get("/{mine_id}")
def get_mine(mine_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM mines WHERE id=?", (mine_id,)).fetchone()
        if not row:
            raise HTTPException(404, "矿山不存在")
        return row_to_dict(row)


@router.post("")
def create_mine(body: MineBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        dup = conn.execute("SELECT id FROM mines WHERE code=?", (body.code,)).fetchone()
        if dup:
            raise HTTPException(409, "矿山编码已存在")
        cur = conn.execute(
            "INSERT INTO mines(code,name,region,ore_kind,capacity_tpy,status,note) VALUES(?,?,?,?,?,?,?)",
            (
                body.code,
                body.name,
                body.region,
                body.ore_kind,
                body.capacity_tpy,
                body.status,
                body.note,
            ),
        )
        mid = cur.lastrowid
        audit(conn, user["username"], "mine.create", body.code, body.name)
        record_change(conn, "mines", mid, "status", "", body.status, user["username"])
        conn.commit()
        return get_mine(mid, user)


@router.post("/{mine_id}/suspend")
def suspend_mine(mine_id: int, user=Depends(require_roles("admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM mines WHERE id=?", (mine_id,)).fetchone()
        if not row:
            raise HTTPException(404, "矿山不存在")
        conn.execute("UPDATE mines SET status='suspended' WHERE id=?", (mine_id,))
        record_change(conn, "mines", mine_id, "status", row["status"], "suspended", user["username"])
        audit(conn, user["username"], "mine.suspend", row["code"], "暂停供矿")
        conn.commit()
        return {"ok": True, "id": mine_id, "status": "suspended"}