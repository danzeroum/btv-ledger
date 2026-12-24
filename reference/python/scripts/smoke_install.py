"""Smoke test for an installed package: import, build, verify and sign with runtime deps only."""

from btv_ledger import (
    GENESIS_PREV_HASH,
    EntryDraft,
    HmacSha256Signer,
    VerificationStatus,
    build_checkpoint,
    build_entry,
    verify_chain,
)

draft = EntryDraft.model_validate(
    {
        "tenant_id": "tenant-a",
        "stream_id": "decisions-main",
        "occurred_at": "2026-01-15T12:00:00Z",
        "source_pillar": "host",
        "event_type": "decision_recorded",
        "actor_kind": "system",
        "actor_ref": "svc-validator",
        "outcome": "accepted",
        "policy_ref": "policy-v1",
        "metadata": {"attempts": 1},
    }
)
first = build_entry(draft, seq=1, prev_hash=GENESIS_PREV_HASH)
second = build_entry(draft, seq=2, prev_hash=first.entry_hash)
signer = HmacSha256Signer(b"s" * 32, "key-smoke")
checkpoint = build_checkpoint([first, second], anchored_at="2026-01-15T12:01:00Z", signer=signer)
report = verify_chain([first, second], checkpoint=checkpoint, signer=signer)
assert report.status is VerificationStatus.VALID and report.checkpoint_verified
print("smoke ok")
