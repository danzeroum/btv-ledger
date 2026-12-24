"""Hash chain, checkpoints and offline verification (STD-001 L2 and L6)."""

import hmac
import re
from collections.abc import Sequence
from datetime import UTC, datetime

from btv_ledger.canonical import canonical_json, compute_entry_hash, sha256_hex
from btv_ledger.models import (
    GENESIS_PREV_HASH,
    EntryDraft,
    LedgerCheckpoint,
    LedgerEntry,
    VerificationReport,
    VerificationStatus,
    to_document,
)
from btv_ledger.protocols import CheckpointSigner

__all__ = [
    "GENESIS_PREV_HASH",
    "HmacSha256Signer",
    "build_checkpoint",
    "build_entry",
    "checkpoint_message",
    "verify_chain",
]

_KEY_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
_SIGNATURE_FIELDS = ("signature", "signature_algorithm", "key_id")
_MIN_KEY_BYTES = 16


def build_entry(draft: EntryDraft, *, seq: int, prev_hash: str) -> LedgerEntry:
    """Seal a draft into a stored entry. Genesis rules are enforced by the model."""
    body = to_document(draft)
    body.update(seq=seq, prev_hash=prev_hash, hash_algorithm="sha256")
    body["entry_hash"] = sha256_hex(canonical_json(body))
    return LedgerEntry.model_validate(body)


def checkpoint_message(checkpoint: LedgerCheckpoint) -> bytes:
    """The bytes that are signed: every checkpoint field except the signature trio."""
    body = {k: v for k, v in to_document(checkpoint).items() if k not in _SIGNATURE_FIELDS}
    return canonical_json(body)


class HmacSha256Signer:
    """Reference `CheckpointSigner` built on the standard library only."""

    algorithm = "hmac-sha256"

    def __init__(self, key: bytes, key_id: str) -> None:
        if len(key) < _MIN_KEY_BYTES:
            raise ValueError(f"key must have at least {_MIN_KEY_BYTES} bytes")
        if not _KEY_ID_RE.fullmatch(key_id):
            raise ValueError("key_id must be an opaque identifier")
        self._key = key
        self.key_id = key_id

    def sign(self, message: bytes) -> str:
        return hmac.new(self._key, message, "sha256").hexdigest()

    def verify(self, message: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(message).encode(), signature.encode())


def build_checkpoint(
    entries: Sequence[LedgerEntry],
    *,
    anchored_at: str,
    signer: CheckpointSigner | None = None,
) -> LedgerCheckpoint:
    """Build a checkpoint for a complete stream (seq 1 to the head)."""
    if not entries:
        raise ValueError("cannot checkpoint an empty stream")
    head = entries[-1]
    if len(entries) != head.seq:
        raise ValueError("entries must be the complete stream starting at seq 1")
    body: dict[str, object] = {
        "schema_version": 1,
        "tenant_id": head.tenant_id,
        "stream_id": head.stream_id,
        "last_seq": head.seq,
        "head_hash": head.entry_hash,
        "entry_count": len(entries),
        "anchored_at": anchored_at,
        "hash_algorithm": "sha256",
    }
    if signer is not None:
        body["signature"] = signer.sign(canonical_json(body))
        body["signature_algorithm"] = signer.algorithm
        body["key_id"] = signer.key_id
    return LedgerCheckpoint.model_validate(body)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _report(
    status: VerificationStatus,
    entries: Sequence[LedgerEntry],
    checked: int,
    failed_at: int | None,
    verified: bool,
    at: str,
) -> VerificationReport:
    seen = entries[:checked]
    return VerificationReport(
        schema_version=1,
        status=status,
        checked_count=checked,
        first_seq=seen[0].seq if seen else None,
        last_seq=seen[-1].seq if seen else None,
        head_hash=seen[-1].entry_hash if seen else None,
        failed_at_seq=failed_at,
        checkpoint_verified=verified,
        verified_at=at,
    )


def _first_chain_failure(entries: Sequence[LedgerEntry]) -> tuple[int, VerificationStatus] | None:
    seen: set[int] = set()
    previous: LedgerEntry | None = None
    for index, entry in enumerate(entries):
        expected_seq = 1 if previous is None else previous.seq + 1
        expected_prev = GENESIS_PREV_HASH if previous is None else previous.entry_hash
        if entry.seq in seen:
            return index, VerificationStatus.DUPLICATE_SEQ
        if entry.seq != expected_seq:
            return index, VerificationStatus.SEQUENCE_GAP
        if entry.prev_hash != expected_prev:
            return index, VerificationStatus.BROKEN_LINK
        if entry.entry_hash != compute_entry_hash(entry):
            return index, VerificationStatus.HASH_MISMATCH
        seen.add(entry.seq)
        previous = entry
    return None


def _signature_ok(checkpoint: LedgerCheckpoint, signer: CheckpointSigner | None) -> bool:
    if checkpoint.signature is None:
        return signer is None
    if signer is None:
        raise ValueError("a signer is required to verify a signed checkpoint")
    return (
        checkpoint.signature_algorithm == signer.algorithm
        and checkpoint.key_id == signer.key_id
        and signer.verify(checkpoint_message(checkpoint), checkpoint.signature)
    )


def _checkpoint_ok(
    entries: Sequence[LedgerEntry], checkpoint: LedgerCheckpoint, signer: CheckpointSigner | None
) -> bool:
    if not entries:
        return False
    head = entries[0]
    if (checkpoint.tenant_id, checkpoint.stream_id) != (head.tenant_id, head.stream_id):
        return False
    if checkpoint.last_seq > len(entries) or checkpoint.entry_count != checkpoint.last_seq:
        return False
    if entries[checkpoint.last_seq - 1].entry_hash != checkpoint.head_hash:
        return False
    return _signature_ok(checkpoint, signer)


def verify_chain(
    entries: Sequence[LedgerEntry],
    *,
    checkpoint: LedgerCheckpoint | None = None,
    signer: CheckpointSigner | None = None,
    verified_at: str | None = None,
) -> VerificationReport:
    """Verify a stream offline. Check order follows L6: chain checks, then checkpoint."""
    at = verified_at or _now()
    if len({(e.tenant_id, e.stream_id) for e in entries}) > 1:
        raise ValueError("entries must belong to a single stream")

    def done(status: VerificationStatus, checked: int, failed_at: int | None, ok: bool = False):
        return _report(status, entries, checked, failed_at, ok, at)

    if not entries and checkpoint is None:
        return done(VerificationStatus.EMPTY, 0, None)
    failure = _first_chain_failure(entries)
    if failure is not None:
        index, status = failure
        return done(status, index + 1, entries[index].seq)
    if checkpoint is None:
        return done(VerificationStatus.VALID, len(entries), None)
    if _checkpoint_ok(entries, checkpoint, signer):
        return done(VerificationStatus.VALID, len(entries), None, True)
    return done(VerificationStatus.CHECKPOINT_MISMATCH, len(entries), checkpoint.last_seq)
