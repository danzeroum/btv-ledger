"""Real PostgreSQL 16 tests for STD-001 L1, L2, L3 and L5.

These tests require a live PostgreSQL 16 server. The connection string is read from
`BTV_LEDGER_TEST_PG_DSN` (a role able to create databases and roles). They are skipped
only when that variable is unset; the `postgres-rls` CI job and the local Docker
validation set it, so nothing is skipped there.

The suite provisions an isolated database and non-superuser roles, applies the three
SQL migrations, and proves fail-closed RLS, cross-tenant isolation, append-only triggers,
fork-free concurrency and round-trip parity with the Python package.
"""

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from btv_ledger import (
    GENESIS_PREV_HASH,
    EntryDraft,
    HmacSha256Signer,
    LedgerCheckpoint,
    LedgerEntry,
    VerificationStatus,
    build_checkpoint,
    build_entry,
    to_document,
    verify_chain,
)

ROOT = Path(__file__).resolve().parents[3]
SQL_DIR = ROOT / "sql"
ADMIN_DSN = os.environ.get("BTV_LEDGER_TEST_PG_DSN")

TEST_DB = "btv_ledger_test"
OWNER_PASSWORD = "owner_pw"
SVC_PASSWORD = "svc_pw"

REQUIRE_POSTGRES = os.environ.get("BTV_REQUIRE_POSTGRES") == "1"
if REQUIRE_POSTGRES and not ADMIN_DSN:
    raise RuntimeError("BTV_REQUIRE_POSTGRES=1 but BTV_LEDGER_TEST_PG_DSN is not set")

pytestmark = pytest.mark.skipif(not ADMIN_DSN, reason="BTV_LEDGER_TEST_PG_DSN is not set")


def _dsn(user: str, password: str, database: str) -> str:
    """Build a DSN from the admin one by swapping user, password and database."""
    assert ADMIN_DSN is not None
    parts = psycopg.conninfo.conninfo_to_dict(ADMIN_DSN)
    parts.update(user=user, password=password, dbname=database)
    return psycopg.conninfo.make_conninfo(**parts)


def _admin_dsn(database: str | None = None) -> str:
    assert ADMIN_DSN is not None
    parts = psycopg.conninfo.conninfo_to_dict(ADMIN_DSN)
    parts.setdefault("dbname", "postgres")
    if database is not None:
        parts["dbname"] = database
    return psycopg.conninfo.make_conninfo(**parts)


@contextmanager
def _connect(dsn: str, *, autocommit: bool = True) -> Iterator[psycopg.Connection]:
    with psycopg.connect(dsn, autocommit=autocommit) as conn:
        yield conn


def _run_migration(conn: psycopg.Connection, name: str) -> None:
    conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))


def _apply_core_and_rls() -> None:
    """Apply 001 and 002 as the non-superuser owner. Re-runnable after DROP SCHEMA."""
    with _connect(_dsn("btv_ledger_owner", OWNER_PASSWORD, TEST_DB)) as owner:
        _run_migration(owner, "001_btv_ledger_core.sql")
        _run_migration(owner, "002_btv_ledger_rls.sql")


@pytest.fixture(scope="session")
def database() -> Iterator[None]:
    """Create the test database and roles, then apply 000 -> 001 -> 002."""
    with _connect(_admin_dsn()) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(TEST_DB)))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB)))
        for role, password in (
            ("btv_ledger_owner", OWNER_PASSWORD),
            ("btv_ledger_svc", SVC_PASSWORD),
        ):
            exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if exists:
                admin.execute(sql.SQL("DROP OWNED BY {} CASCADE").format(sql.Identifier(role)))
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
            admin.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE NOBYPASSRLS"
                ).format(sql.Identifier(role), sql.Literal(password))
            )
        admin.execute(
            sql.SQL("GRANT CREATE ON DATABASE {} TO btv_ledger_owner").format(
                sql.Identifier(TEST_DB)
            )
        )
    with _connect(_admin_dsn(TEST_DB)) as admin_db:
        _run_migration(admin_db, "000_roles_template.sql")
        admin_db.execute(
            sql.SQL("GRANT btv_ledger_app TO {}").format(sql.Identifier("btv_ledger_svc"))
        )
    _apply_core_and_rls()
    yield


@pytest.fixture
def fresh_schema(database) -> Iterator[None]:
    """Drop and recreate the schema so each test starts with empty tables."""
    with _connect(_dsn("btv_ledger_owner", OWNER_PASSWORD, TEST_DB)) as owner:
        owner.execute("DROP SCHEMA IF EXISTS btv_ledger CASCADE")
    _apply_core_and_rls()
    yield


@pytest.fixture
def svc(fresh_schema) -> Iterator[psycopg.Connection]:
    """A connection as the least-privilege login role used by applications."""
    with _connect(_dsn("btv_ledger_svc", SVC_PASSWORD, TEST_DB), autocommit=False) as conn:
        yield conn


@pytest.fixture
def owner(fresh_schema) -> Iterator[psycopg.Connection]:
    """A connection as the non-superuser schema owner, subject to FORCE RLS."""
    with _connect(_dsn("btv_ledger_owner", OWNER_PASSWORD, TEST_DB), autocommit=False) as conn:
        yield conn


def _set_tenant(conn: psycopg.Connection, tenant: str | None) -> None:
    if tenant is None:
        conn.execute("RESET app.current_tenant_id")
    else:
        conn.execute("SELECT set_config('app.current_tenant_id', %s, false)", (tenant,))


def _make_draft(tenant: str, stream: str, **overrides) -> EntryDraft:
    body = {
        "tenant_id": tenant,
        "stream_id": stream,
        "occurred_at": "2026-01-15T12:00:00Z",
        "source_pillar": "host",
        "event_type": "decision_recorded",
        "actor_kind": "system",
        "actor_ref": "svc-validator",
        "outcome": "accepted",
        "policy_ref": "policy-v1",
        "metadata": {"attempts": 1},
    }
    body.update(overrides)
    return EntryDraft.model_validate(body)


def _build_chain(tenant: str, stream: str, count: int) -> list[LedgerEntry]:
    entries: list[LedgerEntry] = []
    for number in range(1, count + 1):
        prev = entries[-1].entry_hash if entries else GENESIS_PREV_HASH
        draft = _make_draft(tenant, stream, metadata={"attempts": number})
        entries.append(build_entry(draft, seq=number, prev_hash=prev))
    return entries


_ENTRY_COLUMNS = (
    "tenant_id",
    "stream_id",
    "seq",
    "schema_version",
    "prev_hash",
    "entry_hash",
    "hash_algorithm",
    "occurred_at",
    "source_pillar",
    "event_type",
    "actor_kind",
    "actor_ref",
    "outcome",
    "policy_ref",
    "metadata",
    "idempotency_key",
    "payload_hash",
    "payload_hash_algorithm",
)


def _entry_row(doc: dict) -> tuple:
    return tuple(Jsonb(doc["metadata"]) if c == "metadata" else doc.get(c) for c in _ENTRY_COLUMNS)


def _insert_entry(conn: psycopg.Connection, entry: LedgerEntry) -> None:
    doc = to_document(entry)
    columns = sql.SQL(", ").join(sql.Identifier(c) for c in _ENTRY_COLUMNS)
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in _ENTRY_COLUMNS)
    conn.execute(
        sql.SQL("INSERT INTO btv_ledger.ledger_entries ({}) VALUES ({})").format(
            columns, placeholders
        ),
        _entry_row(doc),
    )


_CHECKPOINT_COLUMNS = (
    "tenant_id",
    "stream_id",
    "last_seq",
    "schema_version",
    "head_hash",
    "entry_count",
    "anchored_at",
    "hash_algorithm",
    "signature",
    "signature_algorithm",
    "key_id",
)


def _insert_checkpoint(conn: psycopg.Connection, checkpoint: LedgerCheckpoint) -> None:
    doc = to_document(checkpoint)
    columns = sql.SQL(", ").join(sql.Identifier(c) for c in _CHECKPOINT_COLUMNS)
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in _CHECKPOINT_COLUMNS)
    conn.execute(
        sql.SQL("INSERT INTO btv_ledger.ledger_checkpoints ({}) VALUES ({})").format(
            columns, placeholders
        ),
        tuple(doc.get(c) for c in _CHECKPOINT_COLUMNS),
    )
    conn.commit()


def _append_under_lock(
    conn: psycopg.Connection, tenant: str, stream: str, draft: EntryDraft
) -> LedgerEntry:
    """L3 transaction: SET LOCAL tenant, lock the stream row, insert, advance the head."""
    conn.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant,))
    conn.execute(
        "INSERT INTO btv_ledger.ledger_streams (tenant_id, stream_id) VALUES (%s, %s) "
        "ON CONFLICT (tenant_id, stream_id) DO NOTHING",
        (tenant, stream),
    )
    row = conn.execute(
        "SELECT last_seq, head_hash FROM btv_ledger.ledger_streams "
        "WHERE tenant_id = %s AND stream_id = %s FOR UPDATE",
        (tenant, stream),
    ).fetchone()
    last_seq, head_hash = int(row[0]), str(row[1]).strip()
    if draft.idempotency_key is not None:
        found = conn.execute(
            "SELECT tenant_id, stream_id, seq FROM btv_ledger.ledger_entries "
            "WHERE tenant_id = %s AND stream_id = %s AND idempotency_key = %s",
            (tenant, stream, draft.idempotency_key),
        ).fetchone()
        if found is not None:
            conn.commit()
            return _read_entries(conn, tenant, stream)[found[2] - 1]
    entry = build_entry(draft, seq=last_seq + 1, prev_hash=head_hash)
    _insert_entry(conn, entry)
    conn.execute(
        "UPDATE btv_ledger.ledger_streams "
        "SET last_seq = %s, head_hash = %s, updated_at = now() "
        "WHERE tenant_id = %s AND stream_id = %s",
        (entry.seq, entry.entry_hash, tenant, stream),
    )
    conn.commit()
    return entry


def _read_entries(conn: psycopg.Connection, tenant: str, stream: str) -> list[LedgerEntry]:
    conn.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant,))
    rows = conn.execute(
        "SELECT tenant_id, stream_id, seq, schema_version, prev_hash, entry_hash, "
        "hash_algorithm, occurred_at, source_pillar, event_type, actor_kind, actor_ref, "
        "outcome, policy_ref, metadata, idempotency_key, payload_hash, "
        "payload_hash_algorithm "
        "FROM btv_ledger.ledger_entries "
        "WHERE tenant_id = %s AND stream_id = %s ORDER BY seq",
        (tenant, stream),
    ).fetchall()
    conn.commit()
    entries = []
    for row in rows:
        record = dict(zip(_ENTRY_COLUMNS, row, strict=True))
        record["prev_hash"] = str(record["prev_hash"]).strip()
        record["entry_hash"] = str(record["entry_hash"]).strip()
        if record["payload_hash"] is not None:
            record["payload_hash"] = str(record["payload_hash"]).strip()
        entries.append(LedgerEntry.model_validate(record))
    return entries


def _seed_stream(
    conn: psycopg.Connection, tenant: str, stream: str, count: int
) -> list[LedgerEntry]:
    entries = _build_chain(tenant, stream, count)
    _set_tenant(conn, tenant)
    conn.commit()
    conn.execute(
        "INSERT INTO btv_ledger.ledger_streams "
        "(tenant_id, stream_id, last_seq, head_hash) VALUES (%s, %s, %s, %s)",
        (tenant, stream, entries[-1].seq, entries[-1].entry_hash),
    )
    for entry in entries:
        _insert_entry(conn, entry)
    conn.commit()
    return entries


def test_scram_is_active(database: None) -> None:
    with _connect(_admin_dsn()) as admin:
        assert admin.execute("SHOW password_encryption").fetchone()[0] == "scram-sha-256"
    with _connect(_dsn("btv_ledger_svc", SVC_PASSWORD, TEST_DB)) as svc:
        assert svc.execute("SELECT current_user").fetchone()[0] == "btv_ledger_svc"


def test_rls_fail_closed_without_tenant(svc: psycopg.Connection) -> None:
    for tenant in (None, "", "   "):
        _set_tenant(svc, tenant)
        svc.commit()
        for table in ("ledger_streams", "ledger_entries", "ledger_checkpoints"):
            count = svc.execute(f"SELECT count(*) FROM btv_ledger.{table}").fetchone()[0]
            assert count == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            svc.execute(
                "INSERT INTO btv_ledger.ledger_streams (tenant_id, stream_id) "
                "VALUES ('tenant-a', 's1')"
            )
        svc.rollback()


def test_rls_cross_tenant_isolation(svc: psycopg.Connection) -> None:
    _seed_stream(svc, "tenant-a", "decisions", 2)
    _seed_stream(svc, "tenant-b", "decisions", 2)
    _set_tenant(svc, "tenant-a")
    svc.commit()
    assert svc.execute("SELECT DISTINCT tenant_id FROM btv_ledger.ledger_entries").fetchall() == [
        ("tenant-a",)
    ]
    assert svc.execute("SELECT DISTINCT tenant_id FROM btv_ledger.ledger_streams").fetchall() == [
        ("tenant-a",)
    ]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        svc.execute(
            "INSERT INTO btv_ledger.ledger_streams (tenant_id, stream_id) VALUES ('tenant-b', 'x')"
        )
    svc.rollback()


def test_append_only_privileges_and_triggers(
    svc: psycopg.Connection, owner: psycopg.Connection
) -> None:
    entries = _seed_stream(svc, "tenant-a", "decisions", 1)
    _set_tenant(svc, "tenant-a")
    svc.commit()
    checkpoint = build_checkpoint(entries, anchored_at="2026-01-15T12:05:00Z")
    _insert_checkpoint(svc, checkpoint)
    for table in ("ledger_entries", "ledger_checkpoints"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            svc.execute(f"UPDATE btv_ledger.{table} SET tenant_id = tenant_id")
        svc.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            svc.execute(f"DELETE FROM btv_ledger.{table}")
        svc.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        svc.execute("DELETE FROM btv_ledger.ledger_streams")
    svc.rollback()

    _set_tenant(owner, "tenant-a")
    owner.commit()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        owner.execute("DELETE FROM btv_ledger.ledger_entries")
    owner.rollback()
    _set_tenant(owner, "tenant-a")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        owner.execute("UPDATE btv_ledger.ledger_entries SET outcome = outcome")
    owner.rollback()
    _set_tenant(owner, "tenant-a")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        owner.execute("DELETE FROM btv_ledger.ledger_checkpoints")
    owner.rollback()
    _set_tenant(owner, "tenant-a")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        owner.execute(
            "UPDATE btv_ledger.ledger_streams SET last_seq = last_seq - 1 "
            "WHERE stream_id = 'decisions'"
        )
    owner.rollback()
    _set_tenant(owner, "tenant-a")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        owner.execute("DELETE FROM btv_ledger.ledger_streams")
    owner.rollback()


def test_concurrent_appends_are_fork_free(svc: psycopg.Connection) -> None:
    workers = 4
    per_worker = 5
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            with _connect(_dsn("btv_ledger_svc", SVC_PASSWORD, TEST_DB), autocommit=False) as conn:
                barrier.wait()
                for number in range(per_worker):
                    draft = _make_draft("tenant-a", "decisions", metadata={"attempts": number})
                    _append_under_lock(conn, "tenant-a", "decisions", draft)
        except BaseException as exc:  # noqa: BLE001 - surfaced to the test thread
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors

    entries = _read_entries(svc, "tenant-a", "decisions")
    total = workers * per_worker
    assert [e.seq for e in entries] == list(range(1, total + 1))
    report = verify_chain(entries)
    assert report.status is VerificationStatus.VALID
    assert report.checked_count == total


def test_idempotency_under_retry(svc: psycopg.Connection) -> None:
    first = _append_under_lock(
        svc,
        "tenant-a",
        "decisions",
        _make_draft("tenant-a", "decisions", idempotency_key="retry-1"),
    )
    replay = _append_under_lock(
        svc,
        "tenant-a",
        "decisions",
        _make_draft("tenant-a", "decisions", idempotency_key="retry-1"),
    )
    assert replay.seq == first.seq
    assert replay.entry_hash == first.entry_hash
    entries = _read_entries(svc, "tenant-a", "decisions")
    assert len(entries) == 1
    _set_tenant(svc, "tenant-a")
    svc.commit()
    stream = svc.execute(
        "SELECT last_seq FROM btv_ledger.ledger_streams "
        "WHERE tenant_id = 'tenant-a' AND stream_id = 'decisions'"
    ).fetchone()
    assert stream[0] == 1


def test_sql_checks_reject_invalid_rows(svc: psycopg.Connection) -> None:
    _seed_stream(svc, "tenant-a", "decisions", 1)
    _set_tenant(svc, "tenant-a")
    svc.commit()
    good = _build_chain("tenant-a", "decisions", 1)[0]
    columns = sql.SQL(", ").join(sql.Identifier(c) for c in _ENTRY_COLUMNS)
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in _ENTRY_COLUMNS)
    cases: list[tuple[dict, str]] = [
        ({"seq": 0, "prev_hash": GENESIS_PREV_HASH}, "seq >= 1"),
        ({"seq": 1, "prev_hash": "a" * 64}, "genesis"),
        ({"prev_hash": "a" * 63}, "hex"),
        ({"payload_hash": "b" * 64, "payload_hash_algorithm": None}, "pair"),
        ({"payload_hash": None, "payload_hash_algorithm": "sha256"}, "pair"),
        ({"source_pillar": "other"}, "pillar"),
        ({"metadata": {"big": "x" * 5000}}, "4096"),
    ]
    for offset, (override, _label) in enumerate(cases, start=2):
        record = to_document(good)
        record.update(seq=offset, prev_hash=good.entry_hash)
        record.update(override)
        with pytest.raises(psycopg.errors.CheckViolation):
            svc.execute(
                sql.SQL("INSERT INTO btv_ledger.ledger_entries ({}) VALUES ({})").format(
                    columns, placeholders
                ),
                _entry_row(record),
            )
        svc.rollback()
        _set_tenant(svc, "tenant-a")


def test_round_trip_with_checkpoint(svc: psycopg.Connection) -> None:
    entries = _seed_stream(svc, "tenant-a", "decisions", 3)
    signer = HmacSha256Signer(b"k" * 32, "key-test")
    checkpoint = build_checkpoint(entries, anchored_at="2026-01-15T12:05:00Z", signer=signer)
    _set_tenant(svc, "tenant-a")
    svc.commit()
    _insert_checkpoint(svc, checkpoint)

    row = svc.execute(
        "SELECT tenant_id, stream_id, last_seq, schema_version, head_hash, entry_count, "
        "anchored_at, hash_algorithm, signature, signature_algorithm, key_id "
        "FROM btv_ledger.ledger_checkpoints WHERE tenant_id = 'tenant-a'"
    ).fetchone()
    stored = LedgerCheckpoint.model_validate(dict(zip(_CHECKPOINT_COLUMNS, row, strict=True)))
    loaded = _read_entries(svc, "tenant-a", "decisions")
    report = verify_chain(loaded, checkpoint=stored, signer=signer)
    assert report.status is VerificationStatus.VALID
    assert report.checkpoint_verified is True


def test_metadata_trigger_rejects_invalid_shapes(svc: psycopg.Connection) -> None:
    _seed_stream(svc, "tenant-a", "decisions", 1)
    _set_tenant(svc, "tenant-a")
    svc.commit()
    good = _build_chain("tenant-a", "decisions", 1)[0]
    columns = sql.SQL(", ").join(sql.Identifier(c) for c in _ENTRY_COLUMNS)
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in _ENTRY_COLUMNS)
    bad_metadata = [
        {f"key_{n}": n for n in range(33)},
        {"nested": {"a": 1}},
        {"items": [1, 2]},
        {"ratio": 1.5},
        {"Bad-Key": 1},
        {"long_text": "x" * 257},
    ]
    for offset, metadata in enumerate(bad_metadata, start=2):
        record = to_document(good)
        record.update(seq=offset, prev_hash=good.entry_hash, metadata=metadata)
        with pytest.raises(psycopg.errors.CheckViolation):
            svc.execute(
                sql.SQL("INSERT INTO btv_ledger.ledger_entries ({}) VALUES ({})").format(
                    columns, placeholders
                ),
                _entry_row(record),
            )
        svc.rollback()
        _set_tenant(svc, "tenant-a")
