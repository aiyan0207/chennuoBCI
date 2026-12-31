"""Isolated synthetic checks of research evidence and execution boundaries."""
import io
from contextlib import closing
import numpy as np
import pytest
from eeg_analysis import server,quality_metrics,quality_targets
from eeg_analysis.core import Recording
from test_phase3_integration import accounts,post


@pytest.fixture
def sample(accounts):
    c,other,_=accounts
    data=np.sin(2*np.pi*np.arange(1000)[:,None]*np.array([8,10,13,17])/100)
    stream=io.StringIO()
    np.savetxt(stream,data,delimiter=",",header="C3,C4,F3,F4",comments="")
    fid=c.post("/api/files",data={"sampling_rate":"100","units":"uV"},
               files={"files":("research.csv",stream.getvalue(),"text/csv")}).raise_for_status().json()["id"]
    path=f"/api/files/{fid}"
    base=path+"/quality"
    evidence=c.get(base).raise_for_status().json()
    assert evidence["evidence"]["score"] is None
    assert evidence["evidence"]["line_hz"] is None
    assert c.get(path).json()["quality"]["score"] is None
    assert other.get(base).status_code==404
    return c,path,base,dict(source=evidence["source"],methods=["psd","erp"],
                            params=dict(highpass=.5,lowpass=45,notch=0))


def test_scope_and_stale_inputs(sample):
    c,path,base,body=sample
    r=post(c,base+"/preview",**body)
    assert r["targets"][1]["status"]=="blocked"
    args=dict(**body,confirmed=True,token=r["token"])
    save=base+"/snapshots"
    snapshot=post(c,save,scope=[],**args)
    assert snapshot==post(c,save,scope=[],**args)
    assert "job_id" not in snapshot
    with closing(server.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM report_snapshots").fetchone()[0]==0
    assert c.post(save,json=dict(args,scope=["erp"])).status_code==409
    analyze=path+"/analyze"
    opts=dict(low_hz=.5,high_hz=45,notch_hz=None,layout="none",use_ica=False,reference="recorded",
              assessment_snapshot_id=snapshot["id"])
    assert c.post(analyze,json=opts).status_code==409
    run=post(c,save,scope=["psd"],**args)
    opts.update(assessment_snapshot_id=run["id"])
    assert c.post(analyze,json=dict(opts,low_hz=1)).status_code==409
    result=post(c,analyze,**opts)
    assert result["assessment"]["scope"]==["psd"]
    assert "spectrum" in result and "bandpower" not in result
    post(c,path+"/events",events=[dict(label="A",onset_seconds=1)],offset_seconds=0,confirmed=True)
    assert c.post(analyze,json=opts).status_code==409
    assert c.post(save,json=dict(args,scope=[])).status_code==409
    assert c.get(save+"/"+str(snapshot["id"])).json()==snapshot


def test_residual_and_conditions(sample):
    c,path,base,body=sample
    events=[dict(onset_seconds=i+j,label=k) for i in (2,4,6) for j,k in ((-.5,"cue"),(0,"act"))]
    config=dict(revision=0,sources=["external"],offset_seconds=0,events=events,
                sync_points=[dict(source_seconds=1,eeg_seconds=1,reliable=True),
                             dict(source_seconds=8,eeg_seconds=8.04,reliable=True)])
    p=post(c,path+"/events/preview",**config)
    v=post(c,path+"/events/confirm",**config,preview_hash=p["preview_hash"],confirmed=True)
    plan=post(c,path+"/paradigms",config=dict(template="custom",goal="erp",channels=["C3"],confirmed=True,
        mapping={"act":"左手"},epoch=[-.2,.8],baseline=[-.2,0],stages=[dict(name="动作",duration=1)],lock_stage=0),
        event_version_id=v["active_version_id"])
    initial=c.get(base).json()
    assert initial["timing"]["residual_ms"]==pytest.approx(40)
    body.update(source=initial["source"],plan_id=plan["id"])
    a,b=[post(c,base+"/preview",**body,tolerance_ms=t)["targets"] for t in [20,50]]
    assert a[0]==b[0] and a[1]["status"]=="blocked" and b[1]["status"] in ("process","ready")
    assert b[1]["estimated"]=={"左手":3} and b[1]["markers"]==6
    good=post(c,base+"/preview",**body,pair=dict(code="cue",start=-.6,end=-.4))
    assert good["targets"][1]["pairs"]==3
    bad=post(c,base+"/preview",**body,pair=dict(code="cue",start=.4,end=.6))
    assert bad["targets"][1]["status"]=="blocked" and bad["targets"][0]==a[0]


def test_recommendation_failure(sample,monkeypatch):
    c,path,base,body=sample
    body["methods"]=["bandpower"]
    body["params"]["lowpass"]=20
    first=post(c,base+"/preview",**body)
    assert first["recommendations"][0]["field"]=="lowpass"
    def fail(*args):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(quality_targets,"recommend",fail)
    second=post(c,base+"/preview",**body)
    assert second["warnings"] and not second["recommendations"] and second["targets"]==first["targets"]
    assert c.post(base+"/snapshots",json=dict(body,scope=["bandpower"],confirmed=True,token=second["token"])).status_code==409


def test_signal_evidence():
    t=np.arange(2000)/200
    x=np.random.default_rng(27).normal(size=(4,len(t)))+4*np.sin(2*np.pi*50*t)
    x[0,400:1000]=1
    x[1]*=50
    r=Recording(x,200,["Cz","O2","C3","C4"],["uV"]*4,simulated=True)
    e=quality_metrics.measure(r)
    assert e["line_hz"]==50 and not e["flat_channels"]
    assert e["flat_intervals"][0]["start_seconds"]==2
    assert e["flat_intervals"][0]["end_seconds"]==5
    assert e["metrics"][3]["status"]=="review"
    r.units=["unknown"]*4
    assert quality_metrics.measure(r)["metrics"][2]["value"] is None


def test_review_undo_and_readonly(sample):
    c,path,base,body=sample
    previous=None
    for verdict in ("suspect","keep","undo"):
        args=dict(previous=previous,channel="C3",decision=verdict,reason="模拟复核",source=body["source"])
        previous=post(c,base+"/reviews",**args)["id"]
        assert c.post(base+"/preview",json=body).status_code==409
        body["source"]=c.get(base).json()["source"]
    assert [r["decision"] for r in c.get(base).json()["reviews"]]==["undo","keep","suspect"]
    with closing(server.connect()) as db,db:
        db.execute("DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code IN ('quality.review','quality.run')")
    assert c.get(base).is_success
    assert c.post(base+"/preview",json=body).status_code==403
    assert c.post(base+"/reviews",json=args).status_code==403


def test_queued_clean_scope(sample):
    c,path,base,body=sample
    body["methods"]=["clean"]
    token=post(c,base+"/preview",**body)["token"]
    saved=post(c,base+"/snapshots",**body,token=token,scope=["clean"],confirmed=True)
    job=post(c,path+"/analyze",assessment_snapshot_id=saved["id"],low_hz=.5,high_hz=45,
             layout="none",reference="recorded",use_ica=False,background=True)
    loaded=c.get("/api/analysis-jobs/"+job["job_id"]).raise_for_status().json()
    assert loaded["status"]=="complete"
    assert not {"spectrum","bandpower","channel_bandpower"} & loaded["result"].keys()
    assert loaded["result"]["assessment"]["scope"]==["clean"]


def test_filter_preview_reuses_plan_but_commit_rechecks(sample,monkeypatch):
    c,path,base,body=sample
    original=quality_targets.check_plan
    calls=[]
    def observe(*args):
        calls.append(args[0])
        return original(*args)
    monkeypatch.setattr(quality_targets,"check_plan",observe)
    post(c,base+"/preview",**body)
    body["params"]["lowpass"]=36
    r=post(c,base+"/preview",**body)
    assert calls==["psd","erp"]
    post(c,base+"/snapshots",**body,scope=[],confirmed=True,token=r["token"])
    assert calls==["psd","erp","psd","erp"]
