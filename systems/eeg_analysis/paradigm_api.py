"""Research task configuration and binding to an immutable event selection."""
import json
from contextlib import closing
from pathlib import Path
from fastapi import HTTPException, Request, UploadFile
from . import event_store, paradigm_store, paradigms, server
from .core import quality_report

_AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".webm", ".wma"}


def require_access(grants):
    if "quality.read" not in grants or not {"recording.read","processing.read"}.intersection(grants):
        raise HTTPException(403,"任务适用性需要质量评估及记录或预处理查看权限")


def register(app, current_user, owned_file, recording):
    base = "/api/files/{fid}/paradigms"

    def context(fid, request):
        uid = current_user(request)
        require_access(request.state.account["permissions"])
        return uid, owned_file(fid,uid)

    @app.get(base)
    def options(fid: int, request: Request):
        uid, row = context(fid,request)
        with closing(server.connect()) as db:
            db.execute("BEGIN")
            vid = event_store.active_id(db,uid,fid)
            events = json.loads(event_store._version(db,uid,fid,vid)["payload"]) if vid else []
            plans = paradigm_store.list_plans(db,uid,fid,vid)
            # Library plans have their own grant checks and immutable revision history.
            linked = {r[0] for r in db.execute("""SELECT r.plan_id FROM template_binding_revisions r
                       JOIN template_bindings b ON b.id=r.binding_id WHERE b.owner=? AND b.file_id=?""",(uid,fid))}
            plans = [p for p in plans if p["id"] not in linked]
            draft = paradigm_store.get_draft(db,uid,fid)
        return dict(templates=paradigms.TEMPLATES,event_version_id=vid,
                    labels=list(dict.fromkeys(e["label"] for e in events)),
                    channels=json.loads(row["metadata"])["channels"], plans=plans, draft=draft)

    @app.put(base+"/draft")
    def save_draft(fid: int, request: Request, body: dict):
        uid, _ = context(fid,request)
        with closing(server.connect()) as db, db:
            return paradigm_store.save_draft(db, uid, fid, body.get("revision"),
                                             body.get("event_version_id"), body.get("config"))

    @app.post(base+"/recognize")
    def recognize_flow(fid: int, request: Request, file: UploadFile):
        """Preview an experiment description without updating the draft or EEG events."""
        context(fid, request)
        filename = Path((file.filename or "").replace("\\", "/")).name
        if not filename:
            raise HTTPException(422, "请上传带文件名的实验说明")
        mib = 50 if Path(filename).suffix.lower() in _AUDIO else 5
        limit = mib * 1024 * 1024
        if file.size is not None and file.size > limit:
            raise HTTPException(413, f"文件不能超过 {mib} MiB")
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"文件不能超过 {mib} MiB")
        if not data:
            raise HTTPException(422, "实验说明文件为空")
        from .flow_recognize import recognize
        try:
            return recognize(filename, data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc

    def assess(fid, request, body, persist):
        uid, row = context(fid,request)
        config = body.get("config")
        if not isinstance(config,dict):
            raise HTTPException(422,"请提供范式配置")
        continuous = config.get("goal") == "continuous"
        with closing(server.connect()) as db:
            db.execute("BEGIN")
            vid = None if continuous else event_store.active_id(db,uid,fid)
            if not continuous and (body.get("event_version_id") != vid or
                                   (vid is not None and type(body.get("event_version_id")) is not int)):
                raise HTTPException(409,"事件版本已变更，请重新载入并核对映射")
            events = json.loads(event_store._version(db,uid,fid,vid)["payload"]) if vid else []
        rec = recording(row)
        try:
            json.dumps(config,allow_nan=False)
            assessment = paradigms.evaluate(config,rec.metadata(),events,quality_report(rec))
        except (ValueError,TypeError,OverflowError,KeyError,IndexError) as exc:
            raise HTTPException(422,str(exc) if isinstance(exc,ValueError) else "范式参数格式无效") from exc
        if not continuous:
            config = dict(config, mapping={k:v for k,v in config["mapping"].items() if v})
            if events and set(config["mapping"]) - {e["label"] for e in events}:
                raise HTTPException(422,"映射中包含未生效的事件编码，请重新核对")
        if not persist:
            return assessment
        with closing(server.connect()) as db, db:
            return paradigm_store.save(db,uid,fid,vid,config,assessment)

    @app.post(base+"/preview")
    def preview(fid: int, request: Request, body: dict):
        return assess(fid,request,body,False)

    @app.post(base,status_code=201)
    def save(fid: int, request: Request, body: dict):
        return assess(fid,request,body,True)


def bind(db, uid, fid, active, options, grants):
    """Load the saved configuration on the server before queueing. Ignore client snapshots."""
    options.pop("_plan",None)
    plan_id = options.get("paradigm_id")
    if plan_id is None:
        return
    require_access(grants)
    if type(plan_id) is not int:
        raise HTTPException(422,"无效的方案版本")
    plan = paradigm_store.get_plan(db,uid,fid,plan_id,active)
    from .template_binding import ensure_available
    source = ensure_available(db,uid,fid,plan_id,grants)
    if source:
        plan["template_binding"] = source
    config = plan["config"]
    if plan["stale"]:
        raise HTTPException(409,"事件版本已更换，请重新确认方案")
    if config["goal"] == "erd":
        raise HTTPException(422,"ERD/ERS 目前仅支持适用性评估")
    if config.get("confirmed") is not True or plan["assessment"]["status"] not in ("ready","process"):
        raise HTTPException(409,"请先核对方案并解决适用性问题")
    event = config["goal"] == "erp"
    fixed = dict(analysis_mode="event" if event else "continuous",
                 event_version_id=active if event else None,
                 event_labels=list(config["mapping"]) if event else [])
    if event:
        if not active or not config["mapping"]:
            raise HTTPException(409,"缺少已确认的锁定事件")
        fixed.update(epoch_tmin=config["epoch"][0],epoch_tmax=config["epoch"][1],
                     baseline_tmin=config["baseline"][0],baseline_tmax=config["baseline"][1])
    for key, value in fixed.items():
        if key == "event_labels" and isinstance(options.get(key), list):
            # JavaScript enumerates integer-like object keys in numeric order.
            labels = options[key]
            if all(isinstance(label, str) for label in labels) and sorted(labels) == sorted(value):
                continue
        if key in options and options[key] != value:
            raise HTTPException(409,"分析参数与方案不一致，请重新应用或解除方案")
    options.update(fixed)
    options["_plan"] = plan
