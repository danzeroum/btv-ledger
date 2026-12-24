import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from btv_ledger import (
    LedgerCheckpoint,
    LedgerEntry,
    LedgerPolicy,
    VerificationReport,
    compute_entry_hash,
    to_document,
)

ROOT = Path(__file__).resolve().parents[3]
MODELS = {
    "entry": LedgerEntry,
    "checkpoint": LedgerCheckpoint,
    "verification": VerificationReport,
    "policy": LedgerPolicy,
}


def _validator(kind: str) -> Draft202012Validator:
    path = ROOT / "schemas" / f"btv.ledger.{kind}.v1.schema.json"
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def _examples(folder: str) -> list[Path]:
    files = sorted((ROOT / folder).glob("*.json"))
    assert files, f"no examples in {folder}"
    return files


@pytest.mark.parametrize("path", _examples("examples"), ids=lambda p: p.name)
def test_valid_examples_pass_schema_and_model(path):
    kind = path.name.split(".")[0]
    document = json.loads(path.read_text(encoding="utf-8"))
    assert not list(_validator(kind).iter_errors(document))
    model = MODELS[kind].model_validate(document)
    assert to_document(model) == document


@pytest.mark.parametrize("path", _examples("examples/invalid"), ids=lambda p: p.name)
def test_invalid_examples_fail_schema_and_model(path):
    kind = path.name.split(".")[0]
    document = json.loads(path.read_text(encoding="utf-8"))
    assert list(_validator(kind).iter_errors(document))
    with pytest.raises(ValidationError):
        MODELS[kind].model_validate(document)


@pytest.mark.parametrize("path", _examples("examples"), ids=lambda p: p.name)
def test_example_entries_have_correct_hashes(path):
    if not path.name.startswith("entry."):
        pytest.skip("not an entry")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert compute_entry_hash(document) == document["entry_hash"]


def test_model_is_stricter_than_schema_on_integral_floats():
    document = json.loads((ROOT / "examples" / "entry.genesis.json").read_text(encoding="utf-8"))
    document["metadata"]["attempts"] = 1.0
    assert not list(_validator("entry").iter_errors(document))
    with pytest.raises(ValidationError):
        LedgerEntry.model_validate(document)


def test_metadata_byte_ceiling_is_enforced_by_the_model():
    document = json.loads((ROOT / "examples" / "entry.genesis.json").read_text(encoding="utf-8"))
    document["metadata"] = {f"key_{i:02d}": "x" * 200 for i in range(30)}
    assert not list(_validator("entry").iter_errors(document))
    with pytest.raises(ValidationError):
        LedgerEntry.model_validate(document)


def test_invalid_calendar_date_is_rejected_by_the_model():
    document = json.loads((ROOT / "examples" / "entry.genesis.json").read_text(encoding="utf-8"))
    document["occurred_at"] = "2026-13-45T25:61:61Z"
    with pytest.raises(ValidationError):
        LedgerEntry.model_validate(document)
