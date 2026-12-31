"""Versioned research evidence, preflight decisions and optional analysis scope."""
import hashlib
import json
import time
from contextlib import closing
from collections import OrderedDict
from threading import Lock
from pathlib import Path
from typing import Literal
from fastapi import Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from . import server, event_store, paradigm_store, template_binding, quality_metrics, quality_targets
from .core import quality_report

BASE="/api/files/{fid}/quality"
ROUTES={"GET "+BASE:"quality.read","POST "+BASE+"/preview":"quality.run",
        "POST "+BASE+"/snapshots":"quality.run","GET "+BASE+"/snapshots/{sid}":"quality.read",
        "POST "+BASE+"/reviews":"quality.review"}
Method=Literal["psd","bandpower","erp","clean"]
Filter=Literal["highpass","lowpass","notch"]


class Model(BaseModel):
    model_config=ConfigDict(strict=True,extra="forbid",allow_inf_nan=False)


class Params(Model):
    highpass:float=Field(ge=0)
    lowpass:float=Field(ge=0)
    notch:float=Field(ge=0)


class Review(Model):
    source:str
    channel:str
    decision:Literal["suspect","keep","undo"]
    reason:str=Field(min_length=1,max_length=250)
    previous:int|None=None


class Pair(Model):
    code:str=Field(min_length=1,max_length=120)
    start:float=Field(ge=-86400,le=86400)
    end:float=Field(ge=-86400,le=86400)


class Preview(Model):
    pair:Pair|None=None
    source:str
    plan_id:int|None=Field(None,gt=0,lt=2**63)
    methods:list[Method]=Field(min_length=1,max_length=3)
    params:Params
    tolerance_ms:float|None=Field(None,ge=0)
    minimum:int|None=Field(None,ge=1,le=1000000)


class Save(Preview):
    token:str
    scope:list[Method]
    confirmed:bool
    origins:dict[Filter,Params]={}
    decisions:dict[Filter,Literal["manual","accepted","rejected"]]={}


def screen(rec):
    return dict(quality_report(rec),score=None,score_visible=False,
                interpretation="初筛规则未经校准，仅展示分项与可评估权重，不给出总分。")


def migrate(db):
    db.execute("""CREATE TABLE quality_evidence(owner INTEGER,file_id INTEGER,stamp TEXT,payload TEXT,
        PRIMARY KEY(owner,file_id,stamp),FOREIGN KEY(owner,file_id) REFERENCES files(owner,id))""")
    db.execute("""CREATE TABLE assessment_snapshots(id INTEGER PRIMARY KEY,owner INTEGER NOT NULL,
        file_id INTEGER NOT NULL,stamp TEXT NOT NULL,plan_id INTEGER REFERENCES paradigm_plans(id),
        signature TEXT UNIQUE NOT NULL,created REAL NOT NULL,payload TEXT NOT NULL,
        FOREIGN KEY(owner,file_id,stamp) REFERENCES quality_evidence(owner,file_id,stamp))""")
    db.execute("CREATE INDEX assessment_history ON assessment_snapshots(owner,file_id,id)")
    db.execute("""CREATE TABLE quality_reviews(id INTEGER PRIMARY KEY,owner INTEGER NOT NULL,
        file_id INTEGER NOT NULL,stamp TEXT NOT NULL,channel TEXT NOT NULL,decision TEXT NOT NULL,
        reason TEXT NOT NULL,previous INTEGER REFERENCES quality_reviews(id),created REAL NOT NULL,
        FOREIGN KEY(owner,file_id,stamp) REFERENCES quality_evidence(owner,file_id,stamp))""")
    db.execute("CREATE INDEX channel_reviews ON quality_reviews(owner,file_id,stamp,id)")
    for code,name in server.QUALITY_LABELS.items():
        db.execute("INSERT INTO system_permissions(code,name,module,kind) VALUES(?,?,'质量评估','api')",(code,name))
        db.execute("""INSERT INTO plan_permissions(plan_id,permission_code)
            SELECT p.id,? FROM software_plans p JOIN plan_permissions g ON g.plan_id=p.id
            WHERE p.builtin=1 AND p.revision=0 AND p.id IN ('basic','pro')
            AND g.permission_code='quality.read' AND EXISTS(
                SELECT 1 FROM plan_permissions a WHERE a.plan_id=p.id AND a.permission_code='event.manage')""",(code,))
    for key in ROUTES:
        eid=db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",key.split(" ",1)).lastrowid
        db.execute("INSERT INTO permission_endpoints VALUES(?,?)",(ROUTES[key],eid))
    db.execute("PRAGMA user_version=15")


def encode(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def stamp(row):
    try:
        stat=Path(row["path"]).stat()
    except OSError as exc:
        raise HTTPException(422,"原始文件不可读，请核对记录") from exc
    return digest([quality_metrics.RULE,row["owner"],row["id"],row["checksum"],stat.st_size,
                   stat.st_mtime_ns,row["metadata"]])


def evidence_for(db,row,key):
    r=db.execute("SELECT payload FROM quality_evidence WHERE owner=? AND file_id=? AND stamp=?",
                 (row["owner"],row["id"],key)).fetchone()
    return json.loads(r[0]) if r else None


def context(db,row):
    uid,fid=row["owner"],row["id"]
    key=stamp(row)
    rev,vid=event_store._head(db,uid,fid)
    last=db.execute("SELECT MAX(id) FROM quality_reviews WHERE owner=? AND file_id=? AND stamp=?",
                    (row["owner"],row["id"],key)).fetchone()[0]
    source=digest([key,rev,vid,last])
    return key,source,vid


def event_data(db,row,vid):
    selection,events={},[]
    if vid:
        v=event_store._version(db,row["owner"],row["id"],vid)
        selection=json.loads(v["selection"])
        events=json.loads(v["payload"])
    sync=selection.get("alignment") or {}
    residual=sync.get("max_abs_residual_ms")
    return events,dict(residual_ms=residual,trusted=bool(sync.get("reliable_count") and residual is not None),
                       external=bool(set(selection.get("sources",[]))-{"embedded","trigger"}),
                       offset_seconds=selection.get("offset_seconds"),reliable_count=sync.get("reliable_count",0))


def get_plan(db,row,pid,vid,grants):
    if pid is None:
        return None
    if not {"recording.read","processing.read"} & set(grants):
        raise HTTPException(403,"查看方案需要记录或预处理权限")
    uid,fid=row["owner"],row["id"]
    plan=paradigm_store.get_plan(db,uid,fid,pid,vid)
    ref=template_binding.ensure_available(db,uid,fid,pid,grants)
    if ref:
        plan["template_binding"]=ref
        from .template_library import get_version
        design=get_version(db,uid,ref["version_id"],require_use=True,allow_archived=True)["design"]
        selected=next(t for t in design["targets"] if t["id"]==ref["target_id"])
        plan["requirements"]={c["name"]:dict(minimum=c.get("minimum"),channels=c.get("channels",[]))
                              for c in design["conditions"] if c["id"] in selected.get("condition_ids",[])}
    return plan


# Cache only derived counts and issues, never event streams. Always revalidate on save/run.
_checks=OrderedDict()
_check_lock=Lock()


def evaluate(db,row,body,grants,*,preview=False):
    key,source,vid=context(db,row)
    evidence=evidence_for(db,row,key)
    if body.source!=source or not evidence:
        raise HTTPException(409,"记录、规则或事件修订已变更，请刷新质量评估")
    methods=body.methods
    if len(set(methods))!=len(methods) or ("clean" in methods and len(methods)>1):
        raise HTTPException(422,"请勿重复选择目标，仅清理需单独选择")
    plan=get_plan(db,row,body.plan_id,vid,grants)
    events,timing=event_data(db,row,vid)
    if "erp" not in methods:
        events=[]
    params=body.params.model_dump()
    meta=json.loads(row["metadata"])
    if body.pair and (body.pair.start>=body.pair.end or not body.pair.code.strip() or "erp" not in methods):
        raise HTTPException(422,"配对需要 ERP 目标、有效编码和递增的相对时间窗")
    targets=[]
    for method in methods:
        cache_id=digest([str(server.DB),source,method,plan,
                         [body.tolerance_ms,body.minimum,body.pair.model_dump() if body.pair else None] if method=="erp" else None])
        checked=None
        if preview:
            with _check_lock:
                checked=_checks.get(cache_id)
        if checked is None:
            checked=quality_targets.check_plan(method,meta,events,plan,evidence,timing,body.tolerance_ms,body.minimum,body.pair)
            if preview:
                with _check_lock:
                    _checks[cache_id]=checked
                    if len(_checks)>64:
                        _checks.popitem(last=False)
        targets.append(quality_targets.assess(method,meta,events,plan,params,evidence,timing,
                                              body.tolerance_ms,body.minimum,body.pair,checked))
    warnings=[]
    try:
        suggestions=quality_targets.recommend(methods,params,evidence,meta["sampling_rate_hz"])
    except (ArithmeticError,ValueError,TypeError,KeyError,RuntimeError):
        suggestions=[]
        warnings.append("推荐暂不可用，请手动配置并重新核对")
    inputs=body.model_dump(include=set(Preview.model_fields))
    review_ids=[r[0] for r in db.execute("SELECT id FROM quality_reviews WHERE owner=? AND file_id=? AND stamp=? ORDER BY id",
                                         (row["owner"],row["id"],key))]
    result=dict(review_ids=review_ids,targets=targets,recommendations=suggestions,warnings=warnings,event_version_id=vid,
                rule=quality_metrics.RULE,timing=timing)
    result["token"]=digest([inputs,result,plan])
    return inputs,result,plan,key


def authorize(scope,grants):
    required={"quality.read","quality.run","analysis.run","processing.read","processing.filter"}
    required.update("analysis."+m for m in scope if m!="clean")
    if not required.issubset(grants):
        raise HTTPException(403,"当前权限不允许运行所选目标")


def snapshot(db,row,sid,grants):
    saved=db.execute("SELECT * FROM assessment_snapshots WHERE owner=? AND file_id=? AND id=?",
                     (row["owner"],row["id"],sid)).fetchone()
    if not saved:
        raise HTTPException(404,"评估快照不存在")
    data=json.loads(saved["payload"])
    if saved["plan_id"] and not {"recording.read","processing.read"} & set(grants):
        raise HTTPException(403,"无权查看关联方案")
    ref=(data.get("plan") or {}).get("template_binding")
    if ref:
        from .template_library import get_version
        if "paradigm.bind" not in grants:
            raise HTTPException(403,"无权查看关联模板")
        get_version(db,row["owner"],ref["version_id"],require_use=True,allow_archived=True)
    return dict(data,id=sid,created=saved["created"],evidence=evidence_for(db,row,saved["stamp"]))


def bind(db,row,options,grants):
    options.pop("_assessment",None)
    sid=options.get("assessment_snapshot_id")
    if sid is None:
        return grants
    if type(sid) is not int or not 0<sid<2**63 or "quality.read" not in grants:
        raise HTTPException(403,"无效评估或权限不足")
    saved=snapshot(db,row,sid,grants)
    scope=saved["scope"]
    if not scope:
        raise HTTPException(409,"仅评估快照不能运行")
    authorize(scope,grants)
    body=Preview(**saved["input"])
    _,current,_,_=evaluate(db,row,body,grants)
    if current["token"]!=saved["result"]["token"]:
        raise HTTPException(409,"评估已变化，请重新核对")
    plan=saved["plan"]
    pid=body.plan_id if plan and ("erp" in scope or plan["config"]["goal"]=="continuous") else None
    if pid!=options.get("paradigm_id") or any(options.get(field)!=(value or None)
            for field,value in zip(("low_hz","high_hz","notch_hz"),(body.params.highpass,body.params.lowpass,body.params.notch))):
        raise HTTPException(409,"方案或滤波参数与快照不同，请重新评估")
    mode="event" if "erp" in scope else "continuous"
    if options.get("analysis_mode",mode)!=mode:
        raise HTTPException(409,"分析模式与确认范围不同")
    options["analysis_mode"]=mode
    options["_assessment"]=dict(id=sid,scope=scope,token=current["token"],rule=current["rule"])
    return grants-{"analysis."+m for m in ("psd","bandpower","erp") if m not in scope}


def register(app,current_user,owned_file,recording,routes):
    for key in ROUTES:
        routes[key]={ROUTES[key]}

    def account(request,fid):
        row=owned_file(fid,current_user(request))
        return row,set(request.state.account["permissions"])

    @app.get(BASE)
    def read(fid:int,request:Request):
        row,grants=account(request,fid)
        uid=row["owner"]
        key=stamp(row)
        with closing(server.connect()) as db,db:
            if not evidence_for(db,row,key):
                try:
                    payload=encode(quality_metrics.measure(recording(row)))
                except (ArithmeticError,ValueError,RuntimeError) as exc:
                    raise HTTPException(422,"质量计算失败，请核对原始文件并重试") from exc
                if stamp(row)!=key:
                    raise HTTPException(409,"文件已变更，请重新评估")
                db.execute("INSERT OR IGNORE INTO quality_evidence VALUES(?,?,?,?)",(uid,fid,key,payload))
                db.commit()
            db.execute("BEGIN")
            key,source,vid=context(db,row)
            plans=[]
            if {"recording.read","processing.read"} & grants:
                for p in paradigm_store.list_plans(db,uid,fid,vid):
                    if p["config"]["goal"] not in ("continuous","erp"):
                        continue
                    try:
                        template_binding.ensure_available(db,uid,fid,p["id"],grants)
                    except HTTPException:
                        continue
                    plans.append(dict(id=p["id"],name=p["config"].get("name") or "记录方案",
                                      goal=p["config"]["goal"],stale=p["stale"]))
            ids={p["id"] for p in plans}
            if "paradigm.bind" in grants:
                from .template_library import get_version
                old=db.execute("""SELECT r.plan_id,r.version_id FROM template_binding_revisions r
                        JOIN template_bindings b ON r.binding_id=b.id
                        WHERE b.owner=? AND b.file_id=? AND r.plan_id IS NOT NULL""",(uid,fid))
                for entry in old:
                    try:
                        get_version(db,uid,entry["version_id"],require_use=True,allow_archived=True)
                        ids.add(entry["plan_id"])
                    except HTTPException:
                        continue
            history=[dict(id=r["id"],created=r["created"],scope=json.loads(r["payload"])["scope"])
                     for r in db.execute("""SELECT * FROM assessment_snapshots WHERE owner=? AND file_id=?
                                           ORDER BY id DESC LIMIT 100""",(uid,fid))
                     if not r["plan_id"] or r["plan_id"] in ids]
            reviews=[dict(r) for r in db.execute("""SELECT id,channel,decision,reason,previous,created
                    FROM quality_reviews WHERE owner=? AND file_id=? AND stamp=? ORDER BY id DESC""",(uid,fid,key))]
            return dict(evidence=evidence_for(db,row,key),plans=plans,source=source,
                        reviews=reviews,channels=json.loads(row["metadata"])["channels"],
                        timing=event_data(db,row,vid)[1],snapshots=history)

    @app.post(BASE+"/reviews")
    def review(fid:int,request:Request,body:Review):
        row,_=account(request,fid)
        if body.channel not in json.loads(row["metadata"])["channels"] or not body.reason.strip():
            raise HTTPException(422,"请指定现有通道并填写复核原因")
        with closing(server.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            key,source,_=context(db,row)
            if body.source!=source or not evidence_for(db,row,key):
                raise HTTPException(409,"记录或复核已更新，请刷新")
            args=(row["owner"],fid,key,body.channel)
            last=db.execute("""SELECT id,decision FROM quality_reviews WHERE owner=? AND file_id=?
                       AND stamp=? AND channel=? ORDER BY id DESC LIMIT 1""",args).fetchone()
            if body.previous!=(last["id"] if last else None) or (body.decision=="undo" and
                    (not last or last["decision"]=="undo")):
                raise HTTPException(409,"请核对当前通道的最新复核意见")
            rid=db.execute("""INSERT INTO quality_reviews(owner,file_id,stamp,channel,decision,reason,previous,created)
                  VALUES(?,?,?,?,?,?,?,?)""",(*args,body.decision,body.reason.strip(),body.previous,time.time())).lastrowid
            return {"id":rid}

    @app.post(BASE+"/preview")
    def preview(fid:int,request:Request,body:Preview):
        row,grants=account(request,fid)
        with closing(server.connect()) as db:
            db.execute("BEGIN")
            return evaluate(db,row,body,grants,preview=True)[1]

    @app.post(BASE+"/snapshots")
    def save(fid:int,request:Request,body:Save):
        row,grants=account(request,fid)
        with closing(server.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            inputs,result,plan,key=evaluate(db,row,body,grants)
            if not body.confirmed or body.token!=result["token"]:
                raise HTTPException(409,"请重新预览并确认当前修订")
            scope=sorted(set(body.scope))
            if scope:
                authorize(scope,grants)
                allowed={t["id"] for t in result["targets"] if t["status"] in ("ready","process")}
                if not set(scope)<=allowed:
                    raise HTTPException(409,"包含未评估或不可执行目标")
            origins={}
            for field,decision in body.decisions.items():
                if decision=="manual":
                    continue
                if field not in body.origins:
                    raise HTTPException(409,"需核对建议来源")
                original=body.model_copy(update={"params":body.origins[field]})
                prior=evaluate(db,row,original,grants)[1]
                advice=next((a for a in prior["recommendations"] if a["field"]==field),None)
                if not advice or (decision=="accepted" and getattr(body.params,field)!=advice["value"]):
                    raise HTTPException(409,"当前建议已失效，请重新确认")
                origins[field]=dict(original=body.origins[field].model_dump(),advice=advice)
            data=dict(input=inputs,result=result,scope=scope,decisions=body.decisions,origins=origins,plan=plan)
            signature=digest(data)
            db.execute("""INSERT OR IGNORE INTO assessment_snapshots(owner,file_id,stamp,plan_id,signature,created,payload)
                        VALUES(?,?,?,?,?,?,?)""",(row["owner"],fid,key,body.plan_id,signature,time.time(),encode(data)))
            sid=db.execute("SELECT id FROM assessment_snapshots WHERE signature=?",(signature,)).fetchone()[0]
            return snapshot(db,row,sid,grants)

    @app.get(BASE+"/snapshots/{sid}")
    def detail(fid:int,sid:int,request:Request):
        row,grants=account(request,fid)
        with closing(server.connect()) as db:
            db.execute("BEGIN")
            return snapshot(db,row,sid,grants)

