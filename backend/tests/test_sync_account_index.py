"""The sync status says which account the run is on, as a number (#1195).

The menu row shows the designer's busy state, "Syncing · 3 of 7", and fills a 2px groove to that
fraction. The only place "3/7" existed was inside the English `progress_message` ("Fetching
transactions 3/7"), which the row deliberately never shows (#1187) — so the counter needs its own
field: `current_account_index`, 1-based, set by `_set_progress` in the transactions phase, cleared
by the next phase, and never served outside a run.

STRICT expected failure until the maintainer's applyscript `APPLY-1195-sync-account-index.py` lands
the hunks in `sync_service.py` (an Enable Banking STOP path) and turns this marker off — the #1116
contract: the day the repair arrives by any route, this goes red rather than hiding it.
"""

from __future__ import annotations

import pytest

from app.services import sync_service


def until_applyscript_1195(test):
    """The sync module carries the index (APPLY-1195-sync-account-index.py); ordinary tests now."""
    return test


@pytest.fixture
def _running_sync():
    """Module state as it is mid-run, and put back afterwards whatever the test did."""
    before = {
        name: getattr(sync_service, name)
        for name in ("_is_syncing", "_phase", "_progress_message", "_accounts_total", "_current_account_name")
    }
    sync_service._is_syncing = True
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(sync_service, name, value)
        if hasattr(sync_service, "_current_account_index"):
            sync_service._current_account_index = None


@until_applyscript_1195
def test_the_transactions_phase_sets_the_index_and_the_next_phase_clears_it(_running_sync) -> None:
    sync_service._set_progress(
        phase="transactions",
        message="Fetching transactions 3/7",
        account_name="Boodschappen",
        accounts_total=7,
        transactions_synced=120,
        account_index=3,
    )
    status = sync_service.get_sync_status()
    assert status.current_account_index == 3
    assert status.accounts_total == 7

    # The phases after the accounts carry no index: the row's groove stays full on its own.
    sync_service._set_progress(phase="snapshot", message="Saving net worth snapshot")
    assert sync_service.get_sync_status().current_account_index is None


@until_applyscript_1195
def test_the_index_is_never_served_outside_a_run(_running_sync) -> None:
    sync_service._set_progress(
        phase="transactions", message="Fetching transactions 2/2", accounts_total=2, account_index=2
    )
    sync_service._is_syncing = False
    assert sync_service.get_sync_status().current_account_index is None
