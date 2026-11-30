"""矿批台账。"""
from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change

router = APIRouter(prefix="/api/lots", tags=["lots"])


class LotBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    mine_id: int
    ore_kind: str
    gross_tonnes: float
    note: str = ""


@router.get("")
def list_lots(
    user=Depends(current_user),
    mine_id: int | None = Query(None),
    status: str | None = Query(None),
):
    with connect() as conn:
        q = "SELECT l.*, m.name mine_name FROM ore_lots l JOIN mines m ON m.id=l.mine_id WHERE 1=1"
        args: list = []
        if mine_id:
            q += " AND l.mine_id=?"
            args.append(mine_id)
        if status:
            q += " AND l.status=?"
            args.append(status)
        q += " ORDER BY l.id DESC"
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/{lot_id}")
def get_lot(lot_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            "SELECT l.*, m.name mine_name FROM ore_lots l JOIN mines m ON m.id=l.mine_id WHERE l.id=?",
            (lot_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "矿批不存在")
        return row_to_dict(row)


@router.post("")
def create_lot(body: LotBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        mine = conn.execute("SELECT id FROM mines WHERE id=?", (body.mine_id,)).fetchone()
        if not mine:
            raise HTTPException(404, "矿山不存在")
        if conn.execute("SELECT id FROM ore_lots WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "矿批号重复")
        cur = conn.execute(
            "INSERT INTO ore_lots(code,mine_id,ore_kind,gross_tonnes,status,sampled_at,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (body.code, body.mine_id, body.ore_kind, body.gross_tonnes, "open", time.time(), body.note),
        )
        lid = cur.lastrowid
        audit(conn, user["username"], "lot.create", body.code, f"{body.gross_tonnes}t")
        record_change(conn, "ore_lots", lid, "status", "", "open", user["username"])
        conn.commit()
        return get_lot(lid, user)


@router.post("/{lot_id}/mark-assaying")
def mark_assaying(lot_id: int, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM ore_lots WHERE id=?", (lot_id,)).fetchone()
        if not row:
            raise HTTPException(404, "矿批不存在")
        if row["status"] != "open":
            raise HTTPException(409, "仅开放矿批可进入化验中")
        conn.execute("UPDATE ore_lots SET status='assaying' WHERE id=?", (lot_id,))
        record_change(conn, "ore_lots", lot_id, "status", row["status"], "assaying", user["username"])
        audit(conn, user["username"], "lot.assaying", row["code"], "进入化验")
        conn.commit()
        return get_lot(lot_id, user)