"""A card is a debt everywhere, not only where someone remembered — issue #410, block 3.

`manual_account_kind` was a two-value field in practice, so every consumer spelled its own question
as `!= "savings"` — and a third value joins whichever side the author had not thought about. #126
repaired that idiom in three places. These are the places it was not repaired, and each one gets a
different answer wrong:

  * the balance STATEMENT filed a card under "Cash & bank" and had no liability line to file it on,
    so `total_assets` and `total_liabilities` came out wrong in OPPOSITE directions while
    `net_worth` — computed elsewhere — stayed right. The statement did not add up and the residual
    was exactly the card;
  * the assistant contradicted itself between two answers to the same reader: `_payment_buffer`
    excludes cards, the balance answer and the account list did not;
  * the agent's wealth composition summed the card into the asset side, beside a liabilities key;
  * the low-balance alert fires on `balance < 0` — which is what a card IS — so it would have gone
    `critical` on every card, every day, forever.

Every test asserts a NUMBER a reader could act on, not a set of names: the previous file for this
issue asserted names, and would have passed with the sign inverted.
"""

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.schemas.assistant import AssistantQuery
from app.services import alerts, assistant, assistant_agent, report_planner

pytestmark = pytest.mark.asyncio


def _eur(amount: float) -> Money:
    """A euro amount of the statement, exactly: its lines are `Money` of the base (#1849)."""
    return Money(Decimal(repr(amount)), "EUR")


async def _accounts(db: AsyncSession, *, card_balance_eur: float = -250.0) -> None:
    db.add_all(
        [
            Account(
                id="chk", iban="NL01BANK0000000001", name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="sav", iban="NL01BANK0000000003", name="Spaarrekening", balance=5000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="savings",
            ),
            Account(
                id="card", iban="1c1c1c1c-1111-2222-3333-444444444444", name="ICS Visa",
                balance=card_balance_eur, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind="card",
            ),
        ]
    )
    await db.flush()



def _eur(whole: int) -> Money:
    return Money(Decimal(whole), "EUR")


def _query(intent: str, **kw) -> AssistantQuery:
    return AssistantQuery(
        intent=intent, date_from=date(2026, 1, 1), date_to=today_local(), **kw
    )


# ── The balance statement ─────────────────────────────────────────────────────────────────────
async def test_the_statement_files_a_card_as_a_debt_and_adds_up(db_session: AsyncSession) -> None:
    """THE ARITHMETIC. € 1000 + € 5000 held, € 250 owed. Cash & bank must be € 1000 — not € 750,
    which is what "cash minus a debt nobody labelled" comes to — and the € 250 must be findable on
    the liability side, where until now no account could land at all."""
    await _accounts(db_session)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    lines = dict(sheet["asset_lines"])

    assert lines["Cash & bank"] == _eur(1000.0), "a card is not cash"
    assert lines["Savings"] == _eur(5000.0)
    assert sheet["liability_kinds"].get("Credit cards") == _eur(250.0)
    assert sheet["total_assets"] == _eur(6000.0)
    assert sheet["total_liabilities"] == _eur(250.0)
    assert sheet["total_assets"] - sheet["total_liabilities"] == sheet["net_worth"]


async def test_a_settled_card_gets_no_liability_line(db_session: AsyncSession) -> None:
    """Nothing owed, nothing reported. A € 0,00 "Credit cards" row would read as a fact about a
    card rather than the absence of a debt, and rule 39 is the same statement one level up."""
    await _accounts(db_session, card_balance_eur=0.0)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)

    assert "Credit cards" not in sheet["liability_kinds"]


# ── The assistant, which was disagreeing with itself ──────────────────────────────────────────
async def test_the_balance_answer_matches_the_buffer_it_sits_beside(
    db_session: AsyncSession,
) -> None:
    """`_payment_buffer` in this very service excludes cards. Before this, "what is my balance"
    did not, so the same reader got two different answers about the same money."""
    await _accounts(db_session)

    answer = await assistant.execute_query(db_session, _query("account_balance"), source="test")

    # The available buffer since #1453: the current account, not savings and not the card.
    assert answer.value == _eur(1000), "the buffer: the current account only"


async def test_naming_the_card_still_answers_about_the_card(db_session: AsyncSession) -> None:
    """The exclusion is about what "my balance" MEANS, not about hiding an account. A reader who
    asks for the card by name is asking a different question and must get it answered."""
    await _accounts(db_session)

    answer = await assistant.execute_query(
        db_session, _query("account_balance", entity="ICS Visa"), source="test"
    )

    assert answer.value == _eur(-250)


async def test_the_account_list_keeps_the_card_but_not_in_the_total(
    db_session: AsyncSession,
) -> None:
    """A card the reader holds belongs in a list of their accounts. It does not belong in the total
    underneath, which answers "how much do I have"."""
    await _accounts(db_session)

    answer = await assistant.execute_query(db_session, _query("account_list"), source="test")

    assert {row.label for row in answer.rows} == {"Betaalrekening", "Spaarrekening", "ICS Visa"}
    amounts = {row.label: row.amount for row in answer.rows}
    assert (amounts["Betaalrekening"], amounts["Spaarrekening"]) == (_eur(1000), _eur(5000))
    # The total under the list is the available buffer, the figure "my balance" answers (#1453).
    assert answer.value == _eur(1000)


# ── The agent's wealth composition ────────────────────────────────────────────────────────────
async def test_the_wealth_composition_has_a_card_on_the_liability_side(
    db_session: AsyncSession,
) -> None:
    """This dict is handed to a MODEL. `accounts_total` sat next to `manual_liabilities_total` and
    quietly contained the negative of a debt, so the split did not describe the net worth above
    it — and a model reading a split that does not add up narrates the difference away."""
    await _accounts(db_session)

    holdings = await assistant_agent._holdings(db_session, today_local())

    # The balance statement's own lines since #1453: the card stands on the liability side.
    assets = {line["label"]: line["value"] for line in holdings["assets"]}
    liabilities = {line["label"]: line["value"] for line in holdings["liabilities"]}
    assert assets["Cash & bank"] + assets["Savings"] == _eur(6000)
    assert liabilities["Credit cards"] == _eur(250)
    assert holdings["total_assets"] - holdings["total_liabilities"] == holdings["net_worth"]


# ── The alert that would never have stopped ───────────────────────────────────────────────────
async def test_a_card_never_fires_a_low_balance_alert(db_session: AsyncSession) -> None:
    """`severity = "critical" if acc.balance < 0` — which is what a card IS. With a € 500 global
    threshold this fired on the card every single day, and an alert that is always on is an alert
    nobody reads."""
    await _accounts(db_session)

    fired = await alerts._low_balance_alerts(db_session, 500.0)

    assert [a.account_id for a in fired] == [], "the card must not raise, and neither may savings"


async def test_the_current_account_still_raises_one(db_session: AsyncSession) -> None:
    """The other half of the same guard: skipping cards must not skip the account the alert exists
    for."""
    await _accounts(db_session)
    account = await db_session.get(Account, "chk")
    assert account is not None
    account.balance = 10.0
    await db_session.flush()

    fired = await alerts._low_balance_alerts(db_session, 500.0)

    assert [a.account_id for a in fired] == ["chk"]


# ── The unestablished sign has to reach these surfaces too ────────────────────────────────────
async def test_an_unverified_card_withholds_the_statement_rather_than_filing_it(
    db_session: AsyncSession,
) -> None:
    """Block 1 refuses a positive card balance the wire never signed. That refusal has to survive
    the trip into every figure built on it — here the statement, which would otherwise print a
    confident "Credit cards € 250" for a card that might be € 250 in credit."""
    await _accounts(db_session, card_balance_eur=250.0)

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)

    assert sheet["liability_kinds"]["Credit cards"] is None
    assert sheet["net_worth"] is None


async def test_currency_exposure_withholds_the_euro_column_only(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The euro column is the one a reader compares and adds, so that is where the refusal lands.
    The native column keeps meaning "the figures standing on these accounts" — it is declared
    non-nullable, and a card row disappearing would hide the currency the card is held in."""
    await _accounts(db_session, card_balance_eur=250.0)
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/currency-exposure")

    assert response.status_code == 200, response.text
    eur_row = next(row for row in response.json() if row["currency"] == "EUR")
    assert eur_row["balance_eur"] is None, "a total containing an unestablished sign is not a total"
