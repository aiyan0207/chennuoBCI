"""Exercise admin APIs with disposable users and an isolated SQLite database."""
import sqlite3
import json
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from eeg_analysis import admin, server, webapp

USERS = "/api/admin/users"
PERMISSIONS = "/api/admin/permissions"
PLANS = "/api/admin/plans"
REASON = {"reason": "权限回归"}
CHANGE = {**REASON, "revision": 0}
LOGIN = {"username": "researcher", "password": "test-only-123"}
NEW = {**LOGIN, **REASON, "plan": "pro", "plan_expires_at": None}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "admin.sqlite3")
    monkeypatch.setattr(server, "SECRET", b"test-only-secret")


@pytest.fixture
def clients(isolated):
    manager = TestClient(webapp.app, headers={"Origin": "http://testserver"})
    credentials = dict(LOGIN, username="manager")
    uid = manager.post("/api/register", json=credentials).json()["id"]
    admin.bootstrap(uid)
    assert manager.get("/api/me").status_code == 401
    assert manager.post("/api/login", json=credentials).json()["role"] == "admin"
    return manager, TestClient(webapp.app, headers={"Origin": "http://testserver"})


def test_migrate_existing_users(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, salt TEXT, password_hash TEXT)")
        db.execute("INSERT INTO users(id,username) VALUES(3,'existing')")
    for _ in range(2):
        with closing(server.connect()) as db:
            row = db.execute("SELECT * FROM users WHERE id=3").fetchone()
            assert row["role"] == "user" and row["plan"] == "pro"
            assert "analysis.run" in server.user_permissions(db, row)
            assert db.execute("PRAGMA user_version").fetchone()[0] == 14


def legacy_accounts(db, version):
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE permission_groups(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
            grants TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE users(
            id INTEGER PRIMARY KEY, username TEXT UNIQUE, salt TEXT, password_hash TEXT,
            role TEXT NOT NULL DEFAULT 'user', plan TEXT NOT NULL DEFAULT 'basic', plan_expires_at REAL,
            status TEXT NOT NULL DEFAULT 'active', session_version INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 0, created_at REAL, last_login_at REAL,
            permission_id INTEGER REFERENCES permission_groups(id));
        CREATE INDEX users_permission ON users(permission_id);
    """)
    if version >= 4:
        server._migrate_roles(db)
    db.execute(f"PRAGMA user_version={version}")


def test_v5_missing_packages_and_restricted_customer(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        legacy_accounts(db, 5)
        server._migrate_software_plans(db)
        db.execute("DROP TABLE packages")
        db.execute("INSERT INTO permission_groups(id,name,grants) VALUES(7,'只读',?)",
                   (json.dumps(["report.read"]),))
        db.execute("INSERT INTO users(id,username,plan,permission_id) VALUES(8,'retained','pro',7)")
    for _ in range(2):
        with closing(server.connect()) as db:
            user = db.execute("SELECT * FROM users WHERE id=8").fetchone()
            assert server.user_permissions(db, user) == ["report.read"]
            assert "permission_id" not in user.keys()
            assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='permission_groups'").fetchone()
            assert "packages_plan" in {r["name"] for r in db.execute("PRAGMA index_list(packages)")}
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_v5_timed_customer_unsafe_fallback_rolls_back(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        legacy_accounts(db, 5)
        server._migrate_software_plans(db)
        db.execute("INSERT INTO permission_groups(id,name,grants) VALUES(7,'只读',?)",
                   (json.dumps(["report.read"]),))
        db.execute("INSERT INTO users(id,username,plan,permission_id,plan_expires_at) VALUES(8,'timed','pro',7,?)",
                   (time.time() + 3600,))
    with pytest.raises(ValueError, match="扩权"):
        server.connect()
    with closing(sqlite3.connect(server.DB)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5
        assert db.execute("SELECT permission_id FROM users WHERE id=8").fetchone()[0] == 7
        assert db.execute("SELECT grants FROM software_plans WHERE id='pro'").fetchone()
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='plan_permissions'").fetchone()


def test_v4_package_migration_preserves_orders_and_accepts_new_plans(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        legacy_accounts(db, 4)
        db.executescript("""
            CREATE TABLE packages(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                plan TEXT NOT NULL CHECK(plan IN ('basic','pro')), permission_id INTEGER NOT NULL,
                days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 3650),
                active INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE purchase_orders(
                id INTEGER PRIMARY KEY, order_no TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES users(id), package_id INTEGER NOT NULL REFERENCES packages(id),
                package_name TEXT NOT NULL, plan TEXT NOT NULL, permission_id INTEGER NOT NULL, role_name TEXT NOT NULL,
                paid_at REAL NOT NULL, starts_at REAL NOT NULL, expires_at REAL NOT NULL, refunded_at REAL,
                CHECK(paid_at <= starts_at AND starts_at < expires_at));
            CREATE INDEX purchase_user_range ON purchase_orders(user_id,refunded_at,expires_at,starts_at);
            CREATE INDEX purchase_group_range ON purchase_orders(permission_id,refunded_at,expires_at);
            INSERT INTO users(id,plan,permission_id) VALUES(7,'basic',1);
            INSERT INTO packages VALUES(5,'旧套餐','pro',2,1,0,3);
            INSERT INTO purchase_orders VALUES(9,'old-01',7,5,'旧套餐','pro',2,'科研人员',100,110,86510,510);
            PRAGMA user_version=4;
        """)
    with closing(server.connect()) as db, db:
        order = db.execute("SELECT * FROM purchase_orders").fetchone()
        assert "permission_id" not in order.keys() and "role_name" not in order.keys()
        assert tuple(db.execute("""SELECT id,order_no,user_id,package_id,package_name,plan,paid_at,
            starts_at,expires_at,refunded_at FROM purchase_orders""").fetchone()) == (
            9, "old-01", 7, 5, "旧套餐", "pro", 100, 110, 86510, 510)
        assert tuple(db.execute("SELECT id,name,plan,days,active,revision FROM packages").fetchone()) == (
            5, "旧套餐", "pro", 1, 0, 3)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        db.execute("INSERT INTO software_plans(id,name,code) VALUES('trial','测试定制版','TRIAL')")
        db.execute("INSERT INTO packages(name,plan,days) VALUES('体验套餐','trial',7)")
    with closing(server.connect()) as db:
        assert db.execute("SELECT count(*) FROM packages").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM software_plans").fetchone()[0] == 3


def test_plan_crud_dependencies_and_revisions(clients):
    manager, user = clients
    user.post("/api/register", json=LOGIN)
    fields = dict(REASON, name="分析版", grants=["analysis.run"])
    assert user.post(PLANS, json=fields).status_code == 403
    for grants in [["invalid"], ["report.read"] * 2]:
        assert manager.post(PLANS, json=dict(fields, grants=grants)).status_code == 422
    created = manager.post(PLANS, json=fields)
    assert created.status_code == 201, created.text
    plan = created.json()
    assert not plan["builtin"]
    assert set(plan["grants"]) == {"processing.read", "processing.filter", "analysis.read", "analysis.run"}
    assert manager.post(PLANS, json=fields).status_code == 409
    path = f"{PLANS}/{plan['id']}"
    edit = dict(CHANGE, name="停用所有功能", grants=[])
    updated = manager.patch(path, json=edit).json()
    assert updated["grants"] == [] and updated["name"] == edit["name"] and updated["revision"] == 1
    assert manager.patch(path, json=edit).status_code == 409
    assert manager.request("DELETE", path, json=CHANGE).status_code == 409
    assert manager.request("DELETE", path, json=dict(CHANGE, revision=1)).status_code == 200
    assert manager.patch(path, json=edit).status_code == 404
    assert manager.request("DELETE", PLANS + "/pro", json=CHANGE).status_code == 403
    assert manager.patch(PLANS + "/basic", json=dict(CHANGE, name="标准版", grants=["report.read"])).is_success
    me = user.get("/api/me").json()
    assert me["effective_plan_name"] == "标准版" and me["permissions"] == ["report.read"]
    actions = {x["action"] for x in manager.get("/api/admin/audit").json()["items"]}
    assert {"create-plan", "edit-plan", "delete-plan"} <= actions


def test_disabled_version_and_immutable_code(clients):
    manager, _ = clients
    fields = dict(REASON, code="REVIEW", name="审阅版", active=False, grants=["report.read"])
    version = manager.post(PLANS, json=fields).json()
    assert not version["active"] and version["code"] == "REVIEW"
    assert manager.post(PLANS, json=dict(fields, code="review", name="重复编码")).status_code == 409
    path = f"{PLANS}/{version['id']}"
    customer = dict(NEW, plan=version["id"])
    assert manager.post(USERS, json=customer).status_code == 409
    assert manager.post("/api/admin/packages", json=dict(REASON, plan=version["id"], name="审阅周卡",
                                                        days=7, price=10)).status_code == 422
    assert manager.patch(path, json=dict(fields, code="CHANGED", revision=0)).status_code == 422
    assert manager.patch(path, json=dict(fields, active=True, revision=0)).is_success
    assert manager.post(USERS, json=customer).is_success
    assert manager.patch(path, json=dict(fields, revision=1)).status_code == 409


def test_manual_plan_and_expiry(clients, monkeypatch):
    manager, user = clients
    assert manager.post(USERS, json=dict(NEW, plan="unknown")).status_code == 409
    default = next(p for p in manager.get(PLANS).json() if p["id"] == "basic")
    plan = manager.post(PLANS, json=dict(REASON, name="预览版", grants=["report.read"])).json()
    pid, end = plan["id"], time.time() + 300
    fields = dict(NEW, plan=pid, plan_expires_at=end)
    assert manager.post(USERS, json=fields).status_code == 201
    assert manager.request("DELETE", f"{PLANS}/{pid}", json=CHANGE).status_code == 409
    assert manager.get(USERS, params={"plan": pid}).json()["total"] == 1
    assert user.post("/api/login", json=LOGIN).json()["permissions"] == ["report.read"]
    assert user.get("/api/folders").status_code == 403
    assert user.get("/api/reports/example/pdf").status_code == 403
    assert manager.patch(f"{PLANS}/{pid}", json=dict(CHANGE, name="项目版", grants=["project.read"])).is_success
    assert user.get("/api/me").json()["permissions"] == ["project.read"]
    assert user.get("/api/reports").status_code == 403
    monkeypatch.setattr(time, "time", lambda: end)
    assert manager.get(USERS, params={"plan": pid}).json()["total"] == 0
    expired = user.get("/api/me").json()
    assert expired["effective_plan"] == "basic" and expired["effective_plan_name"] == default["name"]
    assert set(expired["permissions"]) == set(default["grants"])


def test_custom_plan_purchase_and_refund(clients):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    original = user.get("/api/me").json()
    pid = manager.post(PLANS, json=dict(REASON, name="预览版", grants=["report.read"])).json()["id"]
    fields = dict(REASON, name="体验周卡", plan=pid, price=29.90, days=7)
    assert manager.post("/api/admin/packages", json=dict(fields, plan="unknown")).status_code == 422
    assert manager.post("/api/admin/packages", json=dict(fields, price=29.901)).status_code == 422
    pack = manager.post("/api/admin/packages", json=fields).json()
    assert manager.request("DELETE", f"{PLANS}/{pid}", json=CHANGE).status_code == 409
    order = manager.post("/api/admin/orders", json=dict(REASON, order_no="trial-01", user_id=uid,
                         package_id=pack["id"], paid_at=time.time()-60)).json()
    with closing(server.connect()) as db:
        assert db.execute("SELECT price_cents FROM packages WHERE id=?", (pack["id"],)).fetchone()[0] == 2990
        assert db.execute("SELECT price_cents FROM purchase_orders WHERE id=?", (order["id"],)).fetchone()[0] == 2990
    active = user.get("/api/me").json()
    assert active["effective_plan"] == pid and active["effective_plan_name"] == "预览版"
    assert active["permissions"] == ["report.read"]
    assert manager.get(USERS, params={"plan": pid}).json()["total"] == 1
    stats = next(p for p in manager.get(PLANS).json() if p["id"] == pid)
    assert stats["package_count"] == stats["order_count"] == 1
    assert manager.post(f"/api/admin/orders/{order['id']}/refund", json=REASON).is_success
    restored = user.get("/api/me").json()
    assert restored["permissions"] == original["permissions"] and restored["effective_plan"] == "basic"


def test_purchase_grants_plan_once_and_restores_manual_account(clients):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    initial = user.get("/api/me").json()
    package = manager.post("/api/admin/packages", json={**REASON, "name": "研究月卡",
                           "plan": "pro", "price": 99, "days": 30}).json()
    orders = "/api/admin/orders"
    body = {**REASON, "order_no": "test-001", "user_id": uid,
            "package_id": package["id"], "paid_at": int(time.time()) - 10}
    assert user.post(orders, json=body).status_code == 403
    assert manager.post(orders, json=body).is_success
    manager.post(orders, json=body)
    assert manager.get(orders).json()["total"] == 1
    active = user.get("/api/me").json()
    assert active["effective_plan"] == "pro" and active["role"] == "user"
    assert "role_name" not in active["purchase"]
    assert set(active["permissions"]) == set(server.PERMISSION_LABELS) - set(server.REPORT_ADDITIONS)
    assert user.get("/api/reports").status_code == 200
    assert manager.post(orders, json=dict(body, order_no="test-002")).is_success
    rows = sorted(manager.get(orders).json()["items"], key=lambda x: x["starts_at"])
    assert len(rows) == 2 and rows[1]["starts_at"] == rows[0]["expires_at"]
    assert rows[1]["expires_at"] - rows[0]["starts_at"] == 60 * 86400
    for row in reversed(rows):
        assert manager.post(f"{orders}/{row['id']}/refund", json=REASON).is_success
    restored = user.get("/api/me").json()
    assert all(restored[k] == v for k, v in initial.items() if k != "server_time")


def test_v3_role_migration_preserves_capped_access(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        legacy_accounts(db, 3)
        db.execute("INSERT INTO permission_groups(name,grants) VALUES(?,?)",
                   ("科研人员", json.dumps(["processing.read", "analysis.read", "analysis.run"])))
        db.execute("INSERT INTO users(id,plan,permission_id) VALUES(1,'basic',1),(2,'pro',1)")
    with closing(server.connect()) as db:
        limited, full = db.execute("SELECT * FROM users ORDER BY id").fetchall()
        assert set(server.user_permissions(db, limited)) == {"processing.read", "processing.filter", "analysis.read", "analysis.erp", "analysis.psd", "analysis.bandpower"}
        assert "analysis.run" in server.user_permissions(db, full)


def test_expiring_purchase_restores_manual_plan(clients, monkeypatch):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    package = manager.post("/api/admin/packages", json=dict(REASON, name="一天", price=1, plan="pro", days=1)).json()
    paid = int(time.time()) - 86400 + 60
    body = dict(REASON, user_id=uid, package_id=package["id"], order_no="boundary", paid_at=paid)
    assert manager.post("/api/admin/orders", json=body).status_code == 201
    assert manager.post("/api/admin/orders", json=dict(body, paid_at=paid+1)).status_code == 409
    assert "analysis.run" in user.get("/api/me").json()["permissions"]
    monkeypatch.setattr(time, "time", lambda: paid + 86400)
    assert "analysis.run" not in user.get("/api/me").json()["permissions"]


def test_protected_routes_and_self_management(clients):
    manager, user = clients
    assert user.get(USERS).status_code == 401
    assert user.post("/api/register", json={**LOGIN, "role": "admin"}).status_code == 400
    assert user.post("/api/register", json=LOGIN).status_code == 200
    for route in [USERS, PERMISSIONS, "/api/admin/audit", "/api/admin/plans"]:
        assert user.get(route).status_code == 403
    assert user.post(USERS, json=NEW).status_code == 403
    assert manager.post(USERS, json=NEW, headers={"Origin": "https://example.invalid"}).status_code == 403
    uid = manager.get("/api/me").json()["id"]
    assert manager.request("DELETE", f"{USERS}/{uid}", json=CHANGE).status_code == 403
    with pytest.raises(SystemExit):
        admin.bootstrap(uid)


def test_system_catalog_is_read_only_and_matches_routes(clients):
    from eeg_analysis.permissions import check_routes
    manager, _ = clients
    assert manager.get("/api/admin/roles").status_code == 404
    assert manager.post(PERMISSIONS, json=REASON).status_code == 405
    catalog = manager.get(PERMISSIONS).json()
    items = {entry["code"]: entry for entry in catalog["items"]}
    assert set(items) == set(catalog["catalog"]) == set(server.PERMISSION_LABELS)
    assert catalog["dependencies"]["analysis.run"] == ["analysis.read", "processing.filter"]
    assert items["analysis.export"]["kind"] == "ui"
    assert "POST /api/files/{fid}/analyze" in items["analysis.run"]["resources"]
    assert len(items["recording.upload"]["resources"]) == 7
    assert "PUT /api/files/{fid}/assignment" in items["recording.upload"]["resources"]
    assert not any("/api/admin/" in path for item in items.values() for path in item["resources"])
    assert len(catalog["endpoints"]) == len(webapp.ROUTES)
    for endpoint in catalog["endpoints"]:
        route = endpoint["method"] + " " + endpoint["path"]
        assert webapp.ROUTES[route] <= set(endpoint["codes"])
        assert all(route in items[k]["resources"] for k in endpoint["codes"])
    check_routes(webapp.app)
    assert manager.post(PLANS, json=dict(REASON, name="错误", grants=["admin.users"])).status_code == 422
    assert manager.post(USERS, json=dict(NEW, permission_id=1)).status_code == 422


def test_plan_live_access_and_user_deletion(clients):
    manager, user = clients
    plan = manager.post(PLANS, json=dict(REASON, name="报告只读", code="READER", grants=["report.read"])).json()
    path = f"{PLANS}/{plan['id']}"
    created = manager.post(USERS, json=dict(NEW, plan=plan["id"]))
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    assert "permission_id" not in created.json() and "role_name" not in created.json()
    assert user.post("/api/login", json=LOGIN).json()["permissions"] == ["report.read"]
    assert user.get("/api/reports").status_code == 200
    for route in ["/api/folders", "/api/files", "/api/files/1/signal", "/api/reports/example/pdf"]:
        assert user.get(route).status_code == 403
    for route in ["/api/files", "/api/uploads", "/api/files/1/events", "/api/files/1/analyze"]:
        assert user.post(route, json={}).status_code == 403
    edit = {**CHANGE, "name": "项目", "grants": ["project.read", "project.create"]}
    assert manager.patch(path, json=edit).status_code == 200
    assert manager.patch(path, json=edit).status_code == 409
    assert user.get("/api/reports").status_code == 403
    assert user.post("/api/folders", json={"name": "retained"}).status_code == 201
    assert manager.request("DELETE", f"{USERS}/{uid}", json=CHANGE).status_code == 200
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/login", json=LOGIN).status_code == 401
    assert user.post("/api/register", json=LOGIN).status_code == 409
    assert manager.get(f"{USERS}/{uid}").status_code == 404
    with closing(server.connect()) as db:
        assert db.execute("SELECT owner FROM folders WHERE name='retained'").fetchone()[0] == uid
    assert manager.request("DELETE", path, json=dict(CHANGE, revision=1)).status_code == 409
    audit = manager.get("/api/admin/audit")
    assert LOGIN["password"] not in audit.text
    assert {x["action"] for x in audit.json()["items"]} == {
        "bootstrap", "create-plan", "edit-plan", "create-user", "delete-user"}


def test_user_edit_expiry_and_sessions(clients):
    manager, user = clients
    created = manager.post(USERS, json=NEW).json()
    path = f"{USERS}/{created['id']}"
    assert manager.post(USERS, json=NEW).status_code == 409
    assert "analysis.run" in user.post("/api/login", json=LOGIN).json()["permissions"]
    updated = dict(NEW, username="renamed", password="test-only-456", revision=0)
    assert manager.patch(path, json=updated).status_code == 200
    assert manager.patch(path, json=updated).status_code == 409
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/login", json=LOGIN).status_code == 401
    login = {k: updated[k] for k in LOGIN}
    assert user.post("/api/login", json=login).status_code == 200
    assert manager.patch(path+"/status", json=dict(CHANGE, revision=1, status="disabled")).status_code == 200
    assert user.post("/api/login", json=login).status_code == 403
    assert manager.patch(path+"/status", json=dict(CHANGE, revision=2, status="active")).status_code == 200
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/login", json=login).status_code == 200
    assert manager.post(path+"/revoke-sessions", json=dict(CHANGE, revision=3)).status_code == 200
    assert user.get("/api/me").status_code == 401
    assert manager.patch(path+"/plan", json=dict(CHANGE, revision=4, plan="pro", plan_expires_at=time.time()-5)).status_code == 422
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan_expires_at=1 WHERE id=?", (created["id"],))
    assert user.post("/api/login", json=login).json()["effective_plan"] == "basic"
    assert user.post("/api/files/1/analyze", json={}).status_code == 403


def test_plans_and_independent_validity(clients):
    manager, user = clients
    plans = {p["id"]: p for p in manager.get(PLANS).json()}
    assert set(plans) == {"basic", "pro"}
    assert all(p["builtin"] and p["active"] for p in plans.values())
    assert set(plans["basic"]["grants"]) == set(server.PERMISSION_LABELS) - set(server.REPORT_ADDITIONS) - {"paradigm.share", "analysis.run", "analysis.export", "processing.ica", "processing.reference"}
    assert set(plans["pro"]["grants"]) == set(server.PERMISSION_LABELS) - set(server.REPORT_ADDITIONS)
    now = int(time.time())
    fields = dict(NEW, plan="pro", starts_at=now+200, expires_at=now+100)
    assert manager.post(USERS, json=fields).status_code == 422
    fields.update(expires_at=now+500)
    created = manager.post(USERS, json=fields).json()
    path = f"{USERS}/{created['id']}"
    assert created["account_state"] == "pending" and created["permissions"] == []
    assert manager.get(USERS+"?status=pending").json()["total"] == 1
    assert user.post("/api/login", json=LOGIN).status_code == 403
    fields.pop("password")
    fields.update(starts_at=now-200)
    assert manager.patch(path, json=dict(fields, revision=0)).is_success
    assert "analysis.run" in user.post("/api/login", json=LOGIN).json()["permissions"]
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET expires_at=? WHERE id=?", (now-1, created["id"]))
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/login", json=LOGIN).status_code == 403
    assert manager.get(USERS+"?status=expired").json()["total"] == 1
    assert manager.patch(path, json=dict(fields, revision=1, expires_at=None)).is_success
    assert user.get("/api/me").status_code == 401
    assert user.post("/api/login", json=LOGIN).is_success
    viewer = manager.post(PLANS, json=dict(REASON, name="读者", grants=["report.read"])).json()
    assert manager.patch(path, json=dict(fields, revision=2, expires_at=None, plan=viewer["id"])).is_success
    assert user.get("/api/me").json()["permissions"] == ["report.read"]
    assert user.post("/api/files/1/analyze", json={}).status_code == 403
