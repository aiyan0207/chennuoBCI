"""Phase 1. Isolated accounts and synthetic snapshots only."""
from contextlib import closing
from fastapi.testclient import TestClient
import pytest
from eeg_analysis import admin, server, webapp, reports, report_render


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "access.sqlite3")
    monkeypatch.setattr(server, "SECRET", b"test-only")
    monkeypatch.setattr(webapp, "_analysis_jobs", {})
    manager, user = [TestClient(webapp.app, headers={"Origin": "http://testserver"}) for _ in range(2)]
    login = {"username":"manager1", "password":"test-only-password"}
    admin.bootstrap(manager.post("/api/register", json=login).json()["id"])
    assert manager.post("/api/login", json=login).is_success
    uid = user.post("/api/register", json=dict(login, username="customer1")).json()["id"]
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan='pro' WHERE id=?", (uid,))
        db.execute("INSERT INTO plan_permissions VALUES('pro','report.generate')")
        db.execute("INSERT INTO files(id,owner,name) VALUES(1,?,'sim.csv')", (uid,))
    return manager, user, uid


def expire(uid):
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan_expires_at=1 WHERE id=?", (uid,))


def test_history_access_during_downgrade(accounts, monkeypatch):
    manager, user, uid = accounts
    webapp._save_report_snapshot("sample", dict(owner=uid,id=1,name="sim.csv"),
        dict(derived_version="v1",source_metadata={"simulated":True},event_related={}), {})
    with closing(server.connect()) as db:
        tid = db.execute("SELECT id FROM report_templates LIMIT 1").fetchone()[0]
    body = dict(job_id="sample",template_id=tid,sections=["basic"])
    monkeypatch.setattr(reports.pool,"submit",lambda fn,*args: fn(*args))
    def render(*args,**kwargs):
        expire(uid)
        return b"%PDF-test", {}
    monkeypatch.setattr(report_render,"render",render)
    item = user.post("/api/reports/items",json=body)
    assert item.status_code==202, item.text
    rid=item.json()["report_id"]
    assert user.get("/api/me").json()["effective_plan"]=="basic"
    assert user.get("/api/reports").json()[0]["ready_report_id"]==rid
    assert user.post("/api/reports/items",json=body).status_code==403
    assert user.get("/api/reports/sample/pdf").content==b"%PDF-test"
    assert manager.get("/api/reports").json()==[]
    assert manager.get("/api/reports/items/"+rid+"/pdf").status_code==404
    with closing(server.connect()) as db, db:
        db.execute("UPDATE reports SET deleted_at=1")
    assert user.get("/api/reports/sample/pdf").status_code==403


def test_queue_rechecks_and_summary(accounts,monkeypatch):
    manager,user,uid=accounts
    grants=frozenset(user.get("/api/me").json()["permissions"])
    webapp._analysis_jobs["sim"]=dict(owner=uid,stage="queued",status="queued",partial_result={"secret":True})
    expire(uid)
    monkeypatch.setattr(webapp,"_compute_analysis",lambda *args:pytest.fail("must not start"))
    webapp._run_analysis_job("sim",1,uid,{}, {},grants)
    state=user.get("/api/analysis-jobs/sim").json()
    assert state["status"]=="failed" and state["summary_only"] and "partial_result" not in state
    assert manager.get("/api/analysis-jobs/sim").status_code==404


def test_dependency_revocation_and_stale_impact(accounts):
    manager,user,uid=accounts
    path="/api/admin/plans"
    pro=next(p for p in manager.get(path).json() if p["id"]=="pro")
    assert pro["effective_users"]==1
    expire(uid)
    change={key:pro[key] for key in ("name","revision","grants","impact_token")}
    assert manager.patch(path+"/pro",json=dict(change,reason="模拟变更")).status_code==409
    with closing(server.connect()) as db, db:
        db.execute("UPDATE system_permissions SET enabled=0 WHERE code='processing.read'")
    grants=user.get("/api/me").json()["permissions"]
    assert not {"analysis.read","analysis.psd","processing.filter"}.intersection(grants)


def test_invalid_registration_and_ica_switch(accounts):
    _, user, _=accounts
    assert user.post("/api/register",json=dict(username=None,password="password1")).status_code==400
    assert user.post("/api/files/1/analyze",json=dict(use_ica=False,ica_exclude=[1])).status_code==422
