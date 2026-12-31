"""Owner-scoped report generation and delivery. Only completed analysis snapshots are inputs."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import secrets
import sqlite3
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from . import server as storage

router = APIRouter(prefix="/api/reports")
log = logging.getLogger(__name__)
pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report")
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
RIGHTS = {
    "basic": {"recording.read"}, "quality": {"quality.read"},
    "preprocessing": {"processing.read"}, "ica": {"processing.ica"},
    "erp": {"analysis.erp"}, "psd": {"analysis.psd"},
    "bandpower": {"analysis.bandpower"}, "topomap": {"analysis.bandpower", "recording.read"},
}
TYPES = {"quality": "数据质量报告", "resting": "静息态脑电报告", "erp": "ERP 分析报告",
         "preprocessing": "预处理报告", "comprehensive": "综合分析报告", "custom": "自定义科研报告"}
PRESETS = {"quality": ["basic", "quality"], "resting": ["basic", "psd", "bandpower", "topomap"],
           "erp": ["basic", "erp", "preprocessing"], "preprocessing": ["basic", "quality", "preprocessing", "ica"]}
LIMITS = dict(title=80, project_name=40, experiment_name=40, institution=60, subject_code=24, age=3,
              sex=8, group=24, device=40, recorded_at=16, paradigm=40, eyes_state=12,
              event_types=80, analyst=24, notes=500)
GENERATE = ("report.generate", "analysis.read")
SELECT = """SELECT r.*, s.file_id, t.category,
    EXISTS(SELECT 1 FROM report_archives a WHERE a.report_id=r.report_id AND a.revoked_at IS NULL) AS archived
    FROM reports r JOIN report_snapshots s ON s.job_id=r.job_id AND s.owner=r.owner_id
    JOIN report_templates t ON t.id=r.template_id WHERE r.owner_id=? AND r.deleted_at IS NULL"""


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def require(user, *codes):
    if not {"report.read", *codes}.issubset(user["permissions"]):
        raise HTTPException(403, "当前版本未包含此功能")


def actor(request, *codes):
    from .webapp import current_user
    current_user(request)
    user = request.state.account
    require(user, *codes)
    if request.method != "GET":
        try:
            origin = urlsplit(request.headers.get("origin") or request.headers.get("referer", ""))
            if origin.scheme != request.url.scheme or origin.netloc.lower() != request.url.netloc.lower():
                raise ValueError
        except ValueError:
            raise HTTPException(403, "请从本站页面提交")
    return user


def cover_fields(data, notes, defaults):
    if not isinstance(data, dict) or data.keys() - LIMITS.keys():
        raise HTTPException(400, "封面字段不合法")
    values = {**defaults, **data}
    if notes is not None:
        values["notes"] = notes
    for key, limit in LIMITS.items():
        value = values.get(key, "")
        if key == "age" and type(value) is int:
            value = str(value)
        if not isinstance(value, str):
            raise HTTPException(400, f"{key} 需为文本")
        text = "".join(c for c in unicodedata.normalize("NFC", value)
                       if not unicodedata.category(c).startswith("C") or key == "notes" and c == "\n").strip()
        if len(text) > limit or (not text and key in ("subject_code", "title")):
            raise HTTPException(400, f"请检查字段 {key}，最多 {limit} 字")
        values[key] = text
    if values["age"] and (not values["age"].isdecimal() or int(values["age"]) > 120):
        raise HTTPException(400, "年龄应为 0 至 120 的整数")
    if values["sex"] not in ("", "女", "男", "其他", "未说明") or values["eyes_state"] not in (
            "", "睁眼", "闭眼", "混合", "未说明"):
        raise HTTPException(400, "性别或睁闭眼状态不合法")
    date = values["recorded_at"]
    if date:
        try:
            fmt = "%Y-%m-%d" if len(date) == 10 else "%Y-%m-%d %H:%M"
            if datetime.strptime(date, fmt).strftime(fmt) != date:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "采集时间格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM")
    return values


def supported(template):
    if template["format"] == "builtin":
        return list(RIGHTS)
    return [x for x in json.loads(template["validation_summary"] or "{}").get("sections_supported", [])
            if x in RIGHTS]


def allowed(db, template, user):
    return template["format"] == "builtin" or (
        "report.custom_template" in user["permissions"] and
        db.execute("SELECT 1 FROM report_template_plans WHERE template_id=? AND plan_id=?",
                   (template["id"], user["effective_plan"])).fetchone() is not None)


def template_for(db, user, tid, bound=False):
    row = db.execute("SELECT * FROM report_templates WHERE id=?", (tid,)).fetchone()
    if not row or row["status"] not in (("enabled", "disabled") if bound else ("enabled",)):
        raise HTTPException(409, "模板不可用")
    if not allowed(db, row, user):
        raise HTTPException(403, "当前版本未授权该模板")
    return row


@router.get("/templates")
def templates(request: Request):
    user = actor(request, *GENERATE)
    items = []
    with closing(storage.connect()) as db:
        for row in db.execute("SELECT * FROM report_templates WHERE status='enabled' ORDER BY id"):
            if allowed(db, row, user):
                item = {k: row[k] for k in ("id", "family_id", "version", "name", "format", "category", "is_default")}
                sections = supported(row)
                item.update(sections_supported=sections, chapter_presets=[
                    x for x in PRESETS.get(row["category"], RIGHTS) if x in sections])
                items.append(item)
    if not any(t["is_default"] for t in items):
        for t in items:
            t["is_default"] = t["format"] == "builtin"
    return JSONResponse(items, headers=HEADERS)


def available(result, grants):
    event = result.get("event_related") or {}
    fields = {"basic": result.get("source_metadata"), "quality": result.get("quality"),
              "ica": event.get("ica"), "erp": event.get("groups"), "preprocessing": result.get("preprocessing"),
              "psd": result.get("spectrum"), "bandpower": result.get("bandpower"),
              "topomap": result.get("channel_bandpower") and result.get("source_metadata", {}).get("channel_positions")}
    return [s for s in RIGHTS if RIGHTS[s].issubset(grants) and fields[s]]


def subject(db, uid, fid):
    salt = db.execute("SELECT salt FROM users WHERE id=?", (uid,)).fetchone()[0]
    return "S-" + digest(f"{uid}:{fid}:{salt}")[:6]


@router.get("/sources")
def sources(request: Request):
    user = actor(request, *GENERATE)
    items = []
    with closing(storage.connect()) as db:
        for row in db.execute("SELECT * FROM report_snapshots WHERE owner=? ORDER BY finished_at DESC", (user["id"],)):
            item = {k: row[k] for k in ("job_id", "file_id", "finished_at", "derived_version")}
            result = json.loads(row["result"])
            sections = available(result, user["permissions"])
            code = subject(db, user["id"], row["file_id"])
            item.update(subject_code=code, name=row["name"] if "recording.read" in user["permissions"] else code,
                        sections_available=sections, summary="、".join(sections),
                        section_reasons={s: "当前分析结果不包含此内容" if RIGHTS[s].issubset(user["permissions"])
                                         else "当前版本未包含此功能" for s in RIGHTS if s not in sections})
            items.append(item)
    return JSONResponse(items, headers=HEADERS)


def snapshot(db, uid, job):
    row = db.execute("SELECT * FROM report_snapshots WHERE owner=? AND job_id=?", (uid, job)).fetchone()
    if not row:
        raise HTTPException(404, "找不到该分析快照")
    return row


def prepare(db, user, body, key=None):
    job, tid, sections = (body.get(k) for k in ("job_id", "template_id", "sections"))
    if not isinstance(job, str) or type(tid) is not int or not 0 < tid < 2**63:
        raise HTTPException(400, "请选择分析快照和模板")
    if not isinstance(sections, list) or not sections or not all(type(x) is str and x in RIGHTS for x in sections):
        raise HTTPException(400, "请至少选择一项有效章节")
    if key is not None and not 0 < len(key) <= 128:
        raise HTTPException(400, "请求标识长度不合法")
    uid = user["id"]
    snap = snapshot(db, uid, job)
    template = template_for(db, user, tid)
    selected = [s for s in RIGHTS if s in sections]
    if not set(selected).issubset(supported(template)):
        raise HTTPException(400, "模板不支持所选章节")
    if any(not RIGHTS[s].issubset(user["permissions"]) for s in selected):
        raise HTTPException(403, "无权生成所选章节")
    if not set(selected).issubset(available(json.loads(snap["result"]), user["permissions"])):
        raise HTTPException(409, "分析快照缺少所选章节内容")
    code = subject(db, uid, snap["file_id"])
    category = TYPES[template["category"]]
    cover = cover_fields(body.get("cover", {}), body.get("notes"),
                         dict(title=f"{code}-{category}", subject_code=code, analyst=user["username"][:24]))
    grants = sorted(user["permissions"])
    request_hash = digest(canonical([job, tid, selected, cover, template["sha256"], grants]))
    now = time.time()
    return dict(job_id=job, owner_id=uid, template_id=tid, template_hash=template["sha256"],
                template_name=template["name"], template_version=template["version"], template_format=template["format"],
                snapshot_hash=digest(snap["result"] + snap["chart_data"]), cover_json=canonical(cover),
                sections_json=canonical(selected), grants_snapshot=canonical(grants), notes=cover["notes"],
                created_at=now, request_key=key, request_hash=request_hash, status="queued")


def audit(db, report, action, error="", **detail):
    try:
        db.execute("""INSERT INTO report_audit(actor_id,owner_id,report_id,template_id,action,result,
                    reason_code,detail,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                   (report["owner_id"], report["owner_id"], report["report_id"], report["template_id"],
                    action, "failed" if error else "ok", error, canonical(detail), time.time()))
    except sqlite3.Error:
        log.exception("Report audit failed: %s", action)


def lookup(db, uid, rid):
    row = db.execute(SELECT+" AND r.report_id=?", (uid, rid)).fetchone()
    if not row:
        raise HTTPException(404, "报告不存在或无权访问")
    return dict(row)


def metadata(row, full=False):
    cover = json.loads(row["cover_json"])
    item = {k: row[k] for k in ("report_id", "report_no", "job_id", "file_id", "template_id", "category",
                              "template_name", "template_version", "status", "error_code", "error_message",
                              "created_at", "finished_at", "archived")}
    item.update(title=cover["title"], subject_code=cover["subject_code"])
    if full:
        item.update(cover=cover, sections=json.loads(row["sections_json"]), template_hash=row["template_hash"],
                    grants_snapshot=json.loads(row["grants_snapshot"]))
    return item


@router.get("/items")
def items(request: Request):
    uid = actor(request)["id"]
    params = request.query_params
    sql, args = SELECT, [uid]
    for field, col in (("file_id", "s.file_id"), ("template_id", "r.template_id"),
                       ("status", "r.status"), ("category", "t.category")):
        if params.get(field):
            sql += f" AND {col}=?"
            args.append(params[field])
    if params.get("q"):
        sql += """ AND instr(lower(r.report_no || ' ' || json_extract(r.cover_json,'$.title')
                || ' ' || json_extract(r.cover_json,'$.subject_code') || ' ' || r.template_name),lower(?))>0"""
        args.append(params["q"].strip())
    try:
        limit = int(params.get("limit", "20"))
        if not 1 <= limit <= 100:
            raise ValueError
        for bound, sign in (("from", ">="), ("to", "<")):
            if params.get(bound):
                dt = datetime.strptime(params[bound], "%Y-%m-%d")
                sql += f" AND r.created_at{sign}?"
                args.append((dt + timedelta(days=int(bound == "to"))).timestamp())
    except (ValueError, OSError, OverflowError):
        raise HTTPException(400, "分页或日期参数不合法")
    with closing(storage.connect()) as db:
        total = db.execute("SELECT count(*) FROM ("+sql+")", args).fetchone()[0]
        if params.get("cursor"):
            prev = lookup(db, uid, params["cursor"])
            sql += " AND (r.created_at, r.report_id)<(?,?)"
            args.extend([prev["created_at"], prev["report_id"]])
        rows = db.execute(sql+" ORDER BY r.created_at DESC,r.report_id DESC LIMIT ?", [*args, limit+1]).fetchall()
    return JSONResponse(dict(items=[metadata(r) for r in rows[:limit]], total=total,
                             next_cursor=rows[limit-1]["report_id"] if len(rows)>limit else None), headers=HEADERS)


@router.get("/items/{report_id}")
def detail(request: Request, report_id: str):
    uid = actor(request)["id"]
    with closing(storage.connect()) as db:
        return JSONResponse(metadata(lookup(db, uid, report_id), True), headers=HEADERS)



def produce(record, *codes, draft=False, preview=False, background=False):
    from . import report_render
    from .webapp import account, _visible_result
    user = account(record["owner_id"])
    require(user, *codes)
    grants = set(user["permissions"]).intersection(json.loads(record["grants_snapshot"]))
    with closing(storage.connect()) as db:
        template = template_for(db, user, record["template_id"], bound=not draft)
        if template["sha256"] != record["template_hash"]:
            raise HTTPException(409, "报告模板版本不匹配")
        snap = snapshot(db, user["id"], record["job_id"])
    if digest(snap["result"] + snap["chart_data"]) != record["snapshot_hash"]:
        raise HTTPException(409, "分析快照校验失败")
    result = _visible_result(json.loads(snap["result"]), grants)
    visible = available(result, grants)
    sections = [s for s in json.loads(record["sections_json"]) if s in visible]
    if background and sections != json.loads(record["sections_json"]):
        raise HTTPException(403, "排队期间章节权限已变化，请重新选择")
    if not sections:
        raise HTTPException(409, "当前权限下没有可显示的报告章节")
    result["chart_data"] = json.loads(snap["chart_data"] or "{}")
    cover = json.loads(record["cover_json"])
    cover.update(report_no=record["report_no"], report_type=TYPES[template["category"]],
                 template_name=record["template_name"], template_version=record["template_version"],
                 algorithm_version=snap["derived_version"],
                 generated_at=datetime.fromtimestamp(record["created_at"]).strftime("%Y-%m-%d %H:%M"))
    context = dict(record, sections_json=canonical(sections), file_id=snap["file_id"], username=user["username"],
                   category=template["category"], analysis_time=snap["finished_at"], cover_json=canonical(cover),
                   finished_at=record.get("finished_at") or record["created_at"])
    watermark = draft or (preview and "report.download" not in user["permissions"])
    try:
        pdf, charts = report_render.render(context, result, grants, watermark=watermark, draft=draft)
    except HTTPException:
        raise
    except TimeoutError:
        raise HTTPException(503, "报告生成超时，请稍后重试")
    except Exception as exc:
        log.exception("Render failed for %s", record["report_id"])
        raise HTTPException(500, "报告生成失败，请检查模板和渲染环境") from exc
    if background:
        # The worker may finish after a plan change. It never delivers bytes.
        # The final conditional UPDATE in generate also rejects deleted reports.
        with closing(storage.connect()) as db:
            lookup(db, user["id"], record["report_id"])
            snapshot(db, user["id"], record["job_id"])
        return
    current = account(user["id"], user["session_version"])
    require(current, *codes)
    with closing(storage.connect()) as db:
        if not draft:
            lookup(db, current["id"], record["report_id"])
        template_for(db, current, record["template_id"], bound=not draft)
    if set(current["permissions"]) != set(user["permissions"]):
        raise HTTPException(403, "版本权限已变化，请刷新后重试")
    return pdf, charts, grants


def recover():
    with closing(storage.connect()) as db, db:
        db.execute("""UPDATE reports SET status='failed', error_code='cancelled',
                  error_message='服务重启，生成任务已中断，请重试', finished_at=?
                  WHERE status IN ('queued','generating') AND deleted_at IS NULL""", (time.time(),))


def generate(uid, rid):
    with closing(storage.connect()) as db, db:
        if not db.execute("""UPDATE reports SET status='generating', started_at=?
                          WHERE report_id=? AND owner_id=? AND status='queued' AND deleted_at IS NULL""",
                          (time.time(), rid, uid)).rowcount:
            return
        row = lookup(db, uid, rid)
    error, message = "", ""
    try:
        produce(row, *GENERATE, background=True)
    except HTTPException as exc:
        error = {401: "permission_denied", 403: "permission_denied", 404: "cancelled",
                 503: "renderer_unavailable", 409: "no_visible_sections"}.get(exc.status_code, "render_failed")
        message = str(exc.detail) if exc.status_code < 500 else "报告生成失败，请检查渲染环境后重试"
    except Exception:
        log.exception("Report job failed: %s", rid)
        error, message = "render_failed", "报告生成失败，请重试"
    with closing(storage.connect()) as db, db:
        if db.execute("""UPDATE reports SET status=?,finished_at=?,error_code=?,error_message=?
                      WHERE report_id=? AND status='generating' AND deleted_at IS NULL""",
                      ("failed" if error else "ready", time.time(), error, message, rid)).rowcount:
            audit(db, row, "generate", error)


def check_limit(db, uid):
    if db.execute("""SELECT count(*) FROM reports WHERE owner_id=? AND deleted_at IS NULL
                    AND status IN ('queued','generating')""", (uid,)).fetchone()[0] >= 3:
        raise HTTPException(429, "当前生成任务过多，请稍后再试")


def accepted(row, submit=True):
    if submit:
        pool.submit(generate, row["owner_id"], row["report_id"])
    return JSONResponse({k: row[k] for k in ("report_id", "report_no", "status")},
                        status_code=202 if row["status"] in ("queued", "generating") else 200, headers=HEADERS)


@router.post("/items")
def create(request: Request, body: dict):
    user = actor(request, *GENERATE)
    key = request.headers.get("idempotency-key")
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = prepare(db, user, body, key)
        if key:
            old = db.execute("SELECT * FROM reports WHERE owner_id=? AND request_key=?", (user["id"], key)).fetchone()
            if old:
                if old["deleted_at"] or old["request_hash"] != row["request_hash"]:
                    raise HTTPException(409, "该请求标识已被其他报告使用")
                return accepted(old, False)
        check_limit(db, user["id"])
        row["report_id"] = "rpt_" + secrets.token_hex(6)
        number = time.strftime("R%Y%m%d-")
        while True:
            row["report_no"] = number + f"{secrets.randbelow(1000000):06d}"
            if not db.execute("SELECT 1 FROM reports WHERE report_no=?", (row["report_no"],)).fetchone():
                break
        db.execute(f"INSERT INTO reports ({','.join(row)}) VALUES ({','.join(':'+k for k in row)})", row)
        audit(db, row, "create")
    return accepted(row)


@router.post("/items/{report_id}/retry")
def retry(request: Request, report_id: str):
    user = actor(request, *GENERATE)
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = lookup(db, user["id"], report_id)
        if row["status"] != "failed":
            raise HTTPException(409, "仅失败任务可重试")
        template_for(db, user, row["template_id"], bound=True)
        check_limit(db, user["id"])
        db.execute("""UPDATE reports SET status='queued',error_code='',error_message='',started_at=NULL,
                      finished_at=NULL WHERE report_id=?""", (report_id,))
        audit(db, row, "retry")
    return accepted(dict(row, status="queued"))


@router.delete("/items/{report_id}")
def delete(request: Request, report_id: str):
    from .report_render import purge
    user = actor(request, "report.delete")
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = lookup(db, user["id"], report_id)
        if row["archived"]:
            raise HTTPException(409, "请先解除归档保留")
        db.execute("UPDATE reports SET deleted_at=? WHERE report_id=?", (time.time(), report_id))
        audit(db, row, "delete")
    purge(report_id)
    return Response(status_code=204, headers=HEADERS)


def output(data, mime, filename=None):
    from .report_render import cache_hit
    disposition = "inline"
    if filename:
        fallback = "EEG-report." + filename.rsplit(".", 1)[-1]
        disposition = f"""attachment; filename="{fallback}"; filename*=UTF-8''{quote(filename, safe='')}"""
    return Response(data, media_type=mime, headers={
        **HEADERS, "X-Report-Cache": "hit" if cache_hit() else "miss", "Content-Disposition": disposition})


@router.post("/preview")
def draft(request: Request, body: dict):
    codes = (*GENERATE, "report.preview")
    user = actor(request, *codes)
    with closing(storage.connect()) as db:
        row = prepare(db, user, body)
    row.update(report_id=None, report_no="")
    pdf, _, _ = produce(row, *codes, draft=True)
    return output(pdf, "application/pdf")


def ready(request, rid, *codes):
    uid = actor(request, *codes)["id"]
    with closing(storage.connect()) as db:
        row = lookup(db, uid, rid)
    if row["status"] != "ready":
        raise HTTPException(409, row["error_message"] or "报告正在生成，请稍后重试")
    return row


@router.get("/items/{report_id}/preview")
def preview(request: Request, report_id: str):
    row = ready(request, report_id, "report.preview")
    data, _, _ = produce(row, "report.preview", preview=True)
    return output(data, "application/pdf")


def downloaded(row, action, **detail):
    with closing(storage.connect()) as db, db:
        audit(db, row, action, **detail)


@router.get("/items/{report_id}/pdf")
def download(request: Request, report_id: str):
    row = ready(request, report_id, "report.download")
    data, _, _ = produce(row, "report.download")
    downloaded(row, "download_pdf")
    return output(data, "application/pdf", row["report_no"] + "-脑电分析报告.pdf")


def chart_name(row, chart):
    label = str(chart.get("name") or chart["id"])[:64]
    return row["report_no"] + "-" + re.sub(r'[^\w.-]', '_', label + "-" + (chart.get("variant") or "c0"))


@router.get("/items/{report_id}/charts")
def manifest(request: Request, report_id: str):
    from .report_render import cache_hit, REPORT_RENDERER_VERSION
    row = ready(request, report_id, "report.chart_download")
    _, charts, _ = produce(row, "report.chart_download")
    items = [{**{k: v for k, v in chart.items() if k != "files"}, "filename": chart_name(row, chart)}
             for chart in charts]
    return JSONResponse(dict(report_id=report_id, renderer_version=REPORT_RENDERER_VERSION,
                             cache_hit=cache_hit(), watermark=False, charts=items), headers=HEADERS)


@router.get("/items/{report_id}/charts/{chart_id}")
def chart_file(request: Request, report_id: str, chart_id: str, format: str="png", variant: str="c0"):
    row = ready(request, report_id, "report.chart_download")
    if format not in ("png", "svg"):
        raise HTTPException(400, "图表格式应为 png 或 svg")
    _, charts, _ = produce(row, "report.chart_download")
    for chart in charts:
        if chart["id"] != chart_id or (chart.get("variant") or "c0") != variant:
            continue
        if not chart["available"] or format not in chart["formats"]:
            raise HTTPException(409, chart.get("reason") or "图表格式不可用")
        downloaded(row, "download_chart", chart_id=chart_id, variant=variant, format=format)
        return output(chart["files"][format], "image/png" if format == "png" else "image/svg+xml",
                      chart_name(row, chart)+"."+format)
    raise HTTPException(404, "图表不存在")


@router.get("/items/{report_id}/charts.zip")
def charts_zip(request: Request, report_id: str):
    from .report_render import REPORT_RENDERER_VERSION
    codes = ("report.chart_download", "report.zip_download")
    row = ready(request, report_id, *codes)
    _, charts, grants = produce(row, *codes)
    info = {k: row[k] for k in ("report_no", "template_name", "template_version", "template_hash", "created_at")}
    info.update(renderer_version=REPORT_RENDERER_VERSION, grants_hash=digest(",".join(sorted(grants))), files=[])
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for i, chart in enumerate(charts, 1):
            if chart["available"]:
                for fmt in chart["formats"]:
                    content = chart["files"][fmt]
                    name = f"{i:03d}-{chart_name(row, chart)}.{fmt}"
                    archive.writestr(name, content)
                    info["files"].append(dict(name=name, size=len(content), sha256=hashlib.sha256(content).hexdigest()))
        if not info["files"]:
            raise HTTPException(404, "没有可下载的图表")
        archive.writestr("manifest.txt", canonical(info))
    downloaded(row, "download_zip")
    return output(data.getvalue(), "application/zip", row["report_no"] + "-图表.zip")

