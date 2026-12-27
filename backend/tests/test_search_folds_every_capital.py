"""A search finds a word whatever its capitals, not only the ASCII ones (#2115).

SQLite's own `lower()`, which `ilike` compiles to, folds A to Z and nothing else, so 'école' did
not find 'École' in a name, a description, a note or a tag, nor 'überblick' a report titled
'Überblick'. `unicode_lower`, Python's `str.lower`, is registered on every connection (#1969).
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.account import Account
from app.models.auth import AuthUser, LoginAudit
from app.models.category import Category
from app.models.report_template import ReportArchive
from app.models.transaction import Transaction
from app.services.activity_log import record
from app.services.transaction_search import search_condition, search_params

pytestmark = pytest.mark.asyncio


def _row(tid: str, **over: object) -> Transaction:
    fields: dict[str, object] = {
        "id": tid, "account_id": "acc_fold", "booking_date": date(2026, 6, 1), "amount": -9.99,
        "currency": "EUR", "description": "Plain row", "counterparty_name": "Nobody",
    }
    fields.update(over)
    return Transaction(**fields)


async def _found(db: AsyncSession, search: str) -> set[str]:
    params = await search_params(db, search)
    return set((await db.execute(select(Transaction.id).where(search_condition(params)))).scalars())


async def test_a_lower_case_word_finds_its_capital_in_every_text_the_row_shows(db_session: AsyncSession) -> None:
    db_session.add_all([
        Account(id="acc_fold", iban="NL22ABNA0555000888", name="Pot", balance=0.0, currency="EUR", is_active=True),
        Account(id="acc_fold_2", iban="NL22ABNA0555000999", name="Économies", balance=0.0, currency="EUR",
                is_active=True),
        Category(id="cat_fold_2115", name="Épicerie", kind="expense"),
    ])
    await db_session.flush()
    db_session.add_all([
        _row("t_name", counterparty_name="École Lyon"),
        _row("t_description", description="Cours à l'École Lyon"),
        _row("t_original", original_description="Facture École"),
        _row("t_label", counterparty_label="Ma petite École"),
        _row("t_notes", notes="Überweisung an Oma"),
        _row("t_tags", tags=["Ärztin"]),
        _row("t_category", category_id="cat_fold_2115"),
        _row("t_account", account_id="acc_fold_2"),
        _row("t_plain"),
    ])
    await db_session.commit()

    assert await _found(db_session, "école") == {"t_name", "t_description", "t_original", "t_label"}
    assert await _found(db_session, "überweisung") == {"t_notes"}
    assert await _found(db_session, "ärztin") == {"t_tags"}
    assert await _found(db_session, "épicerie") == {"t_category"}
    assert await _found(db_session, "économies") == {"t_account"}
    # Capitals typed find the lower-case text as well, and an ASCII word still folds as before.
    assert await _found(db_session, "ÉCOLE LYON") == {"t_name", "t_description"}
    assert await _found(db_session, "OMA") == {"t_notes"}


async def test_the_suggestions_under_the_search_box_fold_the_same_way(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The box's suggestions read the name and the description the search reads: they may not stay
    silent on 'écol' while the list below finds École."""
    db_session.add(Account(id="acc_fold", iban="NL22ABNA0555000888", name="Pot", balance=0.0, currency="EUR",
                           is_active=True))
    await db_session.flush()
    db_session.add_all([_row("t_name", counterparty_name="École Lyon", description="Cours à l'Université"), _row("t_plain")])
    await db_session.commit()

    async def suggested(q: str) -> list[str]:
        page = await client.get("/api/v1/transactions/suggest", params={"q": q})
        assert page.status_code == 200, page.text
        return page.json()["suggestions"]

    assert await suggested("écol") == ["École Lyon"]
    assert await suggested("UNIVERSITÉ") == ["Cours à l'Université"]
    assert await suggested("lyon") == ["École Lyon"], "a word of plain letters is found as before"


async def test_the_archive_search_finds_a_title_whatever_its_capitals(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    db_session.add(AuthUser(username="archive_fold", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add_all([
        ReportArchive(id=rid, user_id=owner_id, filename=f"{rid}.pdf", storage_path=f"/nowhere/{rid}.pdf", title=title)
        for rid, title in {"rpt_ue": "Überblick 2026", "rpt_other": "Kwartaal 2026"}.items()
    ])
    await db_session.commit()

    found = await client.get("/api/v1/reports/archive", params={"q": "überblick"})

    assert found.status_code == 200, found.text
    assert [item["id"] for item in found.json()["items"]] == ["rpt_ue"]


async def test_the_activity_search_finds_a_word_whatever_its_capitals(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    record(db_session, kind="category", event="category.renamed", detail={"name": "Überblick", "previous": "Overzicht"})
    record(db_session, kind="category", event="category.created", detail={"name": "Kwartaal"})
    db_session.add(LoginAudit(
        username="mark", event="login", success=True, user_agent="Örebro Browser", created_at=now_utc()
    ))
    await db_session.commit()

    async def events(q: str) -> list[str]:
        page = await client.get("/api/v1/activity", params={"q": q})
        assert page.status_code == 200, page.text
        return [item["event"] for item in page.json()["items"]]

    assert await events("überblick") == ["category.renamed"]
    assert await events("örebro") == ["access.login"]
    assert await events("overzicht") == ["category.renamed"], "a word of plain letters is found as before"
