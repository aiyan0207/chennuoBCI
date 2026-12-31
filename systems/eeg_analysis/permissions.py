"""Registered workspace operations. Multiple grants may share a filtered response."""
import json

FOLDERS = "GET /api/folders"
FILES = "GET /api/files"
DETAIL = "GET /api/files/{fid}"
EVENTS = DETAIL + "/events"
UPLOAD = "/api/uploads/{upload_id}"
RESOURCES = {
    "project.read": ("项目", [FOLDERS]),
    "project.create": ("项目", ["POST /api/folders"]),
    "recording.read": ("脑电数据", [FOLDERS, FILES, DETAIL, EVENTS]),
    "recording.upload": ("脑电数据", ["POST /api/files", "POST /api/uploads", "GET " + UPLOAD,
        "PUT " + UPLOAD + "/files/{file_index}/chunks/{chunk_index}", "POST " + UPLOAD + "/complete"]),
    "event.manage": ("脑电数据", ["POST /api/files/{fid}/events", "POST /api/files/{fid}/events/import"]),
    "quality.read": ("质量评估", [FILES, DETAIL]),
    "processing.read": ("数据预处理", [FILES, DETAIL, DETAIL + "/signal", EVENTS]),
    "analysis.read": ("分析结果", ["GET /api/analysis-jobs/{job_id}"]),
    "analysis.run": ("分析结果", ["POST /api/files/{fid}/analyze"]),
    "analysis.export": ("分析结果", []),
    "report.read": ("报告导出", ["GET /api/reports"]),
    "report.download": ("报告导出", ["GET /api/reports/{job_id}/pdf"]),
}
REPORT_ITEMS = "/api/reports/items"
ITEM = REPORT_ITEMS + "/{report_id}"
REPORT_ROUTES = {
    "report.read": ["GET " + REPORT_ITEMS, "GET " + ITEM],
    "report.generate": ["GET /api/reports/sources", "GET /api/reports/templates",
                        "POST /api/reports/preview", "POST " + REPORT_ITEMS, "POST " + ITEM + "/retry"],
    "report.preview": ["GET " + ITEM + "/preview"],
    "report.download": ["GET " + ITEM + "/pdf"],
    "report.chart_download": ["GET " + ITEM + "/charts", "GET " + ITEM + "/charts/{chart_id}"],
    "report.zip_download": ["GET " + ITEM + "/charts.zip"],
    "report.delete": ["DELETE " + ITEM],
    "report.custom_template": [],
}
ROUTES = {}
for code, (_, paths) in RESOURCES.items():
    for key in paths:
        ROUTES.setdefault(key, set()).add(code)


LEGACY_ROUTES = ROUTES.copy()
for code, paths in REPORT_ROUTES.items():
    for key in paths:
        ROUTES[key] = {code}


EVENT_WRITES = ("POST /api/files/{fid}/events/preview", "POST /api/files/{fid}/events/confirm")
for key in EVENT_WRITES:
    ROUTES[key] = {"event.manage"}

PARADIGM_ROUTES = {
    "GET /api/files/{fid}/paradigms": "quality.read",
    "POST /api/files/{fid}/paradigms/preview": "quality.read",
    "POST /api/files/{fid}/paradigms": "event.manage",
}
for key, code in PARADIGM_ROUTES.items():
    ROUTES[key] = {code}

DRAFT_ROUTE = "PUT /api/files/{fid}/paradigms/draft"
ROUTES[DRAFT_ROUTE] = {"event.manage"}
RECOGNIZE_ROUTE = "POST /api/files/{fid}/paradigms/recognize"
ROUTES[RECOGNIZE_ROUTE] = {"event.manage"}
ASSIGNMENT_ROUTES = {"DELETE /api/uploads/{upload_id}": "recording.upload",
                     "GET /api/files/{fid}/assignment": "recording.read",
                     "PUT /api/files/{fid}/assignment": "recording.upload"}
for key, code in ASSIGNMENT_ROUTES.items():
    ROUTES[key] = {code}


def migrate_event_endpoints(db):
    for resource in EVENT_WRITES:
        endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                              resource.split(" ", 1)).lastrowid
        db.execute("INSERT INTO permission_endpoints(permission_code,endpoint_id) VALUES('event.manage',?)",
                   (endpoint,))


def check_routes(app):
    from fastapi.routing import APIRoute
    public = {"GET /", "GET /api/me", "POST /api/register", "POST /api/login", "POST /api/logout"}
    # FastAPI may preserve included routers instead of flattening app.routes.
    def endpoints(routes, prefix=""):
        for route in routes:
            if isinstance(route, APIRoute):
                path = prefix + route.path
                if not path.startswith("/api/admin/"):
                    for method in route.methods:
                        yield method + " " + path
            elif hasattr(route, "original_router"):
                context = getattr(route, "include_context", None)
                yield from endpoints(route.original_router.routes, prefix + getattr(context, "prefix", ""))
    actual = set(endpoints(app.routes))
    difference = (actual - public) ^ ROUTES.keys()
    if difference:
        raise RuntimeError(f"系统接口登记与业务路由不一致 {sorted(difference)}")


def migrate(db, labels, dependencies):
    from .purchases import ensure_tables
    ensure_tables(db)
    db.execute("""CREATE TABLE system_permissions(
        code TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, module TEXT NOT NULL,
        kind TEXT NOT NULL, resources TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
        revision INTEGER NOT NULL DEFAULT 0)""")
    db.executemany("INSERT INTO system_permissions(code,name,module,kind,resources) VALUES(?,?,?,?,?)",
                   [(key, labels[key], module, "api" if paths else "ui", json.dumps(paths))
                    for key, (module, paths) in RESOURCES.items()])
    db.execute("""CREATE TABLE plan_permissions(
        plan_id TEXT NOT NULL REFERENCES software_plans(id) ON DELETE CASCADE,
        permission_code TEXT NOT NULL REFERENCES system_permissions(code),
        PRIMARY KEY(plan_id,permission_code))""")
    plans = {p["id"]: dict(p) for p in db.execute("SELECT * FROM software_plans")}
    roles = {r["id"]: set(json.loads(r["grants"])) for r in db.execute("SELECT * FROM permission_groups")}
    db.execute("ALTER TABLE software_plans ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    db.execute("ALTER TABLE software_plans ADD COLUMN code TEXT NOT NULL DEFAULT ''")
    db.execute("UPDATE software_plans SET code=upper(id)")
    db.execute("CREATE UNIQUE INDEX plan_codes ON software_plans(code COLLATE NOCASE)")
    db.execute("ALTER TABLE software_plans DROP COLUMN grants")

    def assign(pid, grants):
        if not grants <= labels.keys() or any(not set(dependencies.get(k, [])) <= grants for k in grants):
            raise ValueError(f"版本 {pid} 的权限或依赖无效，请先复核")
        db.executemany("INSERT INTO plan_permissions VALUES(?,?)", [(pid, key) for key in sorted(grants)])

    original = {key: set(json.loads(p["grants"])) for key, p in plans.items()}
    default = db.execute("SELECT id FROM permission_groups WHERE builtin_key='default'").fetchone()
    # New registrations previously had both the default role and the basic plan.
    baseline = original["basic"] & roles[default[0]] if default else original["basic"]
    for pid, grants in original.items():
        assign(pid, baseline if pid == "basic" else grants)

    copies = {}
    for table in ("users", "packages", "purchase_orders"):
        for row in db.execute(f"SELECT * FROM {table}").fetchall():
            if table == "users" and (row["role"] == "admin" or row["status"] == "deleted"):
                continue
            pid, rid = row["plan"], row["permission_id"]
            allowed = original[pid] & roles.get(rid, set())
            if table == "users" and row["plan_expires_at"] is not None and not baseline <= roles.get(rid, set()):
                raise ValueError(f"账号 {row['id']} 到期后可能扩权，请先收紧默认版本")
            if allowed == (baseline if pid == "basic" else original[pid]):
                continue
            key = (pid, frozenset(allowed))
            if key not in copies:
                import uuid
                new_id = "plan_" + uuid.uuid4().hex
                db.execute("INSERT INTO software_plans(id,code,name) VALUES(?,?,?)",
                           (new_id, new_id.upper(), plans[pid]["name"][:42] + " · 迁移 " + new_id[-8:]))
                assign(new_id, allowed)
                copies[key] = new_id
            db.execute(f"UPDATE {table} SET plan=? WHERE id=?", (copies[key], row["id"]))

    db.execute("DROP INDEX IF EXISTS users_permission")
    db.execute("DROP INDEX IF EXISTS purchase_group_range")
    for table in ("users", "packages", "purchase_orders"):
        db.execute(f"ALTER TABLE {table} DROP COLUMN permission_id")
    db.execute("ALTER TABLE purchase_orders DROP COLUMN role_name")
    for table in ("packages", "purchase_orders"):
        db.execute(f"ALTER TABLE {table} ADD COLUMN price_cents INTEGER NOT NULL DEFAULT 0 CHECK(price_cents>=0)")
    db.execute("DROP TABLE permission_groups")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("版本迁移后发现无效关联，已停止升级")


# Sub-operation links do not confer entry to an endpoint. ROUTES controls entry.
RUN = "POST /api/files/{fid}/analyze"
JOB = "GET /api/analysis-jobs/{job_id}"
PDF = "GET /api/reports/{job_id}/pdf"
FEATURES = {
    "processing.filter": ("数据预处理", [DETAIL + "/signal", RUN]),
    "processing.reference": ("数据预处理", [DETAIL + "/signal", RUN]),
    "processing.ica": ("数据预处理", [RUN, JOB, PDF]),
    "analysis.erp": ("分析结果", [RUN, JOB, PDF]),
    "analysis.psd": ("分析结果", [RUN, JOB, PDF]),
    "analysis.bandpower": ("分析结果", [RUN, JOB, PDF]),
}


def migrate_endpoints(db, labels):
    db.execute("""CREATE TABLE api_endpoints(
        id INTEGER PRIMARY KEY, method TEXT NOT NULL, path TEXT NOT NULL,
        UNIQUE(method,path))""")
    db.execute("""CREATE TABLE permission_endpoints(
        permission_code TEXT NOT NULL REFERENCES system_permissions(code),
        endpoint_id INTEGER NOT NULL REFERENCES api_endpoints(id),
        PRIMARY KEY(permission_code,endpoint_id))""")
    db.execute("ALTER TABLE system_permissions DROP COLUMN resources")
    db.execute("UPDATE system_permissions SET name=? WHERE code='analysis.run'", (labels["analysis.run"],))
    db.executemany("INSERT INTO system_permissions(code,name,module,kind) VALUES(?,?,?,'api')",
                   [(key, labels[key], module) for key, (module, _) in FEATURES.items()])
    for resource, entry_codes in LEGACY_ROUTES.items():
        eid = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                         resource.split(" ", 1)).lastrowid
        linked = entry_codes | {key for key, (_, paths) in FEATURES.items() if resource in paths}
        if resource in (RUN, JOB, PDF, "POST /api/files", "POST /api/uploads/{upload_id}/complete"):
            linked.add("quality.read")
        db.executemany("INSERT INTO permission_endpoints VALUES(?,?)",
                       [(key, eid) for key in sorted(linked)])
    for old, new in (("processing.read", ["processing.filter"]),
                     ("analysis.run", ["processing.reference", "processing.ica"]),
                     ("analysis.read", ["analysis.erp", "analysis.psd", "analysis.bandpower"])):
        for code in new:
            db.execute("""INSERT INTO plan_permissions(plan_id,permission_code)
                          SELECT plan_id,? FROM plan_permissions WHERE permission_code=?""", (code, old))
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("接口关联迁移失败，请检查原数据库")
