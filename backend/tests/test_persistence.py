from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

import pytest
from pydantic import ValidationError

from vector.kernel.events import EventBus
from vector.persistence import (
    ConflictError,
    ConversationService,
    Database,
    DatabaseCorruptError,
    MigrationError,
    NotFoundError,
    PersistenceError,
    SchemaVersionError,
)
from vector.persistence import migrator as migrator_mod
from vector.persistence.hlc import HybridClock, decode
from vector.persistence.migrator import Migration, Migrator, discover, split_statements
from vector.persistence.models import (
    ConversationCreate,
    ConversationUpdate,
    MessageCreate,
    ProjectCreate,
    ProjectUpdate,
)


@pytest.fixture
def db(tmp_path: Path):  # type: ignore[no-untyped-def]
    database = Database.open(tmp_path / "vector.db")
    yield database
    database.close()


@pytest.fixture
def svc(db: Database) -> ConversationService:
    return ConversationService(db, EventBus())


def _schema(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [(r[0], r[1]) for r in rows]


def _autocommit(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---- migrations ---------------------------------------------------------------------------


def test_migrations_are_numbered_and_paired() -> None:
    migrations = discover()
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))
    assert all(m.up.strip() and m.down.strip() for m in migrations)


def test_migration_up_down_up_roundtrip(tmp_path: Path) -> None:
    conn = _autocommit(tmp_path / "m.db")
    m = Migrator(conn)
    baseline = _schema(conn)  # ledger only
    assert m.migrate() == [("up", v) for v in range(1, m.latest + 1)]
    migrated = _schema(conn)
    assert {"project", "conversation", "message", "change_log", "sync_state", "meta"} <= {
        n for n, _ in migrated
    }
    assert m.status().up_to_date
    assert m.migrate(0) == [("down", v) for v in range(m.latest, 0, -1)]
    assert _schema(conn) == baseline
    m.migrate()
    assert _schema(conn) == migrated
    assert m.migrate() == []  # idempotent
    conn.close()


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    conn = _autocommit(tmp_path / "m.db")
    bad = Migration(1, "bad", "CREATE TABLE ok_table (id TEXT);\nCREATE TABLE broken (;", "")
    with pytest.raises(MigrationError, match="0001_bad"):
        Migrator(conn, [bad]).migrate()
    names = {n for n, _ in _schema(conn)}
    assert "ok_table" not in names
    assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == 0
    conn.close()


def test_edited_migration_is_detected(tmp_path: Path) -> None:
    conn = _autocommit(tmp_path / "m.db")
    Migrator(conn).migrate()
    tampered = [Migration(m.version, m.name, m.up + "\n-- edited", m.down) for m in discover()]
    with pytest.raises(MigrationError, match="changed after it was applied"):
        Migrator(conn, tampered).status()
    conn.close()


def test_newer_database_is_refused(tmp_path: Path) -> None:
    conn = _autocommit(tmp_path / "m.db")
    Migrator(conn).migrate()
    conn.execute(
        "INSERT INTO schema_migrations VALUES (999, 'future', 'x', '2030-01-01T00:00:00+00:00')"
    )
    with pytest.raises(SchemaVersionError):
        Migrator(conn).status()
    conn.close()


def test_migrator_requires_autocommit(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "m.db")
    with pytest.raises(MigrationError, match="autocommit"):
        Migrator(conn)
    conn.close()


def test_split_statements_handles_triggers_and_strings() -> None:
    script = """
    -- comment; with semicolon
    CREATE TABLE t (v TEXT DEFAULT 'a;b');
    CREATE TRIGGER tr BEFORE DELETE ON t
    BEGIN SELECT RAISE(ABORT, 'no; way'); END;
    """
    statements = split_statements(script)
    assert len(statements) == 2
    assert statements[1].rstrip().endswith("END;")
    with pytest.raises(MigrationError, match="incomplete"):
        split_statements("CREATE TABLE x (id TEXT")


# SQLite-only constructs that would break the same migration on PostgreSQL (ADR-0015).
NON_PORTABLE = [
    r"\bAUTOINCREMENT\b",
    r"WITHOUT\s+ROWID",
    r"\bdatetime\(",
    r"\bjulianday\(",
    r"\bstrftime\(",
    r"\bIFNULL\(",
    r"\bINSERT\s+OR\b",
    r"\bREPLACE\s+INTO\b",
    r"\bjson_",
    r"\bPRAGMA\b",
    r"\bGLOB\b",
    r"\bBLOB\b",
    r"\bREAL\b",
    r"\bDATETIME\b",
    r"\bBOOLEAN\b",
]


def test_migrations_use_portable_sql() -> None:
    for m in discover():
        code = "\n".join(line.split("--")[0] for line in (m.up + m.down).splitlines())
        for pattern in NON_PORTABLE:
            assert not re.search(pattern, code, re.IGNORECASE), (m.name, pattern)
        assert re.findall(r"\b(TEXT|INTEGER)\b", code), "expected portable column types"


# ---- database lifecycle -------------------------------------------------------------------


def test_open_creates_private_migrated_db(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "vector.db")
    try:
        assert db.migration_status().up_to_date
        for name in ("vector.db", "vector.db-wal", "vector.db-shm"):
            assert (tmp_path / name).stat().st_mode & 0o777 == 0o600, name
        assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert re.fullmatch(r"[0-9a-f]{16}", db.device_id)
        assert db.check().ok
    finally:
        db.close()


def test_data_and_device_id_survive_reopen(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "vector.db")
    svc = ConversationService(db)
    conv = svc.create_conversation(ConversationCreate(title="Persisted"))
    svc.append_message(conv.id, MessageCreate(role="user", content="hello"))
    device = db.device_id
    db.close()

    db = Database.open(tmp_path / "vector.db")
    try:
        svc = ConversationService(db)
        assert svc.get_conversation(conv.id).message_count == 1
        assert [m.content for m in svc.list_messages(conv.id)] == ["hello"]
        assert db.device_id == device
    finally:
        db.close()


def test_closed_database_raises(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "vector.db")
    db.close()
    with pytest.raises(PersistenceError, match="closed"):
        db.check()


def test_unmigrated_database_refuses_transactions(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "vector.db", migrate=False)
    try:
        with pytest.raises(PersistenceError, match="not migrated"), db.transaction():
            pass
        assert not db.check().ok
        assert "pending" in db.check().detail
    finally:
        db.close()


def test_garbage_file_is_reported_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "vector.db"
    path.write_bytes(b"this is not a database" * 100)
    with pytest.raises(DatabaseCorruptError, match="restore"):
        Database.open(path)


def test_transaction_rolls_back_on_error(db: Database, svc: ConversationService) -> None:
    with pytest.raises(RuntimeError), db.transaction() as uow:
        uow.changes.append(entity="x", entity_id="1", op="insert", payload={})
        raise RuntimeError("boom")
    with db.read() as uow:
        assert list(uow.changes.since("", 10)) == []


def test_pre_migration_backup_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "vector.db"
    db = Database.open(path)
    ConversationService(db).create_project(ProjectCreate(name="keep me"))
    db.close()

    extra = Migration(
        len(discover()) + 1,
        "extra",
        "CREATE TABLE extra_t (id TEXT PRIMARY KEY);",
        "DROP TABLE extra_t;",
    )
    real = discover()
    monkeypatch.setattr(migrator_mod, "discover", lambda: [*real, extra])
    db = Database.open(path)
    try:
        backups = db.list_backups()
        assert len(backups) == 1 and "pre-migrate" in backups[0].name
        assert Database.verify_file(backups[0]).ok
        assert db.migration_status().current == extra.version
    finally:
        db.close()


def test_auto_backups_rotate_but_manual_are_kept(db: Database) -> None:
    manual = db.backup()
    for _ in range(8):
        db.backup(reason="pre-test")
    names = [p.name for p in db.list_backups()]
    assert sum("pre-test" in n for n in names) == 5
    assert manual.exists()


def test_backup_refuses_overwrite_and_bad_reason(db: Database, tmp_path: Path) -> None:
    dest = tmp_path / "b.db"
    db.backup(dest)
    with pytest.raises(PersistenceError, match="overwrite"):
        db.backup(dest)
    with pytest.raises(ValueError):
        db.backup(reason="../evil")


def test_backup_and_restore_roundtrip(db: Database, svc: ConversationService) -> None:
    kept = svc.create_conversation(ConversationCreate(title="before backup"))
    backup = db.backup()
    lost = svc.create_conversation(ConversationCreate(title="after backup"))

    aside = db.restore(backup)

    assert aside.exists()  # previous database moved aside, not deleted
    assert svc.get_conversation(kept.id).title == "before backup"
    with pytest.raises(NotFoundError):
        svc.get_conversation(lost.id)
    assert db.check().ok
    svc.create_conversation(ConversationCreate(title="writable after restore"))


def test_restore_rejects_bad_backup(db: Database, tmp_path: Path) -> None:
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"\0" * 4096)
    with pytest.raises(PersistenceError, match="verification"):
        db.restore(junk)
    assert not Database.verify_file(tmp_path / "missing.db").ok
    plain = tmp_path / "plain.db"
    sqlite3.connect(plain).execute("CREATE TABLE t (x TEXT)").connection.close()
    assert "not a V.E.C.T.O.R." in Database.verify_file(plain).detail
    assert db.check().ok  # live database untouched


# ---- services -----------------------------------------------------------------------------


def test_project_crud_and_versioning(svc: ConversationService) -> None:
    p = svc.create_project(ProjectCreate(name="  Fusion study ", metadata={"field": "plasma"}))
    assert p.name == "Fusion study" and p.version == 1
    updated = svc.update_project(p.id, ProjectUpdate(expected_version=1, description="D-T"))
    assert updated.version == 2 and updated.name == "Fusion study"
    with pytest.raises(ConflictError, match="version 2"):
        svc.update_project(p.id, ProjectUpdate(expected_version=1, name="stale"))
    archived = svc.update_project(p.id, ProjectUpdate(expected_version=2, status="archived"))
    assert [x.id for x in svc.list_projects(status="archived")] == [p.id]
    assert svc.list_projects(status="active") == []
    assert svc.get_project(p.id) == archived
    with pytest.raises(NotFoundError):
        svc.get_project("nope")


def test_conversation_messages_flow(svc: ConversationService) -> None:
    project = svc.create_project(ProjectCreate(name="P"))
    conv = svc.create_conversation(ConversationCreate(title="Chat", project_id=project.id))
    for i, role in enumerate(["user", "assistant", "user"], start=1):
        m = svc.append_message(conv.id, MessageCreate(role=role, content=f"m{i}"))
        assert m.seq == i
    assert [m.seq for m in svc.list_messages(conv.id, after_seq=1, limit=1)] == [2]
    listed = svc.list_conversations(project_id=project.id)
    assert [c.id for c in listed] == [conv.id] and listed[0].message_count == 3
    assert listed[0].updated_at > conv.updated_at


def test_conversation_requires_existing_project(svc: ConversationService) -> None:
    with pytest.raises(NotFoundError, match="project"):
        svc.create_conversation(ConversationCreate(project_id="missing"))


def test_conversation_update_detach_and_archive(svc: ConversationService) -> None:
    project = svc.create_project(ProjectCreate(name="P"))
    conv = svc.create_conversation(ConversationCreate(project_id=project.id))
    detached = svc.update_conversation(
        conv.id, ConversationUpdate(expected_version=1, project_id=None)
    )
    assert detached.project_id is None
    renamed = svc.update_conversation(conv.id, ConversationUpdate(expected_version=2, title="T"))
    assert renamed.project_id is None and renamed.title == "T"  # omitted field unchanged
    svc.update_conversation(conv.id, ConversationUpdate(expected_version=3, status="archived"))
    with pytest.raises(ConflictError, match="archived"):
        svc.append_message(conv.id, MessageCreate(role="user", content="late"))


def test_delete_semantics(svc: ConversationService, db: Database) -> None:
    project = svc.create_project(ProjectCreate(name="P"))
    conv = svc.create_conversation(ConversationCreate(project_id=project.id))
    svc.append_message(conv.id, MessageCreate(role="user", content="x"))
    svc.delete_project(project.id)
    assert svc.get_conversation(conv.id).project_id is None  # detached, not deleted
    svc.delete_conversation(conv.id)
    assert db.conn.execute("SELECT count(*) FROM message").fetchone()[0] == 0  # cascade
    with pytest.raises(NotFoundError):
        svc.delete_conversation(conv.id)
    with pytest.raises(NotFoundError):
        svc.list_messages(conv.id)


def test_every_mutation_is_in_the_op_log(svc: ConversationService, db: Database) -> None:
    p = svc.create_project(ProjectCreate(name="P"))
    c = svc.create_conversation(ConversationCreate(project_id=p.id))
    svc.append_message(c.id, MessageCreate(role="user", content="hi"))
    svc.update_conversation(c.id, ConversationUpdate(expected_version=1, title="T"))
    svc.delete_conversation(c.id)
    with db.read() as uow:
        log = list(uow.changes.since("", 100))
    assert [(x.entity, x.op) for x in log] == [
        ("project", "insert"),
        ("conversation", "insert"),
        ("message", "insert"),
        ("conversation", "update"),
        ("conversation", "delete"),
    ]
    assert [x.hlc for x in log] == sorted(x.hlc for x in log)
    assert all(x.device_id == db.device_id for x in log)
    assert log[3].payload == {"title": "T", "version": 2}
    with db.read() as uow:
        assert [x.id for x in uow.changes.since(log[2].hlc, 100)] == [log[3].id, log[4].id]


def test_events_are_emitted(db: Database) -> None:
    bus = EventBus()
    svc = ConversationService(db, bus)
    c = svc.create_conversation(ConversationCreate())
    svc.append_message(c.id, MessageCreate(role="user", content="hi"))
    topics = [e.topic for e in bus.history("data", limit=10)]
    assert topics == ["data.conversation", "data.message"]


def test_concurrent_appends_get_unique_sequence(svc: ConversationService) -> None:
    conv = svc.create_conversation(ConversationCreate())
    errors: list[Exception] = []

    def worker() -> None:
        try:
            for _ in range(10):
                svc.append_message(conv.id, MessageCreate(role="user", content="x"))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    seqs = [m.seq for m in svc.list_messages(conv.id, limit=200)]
    assert seqs == list(range(1, 41))


def test_input_validation() -> None:
    with pytest.raises(ValidationError):
        MessageCreate(role="user", content="   ")
    with pytest.raises(ValidationError):
        MessageCreate(role="robot", content="x")  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="exceeds"):
        ProjectCreate(name="p", metadata={"blob": "x" * 20_000})
    with pytest.raises(ValidationError, match="JSON"):
        ProjectCreate(name="p", metadata={"bad": float("nan")})
    with pytest.raises(ValidationError):
        ProjectCreate(name="p", unexpected=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ConversationUpdate(expected_version=0)


def test_paging_is_clamped(svc: ConversationService) -> None:
    for i in range(3):
        svc.create_project(ProjectCreate(name=f"p{i}"))
    assert len(svc.list_projects(limit=0)) == 1
    assert len(svc.list_projects(limit=10_000)) == 3
    assert len(svc.list_projects(offset=-5)) == 3


# ---- hybrid logical clock -----------------------------------------------------------------


def test_hlc_is_monotonic_under_a_frozen_clock() -> None:
    clock = HybridClock("dev1", now_ms=lambda: 1_000)
    stamps = [clock.now() for _ in range(5)]
    assert stamps == sorted(stamps) and len(set(stamps)) == 5
    assert decode(stamps[-1]) == (1_000, 4, "dev1")


def test_hlc_observe_moves_past_remote() -> None:
    clock = HybridClock("a", now_ms=lambda: 1_000)
    clock.observe("0000000005000-000003-b")
    assert decode(clock.now())[:2] == (5_000, 5)
    with pytest.raises(ValueError):
        HybridClock("bad-id")


def test_change_log_stamps_stay_unique_across_connections(tmp_path: Path) -> None:
    # Two handles on one file (e.g. gateway + CLI) share a device id; their op-log stamps
    # must never collide and must keep increasing in commit order.
    path = tmp_path / "two.db"
    first, second = Database.open(path), Database.open(path)
    try:
        stamps = []
        for i in range(50):
            db = first if i % 2 else second
            with db.transaction() as uow:
                stamps.append(
                    uow.changes.append(entity="t", entity_id=str(i), op="insert", payload={}).hlc
                )
        assert len(set(stamps)) == 50 and stamps == sorted(stamps)
    finally:
        first.close()
        second.close()
