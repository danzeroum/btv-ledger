import pytest

from btv_ledger import EntryDraft, LedgerEntry, build_entry
from btv_ledger.models import GENESIS_PREV_HASH

BASE = {
    "tenant_id": "tenant-a",
    "stream_id": "decisions-main",
    "occurred_at": "2026-01-15T12:00:00Z",
    "source_pillar": "host",
    "event_type": "decision_recorded",
    "actor_kind": "system",
    "actor_ref": "svc-validator",
    "outcome": "accepted",
    "policy_ref": "policy-v1",
    "metadata": {"attempts": 1, "fallback": False},
}


@pytest.fixture
def make_draft():
    def factory(**overrides) -> EntryDraft:
        return EntryDraft.model_validate({**BASE, **overrides})

    return factory


@pytest.fixture
def make_chain(make_draft):
    def factory(count: int) -> list[LedgerEntry]:
        entries: list[LedgerEntry] = []
        for number in range(1, count + 1):
            prev = entries[-1].entry_hash if entries else GENESIS_PREV_HASH
            draft = make_draft(metadata={"attempts": number})
            entries.append(build_entry(draft, seq=number, prev_hash=prev))
        return entries

    return factory
