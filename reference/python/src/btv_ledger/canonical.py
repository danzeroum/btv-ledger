"""Canonical JSON and hashing (STD-001 L2). Floats are rejected, never coerced."""

import hashlib
import json
import unicodedata
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from btv_ledger.models import to_document


def _normalize(value: Any, path: str) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, float):
        raise TypeError(f"float is not allowed in canonical JSON (at {path})")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"object keys must be strings (at {path})")
            name = unicodedata.normalize("NFC", key)
            if name in out:
                raise ValueError(f"duplicate key after NFC normalization (at {path})")
            out[name] = _normalize(item, f"{path}.{name}")
        return out
    if isinstance(value, list | tuple):
        return [_normalize(item, f"{path}[{i}]") for i, item in enumerate(value)]
    raise TypeError(f"unsupported type {type(value).__name__} in canonical JSON (at {path})")


def canonical_json(value: Any) -> bytes:
    """Serialize with sorted keys, NFC strings, compact separators and UTF-8."""
    normalized = _normalize(value, "$")
    raw = json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return raw.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_entry_hash(entry: Mapping[str, Any] | BaseModel) -> str:
    """Hash every field of an entry except `entry_hash`, including `prev_hash`."""
    document = to_document(entry) if isinstance(entry, BaseModel) else dict(entry)
    document.pop("entry_hash", None)
    return sha256_hex(canonical_json(document))
