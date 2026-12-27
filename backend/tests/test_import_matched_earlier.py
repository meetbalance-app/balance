"""An import says how much of what it wrote was already here — and refuses to say more (#774).

WHY A REPORT AND NOT A CONSTRAINT, measured on a 12,828-row ledger: the natural key (account,
date, amount, description, IBAN) collides in 47 groups over 107 rows. 21 of those are internal
transfers, which are supposed to exist twice, and the remaining 26 all share one ``created_at`` —
one statement listing the same payment twice, which the bank's own ledger really did move twice.
Not one of the 47 is a row a unique index should refuse, and building that index on a copy of that
database fails outright.

So the useful thing an import can do is COUNT, and the whole design is in what it declines to
count. These tests pin that boundary from both sides: a match against an earlier run is reported,
and a match inside the same run is not — because the second is the ordinary shape of a real repeat
and reporting it would turn the number into an accusation.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.duplicate_pairs import count_rows_matching_earlier

IBAN = "NL91ABNA0417164300"

#: Two runs, an hour apart. `created_at` is a database default no import path sets by hand, so
#: these stand in for the wall clock of two separate imports.
FIRST_RUN = datetime(2026, 6, 1, 10, 0, 0)
SECOND_RUN = datetime(2026, 6, 1, 11, 0, 0)


async def _account(db: AsyncSession) -> Account:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(
            id="acc_matched_earlier", name="Import", iban="NL01BANK0000000021", balance=0.0
        )
        db.add(account)
        await db.flush()
    return account


async def _row(
    db: AsyncSession,
    account: Account,
    txn_id: str,
    *,
    written_at: datetime,
    day: date = date(2026, 5, 12),
    amount: float = -18.40,
    description: str | None = "Naam: Kiosk | Omschrijving: Koffie",
    iban: str | None = IBAN,
    is_internal_transfer: bool = False,
    duplicate_of_id: str | None = None,
) -> Transaction:
    """One row, with its insert moment stated rather than defaulted.

    `created_at` carries a server default, so a test that let it default would write every row in
    one indistinguishable moment and could not tell the two cases below apart at all.
    """
    txn = Transaction(
        id=txn_id,
        account_id=account.id,
        booking_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name="Kiosk",
        counterparty_iban=iban,
        description=description,
        is_internal_transfer=is_internal_transfer,
        duplicate_of_id=duplicate_of_id,
        created_at=written_at,
        updated_at=written_at,
    )
    db.add(txn)
    await db.flush()
    return txn


@pytest.mark.asyncio
async def test_a_row_that_repeats_an_earlier_run_is_counted(db_session: AsyncSession) -> None:
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_first", written_at=FIRST_RUN)
    await _row(db_session, account, "imp_stmt_second", written_at=SECOND_RUN)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_second"}) == 1


@pytest.mark.asyncio
async def test_two_rows_from_the_SAME_run_are_not_counted(db_session: AsyncSession) -> None:
    """The boundary, and the reason the tool built on this rule refuses to act without it.

    One statement can list the same payment twice, and then the bank's own ledger moved twice.
    On the ledger this rule was measured against, every one of the 26 non-transfer collisions was
    of exactly that kind — so counting them would report a real payment as an accident.
    """
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_a", written_at=SECOND_RUN)
    await _row(db_session, account, "imp_stmt_b", written_at=SECOND_RUN)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_a", "imp_stmt_b"}) == 0


@pytest.mark.asyncio
async def test_the_comparison_only_looks_backwards(db_session: AsyncSession) -> None:
    """Asking about the OLDER row finds nothing, even though the pair exists.

    Same two rows as the first test, asked from the other end. If this returned 1 the count would
    double whenever both rows happened to be in the set, and an import would report rows it did
    not write.
    """
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_old", written_at=FIRST_RUN)
    await _row(db_session, account, "imp_stmt_new", written_at=SECOND_RUN)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_old"}) == 0


@pytest.mark.asyncio
async def test_an_internal_transfer_is_never_counted(db_session: AsyncSession) -> None:
    """21 of the 47 measured collisions were these, and they are supposed to exist twice."""
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_t1", written_at=FIRST_RUN, is_internal_transfer=True)
    await _row(db_session, account, "imp_stmt_t2", written_at=SECOND_RUN, is_internal_transfer=True)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_t2"}) == 0


@pytest.mark.asyncio
async def test_a_row_already_merged_by_hand_is_not_counted_again(db_session: AsyncSession) -> None:
    """A reader who has already dealt with a pair should not be told about it on every import."""
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_keep", written_at=FIRST_RUN)
    await _row(
        db_session,
        account,
        "imp_stmt_hidden",
        written_at=SECOND_RUN,
        duplicate_of_id="imp_stmt_keep",
    )

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_hidden"}) == 0


@pytest.mark.asyncio
async def test_a_different_payment_on_the_same_day_is_not_a_repeat(db_session: AsyncSession) -> None:
    """The predicate has to be able to say no, or the count is just the size of the import."""
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_x", written_at=FIRST_RUN)
    await _row(
        db_session,
        account,
        "imp_stmt_y",
        written_at=SECOND_RUN,
        amount=-93.10,
        description="Naam: Kiosk | Omschrijving: Krant",
    )

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_y"}) == 0


@pytest.mark.asyncio
async def test_a_row_matching_three_older_rows_counts_once(db_session: AsyncSession) -> None:
    """Rows, not pairs. A reader has one row to decide about, however many it resembles."""
    account = await _account(db_session)
    for n, day in enumerate((date(2026, 5, 12), date(2026, 5, 12), date(2026, 5, 13))):
        await _row(db_session, account, f"imp_stmt_old{n}", written_at=FIRST_RUN, day=day)
    await _row(db_session, account, "imp_stmt_fresh", written_at=SECOND_RUN)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_fresh"}) == 1


@pytest.mark.asyncio
async def test_nothing_written_asks_the_database_nothing(db_session: AsyncSession) -> None:
    await _account(db_session)
    assert await count_rows_matching_earlier(db_session, set()) == 0


@pytest.mark.asyncio
async def test_a_correction_of_a_cent_still_counts(db_session: AsyncSession) -> None:
    """The tolerance band is the endpoint's, and it is why this is a shared rule rather than a
    second one: a pending -> settled correction shifts the amount and is still one payment.

    ONE cent, not two, and the reason is worth writing down. The band is `<= 0.02` on a Float
    column (money is Float by design, ADR-0003), so AT the boundary the answer depends on the
    values rather than on the difference. Measured in SQLite:

        abs(-18.40 - -18.42) = 0.020000000000003126   -> outside the band
        abs(-12.50 - -12.52) = 0.019999999999999574   -> inside it

    Both are "two cents". A test pinned to that edge would pass or fail on the fixture's decimals
    and would be read as a defect in this rule the first time someone changed an amount. This is
    not something to repair here — no rounding on a money path without an ADR — but it IS a reason
    to test a cent inside the band instead of exactly on it.
    """
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_p", written_at=FIRST_RUN, amount=-18.40)
    await _row(db_session, account, "imp_stmt_s", written_at=SECOND_RUN, amount=-18.41)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_s"}) == 1


@pytest.mark.asyncio
async def test_a_day_apart_counts_only_when_the_iban_is_known(db_session: AsyncSession) -> None:
    """Both halves of the predicate's `or`, so a change to either is visible here."""
    account = await _account(db_session)
    later = date(2026, 5, 13)

    await _row(db_session, account, "imp_stmt_iban_old", written_at=FIRST_RUN)
    await _row(db_session, account, "imp_stmt_iban_new", written_at=SECOND_RUN, day=later)

    await _row(db_session, account, "imp_stmt_name_old", written_at=FIRST_RUN, iban=None)
    await _row(
        db_session, account, "imp_stmt_name_new", written_at=SECOND_RUN, iban=None, day=later
    )

    # IBAN known on both sides: a day's drift is allowed.
    assert await count_rows_matching_earlier(db_session, {"imp_stmt_iban_new"}) == 1
    # Name only: the booking date has to be exact.
    assert await count_rows_matching_earlier(db_session, {"imp_stmt_name_new"}) == 0


@pytest.mark.asyncio
async def test_a_second_identical_purchase_in_a_fuller_file_is_not_counted(db_session: AsyncSession) -> None:
    """#2115: one older row answers for one new row. An earlier run wrote one coffee; a fuller file
    carries the same coffee twice, one of them a second purchase: one row was here, not two."""
    account = await _account(db_session)
    await _row(db_session, account, "imp_stmt_coffee_old", written_at=FIRST_RUN, amount=-3.50)
    for n in (1, 2):
        await _row(db_session, account, f"imp_stmt_coffee_new{n}", written_at=SECOND_RUN, amount=-3.50)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_coffee_new1", "imp_stmt_coffee_new2"}) == 1


@pytest.mark.asyncio
async def test_each_older_row_answers_for_one_new_row_whatever_order_they_are_read_in(
    db_session: AsyncSession,
) -> None:
    """Two older rows a cent apart and two new ones: the new row at -3.52 resembles only the older
    -3.51, the one at -3.50 both. Each finds an older row of its own only when the -3.50 row takes
    the -3.49, so the count is 2 however the pairs come back."""
    account = await _account(db_session)
    for txn_id, amount in (("imp_stmt_band_old_a", -3.49), ("imp_stmt_band_old_b", -3.51)):
        await _row(db_session, account, txn_id, written_at=FIRST_RUN, amount=amount)
    for txn_id, amount in (("imp_stmt_band_new_a", -3.50), ("imp_stmt_band_new_b", -3.52)):
        await _row(db_session, account, txn_id, written_at=SECOND_RUN, amount=amount)

    assert await count_rows_matching_earlier(db_session, {"imp_stmt_band_new_a", "imp_stmt_band_new_b"}) == 2
