"""Pydantic v2 models that mirror the four JSON Schemas of BTV-LEDGER-STD-001."""

import json
import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    StringConstraints,
    field_validator,
    model_validator,
)

GENESIS_PREV_HASH = "0" * 64
METADATA_MAX_KEYS = 32
METADATA_MAX_BYTES = 4096
METADATA_MAX_VALUE_LENGTH = 256

_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_TIMESTAMP = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$"

Hex64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Opaque = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Timestamp = Annotated[str, StringConstraints(pattern=_TIMESTAMP)]
Signature = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64,128}$")]
PositiveInt = Annotated[int, Field(strict=True, ge=1)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
MetadataValue = StrictBool | StrictInt | StrictStr | None


class SourcePillar(StrEnum):
    BTV_QR = "btv-qr"
    BTV_SYNC = "btv-sync"
    BTV_GUARD = "btv-guard"
    BTV_LEDGER = "btv-ledger"
    HOST = "host"


class ActorKind(StrEnum):
    SYSTEM = "system"
    HUMAN = "human"
    EXTERNAL = "external"
    UNKNOWN = "unknown"


class PayloadHashAlgorithm(StrEnum):
    SHA256 = "sha256"
    HMAC_SHA256 = "hmac-sha256"


class SignatureAlgorithm(StrEnum):
    HMAC_SHA256 = "hmac-sha256"
    ED25519 = "ed25519"


class FailureMode(StrEnum):
    FAIL_CLOSED = "fail_closed"
    DEGRADED_ALERT = "degraded_alert"


class VerificationStatus(StrEnum):
    VALID = "valid"
    BROKEN_LINK = "broken_link"
    HASH_MISMATCH = "hash_mismatch"
    SEQUENCE_GAP = "sequence_gap"
    DUPLICATE_SEQ = "duplicate_seq"
    CHECKPOINT_MISMATCH = "checkpoint_mismatch"
    EMPTY = "empty"


def _check_timestamp(value: str) -> str:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("not a valid RFC 3339 UTC timestamp") from exc
    return value


def _check_metadata(value: dict[str, Any]) -> dict[str, Any]:
    if len(value) > METADATA_MAX_KEYS:
        raise ValueError(f"metadata has more than {METADATA_MAX_KEYS} keys")
    for key, item in value.items():
        if not _CODE_RE.fullmatch(key):
            raise ValueError("metadata keys must be snake_case codes")
        if isinstance(item, str) and len(item) > METADATA_MAX_VALUE_LENGTH:
            raise ValueError("metadata string value is too long")
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if len(raw.encode("utf-8")) > METADATA_MAX_BYTES:
        raise ValueError(f"metadata exceeds {METADATA_MAX_BYTES} bytes")
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntryDraft(_Model):
    """A submitted entry. The ledger assigns `seq`, `prev_hash` and `entry_hash`."""

    schema_version: Literal[1] = 1
    tenant_id: Opaque
    stream_id: Opaque
    occurred_at: Timestamp
    source_pillar: SourcePillar
    event_type: Code
    actor_kind: ActorKind
    actor_ref: Opaque
    outcome: Code
    policy_ref: Opaque
    metadata: dict[str, MetadataValue]
    idempotency_key: Opaque | None = None
    payload_hash: Hex64 | None = None
    payload_hash_algorithm: PayloadHashAlgorithm | None = None

    @field_validator("occurred_at")
    @classmethod
    def _valid_occurred_at(cls, value: str) -> str:
        return _check_timestamp(value)

    @field_validator("metadata")
    @classmethod
    def _valid_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _check_metadata(value)

    @model_validator(mode="after")
    def _payload_hash_pair(self) -> Self:
        if (self.payload_hash is None) != (self.payload_hash_algorithm is None):
            raise ValueError("payload_hash and payload_hash_algorithm must appear together")
        return self


class LedgerEntry(EntryDraft):
    """A stored entry (btv.ledger.entry.v1)."""

    schema_version: Literal[1]
    seq: PositiveInt
    prev_hash: Hex64
    entry_hash: Hex64
    hash_algorithm: Literal["sha256"]

    @model_validator(mode="after")
    def _genesis_rule(self) -> Self:
        is_genesis_hash = self.prev_hash == GENESIS_PREV_HASH
        if self.seq == 1 and not is_genesis_hash:
            raise ValueError("seq 1 requires the genesis prev_hash")
        if self.seq != 1 and is_genesis_hash:
            raise ValueError("only seq 1 may use the genesis prev_hash")
        return self


class LedgerCheckpoint(_Model):
    """A stream head statement (btv.ledger.checkpoint.v1)."""

    schema_version: Literal[1]
    tenant_id: Opaque
    stream_id: Opaque
    last_seq: PositiveInt
    head_hash: Hex64
    entry_count: PositiveInt
    anchored_at: Timestamp
    hash_algorithm: Literal["sha256"]
    signature: Signature | None = None
    signature_algorithm: SignatureAlgorithm | None = None
    key_id: Opaque | None = None

    @field_validator("anchored_at")
    @classmethod
    def _valid_anchored_at(cls, value: str) -> str:
        return _check_timestamp(value)

    @model_validator(mode="after")
    def _signature_trio(self) -> Self:
        present = [self.signature, self.signature_algorithm, self.key_id]
        if any(item is not None for item in present) and any(item is None for item in present):
            raise ValueError("signature, signature_algorithm and key_id must appear together")
        return self


class VerificationReport(_Model):
    """The outcome of verify_chain (btv.ledger.verification.v1)."""

    schema_version: Literal[1]
    status: VerificationStatus
    checked_count: NonNegativeInt
    first_seq: PositiveInt | None
    last_seq: PositiveInt | None
    head_hash: Hex64 | None
    failed_at_seq: PositiveInt | None
    checkpoint_verified: bool
    verified_at: Timestamp

    @field_validator("verified_at")
    @classmethod
    def _valid_verified_at(cls, value: str) -> str:
        return _check_timestamp(value)

    @model_validator(mode="after")
    def _status_conditions(self) -> Self:
        if self.status is VerificationStatus.VALID:
            complete = None not in (self.first_seq, self.last_seq, self.head_hash)
            if self.checked_count < 1 or not complete or self.failed_at_seq is not None:
                raise ValueError("inconsistent report for status valid")
        elif self.status is VerificationStatus.EMPTY:
            blank = (self.first_seq, self.last_seq, self.head_hash, self.failed_at_seq)
            if self.checked_count != 0 or any(item is not None for item in blank):
                raise ValueError("inconsistent report for status empty")
            if self.checkpoint_verified:
                raise ValueError("an empty chain cannot verify a checkpoint")
        elif self.failed_at_seq is None or self.checkpoint_verified:
            raise ValueError("a failure status needs failed_at_seq and no verified checkpoint")
        return self


class LedgerPolicy(_Model):
    """A per-stream policy (btv.ledger.policy.v1). The standard sets no defaults."""

    schema_version: Literal[1]
    policy_ref: Opaque
    stream_id: Opaque
    failure_mode: FailureMode
    event_types: Annotated[list[Code], Field(min_length=1, max_length=64)]
    outcomes: Annotated[list[Code], Field(min_length=1, max_length=64)]
    checkpoint_interval_entries: PositiveInt
    checkpoint_max_age_seconds: PositiveInt
    max_metadata_bytes: Annotated[int, Field(strict=True, ge=1, le=METADATA_MAX_BYTES)]
    require_payload_hmac: StrictBool

    @field_validator("event_types", "outcomes")
    @classmethod
    def _unique_items(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("vocabulary items must be unique")
        return value


def to_document(model: BaseModel) -> dict[str, Any]:
    """Return the JSON document of a model, dropping unset optional fields."""
    raw = model.model_dump(mode="json")
    fields = type(model).model_fields
    return {k: v for k, v in raw.items() if not (v is None and not fields[k].is_required())}
