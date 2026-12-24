# btv-ledger

> Standard: `BTV-LEDGER-STD-001` (draft) | Status: pre-extraction, Stage 4 of 4 (Python reference + PostgreSQL 16 store) | License: Apache-2.0

`btv-ledger` is the append-only, tamper-evident black box of an AI system. Every decision and governance event is written once, linked to the previous one by a hash, and can be checked later, offline, without trusting the system that wrote it.

It is one pillar of Build to Value (BTV). It composes with the other pillars by contract, never by importing them.

## What it does

- **Defines** a closed, idempotent envelope for decision and audit entries (L1).
- **Chains** entries per `(tenant_id, stream_id)` with a canonical SHA-256 hash and no floating-point numbers (L2).
- **Prevents forks** under concurrent writes (L3).
- **Keeps personal data out** by construction and allows logical erasure by destroying a per-tenant secret (L4).
- **Enforces append-only** at the database layer with row-level security, grants and triggers (L5).
- **Verifies offline** and detects truncation with checkpoints (L6).
- **Declares a failure policy** per stream, so a decision is never lost silently (L7).

## What `btv-ledger` is NOT

- It is not a blockchain. There is no consensus, no network and no token.
- It does not store prompts, messages, model outputs or personal data.
- It does not do search, analytics or business intelligence.
- It does not replace operational log retention.
- It does not certify legal, notarial, LGPD, ISO 42001 or EU AI Act compliance. It delivers technical integrity that can be verified offline.

## Interoperability

Interoperability is by contract and vocabulary only (`source_pillar`). No pillar imports another.

| Counterpart | Contract surface |
|---|---|
| `btv-qr` | `source_pillar = btv-qr`; opaque references; the same `tenant_id` |
| `btv-sync` | `source_pillar = btv-sync`; the same canonical-hash rules (no `float`, NFC, sorted keys) |
| `btv-guard` | `source_pillar = btv-guard`; audit event names are carried in `event_type`; no text is ever carried |
| Multi-tenant host (PostgreSQL) | Row-level security with `app.current_tenant_id`; role `btv_ledger_app`; migrations in `sql/` |
| Single-tenant host (local file) | JSONL store with mode `0600`, file lock and `fsync` |

## Layout

| Path | Purpose | Stage |
|---|---|---|
| `spec/BTV-LEDGER-STD-001.md` | Normative standard (L1-L7) | 1 |
| `spec/HOST-OPERATIONS-CHECKLIST.md` | One-page host checklist | 1 |
| `schemas/` | Four JSON Schemas (Draft 2020-12): entry, checkpoint, verification, policy | 2 |
| `examples/` | Synthetic valid documents; `examples/invalid/` holds documents that must be rejected | 2 |
| `scripts/validate_examples.py` | Checks the schemas, the examples, and the hash chain of the example entries | 2 |
| `docs/PROVENANCE_AND_DECISIONS.md` | Origin, vocabulary mapping, closed and open decisions | 2, 3, 4 |
| `docs/agent-integration-playbook.md` | How a host plugs the ledger in | 3 |
| `reference/python/` | Pure Python package, JSONL store and tests | 3 |
| `.github/workflows/ci.yml` | Schema validation, anti-leak scan, lint and tests, install smoke test, PostgreSQL 16 RLS tests | 2, 3, 4 |
| `sql/` | PostgreSQL 16 migrations: roles template, core tables and triggers, fail-closed row-level security | 4 |

## Status

Stage 4 of 4: the Python reference package, the local JSONL store and the PostgreSQL 16 store (schema, append-only triggers, fail-closed row-level security, fork-free concurrency) are in place, with real tests against PostgreSQL 16. No tag yet.
