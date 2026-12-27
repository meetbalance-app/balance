"""The Insights page's "Why?": refused while off, recomputed on the server, nameless with sharing off.

The endpoint sends a provider one finding at a time, and nobody asked it about a shop: the reader
pressed a button. So the ground the copilot's `query` tool stands on (the reader named the shop)
is absent, and with sharing off nothing that names a merchant or a single payment may go. The
provider is replaced here by a recorder and `insights_page.build_month` by a fixed month, so each
test reads exactly what would have left the machine; the ledger is seeded so that a shop is there
to leak.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, apply_db_overrides, get_settings
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import copilot_digest
from app.services.settings_store import DB_MANAGED_KEYS
from tests.conftest import BaseCurrency

URL = "/api/v1/assistant/insight-why"
MONTH = "2026-06"


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"
SHOP = "Bakkerij Zonnestraal"
OTHER_SHOP = "Molen de Hoop"
ANSWER = "Bread ran above your normal this month."
_OLLAMA = {"ASSISTANT_PROVIDER": "ollama", "ASSISTANT_MODEL": "llama3.1"}
_TRIP = {
    "country3": "ITA", "country2": "IT", "start": "2026-06-03", "end": "2026-06-14",
    "days": 12, "payments": 31, "category_ids": ["cat_why_bread"],
}
_FINDING = {
    "number": 1, "kind": "category_above_normal", "category_id": "cat_why_bread",
    "value": 508.25, "normal": 412.0, "difference": 96.25, "pct": 23.36,
    "spark": [412.0] * 11 + [508.25], "trip": _TRIP,
}


def _switch_on(*, share: bool) -> None:
    apply_db_overrides({
        **_OLLAMA,
        "ASSISTANT_INSIGHTS": "true",
        "ASSISTANT_SHARE_TRANSACTIONS": "true" if share else "false",
    })


def _fixed_month(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """`build_month` answering June with one finding; returns the months it was asked for."""
    asked: list[str | None] = []

    async def build_month(_db: AsyncSession, month: str | None) -> dict[str, object]:
        asked.append(month)
        return {
            "base_currency": _BASE,
            "month": MONTH,
            "findings": [_FINDING],
            "categories": [
                {"id": "cat_why_bread", "name": "Bread", "family_id": None, "family_name": None}
            ],
            "figures": {"spent": 1900.0, "income": 3100.0, "over": 1200.0},
        }

    monkeypatch.setattr("app.services.insights_page.build_month", build_month)
    return asked


def _recorder(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Stands in for the provider; each entry is the (system, user) pair one call would have sent."""
    sent: list[tuple[str, str]] = []

    async def chat_completion(
        _provider: str, _key: str, _model: str, *, system: str,
        messages: list[dict[str, str]], **_kwargs: object,
    ) -> str:
        sent.append((system, "\n".join(m["content"] for m in messages)))
        return ANSWER

    monkeypatch.setattr("app.services.llm_providers.chat_completion", chat_completion)
    return sent


async def _seed(db: AsyncSession) -> None:
    """June's bread from two shops: the names a provider must not hear with sharing off."""
    db.add(
        Account(
            id="acc_why", iban="NL91TESTWHY0000001", name="Main", balance=1000.0,
            currency=_BASE, is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id="cat_why_bread", name="Bread"))
    await db.flush()

    def paid(tid: str, day: date, amount: float, name: str) -> Transaction:
        return Transaction(
            id=tid, account_id="acc_why", booking_date=day, value_date=day, amount=amount,
            currency=_BASE, category_id="cat_why_bread", counterparty_name=name,
            is_internal_transfer=False,
        )

    db.add_all([
        paid("why1", date(2026, 6, 3), -60.0, SHOP),
        paid("why2", date(2026, 6, 10), -40.0, SHOP),
        paid("why3", date(2026, 6, 12), -25.0, OTHER_SHOP),
    ])
    await db.commit()


def test_insights_with_ai_is_off_by_default_and_kept_in_the_database() -> None:
    assert Settings.model_fields["ASSISTANT_INSIGHTS"].default is False
    assert "ASSISTANT_INSIGHTS" in DB_MANAGED_KEYS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "offered"),
    [
        ({"ASSISTANT_INSIGHTS": "true"}, False),  # the switch without a provider
        (_OLLAMA, False),  # a provider without the switch
        ({**_OLLAMA, "ASSISTANT_INSIGHTS": "true"}, True),
    ],
)
async def test_status_offers_why_only_with_a_provider_and_the_switch(
    client: AsyncClient, overrides: dict[str, str], offered: bool
) -> None:
    apply_db_overrides(overrides)
    body = (await client.get("/api/v1/assistant/status")).json()
    assert body["insights_enabled"] is offered


@pytest.mark.asyncio
@pytest.mark.parametrize("overrides", [{"ASSISTANT_INSIGHTS": "true"}, _OLLAMA])
async def test_refused_unless_a_provider_and_the_switch_are_both_on(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, overrides: dict[str, str]
) -> None:
    """Hiding the button is not the gate: the server refuses before it computes or sends anything."""
    apply_db_overrides(overrides)
    asked = _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    response = await client.post(URL, json={"month": MONTH, "number": 1})

    assert response.status_code == 409, response.text
    assert asked == [] and sent == []


@pytest.mark.asyncio
async def test_with_sharing_off_the_provider_hears_the_category_and_no_shop(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session)
    _switch_on(share=False)
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    response = await client.post(URL, json={"month": MONTH, "number": 1, "locale": "nl"})

    assert response.status_code == 200, response.text
    assert response.json() == {"text": ANSWER}
    ((system, content),) = sent
    facts = json.loads(content)
    assert facts["category"] == "Bread"
    assert facts["trip"] == {"country": "ITA", "days": 12, "payments": 31}
    assert "merchants" not in facts and "largest_payment" not in facts
    # No shop, and no date a payment or the trip carries.
    for withheld in (SHOP, OTHER_SHOP, "2026-06-03", "2026-06-10", "2026-06-14"):
        assert withheld not in system + content
    assert "'nl'" in system


@pytest.mark.asyncio
async def test_with_sharing_on_the_provider_hears_the_shops_behind_the_finding(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session)
    _switch_on(share=True)
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    response = await client.post(URL, json={"month": MONTH, "number": 1})

    assert response.status_code == 200, response.text
    facts = json.loads(sent[0][1])
    assert [(m["name"], m["payments"]) for m in facts["merchants"]] == [(SHOP, 2), (OTHER_SHOP, 1)]
    assert facts["merchants"][0]["total"] == pytest.approx(100.0)
    largest = facts["largest_payment"]
    assert largest["merchant"] == SHOP
    assert largest["amount"] == pytest.approx(60.0)
    assert largest["date"] == "2026-06-03"


@pytest.mark.asyncio
async def test_the_shops_are_counted_over_the_accounts_the_finding_is(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A payment from a hand-kept account is in no Insights figure, so it is in no shop's total
    either (#1578): over every account, a shop's total outran the finding it explains."""
    await _seed(db_session)
    db_session.add(
        Account(
            id="acc_why_cash", iban="NL91TESTWHY0000002", name="Cash", balance=0.0,
            currency=_BASE, is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db_session.flush()
    db_session.add(
        Transaction(
            id="why_cash", account_id="acc_why_cash", booking_date=date(2026, 6, 20),
            value_date=date(2026, 6, 20), amount=-500.0, currency=_BASE,
            category_id="cat_why_bread", counterparty_name=SHOP, is_internal_transfer=False,
        )
    )
    await db_session.commit()
    _switch_on(share=True)
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    response = await client.post(URL, json={"month": MONTH, "number": 1})

    assert response.status_code == 200, response.text
    facts = json.loads(sent[0][1])
    assert [(m["name"], m["payments"]) for m in facts["merchants"]] == [(SHOP, 2), (OTHER_SHOP, 1)]
    assert facts["merchants"][0]["total"] == pytest.approx(100.0), "the hand-kept 500 is not in it"
    assert facts["largest_payment"]["amount"] == pytest.approx(60.0)


@pytest.mark.asyncio
async def test_the_figures_are_the_servers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A figure in the request is refused; the one sent is `build_month`'s for the month asked."""
    _switch_on(share=False)
    asked = _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    smuggled = await client.post(URL, json={"month": MONTH, "number": 1, "value": 9999.0})
    assert smuggled.status_code == 422, smuggled.text

    response = await client.post(URL, json={"month": MONTH, "number": 1})

    assert response.status_code == 200, response.text
    assert asked == [MONTH]
    facts = json.loads(sent[0][1])
    assert facts["value"] == pytest.approx(508.25)
    assert facts["normal"] == pytest.approx(412.0)
    assert facts["difference"] == pytest.approx(96.25)
    assert facts["pct"] == pytest.approx(23.36)
    assert "spark" not in facts


@pytest.mark.asyncio
@pytest.mark.parametrize(("month", "number"), [(MONTH, 3), ("2031-01", 1)])
async def test_a_finding_the_page_does_not_show_is_not_explained(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, month: str, number: int
) -> None:
    """No finding 03 this month, and a month the page would clamp to June is not June."""
    _switch_on(share=False)
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    response = await client.post(URL, json={"month": month, "number": number})

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "That month has no such finding."
    assert sent == []


@pytest.mark.asyncio
async def test_asked_twice_the_provider_is_asked_once(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(share=False)
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)

    for _ in range(2):
        response = await client.post(URL, json={"month": MONTH, "number": 1})
        assert response.status_code == 200, response.text

    assert len(sent) == 1


@pytest.mark.asyncio
async def test_a_spent_budget_answers_503_without_a_call(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The digest's budget, spent: a cloud provider is not called at all."""
    apply_db_overrides({
        "ASSISTANT_PROVIDER": "openai",
        "ASSISTANT_API_KEY_OPENAI": "k",
        "ASSISTANT_INSIGHTS": "true",
        "ASSISTANT_DIGEST_DAILY_CALL_CAP": "2",
    })
    _fixed_month(monkeypatch)
    sent = _recorder(monkeypatch)
    copilot_digest._daily_date = copilot_digest.today_local()
    copilot_digest._daily_count = get_settings().ASSISTANT_DIGEST_DAILY_CALL_CAP

    response = await client.post(URL, json={"month": MONTH, "number": 1})

    assert response.status_code == 503, response.text
    assert sent == []
