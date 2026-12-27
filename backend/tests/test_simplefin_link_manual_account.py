"""An account imported by hand before SimpleFIN came, linked to its SimpleFIN account (#1838).

Measured at #1795: an OFX or CSV statement imported into a manual account before the SimpleFIN
connection stays an account of its own beside the one SimpleFIN creates. There is no IBAN to join
them on, so the same booking from both sources is found only within one account. The owner's
decision of 1 October 2026: the reader links the two, and the SimpleFIN account takes over the
manual account's id, as the Enable Banking sync does for an equal IBAN.

The acceptance, as the reader's clicks make it: an imported month on a manual USD account, the
same month arriving through SimpleFIN, one press of Link. Then there is one account, the
duplicates are found across both sources by the one same-booking check, and the next sync (and a
reconnect) keeps writing to that account. The list offers only manual accounts in the same
currency; a link twice, or to an account that is not hand-kept, is refused; and a link that fails
half-way leaves everything as it was.

Nothing reaches a network: `tests/simplefin_bridge.py`.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_date_of
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services import simplefin_sync, sync_service
from app.services.simplefin_sync import STATE_KEY, local_account_id
from app.services.transfer_matcher import match_internal_transfers
from tests.conftest import TestAsyncSessionLocal
from tests.simplefin_bridge import SETUP_TOKEN, FakeBridge, epoch, install

NOW = datetime.now(tz=UTC)
CHK, SAV = "ACT-chk-7781", "ACT-sav-0903"
STATUS = "/api/v1/simplefin/status"


def _ago(days: float) -> int:
    return epoch(NOW - timedelta(days=days))


def _day(days: float) -> date:
    return local_date_of(NOW - timedelta(days=days))


def _row(txn_id: str, amount: str, days: float, description: str, **extra: Any) -> dict[str, Any]:
    return {"id": txn_id, "posted": _ago(days), "amount": amount, "description": description, **extra}


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch) -> FakeBridge:
    fake = FakeBridge(
        connections=[{"conn_id": "CON-chase", "name": "Chase Bank", "org_id": "chase",
                      "sfin_url": "https://bridge.test/simplefin"}],
        accounts=[
            {
                "id": CHK, "name": "TOTAL CHECKING", "conn_id": "CON-chase", "currency": "USD",
                "balance": "2500.10", "balance-date": epoch(NOW - timedelta(days=1)),
                "transactions": [
                    _row("T-salary", "3141.59", 10, "PAYROLL ACME CORP"),
                    _row("T-groceries", "-54.20", 3, "WHOLE FOODS MKT #10234", payee="Whole Foods"),
                    _row("T-coffee", "-4.50", 2, "BLUE BOTTLE COFFEE"),
                ],
            },
            {
                "id": SAV, "name": "Online Savings", "conn_id": "CON-chase", "currency": "USD",
                "balance": "10000.00", "balance-date": epoch(NOW - timedelta(days=1)),
                "transactions": [_row("T-interest", "4.11", 20, "INTEREST PAID")],
            },
        ],
    )
    install(monkeypatch, fake)
    sync_service._last_sync_at = None
    sync_service._last_error = None
    return fake


def _manual(name: str, currency: str = "USD", **extra: Any) -> Account:
    return Account(
        id=str(uuid.uuid4()), iban=f"MANUAL{uuid.uuid4().hex[:12].upper()}", name=name,
        balance=1234.56, balance_source="user", balance_as_of=_day(40), currency=currency,
        is_active=True, is_manual=True, is_own_account=True, **extra,
    )


def _imported(txn_id: str, account_id: str, amount: float, days: float, name: str, run: str) -> Transaction:
    day = _day(days)
    return Transaction(
        id=txn_id, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency="USD", counterparty_name=name, description=name, is_manual_override=False,
        is_internal_transfer=False, import_run_id=run,
    )


async def _statement_account(db: AsyncSession) -> Account:
    """A manual USD account with an imported statement: the month SimpleFIN brings again, and a
    row from long before SimpleFIN's history reaches."""
    account = _manual("Chase checking (statements)")
    db.add(account)
    await db.flush()
    db.add(
        ImportRun(
            id="run-chase", created_at=datetime(2026, 9, 1), filename="chase.ofx",
            account_id=account.id, source_format="ofx", imported=3,
        )
    )
    db.add_all(
        [
            _imported("imp_salary", account.id, 3141.59, 10, "PAYROLL ACME CORP", "run-chase"),
            _imported("imp_groceries", account.id, -54.20, 3, "WHOLE FOODS MKT #10234", "run-chase"),
            _imported("imp_rent_old", account.id, -1200.00, 400, "RENT PAYMENT OAK PROPERTIES", "run-chase"),
        ]
    )
    # The account's balance history: an old day only it holds, and today, which the SimpleFIN
    # account will hold too after its first sync.
    db.add(AccountBalanceSnapshot(account_id=account.id, snapshot_date=_day(400), balance=900.0))
    await db.commit()
    return account


async def _connect(client: AsyncClient) -> None:
    response = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert response.status_code == 201, response.text


def _entry(status: dict[str, Any], account_id: str) -> dict[str, Any]:
    for institution in status["institutions"]:
        for account in institution["accounts"]:
            if account["account_id"] == account_id:
                return account
    raise AssertionError(f"{account_id} is not in the status")


async def _link(client: AsyncClient, simplefin_id: str, manual_id: str) -> Any:
    return await client.post(
        f"/api/v1/simplefin/accounts/{simplefin_id}/link", json={"manual_account_id": manual_id}
    )


async def _row_of(db: AsyncSession, txn_id: str) -> Transaction:
    row = (await db.execute(select(Transaction).where(Transaction.id == txn_id))).scalar_one()
    await db.refresh(row)
    return row


async def test_an_imported_month_and_the_same_month_via_simplefin_become_one_account(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    manual = await _statement_account(db_session)
    manual_id = manual.id
    await _connect(client)
    simplefin_id = local_account_id(CHK)

    # BEFORE: two accounts, and the same booking on each, found by nothing.
    assert await db_session.get(Account, simplefin_id) is not None
    assert (await _row_of(db_session, "sfin_T-salary")).duplicate_of_id is None
    status = (await client.get(STATUS)).json()
    entry = _entry(status, simplefin_id)
    assert entry["currency"] == "USD"
    assert entry["linked"] is None
    assert entry["link_candidates"] == [
        {
            "account_id": manual_id,
            "name": "Chase checking (statements)",
            "transactions": 3,
            "first_booking": _day(400).isoformat(),
            "last_booking": _day(3).isoformat(),
        }
    ]
    assert status["has_manual_accounts"] is True

    response = await _link(client, simplefin_id, manual_id)
    assert response.status_code == 200, response.text

    # ONE ACCOUNT, under the manual account's id; the SimpleFIN row is gone.
    db_session.expire_all()
    assert await db_session.get(Account, simplefin_id) is None
    survivor = await db_session.get(Account, manual_id)
    assert survivor is not None
    await db_session.refresh(survivor)
    assert survivor.name == "Chase checking (statements)"
    assert not survivor.is_manual
    # The bank's figure, as the sync stated it, with its own day.
    assert survivor.balance == pytest.approx(2500.10)
    assert survivor.balance_source == "provider"
    assert survivor.balance_as_of == _day(1)
    assert survivor.last_synced is not None

    # EVERY ROW ON IT: the imported ones stay, the synced ones moved, nothing is on the old id.
    rows = {
        row.id: row
        for row in (await db_session.execute(select(Transaction))).scalars()
        if row.account_id in (manual_id, simplefin_id)
    }
    assert {row.account_id for row in rows.values()} == {manual_id}
    assert set(rows) == {
        "imp_salary", "imp_groceries", "imp_rent_old", "sfin_T-salary", "sfin_T-groceries", "sfin_T-coffee",
    }
    # THE DUPLICATES ACROSS BOTH SOURCES, by the one same-booking check: the synced copy stands
    # behind the statement's row, as when a sync brings a booking a statement already brought.
    assert rows["sfin_T-salary"].duplicate_of_id == "imp_salary"
    assert rows["sfin_T-groceries"].duplicate_of_id == "imp_groceries"
    assert rows["sfin_T-coffee"].duplicate_of_id is None
    assert all(rows[key].duplicate_of_id is None for key in ("imp_salary", "imp_groceries", "imp_rent_old"))
    # The import record and the balance history point at the one account.
    run = await db_session.get(ImportRun, "run-chase")
    assert run is not None and run.account_id == manual_id
    snapshots = (
        await db_session.execute(
            select(AccountBalanceSnapshot.account_id, AccountBalanceSnapshot.snapshot_date)
        )
    ).all()
    mine = sorted(day for account_id, day in snapshots if account_id in (manual_id, simplefin_id))
    assert {account_id for account_id, _ in snapshots} & {simplefin_id} == set()
    assert mine[0] == _day(400) and len(mine) == len(set(mine))

    # THE SCREEN: the account under its one id, the line it shows, nothing left to link.
    status = (await client.get(STATUS)).json()
    entry = _entry(status, manual_id)
    assert entry["linked"] == {"name": "Chase checking (statements)", "history_from": _day(400).isoformat()}
    assert entry["link_candidates"] == []
    assert simplefin_id not in json.dumps(status)

    # THE NEXT SYNC WRITES TO THAT ACCOUNT, in a session of its own, read from the database.
    bridge.accounts[0]["transactions"].append(_row("T-new", "-12.00", 0.5, "CITY PARKING"))
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    db_session.expire_all()
    assert (await _row_of(db_session, "sfin_T-new")).account_id == manual_id
    assert (await _row_of(db_session, "sfin_T-salary")).duplicate_of_id == "imp_salary"
    assert await db_session.get(Account, simplefin_id) is None
    state = json.loads((await db_session.get(AppSetting, STATE_KEY)).value)  # type: ignore[union-attr]  # stored by the syncs above
    assert manual_id in state["accounts"] and simplefin_id not in state["accounts"]

    # AND A RECONNECT: the access is forgotten, the link is not.
    assert (await client.delete("/api/v1/simplefin")).status_code == 200
    bridge.claimed.clear()
    await _connect(client)
    db_session.expire_all()
    assert await db_session.get(Account, simplefin_id) is None
    assert (await _row_of(db_session, "sfin_T-coffee")).account_id == manual_id
    linked = json.loads((await db_session.get(AppSetting, simplefin_sync.LINKS_KEY)).value)  # type: ignore[union-attr]  # stored by the link
    assert linked[CHK]["account_id"] == manual_id


async def test_the_list_offers_only_manual_accounts_in_the_same_currency(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    usd = _manual("Cash jar")
    db_session.add_all([usd, _manual("Paris account", currency="EUR")])
    db_session.add(
        Account(
            id=str(uuid.uuid4()), iban="NL91ABNA0417164300", name="Synced elsewhere", balance=1.0,
            currency="USD", is_active=True, is_manual=False,
        )
    )
    await db_session.commit()
    await _connect(client)

    status = (await client.get(STATUS)).json()
    candidates = _entry(status, local_account_id(CHK))["link_candidates"]
    # Not the EUR one, not the synced one, not the other SimpleFIN account.
    assert [candidate["name"] for candidate in candidates] == ["Cash jar"]
    assert candidates[0]["transactions"] == 0
    assert candidates[0]["first_booking"] is None and candidates[0]["last_booking"] is None
    assert status["has_manual_accounts"] is True


async def test_a_manual_account_in_another_currency_only_offers_nothing_to_link(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    db_session.add(_manual("Paris account", currency="EUR"))
    await db_session.commit()
    await _connect(client)
    status = (await client.get(STATUS)).json()
    # The screen then says "No manual account in USD to link to." in place of the button.
    assert _entry(status, local_account_id(CHK))["link_candidates"] == []
    assert status["has_manual_accounts"] is True


async def test_no_manual_account_at_all_offers_nothing(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    status = (await client.get(STATUS)).json()
    assert _entry(status, local_account_id(CHK))["link_candidates"] == []
    assert status["has_manual_accounts"] is False


async def test_a_link_twice_or_to_an_account_that_is_not_hand_kept_is_refused(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    first, second, euro = _manual("First jar"), _manual("Second jar"), _manual("Paris", currency="EUR")
    db_session.add_all([first, second, euro])
    await db_session.commit()
    first_id, second_id, euro_id = first.id, second.id, euro.id

    not_connected = await _link(client, local_account_id(CHK), first_id)
    assert not_connected.status_code == 404
    assert not_connected.json()["detail"]["code"] == "simplefin.not_connected"

    await _connect(client)
    simplefin_id = local_account_id(CHK)

    to_synced = await _link(client, simplefin_id, local_account_id(SAV))
    assert to_synced.status_code == 422
    assert to_synced.json()["detail"]["code"] == "simplefin.not_manual"
    to_euro = await _link(client, simplefin_id, euro_id)
    assert to_euro.status_code == 422
    assert to_euro.json()["detail"]["code"] == "simplefin.other_currency"
    to_nothing = await _link(client, simplefin_id, str(uuid.uuid4()))
    assert to_nothing.status_code == 404
    assert to_nothing.json()["detail"]["code"] == "simplefin.unknown_account"
    from_elsewhere = await _link(client, first_id, second_id)
    assert from_elsewhere.status_code == 404
    assert from_elsewhere.json()["detail"]["code"] == "simplefin.unknown_account"

    assert (await _link(client, simplefin_id, first_id)).status_code == 200
    # Twice: the account it now is has taken a manual account over already.
    again = await _link(client, first_id, second_id)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "simplefin.already_linked"
    db_session.expire_all()
    still = await db_session.get(Account, second_id)
    assert still is not None and still.is_manual


async def test_a_link_waits_for_a_running_sync(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    jar = _manual("Jar")
    db_session.add(jar)
    await db_session.commit()
    jar_id = jar.id
    await _connect(client)

    assert await sync_service.reserve_sync_run()
    try:
        busy = await _link(client, local_account_id(CHK), jar_id)
        assert busy.status_code == 409
        assert busy.json()["detail"]["code"] == "simplefin.busy"
    finally:
        async with sync_service._sync_state_lock:
            sync_service._is_syncing = False
    # The link leaves the slot free behind it.
    assert (await _link(client, local_account_id(CHK), jar_id)).status_code == 200
    assert not sync_service.get_sync_status().is_syncing


async def test_a_link_that_fails_half_way_leaves_everything_as_it_was(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manual = await _statement_account(db_session)
    manual_id = manual.id
    await _connect(client)
    simplefin_id = local_account_id(CHK)

    async def breaks(*_args: Any, **_kwargs: Any) -> dict[str, str]:
        raise RuntimeError("the disk is full")

    # After the rows have moved and before the commit.
    monkeypatch.setattr(simplefin_sync, "probable_duplicates", breaks)
    async with TestAsyncSessionLocal() as session:
        with pytest.raises(RuntimeError):
            await simplefin_sync.link_manual_account(session, simplefin_id, manual_id)
    assert not sync_service.get_sync_status().is_syncing

    async with TestAsyncSessionLocal() as fresh:
        assert await fresh.get(Account, simplefin_id) is not None
        kept = await fresh.get(Account, manual_id)
        assert kept is not None and kept.is_manual and kept.balance == pytest.approx(1234.56)
        moved = (
            await fresh.execute(select(Transaction.id).where(Transaction.account_id == simplefin_id))
        ).scalars().all()
        assert set(moved) == {"sfin_T-salary", "sfin_T-groceries", "sfin_T-coffee"}
        assert await fresh.get(AppSetting, simplefin_sync.LINKS_KEY) is None
        state = json.loads((await fresh.get(AppSetting, STATE_KEY)).value)  # type: ignore[union-attr]  # stored by the connect
        assert simplefin_id in state["accounts"]


async def test_a_copy_hidden_by_the_link_hands_its_transfer_to_the_statement_row(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The card payment came with both sources. The SimpleFIN copy went through the transfer pass
    before the link, paired with the card's side; hidden behind the statement's row, it frees that
    side (#1775), and the pass pairs the card's side with the row that stays."""
    bridge.accounts[0]["transactions"].append(_row("T-cardpay", "-512.34", 6, "CHASE CREDIT CRD AUTOPAY"))
    bridge.accounts.append(
        {
            "id": "ACT-card-4410", "name": "Freedom Unlimited credit card", "conn_id": "CON-chase",
            "currency": "USD", "balance": "-812.40", "balance-date": epoch(NOW - timedelta(days=1)),
            "transactions": [_row("T-card-got", "512.34", 5, "AUTOMATIC PAYMENT - THANK YOU")],
        }
    )
    manual = await _statement_account(db_session)
    manual_id = manual.id
    db_session.add(_imported("imp_cardpay", manual_id, -512.34, 6, "CHASE CREDIT CRD AUTOPAY", "run-chase"))
    await db_session.commit()
    await _connect(client)

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    copy = await _row_of(db_session, "sfin_T-cardpay")
    statement = await _row_of(db_session, "imp_cardpay")
    card_side = await _row_of(db_session, "sfin_T-card-got")
    assert copy.duplicate_of_id == "imp_cardpay"
    assert copy.matched_transfer_id is None
    assert card_side.matched_transfer_id == "imp_cardpay"
    assert statement.matched_transfer_id == "sfin_T-card-got"
    assert statement.is_internal_transfer and card_side.is_internal_transfer


async def test_a_row_filed_by_hand_hands_its_choices_to_the_row_that_stays(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The user's choice wins (#2001): a SimpleFIN row the reader filed by hand before the link,
    hidden behind the statement's row of the same booking, hands that row what they put on it, the
    category with its lock, a note and a split, as a booking takes over its pending row's (#1566).
    The statement's row kept the engine's guess, which the reader never saw."""
    bridge.accounts[0]["transactions"].append(_row("T-dinner", "-42.10", 4, "OLIVE GARDEN 0451"))
    manual = await _statement_account(db_session)
    manual_id = manual.id
    statement = _imported("imp_dinner", manual_id, -42.10, 4, "OLIVE GARDEN 0451", "run-chase")
    statement.category_id = "cat_shopping"
    db_session.add(statement)
    await db_session.commit()
    await _connect(client)
    splits = [{"category_id": "cat_dining", "amount": -30.0}, {"category_id": "cat_shopping", "amount": -12.1}]
    filed = await client.patch(
        "/api/v1/transactions/sfin_T-dinner",
        json={"category_id": "cat_dining", "notes": "Sam's birthday", "splits": splits},
    )
    assert filed.status_code == 200, filed.text

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    copy = await _row_of(db_session, "sfin_T-dinner")
    kept = await _row_of(db_session, "imp_dinner")
    assert copy.duplicate_of_id == "imp_dinner"
    assert kept.duplicate_of_id is None
    assert kept.category_id == "cat_dining"
    assert kept.is_manual_override and kept.is_locked_by_user
    assert kept.notes == "Sam's birthday"
    assert kept.splits == copy.splits and len(kept.splits or []) == 2


def _zelle(bridge: FakeBridge) -> None:
    """A payment to the savings account that names neither account, so the transfer pass does not
    pair it; the reader names its other leg by hand (#1075)."""
    bridge.accounts[0]["transactions"].append(_row("T-zelle", "-250.00", 4, "ZELLE PAYMENT J SMITH"))
    bridge.accounts[1]["transactions"].append(_row("T-zelle-in", "250.00", 4, "ONLINE DEPOSIT"))


async def _paired_by_hand(client: AsyncClient, db: AsyncSession) -> None:
    paired = await client.post(
        "/api/v1/transactions/sfin_T-zelle/transfer-partner", json={"partner_id": "sfin_T-zelle-in"}
    )
    assert paired.status_code == 200, paired.text
    db.expire_all()
    assert (await _row_of(db, "imp_zelle")).matched_transfer_id is None


async def test_a_pair_the_reader_made_stays_a_pair(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The reader named the other leg of a SimpleFIN row by hand. Hidden behind the statement's row,
    the copy hands the pair to that row: the other leg keeps its mark and its lock and points at
    the row that stays, where it used to be freed and handed back to the engine (#2001)."""
    _zelle(bridge)
    manual = await _statement_account(db_session)
    manual_id = manual.id
    db_session.add(_imported("imp_zelle", manual_id, -250.00, 4, "ZELLE PAYMENT J SMITH", "run-chase"))
    await db_session.commit()
    await _connect(client)
    await _paired_by_hand(client, db_session)

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    copy = await _row_of(db_session, "sfin_T-zelle")
    kept = await _row_of(db_session, "imp_zelle")
    other = await _row_of(db_session, "sfin_T-zelle-in")
    for leg in (other, kept):
        assert leg.is_internal_transfer and leg.is_manual_override and leg.is_locked_by_user
        assert leg.category_id == "cat_internal"
    assert other.matched_transfer_id == "imp_zelle" and kept.matched_transfer_id == "sfin_T-zelle-in"
    assert copy.duplicate_of_id == "imp_zelle" and copy.matched_transfer_id is None


async def test_a_pair_the_reader_made_keeps_its_copy_in_view_beside_a_row_filed_by_hand(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """Two of the reader's choices on one booking, a pair on the SimpleFIN row and a category on
    the statement's row, are not decided by the link: the copy stays in view and the pair as it
    was."""
    _zelle(bridge)
    manual = await _statement_account(db_session)
    manual_id = manual.id
    statement = _imported("imp_zelle", manual_id, -250.00, 4, "ZELLE PAYMENT J SMITH", "run-chase")
    statement.category_id, statement.is_manual_override, statement.is_locked_by_user = "cat_entertainment", True, True
    db_session.add(statement)
    await db_session.commit()
    await _connect(client)
    await _paired_by_hand(client, db_session)

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    copy = await _row_of(db_session, "sfin_T-zelle")
    kept = await _row_of(db_session, "imp_zelle")
    other = await _row_of(db_session, "sfin_T-zelle-in")
    assert copy.duplicate_of_id is None and copy.account_id == manual_id
    assert copy.matched_transfer_id == "sfin_T-zelle-in" and other.matched_transfer_id == "sfin_T-zelle"
    assert other.is_internal_transfer and other.is_manual_override
    assert kept.category_id == "cat_entertainment" and kept.matched_transfer_id is None


async def test_a_copy_the_reader_marked_hands_its_pot_move_to_the_row_that_stays(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """A payment into a hand-kept jar: the transfer pass moved the jar for the SimpleFIN row, and
    the reader marked that row a transfer by hand. Hidden behind the statement's row, the copy
    hands that row its mark and its move (#1566), so the jar holds the payment once: the pass
    moves no pot for a row the reader marked, and a move given back would be gone for good."""
    bridge.accounts[0]["transactions"].append(_row("T-jar", "-200.00", 4, "ONLINE TRANSFER", payee="Vacation jar"))
    manual = await _statement_account(db_session)
    manual_id = manual.id
    jar = _manual("Vacation jar")
    jar.balance = 1000.0
    db_session.add(jar)
    statement = _imported("imp_jar", manual_id, -200.00, 4, "Vacation jar", "run-chase")
    # A party the pass cannot read as the jar, so the statement's row moved nothing before the link.
    statement.counterparty_iban = "NL91ABNA0417164300"
    db_session.add(statement)
    await db_session.commit()
    jar_id = jar.id
    await _connect(client)
    marked = await client.patch("/api/v1/transactions/sfin_T-jar", json={"is_internal_transfer": True})
    assert marked.status_code == 200, marked.text
    db_session.expire_all()
    assert (await _row_of(db_session, "sfin_T-jar")).moved_manual_account_id == jar_id
    assert (await db_session.get(Account, jar_id)).balance == pytest.approx(1200.0)  # type: ignore[union-attr]  # added above

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    assert (await db_session.get(Account, jar_id)).balance == pytest.approx(1200.0)  # type: ignore[union-attr]  # added above
    copy = await _row_of(db_session, "sfin_T-jar")
    kept = await _row_of(db_session, "imp_jar")
    assert copy.duplicate_of_id == "imp_jar" and copy.moved_manual_account_id is None
    assert kept.is_internal_transfer and kept.is_manual_override
    assert kept.moved_manual_account_id == jar_id


async def test_a_copy_filed_as_no_transfer_takes_the_pass_mark_off_the_row_that_stays(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The pass read the statement's row and its SimpleFIN copy both as a payment into a hand-kept
    jar. The reader filed the copy under a category, which says it is no transfer and gives the
    copy's move back. Hidden behind the statement's row, the copy hands that row the category, and
    the pass's mark comes off it as filing it by hand takes it off (#1609): the row counts as
    spending, and the jar holds what it held before the payment (#2001)."""
    bridge.accounts[0]["transactions"].append(_row("T-jar", "-200.00", 4, "ONLINE TRANSFER", payee="Vacation jar"))
    manual = await _statement_account(db_session)
    manual_id = manual.id
    jar = _manual("Vacation jar")
    jar.balance = 1000.0
    db_session.add(jar)
    db_session.add(_imported("imp_jar", manual_id, -200.00, 4, "Vacation jar", "run-chase"))
    await db_session.commit()
    jar_id = jar.id
    await _connect(client)
    db_session.expire_all()
    assert (await _row_of(db_session, "imp_jar")).moved_manual_account_id == jar_id
    filed = await client.patch("/api/v1/transactions/sfin_T-jar", json={"category_id": "cat_shopping"})
    assert filed.status_code == 200, filed.text
    db_session.expire_all()
    assert (await db_session.get(Account, jar_id)).balance == pytest.approx(1200.0)  # type: ignore[union-attr]  # added above

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    assert (await _row_of(db_session, "sfin_T-jar")).duplicate_of_id == "imp_jar"
    kept = await _row_of(db_session, "imp_jar")
    assert kept.category_id == "cat_shopping" and kept.is_manual_override and kept.is_locked_by_user
    assert not kept.is_internal_transfer and kept.moved_manual_account_id is None
    assert (await db_session.get(Account, jar_id)).balance == pytest.approx(1000.0)  # type: ignore[union-attr]  # added above


async def test_a_copy_filed_as_no_transfer_frees_the_pass_pair_of_the_row_that_stays(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The card payment came with both sources. The reader said the SimpleFIN copy is no transfer,
    then named the card's settlement IBAN, and the next pass paired the statement's row, which pays
    that IBAN, with the card's side. Hidden behind that row, the copy hands it the reader's answer,
    and the pair comes apart as saying it of the row takes it apart (#1019): the row is no
    transfer, and neither leg names the other (#2001)."""
    bridge.accounts[0]["transactions"].append(_row("T-cardpay", "-512.34", 6, "CHASE CREDIT CRD AUTOPAY"))
    bridge.accounts.append(
        {
            "id": "ACT-card-4410", "name": "Freedom Unlimited credit card", "conn_id": "CON-chase",
            "currency": "USD", "balance": "-812.40", "balance-date": epoch(NOW - timedelta(days=1)),
            "transactions": [_row("T-card-got", "512.34", 5, "AUTOMATIC PAYMENT - THANK YOU")],
        }
    )
    manual = await _statement_account(db_session)
    manual_id = manual.id
    statement = _imported("imp_cardpay", manual_id, -512.34, 6, "CHASE CREDIT CRD AUTOPAY", "run-chase")
    statement.counterparty_iban = "NL91ABNA0417164300"
    db_session.add(statement)
    await db_session.commit()
    await _connect(client)
    lowered = await client.patch("/api/v1/transactions/sfin_T-cardpay", json={"is_internal_transfer": False})
    assert lowered.status_code == 200, lowered.text
    card = await db_session.get(Account, local_account_id("ACT-card-4410"))
    card.settlement_iban = "NL91ABNA0417164300"  # type: ignore[union-attr]  # the connect made it
    await db_session.commit()
    await match_internal_transfers(db_session)
    await db_session.commit()
    db_session.expire_all()
    assert (await _row_of(db_session, "imp_cardpay")).matched_transfer_id == "sfin_T-card-got"

    assert (await _link(client, local_account_id(CHK), manual_id)).status_code == 200

    db_session.expire_all()
    assert (await _row_of(db_session, "sfin_T-cardpay")).duplicate_of_id == "imp_cardpay"
    kept = await _row_of(db_session, "imp_cardpay")
    card_side = await _row_of(db_session, "sfin_T-card-got")
    assert kept.is_manual_override and kept.category_id != "cat_internal"
    assert not kept.is_internal_transfer and kept.matched_transfer_id is None
    assert not card_side.is_internal_transfer and card_side.matched_transfer_id is None
