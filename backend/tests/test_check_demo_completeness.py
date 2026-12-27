"""The demo's list of tables left empty on purpose only shrinks, and that is now measured (#1594).

"Only shrinks" was a sentence in `check_demo_completeness.py`, and the list grew from 20 to 22 with
every check green: an entry is exactly how a red run is made to pass. The names are pinned in the
gate; these cases drive its own `judge()` with row counts, no seeder needed. The screens built on
the rows (#1588) are judged the same way, `judge_derived()` over readings made by hand with one fault
each; the seeded demo's own reading is `test_the_demo_fills_the_screens_built_on_its_rows.py`. A row
after today is refused (#1927), and both households pass built on three days of a month.
"""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import pytest
import time_machine

from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.services import demo_data
from scripts import check_demo_completeness as gate


def _counts(**rows: int) -> dict[str, int]:
    """Every listed table empty, as the seeder leaves them, plus the tables named here."""
    return {**dict.fromkeys(gate.EMPTY_BY_DESIGN, 0), **rows}


def test_the_list_as_pinned_passes() -> None:
    counts = _counts(transactions=12)
    assert gate.judge(counts, set(counts)) == []


def test_a_new_entry_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # The shape of the hole: an empty table, and an entry that turns its red run green.
    monkeypatch.setitem(gate.EMPTY_BY_DESIGN, "transactions", "nobody seeds it yet")
    counts = _counts(transactions=0)
    found = gate.judge(counts, set(counts))
    assert [f for f in found if f.startswith("transactions:")] == [
        "transactions: a new EMPTY_BY_DESIGN entry — the list only shrinks; seed it in app/services/demo_data.py"
    ]


def test_a_name_that_left_the_list_leaves_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(gate.EMPTY_BY_DESIGN, "api_keys")
    counts = _counts(api_keys=1)
    found = gate.judge(counts, set(counts))
    assert any(f.startswith("api_keys: left EMPTY_BY_DESIGN") for f in found), found


# ── The screens built on the rows (#1588) ─────────────────────────────────────────────────────


def _derived(**changes: object) -> gate.Derived:
    """A demo whose screens are right: three moments a month apart, the last one today's and live."""
    right = gate.Derived(
        today=date(2026, 9, 26),
        moments=(
            (date(2026, 7, 31), 250_000.0),
            (date(2026, 8, 31), 251_500.0),
            (date(2026, 9, 26), 252_300.0),
        ),
        live=252_300.0,
        questions=5,
        duplicate_pairs=1,
        goals_with_pace=1,
        rows_ahead=0,
    )
    return dataclasses.replace(right, **changes)


def test_a_demo_whose_screens_are_right_passes() -> None:
    assert gate.judge_derived(_derived()) == []


@pytest.mark.parametrize(
    ("changes", "starts"),
    [
        # The running month's moment on its last day, four days after today: the seed of #1588.
        (
            {"moments": ((date(2026, 7, 31), 250_000.0), (date(2026, 8, 31), 251_500.0), (date(2026, 9, 30), 252_300.0))},
            "net_worth_snapshots: 1 moment(s) after today",
        ),
        # Moments without the house and the holdings, beside a live figure that has them.
        ({"live": 452_300.0}, "net_worth_snapshots: the last moment and the live figure"),
        # And a last moment that has them where the one before did not: the jump itself.
        (
            {"moments": ((date(2026, 7, 31), 30_000.0), (date(2026, 8, 31), 31_500.0), (date(2026, 9, 26), 252_300.0))},
            "net_worth_snapshots: the last two moments",
        ),
        ({"live": None}, "net worth: the live figure is withheld"),
        ({"moments": ((date(2026, 9, 26), 252_300.0),)}, "net_worth_snapshots: fewer than two moments"),
        # Every row filed: the question screen opens on its closing card.
        ({"questions": 0}, "questions: none to ask"),
        ({"duplicate_pairs": 0}, "duplicates: no pair"),
        # Every goal reached, or none with a date: no pace on the card.
        ({"goals_with_pace": 0}, "savings goals: none with a pace"),
        # A bill booked on its day later this month: Safe to spend counted it twice (#1927).
        ({"rows_ahead": 3}, "transactions: 3 row(s) after today"),
    ],
)
def test_each_screen_built_on_the_rows_is_judged(changes: dict[str, object], starts: str) -> None:
    found = gate.judge_derived(_derived(**changes))
    assert len(found) == 1 and found[0].startswith(starts), found


# ── The American household (#1872) ────────────────────────────────────────────────────────────


def test_the_american_household_is_judged_and_a_missing_screen_there_is_red(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The gate seeds both households. With the rows the engine held back taken out of the American
    one, its question screen has nothing to ask while the Dutch one still does: the run is red, and
    says which household."""
    from app.services import demo_household_us

    monkeypatch.setattr(demo_household_us, "_HELD", ())
    monkeypatch.setattr("sys.argv", ["check_demo_completeness.py"])
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "app/services/demo_household_us.py" in err and "questions: none to ask" in err, err
    assert "app/services/demo_data.py) leaves" not in err, err


def test_the_american_list_excuses_the_american_household_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its tables are empty by the designer's list of the American accounts; the Dutch household
    holds a wallet and a broker, and an empty table there is still red. The list is pinned too."""
    counts = _counts(transactions=12, crypto_wallets=0, account_balance_snapshots=0)
    assert gate.judge(counts, set(counts), "us") == []
    assert gate.judge(counts, set(counts), "nl") == [
        "account_balance_snapshots: no rows, and no entry saying that is deliberate",
        "crypto_wallets: no rows, and no entry saying that is deliberate",
    ]
    monkeypatch.setitem(gate.EMPTY_IN_THE_AMERICAN_HOUSEHOLD, "transactions", "nobody seeds it yet")
    counts = _counts(transactions=0, crypto_wallets=0, account_balance_snapshots=0)
    assert gate.judge(counts, set(counts), "us") == [
        "transactions: a new EMPTY_IN_THE_AMERICAN_HOUSEHOLD entry — the list only shrinks; seed it in "
        "app/services/demo_household_us.py"
    ]


# ── No row after today (#1927) ────────────────────────────────────────────────────────────────


def test_a_row_after_today_is_red_and_names_its_household(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One bill booked tomorrow in the American household, and the run is red for it alone."""
    from sqlalchemy.orm import Session

    from app.services.demo_household_us import CHECKING_ID

    build = demo_data.build_household

    def with_a_bill_tomorrow(session: Session, household: str = "nl") -> None:
        build(session, household)
        if household == "us":
            session.add(Transaction(
                id="demo-us-tomorrow", account_id=CHECKING_ID, booking_date=today_local() + timedelta(days=1),
                amount=-52.0, currency="USD", counterparty_name="Charlotte Water", description="Water & sewer",
            ))

    monkeypatch.setattr(demo_data, "build_household", with_a_bill_tomorrow)
    monkeypatch.setattr("sys.argv", ["check_demo_completeness.py"])
    assert gate.main() == 1
    err = capsys.readouterr().err
    assert "app/services/demo_household_us.py" in err and "transactions: 1 row(s) after today" in err, err
    assert "app/services/demo_data.py) leaves" not in err, err


@pytest.mark.parametrize("day", ["2026-10-01", "2026-10-15", "2026-10-31"])
def test_both_households_pass_on_the_first_the_fifteenth_and_the_last(
    day: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["check_demo_completeness.py"])
    with time_machine.travel(f"{day} 12:00:00", tick=False):
        assert gate.main() == 0, capsys.readouterr().err
