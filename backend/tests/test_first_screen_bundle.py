"""The first screen's one read (#2696) answers every part with the bytes its own route gives.

THE GOLDEN TEST. For each case, the first screen's 22 reads are made one by one, the way the page
made them before, and then once through `GET /first-screen`; the bundle must be, byte for byte,
those answers in that order. The board's 14 reads below the fold, bundled just after, the same. The cases are the ones the money can go wrong in: the Dutch and the
American household (two bases), a rate that is missing and one that is stale, the salary month,
the 1st of a month, December into January, and an installation with nothing in it. Every request
gets a session of its own, as in the service, and the clock stands still, so nothing but the route
can make two answers differ.

Beside it, what the bundle must not do: answer without a browser session, reach a path outside the
first screen's list, skip a part's own gate, or let one part's failure take the others down.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
import time_machine
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import delete, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_overlay_db, require_api_token
from app.api.v1.endpoints import first_screen
from app.core.config import get_settings
from app.main import app
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import demo_data, settings_store
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import _complete_setup

pytestmark = pytest.mark.asyncio

ZONE = ZoneInfo("Europe/Amsterdam")
BUNDLE = "/api/v1/first-screen"


def _month_start(day: date, months_back: int = 0) -> date:
    total = day.year * 12 + day.month - 1 - months_back
    return date(total // 12, total % 12 + 1, 1)


def _same_day_last_month(day: date) -> date:
    start = _month_start(day, 1)
    end_of_that_month = _month_start(day) - timedelta(days=1)
    return start.replace(day=min(day.day, end_of_that_month.day))


def first_screen_reads(today: date, window: tuple[date, date] | None = None) -> list[str]:
    """The 22 reads of the first screen at 1440x900, with the windows the page asks them for."""
    start, end = window or (_month_start(today), today)
    prev = f"from_date={_month_start(start, 1)}&to_date={_same_day_last_month(end)}"
    period = f"from_date={start}&to_date={end}"
    trend = f"from_date={_month_start(today, 13)}&to_date={today}"
    return [
        "/api/v1/preferences",
        "/api/v1/region",
        "/api/v1/system/config",
        "/api/v1/activity/recent",
        "/api/v1/sync/status",
        "/api/v1/accounts",
        "/api/v1/questions/strip",
        "/api/v1/dashboard/alerts",
        "/api/v1/dashboard/insights",
        "/api/v1/dashboard/safe-to-spend",
        "/api/v1/assets?include_inactive=false",
        f"/api/v1/dashboard/summary?{prev}",
        f"/api/v1/dashboard/summary?{period}",
        "/api/v1/dashboard/first-whole-month",
        f"/api/v1/dashboard/net-worth-history?{trend}",
        f"/api/v1/dashboard/net-worth-entries?{trend}",
        "/api/v1/system/fx/rates",
        "/api/v1/categories",
        f"/api/v1/dashboard/financial-health?{period}",
        f"/api/v1/dashboard/categories?{period}",
        f"/api/v1/dashboard/daily-spend?{period}",
        "/api/v1/transactions/date-range",
    ]


def board_reads(today: date, window: tuple[date, date] | None = None) -> list[str]:
    """The reads of the board's cards below the fold at 1440x900, bundled just after the first screen."""
    start, end = window or (_month_start(today), today)
    period = f"from_date={start}&to_date={end}"
    return [
        "/api/v1/accounts/summary",
        f"/api/v1/transactions?page=1&page_size=10&exclude_internal=false&{period}",
        "/api/v1/dashboard/recurring",
        f"/api/v1/transactions/summary?exclude_internal=false&{period}&sides=true",
        "/api/v1/dashboard/forecast",
        "/api/v1/investments?include_inactive=false",
        f"/api/v1/dashboard/income-sources?{period}",
        "/api/v1/investments/summary",
        "/api/v1/dashboard/savings-goals",
        f"/api/v1/budgets/envelopes?month_key={today:%Y-%m}",
        "/api/v1/dashboard/currency-exposure",
        f"/api/v1/dashboard/multi-category-trend?year={today.year}",
        f"/api/v1/dashboard/multi-category-trend?year={today.year - 1}",
        f"/api/v1/dashboard/cashflow?from_date={_month_start(today, 11)}",
    ]


@pytest_asyncio.fixture
async def per_request_client(client: AsyncClient, own_session: None) -> AsyncIterator[AsyncClient]:
    """The suite's client, but every request on a session of its own, as the service runs."""

    async def per_request_db() -> AsyncGenerator[AsyncSession, None]:
        async with TestAsyncSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = per_request_db
    app.dependency_overrides[get_overlay_db] = per_request_db
    yield client


async def _signed_in(client: AsyncClient) -> None:
    await _complete_setup(client)
    assert client.cookies, "the setup left no session to read with"


def _expected_bundle(answers: list[tuple[int, bytes]]) -> bytes:
    parts = [b'{"status":200,"body":' + body + b"}" if code == 200 else b'{"status":%d}' % code for code, body in answers]
    return b'{"parts":[' + b",".join(parts) + b"]}"


async def _assert_bundle_is_the_routes(client: AsyncClient, reads: list[str]) -> dict[str, bytes]:
    """The bundle equals the routes' own answers; those answers, by read, for the case's own checks."""
    one_by_one = []
    for url in reads:
        resp = await client.get(url)
        one_by_one.append((resp.status_code, resp.content))
    bundled = await client.get(BUNDLE, params=[("part", url) for url in reads])
    assert bundled.status_code == 200, bundled.text
    if bundled.content == _expected_bundle(one_by_one):
        # Every part answered, and with money in it: a case of only refusals compares nothing.
        assert all(code == 200 for code, _ in one_by_one), [(u, c) for u, (c, _) in zip(reads, one_by_one, strict=True) if c != 200]
        return {url: body for url, (_, body) in zip(reads, one_by_one, strict=True)}
    parts = json.loads(bundled.content)["parts"]
    for url, (code, body), part in zip(reads, one_by_one, parts, strict=True):
        again = await client.get(url)
        stable = (again.status_code, again.content) == (code, body)
        assert part["status"] == code, f"{url}: the bundle said {part['status']}, the route {code}"
        if code == 200:
            assert json.dumps(part["body"]).encode() == json.dumps(json.loads(body)).encode(), (
                f"{url}: the bundle's part differs from the route's answer"
                + ("" if stable else " (and the route itself answered differently a second time)")
            )
    pytest.fail("the parts match one by one but the bundle's bytes do not (order or framing)")


def _answer(answers: dict[str, bytes], path: str) -> object:
    """The answer of the read on `path`; the current window's where a path is read twice (the last)."""
    return json.loads([body for url, body in answers.items() if url.partition("?")[0] == path][-1])


async def _seed(db: AsyncSession, household: str) -> None:
    """The demo household on an otherwise empty ledger, its settings read the way a start reads them."""
    await db.execute(text("DELETE FROM categories"))
    await db.commit()
    # The builder writes its rows in its own order, as the demo's own database takes them; the
    # suite's database checks foreign keys, so they wait until the household is whole.
    await db.execute(text("PRAGMA foreign_keys = OFF"))
    try:
        await db.run_sync(demo_data.build_household, household)
        await db.commit()
    finally:
        await db.execute(text("PRAGMA foreign_keys = ON"))
        await db.commit()
    await settings_store.load_settings_overrides(db)


async def _add_foreign_money(db: AsyncSession, today: date, currency: str) -> None:
    """An account in another currency than the base, with a balance and a charge this month: figures
    that cannot be shown without that currency's rate."""
    db.add(Account(
        id="golden-foreign", iban="MANUAL-GOLDEN-FOREIGN", name="Card abroad", balance=1234.56,
        currency=currency, is_active=True, is_manual=True, is_own_account=True, manual_account_kind=None,
        savings_goal=None,
    ))
    db.add(Transaction(
        id="golden-foreign-charge", account_id="golden-foreign", booking_date=today.replace(day=1),
        amount=-87.65, currency=currency, counterparty_name="Diner", description="Dinner",
        category_id="cat_dining",
    ))
    await db.commit()


async def _seed_edge_ledger(db: AsyncSession, today: date) -> None:
    """Where the money is easiest to get wrong, on an empty installation: four own accounts in three
    currencies (each foreign one with its rate), a month with bookings, then a month with none (the
    comparison window of the summary), then this month with spending in every currency and a move
    from the current account to the savings account (an internal transfer, out of every total)."""
    stamp = datetime(today.year, today.month, today.day, 6, 0, tzinfo=ZONE)
    for currency, quote in (("USD", "1.0843"), ("GBP", "0.8611")):
        # As the ECB publishes it: units per euro, the rate its inverse.
        rate = 1 / float(quote)
        db.add(ExchangeRate(currency=currency, rate=rate, quote=quote, source="ecb", updated_at=stamp))
        for back in range(0, 75):
            db.add(ExchangeRateHistory(
                currency=currency, day=today - timedelta(days=back), rate=rate, quote=quote, source="ecb"
            ))
    accounts = (("edge-eur", "EUR", 2500.10), ("edge-save", "EUR", 10000.00), ("edge-usd", "USD", 812.40), ("edge-gbp", "GBP", 233.33))
    for account_id, currency, balance in accounts:
        db.add(Account(
            id=account_id, iban=f"NL00EDGE{account_id[5:].upper():0>10}", name=f"Edge {account_id}", balance=balance,
            currency=currency, is_active=True, is_manual=False, is_own_account=True,
        ))
    await db.flush()
    full = _month_start(today, 2)  # two months back: bookings; the month after it: none
    rows = [
        ("edge-1", "edge-eur", full.replace(day=3), 3150.00, "EUR", "Employer", "cat_salary"),
        ("edge-2", "edge-eur", full.replace(day=5), -1250.00, "EUR", "Landlord", "cat_housing"),
        ("edge-3", "edge-usd", full.replace(day=9), -41.99, "USD", "Shop", "cat_shopping"),
        ("edge-4", "edge-gbp", full.replace(day=17), -18.75, "GBP", "Cafe", "cat_dining"),
        ("edge-5", "edge-eur", today.replace(day=1), -96.40, "EUR", "Grocer", "cat_groceries"),
        ("edge-6", "edge-usd", today.replace(day=1), 120.00, "USD", "Client", "cat_income_other"),
        ("edge-7", "edge-gbp", today.replace(day=1), -9.99, "GBP", "Stream", "cat_entertainment"),
    ]
    for tx_id, account_id, day, amount, currency, party, category in rows:
        db.add(Transaction(
            id=tx_id, account_id=account_id, booking_date=day, value_date=day, amount=amount, currency=currency,
            counterparty_name=party, description=party, category_id=category,
        ))
    for tx_id, account_id, amount in (("edge-move-out", "edge-eur", -500.00), ("edge-move-in", "edge-save", 500.00)):
        db.add(Transaction(
            id=tx_id, account_id=account_id, booking_date=today.replace(day=1), value_date=today.replace(day=1),
            amount=amount, currency="EUR", counterparty_name="Own savings", description="To savings", category_id="cat_internal",
            is_internal_transfer=True,
        ))
    await db.commit()


CASES = {
    # (today, household or None, what to do to the seeded data)
    "nl-mid-month": (date(2026, 11, 11), "nl", None),
    "us-mid-month": (date(2026, 11, 11), "us", None),
    "nl-missing-rate": (date(2026, 11, 11), "nl", "missing"),
    "us-stale-rate": (date(2026, 11, 11), "us", "stale"),
    "nl-salary-month": (date(2026, 11, 11), "nl", "salary"),
    "nl-first-of-month": (date(2026, 12, 1), "nl", None),
    "us-december-into-january": (date(2027, 1, 2), "us", None),
    "empty-installation": (date(2026, 11, 11), None, None),
    "edge-three-currencies-an-empty-month-a-transfer": (date(2026, 11, 11), None, "edge"),
}


@pytest.mark.parametrize("case", list(CASES))
async def test_every_part_is_byte_for_byte_its_own_route(
    case: str, per_request_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    today, household, change = CASES[case]
    with time_machine.travel(datetime(today.year, today.month, today.day, 9, 30, tzinfo=ZONE), tick=False):
        if household:
            await _seed(db_session, household)
        if change == "edge":
            await _seed_edge_ledger(db_session, today)
        if change in ("missing", "stale"):
            await _add_foreign_money(db_session, today, "EUR" if household == "us" else "USD")
        if change == "missing":
            # The dollar's rate is gone, today's and its history: a figure in dollars has no euro value.
            await db_session.execute(delete(ExchangeRateHistory).where(ExchangeRateHistory.currency == "USD"))
            await db_session.execute(delete(ExchangeRate).where(ExchangeRate.currency == "USD"))
            await db_session.commit()
        elif change == "stale":
            old = datetime.now(ZONE) - timedelta(days=40)
            await db_session.execute(update(ExchangeRate).values(updated_at=old))
            await db_session.execute(update(ExchangeRateHistory).values(day=old.date()))
            await db_session.commit()
        elif change == "salary":
            # Paid on the 25th, so the salary month is not the calendar month.
            monkeypatch.setattr(get_settings(), "SALARY_CYCLE_ENABLED", True)
            monkeypatch.setattr(get_settings(), "SALARY_DAY_AUTO", False)
            monkeypatch.setattr(get_settings(), "SALARY_DAY", 25)
        await _signed_in(per_request_client)
        window = None
        if change == "salary":
            periods = await per_request_client.get("/api/v1/dashboard/salary-periods")
            assert periods.status_code == 200, periods.text
            assert periods.json(), "the salary month case found no salary month"
            first = periods.json()[0]
            window = (date.fromisoformat(first["from_date"]), date.fromisoformat(first["to_date"]))
            assert window[0].day != 1, f"the salary month is the calendar month: {window}"
        answers = await _assert_bundle_is_the_routes(per_request_client, first_screen_reads(today, window))
        # The board's bundle, just after: each card's figures are its route's own bytes too.
        board = await _assert_bundle_is_the_routes(per_request_client, board_reads(today, window))
        listed = _answer(board, "/api/v1/transactions")
        assert isinstance(listed, dict)
        # The list compared rows of the case, not an empty page (the empty installation has none).
        assert (listed["total"] == 0) == (household is None and change != "edge"), listed["total"]
        # WHAT THE CASE IS ABOUT IS IN THE ANSWERS, so the equality above compared it, not a case
        # that came out the same as another.
        summary = _answer(answers, "/api/v1/dashboard/summary")
        assert isinstance(summary, dict)
        if change == "edge":
            # The comparison window is the empty month; this month holds money in all three
            # currencies, and the move to savings is in no total.
            empty = json.loads(answers[next(u for u in answers if "/dashboard/summary?" in u)])
            assert (empty["total_income_month"], empty["total_expenses_month"]) == (0, 0), empty
            # 120 USD at 1.0843 in; 96.40 EUR and 9.99 GBP at 0.8611 out; the 500 to savings in neither.
            assert summary["net_worth"] is not None
            assert (summary["total_income_month"], summary["total_expenses_month"]) == (110.67, 108.0)
            assert summary["fx_estimate_currencies"] == []
            accounts = _answer(answers, "/api/v1/accounts")
            assert isinstance(accounts, list)
            assert {a["currency"] for a in accounts} == {"EUR", "USD", "GBP"}
        elif household is None:
            assert _answer(answers, "/api/v1/accounts") == []
        elif change == "missing":
            # The account in dollars has no euro value: net worth and safe to spend are withheld.
            assert summary["net_worth"] is None
            safe = _answer(answers, "/api/v1/dashboard/safe-to-spend")
            assert isinstance(safe, dict) and safe["safe_to_spend"] is None
        elif change == "stale":
            assert b"stale_fx_rate" in answers[next(u for u in answers if "/dashboard/summary?" in u)]
        else:
            assert summary["net_worth"] is not None


# THE PAGE'S BATCHES (#2696): the page bundles the reads of each task of the first load until the
# first screen is in, so a production build sends the shell's two reads, then its four, then the
# dashboard's, each as a bundle of its own. Each must be, byte for byte, its routes' answers.
PAGE_BATCHES = (2, 6)


@pytest.mark.parametrize("case", ["nl-mid-month", "us-stale-rate", "edge-three-currencies-an-empty-month-a-transfer"])
async def test_each_bundle_of_the_page_is_its_routes(
    case: str, per_request_client: AsyncClient, db_session: AsyncSession
) -> None:
    today, household, change = CASES[case]
    with time_machine.travel(datetime(today.year, today.month, today.day, 9, 30, tzinfo=ZONE), tick=False):
        if household:
            await _seed(db_session, household)
        if change == "edge":
            await _seed_edge_ledger(db_session, today)
        elif change == "stale":
            await _add_foreign_money(db_session, today, "EUR")
            old = datetime.now(ZONE) - timedelta(days=40)
            await db_session.execute(update(ExchangeRate).values(updated_at=old))
            await db_session.execute(update(ExchangeRateHistory).values(day=old.date()))
            await db_session.commit()
        await _signed_in(per_request_client)
        reads = first_screen_reads(today)
        cuts = [0, *PAGE_BATCHES, len(reads)]
        batches = [reads[a:b] for a, b in zip(cuts, cuts[1:], strict=False)]
        assert [len(b) for b in batches] == [2, 4, 16]
        whole: dict[str, bytes] = {}
        for batch in batches:
            whole |= await _assert_bundle_is_the_routes(per_request_client, batch)
        # The batches together answer what the one bundle answers.
        assert await _assert_bundle_is_the_routes(per_request_client, reads) == whole
        # And the page's three on their way at once, as a slow first bundle leaves them.
        at_once = await asyncio.gather(
            *(per_request_client.get(BUNDLE, params=[("part", url) for url in batch]) for batch in batches)
        )
        for batch, bundled in zip(batches, at_once, strict=True):
            assert bundled.status_code == 200, bundled.text
            assert bundled.content == _expected_bundle([(200, whole[url]) for url in batch])


async def test_the_list_of_reads_is_the_routes_list() -> None:
    """The test asks what the bundle answers: every path of the first screen and the board, and no other."""
    paths = {url.partition("?")[0] for url in first_screen_reads(date(2026, 11, 11))}
    assert paths == first_screen.FIRST_SCREEN_PATHS
    board = {url.partition("?")[0] for url in board_reads(date(2026, 11, 11))}
    assert board == first_screen.BOARD_PATHS
    assert not paths & board


@pytest.mark.parametrize("name", ["FIRST_SCREEN_PATHS", "BOARD_PATHS"])
async def test_the_page_names_the_same_list(name: str) -> None:
    """`frontend/src/lib/first-screen.ts` bundles exactly the paths this route answers: a drift
    would only send those reads on their own again, silently."""
    source = (Path(__file__).resolve().parents[2] / "frontend/src/lib/first-screen.ts").read_text()
    block = source.split(f"{name}: ReadonlySet<string> = new Set([", 1)[1].split("]);", 1)[0]
    assert set(re.findall(r'"(/api/v1/[^"]+)"', block)) == getattr(first_screen, name)


async def test_without_a_session_the_bundle_answers_401(per_request_client: AsyncClient) -> None:
    await _signed_in(per_request_client)
    per_request_client.cookies.clear()
    resp = await per_request_client.get(BUNDLE, params=[("part", "/api/v1/accounts")])
    assert resp.status_code == 401
    assert b"parts" not in resp.content


async def test_the_machine_token_is_no_browser_session(
    per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`enforce_auth` lets the machine token through; `require_user` on the bundle does not."""
    await _signed_in(per_request_client)
    per_request_client.cookies.clear()
    token = "t" * 40
    monkeypatch.setattr(get_settings(), "API_TOKEN", token)
    resp = await per_request_client.get(
        BUNDLE, params=[("part", "/api/v1/accounts")], headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 401


@pytest.mark.parametrize(
    "wanted",
    [
        "/api/v1/auth/me",
        "/api/v1/transactions/export",
        "/api/v1/system/update/check",
        "/api/v1/system/database/download",
        "/api/v1/first-screen?part=/api/v1/accounts",
        "/api/v1/dashboard/../system/config",
        "/api/v1//accounts",
        "/api/v1/accounts/",
        "/api/v1/Accounts",
        "/api/v1/accounts%2F",
        "api/v1/accounts",
        "/api/v1/dashboard/summary?from_date=2026-11-01&to_date=2026-11-11#x" + "y" * 600,
        "/api/v1/dashboard/summary?from_date=2026-11-01&to_date=é",
    ],
)
async def test_a_part_outside_the_first_screen_is_refused_and_never_run(
    wanted: str, per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _signed_in(per_request_client)
    ran: list[str] = []
    real = first_screen._dispatch

    async def spy(app_: object, scope: dict) -> tuple[int, bytes | None]:
        ran.append(scope["path"])
        return await real(app_, scope)  # type: ignore[arg-type]  # the spy passes the app through

    monkeypatch.setattr(first_screen, "_dispatch", spy)
    resp = await per_request_client.get(BUNDLE, params=[("part", wanted), ("part", "/api/v1/accounts")])
    assert resp.status_code == 200
    parts = resp.json()["parts"]
    assert parts[0] == {"status": 400}
    assert parts[1]["status"] == 200
    assert ran == ["/api/v1/accounts"]


async def test_more_parts_than_the_first_screen_has_are_refused(per_request_client: AsyncClient) -> None:
    await _signed_in(per_request_client)
    resp = await per_request_client.get(
        BUNDLE, params=[("part", "/api/v1/accounts")] * (first_screen.MAX_PARTS + 1)
    )
    assert resp.status_code == 422


async def test_a_part_keeps_its_own_routers_gate(per_request_client: AsyncClient) -> None:
    """`/system` and `/region` sit behind `require_api_token` on their include: it runs per part."""
    await _signed_in(per_request_client)

    async def refuse() -> None:
        raise HTTPException(status_code=403, detail="refused by the part's own gate")

    app.dependency_overrides[require_api_token] = refuse
    alone = await per_request_client.get("/api/v1/system/config")
    resp = await per_request_client.get(
        BUNDLE, params=[("part", "/api/v1/system/config"), ("part", "/api/v1/region"), ("part", "/api/v1/accounts")]
    )
    assert alone.status_code == 403
    assert [p["status"] for p in resp.json()["parts"]] == [403, 403, 200]


async def test_one_failing_part_is_that_parts_500_only(
    per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _signed_in(per_request_client)
    real = first_screen._dispatch

    async def fail_preferences(app_: object, scope: dict) -> tuple[int, bytes | None]:
        if scope["path"] == "/api/v1/preferences":
            raise RuntimeError("fixture-canary")
        return await real(app_, scope)  # type: ignore[arg-type]  # the spy passes the app through

    monkeypatch.setattr(first_screen, "_dispatch", fail_preferences)
    resp = await per_request_client.get(
        BUNDLE, params=[("part", "/api/v1/preferences"), ("part", "/api/v1/accounts")]
    )
    assert resp.status_code == 200
    assert [p["status"] for p in resp.json()["parts"]] == [500, 200]


async def test_a_part_runs_with_the_bundles_request_id(
    per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log ties each part to the bundle it came in: the part carries the bundle's request id."""
    await _signed_in(per_request_client)
    seen: list[str | None] = []
    real = first_screen._dispatch

    async def spy(app_: object, scope: dict) -> tuple[int, bytes | None]:
        seen.append(dict(scope["headers"]).get(b"x-request-id", b"").decode() or None)
        return await real(app_, scope)  # type: ignore[arg-type]  # the spy passes the app through

    monkeypatch.setattr(first_screen, "_dispatch", spy)
    resp = await per_request_client.get(BUNDLE, params=[("part", "/api/v1/accounts")])
    assert seen == [resp.headers["x-request-id"]]


async def test_the_parts_run_a_few_at_a_time_and_answer_in_the_order_named(
    per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2827 F6: one part after another left a long ledger's SQLite time unoverlapped, and the bundle
    was slower than the fan-out it replaced. The parts run `PART_CONCURRENCY` at a time, never more,
    and the answer keeps the order the page named, whichever part finishes first."""
    await _signed_in(per_request_client)
    reads = sorted(first_screen.FIRST_SCREEN_PATHS)
    running = 0
    most = 0

    async def slow(app_: object, scope: dict) -> tuple[int, bytes | None]:
        nonlocal running, most
        running += 1
        most = max(most, running)
        # The later a part is named, the sooner it finishes: an answer in finishing order is caught.
        await asyncio.sleep(0.002 * (len(reads) - reads.index(scope["path"])))
        running -= 1
        return 200, json.dumps({"path": scope["path"]}).encode()

    monkeypatch.setattr(first_screen, "_dispatch", slow)
    resp = await per_request_client.get(BUNDLE, params=[("part", p) for p in reads])
    assert resp.status_code == 200
    assert [part["body"]["path"] for part in resp.json()["parts"]] == reads
    assert most > 1, "the parts ran one after another"
    assert most == first_screen.PART_CONCURRENCY
    assert first_screen.PART_CONCURRENCY <= 4


async def test_the_boards_parts_run_two_at_a_time_and_answer_in_the_order_named(
    per_request_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The board's parts have a gate of their own (#2696): all at once they ran past the pool and the
    bundle was twice as slow as the fan-out; two at a time it is faster than the fan-out."""
    await _signed_in(per_request_client)
    reads = sorted(first_screen.BOARD_PATHS)
    running = 0
    most = 0

    async def slow(app_: object, scope: dict) -> tuple[int, bytes | None]:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.002 * (len(reads) - reads.index(scope["path"])))
        running -= 1
        return 200, json.dumps({"path": scope["path"]}).encode()

    monkeypatch.setattr(first_screen, "_dispatch", slow)
    resp = await per_request_client.get(BUNDLE, params=[("part", p) for p in reads])
    assert resp.status_code == 200
    assert [part["body"]["path"] for part in resp.json()["parts"]] == reads
    assert most == first_screen.BOARD_CONCURRENCY == 2
