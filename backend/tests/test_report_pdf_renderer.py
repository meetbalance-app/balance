from __future__ import annotations

from datetime import date

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.services.report_pdf_renderer import generate_template_pdf_bytes
from app.services.report_planner import build_report_render_payload
from app.services.report_templates import validate_template_config
from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio

_TEMPLATE_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["category"],
                "metrics": ["income", "expense", "net"],
                "filters": {},
            },
            "style": {"title": "Spend by category"},
        }
    ],
}


async def test_template_pdf_payload_matches_on_demand_planner(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The headless template path must hand the renderer the SAME resolved widgets the on-demand
    planner produces for the same config + period. Both mount the identical ReportPrintDocument,
    so equal payloads guarantee the two PDF paths render equivalent content."""
    captured: dict[str, object] = {}

    def _capture_session(payload: dict[str, object], **_kwargs: object) -> str:
        captured["payload"] = payload
        return "sess_parity"

    async def _fake_post(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 parity"
        )

    monkeypatch.setattr(
        "app.services.report_render_session.create_render_session", _capture_session
    )
    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    db_session.add(AuthUser(username="parity_owner", password_hash="dummy_hash"))
    await db_session.flush()

    account = await _seed_account(db_session, account_id="acc_parity")
    db_session.add_all(
        [
            _txn(
                txn_id="pt1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=2500.0,
                category_id="cat_salary",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="pt2",
                account_id=account.id,
                booking_date=date(2026, 1, 12),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
        ]
    )
    await db_session.commit()

    from_date, to_date = date(2026, 1, 1), date(2026, 1, 31)

    # The on-demand data path (what the builder preview/export renders).
    expected = await build_report_render_payload(
        db=db_session,
        config_json=validate_template_config(_TEMPLATE_CONFIG),
        from_date=from_date,
        to_date=to_date,
        runtime_filters={},
    )

    pdf_bytes = await generate_template_pdf_bytes(
        db=db_session,
        config_json=_TEMPLATE_CONFIG,
        from_date=from_date,
        to_date=to_date,
        runtime_filters={},
        title="Board pack",
        description="A complete household story",
        locale="en",
        generated_at="2026-02-15T00:00:00",
        file_name="board-pack",
    )

    assert pdf_bytes.startswith(b"%PDF")
    payload = captured["payload"]
    assert isinstance(payload, dict)

    # Same resolved widgets (the visual content of every widget) → equivalent PDFs.
    assert payload["resolved_widgets"] == expected["resolved_widgets"]
    # And the FX caveat, which is part of the content: a report whose foreign amounts were valued
    # 1:1 must say so on both paths. This parity claim had a hole in exactly that place — the key
    # was computed by the planner and copied into neither payload.
    assert payload["fx_estimate_currencies"] == expected["fx_estimate_currencies"]
    # Cover metadata + the ORIGINAL config (which carries style.title for headers/cover) carried through.
    assert payload["config"] == _TEMPLATE_CONFIG
    assert payload["template_name"] == "Board pack"
    assert payload["from_date"] == "2026-01-01"
    assert payload["to_date"] == "2026-01-31"
    assert payload["locale"] == "en"


async def test_template_pdf_payload_carries_the_filter_as_names(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Her section 23: a filtered report says so on page 1 and in every footer. The render page
    may fetch nothing but its own document, so the mailed route needs the excluded NAMES in the
    payload — measured 13 September (status readers, section 23 row 77): a scheduled send of a
    filtered report arrived with every figure narrowed and no line saying so."""
    captured: dict[str, object] = {}

    def _capture_session(payload: dict[str, object], **_kwargs: object) -> str:
        captured["payload"] = payload
        return "sess_filter"

    async def _fake_post(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 filter"
        )

    monkeypatch.setattr(
        "app.services.report_render_session.create_render_session", _capture_session
    )
    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    db_session.add(AuthUser(username="filter_owner", password_hash="dummy_hash"))
    await db_session.flush()
    await _seed_account(db_session, account_id="acc_kept", account_name="Current account")
    await _seed_account(
        db_session,
        account_id="acc_out",
        account_name="Business account",
        account_iban="NL91TEST0000000092",
    )
    await db_session.commit()

    filtered_config = {
        **_TEMPLATE_CONFIG,
        # An account that exists, a category that exists, and an id nobody can resolve.
        "filters": {
            "exclude_account_ids": ["acc_out", "acc_gone"],
            "exclude_category_ids": ["cat_groceries"],
        },
    }
    await generate_template_pdf_bytes(
        db=db_session,
        config_json=filtered_config,
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 31),
        runtime_filters={},
        title="Board pack",
        description="",
        locale="nl",
        generated_at="2026-02-15T00:00:00",
    )
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["filtered"] is True
    # Config order, accounts then categories, the unresolvable id dropped — the studio's rule.
    assert payload["excluded_names"] == ["Business account", "Boodschappen"]

    # And the neutral report carries neither: the neutral filter IS the full report.
    await generate_template_pdf_bytes(
        db=db_session,
        config_json=_TEMPLATE_CONFIG,
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 31),
        runtime_filters={},
        title="Board pack",
        description="",
        locale="nl",
        generated_at="2026-02-15T00:00:00",
    )
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["filtered"] is False
    assert payload["excluded_names"] == []
