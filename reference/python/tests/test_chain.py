import pytest

from btv_ledger import (
    GENESIS_PREV_HASH,
    HmacSha256Signer,
    VerificationStatus,
    build_checkpoint,
    build_entry,
    verify_chain,
)
from btv_ledger.protocols import CheckpointSigner

AT = "2026-01-15T12:30:00Z"
ANCHORED = "2026-01-15T12:20:00Z"


def _signer(key_id: str = "key-2026-01", fill: bytes = b"k") -> HmacSha256Signer:
    return HmacSha256Signer(fill * 32, key_id)


def _check(entries, **kwargs):
    return verify_chain(entries, verified_at=AT, **kwargs)


def test_genesis_rules_are_enforced(make_draft):
    draft = make_draft()
    with pytest.raises(ValueError):
        build_entry(draft, seq=1, prev_hash="a" * 64)
    with pytest.raises(ValueError):
        build_entry(draft, seq=2, prev_hash=GENESIS_PREV_HASH)
    assert build_entry(draft, seq=1, prev_hash=GENESIS_PREV_HASH).seq == 1


def test_intact_chain_is_valid(make_chain):
    report = _check(make_chain(4))
    assert report.status is VerificationStatus.VALID
    assert (report.checked_count, report.first_seq, report.last_seq) == (4, 1, 4)
    assert report.failed_at_seq is None and report.checkpoint_verified is False


def test_empty_chain(make_chain):
    report = _check([])
    assert report.status is VerificationStatus.EMPTY and report.checked_count == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("metadata", {"attempts": 99}),
        ("outcome", "rejected"),
        ("occurred_at", "2026-01-15T12:00:01Z"),
    ],
)
def test_altered_content_is_a_hash_mismatch(make_chain, field, value):
    entries = make_chain(4)
    entries[2] = entries[2].model_copy(update={field: value})
    report = _check(entries)
    assert report.status is VerificationStatus.HASH_MISMATCH
    assert report.failed_at_seq == 3


def test_altered_prev_hash_is_a_broken_link(make_chain):
    entries = make_chain(4)
    entries[1] = entries[1].model_copy(update={"prev_hash": "e" * 64})
    report = _check(entries)
    assert report.status is VerificationStatus.BROKEN_LINK
    assert report.failed_at_seq == 2


def test_sequence_gap_and_out_of_order(make_chain):
    entries = make_chain(3)
    gap = _check([entries[0], entries[2]])
    assert (gap.status, gap.failed_at_seq) == (VerificationStatus.SEQUENCE_GAP, 3)
    reordered = _check([entries[1], entries[0]])
    assert (reordered.status, reordered.failed_at_seq) == (VerificationStatus.SEQUENCE_GAP, 2)


def test_duplicate_seq(make_chain):
    first = make_chain(1)[0]
    report = _check([first, first])
    assert (report.status, report.failed_at_seq) == (VerificationStatus.DUPLICATE_SEQ, 1)


def test_streams_are_never_mixed(make_chain, make_draft):
    other = build_entry(make_draft(stream_id="other"), seq=1, prev_hash=GENESIS_PREV_HASH)
    with pytest.raises(ValueError):
        _check([make_chain(1)[0], other])


def test_tail_truncation_is_caught_by_the_checkpoint(make_chain):
    entries = make_chain(4)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED, signer=_signer())
    truncated = entries[:2]
    assert _check(truncated).status is VerificationStatus.VALID
    report = _check(truncated, checkpoint=checkpoint, signer=_signer())
    assert report.status is VerificationStatus.CHECKPOINT_MISMATCH
    assert report.failed_at_seq == 4 and report.checkpoint_verified is False


def test_truncation_to_nothing_is_caught(make_chain):
    checkpoint = build_checkpoint(make_chain(3), anchored_at=ANCHORED)
    report = _check([], checkpoint=checkpoint)
    assert (report.status, report.failed_at_seq) == (VerificationStatus.CHECKPOINT_MISMATCH, 3)


def test_rewritten_head_is_caught_by_the_checkpoint(make_chain, make_draft):
    entries = make_chain(3)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED)
    forged = build_entry(make_draft(outcome="rejected"), seq=3, prev_hash=entries[1].entry_hash)
    report = _check([*entries[:2], forged], checkpoint=checkpoint)
    assert report.status is VerificationStatus.CHECKPOINT_MISMATCH


def test_signed_checkpoint_verifies(make_chain):
    entries = make_chain(4)
    checkpoint = build_checkpoint(entries[:3], anchored_at=ANCHORED, signer=_signer())
    report = _check(entries, checkpoint=checkpoint, signer=_signer())
    assert report.status is VerificationStatus.VALID and report.checkpoint_verified is True


def test_tampered_signature_is_rejected(make_chain):
    entries = make_chain(3)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED, signer=_signer())
    forged = checkpoint.model_copy(update={"signature": "0" * 64})
    report = _check(entries, checkpoint=forged, signer=_signer())
    assert report.status is VerificationStatus.CHECKPOINT_MISMATCH


def test_wrong_key_or_key_id_is_rejected(make_chain):
    entries = make_chain(3)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED, signer=_signer())
    wrong_key = _signer(fill=b"z")
    wrong_id = _signer(key_id="key-other")
    for signer in (wrong_key, wrong_id):
        report = _check(entries, checkpoint=checkpoint, signer=signer)
        assert report.status is VerificationStatus.CHECKPOINT_MISMATCH


def test_unsigned_checkpoint_does_not_satisfy_a_signer(make_chain):
    entries = make_chain(3)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED)
    report = _check(entries, checkpoint=checkpoint, signer=_signer())
    assert report.status is VerificationStatus.CHECKPOINT_MISMATCH


def test_signed_checkpoint_without_a_signer_is_a_caller_error(make_chain):
    entries = make_chain(3)
    checkpoint = build_checkpoint(entries, anchored_at=ANCHORED, signer=_signer())
    with pytest.raises(ValueError):
        _check(entries, checkpoint=checkpoint)


def test_checkpoint_requires_a_complete_stream(make_chain):
    entries = make_chain(3)
    with pytest.raises(ValueError):
        build_checkpoint(entries[1:], anchored_at=ANCHORED)
    with pytest.raises(ValueError):
        build_checkpoint([], anchored_at=ANCHORED)


def test_hmac_signer_contract():
    signer = _signer()
    assert isinstance(signer, CheckpointSigner)
    signature = signer.sign(b"message")
    assert signer.verify(b"message", signature)
    assert not signer.verify(b"other", signature)
    with pytest.raises(ValueError):
        HmacSha256Signer(b"short", "key-1")
    with pytest.raises(ValueError):
        HmacSha256Signer(b"k" * 32, "not an id")
