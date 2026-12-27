"""The account dict the sync BUILDS must carry what the seeder READS.

`tests/test_sync_seeds_account_kind.py` asserts `_seed_account_kind` and then calls
`_upsert_accounts` with a hand-built dict that already contains `cash_account_type`. Both
halves passed while the wiring between them was missing: the live sync assembled its dict
without that key, so the Enable Banking precedence step was unreachable and only the
account-name heuristic could ever fire. Every synced account came out NULL-typed.

That is the shape of test this file adds — it exercises the ASSEMBLY, from a session entry as
`get_session_accounts()` actually returns it, so the reader and the writer are checked against
each other rather than each against a fixture.
"""

from __future__ import annotations

import pytest

from app.services.sync_service import _seed_account_kind, _session_entry_to_raw

SESSION = {"access": {"valid_until": "2027-01-01T00:00:00Z"}, "session_id": "s1"}


def _entry(**raw_extra: object) -> dict:
    """A session entry shaped like `session_store` stores it: `raw` holds the EB account."""
    return {
        "uid": "eb_1",
        "iban": "NL91ABNA0417164300",
        "name": "Spaar Plus",
        "currency": "EUR",
        "raw": {
            "uid": "eb_1",
            "name": "Spaar Plus",
            "currency": "EUR",
            **raw_extra,
        },
    }


def test_assembled_dict_carries_cash_account_type_from_the_session_entry() -> None:
    raw = _session_entry_to_raw(
        _entry(cash_account_type="SVGS"),
        SESSION,
        iban="NL91ABNA0417164300",
        name="Spaar Plus",
    )
    assert raw["cash_account_type"] == "SVGS"


def test_the_assembled_dict_is_what_the_seeder_can_actually_type() -> None:
    """The regression, stated end to end: assemble, then seed, and get a real answer.

    With the key missing this returned "savings" only because the NAME happened to contain a
    hint. `CACC` on an account named "Spaar Plus" is the discriminating case: the EB code must
    win over the name, which is only possible if the assembly passed it through.
    """
    raw = _session_entry_to_raw(
        _entry(cash_account_type="CACC"),
        SESSION,
        iban="NL91ABNA0417164300",
        name="Spaar Plus",
    )
    assert _seed_account_kind(raw, raw["name"]) == "checking"


def test_details_payload_wins_for_an_opaque_account() -> None:
    """An opaque account's session entry has no useful `raw`; the details call is the source."""
    entry = {"uid": "eb_2", "currency": "EUR", "raw": {}}
    raw = _session_entry_to_raw(
        entry,
        SESSION,
        {"cash_account_type": "SVGS", "name": "Vermogensspaarrekening"},
        iban="NL02ABNA0123456789",
        name="Vermogensspaarrekening",
    )
    assert raw["cash_account_type"] == "SVGS"
    assert _seed_account_kind(raw, raw["name"]) == "savings"


def test_absent_cash_account_type_stays_none_and_falls_through_to_the_name() -> None:
    """No invention: a bank that omits the code must leave the key None, not guess a default."""
    raw = _session_entry_to_raw(_entry(), SESSION, iban="NL91ABNA0417164300", name="Betaalrekening")
    assert raw["cash_account_type"] is None
    assert _seed_account_kind(raw, raw["name"]) is None


def test_assembly_preserves_the_fields_upsert_depends_on() -> None:
    """Guard the extraction itself — the dict shape `_upsert_accounts` consumes is unchanged."""
    raw = _session_entry_to_raw(
        _entry(cash_account_type="SVGS"),
        SESSION,
        iban="NL91ABNA0417164300",
        name="Spaar Plus",
    )
    assert raw["id"] == "eb_1"
    assert raw["uid"] == "eb_1"
    assert raw["iban"] == "NL91ABNA0417164300"
    assert raw["name"] == "Spaar Plus"
    assert raw["currency"] == "EUR"
    assert raw["consent_expiry_date"] == "2027-01-01T00:00:00Z"


def test_name_falls_back_through_product_then_iban_then_uid() -> None:
    entry = {"uid": "eb_3", "currency": "EUR", "product": "Flex Sparen", "raw": {}}
    assert (
        _session_entry_to_raw(entry, SESSION, iban="NL03ABNA0123456789", name=None)["name"]
        == "Flex Sparen"
    )
    assert (
        _session_entry_to_raw({"uid": "eb_4", "raw": {}}, SESSION, iban="NL04X", name=None)["name"]
        == "NL04X"
    )
    assert (
        _session_entry_to_raw({"uid": "eb_5", "raw": {}}, SESSION, iban=None, name=None)["name"]
        == "eb_5"
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    [("SVGS", "savings"), ("CACC", "checking"), ("TRAN", "checking"), ("", None), (None, None)],
)
def test_iso20022_codes_map_as_documented(code: str | None, expected: str | None) -> None:
    extra = {} if code is None else {"cash_account_type": code}
    raw = _session_entry_to_raw(
        _entry(**extra), SESSION, iban="NL91ABNA0417164300", name="Rekening"
    )
    assert _seed_account_kind(raw, raw["name"]) == expected
