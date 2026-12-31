"""Synthetic phase 2 timing and traceability checks."""
from contextlib import closing

import numpy as np
import pytest
from fastapi import HTTPException
from eeg_analysis import event_store as store, server
from eeg_analysis.core import Recording
from eeg_analysis.event_timing import remap_events


@pytest.fixture
def timing(tmp_path,monkeypatch):
    monkeypatch.setattr(server,"DATA",tmp_path)
    monkeypatch.setattr(server,"DB",tmp_path/"events.sqlite3")
    rec = Recording(np.zeros((1,15000)),500,["Cz"],["µV"],simulated=True)
    with closing(server.connect()) as db:
        yield db,rec


def body():
    return dict(revision=0,sources=["external"],offset_seconds=.2,
                events=[dict(label="A",onset_seconds=12),
                        dict(label="B",onset_seconds=12.0014,duration_seconds=0),
                        dict(label="C",onset_seconds=14,duration_seconds=2)],
                sync_points=[dict(source_seconds=1,eeg_seconds=1.2,reliable=True),
                             dict(source_seconds=21,eeg_seconds=21.24,reliable=True),
                             dict(source_seconds=12,eeg_seconds=28,reliable=False)])


def test_drift_and_concurrent_remap(timing):
    db,rec=timing
    data=body()
    preview=store.preview(db,1,2,rec,data)
    evidence=preview["alignment"]
    assert evidence["drift_ppm"]==pytest.approx(2000)
    assert evidence["max_abs_residual_ms"]==pytest.approx(40)
    assert evidence["max_abs_fit_residual_ms"]==pytest.approx(0,abs=1e-9)
    assert evidence["range_seconds"]==[1,21]
    saved=store.confirm(db,1,2,rec,dict(data,confirmed=True,preview_hash=preview["preview_hash"]))
    assert saved["alignment"]==evidence
    assert saved["history"][0]["confirmed_by"]==1
    assert saved["history"][0]["source_id"]==saved["source_id"]
    events=saved["events"]
    assert [e["duration_status"] for e in events]==["unknown","instant","known"]
    assert [e["duration_seconds"] for e in events]==[None,0,2]
    assert [e["sample_index"] for e in events[:2]]==[6100,6101]
    mapped=remap_events(events,250,7500)
    assert [e["sample_index"] for e in mapped[:2]]==[3050,3050]
    assert mapped[1]["quantization_error_seconds"]==pytest.approx(-.0014)
    assert len({e["event_id"] for e in mapped})==3
    assert remap_events(mapped,500,15000)==events
    reused=store.preview(db,1,2,rec,dict(revision=1,sources=["linked"],offset_seconds=99))
    assert reused["events"][0]["event_id"]==events[0]["event_id"]
    assert reused["events"][0]["applied_offset_seconds"]==.2
    assert reused["events"][0]["sample_index"]==6100
    with pytest.raises(ValueError):
        remap_events(events,250,3050)


def test_insufficient_sync(timing):
    db,rec=timing
    data=body()
    data["sync_points"]=data["sync_points"][:1]
    preview=store.preview(db,1,2,rec,data)
    assert preview["alignment"]["status"]=="insufficient"
    assert preview["alignment"]["drift_ppm"] is None
    with pytest.raises(HTTPException) as exc:
        store.confirm(db,1,2,rec,dict(body(),confirmed=True,preview_hash=preview["preview_hash"]))
    assert exc.value.status_code==409


@pytest.mark.parametrize("change", [dict(reliable=1),dict(source_seconds=1),dict(eeg_seconds=30),
                                    dict(source_seconds=float("nan")),dict(eeg_seconds=.8)])
def test_invalid_sync(timing,change):
    db,rec=timing
    data=body()
    data["sync_points"][1].update(change)
    with pytest.raises(HTTPException) as exc:
        store.preview(db,1,2,rec,data)
    assert exc.value.status_code==422
