"""Only disposable v9 records and simulated event markers are used here."""
from contextlib import closing
import sqlite3

from fastapi import HTTPException
import pytest

from eeg_analysis import paradigm_store as store, server


@pytest.fixture
def previous(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "sample.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(store, "migrate", lambda db: None)
        with closing(server.connect()) as db, db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 9
            db.execute("INSERT INTO files(id,owner,name) VALUES(5,1,'simulated.csv')")
            db.execute("""INSERT INTO event_versions(id,owner,file_id,revision,created,selection,payload,request_hash)
                          VALUES(7,1,5,1,0,'{"sources":["manual"]}','[]','sample')""")
            db.execute("INSERT INTO event_selections VALUES(1,5,1,7)")
    return tmp_path


def test_upgrade_and_restore_point(previous):
    for _ in range(2):
        with closing(server.connect()) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 14
            routes = db.execute("SELECT method,path FROM api_endpoints WHERE path LIKE '/api/files/%/paradigms%'")
            assert {" ".join(row) for row in routes} == set(store.PARADIGM_ROUTES) | {store.DRAFT_ROUTE, store.RECOGNIZE_ROUTE}
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
    backups = list(previous.glob("sample-before-v10-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as backup:
        assert backup.execute("PRAGMA user_version").fetchone()[0] == 9
        assert backup.execute("SELECT active_version_id FROM event_selections").fetchone()[0] == 7
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_draft_migration_rollback_and_retry(previous, monkeypatch):
    with closing(sqlite3.connect(server.DB)) as db, db:
        store.migrate(db)
    migrate = store.migrate_drafts
    def interrupt(db):
        migrate(db)
        raise ValueError("interrupted")
    with monkeypatch.context() as patch:
        patch.setattr(store, "migrate_drafts", interrupt)
        with pytest.raises(ValueError, match="interrupted"):
            server.connect()
    for path in [server.DB, next(previous.glob("sample-before-v11-*.sqlite3"))]:
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("pragma user_version").fetchone()[0] == 10
            assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='paradigm_drafts'").fetchone()
    with closing(server.connect()) as db:
        assert db.execute("pragma user_version").fetchone()[0] == 14
        assert db.execute("SELECT active_version_id FROM event_selections").fetchone()[0] == 7


def test_recognition_upgrade_preserves_draft(previous):
    with closing(sqlite3.connect(server.DB)) as db, db:
        store.migrate(db)
        store.migrate_drafts(db)
        db.execute("INSERT INTO paradigm_drafts VALUES(1,5,7,2,0,'{}')")
    for _ in range(2):
        with closing(server.connect()) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 14
            assert store.get_draft(db, 1, 5)["revision"] == 2
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
    backups = list(previous.glob("sample-before-v12-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 11
        assert db.execute("SELECT revision FROM paradigm_drafts").fetchone()[0] == 2


def test_migration_rolls_back_on_failure(previous, monkeypatch):
    migrate = store.migrate

    def fail(db):
        migrate(db)
        raise ValueError("simulated failure")

    monkeypatch.setattr(store, "migrate", fail)
    with pytest.raises(ValueError, match="simulated failure"):
        server.connect()
    with closing(sqlite3.connect(server.DB)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 9
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='paradigm_plans'").fetchone()
        assert not db.execute("SELECT 1 FROM api_endpoints WHERE path LIKE '/api/files/%/paradigms%'").fetchone()


def test_immutable_versions_and_event_race(previous):
    config = {"goal":"erp", "mapping":{"21":"左手"}}
    assessment = {"status":"review"}
    with closing(server.connect()) as db:
        with db:
            original = store.save(db, 1, 5, 7, config, assessment)
            continuous = store.save(db, 1, 5, 7, {"goal":"continuous"}, assessment)
        assert continuous["event_version_id"] is None
        assert store.list_plans(db, 1, 5, 7) == [continuous, original]
        assert not store.list_plans(db, 2, 5, 7)
        with pytest.raises(HTTPException) as error:
            store.get_plan(db, 2, 5, original["id"], 7)
        assert error.value.status_code == 404
        with pytest.raises(HTTPException) as error, db:
            store.save(db, 2, 5, None, config, assessment)
        assert error.value.status_code == 404
        with pytest.raises(sqlite3.IntegrityError), db:
            db.execute("UPDATE paradigm_plans SET config='{}'")
        with closing(server.connect()) as other, other:
            other.execute("UPDATE event_selections SET revision=2,active_version_id=NULL")
        with pytest.raises(HTTPException) as error, db:
            store.save(db, 1, 5, 7, config, assessment)
        assert error.value.status_code == 409
        assert store.list_plans(db, 1, 5, None) == [continuous, dict(original, stale=True)]
