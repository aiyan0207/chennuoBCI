"""B02 migration rehearsal. Only synthetic databases in a new temporary directory."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


class InterruptMigration(Exception):
    pass


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def snapshot(db):
    check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "integrity")
    check(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign keys")
    return version(db), tuple(db.iterdump())


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def seed(db, v):
    check(version(db) == v, "wrong migration boundary")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("INSERT INTO users(id,username,plan) VALUES(1,'synthetic','basic'),(2,'sim','pro')")
    db.execute("INSERT INTO folders VALUES(1,1,'sim',0)")
    db.execute("INSERT INTO files(id,owner,folder,name,rate,units) VALUES(1,1,1,'fixture',500,'uV')")
    db.execute("""INSERT INTO events VALUES(1,1,1,'[{"time":1,"label":"cue"}]',0)""")
    db.execute("""INSERT INTO report_snapshots(job_id,owner,file_id,name,derived_version,finished_at,result)
                  VALUES('job',1,1,'test','sim',0,'{}')""")
    if v >= 8:
        db.execute("""INSERT INTO reports(report_id,report_no,job_id,owner_id,template_id,template_hash,
                      template_name,template_version,template_format,snapshot_hash,cover_json,sections_json,
                      grants_snapshot,created_at,request_hash)
                      SELECT 'rpt_test','test','job',1,id,sha256,name,version,format,'sim','{}','[]','[]',0,'sim'
                      FROM report_templates WHERE is_default=1""")
        check(db.execute("SELECT count(*) FROM reports").fetchone()[0] == 1, "template")
    if v >= 9:
        db.execute("INSERT INTO event_sources VALUES(1,1,1,'sim','[]')")
        db.execute("""INSERT INTO event_versions VALUES(1,1,1,1,1,0,'{"sources":["manual"]}','[]','sim')""")
        db.execute("INSERT INTO event_selections VALUES(1,1,1,1)")
    if v >= 10:
        db.execute("INSERT INTO paradigm_plans VALUES(1,1,1,1,0,'{}','{}')")
    if v >= 11:
        db.execute("INSERT INTO paradigm_drafts VALUES(1,1,1,1,0,'{}')")
    db.commit()


def preserved(db):
    tables = ("users", "folders", "files", "events", "plan_permissions", "reports",
              "event_sources", "event_versions", "event_selections", "paradigm_plans", "paradigm_drafts")
    rows = {table: list(map(tuple, db.execute(f"SELECT * FROM {table} ORDER BY rowid")))
            for table in tables if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()}
    rows["plan_permissions"] = [r for r in rows["plan_permissions"] if not r[1].startswith("paradigm.")]
    rows["report_snapshots"] = list(map(tuple, db.execute(
        "SELECT job_id,owner,file_id,name,derived_version,finished_at,result FROM report_snapshots")))
    return rows


def catalog(db):
    return [tuple(row) for row in db.execute(
        "SELECT method,path,permission_code FROM api_endpoints e JOIN permission_endpoints p "
        "ON e.id=p.endpoint_id ORDER BY 1,2,3")]


def interrupt(connect, target, after_write):
    module, name = target
    original = getattr(module, name)

    def stop(*args):
        if after_write:
            original(*args)
        raise InterruptMigration

    with patch.object(module, name, stop):
        try:
            with closing(connect()):
                raise RuntimeError("migration hook not reached")
        except InterruptMigration:
            pass


def run(root):
    # Set storage before importing any application modules. Never accept a DB path from CLI.
    os.environ["EEG_DATA_DIR"] = str(root)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from eeg_analysis import server, report_schema, event_store, paradigm_store, acquisition, paradigm_schema, quality_api
    stages = {7: (report_schema, "migrate_reports"), 8: (event_store, "migrate"),
              9: (paradigm_store, "migrate"), 10: (paradigm_store, "migrate_drafts"),
              11: (paradigm_store, "migrate_recognition"), 12: (acquisition, "migrate"),
              13: (paradigm_schema, "migrate"), 14: (quality_api, "migrate")}
    check(server.DATA == root, "isolation")
    with closing(server.connect()) as db:
        baseline = snapshot(db)
        endpoints = catalog(db)
        check(version(db) == 15 and endpoints, "update the rehearsal for the new schema")
    with closing(server.connect()) as db:
        check(snapshot(db) == baseline, "empty restart")
    print("empty -> v15 OK; SQLite", sqlite3.sqlite_version)

    for v, late in [(v, False) for v in range(7, 16)] + [(7, True)]:
        folder = root / (str(v) + ("-late" if late else ""))
        folder.mkdir()
        server.DATA, server.DB = folder, folder / "eeg.sqlite3"
        if v in stages:
            # Stop before the next migration. All earlier stages have actually committed.
            interrupt(server.connect, stages[v], False)
        else:
            server.connect().close()
        with closing(sqlite3.connect(server.DB)) as db:
            seed(db, v)
            initial, old = snapshot(db), preserved(db)
        if v in stages:
            interrupt(server.connect, stages[14 if late else v], True)
            with readonly(server.DB) as db:
                if late:
                    check(version(db) == 14, "earlier committed stages")
                    snapshot(db)
                else:
                    check(snapshot(db) == initial, "transaction rollback")
            copies = list(folder.glob(f"eeg-before-v{v + 1}-*.sqlite3"))
            check(len(copies) == 1, "missing or ambiguous automatic backup")
            restored = folder / "restored.sqlite3"
            with readonly(copies[0]) as source, closing(sqlite3.connect(restored)) as dest:
                check(snapshot(source) == initial, "automatic backup")
                source.backup(dest)
                check(snapshot(dest) == initial, "restored content")
            server.DB = restored
        with closing(server.connect()) as db:
            check(version(db) == 15 and catalog(db) == endpoints, "target version or permissions")
            current = preserved(db)
            if v<15:
                before=set(old["plan_permissions"])
                eligible={p for p in ("basic","pro") if (p,"quality.read") in before and (p,"event.manage") in before}
                added={(p,c) for p in eligible for c in ("quality.run","quality.review")}
                check(set(current["plan_permissions"])==before|added,"unexpected permission changes")
                current["plan_permissions"]=[r for r in current["plan_permissions"] if r not in added]
            check(all(current[k] == rows for k, rows in old.items()), "preserved rows")
            upgraded = snapshot(db)
        with closing(server.connect()) as db:
            check(snapshot(db) == upgraded, "restart changed content")
        print(f"v{v} -> v15 OK", "late failure" if late else "")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="eeg-synthetic-") as tmp:
        run(Path(tmp).resolve())
