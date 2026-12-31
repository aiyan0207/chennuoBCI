"""Simulated events only. No connection to project data."""
from contextlib import closing

import numpy as np
import pytest
from fastapi import HTTPException

from eeg_analysis import event_store as store, server
from eeg_analysis.core import Recording


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "events.sqlite3")
    with closing(server.connect()) as conn:
        yield conn


@pytest.fixture
def rec():
    return Recording(np.zeros((1,5000)), 500, ["Cz"], ["µV"], simulated=True)


def manual(t, label="21"):
    return dict(revision=0, sources=["manual"], offset_seconds=0,
                events=[dict(onset_seconds=t, label=label)])


def test_merge_and_snapshot(db, rec):
    rec.embedded_events = [dict(onset_seconds=2, label="21"),dict(onset_seconds=3,label="22")]
    body = dict(manual(1.9), sources=["embedded","external"], offset_seconds=.1, excluded_labels=["22"])
    assert store.read(db,1,2,rec)["events"] == []
    first = store.preview(db,1,2,rec,body)
    assert first["conflicts"][0]["sample_index"] == 1000
    assert store.active_id(db,1,2) is None
    with pytest.raises(HTTPException) as exc:
        store.confirm(db,1,2,rec,dict(body,confirmed=True,preview_hash=first["preview_hash"]))
    assert exc.value.status_code == 409
    body["deduplicate"] = True
    preview = store.preview(db,1,2,rec,body)
    request = dict(body, confirmed=True, preview_hash=preview["preview_hash"])
    saved = store.confirm(db,1,2,rec,request)
    assert len(saved["events"]) == 1
    assert store.confirm(db,1,2,rec,request)["revision"] == 1
    assert store.active_id(db,2,2) is None
    with pytest.raises(HTTPException) as exc:
        store.confirm(db,1,2,rec,dict(request,offset_seconds=.2))
    assert exc.value.status_code == 409
    store.confirm(db,1,2,rec,dict(revision=1,revoke=True,confirmed=True))
    assert store.read(db,1,2,rec)["events"] == []
    assert store.read(db,1,2,rec,saved["active_version_id"])["events"] == preview["events"]


@pytest.mark.parametrize("value", [-.01,10,None,False,"x"])
def test_invalid_onset(db, rec, value):
    with pytest.raises(HTTPException) as exc:
        store.preview(db,1,2,rec,manual(value))
    assert exc.value.status_code == 422


def test_boundary_and_concurrent(db, rec):
    body = manual(9.998)
    assert store.preview(db,1,2,rec,body)["events"][0]["sample_index"] == 4999
    body["events"].append(dict(label="22",onset_seconds=9.998))
    assert store.preview(db,1,2,rec,body)["conflicts"][0]["type"] == "concurrent"
    body["allow_concurrent"] = True
    assert len(store.preview(db,1,2,rec,body)["events"]) == 2
    with pytest.raises(HTTPException) as exc:
        store.confirm(db,1,2,rec,dict(body,confirmed="false"))
    assert exc.value.status_code == 422
    body["events"][0]["duration_seconds"] = .1
    with pytest.raises(HTTPException):
        store.preview(db,1,2,rec,body)


def test_linked_never_shifted_twice(db, rec):
    body = dict(manual(1.9),offset_seconds=.1)
    result = store.preview(db,1,2,rec,body)
    store.confirm(db,1,2,rec,dict(body,confirmed=True,preview_hash=result["preview_hash"]))
    linked = store.preview(db,1,2,rec,dict(revision=1,sources=["linked"],offset_seconds=.1))
    assert linked["events"][0]["sample_index"] == 1000


def test_no_events_and_notes(db, rec):
    assert store.read(db,1,2,rec)["status"] == "none"
    rec.embedded_events = [dict(label="BAD movement",onset_seconds=0)]
    assert store.read(db,1,2,rec)["status"] == "notes"
    rec.event_errors = ["Status channel unavailable"]
    assert store.read(db,1,2,rec)["status"] == "error"


def test_upgrade_preserves_aligned_legacy_events(tmp_path, monkeypatch, rec):
    import sqlite3
    import json
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "simulated-v8.sqlite3")
    # Build an isolated v8 fixture by stopping before the new migration.
    with monkeypatch.context() as patch:
        patch.setattr(store, "migrate", lambda db: None)
        with closing(server.connect()) as db, db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 8
            payload = json.dumps([dict(onset_seconds=2,label="21",sample_index=1000)])
            db.execute("INSERT INTO events(file_id,owner,payload,created) VALUES(2,1,?,0)",(payload,))
    for _ in range(2):
        with closing(server.connect()) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 15
            assert store.read(db,1,2,rec)["status"] == "pending"
            result = store.preview(db,1,2,rec,dict(sources=["linked"],revision=0,offset_seconds=.1))
            assert result["events"][0]["sample_index"] == 1000
            assert db.execute("SELECT payload FROM events").fetchone()[0] == payload
    backups = list(tmp_path.glob("eeg-before-v9-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as before:
        assert before.execute("PRAGMA user_version").fetchone()[0] == 8
        assert before.execute("SELECT payload FROM events").fetchone()[0] == payload
