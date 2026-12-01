"""化验台资源争用锁 — lock_events 表。"""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user, require_roles
from db import audit, connect, rows_to_list

router = APIRouter(prefix="/api/locks", tags=["locks"])

# 进程内随机前缀 + 连接对象 id，唯一标识一个数据库连接的持锁身份。
_PROCESS_TOKEN = os.urandom(8).hex()


def owner_token(conn) -> str:
    return f"{_PROCESS_TOKEN}:{id(conn)}"


class LockBody(BaseModel):
    resource_key: str
    reason: str = ""


def _holder(conn, resource_key: str) -> str | None:
    row = conn.execute(
        """
        SELECT holder FROM lock_events
        WHERE resource_key=? AND action='acquire'
        AND id > COALESCE(
          (SELECT MAX(id) FROM lock_events WHERE resource_key=? AND action='release'), 0
        )
        ORDER BY id DESC LIMIT 1
        """,
        (resource_key, resource_key),
    ).fetchone()
    return row["holder"] if row else None


def try_acquire(conn, resource_key: str, holder: str, reason: str = "") -> bool:
    existing = _holder(conn, resource_key)
    if existing and existing != holder:
        return False
    if existing:
        return True
    code = f"LK-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (code, resource_key, holder, "acquire", reason, time.time()),
    )
    return True


def release(conn, resource_key: str, holder: str | None = None) -> None:
    cur = _holder(conn, resource_key)
    if not cur:
        return
    if holder and cur != holder:
        raise HTTPException(409, "仅持有者方可释放")
    code = f"LKR-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (code, resource_key, holder or cur, "release", "", time.time()),
    )


def try_acquire_ship_release(conn, resource_key: str, holder: str, reason: str) -> bool:
    """事务内原子 CAS：resource_key 唯一，仅同一连接（owner_token）可重入。

    须在已开启的写事务（BEGIN IMMEDIATE）内调用，靠 PRIMARY KEY 把
    双路争用串行化；同账号的不同连接视为不同持锁者，必须互斥。
    """
    token = owner_token(conn)
    row = conn.execute(
        "SELECT holder, owner_token FROM ship_release_locks WHERE resource_key=?",
        (resource_key,),
    ).fetchone()
    if row:
        return row["owner_token"] == token
    conn.execute(
        "INSERT INTO ship_release_locks(resource_key,holder,owner_token,reason,created_at) "
        "VALUES(?,?,?,?,?)",
        (resource_key, holder, token, reason, time.time()),
    )
    code = f"LKA-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (code, resource_key, holder, "acquire", reason, time.time()),
    )
    return True


def record_ship_release_deny(conn, resource_key: str, holder: str, reason: str) -> None:
    """争用败者痕留 lock_events（action='deny'），与正式账同事务留痕。"""
    code = f"LKD-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (code, resource_key, holder, "deny", reason, time.time()),
    )


def release_ship_release_lock(conn, resource_key: str, holder: str) -> None:
    """仅同连接持锁者可释放原子锁并写 release 事件。"""
    token = owner_token(conn)
    row = conn.execute(
        "SELECT holder, owner_token FROM ship_release_locks WHERE resource_key=?",
        (resource_key,),
    ).fetchone()
    if not row or row["owner_token"] != token:
        return
    conn.execute("DELETE FROM ship_release_locks WHERE resource_key=?", (resource_key,))
    code = f"LKR-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}"
    conn.execute(
        "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (code, resource_key, holder, "release", "放行吨检修锁释放", time.time()),
    )


@router.get("")
def list_lock_events(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(
            conn.execute("SELECT * FROM lock_events ORDER BY id DESC LIMIT 200").fetchall()
        )


@router.get("/active")
def list_active(user=Depends(current_user)):
    with connect() as conn:
        keys = conn.execute(
            "SELECT DISTINCT resource_key FROM lock_events"
        ).fetchall()
        out = []
        for k in keys:
            h = _holder(conn, k["resource_key"])
            if h:
                out.append({"resource_key": k["resource_key"], "holder": h})
        return out


def _is_ship_release_key(resource_key: str) -> bool:
    return resource_key.endswith("-ship-release")


@router.post("/acquire")
def acquire_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _is_ship_release_key(body.resource_key):
            # 放行吨检修锁走原子持锁表，保证与放行写路径同一互斥口径。
            if not try_acquire_ship_release(
                conn, body.resource_key, user["username"], body.reason or "放行吨检修锁"
            ):
                row = conn.execute(
                    "SELECT holder FROM ship_release_locks WHERE resource_key=?",
                    (body.resource_key,),
                ).fetchone()
                conn.rollback()
                raise HTTPException(
                    409, f"放行吨检修锁占用中：{row['holder'] if row else '未知'}"
                )
        else:
            ok = try_acquire(conn, body.resource_key, user["username"], body.reason)
            if not ok:
                row = conn.execute(
                    """
                    SELECT holder FROM lock_events
                    WHERE resource_key=? AND action='acquire'
                    ORDER BY id DESC LIMIT 1
                    """,
                    (body.resource_key,),
                ).fetchone()
                conn.rollback()
                raise HTTPException(409, f"化验台占用中：{row['holder'] if row else '未知'}")
        audit(conn, user["username"], "lock.acquire", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True, "resource_key": body.resource_key}


@router.post("/release")
def release_lock(body: LockBody, user=Depends(require_roles("assayer", "admin"))):
    with connect() as conn:
        if _is_ship_release_key(body.resource_key):
            conn.execute("BEGIN IMMEDIATE")
            release_ship_release_lock(conn, body.resource_key, user["username"])
        else:
            release(conn, body.resource_key, user["username"])
        audit(conn, user["username"], "lock.release", body.resource_key, body.reason)
        conn.commit()
        return {"ok": True}