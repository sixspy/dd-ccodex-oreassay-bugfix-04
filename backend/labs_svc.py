"""化验台档案。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list

router = APIRouter(prefix="/api/labs", tags=["labs"])


class BenchBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str
    location: str
    instrument: str
    status: str = "idle"
    note: str = ""


@router.get("")
def list_benches(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lab_benches ORDER BY id").fetchall()
        out = []
        for r in rows:
            item = row_to_dict(r)
            busy = conn.execute(
                "SELECT COUNT(*) c FROM assay_runs WHERE bench_id=? AND status='running'", (r["id"],)
            ).fetchone()["c"]
            item["running_assays"] = busy
            out.append(item)
        return out


@router.get("/{bench_id}")
def get_bench(bench_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        return row_to_dict(row)


@router.post("")
def upsert_bench(body: BenchBody, user=Depends(require_roles("admin"))):
    with connect() as conn:
        ex = conn.execute("SELECT id FROM lab_benches WHERE code=?", (body.code,)).fetchone()
        if ex:
            conn.execute(
                "UPDATE lab_benches SET name=?, location=?, instrument=?, status=?, note=? WHERE id=?",
                (body.name, body.location, body.instrument, body.status, body.note, ex["id"]),
            )
            audit(conn, user["username"], "lab.update", body.code, body.name)
            conn.commit()
            return get_bench(ex["id"], user)
        cur = conn.execute(
            "INSERT INTO lab_benches(code,name,location,instrument,status,note) VALUES(?,?,?,?,?,?)",
            (body.code, body.name, body.location, body.instrument, body.status, body.note),
        )
        audit(conn, user["username"], "lab.create", body.code, body.name)
        conn.commit()
        return get_bench(cur.lastrowid, user)


@router.post("/{bench_id}/calibrate")
def mark_calibrating(bench_id: int, user=Depends(require_roles("admin", "assayer"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM lab_benches WHERE id=?", (bench_id,)).fetchone()
        if not row:
            raise HTTPException(404, "化验台不存在")
        conn.execute("UPDATE lab_benches SET status='calibrating' WHERE id=?", (bench_id,))
        audit(conn, user["username"], "lab.calibrate", row["code"], "进入标定")
        conn.commit()
        return get_bench(bench_id, user)