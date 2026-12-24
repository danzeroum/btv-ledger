"""btv-ledger: append-only, hash-chained, zero-PII ledger (BTV-LEDGER-STD-001)."""

from btv_ledger.canonical import canonical_json, compute_entry_hash, sha256_hex
from btv_ledger.chain import (
    GENESIS_PREV_HASH,
    HmacSha256Signer,
    build_checkpoint,
    build_entry,
    checkpoint_message,
    verify_chain,
)
from btv_ledger.jsonl_store import CorruptLedgerError, InsecurePermissionsError, JsonlLedgerStore
from btv_ledger.models import (
    ActorKind,
    EntryDraft,
    FailureMode,
    LedgerCheckpoint,
    LedgerEntry,
    LedgerPolicy,
    PayloadHashAlgorithm,
    SignatureAlgorithm,
    SourcePillar,
    VerificationReport,
    VerificationStatus,
    to_document,
)
from btv_ledger.protocols import CheckpointSigner, LedgerStore, VerificationSink
from btv_ledger.redaction import Finding, PiiDetected, assert_zero_pii, scan_entry, scan_text

__version__ = "0.1.0.dev0"

__all__ = [
    "GENESIS_PREV_HASH",
    "ActorKind",
    "CheckpointSigner",
    "CorruptLedgerError",
    "EntryDraft",
    "FailureMode",
    "Finding",
    "HmacSha256Signer",
    "InsecurePermissionsError",
    "JsonlLedgerStore",
    "LedgerCheckpoint",
    "LedgerEntry",
    "LedgerPolicy",
    "LedgerStore",
    "PayloadHashAlgorithm",
    "PiiDetected",
    "SignatureAlgorithm",
    "SourcePillar",
    "VerificationReport",
    "VerificationSink",
    "VerificationStatus",
    "assert_zero_pii",
    "build_checkpoint",
    "build_entry",
    "canonical_json",
    "checkpoint_message",
    "compute_entry_hash",
    "scan_entry",
    "scan_text",
    "sha256_hex",
    "to_document",
    "verify_chain",
]
