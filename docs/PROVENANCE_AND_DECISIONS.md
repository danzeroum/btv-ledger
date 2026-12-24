# Provenance and decisions

> Status: record as of 2026-12-23. Facts about reference hosts are **host-reported** by the maintainer and are not independently verified in this repository. Facts marked **(this repo)** can be checked in the standard, the schemas and the examples. This document contains no client, tenant, hostname or infrastructure names.

## 1. Provenance

`btv-ledger` comes from the need for one shared, verifiable decision trail across two kinds of host. No code from either host is copied into this repository, and the package has no code dependency on any other BTV pillar **(this repo)**.

| Host profile | What it needed | What this repository took from it |
|---|---|---|
| Multi-tenant web platform (Python web framework, PostgreSQL) with a decision ledger | Per-turn validator outcome, attempts and rejections, fallback and refusal fallback, human override, logs without personal data | Closed `outcome` and `event_type` vocabularies, counters in `metadata`, `human_override_recorded`, tenant isolation by row-level security |
| Local automation studio (single user, files) | Audit by counters and codes only, owner-only files, cascade deletion of sessions without corrupting the ledger | JSONL store with mode `0600`, file lock and `fsync`; logical erasure by destroying the HMAC secret (L4) |
| Sibling pillars | A common canonical hash and shared vocabulary | The rules of S5 of `btv-sync` (no `float`, NFC, sorted keys, UTF-8) and `source_pillar` values |

## 2. Vocabulary mapping (proposed, confirmed in Stage 3)

Canonical names are English snake_case. The host adapter, not this repository, translates.

| Host term | Canonical |
|---|---|
| `ValidatorOutcome` | `outcome` |
| `fallback`, `refusal_fallback` | `outcome` codes in the stream policy |
| `human_override` | `event_type = human_override_recorded` with `outcome = overridden` |
| attempts, rejections, fallback flag | `metadata.attempts`, `metadata.rejections`, `metadata.fallback` |
| subject or session correlation | `metadata.subject_ref` (opaque) |

## 3. Closed decisions (2026-12-23)

| ID | Decision | Recorded in |
|---|---|---|
| C1 | The entry envelope is closed: exactly the fields of L1, plus `prev_hash`, `entry_hash` and `hash_algorithm` when stored | STD-001 L1, L2; `entry.v1` |
| C2 | `subject_ref` lives in `metadata.subject_ref`, not in the envelope | STD-001 L4 |
| C3 | `entry_hash` covers `prev_hash` and every other field except itself | STD-001 L2 |
| C4 | Verification checks run in the order `duplicate_seq`, `sequence_gap`, `broken_link`, `hash_mismatch`, then checkpoints | STD-001 L6 |
| C5 | `ledger_streams` has forced row-level security; the application role has `SELECT`, `INSERT` and `UPDATE` on it, and never `DELETE` or `TRUNCATE` | STD-001 L5 |
| C6 | The default failure mode is `fail_closed`, and it is mandatory for decision and human-override streams | STD-001 L7 |
| C7 | Logical erasure is done by destroying the per-tenant or per-session HMAC secret | STD-001 L4 |
| C8 | A stream policy declares its `event_type` and `outcome` vocabularies and all limits explicitly; the standard sets no defaults | STD-001 L7; `policy.v1` |
| C9 | A genesis entry (`seq` 1) has an all-zero `prev_hash`, and no other entry may | `entry.v1` |
| C10 | Schema identifiers use a reserved example domain, not a real host | `schemas/` |

## 4. Open decisions before `v0.1.0`

| ID | Item | Where it closes |
|---|---|---|
| O1 | Alignment of redaction with item O1 of `btv-guard` (convergence across pillars) | Stage 3 |
| O2 | A local JSONL store in the standard library only (`0600`, file lock, `fsync`) is part of `v0.1.0` | Stage 3 |
| O3 | `CheckpointSigner` as a `Protocol`, with an `hmac-sha256` signer from the standard library in `v0.1.0`; `ed25519` is allowed by the contract and implemented by the host, with no new runtime dependency | Stage 3 |
| O4 | Field-level mapping from each host's legacy ledger to the envelope | Stage 3 playbook |

## 5. What the schemas cannot express

JSON Schema cannot tell `1.0` from `1`, cannot measure the 4096-byte ceiling of `metadata`, cannot check that `event_type` and `outcome` belong to a stream policy, and cannot compare fields across documents (for example `entry_count` against `last_seq`). The package enforces these in Stage 3. `scripts/validate_examples.py` also recomputes `entry_hash` and the chain of the example entries, so the examples stay consistent with L2.
