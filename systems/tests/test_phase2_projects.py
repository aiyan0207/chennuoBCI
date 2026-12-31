"""Synthetic acquisition paths, owner boundaries and signal screening."""
from contextlib import closing
import math
import numpy as np
import pytest
from fastapi.testclient import TestClient
from eeg_analysis import server, webapp, core


def test_acquisition_path(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"phase2.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"isolated-project-test")
    a,b = TestClient(webapp.app), TestClient(webapp.app)
    for user,name in [(a,"owner_phase2"),(b,"other_phase2")]:
        user.post("/api/register",json=dict(username=name,password="test-only-123")).raise_for_status()
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan='pro' WHERE username='owner_phase2'")
    project = a.post("/api/folders",json={"name":"P13"}).json()["id"]
    other = b.post("/api/folders",json={"name":"P14"}).json()["id"]
    data = ["C3,C4,F3,F4"] + [",".join(str(math.sin(i*f*math.pi/50)) for f in (10,8,13,17))
                             for i in range(1000)]
    def upload(n):
        response = a.post("/api/files",data=dict(folder_id=project,sampling_rate=100,units="uV"),
                          files={"files":(f"sim{n}.csv","\n".join(data).encode(),"text/csv")})
        response.raise_for_status()
        return response.json()["id"]
    ids = [upload(n) for n in range(4)]
    url = f"/api/files/{ids[0]}/assignment"
    assert a.get(url).json()["history"] == []
    assert b.get(url).status_code == 404
    assert a.get("/api/folders").json()[0]["unassigned_count"] == 4
    body = dict(project=project,revision=0,subject="s007",session="V1",batch="A",confirmed=True,reason="checked")
    assert b.put(url,json=body).status_code == 404
    assert a.put(url,json=dict(body,project=other)).status_code == 404
    assert a.put(url,json=dict(body,confirmed=False)).status_code == 422
    for fid,(session,batch) in zip(ids,[("V1","A"),("V1","A"),("V1","B"),("V2","A")]):
        a.put(f"/api/files/{fid}/assignment",json=dict(body,session=session,batch=batch)).raise_for_status()
    assert a.put(url,json=body).status_code == 409
    assert all(f["assignment"]["subject"]=="S007" for f in a.get("/api/files").json())
    runs = set()
    for _ in range(2):
        job = a.post(f"/api/files/{ids[0]}/analyze",json=dict(background=True,layout="standard_1020",
                    channel="C3",high_hz=40,use_ica=False,notch_hz=None))
        job.raise_for_status()
        jid = job.json()["job_id"]
        runs.add(jid)
        assert a.get(f"/api/analysis-jobs/{jid}").json()["status"] == "complete"
    assert len(runs)==2
    counts = a.get("/api/folders").json()[0]
    assert [counts[k+"_count"] for k in ("subject","session","batch","record","unassigned")]==[1,2,3,4,0]
    a.put(url,json=dict(body,revision=1,subject="S008")).raise_for_status()
    assert a.get("/api/folders").json()[0]["subject_count"] == 2
    clear = dict(project=project,revision=2,reason="verify",confirmed=True,clear=True)
    assert [r["subject"] for r in a.put(url,json=clear).json()["history"]]==[None,"S008","S007"]
    assert a.get("/api/folders").json()[0]["unassigned_count"] == 1


def test_local_flat_and_unknown_unit(tmp_path):
    rec = core.Recording(np.array([[0,1,1,1,1,2],[5]*6]),2,["C3","C4"],["raw","raw"],simulated=True)
    items = core.quality_report(rec,amplitude_limit_uv=1)["items"]
    assert items[1]["local_channels"]==["C3"] and items[1]["channels"]==["C4"]
    assert items[1]["intervals"][0]["start_seconds"]==.5
    assert items[1]["intervals"][0]["end_seconds"]==2.5
    assert items[2]["score"] is None and rec.metadata()["read_warnings"]
    with pytest.raises(core.EEGError,match="单位"):
        core.preprocess_event_related(rec,[])
    p = tmp_path/"invalid.csv"
    p.write_text("C3,C4\n1,2\n3,NaN")
    with pytest.raises(core.EEGError,match="3.*C4"):
        core.load_csv(p,sampling_rate=100,units="uV")


def test_brainvision_bundle(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"bundle.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"bundle-test")
    client = TestClient(webapp.app)
    client.post("/api/register",json=dict(username="bundle_test",password="test-only-123")).raise_for_status()
    header = """Brain Vision Data Exchange Header File Version 1.0
[Common Infos]
Codepage=UTF-8
DataFile=sim.eeg
MarkerFile=sim.vmrk
DataFormat=BINARY
DataOrientation=MULTIPLEXED
NumberOfChannels=2
SamplingInterval=2000
[Binary Infos]
BinaryFormat=INT_16
[Channel Infos]
Ch1=C3,,1,µV
Ch2=C4,,1,µV
"""
    markers = """Brain Vision Data Exchange Marker File, Version 1.0
[Common Infos]
Codepage=UTF-8
DataFile=sim.eeg
[Marker Infos]
Mk1=Stimulus,S  1,501,5,0
"""
    parts = [("files",("sim.vhdr",header.encode())),("files",("sim.vmrk",markers.encode())),
             ("files",("sim.eeg",np.arange(3000,dtype="<i2").tobytes()))]
    for index in (1,2):
        response = client.post("/api/files",files=parts[:index]+parts[index+1:])
        assert response.status_code==422 and parts[index][1][0] in response.text
        assert client.get("/api/files").json()==[]
    result=client.post("/api/files",files=parts)
    assert result.status_code==201,result.text
    fid=result.json()["id"]
    assert result.json()["metadata"]["sampling_rate_hz"]==500
    assert result.json()["metadata"]["embedded_event_count"]==1
    assert client.get(f"/api/files/{fid}").json()["event_status"]=="pending"
    assert len(client.get("/api/files").json())==1
