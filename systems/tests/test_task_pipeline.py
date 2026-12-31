"""Offline integration of authenticated task handlers, analysis and report snapshots."""
from contextlib import closing
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException, Request
from eeg_analysis import server, webapp, paradigm_api, event_store


def test_offline_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"simulated.sqlite3")
    with closing(server.connect()) as db,db:
        db.execute("INSERT INTO users(id,username,plan) VALUES(1,'sample','pro'),(2,'outsider','pro')")
    stage = tmp_path/"stage"
    (stage/"files").mkdir(parents=True)
    data = np.sin(2*np.pi*np.arange(1000)[:,None]*np.array([8,10,13,17])/100)
    np.savetxt(stage/"files"/"sim.csv",data,delimiter=",",header="C3,C4,F3,F4",comments="")
    fid = webapp._commit_staged_upload(1,stage,["sim.csv"],dict(sampling_rate=100,units="uV"),show_quality=True)["id"]
    row = webapp.owned_file(fid,1)
    original = Path(row["path"]).read_bytes()
    def call(method, suffix="", body=None, user=1):
        route = next(r for r in webapp.app.routes if getattr(r,"path","")=="/api/files/{fid}/paradigms"+suffix and method in r.methods)
        headers = [(b"cookie",("eeg_session="+server.token(user,0)).encode())]
        request = Request(dict(type="http",method=method,route=route,headers=headers))
        args = {} if body is None else {"body":body}
        return route.endpoint(fid,request,**args)
    with pytest.raises(HTTPException) as err:
        call("GET",user=2)
    assert err.value.status_code==404
    templates = {t["id"]:t for t in call("GET")["templates"]}
    rest = dict(template="rest",goal="continuous",confirmed=True,channels=[],mapping={},
                stages=templates["rest"]["stages"],lock_stage=0)
    saved=call("POST",body={"config":rest})
    assert saved["assessment"]["status"]=="ready"
    task=dict(rest,template="imagery",goal="erp",mapping={"21":"左手","22":"左手","23":""},
              epoch=[-.2,.8],baseline=[-.2,0],lock_stage=2,expected=3,stages=templates["imagery"]["stages"])
    assert call("POST","/preview",{"config":task})["status"]=="blocked"
    rec=webapp._recording(row)
    with closing(server.connect()) as db,db:
        state=event_store.legacy_confirm(db,1,fid,rec,dict(confirmed=True,offset_seconds=0,
            events=[dict(label=str(i+21),onset_seconds=t) for i,t in enumerate([2,4,6])]))
    vid=state["active_version_id"]
    plan=call("POST",body=dict(config=task,event_version_id=vid))
    assert plan["assessment"]["counts"]=={"左手":2}
    grants=set(webapp.account(1)["permissions"])
    erd=call("POST",body=dict(config=dict(task,goal="erd"),event_version_id=vid))
    opts=dict(paradigm_id=plan["id"],layout="standard_1020",high_hz=40,event_labels=["22","21"])
    with closing(server.connect()) as db,db:
        continuous=dict(paradigm_id=saved["id"])
        paradigm_api.bind(db,1,fid,vid,continuous,grants)
        assert continuous["analysis_mode"]=="continuous" and continuous["event_version_id"] is None
        for invalid, status in [(dict(opts,epoch_tmin=-1),409),(dict(opts,event_labels=["21"]),409),
                                (dict(paradigm_id=erd["id"]),422)]:
            with pytest.raises(HTTPException) as err:
                paradigm_api.bind(db,1,fid,vid,invalid,grants)
            assert err.value.status_code == status
        paradigm_api.bind(db,1,fid,vid,opts,grants)
        event_store.confirm(db,1,fid,rec,dict(confirmed=True,revoke=True,revision=state["revision"]))
    assert {p["id"] for p in call("GET")["plans"] if p["stale"]} == {plan["id"],erd["id"]}
    with closing(server.connect()) as db,pytest.raises(HTTPException) as err:
        paradigm_api.bind(db,1,fid,None,dict(paradigm_id=plan["id"]),grants)
    assert err.value.status_code==409
    opts["compute_erp"]=True
    result,charts=webapp._compute_analysis(row,opts,grants)
    assert result["event_related"]["groups"]["左手"]["accepted_epochs"]==2
    assert result["event_context"]["filtered_count"]==1
    assert "paradigm" not in webapp._visible_result(result,grants-{"quality.read"})
    webapp._save_report_snapshot("offline-sample",row,result,charts)
    with closing(server.connect()) as db,db:
        snapshot=json.loads(db.execute("SELECT result FROM report_snapshots").fetchone()[0])
        assert snapshot["paradigm"]["id"]==plan["id"]
        db.execute("DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code='quality.read'")
    for method in ("GET","POST"):
        with pytest.raises(HTTPException) as err:
            call(method,body=None if method=="GET" else {"config":rest})
        assert err.value.status_code==403
    assert Path(row["path"]).read_bytes()==original
