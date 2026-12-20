"""Local single-machine HTTP API and static web application."""
from __future__ import annotations
import hashlib, hmac, json, os, secrets, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from .core import EEGError, load_csv, quality_report, filter_recording, psd, bandpower, align_events

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.environ.get("EEG_DATA_DIR",ROOT/"data")).resolve()
DB=DATA/"eeg.sqlite3"
SECRET=os.environ.get("EEG_SESSION_SECRET","local-development-secret-change-before-sharing").encode()
MAX_UPLOAD=20*1024*1024

def connect():
    DATA.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, salt TEXT, password_hash TEXT);
    CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, owner INTEGER, name TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, owner INTEGER, folder INTEGER, name TEXT, path TEXT, rate REAL, units TEXT, checksum TEXT, metadata TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, file_id INTEGER, owner INTEGER, payload TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS report_snapshots(
        job_id TEXT PRIMARY KEY, owner INTEGER NOT NULL, file_id INTEGER NOT NULL,
        name TEXT NOT NULL, derived_version TEXT NOT NULL, finished_at REAL NOT NULL, result TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS report_owner_time ON report_snapshots(owner, finished_at DESC);
    """)
    return c

def token(uid):
    body=f"{uid}:{int(time.time())+86400}"
    sig=hmac.new(SECRET,body.encode(),hashlib.sha256).hexdigest()
    return body+":"+sig

def verify(tok):
    try:
        uid,exp,sig=tok.split(":")
        body=f"{uid}:{exp}"
        if int(exp)<time.time() or not hmac.compare_digest(sig,hmac.new(SECRET,body.encode(),hashlib.sha256).hexdigest()): return None
        return int(uid)
    except Exception: return None

class Handler(BaseHTTPRequestHandler):
    server_version="EEGResearch/0.1"
    def log_message(self,*args): pass
    def send_json(self,code,obj,headers=None):
        b=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(b))); self.send_header("Cache-Control","no-store")
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(b)
    def body(self):
        n=int(self.headers.get("Content-Length","0"))
        if n>MAX_UPLOAD+1024*1024: raise EEGError("请求体超过 20 MB 上限")
        return json.loads(self.rfile.read(n) or b"{}")
    def user(self):
        cookies=self.headers.get("Cookie","")
        tok=next((v.strip() for v in cookies.split(";") if v.strip().startswith("eeg_session=")),"").partition("=")[2]
        return verify(tok)
    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/" or path=="/index.html":
            f=ROOT/"frontend"/"index.html"; b=f.read_bytes()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b); return
        uid=self.user()
        if path=="/api/me":
            if not uid: return self.send_json(401,{"error":"请先登录"})
            c=connect(); u=c.execute("select username from users where id=?",(uid,)).fetchone(); c.close()
            return self.send_json(200,{"username":u["username"]} if u else {})
        if not uid: return self.send_json(401,{"error":"请先登录"})
        c=connect()
        if path=="/api/folders":
            rows=c.execute("select id,name,created from folders where owner=? order by id desc",(uid,)).fetchall(); c.close()
            return self.send_json(200,[dict(r) for r in rows])
        if path=="/api/files":
            rows=c.execute("select f.id,f.folder,f.name,f.rate,f.units,f.checksum,f.metadata,f.created,exists(select 1 from events e where e.file_id=f.id and e.owner=f.owner) as has_persisted_event_link from files f where f.owner=? order by f.id desc",(uid,)).fetchall(); c.close()
            result=[]
            for row in rows:
                item=dict(row); metadata=json.loads(item["metadata"])
                has_embedded_events=int(metadata.get("embedded_event_count") or 0)>0
                has_persisted_event_link=bool(item.pop("has_persisted_event_link"))
                result.append({**item,"metadata":metadata,"has_embedded_events":has_embedded_events,
                               "has_persisted_event_link":has_persisted_event_link,
                               "has_linked_events":has_persisted_event_link or has_embedded_events,
                               "has_validated_event_marks":has_persisted_event_link,"validated":True})
            return self.send_json(200,result)
        if path.startswith("/api/files/"):
            fid=path.split("/")[-1]
            row=c.execute("select * from files where id=? and owner=?",(fid,uid)).fetchone()
            if not row: c.close(); return self.send_json(404,{"error":"文件不存在或无权访问"})
            try:
                rec=load_csv(row["path"],sampling_rate=row["rate"],units=row["units"])
                result={"id":row["id"],"name":row["name"],"metadata":json.loads(row["metadata"]),
                        "quality":quality_report(rec)}
            except Exception as e: c.close(); return self.send_json(422,{"error":str(e)})
            c.close(); return self.send_json(200,result)
        c.close(); self.send_json(404,{"error":"接口不存在"})
    def do_POST(self):
        path=urlparse(self.path).path
        try: data=self.body()
        except Exception as e: return self.send_json(400,{"error":str(e)})
        if path in ("/api/register","/api/login"):
            username=str(data.get("username","")).strip(); password=str(data.get("password",""))
            if len(username)<3 or len(password)<8: return self.send_json(400,{"error":"用户名至少 3 个字符，密码至少 8 位"})
            c=connect()
            if path.endswith("register"):
                salt=secrets.token_hex(16); ph=hashlib.pbkdf2_hmac("sha256",password.encode(),salt.encode(),180000).hex()
                try: c.execute("insert into users(username,salt,password_hash) values(?,?,?)",(username,salt,ph)); c.commit()
                except sqlite3.IntegrityError: c.close(); return self.send_json(409,{"error":"用户名已存在"})
                uid=c.execute("select id from users where username=?",(username,)).fetchone()["id"]
            else:
                row=c.execute("select * from users where username=?",(username,)).fetchone()
                c.close()
                if not row: return self.send_json(401,{"error":"用户名或密码错误"})
                ph=hashlib.pbkdf2_hmac("sha256",password.encode(),row["salt"].encode(),180000).hex()
                if not hmac.compare_digest(ph,row["password_hash"]): return self.send_json(401,{"error":"用户名或密码错误"})
                uid=row["id"]; c=connect()
            c.close()
            return self.send_json(200,{"username":username},{"Set-Cookie":f"eeg_session={token(uid)}; HttpOnly; SameSite=Strict; Path=/; Max-Age=86400"})
        uid=self.user()
        if not uid: return self.send_json(401,{"error":"请先登录"})
        c=connect()
        if path=="/api/logout":
            c.close(); return self.send_json(200,{"ok":True},{"Set-Cookie":"eeg_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
        if path=="/api/folders":
            name=str(data.get("name","")).strip()
            if not name or len(name)>80: c.close(); return self.send_json(400,{"error":"文件夹名称不能为空且不超过 80 字"})
            cur=c.execute("insert into folders(owner,name,created) values(?,?,?)",(uid,name,time.time())); c.commit(); row=c.execute("select id,name,created from folders where id=?",(cur.lastrowid,)).fetchone(); c.close()
            return self.send_json(201,dict(row))
        if path=="/api/files":
            name=str(data.get("name","recording.csv")); content=data.get("content","")
            try: rate=float(data["sampling_rate"]); units=str(data["units"])
            except Exception: c.close(); return self.send_json(400,{"error":"必须提供采样率和单位"})
            if not isinstance(content,str) or len(content.encode())>MAX_UPLOAD: c.close(); return self.send_json(413,{"error":"CSV 上传上限为 20 MB"})
            folder=data.get("folder_id")
            if folder and not c.execute("select 1 from folders where id=? and owner=?",(folder,uid)).fetchone(): c.close(); return self.send_json(404,{"error":"文件夹不存在或无权访问"})
            fid=secrets.token_hex(12); dest=DATA/f"{fid}.csv"
            dest.write_text(content,encoding="utf-8")
            try:
                rec=load_csv(dest,sampling_rate=rate,units=units)
                meta=json.dumps(rec.metadata(),ensure_ascii=False)
                cur=c.execute("insert into files(owner,folder,name,path,rate,units,checksum,metadata,created) values(?,?,?,?,?,?,?,?,?)",
                              (uid,folder,name,str(dest),rate,units,rec.checksum,meta,time.time())); c.commit()
            except Exception as e:
                dest.unlink(missing_ok=True); c.close(); return self.send_json(422,{"error":str(e)})
            c.close(); return self.send_json(201,{"id":cur.lastrowid,"metadata":rec.metadata(),"quality":quality_report(rec)})
        if path.startswith("/api/files/") and path.endswith("/events"):
            try: fid=int(path.split("/")[-2])
            except ValueError: c.close(); return self.send_json(400,{"error":"文件 ID 无效"})
            row=c.execute("select * from files where id=? and owner=?",(fid,uid)).fetchone()
            if not row: c.close(); return self.send_json(404,{"error":"文件不存在或无权访问"})
            try:
                rec=load_csv(row["path"],sampling_rate=row["rate"],units=row["units"])
                aligned=align_events(rec,data.get("events",[]),offset_seconds=float(data.get("offset_seconds",0)),confirmed=bool(data.get("confirmed",False)))
            except Exception as e: c.close(); return self.send_json(422,{"error":str(e)})
            c.execute("insert into events(file_id,owner,payload,created) values(?,?,?,?)",(fid,uid,json.dumps(aligned,ensure_ascii=False),time.time())); c.commit(); c.close()
            return self.send_json(201,{"events":aligned,"offset_seconds":data.get("offset_seconds",0),"alignment":"user-confirmed"})
        if path.startswith("/api/files/") and path.endswith("/analyze"):
            try: fid=int(path.split("/")[-2])
            except ValueError: c.close(); return self.send_json(400,{"error":"文件 ID 无效"})
            row=c.execute("select * from files where id=? and owner=?",(fid,uid)).fetchone()
            if not row: c.close(); return self.send_json(404,{"error":"文件不存在或无权访问"})
            try:
                rec=load_csv(row["path"],sampling_rate=row["rate"],units=row["units"])
                out=filter_recording(rec,low_hz=data.get("low_hz",.5),high_hz=data.get("high_hz",45),notch_hz=data.get("notch_hz"))
                channel=data.get("channel") or out.channels[0]; spec=psd(out,channel=channel)
                result={"source_metadata":rec.metadata(),"derived_version":out.version,"provenance":out.provenance,
                        "spectrum":spec,"bandpower":bandpower(spec),"quality":quality_report(rec)}
            except Exception as e: c.close(); return self.send_json(422,{"error":str(e)})
            c.close(); return self.send_json(200,result)
        c.close(); self.send_json(404,{"error":"接口不存在"})

def main():
    address=os.environ.get("EEG_HOST","127.0.0.1"); port=int(os.environ.get("EEG_PORT","8000"))
    connect().close()
    print(f"EEG Research MVP: http://{address}:{port}")
    ThreadingHTTPServer((address,port),Handler).serve_forever()
if __name__=="__main__": main()
