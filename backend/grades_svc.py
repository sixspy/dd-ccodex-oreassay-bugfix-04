"""品位证出具。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from policies import count_official_certs, require_sample_sealed

router = APIRouter(prefix="/api/grades", tags=["grades"])

# H3 备择：影子品位草案升正路径可在后续实现；当前强制未封样零增正式证。


class GradeBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    assay_run_id: int
    cu_grade: float = 0
    fe_grade: float = 0
    au_grade: float = 0
    note: str = ""


@router.get("")
def list_grades(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute(
                "SELECT g.*, s.code sample_code FROM grade_certs g "
                "JOIN sample_seals s ON s.id=g.sample_id ORDER BY g.id DESC"
            ).fetchall()
        )


@router.get("/{cert_id}")
def get_grade(cert_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM grade_certs WHERE id=?", (cert_id,)).fetchone()
        if not row:
            raise HTTPException(404, "品位证不存在")
        return row_to_dict(row)


@router.post("/official")
def issue_grade_cert(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """未封样则正式品位证行数不得增加。"""
    with connect() as conn:
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        before = count_official_certs(conn)
        if sample["status"] != "sealed":
            after = count_official_certs(conn)
            if after != before:
                conn.rollback()
                raise HTTPException(500, "正式证计数异常")
            raise HTTPException(409, "须先封样冻结方可出具正式品位证")
        assay = conn.execute("SELECT * FROM assay_runs WHERE id=?", (body.assay_run_id,)).fetchone()
        if not assay or assay["sample_id"] != body.sample_id:
            raise HTTPException(404, "化验单与样品不匹配")
        if assay["status"] != "completed":
            raise HTTPException(409, "化验未完成")
        if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "证号重复")
        cu = body.cu_grade if body.cu_grade else (assay["cu_pct"] or 0)
        fe = body.fe_grade if body.fe_grade else (assay["fe_pct"] or 0)
        au = body.au_grade if body.au_grade else (assay["au_gpt"] or 0)
        cur = conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.sample_id,
                body.assay_run_id,
                "official",
                "active",
                cu,
                fe,
                au,
                time.time(),
                user["username"],
                body.note,
            ),
        )
        cid = cur.lastrowid
        after = count_official_certs(conn)
        if after != before + 1:
            conn.rollback()
            raise HTTPException(500, "正式证写入失败")
        audit(conn, user["username"], "grade.official", body.code, f"Cu {cu}%")
        record_change(conn, "grade_certs", cid, "cert_kind", "", "official", user["username"])
        conn.commit()
        return get_grade(cid, user)


@router.post("/shadow")
def draft_shadow_grade(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """影子草案：允许未封样录入，不计入正式交割口径。"""
    with connect() as conn:
        if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "证号重复")
        cur = conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.sample_id,
                body.assay_run_id,
                "shadow",
                "active",
                body.cu_grade,
                body.fe_grade,
                body.au_grade,
                time.time(),
                user["username"],
                body.note,
            ),
        )
        conn.commit()
        return get_grade(cur.lastrowid, user)