from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import attachments as attachments_endpoint
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import receipt_ocr as receipt_ocr_service


async def _seed_account(db: AsyncSession, **overrides: object) -> Account:
    defaults: dict[str, object] = {
        "id": "acc_sf",
        "iban": "NL01SFTS0000000001",
        "name": "Testrekening SF",
        "balance": 100.0,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
    }
    defaults.update(overrides)
    acc = Account(**defaults)
    db.add(acc)
    await db.flush()
    return acc


async def _seed_txn(db: AsyncSession, **overrides: object) -> Transaction:
    defaults: dict[str, object] = {
        "id": "txn_sf",
        "account_id": "acc_sf",
        "booking_date": date(2026, 5, 10),
        "value_date": date(2026, 5, 10),
        "amount": -25.0,
        "currency": "EUR",
        "description": "Test",
        "is_manual_override": False,
        "is_internal_transfer": False,
    }
    defaults.update(overrides)
    txn = Transaction(**defaults)
    db.add(txn)
    await db.flush()
    return txn


@pytest.mark.asyncio
async def test_transaction_annotations(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session)

    resp = await client.patch(
        "/api/v1/transactions/txn_sf",
        json={"notes": "  bonnetje  ", "tags": ["eten", " ", "werk"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["notes"] == "bonnetje"
    assert body["tags"] == ["eten", "werk"]
    # Annotations do not set a manual override.
    assert body["is_manual_override"] is False

    split = await client.patch(
        "/api/v1/transactions/txn_sf",
        json={"splits": [{"category_id": "cat_uncategorized", "amount": -25.0, "note": "x"}]},
    )
    assert split.status_code == 200
    assert split.json()["splits"][0]["amount"] == -25.0


@pytest.mark.asyncio
async def test_transaction_recurring_override_can_be_cleared(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session)

    mark = await client.patch(
        "/api/v1/transactions/txn_sf",
        json={"is_recurring_override": True},
    )
    assert mark.status_code == 200
    assert mark.json()["is_recurring_override"] is True

    clear = await client.patch(
        "/api/v1/transactions/txn_sf",
        json={"is_recurring_override": None},
    )
    assert clear.status_code == 200
    assert clear.json()["is_recurring_override"] is None


@pytest.mark.asyncio
async def test_attachment_lifecycle(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session)

    files = {"file": ("bon.png", b"\x89PNG\r\n\x1a\nfake", "image/png")}
    up = await client.post("/api/v1/transactions/txn_sf/attachments", files=files)
    assert up.status_code == 201
    att_id = up.json()["id"]

    listing = await client.get("/api/v1/transactions/txn_sf/attachments")
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    dl = await client.get(f"/api/v1/transactions/txn_sf/attachments/{att_id}")
    assert dl.status_code == 200
    assert dl.content == b"\x89PNG\r\n\x1a\nfake"

    rm = await client.delete(f"/api/v1/transactions/txn_sf/attachments/{att_id}")
    assert rm.status_code == 200
    assert (await client.get("/api/v1/transactions/txn_sf/attachments")).json() == []


@pytest.mark.asyncio
async def test_attachment_rejects_bad_type(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session)
    files = {"file": ("evil.exe", b"MZ", "application/x-msdownload")}
    resp = await client.post("/api/v1/transactions/txn_sf/attachments", files=files)
    assert resp.status_code == 415


@pytest.mark.asyncio
async def test_attachment_rerun_ocr(client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _seed_account(db_session)

    attachment = TransactionAttachment(
        user_id=None,
        transaction_id=None,
        filename="receipt.png",
        storage_path="storage/attachments/_legacy/test.png",
        content_type="image/png",
        file_size=42,
        ocr_status=AttachmentOcrStatus.ocr_failed,
        extracted_amount=99.99,
        extracted_date=date(2026, 5, 10),
        ocr_amount_candidates=[
            {
                "amount": 99.99,
                "score": 3,
                "has_decimals": True,
                "has_currency": False,
                "line_has_total_keyword": True,
            }
        ],
    )
    db_session.add(attachment)
    await db_session.commit()
    await db_session.refresh(attachment)

    async def _noop_ocr(_attachment_id: int) -> None:
        return None

    monkeypatch.setattr(attachments_endpoint, "process_attachment_ocr", _noop_ocr)

    response = await client.post(f"/api/v1/transactions/attachments/{attachment.id}/rerun-ocr")
    assert response.status_code == 202
    data = response.json()
    assert data["ocr_status"] == "processing"
    assert data["extracted_amount"] is None
    assert data["extracted_date"] is None
    assert data["ocr_amount_candidates"] == []

    refreshed = await db_session.get(TransactionAttachment, attachment.id)
    assert refreshed is not None
    assert refreshed.ocr_status == AttachmentOcrStatus.processing
    assert refreshed.extracted_amount is None
    assert refreshed.extracted_date is None
    assert refreshed.ocr_amount_candidates is None


@pytest.mark.asyncio
async def test_receipt_ocr_backfill_only_targets_missing_candidates(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queued: list[int] = []

    class _SessionCtx:
        async def __aenter__(self) -> AsyncSession:
            return db_session

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

    def _session_factory() -> _SessionCtx:
        return _SessionCtx()

    monkeypatch.setattr(receipt_ocr_service, "AsyncSessionLocal", _session_factory)

    target = TransactionAttachment(
        user_id=None,
        transaction_id=None,
        filename="target.png",
        storage_path="storage/attachments/_legacy/target.png",
        content_type="image/png",
        file_size=42,
        ocr_status=AttachmentOcrStatus.unmatched,
        extracted_amount=8.99,
        extracted_date=date(2026, 6, 10),
        ocr_amount_candidates=None,
    )
    already_done = TransactionAttachment(
        user_id=None,
        transaction_id=None,
        filename="done.png",
        storage_path="storage/attachments/_legacy/done.png",
        content_type="image/png",
        file_size=42,
        ocr_status=AttachmentOcrStatus.unmatched,
        extracted_amount=8.99,
        extracted_date=date(2026, 6, 10),
        ocr_amount_candidates=[
            {
                "amount": 8.99,
                "score": 10,
                "has_decimals": True,
                "has_currency": False,
                "line_has_total_keyword": True,
            }
        ],
    )

    db_session.add_all([target, already_done])
    await db_session.commit()
    await db_session.refresh(target)

    async def _fake_process(attachment_id: int) -> None:
        queued.append(attachment_id)

    monkeypatch.setattr(receipt_ocr_service, "process_attachment_ocr", _fake_process)

    result = await receipt_ocr_service.backfill_unmatched_receipts_without_candidates(limit=10)

    assert result["queued"] == 1
    assert result["processed"] == 1
    assert result["failed"] == 0
    assert queued == [target.id]


@pytest.mark.asyncio
async def test_investment_crud(client: AsyncClient) -> None:
    create = await client.post(
        "/api/v1/investments",
        json={"name": "VWRL ETF", "kind": "etf", "current_value": 5000.0, "currency": "EUR"},
    )
    assert create.status_code == 201
    inv_id = create.json()["id"]

    listing = await client.get("/api/v1/investments")
    assert any(i["id"] == inv_id for i in listing.json())

    patch = await client.patch(
        f"/api/v1/investments/{inv_id}", json={"current_value": 5500.0}
    )
    assert patch.status_code == 200
    assert patch.json()["current_value"] == 5500.0

    rm = await client.delete(f"/api/v1/investments/{inv_id}")
    assert rm.status_code == 200


@pytest.mark.asyncio
async def test_reconcile(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session, balance=200.0)
    await _seed_txn(db_session, id="t1", amount=-25.0)
    await _seed_txn(db_session, id="t2", amount=100.0)

    check = await client.get("/api/v1/accounts/acc_sf/reconcile")
    assert check.status_code == 200
    body = check.json()
    assert body["derived_balance"] == 75.0
    assert body["difference"] == 125.0

    applied = await client.post("/api/v1/accounts/acc_sf/reconcile")
    assert applied.status_code == 200
    assert applied.json()["balance"] == 75.0


@pytest.mark.asyncio
async def test_currency_exposure(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session, id="acc_eur", iban="NL01EUR00000001", balance=100.0, currency="EUR")
    await _seed_account(db_session, id="acc_usd", iban="NL01USD00000001", balance=200.0, currency="USD")
    db_session.add(ExchangeRate(currency="USD", rate=0.5, source="test"))
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/currency-exposure")
    assert resp.status_code == 200
    by_ccy = {row["currency"]: row for row in resp.json()}
    assert by_ccy["USD"]["balance_eur"] == 100.0
    assert by_ccy["EUR"]["balance_eur"] == 100.0
    assert by_ccy["USD"]["rate_is_fallback"] is False
    assert by_ccy["EUR"]["rate_is_fallback"] is False


@pytest.mark.asyncio
async def test_currency_exposure_flags_missing_rate_as_fallback(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#166: a currency with no loaded exchange rate is valued 1:1 as EUR --
    rate_is_fallback must disclose that instead of looking like a real 0.92-style rate."""
    await _seed_account(db_session, id="acc_gbp", iban="NL01GBP00000001", balance=50.0, currency="GBP")
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/currency-exposure")
    assert resp.status_code == 200
    gbp = next(row for row in resp.json() if row["currency"] == "GBP")
    assert gbp["rate"] == 1.0
    assert gbp["rate_is_fallback"] is True


@pytest.mark.asyncio
async def test_annual_report_data_and_no_export(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session, id="inc", booking_date=date(2026, 3, 1), amount=2000.0)
    await _seed_txn(db_session, id="exp", booking_date=date(2026, 3, 5), amount=-500.0)

    rep = await client.get("/api/v1/dashboard/annual?year=2026")
    assert rep.status_code == 200
    body = rep.json()
    assert body["total_income"] == 2000.0
    assert body["total_expenses"] == 500.0
    march = next(m for m in body["months"] if m["month"] == 3)
    assert march["net"] == 1500.0

    # THE EXPORT IS GONE (#734): the annual PDF and workbook were the old report product. The
    # data endpoint stays for the phone until #644 moves it onto the builder.
    gone = await client.get("/api/v1/dashboard/annual/export?year=2026&fmt=xlsx")
    assert gone.status_code == 404


@pytest.mark.asyncio
async def test_annual_report_withholds_a_year_it_cannot_convert(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """1000 JPY with no loaded rate used to be counted as EUR 1000 of expenses, with a
    `fx_fallback_used` flag beside it — the finding behind #166 read: "valued 1:1 as EUR ... the annual
    report must self-declare that". The flag was true and the number was wrong by a factor of
    about 160, and a year-end report is read long after anyone can ask about the flag.

    So the totals are withheld and the flag is replaced by the currency that would settle it. The
    year, the months and the categories all stay: which months exist is not in question."""
    await _seed_account(db_session)
    await _seed_txn(
        db_session, id="jpy_exp", booking_date=date(2026, 4, 1), amount=-1000.0, currency="JPY"
    )
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/annual?year=2026")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_expenses"] is None
    assert body["total_net"] is None
    assert body["unconvertible_currencies"] == ["JPY"]
    assert len(body["months"]) == 12, "the calendar is not in doubt"
    assert body["months"][3]["expenses"] is None, "April is the month that holds it"
    assert body["months"][0]["expenses"] == 0.0, "January is empty, which is a measurement"


@pytest.mark.asyncio
async def test_annual_report_names_no_currency_when_every_rate_is_there(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    await _seed_txn(db_session, id="eur_exp", booking_date=date(2026, 4, 1), amount=-100.0)
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/annual?year=2026")
    assert resp.status_code == 200
    body = resp.json()
    assert body["unconvertible_currencies"] == []
    assert body["total_expenses"] == 100.0


@pytest.mark.asyncio
async def test_annual_report_converts_foreign_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """M2: the annual report totals FX-convert instead of summing mixed currencies 1:1."""
    from app.models.exchange_rate import ExchangeRate

    await _seed_account(db_session)  # acc_sf, EUR
    await _seed_account(db_session, id="acc_usd", iban="NL09USD0000000001", currency="USD")
    # 1 USD = 0.80 EUR: an ECB quote, which the exact conversion reads (#1849).
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    await db_session.flush()
    await _seed_txn(db_session, id="i_eur", account_id="acc_sf",
                    booking_date=date(2026, 3, 1), amount=1000.0, category_id=None)
    await _seed_txn(db_session, id="i_usd", account_id="acc_usd", currency="USD",
                    booking_date=date(2026, 3, 1), amount=1000.0, category_id=None)
    await _seed_txn(db_session, id="e_eur", account_id="acc_sf",
                    booking_date=date(2026, 3, 5), amount=-200.0, category_id="cat_groceries")
    await _seed_txn(db_session, id="e_usd", account_id="acc_usd", currency="USD",
                    booking_date=date(2026, 3, 5), amount=-100.0, category_id="cat_groceries")

    body = (await client.get("/api/v1/dashboard/annual?year=2026")).json()
    assert body["total_income"] == 1800.0    # 1000 EUR + 1000 USD@0.8
    assert body["total_expenses"] == 280.0   # 200 EUR + 100 USD@0.8
    groc = next(c for c in body["categories"] if c["category_id"] == "cat_groceries")
    assert groc["total"] == 280.0


@pytest.mark.asyncio
async def test_savings_goals(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account(
        db_session,
        id="acc_save",
        iban="NL01SAVE0000001",
        balance=3000.0,
        is_manual=True,
        savings_goal=10000.0,
        savings_target_date=date(2026, 12, 1),
    )
    resp = await client.get("/api/v1/dashboard/savings-goals")
    assert resp.status_code == 200
    goals = resp.json()
    assert len(goals) == 1
    goal = goals[0]
    assert goal["account_id"] == "acc_save"
    assert goal["goal"] == 10000.0
    assert 0 < goal["progress"] < 1


# ── #734: the previous year has three states, and none of them is a fabricated zero ──────────


@pytest.mark.asyncio
async def test_a_real_zero_last_year_is_a_measurement_and_prints_as_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """F12: zero is a measurement and reads as € 0,00. A previous year with rows and no expense
    among them has expenses of zero — a sum over its rows, not a fabricated one — and the dash is
    reserved for what could not be measured."""
    await _seed_account(db_session)
    await _seed_txn(db_session, id="py_inc0", booking_date=date(2025, 6, 1), amount=42000.0)
    await _seed_txn(db_session, id="cy_inc0", booking_date=date(2026, 3, 1), amount=2000.0)
    await db_session.flush()

    body = (await client.get("/api/v1/dashboard/annual?year=2026")).json()
    assert body["prev_year_has_data"] is True
    assert body["prev_year_expenses"] == 0.0 and body["prev_year_net"] == 42000.0
