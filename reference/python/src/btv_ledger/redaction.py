"""Zero-PII defense in depth (STD-001 L4). It does not replace host validation.

Findings carry the field path and the kind only, never the matched value.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from btv_ledger.models import EntryDraft

_SAFE_SHAPES = (
    re.compile(r"[0-9a-fA-F]{32,}"),
    re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"),
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_URL_CREDENTIALS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")
_URL_SECRET_PARAM = re.compile(
    r"[?&](?:access_token|token|api_key|apikey|secret|password|signature|sig)=[^&\s]+",
    re.IGNORECASE,
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")
_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE_SEPARATED = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[ -]?)?(?:\(\d{2}\)|\d{2})[ -]\d{4,5}[ -]?\d{4}(?!\d)"
)
_PHONE_INTERNATIONAL = re.compile(r"(?<!\d)\+\d{1,3}[ -]?\d{8,12}(?!\d)")
_CNPJ_WEIGHTS = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_SCANNED_FIELDS = ("tenant_id", "stream_id", "actor_ref", "policy_ref", "idempotency_key")


@dataclass(frozen=True)
class Finding:
    path: str
    kind: str


class PiiDetected(ValueError):
    """Raised when an entry carries personal data or a secret. The value is never included."""

    def __init__(self, findings: list[Finding]) -> None:
        self.findings = findings
        listing = ", ".join(f"{f.path}:{f.kind}" for f in findings)
        super().__init__(f"personal data or secret detected ({listing})")


def _cpf_valid(digits: str) -> bool:
    if len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        if (total * 10) % 11 % 10 != int(digits[size]):
            return False
    return True


def _cnpj_valid(digits: str) -> bool:
    if len(set(digits)) == 1:
        return False
    for size in (12, 13):
        weights = _CNPJ_WEIGHTS[13 - size :]
        total = sum(int(digits[i]) * weights[i] for i in range(size))
        check = 0 if total % 11 < 2 else 11 - total % 11
        if check != int(digits[size]):
            return False
    return True


def _luhn_valid(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2 == 1:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _only_digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _matches(pattern: re.Pattern[str], text: str, check) -> bool:
    return any(check(_only_digits(m.group())) for m in pattern.finditer(text))


def scan_text(text: str) -> list[str]:
    """Return the kinds of personal data or secrets found in a string."""
    if any(shape.fullmatch(text) for shape in _SAFE_SHAPES):
        return []
    kinds: list[str] = []
    if _EMAIL.search(text):
        kinds.append("email")
    if _URL_CREDENTIALS.search(text):
        kinds.append("url_credentials")
    if _URL_SECRET_PARAM.search(text) or _JWT.search(text):
        kinds.append("secret_token")
    if _matches(_CPF, text, _cpf_valid):
        kinds.append("cpf")
    if _matches(_CNPJ, text, _cnpj_valid):
        kinds.append("cnpj")
    if _matches(_CARD, text, lambda d: 13 <= len(d) <= 19 and _luhn_valid(d)):
        kinds.append("card")
    if _PHONE_SEPARATED.search(text) or _PHONE_INTERNATIONAL.search(text):
        kinds.append("phone")
    return kinds


def _strings(draft: EntryDraft) -> Iterator[tuple[str, str]]:
    for name in _SCANNED_FIELDS:
        value = getattr(draft, name)
        if isinstance(value, str):
            yield name, value
    for key, item in draft.metadata.items():
        if isinstance(item, str):
            yield f"metadata.{key}", item


def scan_entry(draft: EntryDraft) -> list[Finding]:
    """Scan the opaque identifiers and metadata values of a draft or an entry."""
    return [Finding(path, kind) for path, text in _strings(draft) for kind in scan_text(text)]


def assert_zero_pii(draft: EntryDraft) -> None:
    findings = scan_entry(draft)
    if findings:
        raise PiiDetected(findings)
