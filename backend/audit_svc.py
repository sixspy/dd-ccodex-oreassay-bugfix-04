"""审计日志只读与跨账对账。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])

# 账实漂移口径：已 released 的发运，其同源交割吨缺失或非 posted，即跳吨账。
_DRIFT_SQL = """
SELECT sr.id AS ship_id, sr.code AS ship_code, sr.lot_id, l.code AS lot_code,
       sr.settle_id,
       CASE WHEN st.id IS NULL THEN 'missing' ELSE st.status END AS settle_status,
       l.status AS lot_status, sr.released_by, sr.released_at
FROM ship_releases sr
JOIN ore_lots l ON l.id = sr.lot_id
LEFT JOIN settle_tonnes st ON st.id = sr.settle_id
WHERE sr.status = 'released' AND (st.id IS NULL OR st.status != 'posted')
ORDER BY sr.id
"""


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/reconcile/ship-settle")
def reconcile_ship_settle(user=Depends(current_user)):
    """跨发运/交割吨/矿批三账联查跳吨账漂移，逐笔带齐三账键定位。"""
    with connect() as conn:
        drifts = rows_to_list(conn.execute(_DRIFT_SQL).fetchall())
        return {
            "drift_count": len(drifts),
            "drifts": drifts,
        }
