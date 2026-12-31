"""End-to-end S2 checks use synthetic EEG and a temporary SQLite database."""
import math
from contextlib import closing

from fastapi.testclient import TestClient
from eeg_analysis import server, webapp


def test_paradigm_workflow(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"tasks.sqlite3")
    client, other = TestClient(webapp.app), TestClient(webapp.app)
    for actor, name in [(client,"taskowner"),(other,"otheruser")]:
        assert actor.post("/api/register",json={"username":name,"password":"sampleonly123"}).is_success
    with closing(server.connect()) as db,db:
        db.execute("UPDATE users SET plan='pro'")
    lines = ["C3,C4,F3,F4"] + [",".join(str(math.sin(2*math.pi*f*i/100))
        for f in (10,8,13,17)) for i in range(1000)]
    upload = client.post("/api/files",data={"sampling_rate":"100","units":"uV"},
        files=[("files",("sample.csv","\n".join(lines).encode(),"text/csv"))])
    assert upload.is_success,upload.text
    base = "/api/files/"+str(upload.json()["id"])
    url = base+"/paradigms"
    assert other.get(url).status_code == 404
    templates = {t["id"]:t for t in client.get(url).json()["templates"]}
    assert set(templates)=={"rest","execution","imagery"}
    draft_url = url + "/draft"
    draft = dict(revision=0, event_version_id=None, config=dict(
        name="模拟流程", template="custom", goal="continuous", lock_stage=0,
        stages=[dict(kind="cue", name="模拟提示", duration=None)], repeats=60))
    assert other.put(draft_url,json=draft).status_code == 404
    assert client.put(draft_url,json=draft).json()["revision"] == 1
    assert client.put(draft_url,json=draft).status_code == 409
    assert client.get(url).json()["draft"]["config"] == draft["config"]
    draft["revision"] = 1
    draft["config"]["stages"][0]["duration"] = 2
    assert client.put(draft_url,json=draft).json()["revision"] == 2
    assert client.get(url).json()["plans"] == []
    config=dict(template="rest",goal="continuous",stages=templates["rest"]["stages"],
        lock_stage=0,confirmed=True,mapping={},expected=None,channels=[])
    rest=client.post(url,json={"config":config}).json()
    assert rest["assessment"]["status"]=="ready"
    config.update(template="execution",goal="erp",mapping={"21":"左手","22":"左手"},
        stages=templates["execution"]["stages"],lock_stage=2,epoch=[-.2,.8],
        baseline=[-.2,0],expected=3,channels=["C3"])
    assert client.post(url+"/preview",json={"config":config}).json()["status"]=="blocked"
    assert len(client.get(url).json()["plans"])==1
    events=[dict(label=str(i+21),onset_seconds=t) for i,t in enumerate((2,4,6))]
    saved=client.post(base+"/events",json=dict(confirmed=True,events=events,offset_seconds=0)).json()
    vid=saved["active_version_id"]
    body=dict(config=config,event_version_id=vid)
    plan=client.post(url,json=body).json()
    a=plan["assessment"]
    assert (a["expected"],a["actual"],a["usable"])==(3,2,2)
    assert a["counts"]=={"左手":2}
    opts=dict(paradigm_id=plan["id"],layout="standard_1020",high_hz=40,background=True)
    assert client.post(base+"/analyze",json=dict(opts,epoch_tmin=-1)).status_code==409
    response=client.post(base+"/analyze",json=opts)
    assert response.status_code==202,response.text
    job=client.get("/api/analysis-jobs/"+response.json()["job_id"]).json()
    assert job["status"]=="complete",job.get("error")
    result=job["result"]
    assert result["paradigm"]["id"]==plan["id"]
    assert result["event_related"]["groups"]["左手"]["accepted_epochs"]==2
    assert result["event_context"]["filtered_count"]==1
    assert client.post(base+"/events/confirm",json=dict(revoke=True,confirmed=True,revision=saved["revision"])).is_success
    assert client.post(base+"/analyze",json=opts).status_code==409
    assert client.post(url,json=body).status_code==409
    states={p["id"]:p["stale"] for p in client.get(url).json()["plans"]}
    assert states=={rest["id"]:False,plan["id"]:True}
    with closing(server.connect()) as db,db:
        db.execute("DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code='quality.read'")
    assert client.get(url).status_code==403
    assert client.put(draft_url,json=draft).status_code==403
    assert client.post(url,json=body).status_code==403
    assert client.post(base+"/analyze",json=dict(opts,paradigm_id=rest["id"])).status_code==403
