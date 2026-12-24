# Provenance and decisions

> Status: record as of 2026-12-23. Facts about reference hosts are **host-reported** by the maintainer and are not independently verified in this repository. Facts marked **(this repo)** can be checked in the standard, the schemas, the package and the tests. This document contains no client, tenant, hostname or infrastructure names.

## 1. Provenance

`btv-ledger` comes from the need for one shared, verifiable decision trail across two kinds of host. No code from either host is copied into this repository, and the package has no code dependency on any other BTV pillar **(this repo)**.

| Host profile | What it needed | What this repository took from it |
|---|---|---|
| Multi-tenant web platform (Python web framework, PostgreSQL) with a decision ledger | Per-turn validator outcome, attempts and rejections, fallback and refusal fallback, human override, logs without personal data | Closed `outcome` and `event_type` vocabularies, counters in `metadata`, `human_override_recorded`, tenant isolation by row-level security |
| Local automation studio (single user, files) | Audit by counters and codes only, owner-only files, cascade deletion of sessions without corrupting the ledger | JSONL store with mode `0600`, file lock and `fsync`; logical erasure by destroying the HMAC secret (L4) |
| Sibling pillars | A common canonical hash and shared vocabulary | The rules of S5 of `btv-sync` (no `float`, NFC, sorted keys, UTF-8) and `source_pillar` values |

## 2. Vocabulary mapping

Canonical names are English snake_case. The host adapter, not this repository, translates. The field-level mapping is in section 4 of `docs/agent-integration-playbook.md`.

| Host term | Canonical |
|---|---|
| `ValidatorOutcome` | `outcome` |
| `fallback`, `refusal_fallback` | `outcome` codes in the stream policy |
| `human_override` | `event_type = human_override_recorded` with `outcome = overridden` |
| attempts, rejections, fallback flag | `metadata.attempts`, `metadata.rejections`, `metadata.fallback` |
| subject or session correlation | `metadata.subject_ref` (opaque) |

## 3. Closed decisions

| ID | Decision | Date | Recorded in |
|---|---|---|---|
| C1 | The entry envelope is closed: the fields of L1, plus `prev_hash`, `entry_hash` and `hash_algorithm` when stored | 2026-12-23 | STD-001 L1, L2; `entry.v1` |
| C2 | `subject_ref` lives in `metadata.subject_ref`, not in the envelope | 2026-12-23 | STD-001 L4 |
| C3 | `entry_hash` covers `prev_hash` and every other field except itself | 2026-12-23 | STD-001 L2 |
| C4 | Verification checks run in the order `duplicate_seq`, `sequence_gap`, `broken_link`, `hash_mismatch`, then checkpoints | 2026-12-23 | STD-001 L6 |
| C5 | `ledger_streams` has forced row-level security; the application role has `SELECT`, `INSERT` and `UPDATE` on it, never `DELETE` or `TRUNCATE` | 2026-12-23 | STD-001 L5 |
| C6 | The default failure mode is `fail_closed`, and it is mandatory for decision and human-override streams | 2026-12-23 | STD-001 L7 |
| C7 | Logical erasure is done by destroying the per-tenant or per-session HMAC secret | 2026-12-23 | STD-001 L4 |
| C8 | A stream policy declares its vocabularies and all limits explicitly; the standard sets no defaults | 2026-12-23 | STD-001 L7; `policy.v1` |
| C9 | A genesis entry (`seq` 1) has an all-zero `prev_hash`, and no other entry may | 2026-12-23 | `entry.v1`; `models.py` |
| C10 | Schema identifiers use a reserved example domain, not a real host | 2026-12-23 | `schemas/` |
| C11 | The host submits a draft without `seq`; the ledger assigns `seq`, `prev_hash` and `entry_hash` under the stream lock, because only the writer can know the head | 2026-12-23 | STD-001 L1; `EntryDraft` |
| C12 | A checkpoint signature covers the canonical JSON of every checkpoint field except `signature`, `signature_algorithm` and `key_id` | 2026-12-23 | STD-001 L6 |
| C13 | An empty chain checked against a checkpoint is `checkpoint_mismatch`; a signed checkpoint checked without a signer is a caller error; an unsigned checkpoint cannot satisfy a signer; a checkpoint may cover a prefix of the chain | 2026-12-23 | STD-001 L6; `verify_chain` |
| C14 | The package is stricter than the schema: it rejects integral floats such as `1.0` and enforces the 4096-byte `metadata` ceiling and real calendar dates | 2026-12-23 | STD-001 L1; `test_parity.py` |
| C15 | The reference store scans identifiers and `metadata` values for personal data and secrets before writing, and this is on by default | 2026-12-23 | STD-001 L4; `redaction.py` |
| C16 | The JSONL store is POSIX only, keeps checkpoints in a sibling file, refuses an existing file that other users can access, and fails closed on an incomplete last line | 2026-12-23 | STD-001 L3; `jsonl_store.py` |

## 4. Decisions from Stage 1 closed in Stage 3

| ID | Outcome |
|---|---|
| O1 | Closed for `v0.1.0`: `redaction.py` is an independent implementation (check-digit CPF and CNPJ, Luhn cards, e-mail, separated phone numbers, URL credentials and secret tokens). It imports nothing from other pillars. Shared test vectors across pillars remain open as O5. |
| O2 | Closed: the standard-library JSONL store is part of `v0.1.0`. |
| O3 | Closed: `CheckpointSigner` is a `Protocol`; `HmacSha256Signer` is the standard-library reference; `ed25519` is allowed by the contract and implemented by the host, so the package adds no dependency. |
| O4 | Closed: the field-level mapping is section 4 of `docs/agent-integration-playbook.md`. |

## 5. Decisions from Stage 1/3 closed in Stage 4

| ID | Outcome |
|---|---|
| O6 | Closed: the SQL store does not enforce membership of `event_type` and `outcome` in a `LedgerPolicy` and does not apply `failure_mode` in `v0.1.0`. The standard keeps that responsibility on the host (L7.1, L7.6); the store enforces structure, closed vocabularies and integrity only. A future `btv_ledger.ledger_policies` table can close this after `v0.1.0`. |

## 6. Open decisions

| ID | Item | Where it closes |
|---|---|---|
| O5 | Shared redaction test vectors across `btv-guard`, `btv-sync` and `btv-ledger`, so validators do not diverge | After `v0.1.0` |
| O7 | A `btv_ledger.ledger_policies` table and store-level enforcement of policy vocabulary membership and `failure_mode` | After `v0.1.0` |

## 7. What the schemas cannot express

JSON Schema cannot tell `1.0` from `1`, cannot measure the 4096-byte ceiling of `metadata`, cannot check that `event_type` and `outcome` belong to a stream policy, and cannot compare fields across documents (for example `entry_count` against `last_seq`). The package enforces the first two and the cross-field rules of `verify_chain`; membership in a policy is O7. `scripts/validate_examples.py` also recomputes `entry_hash` and the chain of the example entries.
