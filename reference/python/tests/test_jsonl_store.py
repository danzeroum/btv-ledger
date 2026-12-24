import multiprocessing
import os
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from btv_ledger import (
    CorruptLedgerError,
    HmacSha256Signer,
    InsecurePermissionsError,
    JsonlLedgerStore,
    LedgerStore,
    PiiDetected,
    VerificationStatus,
    build_checkpoint,
    verify_chain,
)
from btv_ledger.models import EntryDraft

TENANT = "tenant-a"
STREAM = "decisions-main"


def _draft(number: int, **extra) -> EntryDraft:
    return EntryDraft.model_validate(
        {
            "tenant_id": TENANT,
            "stream_id": STREAM,
            "occurred_at": "2026-01-15T12:00:00Z",
            "source_pillar": "host",
            "event_type": "decision_recorded",
            "actor_kind": "system",
            "actor_ref": "svc-validator",
            "outcome": "accepted",
            "policy_ref": "policy-v1",
            "metadata": {"attempts": number},
            **extra,
        }
    )


def _mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def _append_many(path: str, start: int, count: int) -> None:
    store = JsonlLedgerStore(path)
    for number in range(start, start + count):
        store.append(_draft(number))


def test_store_satisfies_the_protocol(tmp_path):
    assert isinstance(JsonlLedgerStore(tmp_path / "ledger.jsonl"), LedgerStore)


def test_new_file_is_0600_and_new_directory_is_0700(tmp_path):
    path = tmp_path / "fresh" / "ledger.jsonl"
    JsonlLedgerStore(path).append(_draft(1))
    assert _mode(path) == 0o600
    assert _mode(path.parent) == 0o700


def test_existing_directory_permissions_are_left_alone(tmp_path):
    directory = tmp_path / "shared"
    directory.mkdir()
    os.chmod(directory, 0o755)
    JsonlLedgerStore(directory / "ledger.jsonl").append(_draft(1))
    assert _mode(directory) == 0o755


def test_existing_file_open_to_others_is_refused(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b"")
    os.chmod(path, 0o644)
    with pytest.raises(InsecurePermissionsError):
        JsonlLedgerStore(path).append(_draft(1))


def test_persistence_reload_and_verification(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    for number in range(1, 6):
        store.append(_draft(number))
    reloaded = JsonlLedgerStore(path).read_stream(TENANT, STREAM)
    assert [e.seq for e in reloaded] == [1, 2, 3, 4, 5]
    assert verify_chain(reloaded).status is VerificationStatus.VALID


def test_streams_are_independent(tmp_path):
    store = JsonlLedgerStore(tmp_path / "ledger.jsonl")
    store.append(_draft(1))
    other = store.append(_draft(1, stream_id="other"))
    assert other.seq == 1
    assert len(store.read_stream(TENANT, STREAM)) == 1


def test_idempotency_key_returns_the_existing_entry(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    first = store.append(_draft(1, idempotency_key="req-0001"))
    retry = store.append(_draft(1, idempotency_key="req-0001"))
    nxt = store.append(_draft(2))
    assert retry == first
    assert nxt.seq == 2
    assert len(path.read_bytes().splitlines()) == 2


def test_personal_data_is_refused_before_anything_is_written(tmp_path):
    path = tmp_path / "ledger.jsonl"
    with pytest.raises(PiiDetected):
        JsonlLedgerStore(path).append(_draft(1, metadata={"contact": "person@example.test"}))
    assert not path.exists()


def test_torn_tail_fails_closed(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    store.append(_draft(1))
    with open(path, "ab") as handle:
        handle.write(b'{"partial":')
    with pytest.raises(CorruptLedgerError):
        store.append(_draft(2))


def test_floats_in_the_file_are_refused(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    store.append(_draft(1))
    path.write_bytes(path.read_bytes().replace(b'"attempts":1', b'"attempts":1.5'))
    with pytest.raises(CorruptLedgerError):
        store.read_stream(TENANT, STREAM)


def test_tampering_on_disk_is_detected(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    for number in range(1, 4):
        store.append(_draft(number))
    path.write_bytes(path.read_bytes().replace(b'"outcome":"accepted"', b'"outcome":"rejected"', 1))
    report = verify_chain(store.read_stream(TENANT, STREAM))
    assert report.status is VerificationStatus.HASH_MISMATCH and report.failed_at_seq == 1


def test_checkpoints_persist_and_catch_truncation(tmp_path):
    path = tmp_path / "ledger.jsonl"
    store = JsonlLedgerStore(path)
    for number in range(1, 5):
        store.append(_draft(number))
    signer = HmacSha256Signer(b"k" * 32, "key-2026-01")
    entries = store.read_stream(TENANT, STREAM)
    checkpoint = build_checkpoint(entries, anchored_at="2026-01-15T12:20:00Z", signer=signer)
    store.save_checkpoint(checkpoint)
    assert _mode(tmp_path / "ledger.jsonl.checkpoints") == 0o600
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b"".join(lines[:2]))
    (saved,) = store.read_checkpoints(TENANT, STREAM)
    report = verify_chain(store.read_stream(TENANT, STREAM), checkpoint=saved, signer=signer)
    assert report.status is VerificationStatus.CHECKPOINT_MISMATCH


def test_concurrent_threads_never_fork_the_chain(tmp_path):
    path = str(tmp_path / "ledger.jsonl")
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_append_many, path, 100 * i, 10) for i in range(4)]
        for future in futures:
            future.result()
    entries = JsonlLedgerStore(path).read_stream(TENANT, STREAM)
    assert [e.seq for e in entries] == list(range(1, 41))
    assert verify_chain(entries).status is VerificationStatus.VALID


@pytest.mark.skipif("fork" not in multiprocessing.get_all_start_methods(), reason="needs fork")
def test_concurrent_processes_never_fork_the_chain(tmp_path):
    path = str(tmp_path / "ledger.jsonl")
    context = multiprocessing.get_context("fork")
    workers = [context.Process(target=_append_many, args=(path, 100 * i, 8)) for i in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)
        assert worker.exitcode == 0
    entries = JsonlLedgerStore(path).read_stream(TENANT, STREAM)
    assert [e.seq for e in entries] == list(range(1, 33))
    assert verify_chain(entries).status is VerificationStatus.VALID
