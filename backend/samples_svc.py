"""取样封样。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from policies import require_lot_open

router = APIRouter(prefix="/api/samples", tags=["samples"])


class SampleBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    lot_id: int
    weight_kg: float
    bench_label: str = ""
    note: str = ""


@router.get("")
def list_samples(
    user=Depends(current_user),
    lot_id: int | None = Query(None),
    status: str | None = Query(None),
):
    with connect() as conn:
        q = (
            "SELECT s.*, l.code lot_code FROM sample_seals s "
            "JOIN ore_lots l ON l.id=s.lot_id WHERE 1=1"
        )
        args: list = []
        if lot_id:
            q += " AND s.lot_id=?"
            args.append(lot_id)
        if status:
            q += " AND s.status=?"
            args.append(status)
        q += " ORDER BY s.id DESC"
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/{sample_id}")
def get_sample(sample_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            "SELECT s.*, l.code lot_code FROM sample_seals s "
            "JOIN ore_lots l ON l.id=s.lot_id WHERE s.id=?",
            (sample_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "矿样不存在")
        return row_to_dict(row)


@router.post("")
def register_sample(body: SampleBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        require_lot_open(conn, body.lot_id)
        if conn.execute("SELECT id FROM sample_seals WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "样品号重复")
        cur = conn.execute(
            "INSERT INTO sample_seals(code,lot_id,status,weight_kg,taken_at,bench_label,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (body.code, body.lot_id, "draft", body.weight_kg, time.time(), body.bench_label, body.note),
        )
        sid = cur.lastrowid
        audit(conn, user["username"], "sample.register", body.code, f"{body.weight_kg}kg")
        record_change(conn, "sample_seals", sid, "status", "", "draft", user["username"])
        conn.commit()
        return get_sample(sid, user)


@router.post("/{sample_id}/seal")
def seal_sample(sample_id: int, user=Depends(require_roles("assayer", "admin"))):
    """draft→sealed 设置 sealed_at；矿批须为开放态。"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM sample_seals WHERE id=?", (sample_id,)).fetchone()
        if not row:
            raise HTTPException(404, "矿样不存在")
        if row["status"] != "draft":
            raise HTTPException(409, "仅草稿样可封样")
        require_lot_open(conn, row["lot_id"])
        now = time.time()
        conn.execute(
            "UPDATE sample_seals SET status='sealed', sealed_at=?, sealed_by=? WHERE id=?",
            (now, user["username"], sample_id),
        )
        record_change(conn, "sample_seals", sample_id, "status", "draft", "sealed", user["username"])
        audit(conn, user["username"], "sample.seal", row["code"], "封样冻结")
        conn.commit()
        return get_sample(sample_id, user)