"""#2924 — a pot's leg out that moved cash to another hand-kept account is no bank row's copy.

WHAT WAS WRONG. The reader moved 100 in cash from her holiday jar to her wallet and typed both legs,
naming no account. The bank booked a transfer of 100 from the jar to her current account in the same
days. The pass that pairs a pot's leg out with the bank's credit (4c, and 4d when the credit synced
first) read the jar's cash leg as that transfer's copy: the jar moved once for two moves and read 100
too high.

WHAT HOLDS NOW. A pot's leg out naming no account is a move of its own while another hand-kept
account holds a leg in of its amount within four days, unlinked, naming no account or the pot, with
no bank debit into it of its own. One leg in answers for one leg out: first one naming its account,
then one with a credit it could copy (on several pots, each pot's), then one with none; then the
nearest day. A pot's leg in keeps pairing as before: absorbed there, the pot reads lower, the safe
side.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00CASH0000000001"
IBAN_POT = "NL00CASH0000000002"
IBAN_POT_B = "NL00CASH0000000003"
IBAN_WALLET = "NL00CASH0000000004"
_CREATED = datetime(2026, 1, 1, 12, 0)
_D = date(2026, 5, 8)


async def _accounts(db: AsyncSession, *, wallet_currency: str = "EUR") -> None:
    """A current account, a hand-kept jar, a second jar and a hand-kept wallet, each at 1,000."""
    for aid, iban, name, kind, manual, currency in (
        ("chk", IBAN_CHK, "Current account", "checking", False, "EUR"),
        ("pot", IBAN_POT, "Holiday jar", "savings", True, "EUR"),
        ("pot_b", IBAN_POT_B, "Rainy day jar", "savings", True, "EUR"),
        ("wallet", IBAN_WALLET, "Wallet", "cash", True, wallet_currency),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=1000.0, currency=currency, is_active=True,
            is_manual=manual, is_own_account=True, manual_account_kind=kind, created_at=_CREATED,
            balance_as_of=date(2026, 1, 1) if manual else None,
        ))
    await db.flush()


async def _bank(db: AsyncSession, tid: str, amount: float, *, cp_iban: str | None, cp_name: str,
                day: date = _D) -> None:
    db.add(Transaction(
        id=tid, account_id="chk", booking_date=day, value_date=day, amount=amount, currency="EUR",
        counterparty_iban=cp_iban, counterparty_name=cp_name,
    ))
    await db.flush()


async def _run(db: AsyncSession) -> None:
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def _balance(db: AsyncSession, account_id: str) -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def _link(db: AsyncSession, tid: str) -> str | None:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.matched_transfer_id


async def _typed(client: AsyncClient, account_id: str, amount: float, day: date = _D,
                 name: str | None = None) -> str:
    """The reader types a leg as a transfer; the endpoint moves the account by it."""
    body: dict[str, object] = {
        "account_id": account_id, "booking_date": day.isoformat(), "amount": amount, "kind": "transfer",
    }
    if name is not None:
        body["counterparty_name"] = name
    response = await client.post("/api/v1/transactions/manual", json=body)
    assert response.status_code == 201, response.text
    tid: str = response.json()["id"]
    return tid


@pytest.mark.parametrize("wallet_day", [_D, _D + timedelta(days=4), _D - timedelta(days=4)],
                         ids=["same-day", "four-days-later", "four-days-before"])
async def test_a_cash_move_out_of_the_pot_is_no_copy_of_the_banks_credit(
    client: AsyncClient, db_session: AsyncSession, wallet_day: date
) -> None:
    """Typed before the credit's run (4c): the credit moves the jar by itself. Main: 900."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0, wallet_day)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) is None
    assert await _link(db_session, "bank_in") is None
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


async def test_a_cash_move_typed_after_the_credit_moved_the_pot_gives_nothing_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The credit synced first and moved the jar (4d's case). Main gave the move back: 900."""
    await _accounts(db_session)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    assert await _balance(db_session, "pot") == 900.0
    hand = await _typed(client, "pot", -100.0, _D + timedelta(days=1))
    await _typed(client, "wallet", 100.0, _D + timedelta(days=1))
    await _run(db_session)

    assert await _link(db_session, hand) is None
    assert await _balance(db_session, "pot") == 800.0


@pytest.mark.parametrize("offset", [5, -5], ids=["five-days-later", "five-days-before"])
async def test_a_wallet_leg_five_days_off_is_no_partner(
    client: AsyncClient, db_session: AsyncSession, offset: int
) -> None:
    """Past the four days the wallet's leg answers for nothing, and the jar's leg pairs, as on main."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0, _D + timedelta(days=offset))
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


@pytest.mark.parametrize("name", ["Holiday jar", None], ids=["names-the-pot", "names-nothing"])
async def test_the_wallet_leg_naming_the_pot_or_nothing_is_a_partner(
    client: AsyncClient, db_session: AsyncSession, name: str | None
) -> None:
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0, name=name)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) is None
    assert await _balance(db_session, "pot") == 800.0


async def test_a_wallet_leg_naming_another_account_is_no_partner(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Cash drawn from the current account: the wallet's leg is not the jar's, and the jar's leg pairs."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0, name="Current account")
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


async def test_a_pot_leg_naming_the_credits_account_pairs(client: AsyncClient, db_session: AsyncSession) -> None:
    """The reader named the current account on the jar's leg: it is the credit's copy, a wallet leg or not."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0, name="Current account")
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


async def test_a_wallet_leg_in_another_currency_is_no_partner(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session, wallet_currency="USD")
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


async def test_one_wallet_leg_answers_for_one_pot_leg(client: AsyncClient, db_session: AsyncSession) -> None:
    """Two legs out of the jar, one wallet leg, two credits: one leg is the cash move, the other one
    credit's copy, and the other credit moves the jar by itself. Main: 800."""
    await _accounts(db_session)
    first = await _typed(client, "pot", -100.0)
    second = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _bank(db_session, "bank_in_2", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar",
                day=_D + timedelta(days=1))
    await _run(db_session)

    links = [await _link(db_session, first), await _link(db_session, second)]
    assert sorted(link or "" for link in links) == ["", "bank_in"]
    assert await _balance(db_session, "pot") == 700.0


@pytest.mark.parametrize("synced_first", [False, True], ids=["debit-unflagged", "debit-moved-first"])
async def test_a_rebalance_through_the_bank_pairs_each_leg(
    client: AsyncClient, db_session: AsyncSession, synced_first: bool
) -> None:
    """Jar to current account to the second jar, both legs typed: the second jar's leg in is the copy
    of the bank's debit into it, not the cash partner of the first jar's leg out. Both pair, as on main."""
    await _accounts(db_session)
    if synced_first:
        await _bank(db_session, "bank_out", -100.0, cp_iban=IBAN_POT_B, cp_name="Rainy day jar")
        await _run(db_session)
        assert await _balance(db_session, "pot_b") == 1100.0
    out_leg = await _typed(client, "pot", -100.0)
    in_leg = await _typed(client, "pot_b", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    if not synced_first:
        await _bank(db_session, "bank_out", -100.0, cp_iban=IBAN_POT_B, cp_name="Rainy day jar")
    await _run(db_session)

    assert await _link(db_session, out_leg) == "bank_in"
    assert await _link(db_session, "bank_out") == in_leg
    assert (await _balance(db_session, "pot"), await _balance(db_session, "pot_b")) == (900.0, 1100.0)


@pytest.mark.parametrize("synced_first", [False, True], ids=["debit-unflagged", "debit-moved-first"])
async def test_a_wallet_leg_with_a_bank_debit_of_its_own_is_no_partner(
    client: AsyncClient, db_session: AsyncSession, synced_first: bool
) -> None:
    """The bank's debit into the wallet is the wallet leg's bank row, and the jar's leg pairs with its
    own credit, as on main."""
    await _accounts(db_session)
    if synced_first:
        await _bank(db_session, "atm", -100.0, cp_iban=IBAN_WALLET, cp_name="Wallet")
        await _run(db_session)
        assert await _balance(db_session, "wallet") == 1100.0
    hand = await _typed(client, "pot", -100.0)
    leg = await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    if not synced_first:
        await _bank(db_session, "atm", -100.0, cp_iban=IBAN_WALLET, cp_name="Wallet")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _link(db_session, "atm") == leg
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (900.0, 1100.0)


async def test_a_cash_move_into_the_pot_still_pairs(client: AsyncClient, db_session: AsyncSession) -> None:
    """The leg in: wallet to jar in cash, and a bank debit into the jar. Paired, the jar reads 100
    lower than the two moves would, the safe side, and the data cannot tell the two apart: as on main."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", 100.0)
    await _typed(client, "wallet", -100.0)
    await _bank(db_session, "bank_out", -100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, "bank_out") == hand
    assert await _balance(db_session, "pot") == 1100.0


async def test_a_pure_cash_move_moves_each_account_once(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    leg = await _typed(client, "wallet", 100.0)
    await _run(db_session)

    assert (await _link(db_session, hand), await _link(db_session, leg)) == (None, None)
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (900.0, 1100.0)


async def test_a_wallet_leg_naming_the_pot_is_checked_against_its_bank_debit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The current account shares the jar's name, and its debit into the wallet moved the wallet
    first: the wallet leg naming "Holiday jar" is that debit's copy, not the jar's cash partner."""
    await _accounts(db_session)
    chk = await db_session.get(Account, "chk")
    assert chk is not None
    chk.name = "Holiday jar"
    await db_session.flush()
    await _bank(db_session, "to_wallet", -100.0, cp_iban=IBAN_WALLET, cp_name="Wallet")
    await _run(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0, name="Holiday jar")
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (900.0, 1100.0)


@pytest.mark.parametrize(("b_day", "b_name", "jar"), [
    (_D - timedelta(days=1), None, 800.0), (_D, None, 800.0), (_D, "Wallet", 900.0),
], ids=["a-day-earlier", "same-day", "naming-the-wallet"])
async def test_a_pot_leg_with_a_credit_is_held_back_unless_another_names_the_wallet(
    client: AsyncClient, db_session: AsyncSession, b_day: date, b_name: str | None, jar: float
) -> None:
    """The first jar's leg has a credit beside it; the second jar's has none, which may still book
    (a weekend) or may never: the data cannot tell which jar fed the wallet, so the first jar's leg
    is held back and reads low, the safe side (main: 900). The second jar's leg naming the wallet
    decides it: the first jar's leg is its credit's copy, as on main."""
    await _accounts(db_session)
    a_leg = await _typed(client, "pot", -100.0)
    await _typed(client, "pot_b", -100.0, b_day, name=b_name)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    await _run(db_session)

    assert await _link(db_session, a_leg) == ("bank_in" if jar == 900.0 else None)
    assert (
        await _balance(db_session, "pot"), await _balance(db_session, "pot_b"), await _balance(db_session, "wallet")
    ) == (jar, 900.0, 1100.0)


async def test_the_leg_with_a_credit_is_the_cash_although_the_other_lies_nearer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2965, the test gap: the second jar's leg, with no credit, lies on the wallet leg's day and
    the first jar's, with one, two days before it. By the nearest day the wallet would answer for
    the second jar's leg and free the first jar's to pair with its credit (900, main's reading). The
    credit's rank comes first: the first jar's leg is held back and reads low, the safe side."""
    await _accounts(db_session)
    a_leg = await _typed(client, "pot", -100.0)
    b_leg = await _typed(client, "pot_b", -100.0, _D + timedelta(days=2))
    await _typed(client, "wallet", 100.0, _D + timedelta(days=2))
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    await _run(db_session)

    assert (await _link(db_session, a_leg), await _link(db_session, b_leg)) == (None, None)
    assert (
        await _balance(db_session, "pot"), await _balance(db_session, "pot_b"), await _balance(db_session, "wallet")
    ) == (800.0, 900.0, 1100.0)


@pytest.mark.parametrize("atm_day", [_D + timedelta(days=4), _D + timedelta(days=5)], ids=["four-days", "five-days"])
async def test_a_bank_debit_of_the_amount_is_no_evidence(
    client: AsyncClient, db_session: AsyncSession, atm_day: date
) -> None:
    """Cash from an ATM looks like any payment of 100 (a club, a shop): the data cannot tell the
    wallet's leg is that withdrawal's, so the jar reads lower, the safe side. Main: 900."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _bank(db_session, "atm", -100.0, cp_iban=None, cp_name="ATM Central Station", day=atm_day)
    await _run(db_session)

    assert await _link(db_session, hand) is None
    assert await _balance(db_session, "pot") == 800.0


async def test_a_second_pots_credit_that_books_later_holds_both_pots_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The first jar's leg is the cash move, beside a credit the reader did not type; the second
    jar's leg is its credit's copy, and that credit books a day later. The first run holds the
    first jar back (main: 900, too high). Once both jars hold a leg with a credit and one wallet leg
    lies between them, the data cannot tell which is the cash: both are held back, low, never high."""
    await _accounts(db_session)
    await _typed(client, "pot", -100.0)
    b_leg = await _typed(client, "pot_b", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    assert (await _balance(db_session, "pot"), await _balance(db_session, "pot_b")) == (800.0, 900.0)

    await _bank(db_session, "bank_in_b", 100.0, cp_iban=IBAN_POT_B, cp_name="Rainy day jar",
                day=_D + timedelta(days=1))
    await _run(db_session)
    await _run(db_session)
    assert await _link(db_session, b_leg) is None
    assert (await _balance(db_session, "pot"), await _balance(db_session, "pot_b")) == (800.0, 800.0)


# THE WALLET'S LEG TYPED AFTER A RUN LINKED THE JAR'S LEG (#2965, item 2). A run between the two
# legs linked the jar's leg to the bank's credit (4c), and the link was never read again: the jar
# stayed at 900 where 800 is true. The rule now reads a link 4c or 4d wrote as if the legs were
# still free, so the result does not depend on when the run came.


async def _linked_before_the_wallet(client: AsyncClient, db: AsyncSession) -> str:
    """The jar's leg, then a sync that books the bank's transfer and links the two: 900, as on main."""
    await _accounts(db)
    hand = await _typed(client, "pot", -100.0)
    await _bank(db, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db)
    assert await _link(db, hand) == "bank_in"
    assert await _balance(db, "pot") == 900.0
    return hand


async def test_a_wallet_leg_typed_after_the_link_frees_the_jars_leg(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The wallet's +100 an hour after the sync: the jar's leg is the cash move, the credit moves
    the jar by itself. Main: 900. A second and a third run change nothing."""
    hand = await _linked_before_the_wallet(client, db_session)
    await _typed(client, "wallet", 100.0)
    for _ in range(3):
        await _run(db_session)
        assert await _link(db_session, hand) is None
        assert await _link(db_session, "bank_in") is None
        assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


async def test_a_wallet_leg_typed_before_the_sync_reads_as_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Both legs before the sync: nothing was linked, and the figures are #2924's, run after run."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    for _ in range(2):
        await _run(db_session)
        assert await _link(db_session, hand) is None
        assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


async def test_a_linked_leg_whose_wallet_leg_has_a_bank_debit_stays_linked(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The bank paid the wallet's leg (a debit naming the wallet): that leg answers for no jar's
    leg, so the link stands and the jar reads 900, as on main."""
    hand = await _linked_before_the_wallet(client, db_session)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "to_wallet", -100.0, cp_iban=IBAN_WALLET, cp_name="Wallet")
    await _run(db_session)
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


async def test_a_link_the_reader_made_stands(client: AsyncClient, db_session: AsyncSession) -> None:
    """The reader linked the jar's leg to the bank's credit herself: her pick stands against a wallet
    leg typed later, and the jar reads 900, as on main."""
    await _accounts(db_session)
    hand = await _typed(client, "pot", -100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await db_session.commit()
    response = await client.post(f"/api/v1/transactions/{hand}/transfer-partner", json={"partner_id": "bank_in"})
    assert response.status_code == 200, response.text
    await _typed(client, "wallet", 100.0)
    await _run(db_session)

    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0


async def test_a_second_leg_of_the_jar_takes_the_freed_credit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A second -100 on the jar a day later, with the wallet's leg on the first one's day: the first
    is the cash move, the second the credit's copy, in the same run. One credit, two legs, one cash
    move: 800, never 700."""
    first = await _linked_before_the_wallet(client, db_session)
    second = await _typed(client, "pot", -100.0, _D + timedelta(days=1))
    await _typed(client, "wallet", 100.0)
    for _ in range(2):
        await _run(db_session)
        assert (await _link(db_session, first), await _link(db_session, second)) == (None, "bank_in")
        assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


async def test_two_linked_jars_and_one_wallet_leg_both_read_low(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Both jars' legs were linked to their own credits before the wallet's leg: the data cannot
    tell which jar fed the wallet, so both are held back, as when the wallet's leg came first
    (low, never high). Main: 900 and 900."""
    a_leg = await _linked_before_the_wallet(client, db_session)
    b_leg = await _typed(client, "pot_b", -100.0)
    await _bank(db_session, "bank_in_b", 100.0, cp_iban=IBAN_POT_B, cp_name="Rainy day jar")
    await _run(db_session)
    assert await _link(db_session, b_leg) == "bank_in_b"
    await _typed(client, "wallet", 100.0)
    for _ in range(2):
        await _run(db_session)
        assert (await _link(db_session, a_leg), await _link(db_session, b_leg)) == (None, None)
        assert (
            await _balance(db_session, "pot"), await _balance(db_session, "pot_b"),
            await _balance(db_session, "wallet"),
        ) == (800.0, 800.0, 1100.0)


async def test_a_linked_leg_beside_a_creditless_one_is_freed_as_when_typed_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The second jar's leg has no credit: the first jar's linked leg, which has one, is the one
    held back, as in the case typed before the sync (`same-day` above). Main: 900."""
    a_leg = await _linked_before_the_wallet(client, db_session)
    await _typed(client, "pot_b", -100.0)
    await _typed(client, "wallet", 100.0)
    for _ in range(2):
        await _run(db_session)
        assert await _link(db_session, a_leg) is None
        assert (
            await _balance(db_session, "pot"), await _balance(db_session, "pot_b"),
            await _balance(db_session, "wallet"),
        ) == (800.0, 900.0, 1100.0)


@pytest.mark.parametrize("change", ["delete", "amount"])
async def test_the_wallet_leg_gone_after_the_rerun_links_the_jar_again(
    client: AsyncClient, db_session: AsyncSession, change: str
) -> None:
    """Deleted, or retyped to 50, the wallet's leg answers for nothing: the next run pairs the jar's
    leg with the credit again and gives the jar the credit's move back (4d): 900, one move."""
    hand = await _linked_before_the_wallet(client, db_session)
    wallet_leg = await _typed(client, "wallet", 100.0)
    await _run(db_session)
    assert await _balance(db_session, "pot") == 800.0
    if change == "delete":
        response = await client.delete(f"/api/v1/transactions/{wallet_leg}")
    else:
        response = await client.patch(f"/api/v1/transactions/{wallet_leg}", json={"amount": 50.0})
    assert response.status_code in (200, 204), response.text
    for _ in range(2):
        await _run(db_session)
        assert await _link(db_session, hand) == "bank_in"
        assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (
            900.0, 1000.0 if change == "delete" else 1050.0,
        )


async def test_a_run_that_moves_no_pot_leaves_the_link_for_the_next(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A run that moves no balance (a categorisation reset's) between the wallet's leg and the next
    sync frees nothing: freed there, the credit would be flagged with no move and never read again,
    900 for good. The next run that moves pots frees the leg: 800."""
    hand = await _linked_before_the_wallet(client, db_session)
    await _typed(client, "wallet", 100.0)
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0
    await _run(db_session)

    assert await _link(db_session, hand) is None
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


async def test_a_link_4d_gave_the_move_back_for_is_read_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The credit synced first and moved the jar, the jar's leg came next and 4d linked it, giving
    the move back (900). The wallet's leg typed after that frees the jar's leg, and the credit moves
    the jar again: 800, as when both legs came before the run. Main: 900."""
    await _accounts(db_session)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    hand = await _typed(client, "pot", -100.0, _D + timedelta(days=1))
    await _run(db_session)
    assert await _link(db_session, hand) == "bank_in"
    assert await _balance(db_session, "pot") == 900.0
    await _typed(client, "wallet", 100.0, _D + timedelta(days=1))
    for _ in range(2):
        await _run(db_session)
        assert await _link(db_session, hand) is None
        assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (800.0, 1100.0)


# THE READ OF LEGS IN GROWS WITH HISTORY (#2965, item 4). The rule read every leg in typed by hand
# from the oldest leg out it looked at on, and a cash move it holds back never links, so that oldest
# leg stays: a year on, each run read a year of the wallet's legs. It now reads only the legs in of a
# leg out's amount within four days of that leg, and decides as before.


@pytest.mark.parametrize("ranges_per_read", [100, 1], ids=["one-read", "a-read-per-range"])
async def test_the_read_of_legs_in_stays_near_each_leg_out(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, ranges_per_read: int
) -> None:
    """A cash move and a jar's leg linked to its credit, both a year back, then a wallet leg in of
    each amount half a year on, near no leg out, and today a cash move beside a bank transfer. No
    read of legs in returns the two in between, and every account reads what main reads, whether
    the ranges near the legs out come in one read or in several."""
    from app.services import transfer_matcher

    monkeypatch.setattr(transfer_matcher, "_RANGES_PER_READ", ranges_per_read, raising=False)
    read_in: set[str] = set()
    hand_legs = transfer_matcher._hand_legs_out

    async def recorded(*args: object, **kwargs: object) -> dict[tuple[str | None, int], list[Transaction]]:
        legs = await hand_legs(*args, **kwargs)
        if kwargs.get("incoming"):
            read_in.update(leg.id for rows in legs.values() for leg in rows)
        return legs

    monkeypatch.setattr(transfer_matcher, "_hand_legs_out", recorded)
    await _accounts(db_session)
    year_back, half_year_back = _D - timedelta(days=365), _D - timedelta(days=180)
    held = await _typed(client, "pot", -100.0, year_back)
    held_in = await _typed(client, "wallet", 100.0, year_back)
    linked = await _typed(client, "pot", -50.0, year_back)
    await _bank(db_session, "bank_old", 50.0, cp_iban=IBAN_POT, cp_name="Holiday jar", day=year_back)
    await _run(db_session)
    assert await _link(db_session, linked) == "bank_old"
    between = {
        await _typed(client, "wallet", 100.0, half_year_back),
        await _typed(client, "wallet", 50.0, half_year_back),
    }
    hand = await _typed(client, "pot", -100.0)
    await _typed(client, "wallet", 100.0)
    await _bank(db_session, "bank_in", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    read_in.clear()
    await _run(db_session)

    assert held_in in read_in
    assert not read_in & between
    assert (await _link(db_session, held), await _link(db_session, hand)) == (None, None)
    assert await _link(db_session, linked) == "bank_old"
    assert await _link(db_session, "bank_in") is None
    assert (await _balance(db_session, "pot"), await _balance(db_session, "wallet")) == (650.0, 1350.0)
