"""Private local recognition jobs. No record, template or event is modified here."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException, Request, UploadFile, Form
from pydantic import BaseModel, ConfigDict, Field

from . import server, flow_recognize

BASE = "/api/paradigm-recognitions"
JOB = BASE + "/{job_id}"
ROUTES = {key: "paradigm.edit" for key in (
    "POST "+BASE, "GET "+BASE, "GET "+JOB, "POST "+JOB+"/cancel",
    "POST "+JOB+"/reparse", "POST "+JOB+"/accept", "DELETE "+JOB+"/source")}
DOCUMENTS = {".txt",".md",".csv",".tsv",".docx",".json"}
SENSITIVE = re.compile(r"姓名|身份证|手机号|联系方式|1[3-9]\d{9}|\b\d{17}[\dXx]\b|[\w.-]+@[\w.-]+\.\w+")


def migrate(db):
    db.execute("""CREATE TABLE recognition_jobs(
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id), digest TEXT NOT NULL,
        ext TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL,
        created REAL NOT NULL, updated REAL NOT NULL, engine TEXT NOT NULL,
        candidate TEXT, message TEXT, source BLOB)""")
    db.execute("CREATE INDEX recognition_owner ON recognition_jobs(owner,updated)")


def expire(db):
    # Drop abandoned previews, never an explicitly retained source.
    db.execute("""UPDATE recognition_jobs SET state='expired',candidate=NULL,message=NULL
                  WHERE state IN ('running','review') AND updated < ?""", (time.time()-86400,))


def read(db, uid, job_id):
    row = db.execute("""SELECT id,ext,revision,state,created,engine,candidate,message,
                        source IS NOT NULL AS retained FROM recognition_jobs
                        WHERE id=? AND owner=?""",(job_id,uid)).fetchone()
    if row is None:
        raise HTTPException(404,"未找到识别任务")
    info = dict(row)
    if info["candidate"]:
        info["candidate"] = json.loads(info["candidate"])
    return info


def run(uid, job_id, revision, extension, data):
    with closing(server.connect()) as db:
        job = read(db,uid,job_id)
        if job["state"] != "running" or job["revision"] != revision:
            return
    candidate = message = None
    try:
        result = flow_recognize.recognize("protocol"+extension,data)
        result["sensitive"] = bool(SENSITIVE.search(result["text"]) or
                                   any(SENSITIVE.search(s["name"]) for s in result["stages"]))
        candidate = json.dumps(result,ensure_ascii=False,allow_nan=False)
    except (ValueError, RuntimeError) as exc:
        # Parsing exceptions can embed an uploaded field. Only expose expected diagnostic text.
        message = str(exc) if str(exc).startswith(("请","未","无法","时长","阶段","识别","表格","表头","存在","录音","文件","重复次数","本机","正在","同一套")) else "无法解析，请核对文件内容或改用手工录入。"
    except Exception:
        message = "本地识别失败，请检查文件格式或改用手工录入。"
    with closing(server.connect()) as db, db:
        db.execute("""UPDATE recognition_jobs SET state=?,candidate=?,message=?,updated=?
                      WHERE id=? AND owner=? AND revision=? AND state='running'""",
                   ("review" if candidate else "failed",candidate,message,time.time(),job_id,uid,revision))


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    revision: int = Field(ge=1)


class Reparse(Revision):
    text: str = Field(min_length=1,max_length=64000)


def register(app,current_user):
    @app.post(BASE,status_code=202)
    def start(request:Request, tasks:BackgroundTasks, file:UploadFile,
              retain:bool=Form(False), mode:str=Form("local")):
        uid = current_user(request)
        if mode != "local":
            raise HTTPException(422,"未配置外部识别服务，仅支持本地处理")
        ext = Path(file.filename or "").suffix.lower()
        if ext not in DOCUMENTS and ext not in flow_recognize.FORMATS:
            raise HTTPException(422,"不支持此文件类型，请核对支持格式")
        mb = 5 if ext in DOCUMENTS else 50
        limit = mb*1024*1024
        data = file.file.read(limit+1)
        file.file.close()
        if len(data)>limit:
            raise HTTPException(413,f"文件不能超过 {mb} MiB")
        if not data:
            raise HTTPException(422,"请选择非空文件")
        job_id, now = uuid4().hex, time.time()
        with closing(server.connect()) as db, db:
            expire(db)
            db.execute("""INSERT INTO recognition_jobs(id,owner,digest,ext,revision,state,created,
                          updated,engine,source) VALUES(?,?,?,?,1,'running',?,?,?,?)""",
                       (job_id,uid,sha256(data).hexdigest(),ext,now,now,
                        "document-v1" if ext in DOCUMENTS else "vosk-cn-v1", data if retain else None))
        tasks.add_task(run,uid,job_id,1,ext,data)
        return {"id":job_id,"revision":1}

    @app.get(BASE)
    def retained(request:Request):
        uid=current_user(request)
        with closing(server.connect()) as db, db:
            expire(db)
            return [dict(r) for r in db.execute("""SELECT id,created,ext,state,length(source) AS size
                   FROM recognition_jobs WHERE owner=? AND source IS NOT NULL ORDER BY created DESC""",(uid,))]

    @app.get(JOB)
    def status(request:Request,job_id:str):
        with closing(server.connect()) as db, db:
            expire(db)
            return read(db,current_user(request),job_id)

    @app.post(JOB+"/cancel")
    def cancel(request:Request,job_id:str):
        uid=current_user(request)
        with closing(server.connect()) as db, db:
            db.execute("""UPDATE recognition_jobs SET state='cancelled',candidate=NULL,message=NULL,updated=?
                       WHERE id=? AND owner=? AND state IN ('running','review','failed')""",(time.time(),job_id,uid))
            return read(db,uid,job_id)

    @app.delete(JOB+"/source")
    def delete_source(request:Request,job_id:str):
        uid=current_user(request)
        with closing(server.connect()) as db, db:
            db.execute("UPDATE recognition_jobs SET source=NULL WHERE id=? AND owner=?",(job_id,uid))
            return {"retained":bool(read(db,uid,job_id)["retained"])}

    @app.post(JOB+"/reparse",status_code=202)
    def reparse(request:Request,job_id:str,body:Reparse,tasks:BackgroundTasks):
        uid=current_user(request)
        with closing(server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job=read(db,uid,job_id)
            if job["revision"]!=body.revision or job["state"] not in ("review","failed"):
                raise HTTPException(409,"识别结果已变更，请重新核对")
            db.execute("""UPDATE recognition_jobs SET state='running',candidate=NULL,message=NULL,
                       updated=?,revision=revision+1 WHERE id=? AND owner=?""",(time.time(),job_id,uid))
        ext=job["ext"] if job["ext"] in (".json",".csv",".tsv") else ".txt"
        tasks.add_task(run,uid,job_id,body.revision+1,ext,body.text.encode())
        return {"id":job_id,"revision":body.revision+1}

    @app.post(JOB+"/accept")
    def accept(request:Request,job_id:str,body:Revision):
        uid=current_user(request)
        with closing(server.connect()) as db, db:
            job=read(db,uid,job_id)
            if job["revision"]!=body.revision or job["state"] not in ("review","accepted"):
                raise HTTPException(409,"候选已失效，请重新识别")
            if job["state"]=="review":
                updated=db.execute("""UPDATE recognition_jobs SET state='accepted',candidate=NULL,updated=?
                      WHERE id=? AND owner=? AND revision=? AND state='review'""",
                      (time.time(),job_id,uid,body.revision))
                if not updated.rowcount:
                    raise HTTPException(409,"候选已失效")
            return {"state":"accepted","revision":body.revision}
