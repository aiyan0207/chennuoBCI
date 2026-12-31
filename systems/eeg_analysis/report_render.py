"""Render from a permission-filtered snapshot. Cache bundles are private, never served statically."""
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from zipfile import ZipFile, BadZipFile

from . import server
from .report_schema import REPORT_RENDERER_VERSION

_local = threading.local()
_locks = [threading.Lock() for _ in range(64)]
_MB = 1024 ** 2


def cache_hit():
    return getattr(_local, "hit", False)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@contextmanager
def locked(root, key):
    # Bounded stripes avoid accumulating one lock file per report.
    stripe = int(key[:8], 16) % len(_locks)
    root.mkdir(parents=True, exist_ok=True)
    with _locks[stripe], (root / f".{stripe}.lock").open("a+b") as handle:
        end = time.monotonic() + 120
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise TimeoutError("等待报告缓存超时")
                time.sleep(.1)
        yield


def discard(db, key):
    db.execute("DELETE FROM report_pdf_cache WHERE cache_key=?", (key,))
    if len(key) == 64 and all(c in "0123456789abcdef" for c in key):
        (server.DATA / "report_cache" / (key + ".zip")).unlink(missing_ok=True)


def purge(report_id):
    with closing(server.connect()) as db, db:
        for row in db.execute("SELECT cache_key FROM report_pdf_cache WHERE report_id=?", (report_id,)).fetchall():
            discard(db, row[0])


def read_bundle(path, row):
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
        return None
    with ZipFile(path) as bundle:
        charts = json.loads(bundle.read("manifest.json"))
        for i, chart in enumerate(charts):
            chart["files"] = {fmt: bundle.read(f"{i}.{fmt}") for fmt in chart["formats"]}
        return bundle.read("report.pdf"), charts


def save_bundle(path, key, report, grants, watermark, pdf, charts):
    manifest = json.dumps([{k:v for k,v in c.items() if k != "files"} for c in charts], ensure_ascii=False)
    now = time.time()
    limit = int(os.getenv("EEG_REPORT_CACHE_MAX_MB", "512")) * _MB
    ttl = float(os.getenv("EEG_REPORT_CACHE_TTL_DAYS", "30")) * 86400
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with ZipFile(tmp, "w") as bundle:
            bundle.writestr("manifest.json", manifest)
            bundle.writestr("report.pdf", pdf)
            for i, chart in enumerate(charts):
                for fmt in chart["formats"]:
                    bundle.writestr(f"{i}.{fmt}", chart["files"][fmt])
        size = tmp.stat().st_size
        if size > limit or len(pdf) > 20 * _MB or ttl <= 0:
            return
        checksum = hashlib.sha256(tmp.read_bytes()).hexdigest()
        with closing(server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM reports WHERE report_id=? AND deleted_at IS NULL",
                              (report["report_id"],)).fetchone():
                return
            used = size
            for row in db.execute("SELECT * FROM report_pdf_cache ORDER BY last_access_at DESC").fetchall():
                if row["expires_at"] <= now or used + row["size_bytes"] > limit:
                    discard(db, row["cache_key"])
                else:
                    used += row["size_bytes"]
            os.replace(tmp, path)
            db.execute("""INSERT OR REPLACE INTO report_pdf_cache
                (cache_key,report_id,owner_id,grants_hash,watermark,renderer_version,relative_path,
                 size_bytes,sha256,charts_manifest,created_at,last_access_at,expires_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, report["report_id"], report["owner_id"], digest(sorted(grants)), int(watermark),
                 REPORT_RENDERER_VERSION, path.relative_to(server.DATA).as_posix(), size,
                 checksum, manifest, now, now, now + ttl))
    finally:
        tmp.unlink(missing_ok=True)


def render(report, result, grants, *, watermark=False, draft=False):
    from . import report_pdf, report_charts
    _local.hit = False
    key = digest([report.get(k) for k in ("report_id","owner_id","snapshot_hash","template_hash",
                 "cover_json","sections_json","notes","request_hash")] +
                 [sorted(grants), watermark, draft, REPORT_RENDERER_VERSION])
    path = server.DATA / "report_cache" / (key + ".zip")
    with locked(path.parent, key):
        with closing(server.connect()) as db, db:
            row = db.execute("SELECT * FROM report_pdf_cache WHERE cache_key=?", (key,)).fetchone()
            if row and row["expires_at"] > time.time():
                try:
                    cached = read_bundle(path, row)
                except (OSError, ValueError, KeyError, BadZipFile):
                    cached = None
                if cached:
                    now = time.time()
                    db.execute("UPDATE report_pdf_cache SET last_access_at=?,expires_at=? WHERE cache_key=?",
                               (now, now + row["expires_at"] - row["last_access_at"], key))
                    _local.hit = True
                    return cached
            if row:
                discard(db, key)
            tpl = db.execute("SELECT relative_path FROM report_templates WHERE id=?",
                             (report["template_id"],)).fetchone()
            source = db.execute("SELECT * FROM files WHERE id=? AND owner=?",
                                (report["file_id"],report["owner_id"])).fetchone()
        report = dict(report, relative_path=tpl[0], draft=draft)
        sections = set(json.loads(report["sections_json"]))
        cover = json.loads(report["cover_json"])
        result = dict(result)
        if not result.get("chart_data") and "processing.read" in grants and source:
            from .core import load_recording
            try:
                rec = load_recording(source["path"], sampling_rate=source["rate"], units=source["units"])
                if rec.checksum == source["checksum"]:
                    result["chart_data"] = report_charts.legacy_raw(rec, result.get("selected_channel"))
            except (ValueError, OSError):
                pass
        stamp = datetime.fromtimestamp(report["analysis_time"]).strftime("%Y-%m-%d %H:%M")
        result["report_caption"] = " · ".join([cover.get("subject_code",""), report["report_no"],
            stamp, report["template_name"], str(report["template_version"]), REPORT_RENDERER_VERSION])
        charts = report_charts.build_charts(result, grants, sections)
        if report["template_format"] == "builtin":
            pdf = report_pdf.render_research(report, result, grants, charts)
        else:
            from .report_templates import render_docx
            pdf = report_pdf.frame_custom(render_docx(report, result, grants, charts), report, result, grants)
        if watermark:
            pdf = report_pdf.watermark_pdf(pdf)
        if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
            raise ValueError("报告输出无效")
        if not draft:
            save_bundle(path, key, report, grants, watermark, pdf, charts)
        return pdf, charts
