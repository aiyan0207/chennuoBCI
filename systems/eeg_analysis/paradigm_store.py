"""Editable flow drafts, append-only experiment plans and their assessments."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from fastapi import HTTPException

from .event_store import active_id as current_event_id
from .permissions import DRAFT_ROUTE, PARADIGM_ROUTES, RECOGNIZE_ROUTE


def backup_before(filename, version):
    # The migration connection holds BEGIN IMMEDIATE. Read committed data on a
    # separate connection so sqlite backup never waits on its own write transaction.
    path = Path(filename)
    target = path.with_name(f"{path.stem}-before-v{version}-{time.time_ns()}.sqlite3")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(target)) as backup:
        source.backup(backup)
        if (backup.execute("PRAGMA user_version").fetchone()[0] != version - 1 or
                backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok"):
            raise ValueError("范式升级前数据库备份校验失败")


def migrate(db):
    db.execute("CREATE UNIQUE INDEX files_owner_id ON files(owner,id)")
    db.execute("CREATE UNIQUE INDEX event_versions_owner_file_id ON event_versions(owner,file_id,id)")
    db.execute("""CREATE TABLE paradigm_plans(
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, file_id INTEGER NOT NULL,
        event_version_id INTEGER, created REAL NOT NULL,
        config TEXT NOT NULL, assessment TEXT NOT NULL,
        FOREIGN KEY(owner,file_id) REFERENCES files(owner,id),
        FOREIGN KEY(owner,file_id,event_version_id) REFERENCES event_versions(owner,file_id,id)
    )""")
    db.execute("CREATE INDEX paradigm_history ON paradigm_plans(owner,file_id,id)")
    for operation in ("UPDATE", "DELETE"):
        db.execute(f"""CREATE TRIGGER paradigm_no_{operation.lower()} BEFORE {operation} ON paradigm_plans
                       BEGIN SELECT RAISE(ABORT,'范式历史版本只读'); END""")
    for route, code in PARADIGM_ROUTES.items():
        endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                              route.split(" ",1)).lastrowid
        codes = [code]
        if code == "event.manage":
            codes.append("quality.read")
        db.executemany("INSERT INTO permission_endpoints(permission_code,endpoint_id) VALUES(?,?)",
                       [(key, endpoint) for key in codes])
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("范式版本迁移失败，请核对外键")
    db.execute("PRAGMA user_version=10")


def migrate_drafts(db):
    db.execute("""CREATE TABLE paradigm_drafts(
        owner INTEGER NOT NULL, file_id INTEGER NOT NULL, event_version_id INTEGER,
        revision INTEGER NOT NULL CHECK(revision > 0), updated REAL NOT NULL,
        config TEXT NOT NULL, PRIMARY KEY(owner,file_id),
        FOREIGN KEY(owner,file_id) REFERENCES files(owner,id) ON DELETE CASCADE,
        FOREIGN KEY(owner,file_id,event_version_id) REFERENCES event_versions(owner,file_id,id)
    )""")
    endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                          DRAFT_ROUTE.split(" ", 1)).lastrowid
    db.executemany("INSERT INTO permission_endpoints(permission_code,endpoint_id) VALUES(?,?)",
                   [(code, endpoint) for code in ("event.manage", "quality.read")])
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("实验流程草稿迁移失败，请核对外键")
    db.execute("PRAGMA user_version=11")


def migrate_recognition(db):
    endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                          RECOGNIZE_ROUTE.split(" ", 1)).lastrowid
    db.executemany("INSERT INTO permission_endpoints(permission_code,endpoint_id) VALUES(?,?)",
                   [(code, endpoint) for code in ("event.manage", "quality.read")])
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("实验流程识别接口迁移失败，请核对外键")
    db.execute("PRAGMA user_version=12")


def get_draft(db, uid, fid):
    row = db.execute("""SELECT revision,event_version_id,config,updated FROM paradigm_drafts
                        WHERE owner=? AND file_id=?""", (uid, fid)).fetchone()
    if row is None:
        return None
    return {**dict(row), "config": json.loads(row["config"])}


def save_draft(db, uid, fid, revision, event_version_id, config):
    """Check both versions under a write lock. Never modify an applied plan."""
    from .paradigms import validate_editor
    if type(revision) is not int or revision < 0:
        raise HTTPException(422, "请提供有效的草稿版本")
    try:
        validate_editor(config, draft=True)
        payload = json.dumps(config, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM files WHERE id=? AND owner=?", (fid, uid)).fetchone():
        raise HTTPException(404, "记录不存在或无权访问")
    if config.get("goal") == "continuous":
        event_version_id = None
    elif (event_version_id != current_event_id(db, uid, fid) or
          (event_version_id is not None and type(event_version_id) is not int)):
        raise HTTPException(409, "事件版本已变更，请重新载入并核对映射")
    prior = db.execute("SELECT revision FROM paradigm_drafts WHERE owner=? AND file_id=?",
                       (uid, fid)).fetchone()
    if revision != (prior[0] if prior else 0):
        raise HTTPException(409, "草稿已在其他页面更新，请重新载入后再编辑")
    db.execute("""INSERT INTO paradigm_drafts(owner,file_id,event_version_id,config,revision,updated)
                  VALUES(?,?,?,?,?,?) ON CONFLICT(owner,file_id) DO UPDATE SET
                  event_version_id=excluded.event_version_id, config=excluded.config,
                  revision=excluded.revision, updated=excluded.updated""",
               (uid, fid, event_version_id, payload, revision + 1, time.time()))
    return get_draft(db, uid, fid)


def _plan(row, active_id):
    config = json.loads(row["config"])
    version = row["event_version_id"]
    return dict(id=row["id"], config=config, event_version_id=version,
                assessment=json.loads(row["assessment"]),
                stale=config["goal"] != "continuous" and version != active_id)


def list_plans(db, uid, fid, active_id):
    rows = db.execute("SELECT * FROM paradigm_plans WHERE owner=? AND file_id=? ORDER BY id DESC",
                      (uid, fid))
    return [_plan(row, active_id) for row in rows]


def get_plan(db, uid, fid, plan_id, active_id):
    row = db.execute("SELECT * FROM paradigm_plans WHERE owner=? AND file_id=? AND id=?",
                     (uid, fid, plan_id)).fetchone()
    if not row:
        raise HTTPException(404, "范式方案不存在或无权访问")
    return _plan(row, active_id)


def save(db, uid, fid, event_version_id, config, assessment):
    """Persist one evaluated version. Caller owns the commit or rollback."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM files WHERE id=? AND owner=?", (fid, uid)).fetchone():
        raise HTTPException(404, "记录不存在或无权访问")
    active = current_event_id(db, uid, fid)
    if config["goal"] == "continuous":
        event_version_id = None
    elif event_version_id != active or (active is not None and type(event_version_id) is not int):
        raise HTTPException(409, "事件版本已变更，请刷新并重新评估")
    try:
        payload = json.dumps(config, ensure_ascii=False, allow_nan=False)
        evidence = json.dumps(assessment, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "范式参数或评估值无效") from exc
    plan_id = db.execute("""INSERT INTO paradigm_plans
        (owner,file_id,event_version_id,created,config,assessment) VALUES(?,?,?,?,?,?)""",
        (uid,fid,event_version_id,time.time(),payload,evidence)).lastrowid
    return get_plan(db, uid, fid, plan_id, active)
