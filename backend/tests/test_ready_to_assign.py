"""What is on the accounts and not yet in an envelope — a STOCK with a peildatum (B2).

THE QUANTITY CHANGED, AND THAT IS WHY THIS FILE WAS REWRITTEN RATHER THAN EXTENDED. Until B2 this
figure was a monthly FLOW — income booked in the month, minus what was assigned, plus what the
previous close handed back, minus the overspend it charged forward. Three of those four terms were
written by the month close, and B2's whole point is that nothing reads the close any more. The
designer's ruling of 9 September 2026 replaced it:

    "Nog te verdelen is een voorraad, en een voorraad heeft een peildatum. Op de lopende maand is
    dat nu. Op een voorbije of toekomstige maand is dat de laatste dag van die maand."

and her sentence under the figure says the same thing in the reader's words: *"Van het geld op je
rekeningen zit € 3.945 in enveloppen. De rest staat hier tot je hem verdeelt."*

THE OWNER'S FORK OF 2026-08-17 IS THE THING THAT WENT. It said this figure is THIS MONTH's income
and never the whole balance, on the reasoning that a balance-wide pool pushes people into
distributing their savings. It was taken under the old engine, where "the whole balance" had no
peildatum and no envelope to sit in; under a running balance the savings are not loose — they are
in envelopes, and what is left over is exactly what is not. Owner's decision, 9 September 2026,
with the alternative measured beside it: on his own install the balance-wide reading answers
€ 425,06 and the accounts-minus-savings reading answers −€ 20.749,70.

THE INVARIANT IS THE POINT, and it is her R18: *a euro is in exactly one place — in an envelope, or
in Ready to assign; never in both, never nowhere.* It is a definition now rather than a
coincidence, so what is worth testing is that nothing BREAKS it: not a move between envelopes, not
an assignment, not a duplicate, and not a month the reader pages back to.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.figure_trace import OP_FX_RATE_MISSING
from app.services import budget_envelopes, budget_rollover, exact_figures, fx

pytestmark = pytest.mark.asyncio

_TOL = 0.005  # MONEY_EPSILON; money is Float by design (ADR-0003)


def _number(figure: Money | None) -> float | None:
    """An exact figure as a number for the tolerance comparisons below; None where it is withheld."""
    return None if figure is None else float(figure.amount)


def _month(offset: int = 0) -> str:
    """A month key relative to the month the suite is running in.

    HARD-CODED MONTHS ROT HERE IN A WAY THEY DID NOT BEFORE. The peildatum is decided by comparing
    the month against TODAY, so a fixture pinned to 2026-06 silently changes meaning from "the
    current month" to "a past month" the moment the calendar moves past it. Every month in this
    file is stated as a distance from now for that reason.
    """
    return budget_envelopes.shift_month_key(
        budget_envelopes.month_key_for_date(today_local()), offset
    )


async def _account(
    db: AsyncSession,
    *,
    balance: float,
    currency: str = "EUR",
    aid: str = "acc_rta",
    kind: str | None = "checking",
) -> Account:
    account = Account(
        id=aid, iban=f"NL91RTA{aid[-8:].rjust(8, '0')}", name="RTA", balance=balance,
        currency=currency, is_active=True, is_manual=True, is_own_account=True,
        # `balance_source` HAS TO BE A COUNTABLE ONE. `card_balance.is_unverified` refuses
        # anything outside {None, provider, transactions, user, transfers} and `measured` then
        # yields NaN, so a fixture with a made-up source withholds the whole pool and the test
        # reads as a bug in the sum rather than a bug in the fixture (#412).
        manual_account_kind=kind, balance_source="user",
    )
    db.add(account)
    await db.flush()
    return account


async def _clear_board(db: AsyncSession) -> None:
    """Leave the board empty before a test fills it.

    The test database ships twenty categories and nine of them carry a budget, so a pool measured
    against the default seed subtracts eight envelopes nobody in the test put there -- 3.900 where
    the fixture says 1.200. Every other budget is zeroed rather than the categories deleted; they
    are referenced elsewhere.
    """
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    await db.flush()


async def _category(db: AsyncSession, cid: str, *, monthly: float = 0.0) -> Category:
    category = Category(id=cid, name=cid.replace("cat_", "").title(), monthly_budget=monthly)
    db.add(category)
    await db.flush()
    return category


async def _envelope(db: AsyncSession, cid: str, month: str, *, budgeted: float) -> BudgetEnvelope:
    envelope = BudgetEnvelope(
        id=f"env_{cid}_{month}", month_key=month, category_id=cid,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    )
    db.add(envelope)
    await db.flush()
    return envelope


def _txn(tid: str, account: str, amount: float, day: date, *, currency: str = "EUR",
         category: str | None = None, internal: bool = False,
         duplicate_of: str | None = None) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=day, value_date=day,
        amount=amount, currency=currency, category_id=category,
        counterparty_name="Werkgever" if amount > 0 else "Winkel",
        is_internal_transfer=internal, duplicate_of_id=duplicate_of,
    )


async def _pool(db: AsyncSession, month: str):
    """The pool exactly as `_board` computes it — one derived walk, handed in.

    NOT A SECOND SUM. The endpoint folds the envelopes once and passes the total to the pool, which
    is what makes R18 a guarantee rather than an agreement between two sums; a test that summed
    them its own way would be testing its own arithmetic.
    """
    base = await fx.get_base_currency(db)
    derived = await budget_rollover.derived_board(db, month_key=month)
    held = [row.available for row in derived.values()]
    total = exact_figures.add(held, base)
    # THE SHORTFALL COMES OFF THE SAME WALK, for the same reason the envelopes total does: since
    # 10 September the pool reads `accounts - held - short`, and three terms that came from three
    # walks would agree by luck rather than by construction.
    zero = from_minor(0, base)
    short = exact_figures.add(
        (zero - figure for figure in held if figure is not None and figure.amount < 0), base
    )
    assert short is not None
    rta = await budget_envelopes.compute_ready_to_assign(
        db, month, envelopes_total=total, overspent_total=short, envelope_count=len(derived)
    )
    # The exact answer's figures as the floats the tolerance comparisons below read (#1849).
    figures = {
        name: _number(getattr(rta, name)) for name in ("amount", "accounts_total", "overspent_total")
    }
    return replace(rta, **figures), _number(total)


# ── the stock ─────────────────────────────────────────────────────────────────────────────────


async def test_the_pool_is_the_accounts_minus_the_envelopes(db_session: AsyncSession) -> None:
    """THE WHOLE DEFINITION. € 5.000 on the accounts, € 1.200 in envelopes, € 3.800 left."""
    await _clear_board(db_session)
    await _account(db_session, balance=5000.0)
    await _category(db_session, "cat_food", monthly=1200.0)
    await _envelope(db_session, "cat_food", _month(), budgeted=1200.0)
    await db_session.commit()

    rta, envelopes = await _pool(db_session, _month())

    assert envelopes == pytest.approx(1200.0, abs=_TOL)
    assert rta.accounts_total == pytest.approx(5000.0, abs=_TOL)
    assert rta.amount == pytest.approx(3800.0, abs=_TOL)


async def test_a_euro_is_in_exactly_one_place(db_session: AsyncSession) -> None:
    """HER R18, and since B2 it is a definition rather than a hope: the two halves add up to the
    accounts exactly, whatever is assigned where."""
    await _clear_board(db_session)
    await _account(db_session, balance=4321.55)
    await _category(db_session, "cat_a", monthly=1000.0)
    await _category(db_session, "cat_b", monthly=250.5)
    await _envelope(db_session, "cat_a", _month(), budgeted=1000.0)
    await _envelope(db_session, "cat_b", _month(), budgeted=250.5)
    await db_session.commit()

    rta, envelopes = await _pool(db_session, _month())

    assert rta.amount is not None
    assert envelopes + rta.amount == pytest.approx(4321.55, abs=_TOL)


async def test_a_move_between_envelopes_leaves_the_pool_where_it_was(
    db_session: AsyncSession,
) -> None:
    """The same euros are inside envelopes before and after, so neither side of the subtraction
    moves. Under the old flow model this held for a different reason -- the two budgeted halves
    cancelled -- and a reason that no longer applies is worth re-pinning."""
    await _clear_board(db_session)
    await _account(db_session, balance=2000.0)
    await _category(db_session, "cat_x", monthly=300.0)
    await _category(db_session, "cat_y", monthly=200.0)
    await _envelope(db_session, "cat_x", _month(), budgeted=300.0)
    await _envelope(db_session, "cat_y", _month(), budgeted=200.0)
    await db_session.commit()

    before, _ = await _pool(db_session, _month())
    await budget_envelopes.move_between_envelopes(
        db_session, month_key=_month(), from_category_id="cat_x", to_category_id="cat_y",
        amount=from_minor(12500, "EUR"),
    )
    await db_session.commit()
    after, _ = await _pool(db_session, _month())

    assert after.amount == pytest.approx(before.amount, abs=_TOL)


async def test_assigning_takes_exactly_that_much_out_of_the_pool(
    db_session: AsyncSession,
) -> None:
    """The one direction that MUST move it, and by the amount assigned and not a cent more."""
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0)
    await _category(db_session, "cat_z", monthly=100.0)
    await _envelope(db_session, "cat_z", _month(), budgeted=100.0)
    await db_session.commit()

    before, _ = await _pool(db_session, _month())
    await budget_envelopes.apply_manual_change(
        db_session, month_key=_month(), category_id="cat_z", amount=from_minor(6000, "EUR"),
        posting_type="allocate", notes=None,
    )
    await db_session.commit()
    after, _ = await _pool(db_session, _month())

    assert before.amount is not None and after.amount is not None
    assert before.amount - after.amount == pytest.approx(60.0, abs=_TOL)


async def test_a_negative_pool_is_a_real_state(db_session: AsyncSession) -> None:
    """Over-allocated is something a reader does. It arrives as a number, never clamped and never
    an error -- a `max(0.0, ...)` here is the absorber `check_nan_absorbers.py` forbids."""
    await _clear_board(db_session)
    await _account(db_session, balance=300.0)
    await _category(db_session, "cat_big", monthly=800.0)
    await _envelope(db_session, "cat_big", _month(), budgeted=800.0)
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.amount == pytest.approx(-500.0, abs=_TOL)


# ── the peildatum ─────────────────────────────────────────────────────────────────────────────


async def test_the_current_month_is_measured_now(db_session: AsyncSession) -> None:
    await _clear_board(db_session)
    await _account(db_session, balance=900.0)
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.as_of == today_local()


async def test_a_past_month_is_measured_on_its_last_day(db_session: AsyncSession) -> None:
    """AND THAT DATE HAS TO BITE. Money that came in after August ended was not there in August, so
    August's pool may not offer it. Without the peildatum the figure would be today's balance under
    a heading that says August, which is two different days in one sum."""
    await _clear_board(db_session)
    account = await _account(db_session, balance=5000.0)
    last_month = _month(-1)
    _, after_that_month = budget_envelopes.month_bounds(last_month)
    db_session.add(_txn("in_after", account.id, 1500.0, after_that_month))
    await db_session.commit()

    past, _ = await _pool(db_session, last_month)
    now, _ = await _pool(db_session, _month())

    assert past.as_of == after_that_month - timedelta(days=1)
    # 5000 on the accounts today, of which 1500 arrived after that month ended.
    assert past.accounts_total == pytest.approx(3500.0, abs=_TOL)
    assert now.accounts_total == pytest.approx(5000.0, abs=_TOL)


async def test_a_future_month_is_measured_on_its_last_day_and_that_is_today_s_money(
    db_session: AsyncSession,
) -> None:
    """A future month has no transactions to roll back over, so its stock is what is there now --
    which is exactly why her fifth sentence says a negative there is ordinary rather than wrong."""
    await _clear_board(db_session)
    await _account(db_session, balance=750.0)
    await db_session.commit()

    ahead = _month(1)
    rta, _ = await _pool(db_session, ahead)

    _, after = budget_envelopes.month_bounds(ahead)
    assert rta.as_of == after - timedelta(days=1)
    assert rta.accounts_total == pytest.approx(750.0, abs=_TOL)


async def test_an_internal_transfer_counts_in_the_roll_back(db_session: AsyncSession) -> None:
    """THE ONE PLACE IN THIS CODEBASE WHERE IT MUST. `_cashflow_spend_filters` exists to keep an
    internal transfer out of SPEND -- moving money from savings is not earning it. A BANK BALANCE
    is moved by exactly those, so the roll-back applies no such filter: both legs are counted and
    they cancel, which is the true statement about a transfer between two of your own accounts."""
    await _clear_board(db_session)
    a = await _account(db_session, balance=1000.0, aid="acc_one")
    b = await _account(db_session, balance=500.0, aid="acc_two", kind="savings")
    last_month = _month(-1)
    _, after_that_month = budget_envelopes.month_bounds(last_month)
    db_session.add_all([
        _txn("mv_out", a.id, -400.0, after_that_month, internal=True),
        _txn("mv_in", b.id, 400.0, after_that_month, internal=True),
    ])
    await db_session.commit()

    past, _ = await _pool(db_session, last_month)

    # The two legs net to zero, so last month's total is today's total: 1500.
    assert past.accounts_total == pytest.approx(1500.0, abs=_TOL)


async def test_a_hidden_duplicate_never_moved_a_balance(db_session: AsyncSession) -> None:
    """A row soft-merged onto another (ADR-0013) is not a second payment, so rolling back over it
    would invent money that was never on the account."""
    await _clear_board(db_session)
    account = await _account(db_session, balance=2000.0)
    last_month = _month(-1)
    _, after_that_month = budget_envelopes.month_bounds(last_month)
    db_session.add(_txn("real", account.id, 300.0, after_that_month))
    await db_session.flush()
    db_session.add(_txn("copy", account.id, 300.0, after_that_month, duplicate_of="real"))
    await db_session.commit()

    past, _ = await _pool(db_session, last_month)

    assert past.accounts_total == pytest.approx(1700.0, abs=_TOL)


async def test_an_inactive_account_is_in_neither_half(db_session: AsyncSession) -> None:
    """`account_balances_in_base` sums ACTIVE accounts only, so the roll-back must skip their
    transactions too -- subtracting movement from a balance that was never added is the shape of
    a figure that drifts a little more every month."""
    await _clear_board(db_session)
    live = await _account(db_session, balance=1000.0, aid="acc_live")
    dead = Account(
        id="acc_dead", iban="NL91RTAacc_dead", name="Closed", balance=9999.0, currency="EUR",
        is_active=False, is_manual=True, is_own_account=True, manual_account_kind="checking",
        balance_source="user",
    )
    db_session.add(dead)
    await db_session.flush()
    last_month = _month(-1)
    _, after_that_month = budget_envelopes.month_bounds(last_month)
    db_session.add_all([
        _txn("live_in", live.id, 100.0, after_that_month),
        _txn("dead_in", dead.id, 4444.0, after_that_month),
    ])
    await db_session.commit()

    past, _ = await _pool(db_session, last_month)

    assert past.accounts_total == pytest.approx(900.0, abs=_TOL)


async def test_a_broker_account_is_not_budget_money(db_session: AsyncSession) -> None:
    """A TRACKING ACCOUNT, IN THE ONE FLAG BALANCE ALREADY HAS. An investment account holds value, not
    money you assign this month, so it is off the total. Found by looking at the review instance:
    its seeded broker account holding EUR 8.484,66 arrived as money to assign.

    The other kinds stay in and that is the model, not an oversight: a savings account IS budget
    money here (it is the whole envelope idea), and a card's balance belongs in the total because
    it is money already spent.
    """
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0, aid="acc_bank", kind="checking")
    await _account(db_session, balance=5000.0, aid="acc_broker", kind="broker")
    await _account(db_session, balance=250.0, aid="acc_save", kind="savings")
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.accounts_total == pytest.approx(1250.0, abs=_TOL)
    assert rta.accounts == 2


async def test_the_roll_back_skips_a_broker_account_too(db_session: AsyncSession) -> None:
    """Both halves have to agree about which accounts exist, or a past month drifts by whatever
    moved on the account that is in one half and not the other."""
    await _clear_board(db_session)
    bank = await _account(db_session, balance=1000.0, aid="acc_bank", kind="checking")
    broker = await _account(db_session, balance=5000.0, aid="acc_broker", kind="broker")
    last_month = _month(-1)
    _, after_that_month = budget_envelopes.month_bounds(last_month)
    db_session.add_all([
        _txn("bank_in", bank.id, 100.0, after_that_month),
        _txn("broker_in", broker.id, 2000.0, after_that_month),
    ])
    await db_session.commit()

    past, _ = await _pool(db_session, last_month)

    assert past.accounts_total == pytest.approx(900.0, abs=_TOL)


# ── what is withheld, and what is not ─────────────────────────────────────────────────────────


async def test_an_account_in_a_currency_with_no_rate_is_withheld(
    db_session: AsyncSession,
) -> None:
    """A pool that silently under-reports the accounts tells the reader they have LESS to assign
    than they do, which is the one direction this figure must never fail in."""
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0, currency="JPY", aid="acc_jpy")
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.amount is None
    assert rta.trace.steps[0].op == OP_FX_RATE_MISSING


async def test_a_foreign_account_with_a_rate_is_converted_never_raw_added(
    db_session: AsyncSession,
) -> None:
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0, currency="EUR", aid="acc_eur")
    await _account(db_session, balance=200.0, currency="USD", aid="acc_usd")
    db_session.add(ExchangeRate(currency="USD", rate=0.5, source="manual"))
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.accounts_total == pytest.approx(1100.0, abs=_TOL)


async def test_a_withheld_envelope_total_withholds_the_pool(db_session: AsyncSession) -> None:
    """HALF OF A SUBTRACTION IS NOT AN ANSWER. When the board's spend cannot be folded the
    envelopes total is withheld, and a pool computed from the accounts alone would be a much larger
    number wearing the same name."""
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0)
    await db_session.commit()

    rta = await budget_envelopes.compute_ready_to_assign(
        db_session, _month(), envelopes_total=None, overspent_total=from_minor(0, "EUR"),
        envelope_count=0,
    )

    assert rta.amount is None


# ── the trace ─────────────────────────────────────────────────────────────────────────────────


async def test_the_trace_reconciles_to_the_figure_the_board_prints(
    db_session: AsyncSession,
) -> None:
    """Two signed steps and nothing hidden between them: the panel a reader opens has to add up to
    the number they are looking at, to the cent."""
    await _clear_board(db_session)
    await _account(db_session, balance=1234.56)
    await _category(db_session, "cat_t", monthly=333.33)
    await _envelope(db_session, "cat_t", _month(), budgeted=333.33)
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    assert rta.trace.spec_version == "ready_to_assign.v3"
    assert [step.op for step in rta.trace.steps][:2] == ["accounts", "envelopes"]
    # NO THIRD STEP WHERE NOTHING IS SHORT. A nil leg under every ordinary month would explain a
    # state the reader is not in.
    assert "overspent" not in [step.op for step in rta.trace.steps]
    assert sum(step.result or 0.0 for step in rta.trace.steps) == pytest.approx(
        rta.amount, abs=_TOL
    )


async def test_the_peildatum_travels_as_data_not_only_inside_the_sentence(
    db_session: AsyncSession,
) -> None:
    """The screen renders this step in the reader's own language, and a translated sentence cannot
    recover a value baked into another language's wording. On a past month the figure is not
    today's balance, and the panel is the only place that says so."""
    await _clear_board(db_session)
    await _account(db_session, balance=100.0)
    await db_session.commit()

    last_month = _month(-1)
    rta, _ = await _pool(db_session, last_month)

    accounts_step = next(step for step in rta.trace.steps if step.op == "accounts")
    assert accounts_step.detail == {"as_of": rta.as_of.isoformat()}


# ── an envelope in the red is not money to assign ─────────────────────────────────────────────


async def _a_red_envelope(db: AsyncSession) -> None:
    """One account, one envelope, and more spent out of it than was put in.

    Budgeted 100 against 129 spent leaves the envelope at -29 -- the designer's own figure for
    Kleding, kept so that the numbers here read against her example rather than against a fixture.
    """
    await _clear_board(db)
    await _account(db, balance=1000.0)
    await _category(db, "cat_clothing", monthly=100.0)
    await _envelope(db, "cat_clothing", _month(), budgeted=100.0)
    db.add(_txn("txn_red", "acc_rta", -129.0, today_local(), category="cat_clothing"))
    await db.commit()


async def test_a_red_envelope_does_not_raise_what_is_left_to_assign(
    db_session: AsyncSession,
) -> None:
    """HER RULING OF 10 SEPTEMBER 2026, and the whole of it in one figure.

    The money is already off the account: the balance is 1000 and 129 of it went to Clothing. What
    is left to assign is 1000 - 100 budgeted + 29 already spent past it... which is exactly the trap.
    Under the old sum the envelope's -29 lowered the envelopes total and RAISED the pool by 29, so
    the screen offered the reader 29 euro that had already left the building. Assign it and the same
    euro has been spent twice while the identity still balances.

        "Geld dat van de rekening af is wordt opnieuw aangeboden -- dat is niet een
        onnauwkeurigheid, dat is de pot die liegt over hoeveel er te verdelen valt."

    So the pool is measured against what the envelopes HOLD, floored at zero per envelope.
    """
    await _a_red_envelope(db_session)

    rta, envelopes_total = await _pool(db_session, _month())

    assert envelopes_total == pytest.approx(-29.0, abs=_TOL), "the board still reports the red"
    assert rta.overspent_total == pytest.approx(29.0, abs=_TOL)
    # 1000 on the account, nothing held, 29 short. NOT 1000 + 29.
    assert rta.amount == pytest.approx(1000.0, abs=_TOL)
    assert rta.amount == pytest.approx(
        rta.accounts_total - envelopes_total - rta.overspent_total, abs=_TOL
    )


async def test_her_identity_holds_with_its_third_term(db_session: AsyncSession) -> None:
    """`pool + what the envelopes hold + what they are short = what is on the accounts`.

    R18 used to be a two-term sum and she accepted a third on one condition -- that it is on the
    screen. This is the arithmetic half of that; `budgets-pool-card.test.tsx` is the other.
    """
    await _a_red_envelope(db_session)

    rta, envelopes_total = await _pool(db_session, _month())

    assert rta.amount is not None
    assert rta.amount + envelopes_total + rta.overspent_total == pytest.approx(
        rta.accounts_total, abs=_TOL
    )


async def test_the_shortfall_is_its_own_step_and_the_trace_still_reconciles(
    db_session: AsyncSession,
) -> None:
    """A term that moves the answer has to be visible in the panel that explains the answer."""
    await _a_red_envelope(db_session)

    rta, _ = await _pool(db_session, _month())

    steps = {step.op: step.result for step in rta.trace.steps}
    assert "overspent" in steps, "the third term is missing from the explanation it belongs to"
    assert steps["overspent"] == pytest.approx(-29.0, abs=_TOL), "signed, like the envelopes leg"
    assert sum(step.result or 0.0 for step in rta.trace.steps) == pytest.approx(
        rta.amount, abs=_TOL
    )


async def test_two_red_envelopes_are_summed_rather_than_the_worst_one_taken(
    db_session: AsyncSession,
) -> None:
    """The floor is per envelope. A surplus in one may not quietly cover a shortfall in another --
    the same rule `total_to_target` already follows, for the same reason."""
    await _clear_board(db_session)
    await _account(db_session, balance=1000.0)
    await _category(db_session, "cat_clothing", monthly=100.0)
    await _envelope(db_session, "cat_clothing", _month(), budgeted=100.0)
    # `cat_rta_*` RATHER THAN THE OBVIOUS NAMES: the test database ships twenty categories and
    # `cat_sport` is one of them, so the plain id fails on a UNIQUE constraint rather than on its
    # own assertion.
    await _category(db_session, "cat_rta_sport", monthly=50.0)
    await _envelope(db_session, "cat_rta_sport", _month(), budgeted=50.0)
    await _category(db_session, "cat_rta_saving", monthly=200.0)
    await _envelope(db_session, "cat_rta_saving", _month(), budgeted=200.0)
    db_session.add(_txn("txn_r1", "acc_rta", -129.0, today_local(), category="cat_clothing"))
    db_session.add(_txn("txn_r2", "acc_rta", -62.0, today_local(), category="cat_rta_sport"))
    await db_session.commit()

    rta, _ = await _pool(db_session, _month())

    # Clothing is 29 short and Sport 12; Saving holds 200 and covers neither.
    assert rta.overspent_total == pytest.approx(41.0, abs=_TOL)
