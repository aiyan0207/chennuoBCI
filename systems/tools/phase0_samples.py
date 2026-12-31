"""Generate synthetic-only B04 fixtures and check the current EEG primitives."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eeg_analysis import core

FS = 500
CHANNELS = ["C3", "C4"]
CSV_META = {"sampling_rate": FS, "units": "uV"}
OFFSET = 0.2
ATOL = 1e-9


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False), encoding="utf-8", newline="\n")


def wave(t):
    return np.array([10 * np.sin(2 * np.pi * 10 * t) + 4 * np.sin(2 * np.pi * 20 * t),
                     6 * np.sin(2 * np.pi * 10 * t)])


def generate(folder):
    data = wave(np.arange(16 * FS) / FS)
    flat = data.copy()
    flat[0, 1000:2500] = 0
    flat[1] = 0
    bad = data.copy()
    bad[0, 300] = np.nan
    for name, x in [("continuous", data), ("flat", flat), ("invalid", bad)]:
        np.savetxt(folder / f"{name}.csv", x.T, delimiter=",", header="C3,C4",
                   comments="", fmt="%.17g", encoding="utf-8")

    # The same signal supports a no-event case or an explicitly attached log.
    events = [{"onset_seconds": start + delay, "label": label, "duration_seconds": 0}
              for start in (4, 8, 12) for label, delay in (("cue", 0), ("action", .05))]
    write_json(folder / "events.json", events)
    # Analytic forward/backward Butterworth low-pass response away from edges.
    t = np.arange(-100, 401) / FS
    gains = {f: 1 / (1 + (np.tan(np.pi*f/FS) / np.tan(np.pi*45/FS))**8)
             for f in (10, 20)}
    a = 10 * gains[10] * np.sin(2 * np.pi * 10 * t)
    b = 4 * gains[20] * np.sin(2 * np.pi * 20 * t)
    expected = {
        "C3_power_uV2": {"Alpha": 50, "Beta": 8},
        "samples": [2100, 2125, 4100, 4125, 6100, 6125],
        "epoch_s": t.tolist(),
        "C3_erp_uV": {"cue": (a+b).tolist(), "action": (b-a).tolist()},
        "local_flat_C3_half_open": [1000, 2500],
    }
    write_json(folder / "expected.json", expected)
    write_json(folder / "manifest.json", {
        "simulated": True, **CSV_META, "reference": "synthetic_zero",
        "offset_seconds": OFFSET, "channels": CHANNELS, "samples_per_channel": 8000,
        "files_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(folder.iterdir())},
    })


def load(path):
    rec = core.load_csv(path, **CSV_META)
    rec.simulated = True
    rec.reference = "synthetic_zero"
    return rec


def check(folder):
    expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    rec = load(folder / "continuous.csv")
    np.testing.assert_equal(rec.channels, CHANNELS)
    np.testing.assert_equal(rec.data.shape, (2, 8000))
    before = rec.data.copy()
    spectrum = core.psd(rec, channel="C3", window_seconds=2, overlap=.5)
    peak = spectrum["frequencies_hz"][int(np.argmax(spectrum["psd"]))]
    np.testing.assert_equal(peak, 10)
    bands = core.bandpower(spectrum)["bands"]
    powers = {k: bands[k]["power"] for k in expected["C3_power_uV2"]}
    for name, reference in expected["C3_power_uV2"].items():
        np.testing.assert_allclose(powers[name], reference, atol=ATOL, rtol=0)
    _, none = core.preprocess_event_related(
        rec, [], layout="none", reference="recorded", use_ica=False)
    np.testing.assert_equal(none["status"], "no_events")

    events = json.loads((folder / "events.json").read_text(encoding="utf-8"))
    aligned = core.align_events(rec, events, offset_seconds=OFFSET, confirmed=True)
    np.testing.assert_equal([x["sample_index"] for x in aligned], expected["samples"])
    second = core.Recording(wave(np.arange(4000)/250), 250, CHANNELS, ["uV"] * 2,
                            simulated=True, reference="synthetic_zero")
    sample = core.align_events(second, [events[4]], offset_seconds=OFFSET, confirmed=True)
    np.testing.assert_equal(sample[0]["sample_index"], 3050)
    with np.testing.assert_raises(core.EEGError):
        core.align_events(rec, events, offset_seconds=OFFSET, confirmed=False)
    with np.testing.assert_raises(core.EEGError):
        load(folder / "invalid.csv")
    _, result = core.preprocess_event_related(
        rec, aligned, layout="none", reference="recorded", use_ica=False,
        low_hz=None, high_hz=45, notch_hz=None, epoch_tmin=-.2, epoch_tmax=.8,
        baseline_tmin=-.2, baseline_tmax=0, reject_peak_to_peak=150)
    np.testing.assert_allclose(result["time_seconds"], expected["epoch_s"], atol=1e-12, rtol=0)
    errors = {}
    for anchor, ref in expected["C3_erp_uV"].items():
        group = result["groups"][anchor]
        np.testing.assert_equal(group["accepted_epochs"], 3)
        measured = np.asarray(group["channels"]["C3"])
        np.testing.assert_allclose(measured, ref, atol=ATOL, rtol=0)
        errors[anchor] = float(np.max(np.abs(measured-ref)))
    np.testing.assert_array_equal(rec.data, before)
    items = core.quality_report(load(folder / "flat.csv"), flat_seconds=2)["items"]
    detected = next(i["channels"] for i in items if i["id"] == "flat_channels")
    np.testing.assert_equal("C4" in detected, True)
    return {"python": platform.python_version(), "numpy": np.__version__,
            "scipy": version("scipy"), "mne": version("mne"),
            "peak_Hz": peak, "power_uV2": powers, "max_erp_error_uV": errors,
            "flat_channels": detected, "checks": "passed",
            "local_flat_observation_only": "C3" in detected}


def run(folder):
    generate(folder)
    report = check(folder)
    write_json(folder / "observed.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Keep fixtures in a new directory only")
    output = parser.parse_args().output
    with tempfile.TemporaryDirectory(prefix="b04_") as tmp:
        os.environ["_MNE_FAKE_HOME_DIR"] = tmp
        os.environ["MPLCONFIGDIR"] = tmp
        folder = output if output is not None else Path(tmp) / "fixtures"
        folder.mkdir(exist_ok=False)
        run(folder)
