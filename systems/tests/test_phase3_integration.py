"""Third-phase release checks, synthetic records and temporary accounts only."""
from contextlib import closing
import pytest
from fastapi.testclient import TestClient
from eeg_analysis import admin, server, webapp, template_recognition as recognition
from test_template_design import design

LIB = "/api/paradigms/templates"
VER = "/api/paradigms/versions/"
B = "/api/paradigm-bindings"


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "phase3.sqlite3")
    monkeypatch.setattr(server, "SECRET", b"phase3-isolated")
    clients = []
    for name in ("author3", "reader3", "reviewer3"):
        c = TestClient(webapp.app)
        user = c.post("/api/register", json=dict(username=name,password="test-only-123")).raise_for_status().json()
        with closing(server.connect()) as db, db:
            db.execute("UPDATE users SET plan='pro' WHERE id=?", (user["id"],))
        clients.append(c)
    admin.bootstrap(user["id"])
    clients[-1].post("/api/login",json=dict(username=name,password="test-only-123")).raise_for_status()
    return clients


def post(c, url, **args):
    return c.post(url, json=args).raise_for_status().json()


def publish(c,v):
    return post(c,VER+str(v["id"])+"/publish", revision=v["revision"],confirmed=True)


def transition(c,path,state):
    token = post(c,path+"/state-preview")["token"]
    post(c,path+"/state",state=state,reason="验收",token=token,confirmed=True)


def test_shared_and_public(accounts,design):
    c,reader,reviewer = accounts
    draft = post(c,LIB,design=design,request_id="create")
    assert post(c,LIB,design=design,request_id="create")==draft
    path = VER+str(draft["id"])
    assert reader.get(path).status_code==404
    v = publish(c,draft)
    assert c.put(path,json=dict(design=design,revision=1)).status_code==403
    t = c.get(LIB).json()["items"][0]
    grant = LIB+"/"+str(t["id"])+"/grants"
    c.put(grant,json=dict(username="reader3",revision=t["revision"],actions=["view"],confirmed=True)).raise_for_status()
    shared = reader.get(path).raise_for_status().json()
    assert not shared["can_copy"] and not shared["can_use"] and not shared["can_edit"]
    assert reader.post(path+"/copy",json=dict(revision=v["revision"])).status_code==403
    assert not {"source","file_id","candidate","events"} & shared.keys()
    queue = "/api/admin/paradigm-reviews"
    def submit():
        rev = c.get(path).json()["revision"]
        return queue+"/"+str(post(c,path+"/reviews",confirmed=True,revision=rev)["id"])+"/decision"
    decision = submit()
    assert reviewer.get(queue).raise_for_status().json()
    transition(c,path,"archived")
    transition(c,path,"published")
    assert reviewer.post(decision,json={"approve":True}).status_code==409
    post(reviewer,submit(),approve=True)
    assert reader.get(path).json()["public"]


def test_binding_isolation_and_history(accounts,design):
    c,reader,_ = accounts
    v = publish(c,post(c,LIB,design=design))
    path = VER+str(v["id"])
    def bind(args):
        preview = post(c,B+"/preview",**args)
        return post(c,B,**args,preview_hash=preview["preview_hash"],confirmed=True)
    bodies,results = [],[]
    for code in ("21","A"):
        data = "C3,C4\n"+"1,2\n2,1\n"*500
        fid = c.post("/api/files",data={"sampling_rate":"100","units":"uV"},
                     files={"files":(code+".csv",data,"text/csv")}).raise_for_status().json()["id"]
        events = post(c,f"/api/files/{fid}/events",confirmed=True,offset_seconds=0,
                      events=[dict(label=code,onset_seconds=t) for t in (2,4,6)])
        args = dict(file_id=fid,version_id=v["id"],event_version_id=events["active_version_id"],
                    target_id="erp",mapping={code:"start"})
        bodies.append(args)
        results.append(bind(args))
        assert results[-1]["plan"]["config"]["mapping"]=={code:"左手"}
    assert not c.get(f"/api/files/{fid}/paradigms").json()["plans"]
    assert reader.get(B).json()["bindings"]==[]
    assert len(c.get(B).json()["bindings"])==2
    new = post(c,path+"/copy",revision=v["revision"],new_version=True)
    design["targets"][0]["epoch"]=[-.2,1]
    new = c.put(VER+str(new["id"]),json=dict(design=design,revision=new["revision"])).raise_for_status().json()
    v2 = publish(c,new)
    bid = results[0]["binding_id"]
    change = dict(bodies[0],binding_id=bid,revision=1,version_id=v2["id"])
    assert post(c,B+"/preview",**change)["changes"]
    assert bind(change)["revision"]==2
    assert c.post(B+"/preview",json=change).status_code==409
    rows = {r["binding_id"]:r for r in c.get(B).json()["bindings"]}
    assert len(rows[bid]["history"])==2
    assert rows[results[1]["binding_id"]]["settings"]["mapping"]=={"A":"start"}
    post(c,f"{B}/{bid}/unbind",**dict(change,revision=2),reason="取消关联",confirmed=True)
    parent = LIB+"/"+str(v["template_id"])
    transition(c,parent,"archived")
    transition(c,parent,"active")
    assert sum(not r["ended"] for r in c.get(B).json()["bindings"])==1
    assert bind(bodies[0])["binding_id"]!=bid


def test_local_review_and_cancel(accounts,monkeypatch):
    c,reader,_ = accounts
    base = recognition.BASE
    files = {"file":("demo.txt","准备2秒，左手运动4秒，休息3秒，重复30次".encode())}
    assert c.post(base,files=files,data={"mode":"external"}).status_code==422
    url = base+"/"+c.post(base,files=files,data={"retain":"true"}).raise_for_status().json()["id"]
    job = c.get(url).json()
    assert job["state"]=="review" and job["retained"] and job["candidate"]["stages"]
    assert reader.get(url).status_code==404
    assert not c.delete(url+"/source").json()["retained"]
    assert c.get(LIB).json()["items"]==[]
    pending = []
    run = recognition.run
    monkeypatch.setattr(recognition,"run",lambda *args: pending.append(args))
    url = base+"/"+c.post(base,files=files).json()["id"]
    post(c,url+"/cancel")
    run(*pending.pop())
    job = c.get(url).json()
    assert job["state"]=="cancelled" and not job["candidate"] and not job["retained"]


def test_conflict_and_revoke(accounts,design):
    c,reader,_ = accounts
    draft = post(c,LIB,design=design)
    url = VER+str(draft["id"])
    change = dict(design=design,revision=draft["revision"])
    saved = c.put(url,json=change).raise_for_status().json()
    assert c.put(url,json=change).status_code==409
    v = publish(c,saved)
    endpoint = LIB+"/"+str(v["template_id"])+"/grants"
    for actions in (["view","use","copy"],[]):
        revision = c.get(LIB).json()["items"][0]["revision"]
        c.put(endpoint,json=dict(username="reader3",actions=actions,revision=revision,confirmed=True)).raise_for_status()
        if actions:
            copy = post(reader,url+"/copy",revision=v["revision"])
    assert reader.get(url).status_code==404
    assert reader.get(VER+str(copy["id"])).is_success
    assert reader.post(url+"/copy",json=dict(revision=v["revision"])).status_code==404
    private = post(c,LIB,design=dict(design,description="测试姓名"))
    assert c.post(VER+str(private["id"])+"/publish",json=dict(confirmed=True,revision=private["revision"])).status_code==422


def test_audio_candidate(accounts,monkeypatch):
    c,_,_ = accounts
    monkeypatch.setattr(recognition.flow_recognize,"transcribe",lambda data,fmt:"准备2秒，左手运动4秒，休息3秒，重复30次")
    base = recognition.BASE
    url = base+"/"+c.post(base,files={"file":("demo.wav",b"mock")}).json()["id"]
    job = c.get(url).json()
    assert job["state"]=="review" and job["candidate"]["stages"][1]["duration"]==4
    post(c,url+"/reparse",revision=1,text="静息10秒，重复2次")
    assert c.post(url+"/accept",json={"revision":1}).status_code==409
    assert c.get(url).json()["candidate"]["stages"][0]["duration"]==10
    post(c,url+"/accept",revision=2)
    assert c.get(url).json()["candidate"] is None
