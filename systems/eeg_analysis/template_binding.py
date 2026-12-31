"""A binding fixes one design target to one recording, without mutating either."""
from contextlib import closing
import hashlib
import json
import time

from fastapi import HTTPException, Request
from . import event_store, paradigm_store, paradigms, server

BASE = "/api/paradigm-bindings"
ROUTES = {route: "paradigm.bind" for route in
          ("GET "+BASE, "POST "+BASE+"/preview", "POST "+BASE,
           "POST "+BASE+"/{bid}/unbind")}


def migrate(db):
    db.execute("""CREATE TABLE template_bindings(
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, file_id INTEGER NOT NULL,
        revision INTEGER NOT NULL, ended REAL, reason TEXT,
        FOREIGN KEY(owner,file_id) REFERENCES files(owner,id))""")
    db.execute("""CREATE TABLE template_binding_revisions(
        binding_id INTEGER NOT NULL REFERENCES template_bindings(id), revision INTEGER NOT NULL,
        version_id INTEGER NOT NULL REFERENCES paradigm_versions(id), target_id TEXT NOT NULL,
        event_version_id INTEGER REFERENCES event_versions(id), plan_id INTEGER UNIQUE REFERENCES paradigm_plans(id),
        settings TEXT NOT NULL, created REAL NOT NULL, request_hash TEXT NOT NULL,
        PRIMARY KEY(binding_id,revision))""")
    db.execute("CREATE INDEX binding_records ON template_bindings(owner,file_id,ended)")
    db.execute("CREATE INDEX binding_versions ON template_binding_revisions(version_id,binding_id)")


_CURRENT = """SELECT b.id AS binding_id,b.owner,b.file_id,b.ended,b.reason,r.*,
              v.template_id,v.number AS version_number,v.digest,f.name AS file_name
              FROM template_bindings b JOIN template_binding_revisions r
              ON r.binding_id=b.id AND r.revision=b.revision
              JOIN paradigm_versions v ON v.id=r.version_id
              JOIN files f ON f.owner=b.owner AND f.id=b.file_id WHERE b.owner=? """


def binding_count(db,uid,version_id):
    return db.execute("SELECT count(*) FROM ("+_CURRENT+" AND r.version_id=? AND b.ended IS NULL)",
                      (uid,version_id)).fetchone()[0]


def ensure_available(db,uid,fid,plan_id,grants):
    from .template_library import get_version
    if not db.execute("SELECT 1 FROM template_binding_revisions WHERE plan_id=?",(plan_id,)).fetchone():
        return None
    if not {"paradigm.bind","paradigm.read","recording.read"} <= set(grants):
        raise HTTPException(403,"当前账号不能使用模板方案")
    row = db.execute(_CURRENT+" AND b.file_id=? AND r.plan_id=? AND b.ended IS NULL",
                     (uid,fid,plan_id)).fetchone()
    if not row:
        raise HTTPException(409,"此方案已经解绑或换版，请重新选择当前方案")
    get_version(db,uid,row["version_id"],require_use=True,allow_archived=True)
    return {k:row[k] for k in ("binding_id","revision","template_id","version_id",
                               "version_number","target_id","digest")}


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def _check_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise HTTPException(422,"请选择有效的记录或范式版本")
    return value


def _record(db,uid,fid):
    row = db.execute("SELECT metadata FROM files WHERE owner=? AND id=?",(uid,_check_id(fid))).fetchone()
    if not row:
        raise HTTPException(404,"记录不存在或无权访问")
    vid = event_store.active_id(db,uid,fid)
    events = json.loads(event_store._version(db,uid,fid,vid)["payload"]) if vid else []
    return json.loads(row[0]),vid,events


def _diff(old,new):
    changes = []
    for key,label in (("stages","阶段"),("conditions","条件"),("roles","角色"),("targets","目标")):
        a,b = ({item["id"]:item for item in d[key]} for d in (old,new))
        for ident in dict.fromkeys([*a,*b]):
            if ident not in b:
                changes.append("删除"+label+" "+a[ident]["name"])
            elif ident not in a:
                changes.append("新增"+label+" "+b[ident]["name"])
            elif a[ident]!=b[ident]:
                changes.append(label+" "+a[ident]["name"]+" → "+b[ident]["name"]+
                               "（"+ "、".join(sorted(k for k in a[ident].keys()|b[ident].keys()
                                  if a[ident].get(k)!=b[ident].get(k)))+"）")
        if list(a)!=list(b) and a.keys()==b.keys():
            changes.append(label+"顺序变化")
    if old["repeats"]!=new["repeats"]:
        changes.append(f'重复次数 {old["repeats"]} → {new["repeats"]}')
    return changes


def _compile(design,target,settings,metadata,events):
    """Only methods executable by the record-level pipeline produce a runnable plan."""
    method = target["method"]
    continuous = method in ("psd","bandpower") and target.get("scope") in (None,"continuous")
    roles = {r["id"]:r for r in design["roles"]}
    conditions = {c["id"]:c for c in design["conditions"]}
    anchors = target.get("role_ids") or ([target["role_id"]] if target.get("role_id") else [])
    codes = {e["label"] for e in events}
    mapping = settings["mapping"]
    if not isinstance(mapping,dict) or any(k not in codes or not isinstance(v,str) or v not in anchors
                                          for k,v in mapping.items()):
        raise HTTPException(422,"请仅映射已确认事件编码及目标锁定角色")
    if continuous and mapping:
        raise HTTPException(422,"连续频谱不应包含事件映射")
    if method!="erp" and not continuous:
        return None,dict(status="unavailable",reasons=["此目标暂未开放计算，仅保存记录配置"])
    if continuous and (target.get("window_seconds") not in (None,2) or target.get("overlap") not in (None,.5)
                       or target.get("power") not in (None,"absolute") or target.get("band")):
        return None,dict(status="unavailable",reasons=["自定义频谱参数暂未开放计算，仅保存记录配置"])
    if not continuous and any(roles[r].get("kind","point")!="point" or roles[r].get("anchor","start")!="start" for r in anchors):
        return None,dict(status="unavailable",reasons=["区间事件锁定暂未开放计算"])
    if target.get("reject_uv") is not None or target.get("peak_window") is not None:
        return None,dict(status="unavailable",reasons=["自定义拒绝阈值或峰值搜索暂未开放计算，仅保存记录配置"])
    stages = design["stages"]
    lock = next((i for i,s in enumerate(stages) if anchors and s["id"]==roles[anchors[0]]["stage_id"]),0)
    if not continuous and (not anchors or len({roles[r]["stage_id"] for r in anchors})!=1):
        return None,dict(status="unavailable",reasons=["多零点任务暂未开放计算"])
    if any(roles[r].get("pair_id") or not roles[r].get("count") for r in anchors):
        return None,dict(status="unavailable",reasons=["配对事件或零点与计数角色不同，仅保存配置"])
    by_role = {r:conditions[roles[r]["condition_id"]] for r in anchors}
    config = dict(template="custom", name=(design["name"]+" · "+target["name"])[:120],
                  goal="continuous" if continuous else "erp", repeats=design["repeats"],
                  stages=[dict(name=s["name"],duration=s["seconds"]) for s in stages],lock_stage=lock,
                  mapping={k:by_role[v]["name"] for k,v in mapping.items()},
                  channels=settings["channels"],confirmed=True)
    if not continuous:
        config.update(epoch=settings["epoch"],baseline=settings["baseline"])
    try:
        assessment = paradigms.evaluate(config,metadata,events)
    except (TypeError,KeyError,ValueError,OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc
    for rid,condition in by_role.items():
        missing = set(condition.get("channels",[]))-set(metadata["channels"])
        if missing:
            assessment["status"]="blocked"
            assessment["reasons"].insert(0,condition["name"]+" 缺少通道 "+ "、".join(sorted(missing)))
        count = assessment["counts"].get(condition["name"],0)
        if not count or count < (condition.get("minimum") or 0):
            assessment["status"]="blocked"
            assessment["reasons"].insert(0,condition["name"]+" 缺少锁定事件或低于最低试次数")
        if condition.get("planned") is not None and count!=condition["planned"]:
            if assessment["status"]=="ready":
                assessment["status"]="process"
            assessment["reasons"].insert(0,f'{condition["name"]} 计划 {condition["planned"]} 次，实测 {count} 次')
    return config,assessment


def _view(db,uid,r):
    from .template_library import get_version
    fid = r["file_id"]
    data = {k:r[k] for k in ("binding_id","file_id","file_name","revision","version_id",
                             "version_number","target_id","created","ended","template_id","reason")}
    data["history"] = [dict(row) for row in db.execute("""SELECT r.revision,v.number,r.created,r.plan_id
        FROM template_binding_revisions r JOIN paradigm_versions v ON r.version_id=v.id
        WHERE r.binding_id=? ORDER BY r.revision DESC""",(r["binding_id"],))]
    try:
        version = get_version(db,uid,r["version_id"],require_use=True,allow_archived=True)
    except HTTPException as exc:
        if exc.status_code not in (403,404,409):
            raise
        return dict(data,restricted=True)
    plan = (paradigm_store.get_plan(db,uid,fid,r["plan_id"],event_store.active_id(db,uid,fid))
            if r["plan_id"] and not r["ended"] else None)
    return dict(data,settings=json.loads(r["settings"]),plan=plan,name=version["design"]["name"])


def _review(db,uid,body,persist):
    from .template_library import get_version
    fid = _check_id(body.get("file_id"))
    metadata,active,events = _record(db,uid,fid)
    version = get_version(db,uid,_check_id(body.get("version_id")),require_use=True)
    design = version["design"]
    target = next((t for t in design["targets"] if t["id"]==body.get("target_id")),None)
    if not target:
        raise HTTPException(422,"目标不存在，请选择当前版本中的目标")
    bid = body.get("binding_id")
    revision = 0
    changes = []
    if bid is not None:
        prior = db.execute(_CURRENT+" AND b.id=? AND b.file_id=? AND b.ended IS NULL",
                           (uid,_check_id(bid),fid)).fetchone()
        if not prior or prior["template_id"]!=version["template_id"]:
            raise HTTPException(404,"原绑定不存在或已解除")
        revision = prior["revision"]
        if _check_id(body.get("revision"))!=revision:
            raise HTTPException(409,"绑定已经变更，请重新打开核对")
        original = get_version(db,uid,prior["version_id"],require_use=True,allow_archived=True)
        changes = _diff(original["design"],design)
        if prior["target_id"]!=target["id"]:
            changes.append("切换分析目标，请重新核对映射和参数")
    elif body.get("save_as") is not True and db.execute(
            _CURRENT+" AND b.file_id=? AND v.template_id=? AND r.target_id=? AND b.ended IS NULL",
            (uid,fid,version["template_id"],target["id"])).fetchone():
        raise HTTPException(409,"此记录已有该目标的方案，请修改原绑定或明确选择另存方案")
    vid = active if target.get("role_id") or target.get("role_ids") else None
    if vid!=body.get("event_version_id") or (vid and type(body.get("event_version_id")) is not int):
        raise HTTPException(409,"事件版本已更新，请重新选择记录并核对")
    settings = dict(mapping=body.get("mapping",{}), channels=body.get("channels",target.get("channels",[])),
                    epoch=target.get("epoch"),baseline=target.get("baseline"))
    if target["method"]=="erp":
        for key in ("epoch","baseline"):
            settings[key]=body.get(key,target[key])
    if not isinstance(settings["channels"],list) or any(c not in metadata["channels"] for c in settings["channels"]):
        raise HTTPException(422,"所选通道不存在于本条记录")
    config,assessment = _compile(design,target,settings,metadata,events)
    if bid is not None:
        previous = json.loads(prior["settings"])
        for key,label in (("mapping","实际映射"),("channels","关键通道"),("epoch","分段"),("baseline","基线")):
            if settings[key]!=previous.get(key):
                changes.append(label+"变化，请核对本次设置")
    latest = db.execute("SELECT MAX(id) FROM template_bindings WHERE owner=? AND file_id=?",(uid,fid)).fetchone()[0]
    token = _hash([uid,fid,bid,revision,latest,body.get("save_as") is True,version["id"],version["digest"],target["id"],vid,settings,assessment])
    result = dict(changes=changes,assessment=assessment,preview_hash=token,settings=settings)
    if not persist:
        return result
    if body.get("confirmed") is not True or token!=body.get("preview_hash"):
        raise HTTPException(409,"请重新预览并确认方案")
    if db.execute("SELECT 1 FROM template_binding_revisions WHERE request_hash=?",(token,)).fetchone():
        raise HTTPException(409,"相同绑定已经提交，请刷新查看")
    plan = paradigm_store.save(db,uid,fid,vid,config,assessment) if config else None
    if bid is None:
        bid = db.execute("INSERT INTO template_bindings(owner,file_id,revision) VALUES(?,?,1)",
                         (uid,fid)).lastrowid
    else:
        db.execute("UPDATE template_bindings SET revision=revision+1 WHERE id=?",(bid,))
    db.execute("""INSERT INTO template_binding_revisions
        (binding_id,revision,version_id,target_id,event_version_id,plan_id,settings,created,request_hash)
        VALUES(?,?,?,?,?,?,?,?,?)""",(bid,revision+1,version["id"],target["id"],vid,
            plan["id"] if plan else None,json.dumps(settings,ensure_ascii=False),time.time(),token))
    return dict(result,binding_id=bid,revision=revision+1,plan=plan)


def register(app,current_user):
    def account(request):
        uid = current_user(request)
        if not {"paradigm.bind","recording.read","paradigm.read"} <= set(request.state.account["permissions"]):
            raise HTTPException(403,"需要范式使用权与记录查看权")
        return uid

    @app.get(BASE)
    def bindings(request:Request,file_id:int|None=None,template_id:int|None=None):
        uid = account(request)
        with closing(server.connect()) as db, db:
            db.execute("BEGIN")
            out = {}
            query,args = _CURRENT,[uid]
            if file_id is not None:
                metadata,vid,events = _record(db,uid,file_id)
                out.update(channels=metadata["channels"],event_version_id=vid,
                           labels=list(dict.fromkeys(e["label"] for e in events)))
                query+=" AND b.file_id=?"
                args.append(file_id)
            if template_id is not None:
                query+=" AND v.template_id=?"
                args.append(_check_id(template_id))
            out["bindings"]=[_view(db,uid,r) for r in db.execute(query+" ORDER BY r.created DESC",args)]
            return out

    @app.post(BASE+"/preview")
    def preview(request:Request,body:dict):
        uid = account(request)
        with closing(server.connect()) as db, db:
            db.execute("BEGIN")
            return _review(db,uid,body,False)

    @app.post(BASE)
    def save(request:Request,body:dict):
        uid = account(request)
        with closing(server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return _review(db,uid,body,True)

    @app.post(BASE+"/{bid}/unbind")
    def unbind(bid:int,request:Request,body:dict):
        uid = account(request)
        reason = body.get("reason")
        if body.get("confirmed") is not True or not isinstance(reason,str) or not 0<len(reason.strip())<=200:
            raise HTTPException(422,"请填写解绑原因并确认影响")
        with closing(server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(_CURRENT+" AND b.id=?",(uid,_check_id(bid))).fetchone()
            if not row:
                raise HTTPException(404,"绑定不存在")
            if row["ended"] or any(_check_id(body.get(k))!=row[k] for k in ("file_id","revision","version_id")):
                raise HTTPException(409,"绑定已变更，请刷新页面")
            db.execute("UPDATE template_bindings SET ended=?,reason=? WHERE id=?",(time.time(),reason.strip(),bid))
            return {"ended":True}
