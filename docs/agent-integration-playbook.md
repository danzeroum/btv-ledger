# Agent integration playbook

How a host plugs `btv-ledger` in. The package is pure: the host supplies the clock, the secrets, the tenant context and the storage choice. Nothing here imports another BTV pillar; pillars meet only through `source_pillar` and the shared vocabulary.

## 1. Steps for any host

1. Install `reference/python` (runtime dependency: `pydantic>=2,<3`).
2. Declare one `btv.ledger.policy.v1` per stream: vocabularies, `failure_mode`, limits. The standard sets no defaults.
3. Build an `EntryDraft` for each decision or event. The host sets `occurred_at` from its own clock. The ledger assigns `seq`, `prev_hash` and `entry_hash`.
4. Call `store.append(draft)`. A repeated `idempotency_key` returns the existing entry.
5. Export a signed checkpoint on a fixed cadence to storage the writer cannot rewrite.
6. Run `verify_chain` on a schedule and alert on any status other than `valid`.

## 2. Host pattern A: multi-tenant web backend with PostgreSQL

The host implements the `LedgerStore` protocol. The migrations in `sql/` (`000_roles_template.sql`, `001_btv_ledger_core.sql`, `002_btv_ledger_rls.sql`) create the schema, the tables, the append-only triggers and the fail-closed row-level security. `tests/test_sql_rls.py` proves them against PostgreSQL 16 in CI.

```python
class PostgresLedgerStore:
    """Implements LedgerStore. One transaction per append, no fork (L3)."""

    def append(self, draft: EntryDraft) -> LedgerEntry:
        assert_zero_pii(draft)
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("SELECT set_config('app.current_tenant_id', %s, true)", (draft.tenant_id,))
            conn.execute(
                "INSERT INTO btv_ledger.ledger_streams (tenant_id, stream_id) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id, stream_id) DO NOTHING",
                (draft.tenant_id, draft.stream_id),
            )
            head = conn.execute(
                "SELECT last_seq, head_hash FROM btv_ledger.ledger_streams "
                "WHERE tenant_id = %s AND stream_id = %s FOR UPDATE",
                (draft.tenant_id, draft.stream_id),
            ).fetchone()
            if draft.idempotency_key is not None:
                existing = conn.execute(
                    "SELECT * FROM btv_ledger.ledger_entries "
                    "WHERE tenant_id = %s AND stream_id = %s AND idempotency_key = %s",
                    (draft.tenant_id, draft.stream_id, draft.idempotency_key),
                ).fetchone()
                if existing is not None:
                    return LedgerEntry.model_validate(existing)
            seq = head.last_seq + 1
            prev = head.head_hash if head.last_seq else GENESIS_PREV_HASH
            entry = build_entry(draft, seq=seq, prev_hash=prev)
            # INSERT the entry, then UPDATE ledger_streams with the new head, in this transaction
            return entry
```

Events from the other pillars are mapped by the host adapter, not by importing them:

```python
def guard_event_to_draft(event_name: str, tenant: str, stream: str, now: str) -> EntryDraft:
    return EntryDraft.model_validate(
        {
            "tenant_id": tenant,
            "stream_id": stream,
            "occurred_at": now,
            "source_pillar": "btv-guard",
            "event_type": event_name,
            "actor_kind": "system",
            "actor_ref": "svc-guard",
            "outcome": "human_review",
            "policy_ref": "policy-v1",
            "metadata": {},
        }
    )
```

The same shape serves `source_pillar` values `btv-qr` and `btv-sync`. No text, prompt or message ever enters an entry. Decision streams use `failure_mode = fail_closed`: if `append` raises, abort the operation that produced the decision.

## 3. Host pattern B: local application with a JSONL file

```python
store = JsonlLedgerStore("/var/lib/app/ledger/decisions.jsonl")  # file 0600, new directory 0700
entry = store.append(draft)

signer = HmacSha256Signer(secret_bytes, "key-2026-01")
entries = store.read_stream("tenant-a", "decisions-main")
checkpoint = build_checkpoint(entries, anchored_at=now, signer=signer)
store.save_checkpoint(checkpoint)  # then copy it to storage the writer cannot rewrite
```

Deleting an operational session keeps the chain intact:

1. The ledger holds only an opaque `metadata.subject_ref` and an HMAC `payload_hash`, never the session content.
2. The host deletes the session data from its own tables.
3. The host destroys the per-session HMAC secret. The stored hashes can no longer be linked to anything, and `verify_chain` still returns `valid` because it hashes the stored values.

The store is for one process family on one host. It takes an exclusive lock on every append and refuses a file that other users can access.

## 4. Mapping a legacy decision ledger

| Legacy host field | Ledger field |
|---|---|
| decision timestamp | `occurred_at` (UTC, host clock) |
| validator outcome | `outcome` |
| attempts, rejections, fallback flag | `metadata.attempts`, `metadata.rejections`, `metadata.fallback` |
| refusal fallback | `outcome = refusal_fallback` |
| human override | `event_type = human_override_recorded`, `outcome = overridden`, `actor_kind = human` |
| operator identity | `actor_ref` (opaque id, never a name) |
| request id | `idempotency_key` |
| session or subject | `metadata.subject_ref` |
| rule version | `policy_ref` |
| payload digest | `payload_hash` with `hmac-sha256` |
| error | `metadata.error_type` (type name only, never the message) |

## 5. What the host must not do

- Put personal data, prompts, messages or free text in an entry.
- Update or delete ledger rows, or grant `UPDATE`, `DELETE` or `TRUNCATE` to the application role.
- Use `degraded_alert` for a stream that carries decisions or overrides.
- Keep a checkpoint only where the ledger writer can overwrite it.
- Claim legal or regulatory certification from this ledger.
