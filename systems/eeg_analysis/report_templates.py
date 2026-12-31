"""Immutable DOCX template versions, management API and controlled conversion."""
import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

from . import server as storage
from .admin import _audit
from .report_docx import scan, SIZE, BLOCKS, SLOTS, FIELDS, ROWS
from .report_schema import REPORT_RENDERER_VERSION


def authorize(request: Request, response: Response):
    from .webapp import current_user
    current_user(request)
    if request.state.account["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    if request.method != "GET":
        origin = request.headers.get("origin")
        if origin is None:
            ref = urlsplit(request.headers.get("referer", ""))
            origin = ref.scheme+"://"+ref.netloc
        if origin.lower() != f"{request.url.scheme}://{request.url.netloc}".lower():
            raise HTTPException(403, "请在本站提交模板操作")
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/admin/report-templates", dependencies=[Depends(authorize)])
_slots = threading.BoundedSemaphore(2)


@contextmanager
def transaction():
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def find(db, tid):
    row = db.execute("""SELECT t.*, (SELECT count(*) FROM reports WHERE template_id=t.id) reference_count
        FROM report_templates t WHERE id=? AND status!='deleted'""", (tid,)).fetchone()
    if not row:
        raise HTTPException(404, "模板不存在")
    data = dict(row)
    data["validation_summary"] = json.loads(data["validation_summary"])
    data["plan_ids"] = [r[0] for r in db.execute(
        "SELECT plan_id FROM report_template_plans WHERE template_id=? ORDER BY plan_id", (tid,))]
    return data


def audit(db, request, item, action, before=None, extra=None):
    def summary(row):
        return {k: row[k] for k in ("status", "is_default", "plan_ids", "version")} if row else {}
    _audit(db, request.state.account, item["id"], item["name"], "report-template-"+action,
           "报告模板管理", summary(before), {**summary(item), **(extra or {})})


def verified(path, digest):
    try:
        f = (storage.DATA/path).resolve()
        if f.is_relative_to((storage.DATA/"report_templates").resolve()) and f.stat().st_size<=SIZE:
            body = f.read_bytes()
            if hashlib.sha256(body).hexdigest()==digest:
                return body
    except OSError:
        pass
    raise HTTPException(409, "模板文件缺失或摘要不符，请从备份恢复同版本文件")


@router.get("")
def templates(request: Request):
    with closing(storage.connect()) as db:
        items = [find(db, r[0]) for r in db.execute("SELECT id FROM report_templates WHERE status!='deleted' ORDER BY id DESC")]
        for item in items:
            item.update(file_ok=True, file_error="")
            if item["format"]=="docx":
                try:
                    verified(item["relative_path"],item["sha256"])
                except HTTPException as exc:
                    item.update(file_ok=False,file_error=exc.detail)
        if items:
            audit(db,request,items[0],"list",extra={"count":len(items)})
            db.commit()
    return {"items":items, "default_template":next((i["id"] for i in items if i["is_default"]),1),
            "active_count":sum(i["status"]=="enabled" for i in items)}


@router.post("", status_code=201)
def upload(request: Request, file: UploadFile, name: str=Form(...,max_length=80),
           category: str=Form("custom"), family_id: str=Form(""), note: str=Form("",max_length=500)):
    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(415,"仅支持 DOCX")
    if not name.strip() or category not in {"quality","preprocessing","resting","erp","comprehensive","custom"}:
        raise HTTPException(400,"请填写名称并选择有效类型")
    data = file.file.read(SIZE+1)
    if len(data)>SIZE:
        raise HTTPException(413,"模板不得超过 5 MB")
    try:
        validation = scan(data)
    except ImportError:
        raise HTTPException(503,"请安装 DOCX 模板依赖") from None
    except ValueError as exc:
        raise HTTPException(422,str(exc)[:200]) from None
    except Exception:
        raise HTTPException(422,"DOCX 文档无法解析，请检查文档格式") from None
    created = None
    try:
        with transaction() as db:
            if family_id:
                version = db.execute("SELECT max(version) FROM report_templates WHERE family_id=? AND format='docx'",
                                     (family_id,)).fetchone()[0]
                if not version or not re.fullmatch("tpl_[0-9a-f]{8}",family_id):
                    raise HTTPException(400,"系列不存在")
                version += 1
            else:
                family_id, version = "tpl_"+secrets.token_hex(4), 1
            path = Path("report_templates")/family_id/f"{version}.docx"
            target = storage.DATA/path
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("xb") as stream:
                created = target
                stream.write(data)
            now = time.time()
            tid = db.execute("""INSERT INTO report_templates(family_id,version,name,format,category,
                relative_path,sha256,size_bytes,note,created_by,created_at,updated_at,validation_summary)
                VALUES(?,?,?,'docx',?,?,?,?,?,?,?,?,?)""",
                (family_id,version,name.strip(),category,path.as_posix(),hashlib.sha256(data).hexdigest(),
                 len(data),note,request.state.account["id"],now,now,json.dumps(validation))).lastrowid
            item = find(db,tid)
            audit(db,request,item,"upload")
            return item
    except Exception:
        if created:
            created.unlink(missing_ok=True)
        raise


@router.get("/{tid}/download")
def download(tid:int,request:Request):
    with closing(storage.connect()) as db, db:
        item = find(db,tid)
        if item["format"]=="builtin":
            raise HTTPException(409,"内置模板无源文档")
        data = verified(item["relative_path"],item["sha256"])
        audit(db,request,item,"download",item)
    filename = quote(re.sub(r'[\x00-\x1f/\\:*?"<>|]',"_",item["name"])+f'-v{item["version"]}.docx',safe="")
    return Response(data,media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
                             "Content-Disposition":f"attachment; filename=template-{tid}.docx; filename*=UTF-8''{filename}"})


class Plans(BaseModel):
    plan_ids: list[str]


@router.put("/{tid}/plans")
def plans(tid:int,body:Plans,request:Request,dry_run:bool=False):
    from .purchases import apply_purchase
    with transaction() as db:
        item = find(db,tid)
        if item["format"]=="builtin":
            raise HTTPException(409,"内置模板无需授权")
        ids = set(body.plan_ids)
        if not ids.issubset({r[0] for r in db.execute("SELECT id FROM software_plans")}):
            raise HTTPException(400,"包含不存在的软件版本")
        changed = ids.symmetric_difference(item["plan_ids"])
        affected = sum(row["total"] for row in db.execute("""SELECT u.*, count(*) total FROM users u
            JOIN reports r ON u.id=r.owner_id WHERE r.template_id=? AND r.deleted_at IS NULL GROUP BY u.id""",(tid,))
            if storage.effective_plan(apply_purchase(db, dict(row))) in changed)
        if not dry_run:
            db.execute("DELETE FROM report_template_plans WHERE template_id=?",(tid,))
            db.executemany("""INSERT INTO report_template_plans(template_id,plan_id,granted_by,granted_at)
                VALUES(?,?,?,?)""",[(tid,p,request.state.account["id"],time.time()) for p in ids])
            audit(db,request,find(db,tid),"plans",item,{"affected_count":affected})
        return {"affected_count":affected,"plan_ids":sorted(ids)}


@router.delete("/{tid}")
def delete(tid:int,request:Request):
    with transaction() as db:
        item = find(db,tid)
        if item["format"]=="builtin" or item["status"]!="disabled" or item["is_default"] or item["reference_count"]:
            raise HTTPException(409,f'仅可删除已停用且未被引用的自定义模板，引用数 {item["reference_count"]}')
        db.execute("UPDATE report_templates SET status='deleted',updated_at=?,deleted_at=? WHERE id=?",
                   (time.time(),time.time(),tid))
        db.execute("DELETE FROM report_template_plans WHERE template_id=?",(tid,))
        audit(db,request,{**item,"status":"deleted","plan_ids":[]},"delete",item)
    try:
        (storage.DATA/item["relative_path"]).unlink(missing_ok=True)
    except OSError:
        return {"id":tid,"warning":"已停用并删除记录，磁盘文件待清理"}
    return {"id":tid}


def runtime():
    program = shutil.which("soffice") or r"C:\Program Files\LibreOffice\program\soffice.exe"
    if not Path(program).is_file() or not all(importlib.util.find_spec(m) for m in ("docxtpl","pypdf")):
        raise HTTPException(503,"未安装 LibreOffice 或 DOCX 依赖，请联系管理员")
    from matplotlib import font_manager
    fonts = sorted(f.name+":"+f.fname for f in font_manager.fontManager.ttflist)
    digest = hashlib.sha256(json.dumps([program,Path(program).stat().st_mtime_ns,fonts,
                                     REPORT_RENDERER_VERSION,os.getenv("EEG_REPORT_STRICT_FONTS")]).encode()).hexdigest()
    return program, digest


def _change(request,tid,op):
    fingerprint = runtime()[1] if op!="disable" and tid!=1 else None
    with transaction() as db:
        row = find(db,tid)
        if row["format"]=="builtin" and op!="default":
            raise HTTPException(409,"内置模板始终启用")
        if op!="disable" and row["format"]!="builtin":
            verified(row["relative_path"],row["sha256"])
            if (not row["previewed_ok_at"] or row["validation_summary"].get("environment")!=fingerprint or
                row["preview_renderer_version"]!=REPORT_RENDERER_VERSION):
                raise HTTPException(409,"请先在当前环境中试渲染模板")
        now = time.time()
        if op=="default":
            if row["status"]!="enabled":
                raise HTTPException(409,"请先启用模板")
            db.execute("UPDATE report_templates SET is_default=0,updated_at=? WHERE is_default=1",(now,))
            db.execute("UPDATE report_templates SET is_default=1,updated_at=? WHERE id=?",(now,tid))
        else:
            db.execute("UPDATE report_templates SET status=?, is_default=0, updated_at=? WHERE id=?",
                       ("enabled" if op=="enable" else "disabled",now,tid))
            if row["is_default"]:
                db.execute("UPDATE report_templates SET is_default=1,updated_at=? WHERE id=1",(now,))
        item = find(db,tid)
        audit(db,request,item,op,row)
        return item


@router.post("/{tid}/enable")
def enable(request:Request,tid:int):
    return _change(request,tid,"enable")


@router.post("/{tid}/disable")
def disable(request:Request,tid:int):
    return _change(request,tid,"disable")


@router.post("/{tid}/default")
def default(request:Request,tid:int):
    return _change(request,tid,"default")



def _convert(blob, ctx, images, program):
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ("PATH","SYSTEMROOT","WINDIR","COMSPEC","LANG","PROGRAMFILES","PROGRAMFILES(X86)")}
    with _slots, tempfile.TemporaryDirectory(prefix="eeg-docx-") as temp:
        folder = Path(temp)
        env.update(TEMP=temp, TMP=temp, HOME=temp, USERPROFILE=temp, APPDATA=temp, LOCALAPPDATA=temp)
        (folder/"input.docx").write_bytes(blob)
        (folder/"context.json").write_text(json.dumps(ctx, allow_nan=False), encoding="utf8")
        for index,(slot, data) in enumerate(images):
            if slot in SLOTS:
                (folder/f"{slot}-{index:04}.png").write_bytes(data)
        proc = subprocess.Popen([sys.executable,"-I",str(Path(__file__).with_name("report_docx.py").resolve()),program],
            cwd=temp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=os.name!="nt", creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            status = proc.wait(timeout=int(os.getenv("EEG_REPORT_RENDER_TIMEOUT_SEC","60")))
        except subprocess.TimeoutExpired:
            if os.name=="nt":
                subprocess.run(["taskkill","/F","/T","/PID",str(proc.pid)],capture_output=True)
            else:
                os.killpg(proc.pid,signal.SIGKILL)
            proc.kill()
            proc.wait()
            raise HTTPException(503,"文档转换超时")
        if status:
            raise HTTPException(422,"模板转换失败，请检查 Word 排版与 LibreOffice 环境")
        warnings = json.loads((folder/"warnings.json").read_text(encoding="utf8"))
        if warnings and os.getenv("EEG_REPORT_STRICT_FONTS")=="1":
            raise HTTPException(422,"模板字体未全部嵌入")
        return (folder/"filled.pdf").read_bytes(), warnings


def _fields(key, data):
    return {field:data.get(field,"") for field in FIELDS[key].split()}


def render_docx(report, result, grants, charts):
    from .report_charts import erp_peaks
    from .reports import RIGHTS
    program,_ = runtime()
    blob = verified(report["relative_path"],report["template_hash"])
    scan(blob)
    sections = {k for k in json.loads(report["sections_json"]) if k in RIGHTS and RIGHTS[k]<=set(grants)}
    c = json.loads(report["cover_json"])
    if "erp" not in sections:
        c["event_types"] = ""
    ctx = {key:False for key in BLOCKS}
    ctx.update(cover=_fields("cover",c), report=_fields("report",dict(report,generated_at=c["generated_at"])),
        snapshot=dict(finished_at=datetime.fromtimestamp(report["analysis_time"]).isoformat(),
                      derived_version=result.get("derived_version","")),
        simulated=bool(result.get("source_metadata",{}).get("simulated")), notes=bool(c.get("notes")))
    pre = result.get("preprocessing") or {}
    if "basic" in sections:
        meta = result.get("source_metadata") or {}
        ctx["basic"] = _fields("basic",dict(meta,channel_count=len(meta.get("channels",[])),layout=pre.get("layout","")))
    if "preprocessing" in sections:
        params = {"bad_channels":pre.get("interpolated_channels",[])}
        if "processing.filter" in grants:
            for step in result.get("provenance",[]):
                if step.get("step")=="filter":
                    params.update({"filter_"+k:v for k,v in step["parameters"].items()})
        if "processing.reference" in grants:
            params.update(reference=pre.get("reference"),reference_channels=pre.get("reference_channels"))
        if "ica" in sections:
            ica = result.get("event_related",{}).get("ica") or {}
            params.update(ica_used=bool(ica),ica_method=ica.get("method"),
                ica_fit_highpass_hz=ica.get("fit_highpass_hz"),excluded_components=ica.get("excluded_components"))
        ctx.update(preprocessing_params=True,preproc=_fields("preproc",params))
    if "quality" in sections and result.get("quality"):
        q=result["quality"]
        ctx["quality"]=dict(_fields("quality",q), rows=[
            dict(name=i.get("id"),score=i.get("score"),reason=i.get("reason")) for i in q.get("items",[])])
    if "erp" in sections:
        e=result["event_related"]
        peaks=[dict(p,kind=p["peak_type"]) for p in erp_peaks(result)]
        fields=_fields("erp",e)
        for source,prefix in [("epoch_seconds","epoch"),("baseline_seconds","baseline")]:
            if e.get(source):
                fields[prefix+"_tmin"],fields[prefix+"_tmax"]=e[source]
        ctx["erp"]=dict(fields,reject_peak_to_peak=e.get("rejection_peak_to_peak",""),peak_rows=peaks,
            groups=[dict(label=k,accepted_epochs=v["accepted_epochs"],rejected_epochs=v["rejected_epochs"])
                    for k,v in e.get("groups",{}).items()])
        ctx["erp_peak_table"]=bool(peaks)
    if "bandpower" in sections:
        rows=[dict(channel=i["channel"],unit="µV²",**{k.lower():v["power"] for k,v in i["bands"].items()})
              for i in result.get("channel_bandpower",[]) if i.get("bands")]
        if rows:
            ctx["bandpower"]=dict(rows=rows,bands="Delta / Theta / Alpha / Beta")
    images=[]
    for chart in charts:
        slot="chart_"+("psd" if chart["id"]=="psd_curve" else chart["id"])
        block=SLOTS.get(slot)
        png=chart.get("files",{}).get("png")
        if png and block and BLOCKS[block].split()[0] in sections:
            ctx[block]=ctx[block] or True
            images.append((slot,png))
    return _convert(blob,ctx,images,program)[0]


@router.post("/{tid}/preview")
def preview(tid:int, request:Request):
    with closing(storage.connect()) as db:
        item=find(db,tid)
    if item["format"]!="docx":
        raise HTTPException(409,"仅自定义模板需要试渲染")
    program, fingerprint=runtime()
    blob=verified(item["relative_path"],item["sha256"])
    summary=scan(blob)
    from PIL import Image, ImageDraw
    from io import BytesIO
    sample=Image.new("RGB",(600,150),"white")
    draw=ImageDraw.Draw(sample)
    draw.text((10,10),"EEG LAB - SIMULATED SAMPLE",fill="black")
    draw.line([(0,80),(150,90),(250,35),(350,125),(500,60),(599,80)],fill="blue",width=4)
    buf=BytesIO()
    sample.save(buf,"PNG")
    response={}
    warnings=set()
    for mode in ("full","minimal"):
        full=mode=="full"
        ctx={k:full for k in BLOCKS}
        for key,fields in FIELDS.items():
            if full or key in ("cover","report","snapshot","basic"):
                ctx[key]={f:"模拟示例" for f in fields.split()}
        ctx["simulated"]=True
        ctx["cover"].update(title="脑电科研报告 · 模拟试渲染",report_no="DEMO",template_name=item["name"],
                            template_version=item["version"],generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
        if full:
            for path,fields in ROWS.items():
                key,attr=path.split(".")
                ctx[key][attr]=[{f:"示例" for f in fields.split()}]
        images=[(slot,buf.getvalue()) for slot in SLOTS] if full else []
        pdf,alerts=_convert(blob,ctx,images,program)
        warnings.update(alerts)
        response[mode]=base64.b64encode(pdf).decode("ascii")
    summary.update(environment=fingerprint,warnings=sorted(warnings),full=True,minimal=True)
    with transaction() as db:
        current=find(db,tid)
        verified(current["relative_path"],item["sha256"])
        db.execute("""UPDATE report_templates SET previewed_ok_at=?,preview_renderer_version=?,
            validation_summary=?, status=CASE WHEN status='draft' THEN 'validated' ELSE status END,
            updated_at=? WHERE id=?""",(time.time(),REPORT_RENDERER_VERSION,json.dumps(summary),time.time(),tid))
        audit(db,request,find(db,tid),"preview",current)
    return dict(response,warnings=sorted(warnings))
