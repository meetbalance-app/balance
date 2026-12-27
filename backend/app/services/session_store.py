"""Enable Banking session storage.

Source of truth is the database (tables ``enable_banking_sessions`` and
``enable_banking_session_accounts``). Legacy JSON-file support is kept only for
one-way bootstrap into the database for existing installations.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import eb_app_id_configured, get_settings
from app.models.enable_banking_session import (
    EnableBankingSession,
    EnableBankingSessionAccount,
)

logger = logging.getLogger(__name__)


def load_sessions(path: Path) -> list[dict[str, Any]]:
    """Load all legacy file sessions.

    Returns an empty list when the file does not exist or cannot be parsed.
    Backwards compatibility: a legacy single-session dict is normalized to a
    one-item list and written back to disk once.
    """
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text())
        if isinstance(raw, list):
            return [s for s in raw if isinstance(s, dict) and "session_id" in s]
        if isinstance(raw, dict) and "session_id" in raw:
            # Legacy single-session shape: normalize immediately.
            sessions = [raw]
            _write(path, sessions)
            return sessions
        return []
    except Exception:
        logger.warning("Failed to read session data from %s", path)
        return []


def _write(path: Path, sessions: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sessions, indent=2, default=str))


def _extract_account_iban(account_data: dict[str, Any]) -> str | None:
    account_id = account_data.get("account_id")
    if isinstance(account_id, dict):
        iban = account_id.get("iban")
        if iban:
            return iban

    identification = account_data.get("identification")
    if isinstance(identification, dict):
        iban = identification.get("iban")
        if iban:
            return iban

    all_account_ids = account_data.get("all_account_ids")
    if isinstance(all_account_ids, list):
        for item in all_account_ids:
            if not isinstance(item, dict):
                continue
            scheme_name = str(item.get("scheme_name") or "").upper()
            if scheme_name == "IBAN" and item.get("identification"):
                return item["identification"]

    iban = account_data.get("iban")
    return iban if isinstance(iban, str) and iban else None


def get_session_accounts(session_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize account metadata from one session payload.

    Supports legacy sessions with UID strings in ``accounts`` and newer payloads
    with account dictionaries in ``accounts`` or ``accounts_data``.
    """
    accounts = session_data.get("accounts") or []
    if not any(isinstance(account, dict) for account in accounts):
        accounts = session_data.get("accounts_data") or accounts
    result: list[dict[str, Any]] = []
    for acc in accounts:
        if isinstance(acc, str):
            result.append({"uid": acc, "id": acc, "name": acc, "iban": None})
            continue

        if not isinstance(acc, dict):
            continue

        uid = acc.get("uid") or acc.get("id")
        if not uid:
            continue

        result.append(
            {
                "uid": uid,
                "id": acc.get("id") or uid,
                "name": acc.get("name") or acc.get("product") or uid,
                "iban": _extract_account_iban(acc),
                "currency": acc.get("currency", "EUR"),
                "raw": acc,
            }
        )
    return result


def _normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def _parse_valid_until(raw_value: str | None) -> datetime | None:
    if not raw_value:
        return None
    value = raw_value.strip()
    if not value:
        return None
    if value.endswith("Z"):
        value = f"{value[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)


def _isoformat_utc(raw_value: datetime | None) -> str | None:
    if raw_value is None:
        return None
    return raw_value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _serialize_session(
    session_row: EnableBankingSession,
    account_rows: list[EnableBankingSessionAccount],
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if isinstance(session_row.raw_payload, dict):
        payload = dict(session_row.raw_payload)

    payload["session_id"] = session_row.session_id
    payload["authorized"] = bool(session_row.authorized)
    payload["closed"] = bool(session_row.closed)

    if session_row.status:
        payload["status"] = session_row.status
    if session_row.psu_type:
        payload["psu_type"] = session_row.psu_type
    if session_row.psu_id_hash:
        payload["psu_id_hash"] = session_row.psu_id_hash

    if session_row.aspsp_name or session_row.aspsp_country:
        payload["aspsp"] = {
            "name": session_row.aspsp_name,
            "country": session_row.aspsp_country,
        }

    valid_until = _isoformat_utc(session_row.valid_until)
    if valid_until:
        access = payload.get("access")
        if not isinstance(access, dict):
            access = {}
        access["valid_until"] = valid_until
        payload["access"] = access
        payload["valid_until"] = valid_until

    serialized_accounts: list[dict[str, Any]] = []
    for account in account_rows:
        item: dict[str, Any] = {}
        if isinstance(account.raw_payload, dict):
            item = dict(account.raw_payload)

        item.setdefault("uid", account.uid)
        if account.account_id:
            item.setdefault("id", account.account_id)
        if account.name:
            item.setdefault("name", account.name)
        if account.iban:
            account_id = item.get("account_id")
            if not isinstance(account_id, dict):
                account_id = {}
            account_id.setdefault("iban", account.iban)
            item["account_id"] = account_id
            item.setdefault("iban", account.iban)
        if account.currency:
            item.setdefault("currency", account.currency)

        serialized_accounts.append(item)

    payload["accounts"] = serialized_accounts
    payload["accounts_data"] = serialized_accounts
    return payload


async def upsert_session_db(db: AsyncSession, data: dict[str, Any]) -> None:
    """Create or update a session record and all account rows in the database."""
    session_id = str(data.get("session_id") or "").strip()
    if not session_id:
        return

    db_session = await db.get(EnableBankingSession, session_id)
    if db_session is None:
        db_session = EnableBankingSession(session_id=session_id)
        db.add(db_session)
    if db_session.app_id is None:
        # Written once and never moved (#1104): a refresh under a rotated app-id must not rewrite
        # the history a mismatch is later read from. A placeholder app-id is no app-id.
        current = get_settings().ENABLE_BANKING_APP_ID
        db_session.app_id = current if eb_app_id_configured(current) else None

    aspsp_candidate = data.get("aspsp")
    aspsp_data: dict[str, Any] = aspsp_candidate if isinstance(aspsp_candidate, dict) else {}

    access_candidate = data.get("access")
    access_data: dict[str, Any] | None = (
        access_candidate if isinstance(access_candidate, dict) else None
    )

    valid_until_value = (
        access_data.get("valid_until") if access_data is not None else data.get("valid_until")
    )
    valid_until_raw = valid_until_value if isinstance(valid_until_value, str) else None

    aspsp_name = aspsp_data.get("name")
    aspsp_country = aspsp_data.get("country")
    db_session.aspsp_name = str(aspsp_name) if aspsp_name is not None else None
    db_session.aspsp_country = str(aspsp_country) if aspsp_country is not None else None
    db_session.valid_until = _parse_valid_until(valid_until_raw)
    db_session.status = data.get("status")
    db_session.authorized = bool(data.get("authorized"))
    db_session.closed = bool(data.get("closed"))
    db_session.psu_type = data.get("psu_type")
    db_session.psu_id_hash = data.get("psu_id_hash")
    db_session.raw_payload = data

    existing_accounts_result = await db.execute(
        select(EnableBankingSessionAccount).where(
            EnableBankingSessionAccount.session_id == session_id
        )
    )
    existing_accounts = {
        row.uid: row for row in existing_accounts_result.scalars().all()
    }

    seen_uids: set[str] = set()
    for account in get_session_accounts(data):
        uid = str(account.get("uid") or "").strip()
        if not uid:
            continue

        seen_uids.add(uid)
        account_row = existing_accounts.get(uid)
        if account_row is None:
            account_row = EnableBankingSessionAccount(
                session_id=session_id,
                uid=uid,
            )
            db.add(account_row)

        account_id = account.get("id")
        account_row.account_id = str(account_id) if account_id is not None else None
        account_row.name = account.get("name")
        account_row.iban = _normalize_iban(account.get("iban"))

        currency = account.get("currency")
        if isinstance(currency, str) and currency:
            account_row.currency = currency.upper()[:3]
        else:
            account_row.currency = None

        account_raw = account.get("raw")
        account_row.raw_payload = account_raw if isinstance(account_raw, dict) else None

    for uid, account_row in existing_accounts.items():
        if uid not in seen_uids:
            await db.delete(account_row)

    await db.flush()


async def bootstrap_sessions_from_file(db: AsyncSession, path: Path) -> int:
    """Import legacy file sessions into DB when DB has no session rows yet — once.

    After the import the file is renamed to ``<name>.imported-<stamp>`` (#1098): it used to stay,
    and the next read on an empty table imported it again, so disconnecting every session brought
    them all back — expired or revoked consents included. A rename rather than a delete: what was
    imported is still on disk under the new name should the caller's commit not land.
    """
    count_result = await db.execute(
        select(func.count()).select_from(EnableBankingSession)
    )
    existing_count = int(count_result.scalar_one() or 0)
    if existing_count > 0:
        return 0

    legacy_sessions = load_sessions(path)
    if not legacy_sessions:
        return 0

    for session_data in legacy_sessions:
        await upsert_session_db(db, session_data)

    imported_name = path.with_name(f"{path.name}.imported-{datetime.now(UTC):%Y%m%dT%H%M%SZ}")
    path.replace(imported_name)
    logger.info(
        "Legacy session bootstrap completed: %d session(s) imported from %s, now %s",
        len(legacy_sessions),
        path,
        imported_name.name,
    )
    return len(legacy_sessions)


async def load_sessions_db(
    db: AsyncSession,
    *,
    fallback_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Load normalized sessions from DB, with optional one-time legacy bootstrap."""
    if fallback_file is not None:
        await bootstrap_sessions_from_file(db, fallback_file)

    session_result = await db.execute(
        select(EnableBankingSession)
        .where(EnableBankingSession.closed.is_(False))
        .order_by(EnableBankingSession.created_at.asc())
    )
    session_rows = session_result.scalars().all()
    if not session_rows:
        return []

    session_ids = [row.session_id for row in session_rows]
    account_result = await db.execute(
        select(EnableBankingSessionAccount)
        .where(EnableBankingSessionAccount.session_id.in_(session_ids))
        .order_by(
            EnableBankingSessionAccount.session_id.asc(),
            EnableBankingSessionAccount.created_at.asc(),
        )
    )

    grouped_accounts: dict[str, list[EnableBankingSessionAccount]] = {
        session_id: [] for session_id in session_ids
    }
    for account in account_result.scalars().all():
        grouped_accounts.setdefault(account.session_id, []).append(account)

    return [
        _serialize_session(row, grouped_accounts.get(row.session_id, []))
        for row in session_rows
    ]


async def remove_session_db(
    db: AsyncSession,
    session_id: str,
    *,
    fallback_file: Path | None = None,
) -> bool:
    """Delete a session row (and cascaded account rows) from DB."""
    if fallback_file is not None:
        await bootstrap_sessions_from_file(db, fallback_file)

    row = await db.get(EnableBankingSession, session_id)
    if row is None:
        return False

    await db.delete(row)
    await db.flush()
    return True
