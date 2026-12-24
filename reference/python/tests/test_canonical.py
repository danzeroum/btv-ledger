import math

import pytest

from btv_ledger import canonical_json, compute_entry_hash, sha256_hex


def test_key_order_does_not_change_the_hash():
    left = {"b": 1, "a": {"y": 2, "x": 3}}
    right = {"a": {"x": 3, "y": 2}, "b": 1}
    assert canonical_json(left) == canonical_json(right)


def test_output_is_compact_and_sorted():
    assert canonical_json({"b": [1, 2], "a": None}) == b'{"a":null,"b":[1,2]}'


def test_nfd_and_nfc_strings_hash_the_same():
    nfc = {"name": "caf\u00e9"}
    nfd = {"name": "cafe\u0301"}
    assert sha256_hex(canonical_json(nfc)) == sha256_hex(canonical_json(nfd))


@pytest.mark.parametrize("value", [1.5, {"a": 2.0}, [1, [0.1]], math.nan, math.inf])
def test_float_is_rejected_at_any_depth(value):
    with pytest.raises(TypeError):
        canonical_json(value)


def test_bool_and_int_do_not_collide():
    assert canonical_json({"v": True}) != canonical_json({"v": 1})
    assert canonical_json({"v": False}) != canonical_json({"v": 0})


def test_zero_none_false_and_empty_string_are_distinct():
    values = [0, None, False, ""]
    encoded = {canonical_json({"v": v}) for v in values}
    assert len(encoded) == len(values)


def test_non_string_keys_and_unknown_types_are_rejected():
    with pytest.raises(TypeError):
        canonical_json({1: "a"})
    with pytest.raises(TypeError):
        canonical_json({"a": b"bytes"})


def test_keys_that_collide_after_nfc_are_rejected():
    with pytest.raises(ValueError):
        canonical_json({"caf\u00e9": 1, "cafe\u0301": 2})


def test_entry_hash_covers_prev_hash(make_chain):
    entry = make_chain(2)[1]
    altered = {**entry.model_dump(mode="json"), "prev_hash": "f" * 64}
    assert compute_entry_hash(entry) == entry.entry_hash
    assert compute_entry_hash(altered) != entry.entry_hash
