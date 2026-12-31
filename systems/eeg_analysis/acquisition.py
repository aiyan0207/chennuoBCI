"""Project-scoped anonymous acquisition paths and immutable record assignments."""
from contextlib import closing
import time
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import server


def migrate(db):
    from .permissions import ASSIGNMENT_ROUTES
    db.execute("CREATE UNIQUE INDEX folders_owner_id ON folders(owner,id)")
    db.execute("""CREATE TABLE acquisition_batches(
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, project INTEGER NOT NULL,
        subject TEXT NOT NULL, session TEXT NOT NULL, batch TEXT NOT NULL,
        UNIQUE(owner,project,subject,session,batch), UNIQUE(owner,id),
        FOREIGN KEY(owner,project) REFERENCES folders(owner,id))""")
    db.execute("""CREATE TABLE record_assignments(
        owner INTEGER NOT NULL, file_id INTEGER NOT NULL, revision INTEGER NOT NULL,
        batch_id INTEGER, reason TEXT NOT NULL, confirmed_at REAL NOT NULL,
        PRIMARY KEY(owner,file_id,revision),
        FOREIGN KEY(owner,file_id) REFERENCES files(owner,id),
        FOREIGN KEY(owner,batch_id) REFERENCES acquisition_batches(owner,id))""")
    for op in ('UPDATE','DELETE'):
        db.execute(f"""CREATE TRIGGER assignment_no_{op} BEFORE {op} ON record_assignments
                    BEGIN SELECT RAISE(ABORT,'归属历史只读'); END""")
    db.execute("""CREATE VIEW current_acquisitions AS
        SELECT a.owner,a.file_id,a.revision,b.* FROM record_assignments a
        JOIN acquisition_batches b ON b.owner=a.owner AND b.id=a.batch_id
        WHERE a.revision=(SELECT max(r.revision) FROM record_assignments r
                          WHERE r.owner=a.owner AND r.file_id=a.file_id)""")
    for key, grant in ASSIGNMENT_ROUTES.items():
        eid = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)", key.split(" ",1)).lastrowid
        db.execute("INSERT INTO permission_endpoints(permission_code,endpoint_id) VALUES(?,?)",(grant,eid))
    db.execute("PRAGMA user_version=13")


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    project: int = Field(gt=0,le=2**63-1)
    revision: int = Field(ge=0)
    subject: str = Field(default="",pattern=r"^[a-zA-Z0-9_-]{0,40}$")
    session: str = Field(default="",pattern=r"^[a-zA-Z0-9_-]{0,40}$")
    batch: str = Field(default="",pattern=r"^[a-zA-Z0-9_-]{0,40}$")
    clear: bool = False
    confirmed: bool
    reason: str = Field(min_length=1,max_length=200)


def history(db, uid, fid):
    file = db.execute("SELECT folder FROM files WHERE owner=? AND id=?", (uid,fid)).fetchone()
    if not file:
        raise HTTPException(404,"记录不存在")
    rows = [dict(r) for r in db.execute("""SELECT a.revision,a.reason,a.confirmed_at,
            b.project,b.subject,b.session,b.batch FROM record_assignments a
            LEFT JOIN acquisition_batches b ON b.id=a.batch_id AND b.owner=a.owner
            WHERE a.owner=? AND a.file_id=? ORDER BY a.revision DESC""",(uid,fid))]
    count = db.execute("SELECT count(*) FROM report_snapshots WHERE owner=? AND file_id=?", (uid,fid)).fetchone()[0]
    return dict(project=file[0],revision=rows[0]["revision"] if rows else 0,history=rows,snapshots=count)


def register(app, current_user):
    @app.get("/api/files/{fid}/assignment")
    def get_assignment(fid:int, request:Request):
        with closing(server.connect()) as db:
            db.execute("BEGIN")
            return history(db,current_user(request),fid)

    @app.put("/api/files/{fid}/assignment")
    def assign(fid:int, request:Request, body:Assignment):
        uid = current_user(request)
        codes = tuple(x.upper() for x in (body.subject,body.session,body.batch))
        if not body.confirmed or (any(codes) if body.clear else not all(codes)):
            raise HTTPException(422,"请完整填写并核实匿名编号，撤销时应清空编号")
        with closing(server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = history(db,uid,fid)
            if body.revision != state["revision"]:
                raise HTTPException(409,"归属已变更，请重新打开并核对")
            if not db.execute("SELECT 1 FROM folders WHERE owner=? AND id=?", (uid,body.project)).fetchone():
                raise HTTPException(404,"项目不存在")
            bid = None
            if body.clear:
                if body.project != state["project"] or not state["history"] or not state["history"][0]["subject"]:
                    raise HTTPException(409,"没有可撤销的归属")
            else:
                args = (uid,body.project,*codes)
                db.execute("""INSERT INTO acquisition_batches(owner,project,subject,session,batch)
                              VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING""",args)
                bid = db.execute("""SELECT id FROM acquisition_batches WHERE owner=? AND project=?
                                    AND subject=? AND session=? AND batch=?""",args).fetchone()[0]
            db.execute("INSERT INTO record_assignments VALUES(?,?,?,?,?,?)",
                       (uid,fid,body.revision+1,bid,body.reason,time.time()))
            db.execute("UPDATE files SET folder=? WHERE owner=? AND id=?", (body.project,uid,fid))
            return history(db,uid,fid)
