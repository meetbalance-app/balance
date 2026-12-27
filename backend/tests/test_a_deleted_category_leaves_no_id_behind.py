"""A category a hard delete removes leaves no id behind where it was kept as text (#1587).

The one holder list (#1357) walked the category columns and the JSON columns, and the hard delete
read it. Three places kept an id where that walk could not see one: the forecast's income categories
(`app_settings`, a comma-separated list), the picker's recent categories and the Insights row
(`reader_preferences`, JSON arrays in a Text column), and the external model's answers
(`model_proposals.json`, beside the database). With every chosen income category deleted, the
forecast and the copilot filtered income down to nothing and printed an expected income of 0
without a word, and a certain answer naming the gone category kept vetoing the engine's filing.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.reader_preference import ReaderPreference
from app.models.transaction import Transaction
from app.services import model_answers
from app.services.automatic_filing import HELD_MODEL_VETO, held_reason
from app.services.categorization_governance import STAGE_DESCRIPTION
from app.services.settings_store import set_setting_overrides

GONE = "cat_side_income_1587"
SALARY = 2500.0


@pytest.fixture(autouse=True)
def _answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "model_proposals.json"
    monkeypatch.setattr(model_answers, "cache_path", lambda: path)
    monkeypatch.setattr(model_answers, "_cache", None)
    return path


async def _salary_this_month(db: AsyncSession) -> None:
    """One salary, booked on the 1st on a synced account, under the seeded salary category."""
    db.add(
        Account(
            id="acc_1587", iban="NL91TEST0000001587", name="Main", balance=1000.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db.flush()
    db.add(
        Transaction(
            id="txn_salary_1587", account_id="acc_1587", booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1), amount=SALARY, currency="EUR",
            counterparty_name="Employer", counterparty_iban="NL00EXTERN0000001",
            category_id="cat_salary",
        )
    )
    await db.commit()


@pytest.mark.asyncio
@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_a_category_in_all_three_places_is_nowhere_after_the_hard_delete(
    client: AsyncClient, db_session: AsyncSession, _answers: Path
) -> None:
    db_session.add(Category(id=GONE, name="Side income 1587", color="#5f8068", icon="tag"))
    await db_session.commit()
    await _salary_this_month(db_session)
    # The reader picked this one category as the forecast's income, with detection off.
    await set_setting_overrides(
        db_session, {"FORECAST_INCOME_CATEGORY_IDS": GONE, "FORECAST_INCOME_AUTO": "false"}
    )
    db_session.add_all(
        [
            ReaderPreference(key="categorize.recent", value=json.dumps([GONE, "cat_groceries"])),
            ReaderPreference(key="insights.row", value=json.dumps([GONE, "cat_groceries"])),
        ]
    )
    await db_session.commit()
    certain = {"category_id": GONE, "certainty": "certain", "alternatives": [], "prompt_version": 1}
    model_answers.save_answers(
        {
            "name:side job": certain,
            "name:shop": {
                "category_id": "cat_groceries", "certainty": "likely", "alternatives": [GONE, "cat_home"],
            },
        },
        "unreachable",
    )
    # A certain answer holds back an engine filing that names another category.
    assert held_reason(STAGE_DESCRIPTION, None, None, "cat_groceries", certain) == HELD_MODEL_VETO
    assert (await client.get("/api/v1/dashboard/forecast")).json()["income_basis"] == "chosen"

    resp = await client.delete(f"/api/v1/categories/{GONE}?hard=true")
    assert resp.status_code == 204, resp.text

    stored = [
        *(await db_session.execute(select(AppSetting.value))).scalars(),
        *(await db_session.execute(select(ReaderPreference.value))).scalars(),
        _answers.read_text(encoding="utf-8"),
    ]
    assert [value for value in stored if GONE in value] == []
    assert get_settings().FORECAST_INCOME_CATEGORY_IDS == ""
    # The rest of each list stays; the Insights row keeps the gone one's place, emptied.
    preferences = dict(
        (await db_session.execute(select(ReaderPreference.key, ReaderPreference.value))).tuples().all()
    )
    assert json.loads(preferences["categorize.recent"]) == ["cat_groceries"]
    assert json.loads(preferences["insights.row"]) == ["", "cat_groceries"]
    answers = model_answers.load_answers()
    released = answers["name:side job"]
    assert (released["category_id"], released["certainty"]) == (None, "doubt")
    assert held_reason(STAGE_DESCRIPTION, None, None, "cat_groceries", released) is None
    assert answers["name:shop"]["alternatives"] == ["cat_home"]
    assert model_answers.load_failure() == "unreachable"

    # No pick left: the forecast says so and counts the salary, where it printed an income of 0.
    after = (await client.get("/api/v1/dashboard/forecast")).json()
    assert after["income_basis"] == "all_inflows"
    assert after["actual_income"] == pytest.approx(SALARY)


@pytest.mark.asyncio
@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_a_pick_whose_every_category_is_gone_is_no_pick(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An id no delete took out (an `.env` value, one of the four #1301 renamed away) counts for nothing."""
    await _salary_this_month(db_session)
    await set_setting_overrides(
        db_session, {"FORECAST_INCOME_CATEGORY_IDS": GONE, "FORECAST_INCOME_AUTO": "false"}
    )
    gone_only = (await client.get("/api/v1/dashboard/forecast")).json()
    assert gone_only["income_basis"] == "all_inflows"
    assert gone_only["actual_income"] == pytest.approx(SALARY)

    # A live id beside it is still a pick.
    await set_setting_overrides(db_session, {"FORECAST_INCOME_CATEGORY_IDS": f"{GONE},cat_salary"})
    mixed = (await client.get("/api/v1/dashboard/forecast")).json()
    assert mixed["income_basis"] == "chosen"
    assert mixed["actual_income"] == pytest.approx(SALARY)
