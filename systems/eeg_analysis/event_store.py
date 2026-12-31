"""Immutable event selections. Source times are never overwritten by offsets."""
import hashlib
import json
import time
from fastapi import HTTPException
from .core import align_events
from .event_timing import alignment, duration, finite


def migrate(db):
    from .permissions import migrate_event_endpoints
    db.execute("""CREATE TABLE event_sources(id INTEGER PRIMARY KEY, owner INTEGER NOT NULL,
        file_id INTEGER NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL,
        UNIQUE(owner,file_id,digest))""")
    db.execute("""CREATE TABLE event_versions(id INTEGER PRIMARY KEY, owner INTEGER NOT NULL,
        file_id INTEGER NOT NULL, revision INTEGER NOT NULL, source_id INTEGER REFERENCES event_sources(id),
        created REAL NOT NULL, selection TEXT NOT NULL, payload TEXT NOT NULL, request_hash TEXT NOT NULL,
        UNIQUE(owner,file_id,revision))""")
    db.execute("""CREATE TABLE event_selections(owner INTEGER NOT NULL,file_id INTEGER NOT NULL,
        revision INTEGER NOT NULL, active_version_id INTEGER REFERENCES event_versions(id),
        PRIMARY KEY(owner,file_id))""")
    migrate_event_endpoints(db)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("事件版本迁移失败")
    db.execute("PRAGMA user_version=9")


def _head(db, uid, fid):
    row = db.execute("SELECT revision,active_version_id FROM event_selections WHERE owner=? AND file_id=?",
                     (uid,fid)).fetchone()
    return tuple(row) if row else (0,None)


def active_id(db, uid, fid):
    return _head(db,uid,fid)[1]


def _linked(db, uid, fid):
    # Reuse only the external portion of a prior selection, already aligned.
    prior = db.execute("""SELECT payload FROM event_versions WHERE owner=? AND file_id=?
        AND payload != '[]' ORDER BY revision DESC LIMIT 1""",(uid,fid)).fetchone()
    if prior:
        linked = [e for e in json.loads(prior[0]) if e.get("source") in ("manual","external","linked")]
        if linked:
            return linked
    # Legacy payloads already contain corrected times.
    old = db.execute("SELECT payload FROM events WHERE owner=? AND file_id=? ORDER BY created DESC,id DESC LIMIT 1",
                     (uid,fid)).fetchone()
    return json.loads(old[0]) if old else []


def _version(db, uid, fid, vid):
    row = db.execute("SELECT * FROM event_versions WHERE owner=? AND file_id=? AND id=?", (uid,fid,vid)).fetchone()
    if not row:
        raise HTTPException(409, "事件版本不存在，请刷新")
    return row


def _is_note(label):
    return label.strip().lower().startswith(("bad","edge","boundary","new segment"))


def summary(db, uid, fid, metadata):
    rev, vid = _head(db,uid,fid)
    linked = _linked(db,uid,fid)
    n = metadata.get("embedded_event_count")
    total = (n or 0) + len(linked) + metadata.get("trigger_event_count",0)
    error = n is None or metadata.get("event_errors")
    status = "error" if error else "pending" if total else "none"
    if status == "pending" and metadata.get("annotation_labels") and not linked and not metadata.get("trigger_event_count") and all(_is_note(x) for x in metadata["annotation_labels"]):
        status = "notes"
    sources = []
    if vid:
        row = _version(db,uid,fid,vid)
        sources = json.loads(row["selection"])["sources"]
        total = len(json.loads(row["payload"]))
        status = "confirmed"
    return dict(event_status=status,event_count=None if status=="error" else total,
                event_source="+".join(sources),active_version_id=vid,event_revision=rev,
                has_persisted_event_link=bool(linked),has_embedded_events=bool(n),
                has_linked_events=bool(total),has_validated_event_marks=bool(vid))


def read(db, uid, fid, rec, version_id=None):
    rev, active = _head(db,uid,fid)
    vid = version_id if version_id is not None else active
    raw = dict(embedded=[duration(e) for e in rec.embedded_events],
               trigger=[duration(e) for e in rec.trigger_events],
               linked=[duration(e, legacy=True) for e in _linked(db,uid,fid)])
    counts = {k:len(v) for k,v in raw.items()}
    events, sources = [], []
    if vid:
        row = _version(db,uid,fid,vid)
        events = [duration(e, legacy=True) for e in json.loads(row["payload"])]
        sources = json.loads(row["selection"])["sources"]
    status = "confirmed" if vid else "error" if rec.event_errors else "pending" if sum(counts.values()) else "none"
    if status == "pending" and all(_is_note(e["label"]) for rows in raw.values() for e in rows):
        status = "notes"
    history = []
    for r in db.execute(
        "SELECT id,revision,created,selection,source_id FROM event_versions WHERE owner=? AND file_id=? ORDER BY revision DESC",
        (uid,fid)):
        meta = json.loads(r["selection"])
        history.append(dict(id=r["id"], revision=r["revision"], created=r["created"],
                            sources=meta["sources"], source_id=r["source_id"],
                            confirmed_by=meta.get("confirmed_by"), offset_seconds=meta.get("offset_seconds")))
    selection = json.loads(row["selection"]) if vid else {}
    return dict(**raw,events=events,revision=rev,active_version_id=vid,status=status,
                offset_seconds=selection.get("offset_seconds"),alignment=selection.get("alignment"),
                source_id=row["source_id"] if vid else None,
                counts=dict(counts,active=len(events)),sources=counts,event_source="+".join(sources),
                warnings=rec.event_errors,history=history)


def _hash(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def preview(db,uid,fid,rec,body):
    state = read(db,uid,fid,rec)
    if type(body.get("revision")) is not int or body["revision"] != state["revision"]:
        raise HTTPException(409,"事件版本已变更，请刷新")
    sources = body.get("sources")
    if (not isinstance(sources,list) or not sources or
            any(k not in ("embedded","trigger","linked","external","manual") for k in sources)
            or len(set(sources)) != len(sources) or {"manual","external"} <= set(sources)):
        raise HTTPException(422,"请选择有效事件来源")
    labels = body.get("labels")
    if labels is not None and (not isinstance(labels,list) or not all(isinstance(x,str) for x in labels)):
        raise HTTPException(422,"标签列表无效")
    excluded = body.get("excluded_labels", [])
    if not isinstance(excluded,list) or any(not isinstance(x,str) for x in excluded):
        raise HTTPException(422,"排除标签无效")
    excluded = set(excluded)
    shifted = set(sources) & {"external","manual"}
    try:
        if not shifted and body.get("sync_points"):
            raise ValueError("同步点仅用于新导入或手工事件")
        offset = finite(body.get("offset_seconds"), "偏移秒数") if shifted else 0
        evidence = alignment(body.get("sync_points", []), offset, rec.duration) if shifted else None
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc
    events, warnings = [], []
    raw = {}
    for source in sources:
        rows = state.get(source,body.get("events"))
        if not isinstance(rows,list) or not rows:
            raise HTTPException(422,"所选来源没有事件")
        raw[source] = rows
        for i,e in enumerate(rows,1):
            try:
                if not isinstance(e.get("label"),str):
                    raise ValueError("标签必须是文本")
                finite(e.get("onset_seconds"), "时间")
                e = duration(e)
                name = e["label"].strip()
                if name in excluded or (labels is not None and name not in labels):
                    continue
                if _is_note(name):
                    warnings.append("已排除设备或坏段标注 " + name)
                    continue
                delta = offset if source in shifted else 0
                item = align_events(rec,[e],offset_seconds=delta,confirmed=True)[0]
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as exc:
                raise HTTPException(422,f"{source} 第 {i} 行无效：{exc}") from exc
            identity = _hash([uid, fid, source, i, e["onset_seconds"], name, e["duration_seconds"]])
            linked = source == "linked"
            events.append(dict(item,source=source,original_seconds=e.get("original_seconds",e["onset_seconds"]) if linked else e["onset_seconds"],
                               source_row=e.get("source_row",i) if linked else i,
                               original_source=e.get("original_source",e.get("source","linked")) if linked else source,
                               event_id=e.get("event_id",identity) if linked else identity,
                               applied_offset_seconds=e.get("applied_offset_seconds") if linked else delta,
                               channel=e.get("channel") if source=="trigger" else None))
    if not events:
        raise HTTPException(422,"没有可用的实验事件")
    events.sort(key=lambda x:x["sample_index"])
    seen, conflicts, kept = {}, [], []
    for event in events:
        idx, label = event["sample_index"],event["label"]
        group = seen.setdefault(idx,set())
        if label in group:
            if body.get("deduplicate") is True:
                warnings.append(f"采样点 {idx} 已按来源顺序保留首条 {label}")
                continue
            conflicts.append(dict(sample_index=idx,labels=[label],type="duplicate"))
        elif group and body.get("allow_concurrent") is not True:
            conflicts.append(dict(sample_index=idx,labels=sorted(group | {label}),type="concurrent"))
        group.add(label)
        kept.append(event)
    settings = {k:v for k,v in body.items() if k not in ("preview_hash","confirmed")}
    count = sum(len(rows) for rows in raw.values())
    return dict(events=kept,revision=state["revision"],counts=dict(input=count,excluded=count-len(kept),active=len(kept)),
                conflicts=conflicts,warnings=warnings,alignment=evidence,
                preview_hash=_hash([uid,fid,rec.checksum,settings,raw,kept]))


def confirm(db,uid,fid,rec,body):
    if body.get("confirmed") is not True:
        raise HTTPException(422,"请明确确认事件")
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    rev, vid = _head(db,uid,fid)
    signature = _hash(body)
    last = db.execute("SELECT request_hash FROM event_versions WHERE owner=? AND file_id=? AND revision=?",
                      (uid,fid,rev)).fetchone()
    if last and last[0] == signature:
        return read(db,uid,fid,rec)
    if type(body.get("revision")) is not int or body["revision"] != rev:
        raise HTTPException(409,"事件版本已变更，请刷新")
    revoke = body.get("revoke") is True
    if revoke:
        if not vid:
            raise HTTPException(409,"没有可撤销的版本")
        events = []
    else:
        result = preview(db,uid,fid,rec,body)
        if result["conflicts"] or result["preview_hash"] != body.get("preview_hash"):
            raise HTTPException(409,"请处理冲突并重新预览")
        events = result["events"]
    selection = {k:body[k] for k in ("sources","labels","excluded_labels","deduplicate","allow_concurrent","preview_hash")
                 if k in body}
    if not revoke:
        selection["counts"] = result["counts"]
        selection["alignment"] = result["alignment"]
        if result["alignment"]:
            selection["offset_seconds"] = result["alignment"]["offset_seconds"]
    selection.update(confirmed_by=uid,time_unit="s",sample_origin=0,rule="nearest-sample-v1",
                     warnings=[] if revoke else result["warnings"])
    if revoke:
        selection["sources"] = []
    raw = {k:(rec.embedded_events if k=="embedded" else rec.trigger_events if k=="trigger" else
              _linked(db,uid,fid) if k=="linked" else body["events"]) for k in selection["sources"]}
    digest = _hash(raw)
    db.execute("INSERT OR IGNORE INTO event_sources(owner,file_id,digest,payload) VALUES(?,?,?,?)",
               (uid,fid,digest,json.dumps(raw)))
    sid = db.execute("SELECT id FROM event_sources WHERE owner=? AND file_id=? AND digest=?",(uid,fid,digest)).fetchone()[0]
    new = db.execute("""INSERT INTO event_versions(owner,file_id,revision,source_id,created,selection,payload,request_hash)
                        VALUES(?,?,?,?,?,?,?,?)""",(uid,fid,rev+1,sid,time.time(),json.dumps(selection),json.dumps(events),signature)).lastrowid
    db.execute("INSERT OR REPLACE INTO event_selections VALUES(?,?,?,?)",(uid,fid,rev+1,None if revoke else new))
    return read(db,uid,fid,rec)


def legacy_confirm(db,uid,fid,rec,body):
    if body.get("confirmed") is not True or not body.get("events"):
        raise HTTPException(422,"请确认偏移并提供事件")
    if rec.embedded_events or rec.trigger_events or _linked(db,uid,fid) or _head(db,uid,fid)[0]:
        raise HTTPException(409,"请在事件管理中预览并确认来源")
    data = dict(body,revision=0,sources=["external"],revoke=False)
    data["preview_hash"] = preview(db,uid,fid,rec,data)["preview_hash"]
    return dict(confirm(db,uid,fid,rec,data),offset_seconds=body.get("offset_seconds",0),alignment="user-confirmed")
