"""Tests for the name-fallback minimum length in the transfer matcher (item 4.1)."""
from __future__ import annotations

from app.services.transfer_matcher import (
    _normalize_iban,
    _normalize_name,
    _resolve_target_accounts_from_text,
)


def test_name_fallback_requires_min_8_chars() -> None:
    # "Spaar" (5) must NOT match, "Spaarpot ING" (12) must.
    account_ibans = {
        "acc_short": _normalize_iban("NL11ABNA0123456789") or "",
        "acc_long": _normalize_iban("NL22ABNA0123456789") or "",
    }
    account_names = {
        "acc_short": _normalize_name("Spaar"),
        "acc_long": _normalize_name("Spaarpot ING"),
    }

    resolved = _resolve_target_accounts_from_text(
        counterparty_name=None,
        description="Overboeking Spaarpot ING via tikkie",
        account_ibans=account_ibans,
        account_names=account_names,
    )
    assert resolved == {"acc_long"}, (
        "Alleen accountnamen >= 8 karakters mogen via tekst-substring matchen."
    )


def test_name_fallback_long_name_still_matches() -> None:
    account_ibans = {"acc_x": "NL00ABNA0000000000"}
    account_names = {"acc_x": _normalize_name("Vakantiepotje")}  # 13 chars

    resolved = _resolve_target_accounts_from_text(
        counterparty_name="Vakantiepotje",
        description=None,
        account_ibans=account_ibans,
        account_names=account_names,
    )
    assert resolved == {"acc_x"}


def test_name_fallback_ambiguous_text_resolves_to_multiple() -> None:
    # Item 4.1 — when several own-account names appear in the free text, the
    # resolver must return ALL of them; the matcher then does not use the result
    # (the "exactly one" requirement), so an ambiguous text never produces a
    # wrong link.
    account_ibans = {
        "acc_a": "NL00ABNA0000000000",
        "acc_b": "NL00ABNA1111111111",
    }
    account_names = {
        "acc_a": _normalize_name("Spaarpotje Noord"),
        "acc_b": _normalize_name("Spaarpotje Zuid"),
    }

    resolved = _resolve_target_accounts_from_text(
        counterparty_name=None,
        description="Overboeking Spaarpotje Noord en Spaarpotje Zuid samengevoegd",
        account_ibans=account_ibans,
        account_names=account_names,
    )
    assert resolved == {"acc_a", "acc_b"}
    assert len(resolved) > 1  # the matcher rejects this (no unique candidate)
