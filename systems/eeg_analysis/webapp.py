"""FastAPI application for the EEG research analysis MVP."""
from __future__ import annotations
from contextlib import closing
import hashlib, hmac, json, logging, os, secrets, shutil, time, uuid, threading, tempfile
from pathlib import Path, PurePosixPath
from typing import Any
from fastapi import Depends, BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import server as storage
from .admin import register_admin
from .permissions import ROUTES, check_routes
from .purchases import apply_purchase
from .core import EEGError, load_recording, quality_report, filter_recording, psd, bandpower, align_events, preprocess_event_related

app=FastAPI(title="EEG Research Analysis API",version="0.1.0",
            description="科研与工程分析原型；不用于临床诊断")
MAX_UPLOAD=1024*1024*1024
MAX_UPLOAD_FILES=10000
CHUNK_SIZE=8*1024*1024
UPLOAD_SESSION_TTL=24*60*60
logger=logging.getLogger(__name__)
_analysis_jobs: dict[str,dict[str,Any]]={}
_analysis_jobs_lock=threading.Lock()

def chunk_upload_root() -> Path:
    return storage.DATA/".uploads"
FRONTEND_DIST=storage.ROOT/"frontend"/"dist"
if (FRONTEND_DIST/"assets").is_dir():
    app.mount("/assets",StaticFiles(directory=FRONTEND_DIST/"assets"),name="frontend-assets")

def account(uid, version=None):
    with closing(storage.connect()) as db:
        db.execute("BEGIN")
        row = db.execute("""SELECT id, username, role, plan, plan_expires_at, status, session_version,
                            starts_at, expires_at FROM users WHERE id=?""", (uid,)).fetchone()
        if row:
            row = apply_purchase(db, dict(row))
            plan_id = storage.effective_plan(row)
            plan = db.execute("SELECT name FROM software_plans WHERE id=?", (plan_id,)).fetchone()
            row = {**row, "permissions": storage.user_permissions(db, row, plan_id=plan_id),
                   "effective_plan": plan_id,
                   "effective_plan_name": plan[0] if plan else "未知版本"}
    if not row or storage.account_state(row) != "active" or (version is not None and version != row["session_version"]):
        raise HTTPException(401, "登录已失效，请重新登录")
    return row

def profile(row):
    return {**{k: row[k] for k in ("id", "username", "role", "plan", "plan_expires_at", "starts_at", "expires_at")},
            "server_time": time.time(),
            "effective_plan": row["effective_plan"], "effective_plan_name": row["effective_plan_name"],
            "permissions": row["permissions"], "purchase": row.get("purchase")}

def current_user(request: Request) -> int:
    if hasattr(request.state, "account"):
        return request.state.account["id"]
    session = storage.verify(request.cookies.get("eeg_session", ""))
    if not session:
        raise HTTPException(401, "请先登录")
    request.state.account = account(*session)
    path = request.scope["route"].path
    if path == "/api/me" or path.startswith("/api/admin/"):
        return request.state.account["id"]
    allowed = ROUTES.get(request.method + " " + path, set())
    if not allowed.intersection(request.state.account["permissions"]):
        raise HTTPException(403, "当前账号没有此操作权限，请联系管理员")
    return request.state.account["id"]

def require_analysis(row):
    if "analysis.run" not in profile(row)["permissions"]:
        raise HTTPException(403, "当前账号未开放运行分析权限，请联系管理员。")

register_admin(app, current_user)

async def payload(request: Request) -> dict[str,Any]:
    try:
        body=await request.json()
        if not isinstance(body,dict): raise ValueError()
        return body
    except Exception: raise HTTPException(400,"请求必须为 JSON 对象")

@app.get("/")
def home():
    built=FRONTEND_DIST/"index.html"
    source=storage.ROOT/"frontend"/"index.html"
    return FileResponse(built if built.is_file() else source)

@app.get("/api/me")
def me(request: Request, response: Response):
    current_user(request)
    response.headers["Cache-Control"] = "no-store"
    return profile(request.state.account)

@app.post("/api/register")
async def register(request: Request,response: Response):
    d=await payload(request); username=str(d.get("username","")).strip(); password=str(d.get("password",""))
    if d.keys() - {"username","password"}: raise HTTPException(400,"注册只接受用户名和密码")
    if len(username)<3 or len(password)<8: raise HTTPException(400,"用户名至少 3 个字符，密码至少 8 位")
    salt=secrets.token_hex(16); ph=hashlib.pbkdf2_hmac("sha256",password.encode(),salt.encode(),180000).hex()
    c=storage.connect()
    try:
        now = time.time()
        cur=c.execute("insert into users(username,salt,password_hash,created_at,last_login_at) values(?,?,?,?,?)",
                      (username,salt,ph,now,now)); c.commit()
    except Exception as e:
        c.close()
        if "UNIQUE" in str(e): raise HTTPException(409,"用户名已存在")
        raise
    uid=cur.lastrowid; c.close()
    response.set_cookie("eeg_session",storage.token(uid,0),httponly=True,samesite="strict",max_age=86400)
    return profile(account(uid,0))

@app.post("/api/login")
async def login(request: Request,response: Response):
    d=await payload(request); username=str(d.get("username","")).strip(); password=str(d.get("password",""))
    c=storage.connect(); row=c.execute("select * from users where username=?",(username,)).fetchone(); c.close()
    if not row: raise HTTPException(401,"用户名或密码错误")
    ph=hashlib.pbkdf2_hmac("sha256",password.encode(),row["salt"].encode(),180000).hex()
    if not hmac.compare_digest(ph,row["password_hash"]): raise HTTPException(401,"用户名或密码错误")
    state = storage.account_state(row)
    if state != "active":
        raise HTTPException(403, {"pending": "账号尚未生效", "expired": "账号已到期，请联系管理员续期"}.get(state, "账号已停用，请联系管理员"))
    with closing(storage.connect()) as db, db:
        db.execute("UPDATE users SET last_login_at=? WHERE id=?", (time.time(), row["id"]))
    response.set_cookie("eeg_session",storage.token(row["id"],row["session_version"]),httponly=True,samesite="strict",max_age=86400)
    return profile(account(row["id"], row["session_version"]))

@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("eeg_session",httponly=True,samesite="strict")
    return {"ok":True}

# Every workspace route below must pass the registered operation check.
app.router.dependencies.append(Depends(current_user))


@app.get("/api/folders")
def folders(request: Request):
    uid=current_user(request); c=storage.connect()
    rows=c.execute("""SELECT p.id,p.name,p.created,count(f.id) AS record_count
        FROM folders p LEFT JOIN files f ON f.folder=p.id AND f.owner=p.owner
        WHERE p.owner=? GROUP BY p.id ORDER BY p.id DESC""",(uid,)).fetchall(); c.close()
    return [dict(r) for r in rows]

@app.post("/api/folders",status_code=201)
async def create_folder(request: Request):
    uid=current_user(request); d=await payload(request); name=str(d.get("name","")).strip()
    if not name or len(name)>80: raise HTTPException(400,"文件夹名称不能为空且不超过 80 字")
    c=storage.connect()
    if c.execute("select 1 from folders where owner=? and lower(trim(name))=lower(?)",(uid,name)).fetchone():
        c.close(); raise HTTPException(409,"已有同名文件夹，请换一个名称")
    cur=c.execute("insert into folders(owner,name,created) values(?,?,?)",(uid,name,time.time())); c.commit()
    row=c.execute("select id,name,created from folders where id=?",(cur.lastrowid,)).fetchone(); c.close()
    return dict(row)

@app.get("/api/files")
def files(request: Request):
    uid=current_user(request)
    if "recording.read" not in request.state.account["permissions"]:
        with closing(storage.connect()) as db:
            return [dict(r) for r in db.execute("SELECT id,name FROM files WHERE owner=? ORDER BY id DESC", (uid,))]
    c=storage.connect()
    rows=c.execute("select f.id,f.folder,f.name,f.path,f.rate,f.units,f.checksum,f.metadata,f.created,exists(select 1 from events e where e.file_id=f.id and e.owner=f.owner) as has_persisted_event_link from files f where f.owner=? order by f.id desc",(uid,)).fetchall()
    result=[]
    for row in rows:
        item=dict(row); metadata=json.loads(item["metadata"])
        if "embedded_event_count" not in metadata:
            try:
                rec=load_recording(item["path"],sampling_rate=item["rate"],units=item["units"],checksum=item["checksum"])
                metadata={**metadata,"embedded_event_count":len(rec.embedded_events)}
                c.execute("update files set metadata=? where id=? and owner=?",(json.dumps(metadata,ensure_ascii=False),item["id"],uid))
            except Exception:
                logger.exception("Unable to recover embedded event count for file %s",item["id"])
                metadata={**metadata,"embedded_event_count":0}
        item.pop("path",None)
        has_embedded_events=int(metadata.get("embedded_event_count") or 0)>0
        has_persisted_event_link=bool(item.pop("has_persisted_event_link"))
        result.append({**item,"metadata":metadata,"has_embedded_events":has_embedded_events,
                       "has_persisted_event_link":has_persisted_event_link,
                       "has_linked_events":has_persisted_event_link or has_embedded_events,
                       "has_validated_event_marks":has_persisted_event_link,"validated":True})
    c.commit(); c.close()
    return result

def _safe_upload_names(raw_names: list[str]) -> list[str]:
    if not raw_names or len(raw_names)>MAX_UPLOAD_FILES:
        raise HTTPException(400,"上传文件数量必须在 1–10000 个之间")
    names=[]; seen=set()
    for raw in raw_names:
        name=str(raw or "").replace("\\","/")
        parts=name.split("/")
        if (not name or name.startswith("/") or PurePosixPath(name).is_absolute()
                or parts[0].endswith(":") or any(part in ("",".","..") for part in parts)):
            raise HTTPException(400,"上传文件名或相对路径无效")
        key=name.casefold()
        if key in seen: raise HTTPException(400,"上传文件中包含重复名称")
        seen.add(key); names.append(name)
    return names


def _resolve_primary(names: list[str], selected: str | None) -> str:
    supported={".csv",".vhdr",".set",".edf",".bdf",".gdf",".cnt",".fif",".cdt",".lay",".snirf",".con",
               ".egi",".nxe",".data",".nedf",".dat",*(f".ns{i}" for i in range(1,7))}
    priorities=[".csv",".vhdr",".set",".edf",".bdf",".gdf",".cnt",".fif",".cdt",".lay",".snirf",".con",
                ".egi",".nxe",".data",".nedf",".dat",*(f".ns{i}" for i in range(1,7))]
    mff_roots=set()
    for name in names:
        parts=PurePosixPath(name).parts
        for index,part in enumerate(parts[:-1]):
            if part.lower().endswith(".mff"):
                mff_roots.add("/".join(parts[:index+1]))
    if selected:
        selected=selected.replace("\\","/")
        if selected in mff_roots: return selected
        if selected not in names: raise HTTPException(400,"主 EEG 文件必须包含在本次上传中")
        if PurePosixPath(selected).suffix.lower() not in supported:
            raise HTTPException(400,"所选主文件格式不受支持")
        return selected
    candidates=[name for name in names if PurePosixPath(name).suffix.lower() in supported]
    if len(candidates)==1: return candidates[0]
    if not candidates and len(mff_roots)==1: return next(iter(mff_roots))
    if not candidates: raise HTTPException(415,"未找到支持的主 EEG 文件。请检查文件格式，目录格式请使用 MFF 文件夹上传入口")
    best=min(priorities.index(PurePosixPath(name).suffix.lower()) for name in candidates)
    best_candidates=[name for name in candidates if priorities.index(PurePosixPath(name).suffix.lower())==best]
    if len(best_candidates)!=1: raise HTTPException(400,"检测到多个 EEG 主文件；请一次选择一条记录的文件及配套文件")
    return best_candidates[0]


def _validated_upload_metadata(uid: int, names: list[str], data: dict[str,Any]) -> tuple[str,float|None,str|None,int|None,str]:
    selected=str(data.get("main_file") or "").strip() or None
    primary=_resolve_primary(names,selected)
    rate=None; units=None
    if PurePosixPath(primary).suffix.lower()==".csv":
        try: rate=float(data.get("sampling_rate") or 0)
        except (TypeError,ValueError): raise HTTPException(400,"CSV 采样率必须是有效数字")
        units=str(data.get("units") or "").strip()
        if rate<=0 or not units: raise HTTPException(400,"CSV 必须由用户填写有效采样率和物理单位")
    folder_value=data.get("folder_id")
    try: folder=int(folder_value) if folder_value not in (None,"") else None
    except (TypeError,ValueError): raise HTTPException(400,"项目文件夹无效")
    display_name=str(data.get("name") or PurePosixPath(primary).name).strip()
    if not display_name or len(display_name)>255: raise HTTPException(400,"记录显示名称不能为空且不能超过 255 个字符")
    c=storage.connect()
    try:
        if folder and not c.execute("select 1 from folders where id=? and owner=?",(folder,uid)).fetchone():
            raise HTTPException(404,"文件夹不存在或无权访问")
    finally: c.close()
    return primary,rate,units,folder,display_name


def _commit_staged_upload(uid: int, stage_dir: Path, names: list[str], data: dict[str,Any], *, show_quality: bool) -> dict[str,Any]:
    primary,rate,units,folder,display_name=_validated_upload_metadata(uid,names,data)
    dest_dir=storage.DATA/secrets.token_hex(12); dest_dir.mkdir(parents=True,exist_ok=False)
    c=storage.connect()
    try:
        total=0; digest=hashlib.sha256()
        for relative_name in names:
            source=stage_dir/"files"/Path(*PurePosixPath(relative_name).parts)
            if not source.is_file(): raise HTTPException(400,"上传文件缺失，请重新上传该文件及其配套文件")
            target=dest_dir/Path(*PurePosixPath(relative_name).parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            os.replace(source,target)
            digest.update(relative_name.encode("utf-8")+b"\0")
            with target.open("rb") as saved:
                while chunk:=saved.read(1024*1024):
                    total+=len(chunk)
                    if total>MAX_UPLOAD: raise HTTPException(413,"单次上传总大小不能超过 1 GB")
                    digest.update(chunk)
        dest=dest_dir/Path(*PurePosixPath(primary).parts)
        checksum=digest.hexdigest()
        rec=load_recording(dest,sampling_rate=rate,units=units,checksum=checksum)
        meta=json.dumps(rec.metadata(),ensure_ascii=False)
        created=time.time()
        cur=c.execute("insert into files(owner,folder,name,path,rate,units,checksum,metadata,created) values(?,?,?,?,?,?,?,?,?)",
                      (uid,folder,display_name,str(dest),rec.sampling_rate,", ".join(dict.fromkeys(rec.units)),
                       rec.checksum,meta,created))
        c.commit()
        return {"id":cur.lastrowid,"name":display_name,"created":created,"file_size_bytes":dest.stat().st_size,
                "metadata":rec.metadata(),"quality":quality_report(rec) if show_quality else None}
    except HTTPException:
        shutil.rmtree(dest_dir,ignore_errors=True); c.rollback(); raise
    except Exception as e:
        shutil.rmtree(dest_dir,ignore_errors=True); c.rollback()
        raise HTTPException(422,str(e)) from e
    finally: c.close()


def _chunk_session(upload_id: str, uid: int) -> tuple[Path,dict[str,Any]]:
    try: normalized=uuid.UUID(hex=upload_id).hex
    except (ValueError,AttributeError): raise HTTPException(404,"上传任务不存在或已过期")
    stage=chunk_upload_root()/normalized
    try: manifest=json.loads((stage/"manifest.json").read_text(encoding="utf-8"))
    except (OSError,ValueError): raise HTTPException(404,"上传任务不存在或已过期")
    if int(manifest.get("owner",-1))!=uid: raise HTTPException(404,"上传任务不存在或已过期")
    return stage,manifest


def _cleanup_expired_uploads() -> None:
    root=chunk_upload_root()
    if not root.exists(): return
    cutoff=time.time()-UPLOAD_SESSION_TTL
    for entry in root.iterdir():
        try:
            if entry.is_dir() and entry.stat().st_mtime<cutoff: shutil.rmtree(entry,ignore_errors=True)
        except OSError: logger.exception("Unable to clean expired EEG upload session")


@app.post("/api/files",status_code=201)
async def upload(request: Request):
    uid=current_user(request)
    try:
        async with request.form(max_files=MAX_UPLOAD_FILES,max_fields=50) as form:
            uploads=[item for item in form.getlist("files") if hasattr(item,"filename") and hasattr(item,"read")]
            if not uploads: raise HTTPException(400,"请选择至少一个文件")
            names=_safe_upload_names([item.filename or "" for item in uploads])
            data={key:form.get(key) for key in ("main_file","sampling_rate","units","folder_id","name")}
            _validated_upload_metadata(uid,names,data)
            chunk_upload_root().mkdir(parents=True,exist_ok=True)
            stage=chunk_upload_root()/uuid.uuid4().hex
            (stage/"files").mkdir(parents=True)
            total=0
            try:
                for item,name in zip(uploads,names):
                    target=stage/"files"/Path(*PurePosixPath(name).parts)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with target.open("wb") as output:
                        while chunk:=await item.read(1024*1024):
                            total+=len(chunk)
                            if total>MAX_UPLOAD: raise HTTPException(413,"单次上传总大小不能超过 1 GB")
                            output.write(chunk)
                result=_commit_staged_upload(uid,stage,names,data,show_quality="quality.read" in request.state.account["permissions"])
            except Exception:
                shutil.rmtree(stage,ignore_errors=True)
                raise
            shutil.rmtree(stage,ignore_errors=True)
            return result
    except HTTPException: raise
    except Exception as e:
        logger.exception("Failed to parse EEG multipart upload (content-type=%r)",request.headers.get("content-type"))
        return JSONResponse(status_code=400,content={"code":"MULTIPART_PARSE_ERROR",
            "detail":"无法解析 EEG 多文件表单；服务端已记录解析异常。可使用分片上传重试。"})


@app.post("/api/uploads",status_code=201)
async def create_chunk_upload(request: Request):
    uid=current_user(request); data=await payload(request)
    specs=data.get("files")
    if not isinstance(specs,list) or not specs or len(specs)>MAX_UPLOAD_FILES:
        raise HTTPException(400,"分片上传文件清单无效")
    names=_safe_upload_names([str(item.get("name") or "") if isinstance(item,dict) else "" for item in specs])
    sizes=[]
    try:
        for item in specs:
            size=int(item.get("size"))
            if size<0: raise ValueError()
            sizes.append(size)
    except (TypeError,ValueError): raise HTTPException(400,"文件大小信息无效")
    if sum(sizes)>MAX_UPLOAD: raise HTTPException(413,"单次上传总大小不能超过 1 GB")
    _validated_upload_metadata(uid,names,data)
    _cleanup_expired_uploads(); chunk_upload_root().mkdir(parents=True,exist_ok=True)
    upload_id=uuid.uuid4().hex; stage=chunk_upload_root()/upload_id
    (stage/"chunks").mkdir(parents=True)
    manifest={"owner":uid,"created":time.time(),"chunk_size":CHUNK_SIZE,
              "files":[{"name":name,"size":size,"chunks":(size+CHUNK_SIZE-1)//CHUNK_SIZE} for name,size in zip(names,sizes)],
              "metadata":{key:data.get(key) for key in ("main_file","sampling_rate","units","folder_id","name")}}
    (stage/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False),encoding="utf-8")
    return {"upload_id":upload_id,"chunk_size":CHUNK_SIZE,
            "files":[{"index":i,"chunk_count":item["chunks"]} for i,item in enumerate(manifest["files"])]}


@app.get("/api/uploads/{upload_id}")
def chunk_upload_status(upload_id: str,request: Request):
    stage,manifest=_chunk_session(upload_id,current_user(request))
    files=[]
    for i,item in enumerate(manifest["files"]):
        folder=stage/"chunks"/str(i)
        received=[]
        if folder.exists():
            received=sorted(int(path.stem) for path in folder.glob("*.part") if path.stem.isdigit())
        files.append({"index":i,"name":item["name"],"chunk_count":item["chunks"],"received_chunks":received})
    return {"upload_id":uuid.UUID(hex=upload_id).hex,"chunk_size":manifest["chunk_size"],"files":files}


@app.put("/api/uploads/{upload_id}/files/{file_index}/chunks/{chunk_index}")
async def receive_upload_chunk(upload_id: str,file_index: int,chunk_index: int,request: Request):
    stage,manifest=_chunk_session(upload_id,current_user(request))
    if file_index<0 or file_index>=len(manifest["files"]): raise HTTPException(404,"上传文件索引无效")
    item=manifest["files"][file_index]; chunk_size=int(manifest["chunk_size"]); chunk_count=int(item["chunks"])
    if chunk_index<0 or chunk_index>=chunk_count: raise HTTPException(404,"分片索引无效")
    start=chunk_index*chunk_size; expected=min(chunk_size,int(item["size"])-start)
    content_length=request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length)!=expected:
        raise HTTPException(400,"分片长度与文件清单不一致")
    folder=stage/"chunks"/str(file_index); folder.mkdir(parents=True,exist_ok=True)
    target=folder/(f"{chunk_index:08d}.part"); temporary=folder/(f"{chunk_index:08d}.tmp")
    received=0
    try:
        with temporary.open("wb") as output:
            async for block in request.stream():
                received+=len(block)
                if received>expected: raise HTTPException(413,"分片大小超过预期")
                output.write(block)
        if received!=expected: raise HTTPException(400,"分片未完整到达，请重试该分片")
        os.replace(temporary,target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return {"received":True,"file_index":file_index,"chunk_index":chunk_index,"bytes":received}


@app.post("/api/uploads/{upload_id}/complete",status_code=201)
async def complete_chunk_upload(upload_id: str,request: Request):
    uid=current_user(request); stage,manifest=_chunk_session(upload_id,uid)
    names=[item["name"] for item in manifest["files"]]
    for i,item in enumerate(manifest["files"]):
        chunk_folder=stage/"chunks"/str(i); target=stage/"files"/Path(*PurePosixPath(item["name"]).parts)
        target.parent.mkdir(parents=True,exist_ok=True)
        expected_count=int(item["chunks"])
        parts=[]
        for index in range(expected_count):
            part=chunk_folder/(f"{index:08d}.part")
            expected=min(int(manifest["chunk_size"]),int(item["size"])-index*int(manifest["chunk_size"]))
            if not part.is_file() or part.stat().st_size!=expected:
                raise HTTPException(409,f"文件“{item['name']}”缺少分片 {index+1}/{expected_count}")
            parts.append(part)
        with target.open("wb") as output:
            for part in parts:
                with part.open("rb") as source: shutil.copyfileobj(source,output,1024*1024)
        if target.stat().st_size!=int(item["size"]):
            raise HTTPException(400,f"文件“{item['name']}”合并后的大小不匹配")
    result=_commit_staged_upload(uid,stage,names,manifest["metadata"],show_quality="quality.read" in request.state.account["permissions"])
    shutil.rmtree(stage,ignore_errors=True)
    return result

def owned_file(fid: int,uid: int):
    c=storage.connect(); row=c.execute("select * from files where id=? and owner=?",(fid,uid)).fetchone(); c.close()
    if not row: raise HTTPException(404,"文件不存在或无权访问")
    return row

@app.get("/api/files/{fid}")
def file_detail(fid: int,request: Request):
    row=owned_file(fid,current_user(request))
    try:
        rec=load_recording(row["path"],sampling_rate=row["rate"],units=row["units"],checksum=row["checksum"])
        file_size=Path(row["path"]).stat().st_size
    except Exception as e: raise HTTPException(422,str(e))
    c=storage.connect()
    saved=c.execute("select payload from events where file_id=? and owner=? order by created desc limit 1",(fid,row["owner"])).fetchone()
    c.close()
    linked_events=json.loads(saved["payload"]) if saved else []
    embedded_events=rec.embedded_events
    event_source="embedded" if embedded_events else "linked" if linked_events else "none"
    displayed_events=embedded_events if embedded_events else linked_events
    if "recording.read" not in request.state.account["permissions"]:
        detail = {"id": row["id"], "quality": quality_report(rec) if "quality.read" in request.state.account["permissions"] else None}
        if "processing.read" in request.state.account["permissions"]:
            detail["metadata"] = rec.metadata()
        return detail
    return {"id":row["id"],"name":row["name"],"created":row["created"],"file_size_bytes":file_size,
            "metadata":rec.metadata(),"quality":quality_report(rec) if "quality.read" in request.state.account["permissions"] else None,
            "embedded_events":embedded_events,"linked_events":linked_events,
            "displayed_events":displayed_events,"event_annotation_source":event_source}

@app.get("/api/files/{fid}/signal")
def signal_preview(fid: int,request: Request,channel: str | None=None,channels: str | None=None,start: float=0,end: float | None=None,points: int=1800,highpass: float | None=None,lowpass: float | None=None,notch: float | None=None,reference: str="recorded"):
    row=owned_file(fid,current_user(request))
    grants = request.state.account["permissions"]
    if "processing.filter" not in grants and any(v is not None for v in (highpass, lowpass, notch)):
        raise HTTPException(403, "当前版本未开放滤波预览")
    if "processing.reference" not in grants and reference != "recorded":
        raise HTTPException(403, "当前版本未开放重参考")
    try:
        import numpy as np
        rec=load_recording(row["path"],sampling_rate=row["rate"],units=row["units"],checksum=row["checksum"])
        if start<0 or (end is not None and end<=start): raise EEGError("时间范围无效")
        if points<100 or points>10000: raise EEGError("绘图点数必须在 100–10000 之间")
        requested=[name.strip() for name in channels.split(",") if name.strip()] if channels else ([channel] if channel else [rec.channels[0]])
        missing=[name for name in requested if name not in rec.channels]
        if missing: raise EEGError("未知通道："+", ".join(missing))
        lo=min(rec.data.shape[1],int(start*rec.sampling_rate))
        hi=min(rec.data.shape[1],int((end if end is not None else rec.duration)*rec.sampling_rate))
        if hi<=lo: raise EEGError("所选时间范围没有样本")
        display_data=rec.data
        if reference not in {"recorded","average"}: raise EEGError("未知的预览参考方式")
        if reference=="average": display_data=rec.data-np.mean(rec.data,axis=0,keepdims=True)
        if highpass is not None or lowpass is not None or notch is not None:
            from scipy.signal import butter,sosfiltfilt,iirnotch,filtfilt
            nyquist=rec.sampling_rate/2
            if highpass is not None and not 0<highpass<nyquist: raise EEGError("预览高通频率必须低于 Nyquist")
            if lowpass is not None and not 0<lowpass<nyquist: raise EEGError("预览低通频率必须低于 Nyquist")
            if highpass is not None and lowpass is not None and highpass>=lowpass: raise EEGError("预览高通频率必须低于低通频率")
            if notch is not None and not 0<notch<nyquist: raise EEGError("预览陷波频率必须低于 Nyquist")
            pad_seconds=max(2.0,4.0/highpass) if highpass else 2.0
            pad=int(pad_seconds*rec.sampling_rate); filter_lo=max(0,lo-pad); filter_hi=min(rec.data.shape[1],hi+pad)
            display_data=display_data.copy(); segment=display_data[[rec.channels.index(name) for name in requested],filter_lo:filter_hi]
            if highpass is not None or lowpass is not None:
                wn=highpass if lowpass is None else lowpass if highpass is None else [highpass,lowpass]
                kind="highpass" if lowpass is None else "lowpass" if highpass is None else "bandpass"
                segment=sosfiltfilt(butter(4,wn,btype=kind,fs=rec.sampling_rate,output="sos"),segment,axis=1)
            if notch is not None:
                b,a=iirnotch(notch,30,fs=rec.sampling_rate); segment=filtfilt(b,a,segment,axis=1)
            display_data=display_data.copy(); display_data[[rec.channels.index(name) for name in requested],filter_lo:filter_hi]=segment
        stride=max(1,(hi-lo)//points)
        times=(lo+np.arange(len(range(lo,hi,stride)))*stride)/rec.sampling_rate
        traces=[]
        for name in requested:
            idx=rec.channels.index(name); values=display_data[idx,lo:hi:stride]
            traces.append({"channel":name,"unit":rec.units[idx],"values":values.tolist()})
        response={"channels":requested,"sampling_rate_hz":rec.sampling_rate,
                  "start_seconds":lo/rec.sampling_rate,"end_seconds":min(end if end is not None else rec.duration,rec.duration),
                  "aggregation":"stride decimation for display only","times_seconds":times.tolist(),
                  "traces":traces,"version":rec.version}
        if channels is None:
            response.update({"channel":traces[0]["channel"],"unit":traces[0]["unit"],"values":traces[0]["values"]})
        return response
    except Exception as e: raise HTTPException(422,str(e))

@app.post("/api/files/{fid}/events",status_code=201)
async def link_events(fid: int,request: Request):
    uid=current_user(request); row=owned_file(fid,uid); d=await payload(request)
    try:
        rec=load_recording(row["path"],sampling_rate=row["rate"],units=row["units"],checksum=row["checksum"])
        offset=float(d.get("offset_seconds",0))
        aligned=align_events(rec,d.get("events",[]),offset_seconds=offset,confirmed=bool(d.get("confirmed",False)))
    except Exception as e: raise HTTPException(422,str(e))
    c=storage.connect(); c.execute("insert into events(file_id,owner,payload,created) values(?,?,?,?)",(fid,uid,json.dumps(aligned,ensure_ascii=False),time.time())); c.commit(); c.close()
    return {"events":aligned,"offset_seconds":offset,"alignment":"user-confirmed"}

@app.post("/api/files/{fid}/events/import")
async def import_event_bdf(fid: int,request: Request):
    uid=current_user(request); owned_file(fid,uid)
    try:
        async with request.form(max_files=1,max_fields=4) as form:
            event_file=form.get("event_file")
            if not event_file or not hasattr(event_file,"filename") or not hasattr(event_file,"read"):
                raise HTTPException(400,"请选择博睿康事件 BDF 文件（通常名为 evt.bdf）")
            filename=Path(str(event_file.filename or "").replace("\\","/")).name
            if Path(filename).suffix.lower()!=".bdf":
                raise HTTPException(415,"事件文件需为 BDF 格式；Neuracle 的 evt.bdf 使用 BDF+ 标注")
            storage.DATA.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="event-import-",dir=storage.DATA) as temp_dir:
                event_path=Path(temp_dir)/"events.bdf"
                size=0
                with event_path.open("wb") as output:
                    while chunk:=await event_file.read(1024*1024):
                        size+=len(chunk)
                        if size>MAX_UPLOAD:
                            raise HTTPException(413,"事件 BDF 文件不能超过 1 GB")
                        output.write(chunk)
                if not size: raise HTTPException(400,"事件 BDF 文件为空")
                try:
                    import mne
                    annotations=mne.read_annotations(str(event_path))
                    events=[]
                    for onset,label,duration in zip(annotations.onset,annotations.description,annotations.duration):
                        label=str(label).strip()
                        if not label: continue
                        events.append({"onset_seconds":float(onset),"label":label,"duration_seconds":float(duration)})
                except Exception as exc:
                    raise HTTPException(422,f"无法读取 BDF+ 事件标注：{exc}") from exc
                if not events: raise HTTPException(422,"BDF 文件中没有可识别的事件标注；请确认选择的是 evt.bdf")
                return {"filename":filename,"format":"BDF+ annotations","events":events}
    except HTTPException: raise
    except Exception as exc:
        logger.exception("Failed to import event BDF")
        raise HTTPException(400,"事件 BDF 文件上传或解析失败") from exc

@app.get("/api/files/{fid}/events")
def get_file_events(fid: int,request: Request):
    uid=current_user(request);row=owned_file(fid,uid)
    try: rec=load_recording(row["path"],sampling_rate=row["rate"],units=row["units"],checksum=row["checksum"])
    except Exception as e: raise HTTPException(422,str(e))
    c=storage.connect();saved=c.execute("select payload,created from events where file_id=? and owner=? order by created desc limit 1",(fid,uid)).fetchone();c.close()
    linked=json.loads(saved["payload"]) if saved else []
    embedded=rec.embedded_events
    return {"embedded":embedded,"linked":linked,"events":embedded+linked,
            "sources":{"embedded":len(embedded),"linked":len(linked)}}

def _analysis_grants(user, options):
    require_analysis(user)
    grants = set(user["permissions"])
    if "processing.filter" not in grants:
        raise HTTPException(403, "分析需要滤波权限")
    if "processing.reference" not in grants and (
            options.get("reference", "recorded") != "recorded" or options.get("reference_channels")):
        raise HTTPException(403, "当前版本未开放重参考")
    if "processing.ica" not in grants and (options.get("ica_exclude") or options.get("use_ica")):
        raise HTTPException(403, "当前版本未开放 ICA")
    if "analysis.erp" not in grants and (options.get("event_labels") or options.get("compute_erp")):
        raise HTTPException(403, "当前版本未开放 ERP")
    return grants


def _visible_result(result, grants):
    """Apply current entitlements to live, historical and partial results without mutating them."""
    visible = dict(result)
    if "quality.read" not in grants:
        visible.pop("quality", None)
    show_psd = "analysis.psd" in grants
    show_bands = "analysis.bandpower" in grants
    if not show_psd:
        visible.pop("spectrum", None)
    if not show_bands:
        visible.pop("bandpower", None)
    if not show_psd and not show_bands:
        visible.pop("channel_bandpower", None)
    elif "channel_bandpower" in visible:
        fields = {"channel", "unit"}
        if show_psd:
            fields.update(("frequencies_hz", "psd"))
        if show_bands:
            fields.add("bands")
        visible["channel_bandpower"] = [{k:v for k,v in item.items() if k in fields}
                                        for item in visible["channel_bandpower"]]
    event = dict(result.get("event_related", {}))
    if "analysis.erp" not in grants:
        event = {k:v for k,v in event.items() if k in ("ica", "preprocessing")}
        event["status"] = "skipped"
    if "processing.ica" not in grants:
        event.pop("ica", None)
        for container in (event, visible):
            if "preprocessing" in container:
                container["preprocessing"] = {k:v for k,v in container["preprocessing"].items() if k != "ica"}
        if "provenance" in visible:
            visible["provenance"] = [step for step in visible["provenance"] if step.get("step") != "ica"]
    if "event_related" in visible:
        visible["event_related"] = event
    return visible


@app.post("/api/files/{fid}/analyze")
async def analyze(fid: int,request: Request,background_tasks: BackgroundTasks):
    uid=current_user(request); row=owned_file(fid,uid); d=await payload(request)
    grants = _analysis_grants(request.state.account, d)
    if d.get("background") is True:
        job_id=uuid.uuid4().hex
        job={"job_id":job_id,"file_id":fid,"owner":uid,"status":"queued","progress":0,
             "stage":"queued","message":"分析任务已排队。","created_at":time.time(),
             "source_metadata":None,"partial_result":{}}
        with _analysis_jobs_lock: _analysis_jobs[job_id]=job
        background_tasks.add_task(_run_analysis_job,job_id,fid,uid,row,d)
        return JSONResponse(status_code=202,content={k:v for k,v in job.items() if k!="owner"})
    try:
        result=_compute_analysis(row,d,grants)
        _save_report_snapshot(uuid.uuid4().hex,row,result)
        current = account(uid, request.state.account["session_version"])
        if "analysis.read" not in current["permissions"]:
            raise HTTPException(403, "当前版本未开放分析结果")
        return _visible_result(result, current["permissions"])
    except HTTPException: raise
    except Exception as e: raise HTTPException(422,str(e))

def _compute_analysis(row,d,grants,progress=None):
    """Run the configured preprocessing and event-locked research analysis."""
    state={"source_metadata":None,"partial_result":{}}
    def checkpoint(value,stage,message):
        if progress: progress(value,stage,message,state)
    checkpoint(8,"loading","正在读取并校验记录元数据。")
    rec=load_recording(row["path"],sampling_rate=row["rate"],units=row["units"],checksum=row["checksum"])
    state["source_metadata"]=rec.metadata()
    raw_quality=quality_report(rec) if "quality.read" in grants else None
    state["partial_result"]={"quality":raw_quality,"provenance":rec.provenance,
        "preprocessing_checks":{"record_loaded":True,"sampling_rate_hz":rec.sampling_rate,
            "channel_count":len(rec.channels),"units":sorted(set(rec.units)),
            "embedded_event_count":len(rec.embedded_events)}}
    c=storage.connect();saved=c.execute("select payload from events where file_id=? and owner=? order by created desc limit 1",(row["id"],row["owner"])).fetchone();c.close()
    linked=json.loads(saved["payload"]) if saved else []
    events=rec.embedded_events+linked
    state["partial_result"]["preprocessing_checks"].update({"linked_event_count":len(linked),"available_event_count":len(events)})
    labels=d.get("event_labels") or []
    if isinstance(labels,str): labels=[label.strip() for label in labels.split(",") if label.strip()]
    checkpoint(16,"electrodes","记录已载入，正在准备电极定位和预处理。")
    out,event_related=preprocess_event_related(rec,events,layout=d.get("layout","recorded"),
        bad_channels=d.get("bad_channels",[]),detect_flat_channels=bool(d.get("detect_flat_channels",True)),
        reference=d.get("reference","average" if "processing.reference" in grants else "recorded"),reference_channels=d.get("reference_channels",[]),
        low_hz=d.get("low_hz",.5),high_hz=d.get("high_hz",45),notch_hz=d.get("notch_hz"),
        ica_exclude=d.get("ica_exclude",[]), use_ica="processing.ica" in grants, compute_erp="analysis.erp" in grants,
        epoch_tmin=d.get("epoch_tmin",-.2),epoch_tmax=d.get("epoch_tmax",.8),
        baseline_tmin=d.get("baseline_tmin",-.2),baseline_tmax=d.get("baseline_tmax",0),
        reject_peak_to_peak=d.get("reject_peak_to_peak",150),event_labels=labels,
        progress=lambda value,stage,message:checkpoint(value,stage,message))
    channel=d.get("channel") or out.channels[0]
    result = {"source_metadata":rec.metadata(), "derived_version":out.version, "provenance":out.provenance,
              "quality":raw_quality, "preprocessing":event_related.get("preprocessing",{}),
              "event_related":event_related, "selected_channel":channel}
    state["partial_result"] = result
    if "analysis.psd" in grants or "analysis.bandpower" in grants:
        checkpoint(90, "spectrum", "正在计算预处理后的频谱摘要。")
        spectrum = psd(out, channel=channel)
        if "analysis.psd" in grants:
            result["spectrum"] = spectrum
        if "analysis.bandpower" in grants:
            result["bandpower"] = bandpower(spectrum)
        result["channel_bandpower"] = []
        for index, name in enumerate(out.channels):
            channel_spectrum = spectrum if name == channel else psd(out, channel=name)
            item = {"channel": name, "unit": channel_spectrum["unit"]}
            if "analysis.psd" in grants:
                item.update(frequencies_hz=channel_spectrum["frequencies_hz"], psd=channel_spectrum["psd"])
            if "analysis.bandpower" in grants:
                item["bands"] = bandpower(channel_spectrum)["bands"]
            result["channel_bandpower"].append(item)
            checkpoint(92+int(4*(index+1)/max(1,len(out.channels))), "channels",
                       "正在计算各通道结果（%d/%d）。"%(index+1,len(out.channels)))
    checkpoint(97, "summary", "正在汇总分析结果。")
    return _visible_result(result, grants)


def _run_analysis_job(job_id,fid,uid,row,d):
    def progress(value,stage,message,state):
        with _analysis_jobs_lock:
            job=_analysis_jobs.get(job_id)
            if job:
                job.update(status="running",progress=value,stage=stage,message=message,
                            source_metadata=state.get("source_metadata"),partial_result=state.get("partial_result",{}))
    try:
        grants = _analysis_grants(account(uid), d)
        result=_compute_analysis(row,d,grants,progress)
        finished_at=_save_report_snapshot(job_id,row,result)
        with _analysis_jobs_lock:
            _analysis_jobs[job_id].update(status="complete",progress=100,stage="complete",
                message="分析完成。原始记录未修改。",result=result,source_metadata=result.get("source_metadata"),
                partial_result=result,finished_at=finished_at)
    except Exception as exc:
        logger.exception("EEG analysis job %s failed",job_id)
        with _analysis_jobs_lock:
            job=_analysis_jobs.get(job_id)
            if job:
                job.update(status="failed",stage=job.get("stage") or "loading",message="分析失败；已完成的检查与部分结果仍可查看。",
                            error=str(exc),finished_at=time.time())

@app.get("/api/analysis-jobs/{job_id}")
def analysis_job(job_id: str,request: Request):
    uid=current_user(request)
    with _analysis_jobs_lock:
        job=_analysis_jobs.get(job_id)
        if not job or job.get("owner")!=uid: raise HTTPException(404,"分析任务不存在或无权访问")
        grants = request.state.account["permissions"]
        return {k: _visible_result(v, grants) if k in ("result", "partial_result") else v
                for k,v in job.items() if k!="owner"}

def _save_report_snapshot(job_id, row, result):
    """Persist completed results without per-component trials or duplicate spectra."""
    snapshot=dict(result)
    snapshot["channel_bandpower"]=[
        {"channel":item["channel"],"bands":item["bands"],"unit":item["unit"]}
        for item in result.get("channel_bandpower", []) if "bands" in item
    ]
    event=dict(result["event_related"])
    if "ica" in event:
        event["ica"]={k:v for k,v in event["ica"].items() if k!="components"}
    event.pop("rejected_events",None)
    snapshot["event_related"]=event
    finished_at=time.time()
    try:
        payload_json=json.dumps(snapshot,ensure_ascii=False,allow_nan=False,separators=(",",":"))
        with closing(storage.connect()) as db, db:
            db.execute("""INSERT INTO report_snapshots
                (job_id,owner,file_id,name,derived_version,finished_at,result)
                VALUES (?,?,?,?,?,?,?)""",
                (job_id,row["owner"],row["id"],row["name"],result["derived_version"],finished_at,payload_json))
    except Exception as exc:
        logger.exception("Failed to persist report snapshot %s",job_id)
        raise HTTPException(500,"分析结果未能保存到报告列表，请重试。") from exc
    return finished_at

@app.get("/api/reports")
def reports(request: Request):
    uid=current_user(request)
    with closing(storage.connect()) as db:
        rows=db.execute("""SELECT job_id,file_id,name,derived_version,finished_at
            FROM report_snapshots WHERE owner=? ORDER BY finished_at DESC""",(uid,))
        return JSONResponse([dict(row) for row in rows],headers={"Cache-Control":"private, no-store"})

@app.get("/api/reports/{job_id}/pdf")
def download_report(job_id: str, request: Request):
    uid=current_user(request)
    with closing(storage.connect()) as db:
        record=db.execute("""SELECT job_id,file_id,name,derived_version,finished_at,result
            FROM report_snapshots WHERE job_id=? AND owner=?""",(job_id,uid)).fetchone()
    if record is None:
        raise HTTPException(404,"报告不存在或无权访问")
    try:
        from .report_pdf import render_pdf
        row=dict(record)
        result=json.loads(row.pop("result"))
        pdf=render_pdf(row,_visible_result(result, request.state.account["permissions"]))
        if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
            raise ValueError("Invalid PDF output")
    except Exception as exc:
        logger.exception("Failed to render PDF for report %s",job_id)
        raise HTTPException(500,"PDF 生成失败，请稍后重试。") from exc
    return Response(pdf,media_type="application/pdf",headers={
        "Content-Disposition":f'attachment; filename="EEG-{row["file_id"]}-{row["job_id"]}.pdf"',
        "Cache-Control":"private, no-store",
    })


check_routes(app)
