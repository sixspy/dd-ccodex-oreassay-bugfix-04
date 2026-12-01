"""SQLite 初始化与矿业夹具种子。"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from models import DOMAIN, PRODUCT_NAME, SKELETON, SUB_DIRECTION, USERS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB_PATH = DATA / "app.db"
# 测试可注入按连接解析的库路径，避免多测试模块共享模块级 DB_PATH 互相覆盖。
DB_PATH_RESOLVER = None
FIXTURES = ROOT / "fixtures"
FRONTEND = ROOT / "frontend"

PRODUCT_META = {
    "name": PRODUCT_NAME,
    "skeleton": SKELETON,
    "domain": DOMAIN,
    "sub": SUB_DIRECTION,
}


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    path = DB_PATH_RESOLVER() if DB_PATH_RESOLVER else DB_PATH
    conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    # 并发写争用时等待写锁而非立即抛 database is locked（放行吨检修锁同窗串行化）。
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS mines(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  region TEXT NOT NULL,
  ore_kind TEXT NOT NULL,
  capacity_tpy REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ore_lots(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  mine_id INTEGER NOT NULL REFERENCES mines(id),
  ore_kind TEXT NOT NULL,
  gross_tonnes REAL NOT NULL,
  status TEXT NOT NULL,
  sampled_at REAL,
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sample_seals(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  lot_id INTEGER NOT NULL REFERENCES ore_lots(id),
  status TEXT NOT NULL,
  weight_kg REAL NOT NULL,
  taken_at REAL NOT NULL,
  sealed_at REAL,
  sealed_by TEXT,
  bench_label TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lab_benches(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  location TEXT NOT NULL,
  instrument TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS assay_runs(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  sample_id INTEGER NOT NULL REFERENCES sample_seals(id),
  bench_id INTEGER REFERENCES lab_benches(id),
  status TEXT NOT NULL,
  cu_pct REAL,
  fe_pct REAL,
  au_gpt REAL,
  s_pct REAL,
  started_at REAL,
  finished_at REAL,
  operator TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS grade_certs(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  sample_id INTEGER NOT NULL REFERENCES sample_seals(id),
  assay_run_id INTEGER REFERENCES assay_runs(id),
  cert_kind TEXT NOT NULL,
  status TEXT NOT NULL,
  cu_grade REAL NOT NULL DEFAULT 0,
  fe_grade REAL NOT NULL DEFAULT 0,
  au_grade REAL NOT NULL DEFAULT 0,
  issued_at REAL,
  issued_by TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS moisture_cuts(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  lot_id INTEGER NOT NULL REFERENCES ore_lots(id),
  status TEXT NOT NULL,
  cut_pct REAL NOT NULL DEFAULT 0,
  locked_at REAL,
  locked_by TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settle_tonnes(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  lot_id INTEGER NOT NULL REFERENCES ore_lots(id),
  grade_cert_id INTEGER NOT NULL REFERENCES grade_certs(id),
  moisture_cut_id INTEGER NOT NULL REFERENCES moisture_cuts(id),
  dry_tonnes REAL NOT NULL DEFAULT 0,
  payable_cu_t REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  posted_at REAL,
  posted_by TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS reject_reasays(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  sample_id INTEGER NOT NULL REFERENCES sample_seals(id),
  voided_cert_id INTEGER REFERENCES grade_certs(id),
  reason TEXT NOT NULL,
  status TEXT NOT NULL,
  opened_at REAL NOT NULL,
  opened_by TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ship_releases(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  lot_id INTEGER NOT NULL REFERENCES ore_lots(id),
  settle_id INTEGER NOT NULL REFERENCES settle_tonnes(id),
  status TEXT NOT NULL,
  released_at REAL,
  released_by TEXT NOT NULL DEFAULT '',
  berth TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audit_logs(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  target TEXT NOT NULL,
  detail TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lock_events(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  resource_key TEXT NOT NULL,
  holder TEXT NOT NULL,
  action TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);
-- 放行吨检修锁：同一资源键至多一行活跃持锁，靠 PRIMARY KEY 在写事务内原子互斥。
-- holder 记账号（审计/败痕用），owner_token 记连接级持锁者（区分同账号的并发连接）。
CREATE TABLE IF NOT EXISTS ship_release_locks(
  resource_key TEXT PRIMARY KEY,
  holder TEXT NOT NULL,
  owner_token TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS change_history(
  id INTEGER PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id INTEGER NOT NULL,
  field_name TEXT NOT NULL,
  old_value TEXT NOT NULL,
  new_value TEXT NOT NULL,
  actor TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  role TEXT NOT NULL,
  created_at REAL NOT NULL
);
"""


def _load_json(name: str):
    path = FIXTURES / name
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def record_change(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int,
    field_name: str,
    old_value: str,
    new_value: str,
    actor: str,
) -> None:
    conn.execute(
        "INSERT INTO change_history(entity_type,entity_id,field_name,old_value,new_value,actor,created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (entity_type, entity_id, field_name, old_value, new_value, actor, time.time()),
    )


def seed(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) c FROM mines").fetchone()["c"] > 0:
        return
    now = time.time()
    anchor = 1732800000.0

    def _t(v):
        if v is None:
            return None
        return now + (float(v) - anchor)

    for row in _load_json("mines.json"):
        conn.execute(
            "INSERT INTO mines(code,name,region,ore_kind,capacity_tpy,status,note) VALUES(?,?,?,?,?,?,?)",
            (
                row["code"],
                row["name"],
                row["region"],
                row["ore_kind"],
                row.get("capacity_tpy", 0),
                row["status"],
                row.get("note", ""),
            ),
        )
    for row in _load_json("ore_lots.json"):
        conn.execute(
            "INSERT INTO ore_lots(code,mine_id,ore_kind,gross_tonnes,status,sampled_at,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                row["code"],
                row["mine_id"],
                row["ore_kind"],
                row["gross_tonnes"],
                row["status"],
                _t(row.get("sampled_at")),
                row.get("note", ""),
            ),
        )
    for row in _load_json("lab_benches.json"):
        conn.execute(
            "INSERT INTO lab_benches(code,name,location,instrument,status,note) VALUES(?,?,?,?,?,?)",
            (
                row["code"],
                row["name"],
                row["location"],
                row["instrument"],
                row["status"],
                row.get("note", ""),
            ),
        )
    for row in _load_json("sample_seals.json"):
        conn.execute(
            "INSERT INTO sample_seals(code,lot_id,status,weight_kg,taken_at,sealed_at,sealed_by,bench_label,note) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["lot_id"],
                row["status"],
                row["weight_kg"],
                _t(row.get("taken_at", anchor)),
                _t(row.get("sealed_at")),
                row.get("sealed_by"),
                row.get("bench_label", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("assay_runs.json"):
        conn.execute(
            "INSERT INTO assay_runs(code,sample_id,bench_id,status,cu_pct,fe_pct,au_gpt,s_pct,"
            "started_at,finished_at,operator,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["sample_id"],
                row.get("bench_id"),
                row["status"],
                row.get("cu_pct"),
                row.get("fe_pct"),
                row.get("au_gpt"),
                row.get("s_pct"),
                _t(row.get("started_at")),
                _t(row.get("finished_at")),
                row.get("operator", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("grade_certs.json"):
        conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["sample_id"],
                row.get("assay_run_id"),
                row["cert_kind"],
                row["status"],
                row.get("cu_grade", 0),
                row.get("fe_grade", 0),
                row.get("au_grade", 0),
                _t(row.get("issued_at")),
                row.get("issued_by", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("moisture_cuts.json"):
        conn.execute(
            "INSERT INTO moisture_cuts(code,lot_id,status,cut_pct,locked_at,locked_by,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                row["code"],
                row["lot_id"],
                row["status"],
                row.get("cut_pct", 0),
                _t(row.get("locked_at")),
                row.get("locked_by", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("settle_tonnes.json"):
        conn.execute(
            "INSERT INTO settle_tonnes(code,lot_id,grade_cert_id,moisture_cut_id,dry_tonnes,payable_cu_t,"
            "status,posted_at,posted_by,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["lot_id"],
                row["grade_cert_id"],
                row["moisture_cut_id"],
                row.get("dry_tonnes", 0),
                row.get("payable_cu_t", 0),
                row["status"],
                _t(row.get("posted_at")),
                row.get("posted_by", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("reject_reasays.json"):
        conn.execute(
            "INSERT INTO reject_reasays(code,sample_id,voided_cert_id,reason,status,opened_at,opened_by,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["sample_id"],
                row.get("voided_cert_id"),
                row["reason"],
                row["status"],
                _t(row.get("opened_at", anchor)),
                row.get("opened_by", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("ship_releases.json"):
        conn.execute(
            "INSERT INTO ship_releases(code,lot_id,settle_id,status,released_at,released_by,berth,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                row["code"],
                row["lot_id"],
                row["settle_id"],
                row["status"],
                _t(row.get("released_at")),
                row.get("released_by", ""),
                row.get("berth", ""),
                row.get("note", ""),
            ),
        )
    for row in _load_json("audit_logs.json"):
        conn.execute(
            "INSERT INTO audit_logs(code,actor,action,target,detail,created_at) VALUES(?,?,?,?,?,?)",
            (
                row["code"],
                row["actor"],
                row["action"],
                row["target"],
                row["detail"],
                _t(row.get("created_at", anchor)),
            ),
        )
    for row in _load_json("lock_events.json"):
        conn.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) VALUES(?,?,?,?,?,?)",
            (
                row["code"],
                row["resource_key"],
                row["holder"],
                row["action"],
                row.get("reason", ""),
                _t(row.get("created_at", anchor)),
            ),
        )
    for row in _load_json("change_history.json"):
        conn.execute(
            "INSERT INTO change_history(entity_type,entity_id,field_name,old_value,new_value,actor,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                row["entity_type"],
                row["entity_id"],
                row["field_name"],
                row["old_value"],
                row["new_value"],
                row["actor"],
                _t(row.get("created_at", anchor)),
            ),
        )
    conn.commit()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        seed(conn)


def row_to_dict(row: sqlite3.Row | None):
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def rows_to_list(rows) -> list:
    return [row_to_dict(r) for r in rows]


def audit(conn: sqlite3.Connection, actor: str, action: str, target: str, detail: str) -> None:
    code = f"AUD-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(3).hex()}"
    conn.execute(
        "INSERT INTO audit_logs(code,actor,action,target,detail,created_at) VALUES(?,?,?,?,?,?)",
        (code, actor, action, target, detail, time.time()),
    )


def require_users():
    return USERS