"""Shared SQLite storage and session checks for the FastAPI service."""
from __future__ import annotations
import hashlib, hmac, json, os, secrets, sqlite3, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.environ.get("EEG_DATA_DIR",ROOT/"data")).resolve()
DB=DATA/"eeg.sqlite3"
SECRET=os.environ.get("EEG_SESSION_SECRET", "").encode() or secrets.token_bytes(32)

LEGACY_LABELS = {
    "project.read": "项目总览", "project.create": "新建项目",
    "recording.read": "脑电数据及详情", "recording.upload": "上传脑电文件",
    "event.manage": "导入和关联事件", "quality.read": "质量评估",
    "processing.read": "数据预处理与波形预览", "analysis.read": "分析结果及任务进度",
    "analysis.run": "运行分析及 ICA 重算", "analysis.export": "导出 JSON 和 CSV",
    "report.read": "报告列表", "report.download": "下载 PDF",
}
LEGACY_DEPENDENCIES = {
    "project.create": ["project.read"], "recording.upload": ["recording.read"],
    "event.manage": ["recording.read"], "analysis.read": ["processing.read"],
    "analysis.run": ["analysis.read"], "analysis.export": ["analysis.read"],
    "report.download": ["report.read"],
}

REPORT_ADDITIONS = {
    "report.generate": "生成报告", "report.preview": "在线预览",
    "report.chart_download": "下载单个图表", "report.zip_download": "打包下载图表",
    "report.delete": "删除报告", "report.custom_template": "使用自定义模板",
}
PARADIGM_LABELS = {
    "paradigm.read": "查看实验范式库", "paradigm.edit": "设计、识别和发布范式",
    "paradigm.bind": "关联范式与维护记录方案", "paradigm.share": "共享范式及申请公开",
}
QUALITY_LABELS = {"quality.run":"预评估与保存质量快照","quality.review":"记录及撤销通道复核意见"}
PERMISSION_LABELS = {
    **QUALITY_LABELS,
    **PARADIGM_LABELS,
    **REPORT_ADDITIONS,
    **LEGACY_LABELS, "analysis.run": "运行分析",
    "processing.filter": "滤波", "processing.reference": "重参考",
    "processing.ica": "ICA 分析和成分重算", "analysis.erp": "事件相关电位",
    "analysis.psd": "功率谱密度", "analysis.bandpower": "频带功率",
}
PERMISSION_DEPENDENCIES = {
    "quality.run":["quality.read"], "quality.review":["quality.run"],
    "paradigm.edit": ["paradigm.read"], "paradigm.share": ["paradigm.read"],
    "paradigm.bind": ["paradigm.read","recording.read","event.manage","quality.read"],
    "report.generate": ["report.read", "analysis.read"],
    "report.preview": ["report.read"], "report.delete": ["report.read"],
    "report.chart_download": ["report.read"], "report.zip_download": ["report.chart_download"],
    "report.custom_template": ["report.read"],
    **LEGACY_DEPENDENCIES, "analysis.run": ["analysis.read", "processing.filter"],
    "processing.filter": ["processing.read"],
    "processing.reference": ["analysis.run"], "processing.ica": ["analysis.run"],
    "analysis.erp": ["analysis.read"], "analysis.psd": ["analysis.read"],
    "analysis.bandpower": ["analysis.read"],
}

def account_state(row):
    if row["status"] != "active":
        return row["status"]
    now = time.time()
    if row["starts_at"] is not None and row["starts_at"] > now:
        return "pending"
    if row["expires_at"] is not None and row["expires_at"] <= now:
        return "expired"
    return "active"


def _migrate_roles(db):
    db.execute("ALTER TABLE users ADD COLUMN starts_at REAL")
    db.execute("ALTER TABLE users ADD COLUMN expires_at REAL")
    db.execute("ALTER TABLE permission_groups ADD COLUMN builtin INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE permission_groups ADD COLUMN builtin_key TEXT")
    db.execute("CREATE UNIQUE INDEX builtin_roles ON permission_groups(builtin_key)")

    def add_role(name, grants, key=None):
        candidate, suffix = name, 1
        while db.execute("SELECT 1 FROM permission_groups WHERE name=?", (candidate,)).fetchone():
            candidate = f"{name} ({suffix})"
            suffix += 1
        return db.execute("INSERT INTO permission_groups(name,grants,builtin,builtin_key) VALUES(?,?,?,?)",
                          (candidate, json.dumps(grants), int(key is not None), key)).lastrowid

    # Capture legacy access once. Never broaden a formerly capped custom group.
    ordinary = [code for code in LEGACY_LABELS if code not in {"analysis.run", "analysis.export"}]
    default = add_role("普通用户", ordinary, "default")
    researcher = add_role("科研人员", list(LEGACY_LABELS), "researcher")
    copies = {}
    for row in db.execute("SELECT * FROM users WHERE status!='deleted'").fetchall():
        rid = row["permission_id"]
        full = effective_plan(row) == "pro"
        if rid is None:
            rid = researcher if full else default
        elif not full:
            if rid not in copies:
                group = db.execute("SELECT grants FROM permission_groups WHERE id=?", (rid,)).fetchone()
                grants = json.loads(group[0]) if group else []
                kept = [key for key in grants if key in ordinary]
                copies[rid] = rid if group and kept == grants else add_role(f"迁移角色 #{rid}", kept)
            rid = copies[rid]
        db.execute("UPDATE users SET permission_id=? WHERE id=?", (rid, row["id"]))


def validate_grants(grants):
    codes = set(grants)
    if len(codes) != len(grants) or codes.difference(PERMISSION_LABELS):
        raise ValueError("存在重复或无效的权限")
    for code in codes:
        for parent in PERMISSION_DEPENDENCIES.get(code, []):
            if parent not in codes:
                raise ValueError(f"请同时选择「{PERMISSION_LABELS[parent]}」")


def user_permissions(db, row, *, plan_id=None):
    if account_state(row) != "active":
        return []
    if row["role"] == "admin":
        return list(PERMISSION_LABELS)
    grants = {r[0] for r in db.execute("""SELECT pp.permission_code FROM plan_permissions pp
                JOIN software_plans p ON p.id=pp.plan_id AND p.active=1
                JOIN system_permissions s ON s.code=pp.permission_code AND s.enabled=1
                WHERE pp.plan_id=?""", (plan_id or effective_plan(row),))}
    # Disabled dependencies must also disable their children at request time.
    grants.intersection_update(PERMISSION_LABELS)
    while True:
        invalid = {code for code in grants
                   if not grants.issuperset(PERMISSION_DEPENDENCIES.get(code, ()))}
        if not invalid:
            return [code for code in PERMISSION_LABELS if code in grants]
        grants.difference_update(invalid)


def permission_catalog(db):
    by_code = {r["code"]: {**dict(r), "resources": [], "enabled": bool(r["enabled"])}
               for r in db.execute("SELECT * FROM system_permissions ORDER BY rowid")}
    endpoints = {}
    for row in db.execute("""SELECT e.id,e.method,e.path,p.permission_code FROM api_endpoints e
            JOIN permission_endpoints p ON p.endpoint_id=e.id ORDER BY e.id,p.permission_code"""):
        code = row["permission_code"]
        by_code[code]["resources"].append(row["method"] + " " + row["path"])
        endpoints.setdefault(row["id"], {"method":row["method"], "path":row["path"], "codes":[]})["codes"].append(code)
    items = list(by_code.values())
    return {"catalog": {r["code"]: r["name"] for r in items},
            "dependencies": PERMISSION_DEPENDENCIES, "items": items, "endpoints": list(endpoints.values())}


def effective_plan(row):
    expires = row["plan_expires_at"]
    return row["plan"] if expires is None or expires > time.time() else "basic"


def _migrate_software_plans(db):
    from .purchases import migrate_package_plans

    db.execute("""CREATE TABLE software_plans (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL UNIQUE, grants TEXT NOT NULL,
        builtin INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0
    )""")
    # Keep v4 effective permissions unchanged until an administrator limits a plan.
    db.executemany("INSERT INTO software_plans(id,name,grants,builtin) VALUES(?,?,?,1)",
                   [(key, name, json.dumps(list(LEGACY_LABELS)))
                    for key, name in (("basic", "基础版"), ("pro", "专业版"))])
    migrate_package_plans(db)
    db.execute("CREATE INDEX users_plan ON users(plan)")


def connect():
    DATA.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute("PRAGMA busy_timeout=5000")
    initial_version = c.execute("PRAGMA user_version").fetchone()[0]
    if initial_version < 8:
        from .report_schema import backup_before_upgrade
        try:
            backup_before_upgrade(c, DB)
            c.execute("PRAGMA journal_mode=WAL")
        except Exception:
            c.close()
            raise
    if initial_version == 8:
        from contextlib import closing
        with closing(sqlite3.connect(DATA / f"eeg-before-v9-{time.time_ns()}.sqlite3")) as backup:
            c.backup(backup)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, salt TEXT, password_hash TEXT);
    CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, owner INTEGER, name TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, owner INTEGER, folder INTEGER, name TEXT, path TEXT, rate REAL, units TEXT, checksum TEXT, metadata TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, file_id INTEGER, owner INTEGER, payload TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS report_snapshots(
        job_id TEXT PRIMARY KEY, owner INTEGER NOT NULL, file_id INTEGER NOT NULL,
        name TEXT NOT NULL, derived_version TEXT NOT NULL, finished_at REAL NOT NULL, result TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS report_owner_time ON report_snapshots(owner, finished_at DESC);
    """)
    from .admin import ensure_audit_table
    from .purchases import ensure_tables
    try:
        if c.execute("PRAGMA user_version").fetchone()[0] < 1:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] < 1:
                for column in (
                    "role TEXT NOT NULL DEFAULT 'user'", "plan TEXT NOT NULL DEFAULT 'basic'",
                    "plan_expires_at REAL", "status TEXT NOT NULL DEFAULT 'active'",
                    "session_version INTEGER NOT NULL DEFAULT 0", "revision INTEGER NOT NULL DEFAULT 0",
                    "created_at REAL", "last_login_at REAL",
                ):
                    c.execute("ALTER TABLE users ADD COLUMN " + column)
                # Preserve existing users' access when introducing plans.
                c.execute("UPDATE users SET plan='pro'")
                ensure_audit_table(c)
                c.execute("PRAGMA user_version=1")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 2:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] < 2:
                c.execute("""CREATE TABLE permission_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
                    grants TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)""")
                c.execute("ALTER TABLE users ADD COLUMN permission_id INTEGER REFERENCES permission_groups(id)")
                c.execute("CREATE INDEX users_permission ON users(permission_id)")
                c.execute("PRAGMA user_version=2")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 3:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] < 3:
                ensure_tables(c)
                c.execute("PRAGMA user_version=3")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 4:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] < 4:
                _migrate_roles(c)
                c.execute("PRAGMA user_version=4")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 5:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] < 5:
                _migrate_software_plans(c)
                c.execute("PRAGMA user_version=5")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 7:
            from .permissions import migrate, migrate_endpoints
            c.execute("BEGIN IMMEDIATE")
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version < 6:
                migrate(c, LEGACY_LABELS, LEGACY_DEPENDENCIES)
            if version < 7:
                migrate_endpoints(c, PERMISSION_LABELS)
                c.execute("PRAGMA user_version=7")
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 8:
            from .report_schema import migrate_reports
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 7:
                migrate_reports(c, REPORT_ADDITIONS)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] < 9:
            from .event_store import migrate as migrate_events
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 8:
                migrate_events(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 9:
            from .paradigm_store import migrate as migrate_paradigms, backup_before
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 9:
                # Earlier versions have their own restore point. A fresh database has no prior data.
                if initial_version == 9:
                    backup_before(DB, 10)
                migrate_paradigms(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 10:
            from .paradigm_store import migrate_drafts, backup_before
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 10:
                if initial_version == 10:
                    backup_before(DB, 11)
                migrate_drafts(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 11:
            from .paradigm_store import migrate_recognition, backup_before
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 11:
                if initial_version == 11:
                    backup_before(DB, 12)
                migrate_recognition(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 12:
            from .paradigm_store import backup_before
            from . import acquisition
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 12:
                if initial_version == 12:
                    backup_before(DB, 13)
                acquisition.migrate(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 13:
            from .paradigm_store import backup_before
            from . import paradigm_schema
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 13:
                if initial_version == 13:
                    backup_before(DB, 14)
                paradigm_schema.migrate(c)
            c.commit()
        if c.execute("PRAGMA user_version").fetchone()[0] == 14:
            from .paradigm_store import backup_before
            from . import quality_api
            c.execute("BEGIN IMMEDIATE")
            if c.execute("PRAGMA user_version").fetchone()[0] == 14:
                if initial_version == 14:
                    backup_before(DB, 15)
                quality_api.migrate(c)
            c.commit()
        c.execute("PRAGMA foreign_keys=ON")
        return c
    except Exception:
        c.close()
        raise

def token(uid, version):
    body=f"{uid}:{int(time.time())+86400}:{version}"
    sig=hmac.new(SECRET,body.encode(),hashlib.sha256).hexdigest()
    return body+":"+sig

def verify(tok):
    try:
        uid,exp,version,sig=tok.split(":")
        body=f"{uid}:{exp}:{version}"
        if int(exp)<time.time() or not hmac.compare_digest(sig,hmac.new(SECRET,body.encode(),hashlib.sha256).hexdigest()): return None
        return int(uid), int(version)
    except Exception: return None


def main():
    # Keep the legacy command on the same authorization path as the web app.
    import uvicorn
    uvicorn.run(f"{__package__}.webapp:app", host=os.environ.get("EEG_HOST", "127.0.0.1"),
                port=int(os.environ.get("EEG_PORT", "8000")))


if __name__ == "__main__":
    main()
