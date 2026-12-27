"""The report builder computes in `Money` from end to end (#1849, ADR-0045, plan #1811 slice S5).

Every dataset hands its cells a `Money` or an `Unrounded` (`_money_cell`), whose figure the row
sends as a number and whose exact value the totals and the extremes add and compare; the
statements, the money flow and the statement of net worth add `Money`; the conversion is the one
read of `exact_figures.conversion`; the formula is exact arithmetic (the owner's D5); the recurring
blocks read the detector's exact figures; and the years block leaves the payload as numbers. Run
with EUR and with USD as the base where a database is read.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, Unrounded, from_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import report_planner
from app.services.report_planner import (
    _UNROUNDED,
    _dataset_for_widget,
    _metric_extremes,
    _metric_totals,
    _money_cell,
    _safe_eval_formula,
    _statement_row,
)
from tests.conftest import USD_QUOTE, BaseCurrency

_LAST = today_local().replace(day=1) - timedelta(days=1)
_FIRST = _LAST.replace(day=1)


def _money(text: str, currency: str) -> Money:
    return Money(Decimal(text), currency)


# ── The cell, the totals and the extremes ───────────────────────────────────────────────────────


@pytest.mark.parametrize("currency", ["EUR", "USD", "JPY"])
def test_a_cell_holds_money_and_refuses_a_float(currency: str) -> None:
    """The float branch rounded to two decimals whatever the base: a yen figure got cents."""
    row: dict[str, Any] = {}
    figure = from_minor(1234, currency)
    _money_cell(row, "expense", figure)
    assert row["expense"] == float(figure.amount)
    assert row[_UNROUNDED] == {"expense": figure}
    with pytest.raises(TypeError):
        _money_cell({}, "expense", 12.345)


@pytest.mark.parametrize("currency", ["EUR", "USD"])
def test_the_totals_are_money_added_unrounded_and_rounded_once(currency: str) -> None:
    """Her G2 in `Money`: three thirds of a thousand print as 333.33 and total 1000.00; a count
    stays a whole number."""
    rows: list[dict[str, Any]] = []
    for text in ("333.33333333", "333.33333333", "333.33333334"):
        row: dict[str, Any] = {"transaction_count": 2}
        _money_cell(row, "amount", Unrounded(Decimal(text), currency))
        rows.append(row)
    assert [row["amount"] for row in rows] == [333.33, 333.33, 333.33]
    assert _metric_totals(rows, ["amount", "transaction_count"]) == {
        "amount": _money("1000.00", currency),
        "transaction_count": 6,
    }


@pytest.mark.parametrize("currency", ["EUR", "USD"])
def test_the_largest_row_is_named_with_its_figure_in_money(currency: str) -> None:
    rows: list[dict[str, Any]] = []
    for name, text in (("Rent", "-900.00"), ("Food", "350.50"), ("Fun", "12.00")):
        row: dict[str, Any] = {"category": name}
        _money_cell(row, "net", _money(text, currency))
        rows.append(row)
    assert _metric_extremes(rows, ["category"], ["net"]) == {
        "net": {"category": "Rent", "value": _money("-900.00", currency)}
    }


@pytest.mark.parametrize("currency", ["EUR", "USD"])
def test_a_statement_row_withholds_its_change_with_its_previous(currency: str) -> None:
    """A previous period nobody could convert was NaN in the row, and so was the change."""
    row = _statement_row("income", "line", "Salary", _money("100.00", currency), None)
    assert (row["amount"], row["previous"], row["delta"], row["delta_pct"]) == (100.0, None, None, None)
    assert row[_UNROUNDED] == {"amount": _money("100.00", currency)}
    measured = _statement_row(
        "income", "line", "Salary", _money("110.00", currency), _money("80.00", currency)
    )
    assert (measured["previous"], measured["delta"], measured["delta_pct"]) == (80.0, 30.0, 37.5)


# ── The formula: exact arithmetic, the owner's D5 ───────────────────────────────────────────────


def test_the_formula_rounds_its_exact_result_once_half_away_from_zero() -> None:
    """2.00025 is the double 2.000249999…, which the float rounded down to 2.0002."""
    assert _safe_eval_formula("2.00025", {}) == Decimal("2.0003")
    assert _safe_eval_formula("0.00045", {}) == Decimal("0.0005")
    assert _safe_eval_formula("round(2.5) + round(-2.5)", {}) == 0
    assert _safe_eval_formula("round(2.5)", {}) == 3
    assert _safe_eval_formula("income / 3", {"income": _money("100.00", "EUR")}) == Decimal("33.3333")


def test_a_power_takes_a_whole_exponent_and_a_withheld_variable_withholds_the_result() -> None:
    assert _safe_eval_formula("2 ** 10", {}) == 1024
    assert _safe_eval_formula("2 ** -2", {}) == Decimal("0.25")
    with pytest.raises(ValueError, match="whole"):
        _safe_eval_formula("2 ** 0.5", {})
    with pytest.raises(ValueError):
        _safe_eval_formula("10 ** 100000", {})
    assert _safe_eval_formula("income * 2", {"income": None}) is None
    assert _safe_eval_formula("expense * 2", {"income": None, "expense": 3}) == 6


# ── The datasets, on both bases ─────────────────────────────────────────────────────────────────


async def _seed(db: AsyncSession, *extra: object) -> None:
    db.add_all([
        ExchangeRate(currency="USD", rate=1.0 / float(USD_QUOTE), quote=str(USD_QUOTE), source="ecb"),
        ExchangeRate(currency="JPY", rate=1.0 / 160.0, quote="160", source="ecb"),
        Account(id="acc_rbe", iban="NL00RBEA0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_rbe_jpy", iban="NL00RBEA0000000002", name="Yen", balance=0.0,
                currency="JPY", is_active=True, is_manual=False, is_own_account=True),
        Category(id="cat_rbe_pay", name="Pay RBE"),
        Category(id="cat_rbe_food", name="Food RBE"),
        Category(id="cat_rbe_fun", name="Fun RBE"),
        *extra,
    ])
    await db.flush()


def _booking(tid: str, account: str, amount: float, currency: str, category: str) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=_FIRST + timedelta(days=1), amount=amount,
        currency=currency, category_id=category, is_internal_transfer=False,
    )


async def test_the_money_flow_spreads_each_side_over_its_categories(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """V8 on the flow: each side's total over its categories is converted once and spread, so the
    legs add up to the hub. 20 yen are 0.125 euros, each category rounded up to 0.13 on its own and
    the hub said 0.26 of spending where its 40 yen are 0.25; in dollars 0.16 twice for 0.31."""
    await _seed(db_session)
    db_session.add_all([
        _booking("rbe_pay", "acc_rbe", 1000.0, "EUR", "cat_rbe_pay"),
        _booking("rbe_food", "acc_rbe_jpy", -20.0, "JPY", "cat_rbe_food"),
        _booking("rbe_fun", "acc_rbe_jpy", -20.0, "JPY", "cat_rbe_fun"),
    ])
    await db_session.commit()

    flows = await _dataset_for_widget(
        db=db_session, datasource_key="money_flow", from_date=_FIRST, to_date=_LAST,
        dimensions=["source", "target"], metrics=["amount"], merged_filters={},
    )
    legs = sorted(Decimal(repr(f["amount"])) for f in flows if f["target"] in ("Food RBE", "Fun RBE"))
    spent = {"EUR": ["0.12", "0.13"], "USD": ["0.15", "0.16"]}[base_currency.code]
    assert legs == [Decimal(text) for text in spent]
    hub_in = sum(Decimal(repr(f["amount"])) for f in flows if f["target"] == "Income")
    hub_out = sum(Decimal(repr(f["amount"])) for f in flows if f["source"] == "Income")
    assert hub_in == hub_out


async def test_a_rate_that_is_no_quote_withholds_the_statement_line(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The statements read the one conversion (`exact_figures.conversion`): a rate typed as euros
    per unit is neither an ECB quote nor a coin's price, and is withheld where the float rates
    converted at it."""
    await _seed(
        db_session,
        ExchangeRate(currency="CHF", rate=0.9, source="manual"),
        Account(id="acc_rbe_chf", iban="NL00RBEA0000000003", name="Alps", balance=0.0,
                currency="CHF", is_active=True, is_manual=False, is_own_account=True),
    )
    db_session.add_all([
        _booking("rbe_pay", "acc_rbe", 1000.0, "EUR", "cat_rbe_pay"),
        _booking("rbe_chf", "acc_rbe_chf", -100.0, "CHF", "cat_rbe_fun"),
    ])
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss", from_date=_FIRST, to_date=_LAST,
        dimensions=["line"], metrics=["amount"], merged_filters={"compare_to": "none"},
    )
    lines = {(row["group"], row["label"]): row["amount"] for row in rows}
    assert lines[("result", "Fun RBE")] is None
    assert lines[("result", "Net result")] is None
    assert lines[("income", "Pay RBE")] == base_currency.of(1000.0)


async def test_the_statement_of_net_worth_keeps_a_withheld_broker_balance_withheld(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(
        db_session,
        Account(id="acc_rbe_broker", iban="NL00RBEA0000000004", name="Broker", balance=100.0,
                currency="CHF", is_active=True, is_manual=True, manual_account_kind="broker"),
    )
    await db_session.commit()
    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    lines = dict(sheet["asset_lines"])
    assert "Broker cash" in lines and lines["Broker cash"] is None
    assert lines["Cash & bank"] == from_minor(0, base_currency.code)
    assert sheet["total_assets"] is None


async def test_the_net_worth_series_reads_the_exact_figure(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """The history hands each day exactly (`figure`) beside its float view (`value`)."""
    from app.services import net_worth_history
    from app.services.net_worth_history import NetWorthDay

    await _seed(db_session)
    await db_session.commit()
    day = _FIRST + timedelta(days=3)

    async def _series(*_args: object, **_kwargs: object) -> list[NetWorthDay]:
        return [NetWorthDay(day=day, as_of=day, computed=False, unknown_legs=(),
                            figure=_money("2.00", base_currency.code))]

    monkeypatch.setattr(net_worth_history, "net_worth_series", _series)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="net_worth_history", from_date=_FIRST, to_date=_LAST,
        dimensions=["month"], metrics=["net_worth"], merged_filters={},
    )
    assert [row["net_worth"] for row in rows] == [2.0]


async def test_the_recurring_blocks_read_the_detectors_exact_figures(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    from app.services.recurring_expenses import ExpenseFigures

    base = base_currency.code
    group = SimpleNamespace(
        label="Gym", category_name="Sport", category_id=None, cadence="monthly",
        key_kind="merchant", key_value="Gym", is_fixed_cost=True, is_subscription=False,
        payments=((_FIRST + timedelta(days=1), _money("9.99", base)),), first_date=_FIRST, occurrences=1,
        monthly_equivalent=1.0, annual_cost=12.0, last_amount=1.0, average_amount=1.0,
        figures=ExpenseFigures(
            average=_money("9.99", base), last=_money("9.99", base),
            monthly_equivalent=_money("9.99", base), annual_cost=_money("119.88", base),
            monthly_equivalent_year_ago=None,
        ),
    )

    async def _detected(*_args: object, **_kwargs: object) -> list[object]:
        return [group]

    monkeypatch.setattr(report_planner, "detect_recurring_expenses", _detected)
    (row,) = await _dataset_for_widget(
        db=db_session, datasource_key="fixed_costs", from_date=_FIRST, to_date=_LAST,
        dimensions=["item"], metrics=["monthly_equivalent", "annual_cost", "amount"],
        merged_filters={},
    )
    assert (row["monthly_equivalent"], row["annual_cost"], row["amount"]) == (9.99, 119.88, 9.99)


async def test_the_formula_row_carries_four_decimals_and_whole_counts(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    db_session.add(_booking("rbe_pay", "acc_rbe", 100.0, "EUR", "cat_rbe_pay"))
    await db_session.commit()
    (row,) = await _dataset_for_widget(
        db=db_session, datasource_key="formula", from_date=_FIRST, to_date=_LAST,
        dimensions=["line"], metrics=["value"], merged_filters={"formula": "income / 3"},
    )
    assert row["income"] == base_currency.of(100.0)
    # 100.00 / 3 and 125.00 / 3, to four decimals, a half away from zero.
    assert row["value"] == {"EUR": 33.3333, "USD": 41.6667}[base_currency.code]
    assert row["transactions"] == 1 and isinstance(row["transactions"], int)


async def test_the_years_block_leaves_the_payload_as_numbers(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """A stored run is JSON: a `Money` the years table hands on goes out as its number."""
    from app.services import insights_years

    async def _years(*_args: object, **_kwargs: object) -> dict[str, Any]:
        return {"all_rows": [{"id": "y"}], "figure": _money("12.30", base_currency.code)}

    monkeypatch.setattr(insights_years, "build_years", _years)
    payload = await report_planner.build_report_render_payload(
        db=db_session,
        config_json={"widgets": [{"id": "w_years", "type": "years_table",
                                  "datasource": {"key": "insights_years", "filters": {"lens": "year"}}}]},
        from_date=_FIRST, to_date=_LAST, runtime_filters={},
    )
    years = payload["resolved_widgets"][0]["years"]
    assert years["figure"] == 12.3 and isinstance(years["figure"], float)


def test_a_drilldown_amount_is_money_on_the_wire() -> None:
    from pydantic import ValidationError

    from app.schemas.report_template import ReportDrilldownRow

    row = ReportDrilldownRow(
        id="t", booking_date=date(2026, 1, 1), amount=_money("1.234", "KWD"), currency="KWD",
        is_internal_transfer=False,
    )
    assert row.model_dump(mode="json")["amount"] == 1.234
    with pytest.raises(ValidationError):
        ReportDrilldownRow(
            id="t", booking_date=date(2026, 1, 1), amount=1.5, currency="EUR",
            is_internal_transfer=False,
        )


# ── The repair round: refusals fail alone, withheld legs, and lines that add up (V8) ────────────


def test_a_nested_power_is_refused_before_it_is_computed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The exponent was capped at 1000 and the base was not: ((9**999)**999)**999 is a number of
    some three billion bits, which held the event loop for hours. The size is judged before the
    power is taken: every power the evaluator asks for is weighed here before it is computed, so a
    power past the bit limit fails the test at once instead of being taken."""
    asked: list[int] = []
    take = Fraction.__pow__

    def weighed(base: Fraction, power: object, *rest: object) -> object:
        if isinstance(power, int):
            bits = max(base.numerator.bit_length(), base.denominator.bit_length()) * abs(power)
            asked.append(bits)
            assert bits <= report_planner._FORMULA_MAX_BITS, f"a power of {bits} bits was taken"
        return take(base, power, *rest)

    monkeypatch.setattr(Fraction, "__pow__", weighed)
    with pytest.raises(ValueError, match="too large"):
        _safe_eval_formula("(9 ** 999) ** 999", {})
    with pytest.raises(ValueError, match="too large"):
        _safe_eval_formula("((9 ** 999) ** 999) ** 999", {})
    assert _safe_eval_formula("(2 ** 10) ** 3 / 2 ** 30", {}) == 1
    assert asked, "the evaluator took no power through Fraction, so nothing was weighed"


@pytest.mark.parametrize(
    ("formula", "sentence"),
    [
        ("income +", "could not be read"),
        ("(income", "could not be read"),
        ("1" * 5000, "could not be read"),
        ("-" * 5000 + "1", "nests too deeply"),
        ("2 ** 0.5", "a power takes a whole exponent, at most 1000"),
        ("((9 ** 999) ** 999) ** 999", "too large"),
        ("9 ** 999", "too large"),
        ("unknown_var * 2", "unknown variable 'unknown_var'"),
    ],
    ids=["syntax", "bracket", "long-literal", "deep", "root", "nested-power", "past-a-double", "unknown"],
)
async def test_a_refused_formula_fails_alone_with_its_own_sentence(
    db_session: AsyncSession, base_currency: BaseCurrency, formula: str, sentence: str
) -> None:
    """#731: a block that cannot be answered says why ON the block, and its neighbours draw. A
    syntax error escaped as a SyntaxError (a 500 for the whole report) and a refusal was swallowed
    into a dash with nothing to say why."""
    await _seed(db_session)
    db_session.add(_booking("rbe_pay", "acc_rbe", 100.0, "EUR", "cat_rbe_pay"))
    await db_session.commit()

    def _kpi(widget_id: str, text: str) -> dict[str, Any]:
        return {"id": widget_id, "type": "kpi", "datasource": {
            "key": "formula", "dimensions": ["line"], "metrics": ["value"],
            "filters": {"formula": text, "label": widget_id}}}

    payload = await report_planner.build_report_render_payload(
        db=db_session,
        config_json={"widgets": [_kpi("w_bad", formula), _kpi("w_good", "income")]},
        from_date=_FIRST, to_date=_LAST, runtime_filters={},
    )
    (refusal,) = [w for w in payload["warnings"] if w.endswith("(widget_id=w_bad)")]
    assert sentence in refusal
    good = {w["widget_id"]: w for w in payload["resolved_widgets"]}["w_good"]
    assert good["dataset"][0]["value"] == base_currency.of(100.0)


async def test_a_formula_with_a_syntax_error_is_no_server_error(client: Any) -> None:
    body = {
        "from_date": _FIRST.isoformat(), "to_date": _LAST.isoformat(), "locale": "en",
        "runtime_filters": {},
        "config_json": {
            "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
            "widgets": [{"id": "w1", "type": "kpi", "datasource": {
                "key": "formula", "dimensions": ["line"], "metrics": ["value"],
                "filters": {"formula": "income +", "label": "Broken"}}}],
        },
    }
    resp = await client.post("/api/v1/reports/preview", json=body)
    assert resp.status_code == 200, resp.text
    assert any(w.endswith("(widget_id=w1)") for w in resp.json()["warnings"])


async def _seed_unquoted_franc(db: AsyncSession, *extra: object) -> None:
    """A franc rate typed by hand, which is neither an ECB quote nor a coin's price: withheld."""
    await _seed(
        db,
        ExchangeRate(currency="CHF", rate=0.9, source="manual"),
        Account(id="acc_rbe_chf", iban="NL00RBEA0000000003", name="Alps", balance=0.0,
                currency="CHF", is_active=True, is_manual=False, is_own_account=True),
        *extra,
    )


async def test_the_money_flow_prints_no_leftover_when_a_leg_is_withheld(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """1000 in and 900 francs of rent without a quote: the flow drew Income -> Retained 1000, a hub
    that balanced only because the rent was left off it."""
    await _seed_unquoted_franc(db_session)
    db_session.add_all([
        _booking("rbe_pay", "acc_rbe", 1000.0, "EUR", "cat_rbe_pay"),
        _booking("rbe_rent", "acc_rbe_chf", -900.0, "CHF", "cat_rbe_fun"),
    ])
    await db_session.commit()
    flows = await _dataset_for_widget(
        db=db_session, datasource_key="money_flow", from_date=_FIRST, to_date=_LAST,
        dimensions=["source", "target"], metrics=["amount"], merged_filters={},
    )
    # No leftover; the rent's leg stands without a figure, marking what the flow left off (#2008).
    assert [(f["source"], f["target"]) for f in flows] == [("Pay RBE", "Income"), ("Income", "Fun RBE")]
    assert flows[1]["amount"] is None


@pytest.mark.parametrize(("kind", "label"), [("card", "Cards in credit"), ("debt", "Loan accounts in credit")])
async def test_a_card_or_loan_in_credit_without_a_quote_is_withheld_not_dropped(
    db_session: AsyncSession, base_currency: BaseCurrency, kind: str, label: str
) -> None:
    """EUR 1000 and a franc card standing 250 in credit: the line vanished and Total assets said
    1000 beside a withheld net worth."""
    await _seed(
        db_session,
        Account(id="acc_rbe_held", iban="NL00RBEA0000000005", name="Held", balance=1000.0,
                currency=base_currency.code, is_active=True, is_manual=True,
                manual_account_kind="checking"),
        Account(id="acc_rbe_credit", iban="NL00RBEA0000000006", name="Credit", balance=250.0,
                currency="CHF", is_active=True, is_manual=True, manual_account_kind=kind),
    )
    await db_session.commit()
    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    lines = dict(sheet["asset_lines"])
    assert label in lines and lines[label] is None
    assert sheet["total_assets"] is None


async def test_the_cash_flow_statement_lists_a_withheld_category_and_withholds_its_net(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The withheld category was filtered out of its section, which then printed its net from the
    lines that were left: Net operating 1000 beside a withheld Net cash flow."""
    await _seed_unquoted_franc(db_session)
    db_session.add_all([
        _booking("rbe_pay", "acc_rbe", 1000.0, "EUR", "cat_rbe_pay"),
        _booking("rbe_chf", "acc_rbe_chf", -100.0, "CHF", "cat_rbe_fun"),
    ])
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="cashflow_statement", from_date=_FIRST, to_date=_LAST,
        dimensions=["line"], metrics=["amount"], merged_filters={"compare_to": "none"},
    )
    lines = {(row["group"], row["kind"], row["label"]): row["amount"] for row in rows}
    assert lines[("operating", "line", "Fun RBE")] is None
    assert lines[("operating", "total", "Net operating cash flow")] is None
    assert lines[("result", "total", "Net cash flow")] is None
    assert lines[("operating", "line", "Pay RBE")] == base_currency.of(1000.0)


def _drawn(payload: dict[str, Any], metric: str) -> tuple[list[Decimal], Decimal]:
    (widget,) = payload["resolved_widgets"]
    lines = [Decimal(repr(row[metric])) for row in widget["dataset"]]
    return lines, Decimal(repr(widget["question"]["totals"][metric]))


async def _render(db: AsyncSession, key: str, dimensions: list[str], metric: str,
                  from_date: date = _FIRST) -> dict[str, Any]:
    return await report_planner.build_report_render_payload(
        db=db,
        config_json={"widgets": [{"id": "w", "type": "table", "datasource": {
            "key": key, "dimensions": dimensions, "metrics": [metric], "filters": {}}}]},
        from_date=from_date, to_date=_LAST, runtime_filters={},
    )


@pytest.mark.parametrize(
    ("key", "dimensions", "metric"),
    [("top_merchants", ["merchant"], "amount"), ("cashflow_by_category", ["category"], "expense")],
)
async def test_converted_lines_add_up_to_their_total(
    db_session: AsyncSession, base_currency: BaseCurrency, key: str, dimensions: list[str], metric: str
) -> None:
    """V8 on a table: 20 yen twice are 0.125 euros each, each line rounded up to 0.13 on its own
    beside a total of 0.25 (40 yen converted once); in dollars 0.16 twice beside 0.31. The total is
    each currency's total converted once, spread over the lines."""
    await _seed(db_session)
    for tid, category, merchant in (("rbe_a", "cat_rbe_food", "Bakery"), ("rbe_b", "cat_rbe_fun", "Cinema")):
        booking = _booking(tid, "acc_rbe_jpy", -20.0, "JPY", category)
        booking.counterparty_name = merchant
        db_session.add(booking)
    await db_session.commit()
    lines, total = _drawn(await _render(db_session, key, dimensions, metric), metric)
    assert total == {"EUR": Decimal("0.25"), "USD": Decimal("0.31")}[base_currency.code]
    assert sum(lines) == total
    assert sorted(lines) == {"EUR": [Decimal("0.12"), Decimal("0.13")],
                             "USD": [Decimal("0.15"), Decimal("0.16")]}[base_currency.code]


#: A payment and the column's total over thirteen months, per base: 7.99 of the base itself; and
#: 9.99 dollars on a euro base, 7.99 euros on a dollar one, each a month 7.992 or 9.9875 of the base.
_THIRTEEN = {
    ("EUR", "base"): (("7.99", "EUR"), "103.87"),
    ("USD", "base"): (("7.99", "USD"), "103.87"),
    ("EUR", "converted"): (("9.99", "USD"), "103.90"),
    ("USD", "converted"): (("7.99", "EUR"), "129.84"),
}


@pytest.mark.parametrize("kind", ["base", "converted"])
async def test_the_recurring_month_rows_add_up_to_their_total(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency,
    kind: str,
) -> None:
    """Thirteen payments of 7.99 in the base total 103.87; thirteen converted ones of 7.992 each
    printed 7.99 thirteen times beside the thirteen payments' total converted once, 103.90, so the
    three cents are spread over the months (and 9.9875 on a dollar base: 129.84, three cents down)."""
    (amount, currency), total = _THIRTEEN[(base_currency.code, kind)]
    payment = _money(amount, currency)
    months = [(_FIRST.replace(day=1) - timedelta(days=31 * back)).replace(day=2) for back in range(13)]
    group = SimpleNamespace(
        label="Gym", category_name="Sport", category_id=None, cadence="monthly",
        key_kind="merchant", key_value="Gym", is_fixed_cost=True, is_subscription=False,
        payments=tuple((day, payment) for day in sorted(months)), first_date=min(months),
        occurrences=13, figures=SimpleNamespace(),
    )

    async def _detected(*_args: object, **_kwargs: object) -> list[object]:
        return [group]

    monkeypatch.setattr(report_planner, "detect_recurring_expenses", _detected)
    await _seed(db_session)
    await db_session.commit()
    lines, printed = _drawn(
        await _render(db_session, "fixed_costs", ["month"], "amount", from_date=min(months)), "amount"
    )
    assert len(lines) == 13
    assert printed == Decimal(total) == sum(lines)
    assert all(abs(line * 13 - Decimal(total)) < Decimal("0.13") for line in lines)


async def test_a_budget_rows_variance_is_its_budget_less_the_actual_it_prints(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The envelopes' actual adds up to its total (V8), and each row still says budget - actual =
    variance about the figures it prints, not about the actual before the spread."""
    await _seed(
        db_session,
        Category(id="cat_rbe_bud_a", name="Envelope A RBE", monthly_budget=10.0),
        Category(id="cat_rbe_bud_b", name="Envelope B RBE", monthly_budget=10.0),
    )
    db_session.add_all([
        _booking("rbe_bud_a", "acc_rbe_jpy", -20.0, "JPY", "cat_rbe_bud_a"),
        _booking("rbe_bud_b", "acc_rbe_jpy", -20.0, "JPY", "cat_rbe_bud_b"),
    ])
    await db_session.commit()
    payload = await report_planner.build_report_render_payload(
        db=db_session,
        config_json={"widgets": [{"id": "w", "type": "table", "datasource": {
            "key": "budget_vs_actual_envelope", "dimensions": ["category"],
            "metrics": ["budget", "actual", "variance"], "filters": {}}}]},
        from_date=_FIRST, to_date=_LAST, runtime_filters={},
    )
    (widget,) = payload["resolved_widgets"]
    rows = [row for row in widget["dataset"] if str(row["category"]).endswith("RBE")]
    actual = [Decimal(repr(row["actual"])) for row in rows]
    assert sum(actual) == Decimal(repr(widget["question"]["totals"]["actual"]))
    assert sorted(actual) == {"EUR": [Decimal("0.12"), Decimal("0.13")],
                              "USD": [Decimal("0.15"), Decimal("0.16")]}[base_currency.code]
    for row in rows:
        assert Decimal(repr(row["budget"])) - Decimal(repr(row["actual"])) == Decimal(repr(row["variance"]))
