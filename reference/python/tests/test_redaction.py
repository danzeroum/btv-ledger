import pytest

from btv_ledger import PiiDetected, assert_zero_pii, scan_text

CPF = "529.982.247-25"
CNPJ = "11.222.333/0001-81"
CARD = "4111 1111 1111 1111"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (CPF, "cpf"),
        ("52998224725", "cpf"),
        (CNPJ, "cnpj"),
        (CARD, "card"),
        ("person@example.test", "email"),
        ("(11) 98765-4321", "phone"),
        ("+55 11 98765 4321", "phone"),
        ("http" + "s://user:pw@host.example/path", "url_credentials"),
        ("https" + "://host.example/p?to" + "ken=abc123456", "secret_token"),
    ],
)
def test_personal_data_and_secrets_are_detected(text, kind):
    assert kind in scan_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "529.982.247-24",
        "11.222.333/0001-82",
        "4111 1111 1111 1112",
        "111.111.111-11",
        "req-0002",
        "subj-0001",
        "svc-validator",
        "policy-v1",
        "2026-01-15T12:00:00Z",
        "123e4567-e89b-12d3-a456-426614174000",
        "ab" * 32,
        "1de6f62e5aba7cbd87fdc9a306a9789a187a0b80b20a1a8667c09b0166ed0ab7",
    ],
)
def test_opaque_ids_uuids_hashes_and_bad_check_digits_do_not_trigger(text):
    assert scan_text(text) == []


def test_draft_with_clean_values_passes(make_draft):
    assert_zero_pii(make_draft(metadata={"subject_ref": "subj-0001", "attempts": 2}))


@pytest.mark.parametrize(
    "overrides",
    [
        {"metadata": {"contact": "person@example.test"}},
        {"metadata": {"document": CPF}},
        {"actor_ref": "52998224725"},
        {"metadata": {"callback": "http" + "s://user:pw@host.example/"}},
    ],
)
def test_draft_with_personal_data_is_rejected_without_echoing_it(make_draft, overrides):
    with pytest.raises(PiiDetected) as excinfo:
        assert_zero_pii(make_draft(**overrides))
    message = str(excinfo.value)
    assert excinfo.value.findings
    for secret in ("person@example.test", CPF, "52998224725", "user:pw"):
        assert secret not in message
