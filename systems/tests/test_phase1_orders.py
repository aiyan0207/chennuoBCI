"""UA06/UA07. Disposable customers, no real payments or external requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import time

from fastapi.testclient import TestClient
import pytest

from eeg_analysis import admin, purchases, server, webapp


ORDERS = "/api/admin/orders"
PACKAGES = "/api/admin/packages"
REASON = {"reason": "模拟外部已收款"}


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "store.sqlite3")
    monkeypatch.setattr(server, "SECRET", b"order-test-only")
    headers = {"Origin": "http://testserver"}
    manager = TestClient(webapp.app, headers=headers)
    client = TestClient(webapp.app, headers=headers)
    login = {"username": "seller", "password": "simulation-123"}
    admin.bootstrap(manager.post("/api/register", json=login).json()["id"])
    assert manager.post("/api/login", json=login).is_success
    uid = client.post("/api/register", json=dict(login, username="buyer")).json()["id"]
    package = manager.post(PACKAGES, json=dict(REASON, name="一周专业版", days=7, price=2.99, plan="pro")).json()
    body = dict(user_id=uid, package_id=package["id"], order_no="sim-1", paid_at=int(time.time())-10)
    return manager, client, body


def test_cutoff_preview_duplicate_and_delisting(shop):
    manager, client, body = shop
    cutoff = body["paid_at"] + 86400
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET expires_at=? WHERE id=?", (cutoff, body["user_id"]))
    assert client.post(ORDERS+"/preview", json=body).status_code == 403
    preview = manager.post(ORDERS+"/preview", json=body).json()
    assert preview["unusable"] == {"starts_at": cutoff, "expires_at": body["paid_at"]+7*86400}
    assert manager.get(ORDERS).json()["total"] == 0
    confirmed = dict(body, **REASON, preview_id=preview["preview_id"])
    order = manager.post(ORDERS, json=confirmed)
    assert order.status_code == 201 and order.json()["unusable"] == preview["unusable"]
    assert manager.post(ORDERS, json=confirmed).json()["duplicate"]
    assert manager.post(ORDERS, json=dict(confirmed, user_id=12345)).status_code == 409
    assert manager.patch(f"{PACKAGES}/{body['package_id']}", json=dict(REASON, active=False, revision=0)).is_success
    assert manager.post(ORDERS, json=dict(confirmed, order_no="new")).status_code == 409
    profile = client.get("/api/me").json()
    assert profile["effective_plan"] == "pro" and profile["expires_at"] == cutoff
    assert profile["entitlement"]["next_change_at"] == cutoff
    assert profile["entitlement"]["next_plan"] is None


def test_changed_tail_refund_preview_and_manual_fallback(shop, monkeypatch):
    manager, client, body = shop
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan='pro',plan_expires_at=? WHERE id=?",
                   (body["paid_at"]+120, body["user_id"]))
    other = manager.post(PACKAGES, json=dict(REASON, name="基础试用", days=1, plan="basic")).json()
    second = dict(body, order_no="sim-2", package_id=other["id"])
    stale = manager.post(ORDERS+"/preview", json=second).json()
    first = manager.post(ORDERS, json=dict(body, **REASON)).json()
    assert manager.post(ORDERS, json=dict(second, **REASON, preview_id=stale["preview_id"])).status_code == 409
    preview = manager.post(ORDERS+"/preview", json=second).json()
    assert preview["starts_at"] == first["expires_at"] and preview["status"] == "scheduled"
    assert manager.post(ORDERS, json=dict(second, **REASON, preview_id=preview["preview_id"])).status_code == 201
    path = f"{ORDERS}/{first['id']}/refund"
    refund = manager.post(path+"-preview").json()
    assert refund["following"]["starts_at"] == first["expires_at"] and refund["fallback_plan"] == "pro"
    for _ in range(2):
        assert manager.post(path, json=dict(REASON, preview_id=refund["preview_id"])).json()["status"] == "refunded"
    profile = client.get("/api/me").json()
    assert profile["entitlement"]["source"] == "manual"
    assert profile["entitlement"]["next_change_at"] == body["paid_at"]+120
    with closing(server.connect()) as db:
        assert db.execute("SELECT count(*) FROM admin_audit WHERE action='refund-order'").fetchone()[0] == 1
        row = dict(db.execute("SELECT * FROM users WHERE id=?", (body["user_id"],)).fetchone())
        monkeypatch.setattr(time, "time", lambda: body["paid_at"]+120)
        assert purchases.apply_purchase(db, row)["entitlement"]["source"] == "basic"
        monkeypatch.setattr(time, "time", lambda: first["expires_at"])
        assert purchases.apply_purchase(db, row)["entitlement"]["source"] == "purchase"


def test_serialized_concurrent_orders(shop):
    manager, _, body = shop
    def register(no):
        with TestClient(webapp.app, headers={"Origin": "http://testserver"}, cookies=manager.cookies) as client:
            return client.post(ORDERS, json=dict(body, **REASON, order_no=no)).status_code

    with ThreadPoolExecutor(max_workers=3) as workers:
        assert sorted(workers.map(register, ["a", "a", "b"])) == [200, 201, 201]
    rows = manager.get(ORDERS).json()["items"]
    assert len(rows) == 2 and rows[0]["starts_at"] == rows[1]["expires_at"]
