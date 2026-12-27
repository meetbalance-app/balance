"""The copilot computes and answers in `Money`, in the installation's base, at one conversion (#1849,
#1850, ADR-0045).

Wave 1 left the copilot reading the board's `Money` back as floats (`model_copy(update=...)` on the
Safe-to-spend card, `_monthly_burn` and `_income_baseline` as NaN-or-float), and two of its answers
mixed two conversions: the holdings valued the top investments at the float rates beside a balance
statement at the exact quotes, and the merchant ranking (the report's exact conversion) stood beside
totals folded at the float rates. A rate typed by hand, with no ECB quote, was then valued in one line
and withheld in the next of the same answer.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, localcontext
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantAnswer, AssistantQuery, AssistantRow
from app.services import assistant, assistant_agent, copilot_digest, exact_figures
from tests.conftest import USD_QUOTE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _last_month() -> tuple[date, date]:
    first_this = today_local().replace(day=1)
    last = first_this - timedelta(days=1)
    return last.replace(day=1), last


async def _ledger(db: AsyncSession) -> tuple[date, date]:
    first, last = _last_month()
    db.add_all([
        ExchangeRate(currency="USD", rate=1.0 / float(USD_QUOTE), quote=str(USD_QUOTE), source="ecb"),
        Account(id="acc_im_eur", iban="NL00AIMO0000000001", name="Pay", balance=1500.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_im_usd", iban="NL00AIMO0000000002", name="Dollars", balance=800.0,
                currency="USD", is_active=True, is_manual=False, is_own_account=True),
    ])
    db.add_all([
        Transaction(id=f"txn_im_{n}", account_id=acc, booking_date=first + timedelta(days=n),
                    value_date=first + timedelta(days=n), amount=amount, currency=cur,
                    category_id="cat_groceries", counterparty_name=f"Shop {n}")
        for n, acc, amount, cur in ((1, "acc_im_eur", -40.10, "EUR"), (2, "acc_im_usd", -25.55, "USD"))
    ])
    await db.commit()
    return first, last


async def _ask(db: AsyncSession, intent: str, first: date, last: date):
    query = AssistantQuery(intent=intent, date_from=first, date_to=last, period_label="custom")
    return await assistant.execute_query(db, query, source="test")


async def test_an_answer_is_money_in_the_base(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    first, last = await _ledger(db_session)
    spent = await _ask(db_session, "expense_total", first, last)
    assert spent.currency == base_currency.code
    assert isinstance(spent.value, Money) and spent.value.currency == base_currency.code
    top = await _ask(db_session, "top_categories", first, last)
    assert all(isinstance(row.amount, Money) for row in top.rows)
    # A count stays a count, a share a share: only an amount is money.
    count = await _ask(db_session, "transaction_count", first, last)
    assert count.value == 2 and not isinstance(count.value, Money)


async def test_the_board_is_read_as_the_money_it_is(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    await _ledger(db_session)
    card = await assistant._safe_to_spend_card(db_session)
    assert isinstance(card.buffer, Money) and card.buffer.currency == base_currency.code
    burn = await assistant._monthly_burn(db_session)
    income = await assistant._income_baseline(db_session)
    assert all(figure is None or isinstance(figure, Money) for figure in (burn, income))


async def _a_typed_rate(db: AsyncSession) -> None:
    """A franc account, a franc holding and a franc payment, the franc's rate typed by hand: no quote."""
    first, _last = _last_month()
    db.add_all([
        ExchangeRate(currency="CHF", rate=0.9, source="manual"),
        Account(id="acc_im_chf", iban="CH00AIMO0000000003", name="Franken", balance=1000.0,
                currency="CHF", is_active=True, is_manual=False, is_own_account=True),
        Investment(id="inv_im_chf", name="Swiss fund", kind="etf", current_value=500.0, currency="CHF", is_active=True),
        Transaction(id="txn_im_chf", account_id="acc_im_chf", booking_date=first + timedelta(days=3),
                    value_date=first + timedelta(days=3), amount=-60.0, currency="CHF",
                    category_id="cat_groceries", counterparty_name="Migros"),
    ])
    await db.commit()


async def test_a_typed_rate_is_withheld_in_every_line_of_the_holdings(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    await _a_typed_rate(db_session)
    holdings = await assistant_agent._holdings(db_session, today_local())
    assert holdings["net_worth"] is None
    fund = next(item for item in holdings["top_investments"] if item["name"] == "Swiss fund")
    assert fund["value"] is None, "valued at the typed rate beside a statement that withholds it"


async def test_a_typed_rate_is_withheld_in_the_merchants_and_the_totals_alike(db_session: AsyncSession) -> None:
    first, last = await _ledger(db_session)
    await _a_typed_rate(db_session)
    merchants = await _ask(db_session, "top_merchants", first, last)
    spent = await _ask(db_session, "expense_total", first, last)
    migros = next(row for row in merchants.rows if row.label == "Migros")
    assert migros.amount is None
    assert spent.value is None, "the merchant is withheld, so the total it is part of is too"
    assert "CHF" in spent.unconvertible_currencies


async def test_an_action_stores_the_amount_on_the_bases_grid(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_im_goal", iban="NL00AIMO0000000004", name="Spaar", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.commit()
    ok, message = await assistant_agent.execute_action(
        db_session, "set_savings_goal", {"account": "Spaar", "target_amount": 1234.5}
    )
    assert ok, message
    assert "€1,234.50" in message
    rounded, said = await assistant_agent.execute_action(
        db_session, "set_savings_goal", {"account": "Spaar", "target_amount": 10.005}
    )
    assert rounded and "€10.01" in said, said
    goal = await db_session.get(Account, "acc_im_goal")
    assert goal is not None and goal.savings_goal == pytest.approx(10.01)


async def test_a_budget_the_model_proposes_is_kept_on_the_grid_and_a_refusal_says_why(
    db_session: AsyncSession,
) -> None:
    """The category route takes any figure and keeps its rounding, so a confirmed budget of 333.333
    is 333.33, not a refusal; what is refused names its reason, not a missing category."""
    ok, message = await assistant_agent.execute_action(
        db_session, "set_category_budget", {"category": "Boodschappen", "monthly_amount": 333.333}
    )
    assert ok and "€333.33" in message, message
    category = await db_session.get(Category, "cat_groceries")
    assert category is not None and category.monthly_budget == pytest.approx(333.33)
    for amount, reason in (("lots", "not a number"), (-5, "negative"), (1e16, "fifteen digits")):
        refused, why = await assistant_agent.execute_action(
            db_session, "set_category_budget", {"category": "Boodschappen", "monthly_amount": amount}
        )
        assert not refused and reason in why and "Missing" not in why, why
    refused, why = await assistant_agent.execute_action(db_session, "set_category_budget", {"monthly_amount": 12})
    assert not refused and why == "Missing category."


async def test_the_brief_says_a_withheld_total_in_words(db_session: AsyncSession) -> None:
    today = today_local()
    db_session.add_all([
        Account(id="acc_im_jpy", iban="JP00AIMO0000000005", name="Yen", balance=1000.0,
                currency="JPY", is_active=True, is_manual=False, is_own_account=True),
        Transaction(id="txn_im_jpy", account_id="acc_im_jpy", booking_date=today, value_date=today,
                    amount=-5000.0, currency="JPY", counterparty_name="Tokyo"),
    ])
    await db_session.commit()
    brief = await assistant_agent._recent_brief(db_session, today, share_transactions=False)
    assert "spending not measured" in brief and "nan" not in brief


@pytest.mark.parametrize(
    ("value", "base", "stored"),
    [
        (1234, "JPY", "1234"),
        (1234.5, "JPY", "1235"),
        (1.234, "KWD", "1.234"),
        (1.2345, "KWD", "1.235"),
        (12.3, "EUR", "12.30"),
        (-12.345, "EUR", None),
        (-5, "EUR", None),
        (True, "EUR", None),
        ("12", "EUR", None),
        (float("nan"), "EUR", None),
        (1e12, "EUR", "1000000000000.00"),
        (1e12, "KWD", None),
    ],
)
async def test_an_amount_the_model_writes_is_put_on_the_bases_grid(value: object, base: str, stored: str | None) -> None:
    """An action's amount is read as the digits the model wrote and put on the base's grid with the
    money core's rounding, as the routes it stands in for keep theirs (a category's budget takes any
    figure, #1870); what is no number, below zero or past reach is refused with its reason."""
    figure = assistant_agent._storable_amount(value, base)
    assert (format(figure.amount, "f") if isinstance(figure, Money) else None) == stored
    assert isinstance(figure, Money) or (isinstance(figure, str) and figure)


async def test_a_sentence_writes_the_amount_with_its_own_currency() -> None:
    """One formatter for every amount the copilot writes: the sign where it names one currency only,
    else the code; whole units in the brief and the digest; a withheld figure in words."""
    assert assistant.amount_text(Money(Decimal("1234.5"), "USD")) == "$1,234.50"
    assert assistant.amount_text(Money(Decimal("1234"), "JPY"), whole=True) == "JPY 1,234"
    assert assistant.amount_text(Money(Decimal("1.234"), "KWD")) == "KWD 1.234"
    assert assistant.amount_text(Money(Decimal("-1425"), "EUR"), whole=True) == "€-1,425"
    assert assistant.amount_text(None) == "not measured"


async def test_a_whole_amount_rounds_half_away_from_zero_whatever_the_context() -> None:
    """The brief, the digest and a push title write whole units by the money core's rule: €1,000.50 is
    €1,001, as it is under any decimal context the thread happens to hold."""
    for rounding in (ROUND_HALF_EVEN, ROUND_DOWN):
        with localcontext() as context:
            context.rounding = rounding
            assert assistant.amount_text(Money(Decimal("1000.50"), "EUR"), whole=True) == "€1,001"
            assert assistant.amount_text(Money(Decimal("-1000.50"), "EUR"), whole=True) == "€-1,001"
            assert assistant.amount_text(Money(Decimal("2.500"), "KWD"), whole=True) == "KWD 3"


# ── one conversion per answer: the board's answers (A) ─────────────────────────────────────────


async def _francs_on_the_board(db: AsyncSession) -> None:
    """Five hundred francs of groceries this month, at the hand-typed franc rate, past the budget."""
    await _a_typed_rate(db)
    today = today_local()
    db.add(Transaction(id="txn_im_chf_now", account_id="acc_im_chf", booking_date=today, value_date=today,
                       amount=-500.0, currency="CHF", category_id="cat_groceries", counterparty_name="Coop"))
    await db.commit()


@pytest.mark.parametrize(
    ("intent", "entity"),
    [("budget_status", None), ("remaining_budget", None), ("remaining_budget", "Boodschappen"),
     ("save_tips", None), ("spend_by_category", "Boodschappen")],
)
async def test_the_board_answers_withhold_what_the_conversion_withholds(
    db_session: AsyncSession, intent: str, entity: str | None
) -> None:
    """The board converts at the float rates, which value a rate typed without a quote; the answers
    read from it withhold that currency and name it, as the category's own spend does."""
    await _ledger(db_session)
    await _francs_on_the_board(db_session)
    today = today_local()
    query = AssistantQuery(intent=intent, entity=entity, date_from=today.replace(day=1), date_to=today,
                           period_label="this_month")
    answer = await assistant.execute_query(db_session, query, source="test")
    assert answer.value is None, f"{intent}: {answer.value!r} values the franc the conversion withholds"
    assert "CHF" in answer.unconvertible_currencies


# ── what an answer may hold (C) ─────────────────────────────────────────────────────────────────


async def test_an_amount_in_an_answer_is_money_and_a_count_a_number() -> None:
    eur = Money(Decimal("12.50"), "EUR")
    with pytest.raises(ValidationError):
        AssistantRow(label="Groceries", amount=12.5)
    with pytest.raises(ValidationError):
        AssistantRow(label="Groceries", amount=eur, unit="percent")
    with pytest.raises(ValidationError):
        AssistantAnswer(understood=True, intent="expense_total", currency="EUR", value=12.5)
    with pytest.raises(ValidationError):
        AssistantAnswer(understood=True, intent="expense_total", currency="USD", value=eur)
    with pytest.raises(ValidationError):
        AssistantAnswer(understood=True, intent="savings_rate", currency="EUR", value=eur)
    assert AssistantRow(label="Groceries", amount=40.0, unit="percent").amount == 40.0
    assert AssistantAnswer(understood=True, intent="transaction_count", currency="EUR", value=3).value == 3
    assert AssistantAnswer(understood=True, intent="expense_total", currency="EUR", value=eur).value == eur


async def test_an_amount_a_double_cannot_carry_is_refused_not_sent_as_an_object() -> None:
    huge = Money(Decimal("12345678901234567.89"), "EUR")
    answer = AssistantAnswer(understood=True, intent="expense_total", currency="EUR", value=huge)
    with pytest.raises(PydanticSerializationError):
        answer.model_dump_json()


async def test_a_stored_answer_reads_its_amounts_back_as_money() -> None:
    stored = {
        "understood": True, "intent": "top_merchants", "currency": "USD", "value": 412.55,
        "rows": [{"label": "Shop", "amount": 412.55, "unit": None}, {"label": "Unknown", "amount": None}],
        "series": [{"label": "2026-09", "value": 12.3}], "kind": "breakdown",
    }
    answer = AssistantAnswer.from_stored(stored)
    assert answer.value == Money(Decimal("412.55"), "USD")
    assert [row.amount for row in answer.rows] == [Money(Decimal("412.55"), "USD"), None]
    assert answer.series[0].value == Money(Decimal("12.30"), "USD")
    rate = AssistantAnswer.from_stored({"understood": True, "intent": "savings_rate", "currency": "EUR", "value": 23.5})
    assert rate.value == 23.5
    assert json.loads(answer.model_dump_json())["value"] == 412.55


# ── a withheld member is named (E) ──────────────────────────────────────────────────────────────


async def test_a_withheld_net_worth_trend_names_the_currency(db_session: AsyncSession) -> None:
    first, last = await _ledger(db_session)
    await _a_typed_rate(db_session)
    trend = await _ask(db_session, "net_worth_trend", first, last)
    assert trend.value is None and "CHF" in trend.unconvertible_currencies


async def test_a_withheld_mover_withholds_the_biggest_change(db_session: AsyncSession) -> None:
    """Last month's groceries hold francs at a typed rate: the change cannot be ranked, and the answer
    says so where it said the biggest change was nothing at all."""
    first, last = await _ledger(db_session)
    await _a_typed_rate(db_session)
    # A row on last month's 1st: the ledger reached that month whole, so only the franc withholds it (#2147).
    db_session.add(Transaction(id="txn_im_first", account_id="acc_im_eur", booking_date=first, value_date=first,
                               amount=-1.0, currency="EUR", category_id="cat_dining", counterparty_name="Shop first"))
    await db_session.commit()
    change = await _ask(db_session, "biggest_change", first, last)
    assert change.value is None and "CHF" in change.unconvertible_currencies


async def _six_of_each(db: AsyncSession) -> tuple[date, date]:
    """Five shops in groceries and five in other categories, five payers in euros and one in francs,
    so every ranking's top five leaves the franc member out."""
    first, last = await _ledger(db)
    await _a_typed_rate(db)
    day = first + timedelta(days=5)
    others = ("cat_dining", "cat_transport", "cat_health", "cat_entertainment", "cat_shopping")
    rows = [
        *((f"txn_im_g{n}", -100.0 - n, "cat_groceries", f"Grocer {n}") for n in range(5)),
        *((f"txn_im_o{n}", -200.0 - n, cat, f"Store {n}") for n, cat in enumerate(others)),
        *((f"txn_im_p{n}", 500.0 + n, "cat_income_other", f"Payer {n}") for n in range(5)),
    ]
    db.add_all([
        Transaction(id=tid, account_id="acc_im_eur", booking_date=day, value_date=day, amount=amount,
                    currency="EUR", category_id=cat, counterparty_name=name)
        for tid, amount, cat, name in rows
    ])
    db.add(Transaction(id="txn_im_chf_in", account_id="acc_im_chf", booking_date=day, value_date=day,
                       amount=20.0, currency="CHF", category_id="cat_income_other", counterparty_name="Zurich AG"))
    await db.commit()
    return first, last


@pytest.mark.parametrize(
    ("intent", "entity"),
    [("top_categories", None), ("top_merchants", None), ("income_sources", None),
     ("largest_merchant_in_category", "Boodschappen")],
)
async def test_a_ranking_names_the_currency_of_a_member_its_top_five_leaves_out(
    db_session: AsyncSession, intent: str, entity: str | None
) -> None:
    first, last = await _six_of_each(db_session)
    query = AssistantQuery(intent=intent, entity=entity, date_from=first, date_to=last, period_label="custom")
    answer = await assistant.execute_query(db_session, query, source="test")
    assert len(answer.rows) == 5 and all(isinstance(row.amount, Money) for row in answer.rows), answer.rows
    assert "CHF" in answer.unconvertible_currencies


# ── a percentage is not money (F), a threshold means the same money on every base (H) ───────────


async def _a_base(db: AsyncSession, code: str, quote: str) -> None:
    db.add_all([AppSetting(key="BASE_CURRENCY", value=code),
                ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")])
    await db.commit()


async def test_compare_rounds_only_amounts_onto_the_bases_grid(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a yen base a savings rate of 23.5 % against 21.4 % stays those figures, where the compare tool
    put both on whole yen (24 against 21)."""
    await _a_base(db_session, "JPY", "160")
    # A ledger that reaches last year: the tool refuses a period before the first whole month (#2108).
    since = date(today_local().year - 2, 1, 1)
    db_session.add(Account(id="acc_im_jpy", iban="NL00AIMO0000000003", name="Yen", balance=0.0,
                           currency="JPY", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add(Transaction(id="txn_im_since", account_id="acc_im_jpy", booking_date=since, value_date=since,
                               amount=-1000.0, currency="JPY", category_id="cat_groceries",
                               counterparty_name="Shop since"))
    await db_session.commit()
    values = iter([23.5, 21.4])

    async def answer(_db: AsyncSession, query: AssistantQuery, *, source: str) -> AssistantAnswer:
        return AssistantAnswer(understood=True, intent=query.intent, currency="JPY", value=next(values))

    monkeypatch.setattr("app.services.assistant.execute_query", answer)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: ("openai", "k", "m"))
    call = {"tool": "compare", "args": {"intent": "savings_rate", "period_a": "last_month", "period_b": "last_year"}}
    scripted = iter([json.dumps(call), json.dumps({"final": {"reply": "Done."}})])
    sent: list[list[dict[str, str]]] = []

    async def provider(*_args: Any, **kwargs: Any) -> str:
        sent.append([dict(m) for m in kwargs["messages"]])
        return next(scripted)

    monkeypatch.setattr("app.services.llm_providers.chat_completion", provider)
    await assistant_agent.run_agent(db_session, [{"role": "user", "content": "Did I save more?"}], "en")
    result = next(m["content"] for m in sent[-1] if m["content"].startswith("TOOL_RESULT: "))
    comparison = json.loads(result.removeprefix("TOOL_RESULT: "))
    assert (comparison["a"]["value"], comparison["b"]["value"], comparison["delta"]) == (23.5, 21.4, 2.1)


@pytest.mark.parametrize(
    ("code", "quote", "floor"),
    [("EUR", None, "10.00"), ("USD", "1.17", "10.00"), ("GBP", "0.85", "10.00"), ("JPY", "160", "1000"),
     ("KRW", "1500", "10000"), ("KWD", None, "10.000"), ("HUF", "400", "10000")],
)
async def test_a_threshold_is_the_same_money_on_every_base(
    db_session: AsyncSession, code: str, quote: str | None, floor: str
) -> None:
    if code != "EUR":
        db_session.add(AppSetting(key="BASE_CURRENCY", value=code))
        if quote is not None:
            db_session.add(ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb"))
        await db_session.commit()
    threshold = assistant.base_threshold(10, await exact_figures.conversion(db_session))
    assert threshold == Money(Decimal(floor), code)


async def test_a_digest_mover_on_a_yen_base_moved_more_than_small_change(db_session: AsyncSession) -> None:
    """Ten yen is not a move worth naming: on a yen base the floor is a thousand, the same money as
    ten euros to within the nearest power of ten. The ledger begins a month back, so it reaches the
    week the movers are set against (#1983)."""
    await _a_base(db_session, "JPY", "160")
    today = today_local()
    begun = today - timedelta(days=30)
    db_session.add_all([
        Account(id="acc_im_yen", iban="JP00AIMO0000000006", name="Yen", balance=100000.0,
                currency="JPY", is_active=True, is_manual=False, is_own_account=True),
        Transaction(id="txn_im_y0", account_id="acc_im_yen", booking_date=begun, value_date=begun,
                    amount=-1.0, currency="JPY"),
        Transaction(id="txn_im_y1", account_id="acc_im_yen", booking_date=today, value_date=today,
                    amount=-500.0, currency="JPY", category_id="cat_groceries", counterparty_name="Lawson"),
        Transaction(id="txn_im_y2", account_id="acc_im_yen", booking_date=today, value_date=today,
                    amount=-1500.0, currency="JPY", category_id="cat_dining", counterparty_name="Sushi"),
    ])
    await db_session.commit()
    digest = await copilot_digest.build_digest(db_session, period="week")
    assert [mover["category"] for mover in digest.facts["movers"]] == ["Eten & Drinken"]


async def test_a_rise_on_a_chip_is_the_same_money_on_every_base(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fifty yen a month more is six hundred a year: under the floor on a yen base, where it raised a
    chip; a euro and a half a month more still does on a euro base."""

    def rising(code: str, before: str, after: str) -> list[Any]:
        figures = SimpleNamespace(monthly_equivalent=Money(Decimal(after), code),
                                  monthly_equivalent_year_ago=Money(Decimal(before), code))
        return [SimpleNamespace(is_active=True, figures=figures, label="Netflix")]

    async def chips(code: str, before: str, after: str) -> list[str]:
        async def detect(_db: AsyncSession, **_kwargs: Any) -> list[Any]:
            return rising(code, before, after)

        monkeypatch.setattr(assistant, "detect_recurring_expenses", detect)
        return [chip.intent for chip in await assistant.dynamic_suggestions(db_session, today_local())]

    assert "recurring_rise" in await chips("EUR", "10.00", "11.50")
    await _a_base(db_session, "JPY", "160")
    assert "recurring_rise" not in await chips("JPY", "1000", "1050")
    assert "recurring_rise" in await chips("JPY", "1000", "1150")


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


async def test_the_runway_after_a_purchase_rounds_as_the_card_does(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """3,250 over 1,000 is 3.25 months: 3.3 by the card's rule, where a float's round gave 3.2."""
    card = SimpleNamespace(buffer=_eur("3300"), monthly_burn=_eur("1000"), safe_to_spend=_eur("2000"),
                           upcoming_bills=_eur("1300"), card_balances_due=_eur("0"))

    async def the_card(_db: AsyncSession) -> Any:
        return card

    async def income(_db: AsyncSession) -> Money:
        return _eur("2500")

    monkeypatch.setattr(assistant, "_safe_to_spend_card", the_card)
    monkeypatch.setattr(assistant, "_income_baseline", income)
    verdict = await assistant_agent._affordability(db_session, amount=Decimal(50), recurring=False, today=today_local())
    assert verdict["runway_months_after"] == 3.3


async def test_an_insight_goes_to_the_model_with_the_currency_of_its_figures(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """An insight's `unit` "eur" means an amount in the base (#1850, D4); the tool names that base, so
    a dollar figure is not read as euros."""
    from app.schemas.insight_feed import Insight

    found = Insight(id="large:1", kind="large_unusual", severity="notice", title="A large payment",
                    detail="A payment of 400 stands out.", metric=400.0, unit="eur", score=1.0,
                    as_of=today_local(), base_currency=base_currency.code)

    async def detect(_db: AsyncSession, **_kwargs: Any) -> list[Insight]:
        return [found]

    monkeypatch.setattr("app.services.insights.detect_insights", detect)
    items = await assistant_agent._insights(db_session, today_local(), {}, share_transactions=True)
    assert [(item["unit"], item["currency"]) for item in items] == [("eur", base_currency.code)]
