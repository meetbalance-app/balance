"""
Sync service — pure extraction and parsing helpers.

These functions are stateless and can be imported without pulling in the full
sync orchestration.  The module is separated from sync_service to keep file
sizes manageable.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from app.core.money import decimal_from_json, to_float_for_unconverted
from app.core.timezone import today_local
from app.services import card_balance

TokenStatus = Literal["ok", "warning", "expired"]

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_CITY_ALLOWED_RE = re.compile(r"[^A-Za-z0-9À-ÖØ-öø-ÿ .,'-]+")


def _is_uuid_fallback(value: str | None) -> bool:
    """True if the value is a UUID (auto-generated fallback, not a real name/IBAN)."""
    return bool(value and _UUID_RE.match(value))


def _normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def _extract_iban_from_account_payload(payload: dict | None) -> str | None:
    if not isinstance(payload, dict):
        return None

    account_id = payload.get("account_id")
    if isinstance(account_id, dict) and account_id.get("iban"):
        return _normalize_iban(account_id["iban"])

    identification = payload.get("identification")
    if isinstance(identification, dict) and identification.get("iban"):
        return _normalize_iban(identification["iban"])

    all_account_ids = payload.get("all_account_ids")
    if isinstance(all_account_ids, list):
        for item in all_account_ids:
            if not isinstance(item, dict):
                continue
            if str(item.get("scheme_name") or "").upper() == "IBAN" and item.get("identification"):
                return _normalize_iban(item["identification"])

    if isinstance(payload.get("iban"), str) and payload.get("iban"):
        return _normalize_iban(payload["iban"])
    return None


def _extract_iban_from_party_account(payload: dict | None) -> str | None:
    if not isinstance(payload, dict):
        return None

    candidates: list[str] = []

    iban = payload.get("iban")
    if isinstance(iban, str):
        candidates.append(iban)

    identification = payload.get("identification")
    if isinstance(identification, str):
        candidates.append(identification)
    elif isinstance(identification, dict):
        nested_identification = identification.get("iban") or identification.get("identification")
        if isinstance(nested_identification, str):
            candidates.append(nested_identification)

    other = payload.get("other")
    if isinstance(other, dict):
        other_identification = other.get("iban") or other.get("identification")
        if isinstance(other_identification, str):
            candidates.append(other_identification)

    for candidate in candidates:
        normalized = _normalize_iban(candidate)
        if normalized:
            return normalized

    return None


def _extract_remittance_text(remittance_raw: list | None) -> str | None:
    if not isinstance(remittance_raw, list):
        return None

    parts: list[str] = []
    for item in remittance_raw:
        if isinstance(item, str):
            cleaned = item.strip()
            if cleaned:
                parts.append(cleaned)
            continue

        if isinstance(item, dict):
            for key in ("unstructured", "reference", "text", "remittance_information"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
                    break

    if not parts:
        return None

    # Keep order but drop duplicate lines to avoid noisy descriptions.
    deduped: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if part in seen:
            continue
        seen.add(part)
        deduped.append(part)

    return " | ".join(deduped)


def _dig_str(payload: dict | None, *path: str) -> str | None:
    if not isinstance(payload, dict):
        return None

    current: object = payload
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)

    if isinstance(current, str) and current.strip():
        return current.strip()
    return None


def _normalize_city_candidate(value: str | None) -> str | None:
    if not value:
        return None

    cleaned = value.strip()
    if not cleaned:
        return None

    # Strip NL postal-code prefixes, e.g. "1012 AB Amsterdam".
    cleaned = re.sub(r"^\d{4}\s?[A-Za-z]{2}\s+", "", cleaned)
    cleaned = _CITY_ALLOWED_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    if len(cleaned) < 2:
        return None

    return cleaned[:120].rstrip() or None


def _extract_city_from_pin_descriptor(counterparty_name: str | None) -> str | None:
    if not isinstance(counterparty_name, str):
        return None
    if not counterparty_name.startswith(("BEA,", "GEA,")):
        return None

    parts = [part.strip() for part in counterparty_name.split(" | ") if part.strip()]
    if not parts:
        return None

    # Last segment usually contains city unless it is a transaction reference.
    last = parts[-1]
    if last.startswith("NR:"):
        return None
    return _normalize_city_candidate(last)


def _extract_city_from_transaction_payload(raw_txn: dict | None) -> str | None:
    """Extract and normalize city hints from provider payloads.

    This keeps location parsing centralized for both sync ingestion and map rendering.
    """
    if not isinstance(raw_txn, dict):
        return None

    direct_candidates = [
        _dig_str(raw_txn, "city"),
        _dig_str(raw_txn, "transaction_city"),
        _dig_str(raw_txn, "merchant_city"),
        _dig_str(raw_txn, "location_city"),
        _dig_str(raw_txn, "merchant", "city"),
        _dig_str(raw_txn, "location", "city"),
        _dig_str(raw_txn, "creditor", "address", "town_name"),
        _dig_str(raw_txn, "debtor", "address", "town_name"),
        _dig_str(raw_txn, "creditor", "postal_address", "town_name"),
        _dig_str(raw_txn, "debtor", "postal_address", "town_name"),
        _dig_str(raw_txn, "creditor_account", "address", "town_name"),
        _dig_str(raw_txn, "debtor_account", "address", "town_name"),
    ]

    for candidate in direct_candidates:
        normalized = _normalize_city_candidate(candidate)
        if normalized:
            return normalized

    return _extract_city_from_pin_descriptor(_dig_str(raw_txn, "counterparty_name"))


def _extract_identification_hashes(account_data: dict | None) -> list[str]:
    if not isinstance(account_data, dict):
        return []

    single_hash = account_data.get("identification_hash")
    if isinstance(single_hash, str) and single_hash:
        return [single_hash]
    return []


def _balance_figure_exact(amount_obj: object) -> tuple[Decimal, str | None] | None:
    """A balance's figure and currency as the bank wrote them, read into a `Decimal`, exactly
    (#1848): an amount object (`{"amount": "12.34", "currency": "EUR"}`), or a bare figure, which
    names no currency. None when it holds no finite written number: no amount, null, text that is
    not a number, NaN or infinity, which `float()` read as a balance, or a bool, which it read as
    1.0 or 0.0."""
    if isinstance(amount_obj, dict):
        figure, currency = amount_obj.get("amount"), amount_obj.get("currency")
    else:
        figure, currency = amount_obj, None
    try:
        return decimal_from_json(figure), currency
    except (TypeError, ValueError):
        return None


def _balance_figure(amount_obj: object) -> tuple[float, str | None] | None:
    """`_balance_figure_exact` as the float the sync computes with (ADR-0003 until #1849), through
    the money core's one conversion; None as well for a figure past what a float holds ("1e999"),
    which `float()` made an infinite balance."""
    exact = _balance_figure_exact(amount_obj)
    if exact is None:
        return None
    try:
        return to_float_for_unconverted(exact[0]), exact[1]
    except ValueError:
        return None


def _extract_balance_from_account_payload(payload: dict | None) -> tuple[float, str | None] | None:
    if not isinstance(payload, dict):
        return None

    # A bare figure only, as before: an object under `balance` is not read as an amount object.
    if "balance" in payload and not isinstance(payload["balance"], dict):
        parsed = _balance_figure(payload["balance"])
        if parsed is not None:
            return parsed[0], payload.get("currency")

    nested_candidates = [
        payload.get("balances"),
        (payload.get("account") or {}).get("balances") if isinstance(payload.get("account"), dict) else None,
        (payload.get("details") or {}).get("balances") if isinstance(payload.get("details"), dict) else None,
    ]
    for balances in nested_candidates:
        if isinstance(balances, list):
            parsed = _extract_best_balance(balances)
            if parsed is not None:
                return parsed

    return None


def _extract_best_balance(raw_balances: list[dict] | dict | None) -> tuple[float, str | None] | None:
    if raw_balances is None:
        return None

    if isinstance(raw_balances, dict):
        nested = raw_balances.get("balances")
        if isinstance(nested, list):
            raw_balances = nested
        elif isinstance(nested, dict):
            raw_balances = list(nested.values())
        else:
            raw_balances = [raw_balances]

    if not isinstance(raw_balances, list):
        return None

    # Spec: Enable Banking delivers BalanceStatus as an ISO20022 code (CLBD, CLAV,
    # ITBD, ITAV, OPBD, OPAV, FWAV, XPCD, INFO, OTHR, PRCD, VALU). Some
    # legacy responses use descriptive names ("closingBooked"); we
    # support both.
    #
    # A RANKING, NOT A SET (#1612). A bank can send several types at once, and the first one it
    # listed that was in the set used to win: a bank that listed its available balance before the
    # booked one had the available figure stored as the account's balance on every sync. On a
    # current account that figure can include the overdraft limit; on a card it is usually the
    # credit left rather than the amount owed. Every booked balance comes first (closing,
    # interim, then opening, which is yesterday's closing booked one), then the available ones, then
    # the expected one. A descriptive
    # name sits at its code's rank, a tie keeps the bank's order, and a type not ranked here (FWAV,
    # PRCD, INFO, ...) is taken only when no ranked one parses.
    type_rank = {
        # ISO20022 short codes (spec), best first.
        "clbd": 0,  # ClosingBooked — accounting balance (primary)
        "itbd": 1,  # InterimBooked
        "opbd": 2,  # OpeningBooked: yesterday's closing booked balance
        "clav": 3,  # ClosingAvailable
        "itav": 4,  # InterimAvailable
        "opav": 5,  # OpeningAvailable
        "xpcd": 6,  # Expected / instant
        # Descriptive fallbacks (legacy / alternative providers), at their code's rank.
        "closingbooked": 0,
        "closing_booked": 0,
        "interimbooked": 1,
        "interim_booked": 1,
        "openingbooked": 2,
        "opening_booked": 2,
        "closingavailable": 3,
        "closing_available": 3,
        "interimavailable": 4,
        "interim_available": 4,
        "available": 4,
        "openingavailable": 5,
        "opening_available": 5,
        "expected": 6,
    }

    best_rank: int | None = None
    best_result: tuple[float, str | None] | None = None
    fallback_result: tuple[float, str | None] | None = None

    for balance in raw_balances:
        if not isinstance(balance, dict):
            continue
        btype = str(balance.get("balance_type") or balance.get("balanceType") or "").lower()
        amount_obj = (
            balance.get("balance_amount")
            or balance.get("balanceAmount")
            or balance.get("transaction_amount")
            or balance.get("transactionAmount")
            or balance.get("amount")
            or balance
        )
        parsed = _balance_figure(amount_obj)
        if parsed is None:
            continue
        # THE SIGN OF A BALANCE, WHICH THIS FUNCTION USED TO RETURN UNEXAMINED (#410). Every other
        # field here has a camelCase alias because the wire spells things more than one way; the
        # direction had no branch at all, so a provider that sends one was silently obeying us
        # rather than the other way round. Read it wherever it sits — on the balance object or on
        # the amount object beside the figure — and let `card_balance` decide what it means.
        indicator = balance.get("credit_debit_indicator") or balance.get("creditDebitIndicator")
        if indicator is None and isinstance(amount_obj, dict):
            indicator = amount_obj.get("credit_debit_indicator") or amount_obj.get(
                "creditDebitIndicator"
            )
        parsed = (card_balance.balance_from_wire(parsed[0], indicator), parsed[1])
        rank = type_rank.get(btype)
        if rank is not None and (best_rank is None or rank < best_rank):
            best_rank, best_result = rank, parsed
        if fallback_result is None:
            fallback_result = parsed

    return best_result if best_result is not None else fallback_result


def _extract_balance_from_transactions(raw_transactions: list[dict]) -> tuple[float, str | None] | None:
    """The running balance off the newest transaction, used only when the provider gave no balance.

    NO SIGN NORMALISATION HERE, DELIBERATELY (#410). A transaction carries a
    ``credit_debit_indicator``, and it is tempting to reuse it one field over — but it is the sign
    of the transaction AMOUNT, not of the position the transaction left behind. A DBIT purchase on
    a card that is in credit still ends at a positive balance, so borrowing the indicator would
    invent a direction rather than read one.
    """
    best_date: date | None = None
    best_value: tuple[float, str | None] | None = None

    def _parse_date(raw_txn: dict) -> date | None:
        for field in ("booking_date", "bookingDate", "value_date", "valueDate"):
            value = raw_txn.get(field)
            if not isinstance(value, str) or len(value) < 10:
                continue
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                continue
        return None

    for txn in raw_transactions:
        if not isinstance(txn, dict):
            continue

        amount_candidate = (
            txn.get("balance_after_transaction")
            or txn.get("balanceAfterTransaction")
            or txn.get("running_balance")
            or txn.get("runningBalance")
        )
        parsed_amount = _balance_figure(amount_candidate)
        if parsed_amount is None:
            continue

        parsed_date = _parse_date(txn)
        if parsed_date is None:
            if best_value is None:
                best_value = parsed_amount
            continue

        if best_date is None or parsed_date >= best_date:
            best_date = parsed_date
            best_value = parsed_amount

    return best_value


#: How many days before a PSD2 consent lapses we start warning.
#:
#: Renewing means logging in at the bank and walking a sequence of screens — not a click. The
#: previous 14 was short for someone away or missing the message, and a lapsed consent stops the
#: sync, after which every figure in the app is quietly stale. The warning is cheap; missing it
#: is not.
#:
#: MUST equal ``CONSENT_WARNING_DAYS`` in
#: ``frontend/src/components/settings/sections/bank-connections.tsx``. The two used to be
#: ``<= 14`` here and ``< 14`` there, so on the fourteenth day out the interface showed a green
#: pill for a consent this function had already called expiring.
#: ``scripts/check_consent_threshold.py`` fails the build if they drift again.
_CONSENT_WARNING_DAYS = 35



def _resolve_token_status(days: int | None) -> TokenStatus:
    if days is None:
        return "ok"
    if days <= 0:
        return "expired"
    if days <= _CONSENT_WARNING_DAYS:
        return "warning"
    return "ok"


def _parse_expiry_date(raw_date: str | None) -> date | None:
    if not raw_date:
        return None
    try:
        return date.fromisoformat(str(raw_date)[:10])
    except (TypeError, ValueError):
        return None


def _days_until_expiry(expiry: date | None) -> int | None:
    if expiry is None:
        return None
    # Item 3.3 — consistent with the rest of the codebase: local (Europe/Amsterdam)
    # date instead of UTC, otherwise off-by-one around midnight.
    return (expiry - today_local()).days


def _resolve_transaction_window(
    *,
    date_to: date,
    latest_booking_date: date | None,
    history_days: int,
    overlap_days: int,
) -> tuple[date, date]:
    """Resolve transaction fetch window.

    - First sync for an account: backfill up to ``history_days``.
    - Incremental sync: start from latest booking minus overlap.
    """
    backfill_from = date_to - timedelta(days=history_days)
    if latest_booking_date is None:
        date_from = backfill_from
    else:
        incremental_from = latest_booking_date - timedelta(days=overlap_days)
        date_from = max(backfill_from, incremental_from)

    if date_from > date_to:
        date_from = date_to
    return date_from, date_to




def _effective_history_days(*, mode: str, custom_days: int, date_to: date) -> int:
    """Translate the history mode into a concrete number of days back from ``date_to``.

    - ``auto``   : request the maximum; the bank delivers whatever it has available
                   (PSD2 often ~24 months, other standards sometimes more/less).
    - ``ytd``    : from 1 January of the current year.
    - ``12m``/``24m`` : fixed windows.
    - ``custom`` : exactly ``custom_days``.
    """
    if mode == "ytd":
        return (date_to - date(date_to.year, 1, 1)).days + 1
    if mode == "12m":
        return 365
    if mode == "24m":
        return 730
    if mode == "custom":
        return custom_days
    # The auto mode, and the default for any other value.
    return 3650
