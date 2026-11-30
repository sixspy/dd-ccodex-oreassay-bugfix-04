"""化验批次。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change

router = APIRouter(prefix="/api/assays", tags=["assays"])


class AssayBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    bench_id: int
    note: str = ""


class AssayResultBody(BaseModel):
    cu_pct: float | None = None
    fe_pct: float | None = None
    au_gpt: float | None = None
    s_pct: float | None = None
    note: str = ""


@router.get("")
def list_assays(user=Depends(current_user), sample_id: int | None = Query(None)):
    with connect() as conn:
        q = (
            "SELECT a.*, s.code sample_code, b.name bench_name FROM assay_runs a "
            "JOIN sample_seals s ON s.id=a.sample_id "
            "LEFT JOIN lab_benches b ON b.id=a.bench_id WHERE 1=1"
        )
        args: list = []
        if sample_id:
            q += " AND a.sample_id=?"
            args.append(sample_id)
        q += " ORDER BY a.id DESC"
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/{assay_id}")
def get_assay(assay_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM assay_runs WHERE id=?", (assay_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验单不存在")
        return row_to_dict(row)


@router.post("")
def start_assay(body: AssayBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        bench = conn.execute("SELECT * FROM lab_benches WHERE id=?", (body.bench_id,)).fetchone()
        if not bench:
            raise HTTPException(404, "化验台不存在")
        if conn.execute("SELECT id FROM assay_runs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "化验编号重复")
        cur = conn.execute(
            "INSERT INTO assay_runs(code,sample_id,bench_id,status,started_at,operator,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (body.code, body.sample_id, body.bench_id, "running", time.time(), user["username"], body.note),
        )
        aid = cur.lastrowid
        audit(conn, user["username"], "assay.start", body.code, bench["name"])
        record_change(conn, "assay_runs", aid, "status", "", "running", user["username"])
        conn.commit()
        return get_assay(aid, user)


@router.post("/{assay_id}/complete")
def complete_assay(assay_id: int, body: AssayResultBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM assay_runs WHERE id=?", (assay_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验单不存在")
        if row["status"] != "running":
            raise HTTPException(409, "仅进行中的化验可完成")
        conn.execute(
            "UPDATE assay_runs SET status='completed', cu_pct=?, fe_pct=?, au_gpt=?, s_pct=?, "
            "finished_at=? WHERE id=?",
            (body.cu_pct, body.fe_pct, body.au_gpt, body.s_pct, time.time(), assay_id),
        )
        record_change(conn, "assay_runs", assay_id, "status", row["status"], "completed", user["username"])
        audit(conn, user["username"], "assay.complete", row["code"], body.note or "录入品位")
        conn.commit()
        return get_assay(assay_id, user)