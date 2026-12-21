"""Exercise admin APIs with disposable users and an isolated SQLite database."""
import sqlite3
import json
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from eeg_analysis import admin, server, webapp

USERS = "/api/admin/users"
GROUPS = "/api/admin/permissions"
PLANS = "/api/admin/plans"
REASON = {"reason": "权限回归"}
CHANGE = {**REASON, "revision": 0}
LOGIN = {"username": "researcher", "password": "test-only-123"}
NEW = {**LOGIN, **REASON, "plan": "pro", "plan_expires_at": None, "permission_id": None}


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
            assert db.execute("PRAGMA user_version").fetchone()[0] == 5


def test_v5_missing_packages_repaired_on_reconnect(clients):
    manager, _ = clients
    with closing(server.connect()) as db, db:
        db.execute("DROP TABLE packages")
    response = manager.get(PLANS)
    assert response.status_code == 200
    assert {p["id"] for p in response.json()} == {"basic", "pro"}
    assert manager.get("/api/admin/packages").json() == {"items": []}
    with closing(server.connect()) as db:
        assert "packages_plan" in {r["name"] for r in db.execute("PRAGMA index_list(packages)")}
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_v4_package_migration_preserves_orders_and_accepts_new_plans(isolated):
    with closing(sqlite3.connect(server.DB)) as db, db:
        db.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY, plan TEXT);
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
            INSERT INTO users VALUES(7,'basic');
            INSERT INTO packages VALUES(5,'旧套餐','pro',2,1,0,3);
            INSERT INTO purchase_orders VALUES(9,'old-01',7,5,'旧套餐','pro',2,'科研人员',100,110,86510,510);
            PRAGMA user_version=4;
        """)
        before = db.execute("SELECT * FROM purchase_orders").fetchone()
    with closing(server.connect()) as db, db:
        assert tuple(db.execute("SELECT * FROM purchase_orders").fetchone()) == before
        assert tuple(db.execute("SELECT * FROM packages").fetchone()) == (5, "旧套餐", "pro", 2, 1, 0, 3)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        db.execute("INSERT INTO software_plans(id,name,grants) VALUES('trial','体验版','[]')")
        db.execute("INSERT INTO packages(name,plan,permission_id,days) VALUES('体验套餐','trial',2,7)")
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
    assert set(plan["grants"]) == {"processing.read", "analysis.read", "analysis.run"}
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


def test_manual_plan_role_intersection_and_expiry(clients, monkeypatch):
    manager, user = clients
    assert manager.post(USERS, json=dict(NEW, plan="unknown")).status_code == 409
    role = manager.post(GROUPS, json=dict(REASON, name="读者", grants=["report.read", "project.read"])).json()
    plan = manager.post(PLANS, json=dict(REASON, name="下载版", grants=["report.download"])).json()
    pid, end = plan["id"], time.time() + 300
    fields = dict(NEW, permission_id=role["id"], plan=pid, plan_expires_at=end)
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
    assert expired["effective_plan"] == "basic" and expired["effective_plan_name"] == "基础版"
    assert set(expired["permissions"]) == set(role["grants"])


def test_custom_plan_purchase_and_refund(clients):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    original = user.get("/api/me").json()
    rid = next(g["id"] for g in manager.get(GROUPS).json()["items"] if g["builtin_key"] == "researcher")
    pid = manager.post(PLANS, json=dict(REASON, name="预览版", grants=["report.read"])).json()["id"]
    fields = dict(REASON, name="体验周卡", plan=pid, permission_id=rid, days=7)
    assert manager.post("/api/admin/packages", json=dict(fields, plan="unknown")).status_code == 422
    pack = manager.post("/api/admin/packages", json=fields).json()
    assert manager.request("DELETE", f"{PLANS}/{pid}", json=CHANGE).status_code == 409
    order = manager.post("/api/admin/orders", json=dict(REASON, order_no="trial-01", user_id=uid,
                         package_id=pack["id"], paid_at=time.time()-60)).json()
    active = user.get("/api/me").json()
    assert active["effective_plan"] == pid and active["effective_plan_name"] == "预览版"
    assert active["permissions"] == ["report.read"]
    assert manager.get(USERS, params={"plan": pid}).json()["total"] == 1
    stats = next(p for p in manager.get(PLANS).json() if p["id"] == pid)
    assert stats["package_count"] == stats["order_count"] == 1
    assert manager.post(f"/api/admin/orders/{order['id']}/refund", json=REASON).is_success
    restored = user.get("/api/me").json()
    assert restored["permissions"] == original["permissions"] and restored["effective_plan"] == "basic"


def test_purchase_grants_role_once_and_restores_manual_account(clients):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    initial = user.get("/api/me").json()
    group = manager.post(GROUPS, json={**REASON, "name": "研究员",
                                      "grants": ["processing.read", "analysis.read", "analysis.run"]}).json()
    package = manager.post("/api/admin/packages", json={**REASON, "name": "研究月卡",
                           "plan": "pro", "permission_id": group["id"], "days": 30}).json()
    orders = "/api/admin/orders"
    body = {**REASON, "order_no": "test-001", "user_id": uid,
            "package_id": package["id"], "paid_at": int(time.time()) - 10}
    assert user.post(orders, json=body).status_code == 403
    assert manager.post(orders, json=body).is_success
    manager.post(orders, json=body)
    assert manager.get(orders).json()["total"] == 1
    active = user.get("/api/me").json()
    assert active["effective_plan"] == "pro" and active["role"] == "user"
    assert active["purchase"]["role_name"] == "研究员"
    assert set(active["permissions"]) == set(group["grants"])
    assert user.get("/api/reports").status_code == 403
    assert manager.get(USERS, params={"permission_id": group["id"]}).json()["total"] == 1
    assert manager.request("DELETE", f"{GROUPS}/{group['id']}", json=CHANGE).status_code == 409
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
        db.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY, status TEXT, plan TEXT, plan_expires_at REAL, permission_id INTEGER);
            CREATE TABLE permission_groups(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, grants TEXT, revision INTEGER DEFAULT 0);
            INSERT INTO users VALUES(1,'active','basic',NULL,1),(2,'active','pro',NULL,1),(3,'active','pro',1,1);
            PRAGMA user_version=3;
        """)
        db.execute("INSERT INTO permission_groups(name,grants) VALUES(?,?)",
                   ("科研人员", json.dumps(["processing.read", "analysis.read", "analysis.run"])))
    with closing(server.connect()) as db:
        limited, full, expired = db.execute("SELECT * FROM users ORDER BY id").fetchall()
        assert limited["permission_id"] == expired["permission_id"] != full["permission_id"]
        assert server.user_permissions(db, limited) == ["processing.read", "analysis.read"]
        assert "analysis.run" in server.user_permissions(db, full)
        assert full["permission_id"] == 1


def test_expiring_purchase_restores_manual_role(clients, monkeypatch):
    manager, user = clients
    uid = user.post("/api/register", json=LOGIN).json()["id"]
    rid = next(g["id"] for g in manager.get("/api/admin/roles").json()["items"] if g["builtin_key"] == "researcher")
    package = manager.post("/api/admin/packages", json=dict(REASON, name="一天", permission_id=rid, plan="basic", days=1)).json()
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
    for route in [USERS, GROUPS, "/api/admin/audit", "/api/admin/plans"]:
        assert user.get(route).status_code == 403
    assert user.post(USERS, json=NEW).status_code == 403
    assert manager.post(USERS, json=NEW, headers={"Origin": "https://example.invalid"}).status_code == 403
    uid = manager.get("/api/me").json()["id"]
    assert manager.request("DELETE", f"{USERS}/{uid}", json=CHANGE).status_code == 403
    with pytest.raises(SystemExit):
        admin.bootstrap(uid)


def test_groups_live_access_and_deletion(clients):
    manager, user = clients
    group = {**REASON, "name": "报告只读", "grants": ["report.read"]}
    for grants in [["report.download"], ["invalid"], ["analysis.run"], ["report.read"] * 2]:
        assert manager.post(GROUPS, json=dict(group, grants=grants)).status_code == 422
    created = manager.post(GROUPS, json=group)
    assert created.status_code == 201, created.text
    gid = created.json()["id"]
    path = f"{GROUPS}/{gid}"
    assert manager.post(GROUPS, json=group).status_code == 409
    created = manager.post(USERS, json=dict(NEW, permission_id=gid))
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    assert manager.get(USERS, params={"permission_id": gid}).json()["total"] == 1
    assert manager.get(GROUPS).json()["items"][0]["user_count"] == 1
    assert manager.request("DELETE", path, json=CHANGE).status_code == 409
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
    assert manager.request("DELETE", path, json=dict(CHANGE, revision=1)).status_code == 200
    audit = manager.get("/api/admin/audit")
    assert LOGIN["password"] not in audit.text
    assert {x["action"] for x in audit.json()["items"]} == {
        "bootstrap", "create-permission", "edit-permission", "delete-permission", "create-user", "delete-user"}


def test_user_edit_expiry_and_sessions(clients):
    manager, user = clients
    created = manager.post(USERS, json=NEW).json()
    path = f"{USERS}/{created['id']}"
    assert manager.post(USERS, json=NEW).status_code == 409
    assert "analysis.run" not in user.post("/api/login", json=LOGIN).json()["permissions"]
    assert user.post("/api/files/1/analyze", json={}).status_code == 403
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


def test_role_matrix_and_independent_validity(clients):
    manager, user = clients
    roles = "/api/admin/roles"
    catalog = manager.get(roles).json()
    plans = manager.get(PLANS).json()
    assert {p["id"] for p in plans} == {"basic", "pro"}
    assert all(p["builtin"] and set(p["grants"]) == set(server.PERMISSION_LABELS) for p in plans)
    builtin = next(g for g in catalog["items"] if g["builtin_key"] == "researcher")
    assert manager.request("DELETE", f"{roles}/{builtin['id']}", json=CHANGE).status_code == 403
    now = int(time.time())
    fields = dict(NEW, plan="basic", permission_id=builtin["id"], starts_at=now+200, expires_at=now+100)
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
    viewer = manager.post(roles, json=dict(REASON, name="读者", grants=["report.read"])).json()
    assert manager.patch(path, json=dict(fields, revision=2, expires_at=None, plan="pro", permission_id=viewer["id"])).is_success
    assert user.get("/api/me").json()["permissions"] == ["report.read"]
    assert user.post("/api/files/1/analyze", json={}).status_code == 403
