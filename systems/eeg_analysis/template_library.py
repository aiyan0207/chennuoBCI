"""Independent paradigm designs. No signal, transcript or record data in shared resources."""
from contextlib import closing, contextmanager
import hashlib
import json
import time

from fastapi import HTTPException, Request

from . import server
from .purchases import apply_purchase


PREFIX = "/api/paradigms"
ROUTES = {}
for permission, paths in {
    "read": ["GET /templates", "GET /versions/{version_id}", "GET /templates/{template_id}/history",
             "GET /reviews"],
    "edit": ["POST /templates", "PUT /versions/{version_id}", "DELETE /versions/{version_id}",
             "POST /versions/{version_id}/validate", "POST /versions/{version_id}/publish",
             "POST /versions/{version_id}/copy", "POST /versions/{version_id}/state-preview",
             "POST /versions/{version_id}/state", "POST /templates/{template_id}/state-preview",
             "POST /templates/{template_id}/state"],
    "share": ["PUT /templates/{template_id}/grants", "POST /versions/{version_id}/reviews",
              "POST /reviews/{review_id}/withdraw"],
}.items():
    for route in paths:
        method, path = route.split()
        ROUTES[method+" "+PREFIX+path] = "paradigm."+permission


def migrate(db):
    for statement in (
        """CREATE TABLE paradigm_templates(
           id INTEGER PRIMARY KEY AUTOINCREMENT,owner INTEGER NOT NULL REFERENCES users(id),
           name TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','archived')),
           revision INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL)""",
        "CREATE INDEX ix_paradigm_owner ON paradigm_templates(owner,state)",
        """CREATE TABLE paradigm_versions(
           id INTEGER PRIMARY KEY AUTOINCREMENT,template_id INTEGER NOT NULL REFERENCES paradigm_templates(id),
           number INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','published','archived')),
           revision INTEGER NOT NULL DEFAULT 1, design TEXT NOT NULL,digest TEXT NOT NULL,
           created REAL NOT NULL,published REAL,publisher INTEGER REFERENCES users(id),
           UNIQUE(template_id,number))""",
        "CREATE UNIQUE INDEX ix_paradigm_draft ON paradigm_versions(template_id) WHERE state='draft'",
        """CREATE TABLE paradigm_grants(
           template_id INTEGER NOT NULL REFERENCES paradigm_templates(id),
           grantee INTEGER NOT NULL REFERENCES users(id),actions TEXT NOT NULL,
           PRIMARY KEY(template_id,grantee))""",
        """CREATE TABLE paradigm_reviews(
           id INTEGER PRIMARY KEY,version_id INTEGER NOT NULL REFERENCES paradigm_versions(id),
           digest TEXT NOT NULL, applicant INTEGER NOT NULL REFERENCES users(id),created REAL NOT NULL,
           state TEXT NOT NULL DEFAULT 'pending',reason TEXT NOT NULL DEFAULT '',
           reviewer INTEGER REFERENCES users(id),decided REAL)""",
        """CREATE UNIQUE INDEX ix_review_active ON paradigm_reviews(version_id)
           WHERE state IN ('pending','approved')""",
        """CREATE TABLE paradigm_audit(
           id INTEGER PRIMARY KEY,template_id INTEGER NOT NULL,version_id INTEGER,actor_id INTEGER NOT NULL,
           action TEXT NOT NULL,reason TEXT NOT NULL,created REAL NOT NULL)""",
        "CREATE INDEX ix_paradigm_history ON paradigm_audit(template_id,id)",
        """CREATE TABLE paradigm_requests(
           actor_id INTEGER NOT NULL,request_id TEXT NOT NULL,signature TEXT NOT NULL,
           version_id INTEGER NOT NULL,PRIMARY KEY(actor_id,request_id))""",
    ):
        db.execute(statement)


def _json(value):
    try:
        return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))
    except (ValueError,TypeError,RecursionError) as exc:
        raise HTTPException(422,"设计包含无效值") from exc


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _design(data,draft):
    from .template_design import validate_design
    if not isinstance(data,dict):
        raise HTTPException(422,"请提供结构化设计")
    if len(_json(data).encode()) > 1024*1024:
        raise HTTPException(413,"设计数据超过 1 MiB")
    try:
        design = validate_design(data,draft=draft)
        if not draft:
            from .template_recognition import SENSITIVE
            # Random numeric entity IDs can look like phone numbers.
            entries = [design]+[entry for group in ("stages","roles","conditions","targets")
                                for entry in design[group]]
            if any(SENSITIVE.search(value) for item in entries for key,value in item.items()
                   if isinstance(value,str) and key!="id" and not key.endswith("_id")):
                raise HTTPException(422,"检测到疑似个人信息，请脱敏后再发布")
        return design
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


def _rights(db,uid):
    row = db.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
    return set(server.user_permissions(db,apply_purchase(db,dict(row)))) if row else set()


@contextmanager
def _session(request,uid):
    with closing(server.connect()) as db, db:
        db.execute("BEGIN" if request.method=="GET" else "BEGIN IMMEDIATE")
        path = request.scope["route"].path
        user = db.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
        if (not user or server.account_state(user)!="active"
                or user["session_version"]!=request.state.account["session_version"]):
            raise HTTPException(401,"登录已失效")
        if path.startswith("/api/admin/"):
            if request.state.account["role"]!="admin" or user["role"]!="admin":
                raise HTTPException(403,"仅管理员可审核")
        elif ROUTES[request.method+" "+path] not in _rights(db,uid):
            raise HTTPException(403,"操作权限已变更")
        yield db


def _owned(db,uid,tid):
    row = db.execute("SELECT * FROM paradigm_templates WHERE id=? AND owner=?",(tid,uid)).fetchone()
    if not row:
        raise HTTPException(404,"范式不存在或不可管理")
    return row


def _version_rows(db,uid,vid=None):
    return db.execute("""SELECT v.*,t.owner,t.state AS parent_state,g.actions,
        EXISTS(SELECT 1 FROM paradigm_reviews r WHERE r.version_id=v.id
               AND r.state='approved' AND r.digest=v.digest) AS approved
        FROM paradigm_versions v JOIN paradigm_templates t ON t.id=v.template_id
        LEFT JOIN paradigm_grants g ON g.template_id=t.id AND g.grantee=?
        WHERE (? IS NULL OR v.id=?) AND (t.owner=? OR g.grantee IS NOT NULL OR approved)
        ORDER BY v.template_id DESC,v.number DESC""",(uid,vid,vid,uid))


def _visible(row,uid,rights):
    owner = row["owner"]==uid
    draft = row["state"]=="draft"
    active = row["parent_state"]=="active"
    granted = set(json.loads(row["actions"] or "[]"))
    if row["approved"]:
        granted.update(("view","copy","use"))
    if not owner and ("view" not in granted or (draft and "edit" not in granted)):
        return None
    design = json.loads(row["design"])
    editor = "paradigm.edit" in rights
    return dict(id=row["id"],template_id=row["template_id"],number=row["number"],
                state=row["state"],revision=row["revision"],design=design,
                name=design.get("name") or "未命名范式",owner=owner,public=bool(row["approved"]),
                can_edit=editor and draft and active and (owner or "edit" in granted),
                can_copy=editor and (owner or "copy" in granted),
                can_use=active and row["state"]=="published" and (owner or "use" in granted),
                created=row["created"],published=row["published"],digest=row["digest"])


def get_version(db,uid,version_id,*,require_use=False,allow_archived=False):
    rights = _rights(db,uid)
    if "paradigm.read" not in rights:
        raise HTTPException(403,"无范式查看权限")
    if type(version_id) is not int or not 0 < version_id < 2**63:
        raise HTTPException(422,"范式版本编号无效")
    row = _version_rows(db,uid,version_id).fetchone()
    version = _visible(row,uid,rights) if row else None
    if not version:
        raise HTTPException(404,"版本不存在或不可见")
    if require_use:
        if not (version["owner"] or version["public"] or "use" in json.loads(row["actions"] or "[]")):
            raise HTTPException(403,"未授予使用权")
        if version["state"]=="draft" or (not allow_archived and not version["can_use"]):
            raise HTTPException(409,"请使用正常模板的已发布版本")
    return version


def _audit(db,uid,tid,vid,action,reason=""):
    db.execute("""INSERT INTO paradigm_audit(template_id,version_id,actor_id,action,reason,created)
                  VALUES (?,?,?,?,?,?)""",(tid,vid,uid,action,reason,time.time()))
    db.execute("UPDATE paradigm_templates SET revision=revision+1 WHERE id=?",(tid,))


def _check(resource,body):
    if type(body.get("revision")) is not int or body["revision"]!=resource["revision"]:
        raise HTTPException(409,"修订已更新，请保留输入并重新核对")


def _confirm(body):
    if body.get("confirmed") is not True:
        raise HTTPException(422,"请确认已核对设计并移除敏感信息")


def _reason(body):
    reason = body.get("reason")
    if not isinstance(reason,str) or not 1<=len(reason.strip())<=200:
        raise HTTPException(422,"请填写不超过 200 字的原因")
    return reason.strip()


def _draft(db,uid,data,tid=None,source=None):
    design = _design(data,True)
    if tid is None:
        tid = db.execute("INSERT INTO paradigm_templates(owner,name,created) VALUES(?,?,?)",
                         (uid,design.get("name") or "未命名范式",time.time())).lastrowid
    else:
        if _owned(db,uid,tid)["state"]!="active":
            raise HTTPException(409,"请先恢复范式")
        if db.execute("SELECT 1 FROM paradigm_versions WHERE template_id=? AND state='draft'",(tid,)).fetchone():
            raise HTTPException(409,"已有草稿，请先处理现有草稿")
    number = db.execute("SELECT COALESCE(MAX(number),0)+1 FROM paradigm_versions WHERE template_id=?",(tid,)).fetchone()[0]
    vid = db.execute("""INSERT INTO paradigm_versions(template_id,number,state,design,digest,created)
                       VALUES(?,?,'draft',?,?,?)""",(tid,number,_json(design),_digest(design),time.time())).lastrowid
    _audit(db,uid,tid,vid,"复制草稿" if source else "创建草稿",f"来源版本 #{source}" if source else "")
    return get_version(db,uid,vid)


def _once(db,uid,request,body,action):
    key = body.get("request_id") or request.headers.get("Idempotency-Key")
    if not key:
        return action()
    if not isinstance(key,str) or len(key)>128:
        raise HTTPException(422,"请求标识无效")
    signature = _digest([request.method,request.url.path,body])
    prior = db.execute("SELECT * FROM paradigm_requests WHERE actor_id=? AND request_id=?",(uid,key)).fetchone()
    if prior:
        if prior["signature"]!=signature:
            raise HTTPException(409,"此标识已用于其他请求")
        return get_version(db,uid,prior["version_id"])
    result = action()
    db.execute("INSERT INTO paradigm_requests VALUES(?,?,?,?)",(uid,key,signature,result["id"]))
    return result


def _count(db,uid,vid):
    from .template_binding import binding_count
    return binding_count(db,uid,vid) if "recording.read" in _rights(db,uid) else 0


def _impact(db,uid,tid,vid=None):
    template = _owned(db,uid,tid)
    if vid and template["state"]!="active":
        raise HTTPException(409,"请先恢复范式")
    versions = list(db.execute("""SELECT id,revision,state FROM paradigm_versions
                        WHERE template_id=? AND (? IS NULL OR id=?) ORDER BY id""",(tid,vid,vid)))
    if vid and (not versions or versions[0]["state"]=="draft"):
        raise HTTPException(409,"仅发布版本可单独归档")
    counts = [_count(db,uid,row["id"]) for row in versions]
    token = _digest([uid,tid,vid,template["revision"],[tuple(r) for r in versions],counts])
    return dict(token=token,version_count=len(versions),plan_count=sum(counts))


def _transition(db,uid,tid,vid,body):
    if body.get("token")!=_impact(db,uid,tid,vid)["token"]:
        raise HTTPException(409,"归档影响已变化，请重新预览")
    reason = _reason(body)
    target = body.get("state")
    row = get_version(db,uid,vid) if vid else _owned(db,uid,tid)
    expected = ("published" if vid else "active") if row["state"]=="archived" else "archived"
    if target!=expected:
        raise HTTPException(409,"状态不匹配，请刷新")
    if vid:
        db.execute("UPDATE paradigm_versions SET state=?,revision=revision+1 WHERE id=?",(target,vid))
    else:
        db.execute("UPDATE paradigm_templates SET state=? WHERE id=?",(target,tid))
    if target=="archived":
        db.execute("""UPDATE paradigm_reviews SET state='expired',decided=? WHERE state='pending'
                   AND version_id IN (SELECT id FROM paradigm_versions WHERE template_id=? AND (? IS NULL OR id=?))""",
                   (time.time(),tid,vid,vid))
    _audit(db,uid,tid,vid,("版本" if vid else "模板")+("归档" if target=="archived" else "恢复"),reason)
    return {"state":target}


def _review_list(db,uid=None):
    rows = db.execute("""SELECT r.id,r.version_id,r.state,r.reason,r.created,v.number,v.design
        FROM paradigm_reviews r JOIN paradigm_versions v ON r.version_id=v.id
        WHERE (? IS NULL OR r.applicant=?) ORDER BY r.id DESC""",(uid,uid))
    items = []
    for row in rows:
        design = json.loads(row["design"])
        items.append(dict(dict(row),design=design,name=design["name"]))
    return {"items":items}


def register(app,current_user):
    @app.get(PREFIX+"/templates")
    def templates(request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            rights = _rights(db,uid)
            items = {}
            for row in _version_rows(db,uid):
                v = _visible(row,uid,rights)
                if not v:
                    continue
                tid = v["template_id"]
                if tid not in items:
                    t = db.execute("SELECT * FROM paradigm_templates WHERE id=?",(tid,)).fetchone()
                    grants = []
                    if v["owner"] and "paradigm.share" in rights:
                        grants = [dict(username=u["username"],actions=json.loads(u["actions"])) for u in db.execute(
                            """SELECT u.username,g.actions FROM paradigm_grants g
                            JOIN users u ON u.id=g.grantee WHERE g.template_id=?""",(tid,))]
                    items[tid] = dict(id=tid,name=v["name"],owner=v["owner"],state=t["state"],
                                      revision=t["revision"],versions=[],grants=grants)
                v["plan_count"] = _count(db,uid,v["id"]) if v["state"]!="draft" else 0
                items[tid]["versions"].append(v)
            return {"items":list(items.values())}

    @app.get(PREFIX+"/versions/{version_id}")
    def detail(version_id:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            return get_version(db,uid,version_id)

    @app.post(PREFIX+"/templates")
    def create(request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _once(db,uid,request,body,lambda:_draft(db,uid,body.get("design")))

    @app.put(PREFIX+"/versions/{version_id}")
    def save(version_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            def commit():
                v = get_version(db,uid,version_id)
                if not v["can_edit"]:
                    raise HTTPException(403,"仅可编辑已授权的活动草稿")
                _check(v,body)
                design = _design(body.get("design"),True)
                db.execute("""UPDATE paradigm_versions SET design=?,digest=?,revision=revision+1
                              WHERE id=?""",(_json(design),_digest(design),version_id))
                _audit(db,uid,v["template_id"],version_id,"保存草稿")
                return get_version(db,uid,version_id)
            return _once(db,uid,request,body,commit)

    @app.delete(PREFIX+"/versions/{version_id}")
    def discard(version_id:int,revision:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            v = get_version(db,uid,version_id)
            _owned(db,uid,v["template_id"])
            _check(v,dict(revision=revision))
            if not v["can_edit"]:
                raise HTTPException(409,"只可删除未发布的活动草稿")
            db.execute("DELETE FROM paradigm_versions WHERE id=?",(version_id,))
            _audit(db,uid,v["template_id"],version_id,"删除草稿")
            return {"deleted":True}

    @app.post(PREFIX+"/versions/{version_id}/validate")
    def validate(version_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            v = get_version(db,uid,version_id)
            _check(v,body)
            _design(v["design"],False)
            return {"valid":True,"issues":[]}

    @app.post(PREFIX+"/versions/{version_id}/publish")
    def publish(version_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            def commit():
                v = get_version(db,uid,version_id)
                _owned(db,uid,v["template_id"])
                _confirm(body)
                _check(v,body)
                if not v["can_edit"]:
                    raise HTTPException(409,"只能发布正常模板的草稿")
                design = _design(v["design"],False)
                db.execute("""UPDATE paradigm_versions SET design=?,digest=?,state='published',
                    revision=revision+1,published=?,publisher=? WHERE id=?""",
                    (_json(design),_digest(design),time.time(),uid,version_id))
                db.execute("UPDATE paradigm_templates SET name=? WHERE id=?",(design["name"],v["template_id"]))
                _audit(db,uid,v["template_id"],version_id,"发布版本")
                return get_version(db,uid,version_id)
            return _once(db,uid,request,body,commit)

    @app.post(PREFIX+"/versions/{version_id}/copy")
    def copy(version_id:int,request:Request,body:dict):
        from .template_design import copy_design
        uid = current_user(request)
        with _session(request,uid) as db:
            def commit():
                v = get_version(db,uid,version_id)
                _check(v,body)
                if not v["can_copy"]:
                    raise HTTPException(403,"未获复制授权")
                if body.get("new_version") is True:
                    return _draft(db,uid,v["design"],v["template_id"],version_id)
                return _draft(db,uid,copy_design(v["design"]),source=version_id)
            return _once(db,uid,request,body,commit)

    @app.put(PREFIX+"/templates/{template_id}/grants")
    def grant(template_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            t = _owned(db,uid,template_id)
            _check(t,body)
            actions = body.get("actions",["view","use","copy"])
            if (not isinstance(actions,list) or any(a not in ("view","use","copy","edit") for a in actions)
                    or (actions and "view" not in actions) or not isinstance(body.get("username"),str)):
                raise HTTPException(422,"请指定有效用户及权限，授权应包含查看")
            user = db.execute("SELECT id,status FROM users WHERE username=?",(body["username"].strip(),)).fetchone()
            if not user or user["id"]==uid or (actions and user["status"]!="active"):
                raise HTTPException(422,"请选择其他有效账号")
            if actions:
                _confirm(body)
                if t["state"]!="active":
                    raise HTTPException(409,"已归档模板不能新增共享")
                db.execute("INSERT OR REPLACE INTO paradigm_grants VALUES(?,?,?)",(template_id,user["id"],_json(actions)))
            else:
                db.execute("DELETE FROM paradigm_grants WHERE template_id=? AND grantee=?",(template_id,user["id"]))
            _audit(db,uid,template_id,None,"定向授权" if actions else "撤回授权",f"账号 #{user['id']} "+",".join(actions))
            return {"revision":t["revision"]+1}

    @app.get(PREFIX+"/templates/{template_id}/history")
    def history(template_id:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            _owned(db,uid,template_id)
            return {"items":[dict(r) for r in db.execute(
                "SELECT * FROM paradigm_audit WHERE template_id=? ORDER BY id DESC",(template_id,))]}

    @app.post(PREFIX+"/templates/{template_id}/state-preview")
    def preview_template(template_id:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _impact(db,uid,template_id)

    @app.post(PREFIX+"/templates/{template_id}/state")
    def update_template(template_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _transition(db,uid,template_id,None,body)

    @app.post(PREFIX+"/versions/{version_id}/state-preview")
    def preview_version(version_id:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _impact(db,uid,get_version(db,uid,version_id)["template_id"],version_id)

    @app.post(PREFIX+"/versions/{version_id}/state")
    def update_version(version_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _transition(db,uid,get_version(db,uid,version_id)["template_id"],version_id,body)

    @app.get(PREFIX+"/reviews")
    def reviews(request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            return _review_list(db,uid)

    @app.post(PREFIX+"/versions/{version_id}/reviews")
    def apply(version_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            v = get_version(db,uid,version_id,require_use=True)
            _owned(db,uid,v["template_id"])
            _check(v,body)
            _confirm(body)
            if db.execute("""SELECT 1 FROM paradigm_reviews WHERE version_id=?
                    AND state IN ('pending','approved')""",(version_id,)).fetchone():
                raise HTTPException(409,"该版本已申请或公开")
            rid = db.execute("""INSERT INTO paradigm_reviews(version_id,digest,applicant,created)
                    VALUES(?,?,?,?)""",(version_id,v["digest"],uid,time.time())).lastrowid
            _audit(db,uid,v["template_id"],version_id,"申请公开")
            return {"id":rid,"state":"pending"}

    @app.post(PREFIX+"/reviews/{review_id}/withdraw")
    def withdraw(review_id:int,request:Request):
        uid = current_user(request)
        with _session(request,uid) as db:
            row = db.execute("""SELECT v.template_id,r.version_id FROM paradigm_reviews r
                 JOIN paradigm_versions v ON v.id=r.version_id WHERE r.id=? AND r.applicant=?
                 AND r.state IN ('pending','approved')""",(review_id,uid)).fetchone()
            if not row:
                raise HTTPException(404,"无可撤回申请")
            db.execute("UPDATE paradigm_reviews SET state='withdrawn',decided=? WHERE id=?",(time.time(),review_id))
            _audit(db,uid,row["template_id"],row["version_id"],"撤回公开")
            return {"state":"withdrawn"}

    @app.get("/api/admin/paradigm-reviews")
    def queue(request:Request):
        with _session(request,current_user(request)) as db:
            return _review_list(db)

    @app.post("/api/admin/paradigm-reviews/{review_id}/decision")
    def decide(review_id:int,request:Request,body:dict):
        uid = current_user(request)
        with _session(request,uid) as db:
            row = db.execute("""SELECT r.*,v.template_id FROM paradigm_reviews r
                    JOIN paradigm_versions v ON v.id=r.version_id JOIN paradigm_templates t ON t.id=v.template_id
                    WHERE r.id=? AND r.state='pending' AND v.digest=r.digest AND v.state='published'
                    AND t.state='active'""",(review_id,)).fetchone()
            if not row:
                raise HTTPException(409,"申请已处理或失效")
            if type(body.get("approve")) is not bool:
                raise HTTPException(422,"请明确审批结果")
            reason = _reason(body) if not body["approve"] or body.get("reason") else ""
            state = "approved" if body["approve"] else "rejected"
            db.execute("""UPDATE paradigm_reviews SET state=?,reviewer=?,reason=?,decided=? WHERE id=?""",
                       (state,uid,reason,time.time(),review_id))
            _audit(db,uid,row["template_id"],row["version_id"],"批准公开" if body["approve"] else "驳回公开",reason)
            return {"state":state}
