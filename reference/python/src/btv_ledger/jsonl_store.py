"""Local JSONL ledger store, standard library only (STD-001 L3). POSIX only.

Entries live in one file and checkpoints in a sibling file named `<name>.checkpoints`.
Appends take an exclusive `flock`, then `fsync`. Each append re-reads the file, which is
simple and correct for a reference store and linear in the file size.
"""

import fcntl
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from btv_ledger.canonical import canonical_json
from btv_ledger.chain import GENESIS_PREV_HASH, build_entry
from btv_ledger.models import EntryDraft, LedgerCheckpoint, LedgerEntry, to_document
from btv_ledger.redaction import assert_zero_pii

FILE_MODE = 0o600
DIRECTORY_MODE = 0o700


class CorruptLedgerError(RuntimeError):
    """The file is not a well-formed ledger. Appends fail closed."""


class InsecurePermissionsError(PermissionError):
    """An existing ledger file is readable or writable by other users."""


def _reject_float(text: str) -> None:
    raise ValueError(f"float is not allowed in a ledger file: {text}")


def _fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


@contextmanager
def _locked(path: Path) -> Iterator[int]:
    existed = path.exists()
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, FILE_MODE)
    try:
        if os.fstat(fd).st_mode & 0o077:
            raise InsecurePermissionsError(f"{path.name} must not be accessible by other users")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
        os.fsync(fd)
        if not existed:
            _fsync_directory(path.parent)
    finally:
        os.close(fd)


def _read_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise CorruptLedgerError(f"{path.name} ends with an incomplete line")
    records = []
    for number, line in enumerate(data.splitlines(), start=1):
        try:
            record = json.loads(line, parse_float=_reject_float, parse_constant=_reject_float)
        except ValueError as exc:
            raise CorruptLedgerError(f"{path.name} line {number} is not valid JSON") from exc
        records.append(record)
    return records


class JsonlLedgerStore:
    """A `LedgerStore` for single-host use. The ledger assigns `seq` under the file lock."""

    def __init__(self, path: str | os.PathLike[str], *, scan_pii: bool = True) -> None:
        self._path = Path(path)
        self._checkpoints_path = self._path.with_name(self._path.name + ".checkpoints")
        self._scan_pii = scan_pii
        parent = self._path.parent
        if not parent.exists():
            parent.mkdir(mode=DIRECTORY_MODE, parents=True)
            os.chmod(parent, DIRECTORY_MODE)

    def _entries(self, tenant_id: str, stream_id: str) -> list[LedgerEntry]:
        records = _read_records(self._path)
        entries = [LedgerEntry.model_validate(record) for record in records]
        return [e for e in entries if (e.tenant_id, e.stream_id) == (tenant_id, stream_id)]

    def append(self, draft: EntryDraft) -> LedgerEntry:
        if self._scan_pii:
            assert_zero_pii(draft)
        with _locked(self._path) as fd:
            entries = self._entries(draft.tenant_id, draft.stream_id)
            if draft.idempotency_key is not None:
                for existing in entries:
                    if existing.idempotency_key == draft.idempotency_key:
                        return existing
            head = entries[-1] if entries else None
            entry = build_entry(
                draft,
                seq=head.seq + 1 if head else 1,
                prev_hash=head.entry_hash if head else GENESIS_PREV_HASH,
            )
            _write_all(fd, canonical_json(to_document(entry)) + b"\n")
        return entry

    def read_stream(self, tenant_id: str, stream_id: str) -> list[LedgerEntry]:
        return self._entries(tenant_id, stream_id)

    def save_checkpoint(self, checkpoint: LedgerCheckpoint) -> None:
        with _locked(self._checkpoints_path) as fd:
            _write_all(fd, canonical_json(to_document(checkpoint)) + b"\n")

    def read_checkpoints(self, tenant_id: str, stream_id: str) -> list[LedgerCheckpoint]:
        records = _read_records(self._checkpoints_path)
        found = [LedgerCheckpoint.model_validate(record) for record in records]
        return [c for c in found if (c.tenant_id, c.stream_id) == (tenant_id, stream_id)]
