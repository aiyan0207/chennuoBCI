"""Isolated HTTP contract test with a stub for the speech/document engine."""
import sys
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
from eeg_analysis import server, webapp


def test_recognition_preview(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "preview.sqlite3")
    result = {"stages": [{"name": "准备", "kind": "prepare", "duration": 2}], "repeats": None}
    recognize = Mock(return_value=result)
    monkeypatch.setitem(sys.modules, "eeg_analysis.flow_recognize", SimpleNamespace(recognize=recognize))
    client, other = TestClient(webapp.app), TestClient(webapp.app)
    for actor, name in [(client, "owner"), (other, "outside")]:
        actor.post("/api/register", json={"username": name, "password": "test-only-123"}).raise_for_status()
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan='pro'")
        db.execute("INSERT INTO files(id,owner,name,metadata) SELECT 5,id,'test.csv','{}' FROM users WHERE username='owner'")
    url = "/api/files/5/paradigms/recognize"
    upload = {"file": ("speech.WAV", b"synthetic")}
    assert other.post(url, files=upload).status_code == 404
    assert client.post(url, files={"file": ("a.txt", b"")}).status_code == 422
    assert client.post(url, files={"file": ("a.txt", b"x" * (5*1024*1024+1))}).status_code == 413
    recognize.assert_not_called()
    assert client.post(url, files=upload).json() == result
    recognize.assert_called_once_with("speech.WAV", b"synthetic")
    for error, status in [(ValueError("格式错误"), 422), (RuntimeError("语音模型不可用"), 503)]:
        recognize.side_effect = error
        assert client.post(url, files=upload).status_code == status
    with closing(server.connect()) as db, db:
        for table in ("paradigm_plans", "paradigm_drafts", "event_versions"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        db.execute("DELETE FROM plan_permissions WHERE plan_id='pro' AND permission_code='event.manage'")
    assert client.post(url, files=upload).status_code == 403
