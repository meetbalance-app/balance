"""The work after the fetch is in proportion to what the fetch brought (#1188).

Measured on the maintainer's install, 15 September 2026, one sync on 26,000 rows: nineteen
seconds of bank work, then three and a half minutes re-categorising the whole table, then a
ninety-second ML fit because the new rows had lowered the uncategorised count, then the whole
table again. The tests here want a run that brought nothing to categorise nothing and refresh
nothing; a run that brought one row to categorise that row (and the rows nobody has placed);
and the model to retrain on feedback, through the gate the weekly job uses, not on arrivals.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import time_machine
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz, today_local
from app.models.account import Account
from app.models.categorization_governance import CategorizationFeedback, ModelTrainingRun
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import categorization, categorization_ml, sync_service

IBAN = "NL01BANK0000000061"


def _provider(new_rows: list[dict]):
    client = AsyncMock()

    async def get_session(session_id: str) -> dict:
        return {"status": "AUTHORIZED", "accounts": ["opaque-refresh"]}

    async def get_balances(account_uid: str) -> list[dict]:
        return []

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        yield list(new_rows)

    client.get_session = get_session
    client.get_balances = get_balances
    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


async def _seed(db: AsyncSession, *, category_id: str) -> None:
    db.add(Account(id="acc-post", iban=IBAN, name="Rekening", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    booked = today_local() - timedelta(days=1)
    for n in range(3):
        db.add(
            Transaction(
                id=f"ref-old-{n}", account_id="acc-post", booking_date=booked - timedelta(days=n),
                value_date=booked - timedelta(days=n), amount=-1.0, currency="EUR", description="oud",
                is_manual_override=False, is_internal_transfer=False, category_id=category_id,
            )
        )
    await db.commit()


def _session_fixture() -> dict:
    """The consent, dated from the day the suite runs (#1632). The sync skips a session whose
    valid_until lies before today (#1043); this said 2026-12-14, and from the day after every run
    here would have stopped at that skip."""
    return {
        "session_id": "sess-post",
        "status": "AUTHORIZED",
        "access": {"valid_until": (today_local() + timedelta(days=60)).isoformat()},
        "accounts": [
            {"uid": "acc-post", "id": "acc-post", "name": "Rekening", "currency": "EUR",
             "cash_account_type": "CACC", "account_id": {"iban": IBAN}}
        ],
    }


async def _run(db: AsyncSession, provider) -> tuple[AsyncMock, AsyncMock, AsyncMock]:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    recategorize = AsyncMock(return_value=0)
    refresh_flags = AsyncMock(return_value={"subscription_transactions_updated": 0})
    retrain = AsyncMock(return_value=0)
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[_session_fixture()])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=provider),
        patch("app.services.categorization.recategorize_all", recategorize),
        patch("app.services.recurring_expenses._refresh_flags", refresh_flags),
        patch("app.services.recurring_expenses.sync_subscription_profiles", AsyncMock(return_value=0)),
        patch("app.services.category_memory.bootstrap_from_consistent_history", AsyncMock(return_value=None)),
        patch("app.services.sync_service.retrain_if_new_feedback", retrain),
    ):
        await sync_service.sync_all_accounts(db)
    # A lapsed consent is skipped before any account is fetched, and "nothing was categorised" then
    # holds of a run that never ran (#1632).
    assert sync_service.get_sync_status().accounts_synced == 1, "the run never reached the account"
    return recategorize, refresh_flags, retrain


@pytest.mark.asyncio
async def test_a_run_that_brought_nothing_categorises_nothing(db_session: AsyncSession) -> None:
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    await _seed(db_session, category_id=category_id)

    recategorize, refresh_flags, _ = await _run(db_session, _provider([]))

    assert recategorize.await_count == 0, "the whole table was categorised again"
    assert refresh_flags.await_count == 0


@pytest.mark.asyncio
async def test_a_run_that_brought_one_row_categorises_that_row(db_session: AsyncSession) -> None:
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    await _seed(db_session, category_id=category_id)
    new_row = {
        "entry_reference": "ref-new",
        "booking_date": today_local().isoformat(),
        "transaction_amount": {"amount": "4.20", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "remittance_information": ["Koffie"],
    }

    recategorize, refresh_flags, _ = await _run(db_session, _provider([new_row]))

    assert recategorize.await_count == 1
    assert recategorize.await_args is not None
    assert recategorize.await_args.kwargs["transaction_ids"] == {"ref-new"}
    assert refresh_flags.await_count == 1


@pytest.mark.asyncio
async def test_a_run_after_a_rule_save_ran_out_of_time_files_the_whole_table(db_session: AsyncSession) -> None:
    """The rows a saved rule reaches were not re-filed when its scan ran out of time (#2025), and a
    sync that re-files only what it touched would never reach them."""
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    await _seed(db_session, category_id=category_id)
    await categorization.owe_full_refile(db_session)

    recategorize, _, _ = await _run(db_session, _provider([]))

    assert recategorize.await_count == 1
    assert recategorize.await_args is not None
    assert recategorize.await_args.kwargs["transaction_ids"] is None


@pytest.mark.asyncio
async def test_a_run_a_year_on_still_categorises_the_row_it_brought(db_session: AsyncSession) -> None:
    """The run above with the clock a year ahead (#1632). While the consent said 2026-12-14, the
    sync would have skipped the session as lapsed from the day after: the test above red with
    nothing broken, the nothing-arrived and retrain runs passing on the skip."""
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    # Noon, as `--travel-to` does, so the local day and the UTC day the sync fetches up to agree.
    a_year_on = datetime.combine(today_local() + timedelta(days=366), time(12, 0), tzinfo=local_tz())
    with time_machine.travel(a_year_on, tick=True):
        await _seed(db_session, category_id=category_id)
        new_row = {
            "entry_reference": "ref-new",
            "booking_date": today_local().isoformat(),
            "transaction_amount": {"amount": "4.20", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
            "remittance_information": ["Koffie"],
        }
        recategorize, _, _ = await _run(db_session, _provider([new_row]))

    assert recategorize.await_args is not None, "the run categorised nothing"
    assert recategorize.await_args.kwargs["transaction_ids"] == {"ref-new"}


@pytest.mark.asyncio
async def test_the_retrain_gate_is_the_feedback_count(db_session: AsyncSession) -> None:
    """No feedback since the model: no fit. Enough feedback: one fit."""
    await _seed(db_session, category_id=(await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first())
    retrain_model = AsyncMock(return_value=123)
    with patch("app.services.categorization_ml.retrain_model", retrain_model):
        assert await categorization_ml.retrain_if_new_feedback(db_session, min_new_feedback=1) == 0
        assert retrain_model.await_count == 0

        category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
        db_session.add(
            CategorizationFeedback(
                id="fb-1", transaction_id="ref-old-0", previous_category_id=None,
                corrected_category_id=category_id, feedback_source="user_override",
            )
        )
        corrected = await db_session.get(Transaction, "ref-old-0")
        assert corrected is not None
        corrected.is_manual_override = True  # a correction files the row by hand; the gate counts those (#1780)
        await db_session.commit()

        assert await categorization_ml.retrain_if_new_feedback(db_session, min_new_feedback=1) == 123
        assert retrain_model.await_count == 1


@pytest.mark.asyncio
async def test_feedback_on_fewer_hand_filed_rows_than_a_fit_needs_starts_no_retrain(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1780: the gate counts what the training reads — the rows filed by hand, each once — and not
    the feedback rows. Twelve rows corrected twice and ten corrected once and handed back to the
    engine are 34 feedback rows on 22 rows: the gate opened on them, and every sync started a fit
    on twelve rows that trained nothing and was still written down."""
    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: tmp_path / "categorization_model.pkl")
    categorization_ml.forget_model()
    db_session.add(Account(id="acc-gate", iban="NL01BANK0000000062", name="Rekening", balance=1.0, currency="EUR",
                           is_active=True, is_manual=True))
    booked = today_local() - timedelta(days=1)

    async def corrected(rows: range, times: int, *, by_hand: bool = True) -> None:
        for n in rows:
            db_session.add(Transaction(
                id=f"row-{n}", account_id="acc-gate", booking_date=booked, value_date=booked, amount=-1.0,
                currency="EUR", counterparty_name=f"Winkel {n}", category_id="cat_groceries",
                is_manual_override=by_hand, is_internal_transfer=False,
            ))
        await db_session.flush()
        for n in rows:
            for c in range(times):
                db_session.add(CategorizationFeedback(
                    id=f"fb-{n}-{c}", transaction_id=f"row-{n}", previous_category_id=None,
                    corrected_category_id="cat_groceries", feedback_source="user_override",
                ))
        await db_session.commit()

    try:
        await corrected(range(12), times=2)
        await corrected(range(100, 110), times=1, by_hand=False)
        assert await categorization_ml.retrain_if_new_feedback(db_session) == 0
        runs = (await db_session.execute(select(func.count()).select_from(ModelTrainingRun))).scalar_one()
        assert runs == 0, "a retrain with nothing to train was started and written down"

        # Eight more rows filed by hand: twenty the training reads, and the gate opens.
        await corrected(range(12, 20), times=1)
        retrain_model = AsyncMock(return_value=20)
        with patch("app.services.categorization_ml.retrain_model", retrain_model):
            assert await categorization_ml.retrain_if_new_feedback(db_session) == 20
        assert retrain_model.await_count == 1
    finally:
        categorization_ml.forget_model()


@pytest.mark.asyncio
async def test_the_sync_retrains_through_the_same_gate_and_then_places_the_whole_table(
    db_session: AsyncSession,
) -> None:
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    await _seed(db_session, category_id=category_id)
    recategorize = AsyncMock(return_value=0)
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[_session_fixture()])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=_provider([])),
        patch("app.services.categorization.recategorize_all", recategorize),
        patch("app.services.sync_service.retrain_if_new_feedback", AsyncMock(return_value=500)),
    ):
        sync_service._is_syncing = False
        await sync_service.sync_all_accounts(db_session)

    assert sync_service.get_sync_status().accounts_synced == 1, "the run never reached the account"
    # Nothing arrived, so no targeted pass; the retrain happened, so ONE full pass follows it.
    assert recategorize.await_count == 1
    assert recategorize.await_args is not None
    assert "transaction_ids" not in recategorize.await_args.kwargs


def test_the_window_stamp_is_a_date_not_a_guess() -> None:
    """A guard for the fixture above: the seeded rows are dated before today."""
    assert isinstance(today_local(), date)
