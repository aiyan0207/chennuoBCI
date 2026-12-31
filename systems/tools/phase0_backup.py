"""Local v12 rehearsal only. Never run application migrations on the source."""
import argparse
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(db):
    if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("pragma foreign_key_check").fetchall():
        raise ValueError("Broken foreign keys")
    tables = db.execute("select name from sqlite_master where type='table' order by name")
    return {t: db.execute('select count(*) from "' + t.replace('"', '""') + '"').fetchone()[0]
            for t, in tables}


def check_paths(db, source, backup):
    mapping, hashes, missing = {}, {}, []
    for fid, raw, expected in db.execute("select id,path,checksum from files"):
        path = (source / raw).resolve()
        if not path.is_file():
            missing.append(fid)
            path = (source / path.name).resolve()
        relative = path.relative_to(source).as_posix()
        # webapp._commit_staged_upload includes each UTF-8 relative name and NUL.
        # This v12 snapshot has one file per BDF upload and one legacy CSV.
        actual = digest(backup / relative)
        if actual != expected and path.suffix.lower() == ".bdf":
            package = hashlib.sha256(path.name.encode("utf-8") + bytes([0]))
            with (backup / relative).open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    package.update(chunk)
            actual = package.hexdigest()
        if not expected or actual != expected:
            raise ValueError(f"Unverified EEG record {fid}")
        mapping[fid] = relative
        hashes[relative] = expected
    for table in ("report_templates", "report_pdf_cache", "report_archives"):
        for raw, expected in db.execute(f"select relative_path,sha256 from {table} where relative_path is not null"):
            rel = (source / raw).resolve().relative_to(source).as_posix()
            if not expected or digest(backup / rel) != expected:
                raise ValueError(f"Unverified asset in {table}")
            hashes[rel] = expected
    return mapping, hashes, missing


def rehearse(source, out):
    if out.is_relative_to(source) or source.is_relative_to(out):
        raise ValueError("Separate source and output directories required")
    out.mkdir(exist_ok=False)
    backup, restore = out / "backup", out / "restore"
    backup.mkdir()
    name = "eeg.sqlite3"
    with closing(sqlite3.connect((source / name).as_uri() + "?mode=ro", uri=True)) as live:
        version = live.execute("pragma user_version").fetchone()[0]
        if version != 12:
            raise ValueError("Expected version 12")
        before = live.execute("pragma data_version").fetchone()
        with closing(sqlite3.connect(backup / name)) as snapshot:
            live.backup(snapshot)
            counts = verify(snapshot)
        def inventory():
            result = {}
            for path in source.rglob("*"):
                stat = path.lstat()
                if getattr(stat, "st_file_attributes", 0) & 1024 or path.is_symlink():
                    raise ValueError("Unexpected link in data tree")
                if path.is_file() and path.parent == source and path.name in (
                    name, name + "-wal", name + "-shm", name + "-journal"
                ):
                    continue
                if path.is_file():
                    result[path.relative_to(source).as_posix()] = (stat.st_size, stat.st_mtime_ns)
            return result
        files = inventory()
        manifest = {name: digest(backup / name)}
        for rel in files:
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / rel, dest)
            manifest[rel] = digest(dest)
            if digest(source / rel) != manifest[rel]:
                raise ValueError("File changed during copy")
        if inventory() != files or before != live.execute("pragma data_version").fetchone():
            raise ValueError("Concurrent change, discard snapshot and retry")
    shutil.copytree(backup, restore)
    for rel, expected in manifest.items():
        if digest(restore / rel) != expected:
            raise ValueError("Restored digest mismatch")
    with closing(sqlite3.connect(restore / name)) as db:
        if verify(db) != counts or db.execute("pragma user_version").fetchone()[0] != version:
            raise ValueError("Snapshot mismatch")
        mapping, hashes, missing = check_paths(db, source, backup)
        with db:
            for fid, rel in mapping.items():
                db.execute("update files set path=? where id=?", (str(restore / rel), fid))
        if verify(db) != counts or check_paths(db, restore, restore) != (mapping, hashes, []):
            raise ValueError("Restored path mismatch")
    report = dict(version=version, counts=counts, stale_paths=missing, records=mapping,
                  verified_assets=len(hashes), backup_sha256=manifest)
    (out / "verified.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(version, len(counts), len(manifest), len(hashes), len(missing), len(mapping))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("new_private_directory", type=Path)
    args = parser.parse_args()
    rehearse(args.source.resolve(), args.new_private_directory.resolve())
