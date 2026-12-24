# btv-ledger (Python reference)

Pure Python reference implementation of `BTV-LEDGER-STD-001`. The only runtime dependency is `pydantic>=2,<3`. Python 3.11 or newer.

## Install

```
pip install .
pip install ".[dev]"   # pytest, jsonschema, ruff
```

## Use

```python
from btv_ledger import (
    GENESIS_PREV_HASH,
    EntryDraft,
    HmacSha256Signer,
    build_checkpoint,
    build_entry,
    verify_chain,
)

draft = EntryDraft.model_validate({...})  # see examples/ in the repository
first = build_entry(draft, seq=1, prev_hash=GENESIS_PREV_HASH)
signer = HmacSha256Signer(secret_bytes, "key-2026-01")
checkpoint = build_checkpoint([first], anchored_at="2026-01-15T12:01:00Z", signer=signer)
report = verify_chain([first], checkpoint=checkpoint, signer=signer)
assert report.status == "valid"
```

For a single-host ledger on disk, `JsonlLedgerStore(path)` appends under an exclusive file lock with `fsync`, creates files with mode `0600`, and assigns `seq` itself. See `docs/agent-integration-playbook.md` in the repository.

## Modules

| Module | Purpose |
|---|---|
| `models` | Pydantic models for the four schemas |
| `canonical` | Canonical JSON and SHA-256; `float` is rejected |
| `chain` | `build_entry`, `build_checkpoint`, `verify_chain`, `HmacSha256Signer` |
| `redaction` | Zero-PII scan of identifiers and `metadata` values |
| `jsonl_store` | Local JSONL store (POSIX only) |
| `protocols` | `LedgerStore`, `CheckpointSigner`, `VerificationSink` |

## Develop

```
cd reference/python
ruff check . && ruff format --check .
pytest
```

The package has no SQL and no network access. SQL storage belongs to Stage 4.
