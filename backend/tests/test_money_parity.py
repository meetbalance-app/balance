"""The parity instrument of the money conversion (#1849, plan #1811) measures what it claims.

`scripts/money_parity.py` is what every module's move onto `Money` is measured with: dump before,
convert, dump after, compare to the cent. An instrument that reads equal where the figures moved,
or that prints an amount into output the owner pastes, would pass every conversion it is shown.
So these hold it to the four things it promises, on the Dutch demo household:

- two dumps of one database are equal;
- one cent moved on one stored amount differs on the figures that read that amount, and on no
  other, and `compare` exits 1;
- `compare` prints names and verdicts, never an amount, unless asked;
- a dump measures the day it is given, whatever day it runs on.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import time_machine

from app.core.money import Money
from app.core.timezone import local_tz, today_local
from scripts.money_parity import (
    Figures,
    _sessions_on,
    compare,
    copy_database,
    dump,
    main,
    minor_units,
    seed,
)

SAVINGS = "demo-acct-emergency"


def _month(day: date, back: int = 0) -> str:
    year, month = day.year, day.month - back
    while month < 1:
        year, month = year - 1, month + 12
    return f"{year:04d}-{month:02d}"


def _noon(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), tzinfo=local_tz())


def _differing(first: dict[str, Any], second: dict[str, Any]) -> set[str]:
    _, lines = compare(first, second)
    return {line.split()[1] for line in lines if line.startswith("FAIL ")}


def _copy(source: Path, target: Path) -> Path:
    target.write_bytes(source.read_bytes())
    return target


@pytest.fixture(scope="module")
def household(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, date, dict[str, Any]]:
    """The Dutch demo household, built for the 16th of the running month, and its first dump."""
    day = today_local().replace(day=16)
    folder = tmp_path_factory.mktemp("parity")
    database = folder / "nl.db"
    assert seed("nl", database, day) == day
    return database, day, dump(database, folder / "first.json", day)


def test_two_dumps_of_one_database_are_equal_and_the_database_is_not_written(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path
) -> None:
    database, day, first = household
    before = (hashlib.sha256(database.read_bytes()).hexdigest(), database.stat().st_mtime_ns)

    second = dump(database, tmp_path / "second.json", day)

    assert (hashlib.sha256(database.read_bytes()).hexdigest(), database.stat().st_mtime_ns) == before
    assert not [p for p in database.parent.iterdir() if p.name.startswith(f"{database.name}-")]
    figures = first["figures"]
    assert not [name for name, entry in figures.items() if entry["kind"] == "error"]
    # Every section answered, on a household that has something in each.
    for section in (
        "account.", "net_worth.now", "summary.", "cashflow.", "buffer", "card_balances_due",
        "safe_to_spend", "card.", "envelopes.", "envelope.", "rollover.", "recurring.expenses.",
        "recurring.income.", "forecast.", "insights.", "insights_years.year.",
        "insights_years.month.", "report.",
    ):
        assert any(name.startswith(section) for name in figures), section
    assert compare(first, second) == (0, [f"compare: {len(figures)} figures, all equal to the cent"])
    assert second == first
    assert oct((tmp_path / "second.json").stat().st_mode & 0o777) == "0o600"


def test_a_cent_on_one_account_moves_exactly_the_figures_that_read_it(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database, day, first = household
    moved = _copy(database, tmp_path / "moved.db")
    with sqlite3.connect(moved) as connection:
        connection.execute("UPDATE accounts SET balance = balance + 0.01 WHERE id = ?", (SAVINGS,))

    second = dump(moved, tmp_path / "moved.json", day)

    month = _month(day)
    differing = _differing(first, second)
    statement_rows = {name for name in differing if name.startswith("report.balance-statement.")}
    # The savings account's cent reaches its own balance, the account totals, net worth wherever it
    # is shown for this month, the pool the budgets board assigns from, and the month forecast's net
    # worth. Not the buffer, Safe to spend or the forecast's balance (payment accounts only), not a
    # month before this one, not a flow.
    assert differing - statement_rows == {
        f"account.{SAVINGS}.balance",
        "summary.accounts_balance_savings",
        "summary.accounts_balance_total",
        "summary.net_worth_delta_month",
        "net_worth.now",
        f"net_worth.{month}",
        f"envelopes.{month}.accounts_total",
        f"envelopes.{month}.ready_to_assign",
        "forecast.current_net_worth",
        "forecast.projected_net_worth",
        f"insights.{month}.net_worth.{month}",
        f"insights.{month}.net_worth_change",
        f"report.net-worth.{month}.net_worth",
    }
    assert "report.balance-statement.total.amount" in statement_rows
    for name in differing:
        a, b = first["figures"][name], second["figures"][name]
        assert b["minor"] - a["minor"] == 1, name

    first_file, second_file = tmp_path / "a.json", tmp_path / "b.json"
    first_file.write_text(json.dumps(first))
    second_file.write_text(json.dumps(second))
    assert main(["compare", str(first_file), str(second_file)]) == 1
    assert f"FAIL account.{SAVINGS}.balance — differs" in capsys.readouterr().out
    assert main(["compare", str(first_file), str(first_file)]) == 0


def test_a_cent_on_one_booking_moves_its_month_and_the_running_balance_after_it(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path
) -> None:
    database, day, first = household
    two_back = _month(day, 2)
    moved = _copy(database, tmp_path / "moved.db")
    with sqlite3.connect(moved) as connection:
        (booking,) = connection.execute(
            "SELECT id FROM transactions WHERE category_id = 'cat_groceries' AND amount < 0 "
            "AND account_id = 'demo-acct-checking' AND duplicate_of_id IS NULL "
            "AND strftime('%Y-%m', booking_date) = ? ORDER BY booking_date, id LIMIT 1",
            (two_back,),
        ).fetchone()
        connection.execute("UPDATE transactions SET amount = amount - 0.01 WHERE id = ?", (booking,))

    differing = _differing(first, dump(moved, tmp_path / "moved.json", day))

    # Its own month's flow and the groceries envelope from that month on (a surplus rolls)...
    for name in (
        f"cashflow.{two_back}.expenses",
        f"cashflow.{two_back}.net",
        f"rollover.{two_back}.cat_groceries.spent_amount",
        f"rollover.{two_back}.cat_groceries.available",
        f"rollover.{_month(day, 1)}.cat_groceries.available",
        f"rollover.{_month(day)}.cat_groceries.available",
        f"envelope.{_month(day)}.cat_groceries.opening_balance",
        f"report.income-expense.{two_back}.expense",
    ):
        assert name in differing, name
    # ...and no other month's flow, no stored balance, no net worth: a bank account's balance is
    # the bank's, not a sum of its bookings.
    assert not {n for n in differing if n.startswith("cashflow.") and two_back not in n}
    assert not {n for n in differing if n.startswith(("account.", "net_worth.", "summary.accounts"))}


def test_a_second_dump_in_one_process_reads_its_own_database(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path
) -> None:
    """The recurring detector keeps its answer for ten minutes per day, and a frozen day never
    moves: a dump that kept it would answer for the database measured before it."""
    database, day, first = household
    moved = _copy(database, tmp_path / "moved.db")
    with sqlite3.connect(moved) as connection:
        (booking,) = connection.execute(
            "SELECT id FROM transactions WHERE category_id = 'cat_housing' AND amount < 0 "
            "AND duplicate_of_id IS NULL ORDER BY booking_date DESC, id LIMIT 1"
        ).fetchone()
        connection.execute("UPDATE transactions SET amount = amount - 0.01 WHERE id = ?", (booking,))

    differing = _differing(first, dump(moved, tmp_path / "moved.json", day))

    assert {name for name in differing if name.startswith("recurring.expenses.")}


def test_a_dump_labels_every_figure_in_the_base_of_the_database_it_measures(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path
) -> None:
    """A figure handed on as a float was labelled with the pivot (`fx.BASE_CURRENCY`, the euro)
    whatever the database's base, so on a dollar household `compare` called every figure a slice
    had moved onto `Money` "in another currency" while its minor units were equal (#1849)."""
    database, day, _ = household
    dollars = _copy(database, tmp_path / "dollars.db")
    with sqlite3.connect(dollars) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('BASE_CURRENCY', 'USD')"
        )

    document = dump(dollars, tmp_path / "dollars.json", day)

    in_the_base = {
        entry["currency"]
        for name, entry in document["figures"].items()
        if entry["kind"] == "money" and not name.startswith(("account.", "card."))
    }
    assert document["base_currency"] == "USD"
    assert in_the_base == {"USD"}


def test_compare_prints_names_and_verdicts_and_no_amount(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, first = household
    second = json.loads(json.dumps(first))
    figures = second["figures"]
    names = sorted(name for name, entry in figures.items() if "minor" in entry and entry["minor"])
    changed, withheld, dropped = names[0], names[1], names[2]
    figures[changed]["minor"] += 1
    figures[changed]["value"] = "12345.67"
    figures[withheld] = {"kind": "money", "currency": figures[withheld]["currency"], "withheld": "none"}
    del figures[dropped]
    first_file, second_file = tmp_path / "a.json", tmp_path / "b.json"
    first_file.write_text(json.dumps(first))
    second_file.write_text(json.dumps(second))

    assert main(["compare", str(first_file), str(second_file), "--all"]) == 1
    out = capsys.readouterr().out.splitlines()

    verdict = re.compile(r"(PASS [\w.\-]+|FAIL [\w.\-]+ — [a-z ,]+|compare: \d+ figures, \d+ difference\(s\))")
    assert [line for line in out if not verdict.fullmatch(line)] == []
    assert f"FAIL {changed} — differs" in out
    assert f"FAIL {withheld} — withheld in the second dump only" in out
    assert f"FAIL {dropped} — missing in the second dump" in out
    amounts = {e["value"] for e in first["figures"].values() if "minor" in e} | {"12345.67"}
    assert not [a for a in amounts if any(a in line for line in out)]

    assert main(["compare", str(first_file), str(second_file), "--show-amounts"]) == 1
    assert "-> 12345.67 " in capsys.readouterr().out


def test_the_dump_command_prints_counts_and_leaves_the_process_as_it_found_it(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database, day, first = household
    setting, silenced = os.environ.get("DATABASE_URL"), logging.root.manager.disable

    assert main(["dump", "--db", str(database), "--out", str(tmp_path / "d.json"),
                 "--today", day.isoformat(), "--workdir", str(tmp_path)]) == 0

    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    assert re.fullmatch(rf"dump: {len(first['figures'])} figures \(\d+ withheld\) for "
                        rf"{day.isoformat()} in \d+\.\d s", out[0]), out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["d.json"]  # the copy is gone
    assert (os.environ.get("DATABASE_URL"), logging.root.manager.disable) == (setting, silenced)


def test_a_dump_measures_the_day_it_is_given_on_any_real_day(
    household: tuple[Path, date, dict[str, Any]], tmp_path: Path
) -> None:
    database, day, first = household
    earlier, later = day - timedelta(days=20), day + timedelta(days=40)
    with time_machine.travel(_noon(earlier), tick=False):
        on_earlier = dump(database, tmp_path / "earlier.json", day)
    with time_machine.travel(_noon(later), tick=False):
        on_later = dump(database, tmp_path / "later.json", day)
        unfrozen = dump(database, tmp_path / "unfrozen.json")

    assert compare(first, on_earlier)[0] == 0
    assert compare(first, on_later)[0] == 0
    # The day is what makes them equal: the same database on the later day's own clock measures
    # another month, and `compare` says so for the day and for figures.
    assert unfrozen["today"] == later.isoformat()
    differing = _differing(first, unfrozen)
    assert "meta.today" in differing
    assert {name for name in differing if not name.startswith("meta.")}


def test_minor_units_round_half_away_from_zero_from_the_shortest_repr() -> None:
    assert minor_units(Decimal("0.005"), "EUR") == 1
    assert minor_units(Decimal("-0.005"), "EUR") == -1
    assert minor_units(Decimal("0.0049"), "EUR") == 0
    assert minor_units(Decimal("1.5"), "JPY") == 2
    assert minor_units(Decimal("0.0005"), "KWD") == 1

    figures = Figures()
    figures.money("float", 2.675, "EUR")  # its binary value is 2.67499..., its repr is 2.675
    figures.money("noise", 0.1 + 0.2, "EUR")
    figures.money("money", Money(Decimal("12.30"), "USD"), "EUR")
    figures.money("nan", float("nan"), "EUR")
    figures.money("none", None, "EUR")
    figures.money("infinite", float("-inf"), "EUR")
    figures.money("decimal-nan", Decimal("NaN"), "EUR")
    assert figures.entries == {
        "float": {"kind": "money", "currency": "EUR", "value": "2.675", "minor": 268},
        "noise": {"kind": "money", "currency": "EUR", "value": "0.30000000000000004", "minor": 30},
        "money": {"kind": "money", "currency": "USD", "value": "12.30", "minor": 1230},
        "nan": {"kind": "money", "currency": "EUR", "withheld": "nan"},
        "none": {"kind": "money", "currency": "EUR", "withheld": "none"},
        "infinite": {"kind": "money", "currency": "EUR", "withheld": "inf"},
        "decimal-nan": {"kind": "money", "currency": "EUR", "withheld": "nan"},
    }
    with pytest.raises(ValueError, match="named twice"):
        figures.money("none", 1.0, "EUR")


def _document(figures: dict[str, dict[str, Any]], today: str = "2026-06-16") -> dict[str, Any]:
    return {"format": 1, "today": today, "base_currency": "EUR", "figures": figures}


def test_compare_counts_every_way_two_dumps_can_differ() -> None:
    euro = {"kind": "money", "currency": "EUR", "value": "1.0", "minor": 100}
    held = {"kind": "money", "currency": "EUR", "withheld": "none"}
    nan = {"kind": "money", "currency": "EUR", "withheld": "nan"}
    failed = {"kind": "error", "error": "KeyError"}
    first = _document({"same": euro, "both-held": held, "one-held": euro, "gone": euro, "section.x": failed})
    second = _document(
        {"same": {**euro, "value": "1.0000000001"}, "both-held": nan, "one-held": held, "new": euro,
         "section.x": failed},
        today="2026-06-17",
    )

    differences, lines = compare(first, second)

    assert lines == [
        "FAIL meta.today — the dumps measure different days",
        "FAIL gone — missing in the second dump",
        "FAIL new — missing in the first dump",
        "FAIL one-held — withheld in the second dump only",
        "FAIL section.x — a section failed, nothing measured",
        "compare: 6 figures, 5 difference(s)",
    ]
    assert differences == 5


def test_a_session_the_code_opens_itself_is_one_on_the_copy() -> None:
    import app.core.database as database_module
    from app.services import receipt_ocr  # imports the factory by name, at import time

    real = database_module.AsyncSessionLocal
    stand_in = object()
    with _sessions_on(stand_in):
        assert database_module.AsyncSessionLocal is stand_in
        assert receipt_ocr.AsyncSessionLocal is stand_in
        assert not [m for m in list(sys.modules.values()) if getattr(m, "AsyncSessionLocal", None) is real]
    assert database_module.AsyncSessionLocal is real
    assert receipt_ocr.AsyncSessionLocal is real


def test_seed_writes_a_new_file_only(tmp_path: Path) -> None:
    existing = tmp_path / "existing.db"
    existing.write_bytes(b"not a database")
    with pytest.raises(FileExistsError):
        seed("us", existing, today_local())
    assert existing.read_bytes() == b"not a database"


# ── The copy leaves nothing beside its source (#1997) ────────────────────────────────────────────
# Opened `mode=ro`, SQLite CREATES a `-wal` and a `-shm` beside a WAL database that has none
# (measured on 4 October 2026: both appeared beside the source and stayed). Beside the live ledger
# those are the files of whoever ran the dump, root's under sudo, which the service cannot open.


def _wal_database(path: Path) -> None:
    path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit()


def test_a_copy_of_a_wal_database_leaves_no_file_beside_it(tmp_path: Path) -> None:
    source = tmp_path / "live" / "balance.db"
    _wal_database(source)
    assert sorted(p.name for p in source.parent.iterdir()) == ["balance.db"], "a closed WAL database stands alone"
    target = tmp_path / "copy" / "copy.db"
    target.parent.mkdir()

    copy_database(source, target)

    assert sorted(p.name for p in source.parent.iterdir()) == ["balance.db"]
    assert sorted(p.name for p in target.parent.iterdir()) == ["copy.db"]
    with closing(sqlite3.connect(target)) as conn:
        assert conn.execute("SELECT x FROM t").fetchall() == [(1,)]


def test_a_copy_beside_a_running_service_reads_its_write_ahead_log(tmp_path: Path) -> None:
    source = tmp_path / "live" / "balance.db"
    _wal_database(source)
    with closing(sqlite3.connect(source)) as service:
        service.execute("PRAGMA wal_autocheckpoint=0")
        service.execute("INSERT INTO t VALUES (2)")
        service.commit()
        target = tmp_path / "copy.db"
        copy_database(source, target)
        with closing(sqlite3.connect(target)) as conn:
            assert conn.execute("SELECT x FROM t ORDER BY x").fetchall() == [(1,), (2,)], "the row still in the log"


def test_a_copy_through_a_symlink_reads_the_write_ahead_log_beside_the_real_file(tmp_path: Path) -> None:
    # The `-wal` lies beside the file the link points at, not beside the link: looked for beside the
    # link it is missed, and the live file is read `immutable` without the rows still in its log.
    source = tmp_path / "live" / "balance.db"
    _wal_database(source)
    link = tmp_path / "link" / "balance.db"
    link.parent.mkdir()
    link.symlink_to(source)
    with closing(sqlite3.connect(source)) as service:
        service.execute("PRAGMA wal_autocheckpoint=0")
        service.execute("INSERT INTO t VALUES (2)")
        service.commit()
        target = tmp_path / "copy.db"
        copy_database(link, target)
        with closing(sqlite3.connect(target)) as conn:
            assert conn.execute("SELECT x FROM t ORDER BY x").fetchall() == [(1,), (2,)], "the row still in the log"
    assert sorted(p.name for p in link.parent.iterdir()) == ["balance.db"]
