"""The local parser reads the period in the reader's language (#2168, item 6).

#2147 gave `resolve_period` each language's "last N months", but `parse_question_local` set the
locale to English before it called `resolve_period`, so a Dutch reader's "de afgelopen 2 maanden" was
read as this month in the app. The intents stay English on purpose; the period is now read in the
reader's language, and the Dutch number words count too: "twee maanden" was read as three, the
lexicon's "de afgelopen 3 maanden" matching on its longer words alone.

A Dutch question reaches an answer through the named thing (a shop, a category), which is found in
any language; the intents themselves are English only, so a Dutch question with no name in it is
not understood by the local parser, before this change and after it. The clock reads 12 October
2026; each case marked so was red on the code before the change.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 10, 12)


async def _a_shop(db: AsyncSession) -> None:
    db.add(Account(id="acc_2168_nl", iban="NL91ABNA0000021685", name="Betaal 2168", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add(Transaction(id="t2168_nl", account_id="acc_2168_nl", booking_date=date(2026, 9, 20),
                       value_date=date(2026, 9, 20), amount=-40.0, currency="EUR",
                       counterparty_name="Albert Heijn", is_internal_transfer=False))
    await db.commit()


@pytest.mark.parametrize(("question", "date_from", "label"), [
    # Red before: both read as this month.
    ("hoeveel heb ik de afgelopen 2 maanden bij albert heijn uitgegeven", date(2026, 9, 1), "custom"),
    ("hoeveel heb ik vorige maand bij albert heijn uitgegeven", date(2026, 9, 1), "last_month"),
    # Red before: read as this month; with the locale alone, as three months.
    ("hoeveel heb ik de afgelopen twee maanden bij albert heijn uitgegeven", date(2026, 9, 1), "custom"),
    ("hoeveel heb ik de afgelopen vijf maanden bij albert heijn uitgegeven", date(2026, 6, 1), "custom"),
    ("hoeveel heb ik de afgelopen drie maanden bij albert heijn uitgegeven", date(2026, 8, 1), "last_3_months"),
])
async def test_a_dutch_period_is_read_in_dutch(
    db_session: AsyncSession, question: str, date_from: date, label: str
) -> None:
    await _a_shop(db_session)

    query = await assistant.parse_question_local(db_session, question, locale="nl", today=TODAY)

    assert query is not None
    assert (query.intent, query.entity) == ("spend_at_merchant", "Albert Heijn")
    assert (query.date_from, query.period_label) == (date_from, label)


async def test_an_english_period_still_reads_in_english(db_session: AsyncSession) -> None:
    query = await assistant.parse_question_local(
        db_session, "how much did I spend in the last two months", locale="nl", today=TODAY
    )

    assert query is not None
    assert (query.intent, query.date_from, query.period_label) == ("expense_total", date(2026, 9, 1), "custom")


async def test_the_intents_stay_english(db_session: AsyncSession) -> None:
    """The lexicon's Dutch intent phrases are not read: a Dutch question with no name is not understood."""
    query = await assistant.parse_question_local(
        db_session, "hoeveel heb ik de afgelopen 2 maanden uitgegeven", locale="nl", today=TODAY
    )

    assert query is None


async def test_a_dutch_number_word_counts_its_months() -> None:
    """Red before: three months, from the lexicon's "de afgelopen 3 maanden" on its longer words."""
    assert assistant.resolve_period("de afgelopen twee maanden", "nl", TODAY) == (date(2026, 9, 1), TODAY, "custom")
