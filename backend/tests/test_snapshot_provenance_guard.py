"""The correction pass must never overwrite a balance the bank observed (#256, a #164 follow-up).

`account_balance_snapshots` has no provenance column, and two write paths produce identical
rows: `sync_service` records TODAY's balance as the bank reported it (an observation), while
`backfill_account_balance_snapshots` reconstructs older days by walking backwards from that
figure (an inference).

`fix_balance_snapshots` replaces stored balances with the reconstruction. On a reconstructed
row that repairs the duplicate double-count. On an OBSERVED row it would swap a fact for a
guess — and the two legitimately disagree whenever the ledger does not fully explain the
movement: interest, fees, bank corrections, manual adjustments, re-synced transactions.

The only signal available is `created_at > snapshot_date` — written after the day it
describes, which only the backwards walk does. These tests pin that the guard holds in both
directions, because the failure it prevents is invisible: an overwritten observation still
looks like a perfectly plausible balance history.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from scripts.fix_balance_snapshots import (
    StoredSnapshot,
    as_date,
    as_datetime,
    corrections_for_account,
    is_reconstructed,
)

TODAY = date(2026, 7, 26)
START = TODAY - timedelta(days=10)


def _snapshot(*, day: date, balance: float, created_at: datetime | None) -> StoredSnapshot:
    return StoredSnapshot(id=1, snapshot_date=day, balance=balance, created_at=created_at)


def _walk(stored: list[StoredSnapshot], **kwargs: object) -> list:
    """The walk with no transactions: every day should reconstruct to 100.00."""
    return corrections_for_account(
        current_balance=100.0,
        today=TODAY,
        start=START,
        day_deltas={},
        stored=stored,
        **kwargs,
    )


class TestIsReconstructed:
    def test_written_after_its_own_day_is_reconstructed(self) -> None:
        day = TODAY - timedelta(days=5)
        row = _snapshot(day=day, balance=0.0, created_at=datetime(2026, 7, 26, 3, 0))
        assert is_reconstructed(row) is True

    def test_written_on_its_own_day_is_an_observation(self) -> None:
        """The bank's own figure, recorded the day it applied. Never rewritten."""
        day = TODAY - timedelta(days=5)
        row = _snapshot(day=day, balance=0.0, created_at=datetime(2026, 7, 21, 2, 30))
        assert is_reconstructed(row) is False

    def test_impossibly_early_created_at_is_not_reconstructed(self) -> None:
        """Neither write path can produce this. Unknown provenance means hands off.

        Real installs have such rows — this repo's own dev database carries 370 of them —
        so this is the behaviour on live data, not a hypothetical.
        """
        day = TODAY - timedelta(days=5)
        row = _snapshot(day=day, balance=0.0, created_at=datetime(2026, 7, 1, 12, 0))
        assert is_reconstructed(row) is False

    def test_missing_created_at_is_not_reconstructed(self) -> None:
        row = _snapshot(day=TODAY - timedelta(days=5), balance=0.0, created_at=None)
        assert is_reconstructed(row) is False


class TestGuardInTheWalk:
    def test_a_reconstructed_row_that_differs_is_corrected(self) -> None:
        day = TODAY - timedelta(days=5)
        stored = [_snapshot(day=day, balance=140.0, created_at=datetime(2026, 7, 26, 3, 0))]

        corrections = _walk(stored)

        assert len(corrections) == 1
        assert corrections[0].new_balance == pytest.approx(100.0)
        assert corrections[0].drift == pytest.approx(-40.0)

    def test_an_observed_row_that_differs_is_left_alone(self) -> None:
        """The core of the guard: the bank said 140.00 that day, so 140.00 stands.

        The reconstruction disagrees because the ledger does not explain the difference —
        interest, a fee, a correction. Rewriting it would destroy the only real figure.
        """
        day = TODAY - timedelta(days=5)
        stored = [_snapshot(day=day, balance=140.0, created_at=datetime(2026, 7, 21, 2, 30))]

        assert _walk(stored) == []

    def test_include_observed_is_the_documented_escape_hatch(self) -> None:
        """Same row, opt-in flag: the operator can still force it. Explicit, never default."""
        day = TODAY - timedelta(days=5)
        stored = [_snapshot(day=day, balance=140.0, created_at=datetime(2026, 7, 21, 2, 30))]

        corrections = _walk(stored, include_observed=True)

        assert len(corrections) == 1
        assert corrections[0].new_balance == pytest.approx(100.0)

    def test_a_skipped_row_does_not_break_the_walk_behind_it(self) -> None:
        """Protecting one day must not desync the days before it.

        The balance walk is cumulative, so a guard that also skipped the *arithmetic* would
        corrupt everything older. The guard decides whether to WRITE, nothing else.
        """
        observed_day = TODAY - timedelta(days=5)
        older_day = TODAY - timedelta(days=7)
        stored = [
            _snapshot(day=observed_day, balance=140.0, created_at=datetime(2026, 7, 21, 2, 30)),
            _snapshot(day=older_day, balance=140.0, created_at=datetime(2026, 7, 26, 3, 0)),
        ]

        corrections = _walk(stored)

        assert [c.snapshot_date for c in corrections] == [older_day]
        assert corrections[0].new_balance == pytest.approx(100.0)

    def test_a_matching_row_is_never_touched_whatever_its_provenance(self) -> None:
        day = TODAY - timedelta(days=5)
        stored = [_snapshot(day=day, balance=100.0, created_at=datetime(2026, 7, 26, 3, 0))]
        assert _walk(stored) == []

    def test_float_noise_is_not_a_correction(self) -> None:
        """Money is Float by design (ADR-0003) — compare with tolerance, never `==`."""
        day = TODAY - timedelta(days=5)
        stored = [_snapshot(day=day, balance=100.0001, created_at=datetime(2026, 7, 26, 3, 0))]
        assert _walk(stored) == []


class TestRowCoercion:
    """The migration reads the same columns over a raw connection, where SQLite hands back
    strings. Both callers go through these, so the guard cannot behave differently there."""

    def test_iso_strings_parse(self) -> None:
        assert as_date("2026-07-21") == date(2026, 7, 21)
        assert as_datetime("2026-07-26 03:00:00") == datetime(2026, 7, 26, 3, 0)

    def test_datetime_column_narrows_to_its_date(self) -> None:
        assert as_date(datetime(2026, 7, 21, 23, 59)) == date(2026, 7, 21)

    def test_unparseable_becomes_none_so_the_row_is_protected(self) -> None:
        assert as_datetime("not a timestamp") is None
        assert as_datetime(None) is None
        assert as_date("") is None
        row = _snapshot(day=TODAY, balance=0.0, created_at=as_datetime("not a timestamp"))
        assert is_reconstructed(row) is False
