import hashlib
import json
import pathlib
import sys
import unicodedata

from jsonschema import Draft202012Validator

root = pathlib.Path(".")
schemas = {}
for path in sorted((root / "schemas").glob("btv.ledger.*.v1.schema.json")):
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    if schema.get("additionalProperties") is not False:
        sys.exit(f"{path}: additionalProperties must be false")
    schemas[path.name.split(".")[2]] = schema
expected = {"entry", "checkpoint", "verification", "policy"}
if set(schemas) != expected:
    sys.exit(f"schemas found {sorted(schemas)}, expected {sorted(expected)}")

failures = 0


def normalize(value):
    if isinstance(value, float):
        raise TypeError("float is not allowed in canonical JSON")
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        return {normalize(k): normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v) for v in value]
    return value


def entry_hash(entry):
    body = {k: v for k, v in entry.items() if k != "entry_hash"}
    raw = json.dumps(normalize(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def check(folder, expect_valid):
    global failures
    files = sorted(folder.glob("*.json"))
    if not files:
        sys.exit(f"no examples in {folder}")
    for path in files:
        kind = path.name.split(".")[0]
        if kind not in schemas:
            sys.exit(f"{path}: file name must start with one of {sorted(schemas)}")
        doc = json.loads(path.read_text(encoding="utf-8"))
        errors = list(Draft202012Validator(schemas[kind]).iter_errors(doc))
        ok = (not errors) == expect_valid
        print("PASS" if ok else "FAIL", path)
        failures += 0 if ok else 1


def check_chain(folder):
    global failures
    previous = None
    for path in sorted(folder.glob("entry.*.json"), key=lambda p: json.loads(p.read_text(encoding="utf-8"))["seq"]):
        doc = json.loads(path.read_text(encoding="utf-8"))
        ok = doc["entry_hash"] == entry_hash(doc)
        if previous is not None:
            ok = ok and doc["prev_hash"] == previous
        print("PASS" if ok else "FAIL", "chain", path)
        failures += 0 if ok else 1
        previous = doc["entry_hash"]


check(root / "examples", True)
check(root / "examples" / "invalid", False)
check_chain(root / "examples")
sys.exit(1 if failures else 0)
