import numpy as np
import hashlib, sys
import pytest
from eeg_analysis.core import EEGError, Recording, load_csv, load_recording, quality_report, align_events, filter_recording, psd, bandpower, preprocess_event_related
def recording():
    t=np.arange(4000)/200
    return Recording(np.array([np.sin(2*np.pi*10*t),np.zeros_like(t)]),200,["C3","C4"],["uV","uV"],simulated=True)
def test_csv_requires_metadata_and_hash(tmp_path):
    f=tmp_path/"x.csv"; f.write_text("C3,C4\n1,2\n3,4\n",encoding="utf-8")
    with pytest.raises(EEGError): load_csv(f,sampling_rate=2,units="")
    r=load_csv(f,sampling_rate=2,units="uV")
    assert r.data.shape==(2,2) and len(r.checksum)==64
def test_mne_format_reader_uses_embedded_rate_and_only_eeg_channels(tmp_path,monkeypatch):
    import types
    from pathlib import Path
    f=tmp_path/"recording.edf"; f.write_bytes(b"edf-header-and-signal")
    class FakeRaw:
        ch_names=["C3","Status","C4"]
        first_samp=100
        def get_channel_types(self): return ["eeg","stim","eeg"]
        info={"sfreq":256.0,"custom_ref_applied":False}
        def get_data(self,*,picks,units):
            assert units=="uV"
            return np.array([[1,2,3],[4,5,6]])
    def read_raw(path,*,preload,verbose):
        assert path==str(f) and preload and verbose=="ERROR"
        return FakeRaw()
    fake=types.SimpleNamespace(__version__="1.9-test",
        io=types.SimpleNamespace(read_raw_edf=read_raw),
        find_events=lambda raw,**kwargs:np.array([[101,0,42]]),
        pick_types=lambda info,**kwargs:np.array([0,2]))
    monkeypatch.setitem(sys.modules,"mne",fake)
    rec=load_recording(f,checksum=hashlib.sha256(b"bundle").hexdigest())
    assert rec.sampling_rate==256 and rec.channels==["C3","C4"]
    assert rec.units==["µV","µV"] and rec.data.shape==(2,3)
    assert rec.checksum==hashlib.sha256(b"bundle").hexdigest()
    assert rec.trigger_events[0]["onset_seconds"]==1/256 and rec.trigger_events[0]["label"]=="42"
    assert rec.provenance[0]["non_eeg_channels_excluded"]==["Status"]
def test_quality_marks_unknown_items():
    q=quality_report(recording())
    assert q["score"] is not None and q["coverage_percent"]<100
    assert all(i["status"]=="not_assessable" for i in q["items"][2:])
def test_event_confirmation_and_bounds():
    r=recording(); e=[{"label":"start","onset_seconds":2}]
    with pytest.raises(EEGError): align_events(r,e,offset_seconds=0,confirmed=False)
    assert align_events(r,e,offset_seconds=0,confirmed=True)[0]["sample_index"]==400
    with pytest.raises(EEGError): align_events(r,[{"label":"late","onset_seconds":30}],offset_seconds=0,confirmed=True)
def test_filter_creates_version_and_preserves_source():
    r=recording(); original=r.data.copy(); out=filter_recording(r,low_hz=1,high_hz=40)
    assert r.version=="raw" and np.array_equal(r.data,original)
    assert out.version=="raw+filter" and not np.array_equal(out.data,original)
def test_psd_bands_and_nyquist():
    s=psd(recording(),channel="C3"); assert bandpower(s)["bands"]["Alpha"]["power"]>0
    with pytest.raises(EEGError): bandpower(s,{"impossible":(0,110)})

def test_event_related_preprocessing_baseline_rejection_and_raw_immutability():
    sfreq=100;t=np.arange(1200)/sfreq
    data=np.array([12*np.sin(2*np.pi*10*t+phase) for phase in (0,.2,.4,.6)])
    data=np.vstack([data,np.zeros_like(t)])
    data[0,620]+=1200
    rec=Recording(data.copy(),sfreq,["C3","C4","F3","F4","Cz"],["uV"]*5,simulated=True)
    original=rec.data.copy()
    events=[{"label":"stimulus","onset_seconds":3.0},{"label":"stimulus","onset_seconds":6.0}]
    processed,erp=preprocess_event_related(rec,events,layout="standard_1020",low_hz=1,high_hz=30,
        reference="average",epoch_tmin=-.2,epoch_tmax=.8,baseline_tmin=-.2,baseline_tmax=0,
        reject_peak_to_peak=200)
    group=erp["groups"]["stimulus"]
    assert erp["epoch_seconds"]==[-.2,.8]
    assert erp["baseline_seconds"]==[-.2,0]
    assert group["accepted_epochs"]==1 and group["rejected_epochs"]==1
    assert len(group["channels"]["C3"])==len(erp["time_seconds"])
    assert erp["preprocessing"]["interpolated_channels"]==["Cz"]
    baseline=[value for time,value in zip(erp["time_seconds"],group["channels"]["C3"]) if -.2<=time<=0]
    assert abs(float(np.mean(baseline)))<1e-9
    ica = erp["preprocessing"]["ica"]
    assert ica["method"] == "infomax"
    assert ica["components"] == erp["ica"]["component_count"] > 0
    assert ica["excluded_components"] == []
    assert np.array_equal(rec.data,original) and not np.array_equal(processed.data,original)


@pytest.mark.parametrize("compute_erp", [False, True])
def test_optional_ica_skips_fit_and_preserves_filtered_signal(compute_erp):
    rec = recording()
    original = rec.data.copy()
    stages = []
    processed, result = preprocess_event_related(
        rec, [{"label": "test", "onset_seconds": 1.0}], layout="none",
        detect_flat_channels=False, reference="recorded", use_ica=False,
        compute_erp=compute_erp, progress=lambda _, stage, msg: stages.append(stage))
    assert np.array_equal(rec.data, original)
    expected = filter_recording(rec, low_hz=.5, high_hz=45)
    np.testing.assert_allclose(processed.data, expected.data)
    assert processed.version == expected.version
    assert "ica" not in result and "ica" not in result["preprocessing"]
    assert "ica" not in stages
    assert result["preprocessing"]["use_ica"] is False
    assert result["preprocessing"]["compute_erp"] is compute_erp
    if compute_erp:
        assert result["groups"]["test"]["accepted_epochs"] == 1
        assert "erp" in stages
    else:
        assert result["status"] == "skipped"
        assert "groups" not in result and "time_seconds" not in result
        assert "epoching" not in stages and "erp" not in stages


def test_optional_erp_skips_averaging_but_keeps_ica():
    rec = Recording(np.random.default_rng(10).normal(size=(4,1200)),
                    200, ["C3","C4","F3","F4"], ["uV"]*4, simulated=True)
    processed, result = preprocess_event_related(
        rec, [{"label":"test","onset_seconds":1.0}], layout="none",
        compute_erp=False, baseline_tmin=None, baseline_tmax=None, reject_peak_to_peak=None)
    assert processed.version.endswith("+ica")
    assert result["ica"]["component_count"] > 0
    assert result["status"] == "skipped" and "groups" not in result


def test_optional_ica_rejects_exclusions_when_disabled():
    with pytest.raises(EEGError, match="未启用 ICA"):
        preprocess_event_related(recording(), [], use_ica=False, ica_exclude=[0])
