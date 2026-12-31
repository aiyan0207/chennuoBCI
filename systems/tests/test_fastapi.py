from fastapi.testclient import TestClient
import math

def enable_analysis(client, fid, server):
    assert client.post(f"/api/files/{fid}/analyze", json={"background": True}).status_code == 403
    uid = client.get("/api/me").json()["id"]
    with server.connect() as db:
        db.execute("UPDATE users SET plan='pro' WHERE id=?", (uid,))
    assert client.get("/api/me").json()["effective_plan"] == "pro"
    assert "analysis.run" in client.get("/api/me").json()["permissions"]

def test_fastapi_routes_and_user_isolation(tmp_path, monkeypatch):
    from eeg_analysis import server, webapp
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"api.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"fastapi-test-secret")
    client_a=TestClient(webapp.app); client_b=TestClient(webapp.app)
    assert client_a.post("/api/register",json={"username":"fast_user_a","password":"password123"}).status_code==200
    assert client_b.post("/api/register",json={"username":"fast_user_b","password":"password456"}).status_code==200
    folder=client_a.post("/api/folders",json={"name":"Study"}).json()
    assert client_a.post("/api/folders",json={"name":" study "}).status_code==409
    assert client_b.post("/api/folders",json={"name":"Study"}).status_code==201
    uploaded=client_a.post("/api/files",data={"name":"sample.csv","sampling_rate":"2","units":"uV",
                                                "folder_id":str(folder["id"])},
                            files=[("files",("sample.csv",b"C3,C4\n1,2\n2,3\n3,4\n4,5\n","text/csv"))])
    assert uploaded.status_code==201
    fid=uploaded.json()["id"]
    detail=client_a.get(f"/api/files/{fid}")
    assert detail.status_code==200
    assert detail.json()["file_size_bytes"]==len(b"C3,C4\n1,2\n2,3\n3,4\n4,5\n")
    assert detail.json()["metadata"]["sampling_rate_hz"]==2
    assert detail.json()["metadata"]["recorded_at"] is None
    assert client_b.get(f"/api/files/{fid}").status_code==404
    preview=client_a.get(f"/api/files/{fid}/signal?channel=C3&start=0&points=100")
    assert preview.status_code==200 and preview.json()["channel"]=="C3"
    assert client_b.get(f"/api/files/{fid}/signal?channel=C3").status_code==404
    enable_analysis(client_a, fid, server)
    queued=client_a.post(f"/api/files/{fid}/analyze",json={"background":True,"channel":"C3","layout":"standard_1020"})
    assert queued.status_code==202
    job_id=queued.json()["job_id"]
    job=client_a.get(f"/api/analysis-jobs/{job_id}")
    assert job.status_code==200
    assert job.json()["status"]=="failed"
    assert job.json()["stage"]=="filtering"
    assert job.json()["source_metadata"]["channels"]==["C3","C4"]
    assert client_b.get(f"/api/analysis-jobs/{job_id}").status_code==404
    assert client_a.post(f"/api/files/{fid}/events",json={"events":[{"label":"event","onset_seconds":1}],
                                                           "offset_seconds":0,"confirmed":True}).status_code==201
    path = f"/api/files/{fid}/events"
    current = client_a.get(path).json()
    assert current["events"][0]["sample_index"] == 2
    assert client_b.get(path).status_code == 404
    assert client_a.post(f"/api/files/{fid}/analyze",json={
        "analysis_mode":"event","event_version_id":current["active_version_id"]+1}).status_code == 409
    assert client_a.post("/api/logout").json()["ok"]


def test_chunked_upload_resumes_and_commits_sidecar_files(tmp_path, monkeypatch):
    from eeg_analysis import server, webapp
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"chunked.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"chunk-test-secret")
    monkeypatch.setattr(webapp,"CHUNK_SIZE",8)
    owner=TestClient(webapp.app)
    other=TestClient(webapp.app)
    assert owner.post("/api/register",json={"username":"chunk_owner","password":"password123"}).status_code==200
    assert other.post("/api/register",json={"username":"chunk_other","password":"password456"}).status_code==200
    folder=owner.post("/api/folders",json={"name":"Chunk study"}).json()
    content=b"C3,C4\n1,2\n2,3\n3,4\n4,5\n"
    sidecar=b"event,onset\nstart,0\n"
    manifest={"files":[{"name":"recording.csv","size":len(content)},
                       {"name":"events.csv","size":len(sidecar)}],
              "main_file":"recording.csv","sampling_rate":2,"units":"uV","folder_id":folder["id"]}
    cancelled = owner.post("/api/uploads",json=manifest).json()["upload_id"]
    url = f"/api/uploads/{cancelled}"
    assert other.delete(url).status_code == 404
    assert owner.put(url+"/files/0/chunks/0",content=content[:8]).status_code == 200
    assert owner.delete(url).json()["cancelled"]
    assert owner.post(url+"/complete").status_code == 404
    assert owner.get("/api/files").json() == []
    created=owner.post("/api/uploads",json=manifest)
    assert created.status_code==201
    upload_id=created.json()["upload_id"]
    assert other.get(f"/api/uploads/{upload_id}").status_code==404
    assert owner.post(f"/api/uploads/{upload_id}/complete",json={}).status_code==409
    for index,data in enumerate((content,sidecar)):
        for chunk_index,start in enumerate(range(0,len(data),8)):
            chunk=data[start:start+8]
            sent=owner.put(f"/api/uploads/{upload_id}/files/{index}/chunks/{chunk_index}",
                           content=chunk,headers={"Content-Type":"application/octet-stream"})
            assert sent.status_code==200
    status=owner.get(f"/api/uploads/{upload_id}").json()
    assert status["files"][0]["received_chunks"]==list(range(status["files"][0]["chunk_count"]))
    complete=owner.post(f"/api/uploads/{upload_id}/complete",json={})
    assert complete.status_code==201,complete.text
    assert complete.json()["metadata"]["channels"]==["C3","C4"]
    assert owner.get("/api/files").json()[0]["name"]=="recording.csv"
    assert owner.get(f"/api/uploads/{upload_id}").status_code==404


def test_malformed_multipart_returns_diagnostic_code(tmp_path, monkeypatch):
    from eeg_analysis import server, webapp
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"multipart.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"multipart-test-secret")
    client=TestClient(webapp.app)
    assert client.post("/api/register",json={"username":"multipart_user","password":"password123"}).status_code==200
    response=client.post("/api/files",content=b"broken multipart body",
                         headers={"Content-Type":"multipart/form-data; boundary=broken"})
    assert response.status_code==400
    assert response.json()["code"]=="MULTIPART_PARSE_ERROR"


def test_background_analysis_returns_complete_result(tmp_path, monkeypatch):
    from eeg_analysis import server, webapp
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"analysis.sqlite3")
    monkeypatch.setattr(server,"SECRET",b"analysis-test-secret")
    client=TestClient(webapp.app)
    assert client.post("/api/register",json={"username":"analysis_user","password":"password123"}).status_code==200
    rows=["C3,C4,F3,F4"]
    rows.extend(",".join(str(math.sin(2*math.pi*f*i/100)) for f in (10,8,13,17)) for i in range(1000))
    upload=client.post("/api/files",data={"name":"analysis.csv","sampling_rate":"100","units":"uV"},
                       files=[("files",("analysis.csv",("\n".join(rows)+"\n").encode(),"text/csv"))])
    assert upload.status_code==201,upload.text
    fid=upload.json()["id"]
    enable_analysis(client, fid, server)
    queued=client.post(f"/api/files/{fid}/analyze",json={"background":True,"channel":"C3",
        "layout":"standard_1020","low_hz":0.5,"high_hz":40,"notch_hz":None})
    assert queued.status_code==202
    job=client.get(f"/api/analysis-jobs/{queued.json()['job_id']}")
    assert job.status_code==200
    assert job.json()["status"]=="complete"
    assert job.json()["progress"]==100
    assert job.json()["result"]["event_context"]["analysis_mode"] == "continuous"
    assert job.json()["result"]["event_related"]["status"] == "skipped"
    assert job.json()["result"]["spectrum"]["channel"]=="C3"
    assert len(job.json()["result"]["channel_bandpower"])==4
    # A plan change also applies to completed jobs, their partial data and historical PDF exports.
    from eeg_analysis import report_pdf
    from contextlib import closing
    with closing(server.connect()) as db, db:
        db.execute("""DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code IN
                      ('processing.ica','processing.reference','analysis.erp','analysis.psd','quality.read','event.manage')""")
    for action in ("preview","confirm"):
        assert client.post(f"/api/files/{fid}/events/{action}",json={}).status_code == 403
    assert "history" not in client.get(f"/api/files/{fid}/events").json()
    assert "quality" not in client.get(f"/api/files/{fid}").json()
    restricted=client.get(f"/api/analysis-jobs/{queued.json()['job_id']}").json()

    def verify_restricted(result):
        assert "quality" not in result and "spectrum" not in result
        assert "ica" not in result["preprocessing"] and "ica" not in result["event_related"]
        assert result["event_related"]["status"]=="skipped"
        assert "bandpower" in result
        assert all("bands" in v and "psd" not in v for v in result["channel_bandpower"])
    verify_restricted(restricted["result"])
    verify_restricted(restricted["partial_result"])
    captured = []
    def capture_pdf(row, result):
        captured.append(result)
        return b"%PDF-1.4\n%%EOF"
    monkeypatch.setattr(report_pdf,"render_pdf",capture_pdf)
    # Download-only access no longer authorizes generation from a bare snapshot.
    assert client.get(f"/api/reports/{queued.json()['job_id']}/pdf").status_code == 403
    assert not captured
    with closing(server.connect()) as db, db:
        db.execute("INSERT INTO plan_permissions VALUES('pro','report.generate')")
    assert client.get(f"/api/reports/{queued.json()['job_id']}/pdf").status_code == 200
    verify_restricted(captured[0])
    for options in ({"reference":"average"},{"ica_exclude":[0]},{"compute_erp":True}):
        assert client.post(f"/api/files/{fid}/analyze",json=options).status_code==403
    limited = client.post(f"/api/files/{fid}/analyze",json={"layout":"standard_1020","high_hz":40})
    assert limited.status_code==200,limited.text
    verify_restricted(limited.json())
    with closing(server.connect()) as db, db:
        db.execute("DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code IN ('analysis.run','processing.filter')")
    assert client.get(f"/api/files/{fid}/signal?channel=C3&highpass=1").status_code==403
    assert client.get(f"/api/files/{fid}/signal?channel=C3").status_code==200
