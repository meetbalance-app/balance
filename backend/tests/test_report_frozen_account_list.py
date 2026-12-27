"""Rule 9 — the frozen account list: an archived report names the accounts it named when rendered.

`ReportScope.account_names` is materialised by one name-ordered query at render time, stamped on
every widget's question, and stored verbatim in `report_runs.output_json`. Nothing resolves names at
read time — so a rename or a deactivation after the fact changes the NEXT render and never the
archive. Without that, an old report would quietly describe a household that no longer exists.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.auth import AuthUser
from app.models.report_template import ReportRun, ReportTemplate
from app.models.transaction import Transaction

# `cashflow_by_category` maps to the cashflow scope, the one scope that restricts accounts and
# therefore the only one whose stamp carries an account list at all.
_CASHFLOW_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "sankey",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["month", "category"],
                "metrics": ["amount"],
                "filters": {"exclude_internal": True},
            },
        }
    ],
}

_RENDER_BODY = {
    "from_date": "2026-01-01",
    "to_date": "2026-01-31",
    "locale": "en",
    "runtime_filters": {"exclude_internal": True},
}


async def _run_ids(db: AsyncSession) -> set[str]:
    rows = await db.scalars(select(ReportRun.id).where(ReportRun.template_id == "rpt_frozen"))
    return set(rows.all())


async def _stored_scope(db: AsyncSession, run_id: str) -> dict[str, object]:
    """The persisted text of one run, parsed — not an ORM attribute, not a schema."""
    stored = await db.scalar(
        text("SELECT output_json FROM report_runs WHERE id = :id"), {"id": run_id}
    )
    assert isinstance(stored, str), "the run was not stored as JSON text"
    scope = json.loads(stored)["resolved_widgets"][0]["question"]["scope"]
    assert isinstance(scope, dict)
    return scope


@pytest.mark.asyncio
async def test_an_archived_run_keeps_the_account_names_it_printed(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The accounts an archived report names are the ones it named when it was rendered, in the
    order it printed them.

    THE THREE ORDERS DISAGREE ON PURPOSE. Savings is inserted first, and both its id and its IBAN
    sort first; only an ORDER BY name gives ["Current", "Savings"], so a dropped or id-keyed order
    fails on the first render. Then the ledger moves THROUGH THE WIRE (a rename that flips the sort,
    a deactivation), a second render proves the live list moved, and the first run's stored JSON is
    read back as text: it must still say what it said.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    savings = Account(
        id="acc_frozen_a",
        iban="NL22RABO0987654321",
        name="Savings",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    current = Account(
        id="acc_frozen_z",
        iban="NL90ABNA0123456740",
        name="Current",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add_all([savings, current])  # Savings FIRST: insertion, id and IBAN order != name order
    await db_session.flush()
    db_session.add(
        Transaction(
            id="txn_frozen_salary",
            account_id=current.id,
            booking_date=date(2026, 1, 15),
            amount=3_000.0,
            currency="EUR",
            counterparty_name="Employer",
        )
    )
    user = AuthUser(username="frozen_admin", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        ReportTemplate(
            id="rpt_frozen",
            user_id=user.id,
            name="Frozen cover",
            category="cashflow",
            config_json=_CASHFLOW_CONFIG,
        )
    )
    await db_session.commit()

    # 1. Rendered: name order, not insertion, id or IBAN order.
    first = await client.post("/api/v1/reports/templates/rpt_frozen/render", json=_RENDER_BODY)
    assert first.status_code == 200
    first_widget = first.json()["resolved_widgets"][0]
    # The figure was drawn at all: one row from the account the stamp names. Without this an
    # empty render could name accounts it never read.
    assert len(first_widget["dataset"]) == 1
    first_scope = first_widget["question"]["scope"]
    assert first_scope["restricts_accounts"] is True
    assert first_scope["account_names"] == ["Current", "Savings"], (
        "the cover line is ordered by name; insertion, id and IBAN order all read the other way"
    )
    assert first_scope["account_ids"] == ["acc_frozen_z", "acc_frozen_a"]

    first_ids = await _run_ids(db_session)
    assert len(first_ids) == 1, "one render archives exactly one run"
    first_run_id = next(iter(first_ids))

    # 2. The ledger moves on, through the wire: the rename flips the sort, the other account goes.
    renamed = await client.patch("/api/v1/accounts/acc_frozen_z", json={"name": "Zurich current"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Zurich current"
    retired = await client.patch("/api/v1/accounts/acc_frozen_a", json={"is_active": False})
    assert retired.status_code == 200
    assert retired.json()["is_active"] is False

    # THE FIXTURE REPRODUCES THE DEFINITION: a fresh render names today's accounts, today's order.
    second = await client.post("/api/v1/reports/templates/rpt_frozen/render", json=_RENDER_BODY)
    assert second.status_code == 200
    second_widget = second.json()["resolved_widgets"][0]
    assert len(second_widget["dataset"]) == 1
    assert second_widget["question"]["scope"]["account_names"] == ["Zurich current"], (
        "the rename and deactivation did not reach the live list — fix the fixture, not the archive"
    )
    assert second_widget["question"]["scope"]["account_ids"] == ["acc_frozen_z"]

    second_ids = await _run_ids(db_session) - first_ids
    assert len(second_ids) == 1, "the second render archives exactly one more run"
    second_run_id = next(iter(second_ids))

    # 3. THE ARCHIVE DOES NOT MOVE. Read back as the text that was stored — the record itself.
    db_session.expire_all()
    archived_scope = await _stored_scope(db_session, first_run_id)
    assert archived_scope["account_names"] == ["Current", "Savings"], (
        "an archived report must name the accounts it named when it was rendered"
    )
    assert archived_scope["account_ids"] == ["acc_frozen_z", "acc_frozen_a"]

    # And the two archives DISAGREE, because they were rendered at different times: the column
    # carries what was true then, not a lookup made now.
    later_scope = await _stored_scope(db_session, second_run_id)
    assert later_scope["account_names"] == ["Zurich current"]
    assert later_scope["account_ids"] == ["acc_frozen_z"]
