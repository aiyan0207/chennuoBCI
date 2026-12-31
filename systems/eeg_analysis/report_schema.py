"""Report storage migration. The caller holds the migration transaction."""
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import time

from .permissions import REPORT_ROUTES

REPORT_RENDERER_VERSION = "research-1.0"


def backup_before_upgrade(db, filename):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        return
    path = Path(filename)
    backup = path.with_name(f"{path.stem}-before-v8-{time.time_ns()}.sqlite3")
    with closing(sqlite3.connect(backup)) as copy:
        db.backup(copy)


def migrate_reports(db, additions):
    count = db.execute("SELECT count(*) FROM report_snapshots").fetchone()[0]
    # executescript implicitly commits. Keep every DDL statement inside BEGIN IMMEDIATE.
    statement = ""
    for line in Path(__file__).with_suffix(".sql").read_text(encoding="utf8").splitlines(True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("报告迁移脚本不完整")
    now = time.time()
    digest = hashlib.sha256(REPORT_RENDERER_VERSION.encode()).hexdigest()
    db.execute("""INSERT INTO report_templates
        (id,family_id,version,name,format,category,status,is_default,sha256,created_by,created_at,updated_at)
        VALUES(1,'builtin',1,'内置科研版','builtin','comprehensive','enabled',1,?,0,?,?)""",
        (digest, now, now))
    for code, label in additions.items():
        kind = "api" if REPORT_ROUTES[code] else "ui"
        db.execute("INSERT INTO system_permissions(code,name,module,kind) VALUES(?,?,'报告导出',?)",
                   (code, label, kind))
    for code, paths in REPORT_ROUTES.items():
        for route in paths:
            endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                                  route.split(" ", 1)).lastrowid
            codes = [code]
            if route == "POST /api/reports/preview":
                codes.append("report.preview")
            if code == "report.zip_download":
                codes.append("report.chart_download")
            db.executemany("INSERT INTO permission_endpoints VALUES(?,?)",
                           [(key, endpoint) for key in codes])
    if (db.execute("PRAGMA foreign_key_check").fetchone() or
            db.execute("SELECT count(*) FROM report_snapshots WHERE chart_data=''").fetchone()[0] != count):
        raise ValueError("报告迁移校验失败")
    db.execute("PRAGMA user_version=8")
