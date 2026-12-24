# BTV-LEDGER-STD-001

> Status: **Draft**, pre-extraction. Version: 0.1.0-draft. Keywords MUST, MUST NOT, SHOULD and MAY follow RFC 2119.

## 1. Purpose and scope

This standard defines an append-only, hash-chained, zero-PII ledger for decisions and governance events of AI systems. It defines the entry contract, the hash chain, concurrency, privacy, storage guarantees, offline verification and failure policy. It does not define a user interface, a search engine or a retention policy.

The contracts are published as four JSON Schemas in `schemas/`: `btv.ledger.entry.v1`, `btv.ledger.checkpoint.v1`, `btv.ledger.verification.v1` and `btv.ledger.policy.v1`. The standard and the schemas MUST stay in parity.

The ledger delivers technical integrity that anyone can verify offline. It makes no legal, notarial or regulatory claim.

## 2. Terms

- **Entry**: one record in a stream.
- **Stream**: an ordered chain of entries identified by `(tenant_id, stream_id)`.
- **Head**: the latest entry of a stream (its `seq` and `entry_hash`).
- **Checkpoint**: a signed or unsigned statement of a stream head at a point in time.
- **Host**: the application that embeds the ledger and owns authentication, secrets, storage and retention.

## 3. Normative rules

### L1. Closed and idempotent envelope

1. A submitted entry carries exactly these fields; no others are allowed. A stored entry also carries `prev_hash`, `entry_hash` and `hash_algorithm` (L2).

| Field | Rule |
|---|---|
| `schema_version` | Integer, `1` in this version |
| `tenant_id` | Opaque string |
| `stream_id` | Opaque string |
| `seq` | Integer, `>= 1` |
| `occurred_at` | RFC 3339 string in UTC |
| `source_pillar` | `btv-qr`, `btv-sync`, `btv-guard`, `btv-ledger` or `host` |
| `event_type` | Closed snake_case code from a vocabulary declared by the stream policy |
| `actor_kind` | `system`, `human`, `external` or `unknown` |
| `actor_ref` | Opaque string |
| `outcome` | Closed code from the stream policy vocabulary |
| `policy_ref` | Opaque reference to the policy or rule version applied |
| `metadata` | Shallow object; see rule 2 |
| `idempotency_key` | Optional opaque string |
| `payload_hash` | Optional hex digest of the payload kept by the host |
| `payload_hash_algorithm` | `sha256` or `hmac-sha256` |

2. `metadata` is a flat object with at most 32 keys and at most 4096 bytes in canonical form. Keys are snake_case. Values are strings, integers, booleans or null. Values are codes, counters or opaque references, never free text.
3. `payload_hash` and `payload_hash_algorithm` MUST appear together or not at all.
4. When `idempotency_key` is present, a second write with the same `(tenant_id, stream_id, idempotency_key)` MUST return the existing entry and MUST NOT create a new one.
5. Opaque strings (`tenant_id`, `stream_id`, `actor_ref`, `policy_ref`, `idempotency_key`) use only letters, digits and the characters `.`, `_`, `:`, `/` and `-`, so free text cannot be written into them.
6. The JSON Schema enforces structure, closed vocabularies and the shapes above. It cannot tell `1.0` from `1`, cannot measure bytes, and cannot check that `event_type` and `outcome` belong to the stream policy. The package MUST enforce those three points.

### L2. Canonical hash chaining

1. The chain is scoped by `(tenant_id, stream_id)`. `seq` is strictly monotonic by 1.
2. The first entry has `seq == 1` and `prev_hash` equal to 64 zero characters. No other entry may have that `prev_hash`.
3. Every stored entry also carries `prev_hash`, `entry_hash` and `hash_algorithm` (`sha256`). `entry_hash` is the SHA-256 hex digest of the canonical JSON of the entry including `prev_hash` and `hash_algorithm` and excluding `entry_hash`.
4. Canonical JSON: keys sorted recursively, strings normalized to Unicode NFC, UTF-8 encoding, compact separators with no whitespace.
5. Canonical serialization MUST reject `float` with an error. Numbers are `int`. This is the same rule as S5 of `btv-sync`.
6. The distinction between `0`, `null`, `false` and the empty string MUST be preserved.

### L3. Fork-free concurrent writes

1. Two concurrent appends to one stream MUST NOT produce two entries with the same `seq` or two successors of one head.
2. In SQL storage, the head of each stream lives in a `ledger_streams` row. The append locks that row with `SELECT ... FOR UPDATE`, or takes a `pg_advisory_xact_lock` on the stream, inside the same transaction as the insert.
3. In local file storage, the append takes an exclusive file lock, writes, then calls `fsync` before releasing the lock.
4. A uniqueness constraint on `(tenant_id, stream_id, seq)` is the last line of defense and MUST exist.

### L4. Zero-PII and privacy by construction

1. No personal data enters the ledger. Fields are closed codes, counters and opaque references.
2. Correlation with a subject or a payload uses only an opaque reference (for example `metadata.subject_ref`) or `payload_hash`.
3. `payload_hash` SHOULD use `hmac-sha256` with a secret per tenant or per session, managed by the host. A plain hash of a short payload can be recovered by guessing.
4. Destroying that secret makes the hashes unlinkable to their payloads. This is logical erasure (crypto-shredding). The chain stays verifiable because it hashes the stored value, not the payload.

### L5. Append-only and fail-closed row-level security

For PostgreSQL 16 storage:

1. `ledger_entries`, `ledger_streams` and `ledger_checkpoints` have `ENABLE` and `FORCE ROW LEVEL SECURITY`, keyed by `tenant_id`.
2. `current_tenant_id()` reads `app.current_tenant_id` through `NULLIF(btrim(current_setting('app.current_tenant_id', true)), '')`. When it is absent or empty, no row is visible or writable. The function sets `search_path = pg_catalog, btv_ledger`.
3. The application role `btv_ledger_app` is `NOLOGIN` and `NOBYPASSRLS`. It has `SELECT` and `INSERT` on `ledger_entries` and `ledger_checkpoints`, and `SELECT`, `INSERT` and `UPDATE` on `ledger_streams` to move the head. `UPDATE`, `DELETE` and `TRUNCATE` are revoked on `ledger_entries` and `ledger_checkpoints`, and `DELETE` and `TRUNCATE` are revoked on `ledger_streams`.
4. A `BEFORE UPDATE OR DELETE` trigger on `ledger_entries` and `ledger_checkpoints` raises an error for every role, including privileged ones.
5. Connections use `scram-sha-256`.

### L6. Offline verification and anti-truncation checkpoints

1. `verify_chain()` runs offline on exported entries and returns a `btv.ledger.verification.v1` document with exactly one closed `status`: `valid`, `broken_link`, `hash_mismatch`, `sequence_gap`, `duplicate_seq`, `checkpoint_mismatch` or `empty`.
2. The document carries `checked_count`, `first_seq`, `last_seq`, `head_hash`, `failed_at_seq`, `checkpoint_verified` and `verified_at`. For `valid`, `failed_at_seq` is null. For every failure status, `failed_at_seq` is the first failing `seq` (for `checkpoint_mismatch`, the `last_seq` of the checkpoint) and `checkpoint_verified` is false. For `empty`, the count is 0 and all sequence and hash fields are null. `checkpoint_verified` is true only when a checkpoint was supplied and matched.
3. Per entry, checks run in this order: `duplicate_seq`, `sequence_gap`, `broken_link`, `hash_mismatch`. Checkpoint checks run after the chain checks.
4. A checkpoint (`btv.ledger.checkpoint.v1`) carries `tenant_id`, `stream_id`, `last_seq`, `head_hash`, `entry_count`, `anchored_at` and `hash_algorithm` (`sha256`). The signature fields `signature`, `signature_algorithm` (`hmac-sha256` or `ed25519`) and `key_id` appear all together or not at all. A chain shorter than a trusted checkpoint, or with a different head at that `seq`, is `checkpoint_mismatch`.
5. Signing goes through a `CheckpointSigner` interface. The reference implementation in `v0.1.0` uses `hmac-sha256` from the standard library. `ed25519` is allowed by the contract and implemented by the host.
6. Checkpoints SHOULD be exported to storage the ledger writer cannot rewrite. Without an external checkpoint, truncation of the tail cannot be detected.

### L7. Explicit failure policy

1. Each stream declares a policy (`btv.ledger.policy.v1`) with `policy_ref`, `stream_id`, `failure_mode`, the closed vocabularies `event_types` and `outcomes`, `checkpoint_interval_entries`, `checkpoint_max_age_seconds`, `max_metadata_bytes` (at most 4096) and `require_payload_hmac`. This standard sets no default values: the host declares them explicitly.
2. `failure_mode` is `fail_closed` or `degraded_alert`.
3. With `fail_closed`, if the ledger cannot record the entry, the operation that produced it MUST abort.
4. With `degraded_alert`, the operation continues but the failure MUST produce a structured error immediately (error type only, no text). A failure MUST NOT be silent.
5. Streams that carry decisions or human overrides MUST use `fail_closed`. `degraded_alert` is allowed only for auxiliary telemetry.
6. The default is `fail_closed`.

## 4. Host interfaces

The core stays pure. The host provides: a store (SQL or local file), a clock, a `CheckpointSigner`, a secret provider for `hmac-sha256`, and the tenant context.

## 5. Non-goals

No consensus or network. No storage of prompts, messages or personal data. No search or analytics. No retention policy. No authentication. No legal, notarial or regulatory certification.

## 6. Open decisions before v0.1.0

The register of closed and open decisions is `docs/PROVENANCE_AND_DECISIONS.md` (sections 3 and 4). Open items:

1. Alignment of redaction with item O1 of `btv-guard` (O1).
2. A local JSONL store in the standard library only is part of `v0.1.0` (O2).
3. `CheckpointSigner` as a `Protocol` with an `hmac-sha256` signer in the standard library; `ed25519` implemented by the host (O3).
4. Field-level mapping from each host's legacy ledger to the envelope (O4).
