"""Interfaces the host implements or injects (STD-001 section 4)."""

from typing import Protocol, runtime_checkable

from btv_ledger.models import EntryDraft, LedgerCheckpoint, LedgerEntry, VerificationReport


@runtime_checkable
class CheckpointSigner(Protocol):
    """Signs and verifies checkpoint messages. `ed25519` signers are host-provided."""

    @property
    def algorithm(self) -> str: ...

    @property
    def key_id(self) -> str: ...

    def sign(self, message: bytes) -> str: ...

    def verify(self, message: bytes, signature: str) -> bool: ...


@runtime_checkable
class LedgerStore(Protocol):
    """Append-only storage. `append` assigns `seq` and the hash link under a stream lock."""

    def append(self, draft: EntryDraft) -> LedgerEntry: ...

    def read_stream(self, tenant_id: str, stream_id: str) -> list[LedgerEntry]: ...

    def save_checkpoint(self, checkpoint: LedgerCheckpoint) -> None: ...

    def read_checkpoints(self, tenant_id: str, stream_id: str) -> list[LedgerCheckpoint]: ...


@runtime_checkable
class VerificationSink(Protocol):
    """Receives verification reports so the host can alert on a non-valid status."""

    def record(self, report: VerificationReport) -> None: ...
