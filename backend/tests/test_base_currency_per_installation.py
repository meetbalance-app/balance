"""The base currency per installation (#1851, ADR-0045): chosen at the first start from the country,
fixed once the ledger has data.

The rules, one test each:
- at the first start the base follows the country: its currency where the ECB quotes it, else EUR;
- a currency the ECB does not quote is refused, and the answer says why;
- once the ledger has data (an account, a transaction, a manual asset, an investment or a crypto
  wallet, or since #1999 a budget or a stored moment that holds money) the base cannot change: an
  explicit choice is refused, a new country leaves it;
- an existing installation, which #1847's migration gave the row EUR, keeps the euro;
- the American demo household computes in dollars, and the Dutch one in euros.

Every read goes through `/region` and `fx.get_base_currency`, the read every converted money path
makes, so the test measures what a figure is computed in, not only what a setting says.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import apply_db_overrides
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.services import demo_data, fx
from tests.schema_template import create_schema

# Every test here starts as a new installation does, its categories without a budget (#1999).
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("fresh_installation")]


@pytest.fixture(autouse=True)
def _the_country_goes_with_the_test() -> Iterator[None]:
    """A country written here is the settings layer's until the next database reset; a test of
    this worker that reads the layer without one must not find it."""
    yield
    apply_db_overrides({})


async def _stored(db: AsyncSession) -> str | None:
    db.expire_all()
    return await db.scalar(select(AppSetting.value).where(AppSetting.key == "BASE_CURRENCY"))


async def _base_read(db: AsyncSession) -> str:
    """The base as a money path reads it, in a session that has not read it before."""
    db.info.pop("balance.base_currency", None)
    return await fx.get_base_currency(db)


# ── the first start: the base follows the country ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("country", "base"),
    [
        ("US", "USD"), ("GB", "GBP"), ("JP", "JPY"), ("CH", "CHF"), ("CA", "CAD"), ("SE", "SEK"),
        # The euro area keeps the euro.
        ("NL", "EUR"), ("DE", "EUR"), ("BG", "EUR"),
        # A currency the ECB does not quote: the dirham, the rouble (suspended since 2022), the
        # Egyptian pound. And Antarctica, where the country table names no currency at all.
        ("AE", "EUR"), ("RU", "EUR"), ("EG", "EUR"), ("AQ", "EUR"),
    ],
)
async def test_the_first_start_takes_the_countrys_currency_where_the_ecb_quotes_it(
    client: AsyncClient, db_session: AsyncSession, country: str, base: str
) -> None:
    response = await client.put("/api/v1/region", json={"country": country})
    assert response.status_code == 200, response.text
    assert response.json()["base_currency"] == base
    assert response.json()["base_currency_fixed"] is False
    assert await _stored(db_session) == base
    assert await _base_read(db_session) == base
    assert (await client.get("/api/v1/region")).json()["base_currency"] == base


async def test_an_empty_ledger_takes_a_base_chosen_outright(client: AsyncClient, db_session: AsyncSession) -> None:
    """A reader in a country whose currency the ECB does not quote can still pick one it does."""
    await client.put("/api/v1/region", json={"country": "AE"})
    response = await client.put("/api/v1/region", json={"base_currency": "usd"})
    assert response.status_code == 200, response.text
    assert response.json()["base_currency"] == "USD"
    assert await _base_read(db_session) == "USD"


async def test_the_options_offer_every_currency_the_ecb_quotes_and_the_euro(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/region/options")).json()
    assert len(body["base_currencies"]) == 30
    assert body["base_currencies"] == sorted(body["base_currencies"])
    assert {"EUR", "USD", "GBP", "JPY", "CHF"} <= set(body["base_currencies"])
    assert not {"AED", "RUB", "BGN", "EGP"} & set(body["base_currencies"])
    by_code = {c["code"]: c for c in body["countries"]}
    assert (by_code["US"]["base_currency"], by_code["AE"]["base_currency"]) == ("USD", "EUR")
    assert (by_code["AE"]["currency"], by_code["NL"]["base_currency"]) == ("AED", "EUR")


# ── a currency without an ECB quote is refused, with the reason ───────────────────────────────


# BGN, BTC and XYZ left this list with #1886: none is a code ISO 4217 lists now (the lev went with
# Bulgaria's euro), so each is refused before the ECB is asked (`test_currency_entry.py`).
@pytest.mark.parametrize("code", ["AED", "RUB", "KWD"])
async def test_a_currency_the_ecb_does_not_quote_is_refused_with_the_reason(
    client: AsyncClient, db_session: AsyncSession, code: str
) -> None:
    response = await client.put("/api/v1/region", json={"base_currency": code})
    assert response.status_code == 422, response.text
    reason = response.json()["detail"]
    assert isinstance(reason, str) and code in reason and "ECB" in reason
    assert await _base_read(db_session) == "EUR"


@pytest.mark.parametrize("code", ["DOLLAR", "BGN", "BTC", "XYZ"])
async def test_a_code_that_is_no_currency_code_is_refused(client: AsyncClient, db_session: AsyncSession, code: str) -> None:
    response = await client.put("/api/v1/region", json={"base_currency": code})
    assert response.status_code == 422 and code in response.text, response.text
    assert await _base_read(db_session) == "EUR"


# ── fixed once the ledger has data ────────────────────────────────────────────────────────────


def _account() -> Account:
    return Account(id="acc-1", iban="NL00TEST0000000001", name="Checking", balance=0.0, currency="EUR")


#: One row of each kind that fixes the base (`base_currency.ledger_has_data`).
_DATA: dict[str, Callable[[], object]] = {
    "an account": _account,
    "a transaction without an account": lambda: Transaction(
        id="tx-1", account_id=None, amount=-1.0, currency="EUR", counterparty_name="Bakery",
        booking_date=date(2026, 9, 1),
    ),
    "a manual asset": lambda: ManualAsset(id="asset-1", name="Bike", current_value=300.0, currency="EUR"),
    "an investment": lambda: Investment(id="inv-1", name="Fund", current_value=100.0, currency="EUR"),
    "a crypto wallet": lambda: CryptoWallet(id="w-1", label="Cold", blockchain="BTC", address="bc1qtest"),
}


@pytest.mark.parametrize("kind", list(_DATA))
async def test_the_base_is_fixed_once_the_ledger_has_data(
    client: AsyncClient, db_session: AsyncSession, kind: str
) -> None:
    db_session.add(_DATA[kind]())
    await db_session.commit()

    region = (await client.get("/api/v1/region")).json()
    assert (region["base_currency"], region["base_currency_fixed"]) == ("EUR", True)

    refused = await client.put("/api/v1/region", json={"base_currency": "USD"})
    assert refused.status_code == 409, refused.text
    reason = refused.json()["detail"]
    assert isinstance(reason, str) and "EUR" in reason and "fixed" in reason

    moved = await client.put("/api/v1/region", json={"country": "US"})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["country"], moved.json()["base_currency"]) == ("US", "EUR")
    assert await _base_read(db_session) == "EUR"

    # The base already held is no change, and is answered as one.
    assert (await client.put("/api/v1/region", json={"base_currency": "EUR"})).status_code == 200


async def test_categories_alone_are_no_data(client: AsyncClient, db_session: AsyncSession) -> None:
    """A new installation has its categories before it has a ledger, with no budget on them: the
    seeded ones are cleared (migration b3f6d21c8a47), and a budget is data (#1999)."""
    assert await db_session.scalar(select(Category.id).limit(1)) is not None
    region = (await client.get("/api/v1/region")).json()
    assert region["base_currency_fixed"] is False


# ── an existing installation keeps the euro ───────────────────────────────────────────────────


async def test_an_existing_installation_keeps_the_euro(client: AsyncClient, db_session: AsyncSession) -> None:
    """As #1847's migration left it: the row EUR and a ledger. Choosing a country does not move it."""
    db_session.add(AppSetting(key="BASE_CURRENCY", value="EUR"))
    db_session.add(_account())
    await db_session.commit()

    for body in ({"country": "GB"}, {"country": "US", "timezone": "America/New_York"}):
        response = await client.put("/api/v1/region", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["base_currency"] == "EUR"
    assert await _stored(db_session) == "EUR"
    assert await _base_read(db_session) == "EUR"


async def test_an_installation_without_the_row_reads_the_euro(client: AsyncClient) -> None:
    region = (await client.get("/api/v1/region")).json()
    assert region["base_currency"] == "EUR"


# ── the rates a base needs ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("base", "held", "needed"),
    [
        # A euro base needs every held currency's rate but the euro's, as before.
        ("EUR", ("EUR",), set()),
        ("EUR", ("EUR", "USD"), {"USD"}),
        # Another base needs its own as well, once anything else is held: every conversion runs
        # through the euro. A dollar ledger reads the dollar's while float paths fold to euros.
        ("USD", ("EUR",), {"USD"}),
        ("USD", ("USD", "GBP"), {"USD", "GBP"}),
        ("USD", ("USD",), {"USD"}),
        ("USD", (), set()),
    ],
)
async def test_a_base_that_is_not_the_euro_needs_its_own_rate(
    db_session: AsyncSession, base: str, held: tuple[str, ...], needed: set[str]
) -> None:
    """The refresh is armed, and a missing rate disclosed, for what the base needs (`fx_health`)."""
    from app.services import fx_health

    db_session.add(AppSetting(key="BASE_CURRENCY", value=base))
    for index, code in enumerate(held):
        db_session.add(
            Account(id=f"acc-{index}", iban=f"NL00TEST000000000{index}", name=code, balance=0.0, currency=code)
        )
    await db_session.commit()
    await _base_read(db_session)
    assert await fx_health.foreign_currencies_held(db_session) == needed
    assert await fx_health.has_foreign_currency(db_session) is bool(needed)


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        # A euro base: the rates as stored, euros per unit, divided by nothing.
        ("EUR", {"EUR": 1.0, "USD": 0.8, "GBP": 1.25}),
        # A dollar base: dollars per unit, each stored rate over the dollar's own.
        ("USD", {"USD": 1.0, "EUR": 1.25, "GBP": 1.5625}),
        # A base whose own rate is not held converts nothing: only the base is listed.
        ("CHF", {"CHF": 1.0}),
    ],
)
async def test_the_browser_gets_its_rates_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base: str, expected: dict[str, float]
) -> None:
    """`/system/fx/rates` is what the browser's `toEur` folds with, so its total is in the base."""
    from app.models.exchange_rate import ExchangeRate

    db_session.add(AppSetting(key="BASE_CURRENCY", value=base))
    db_session.add_all([ExchangeRate(currency="USD", rate=0.8), ExchangeRate(currency="GBP", rate=1.25)])
    await db_session.commit()
    body = (await client.get("/api/v1/system/fx/rates")).json()
    assert body["base"] == base
    assert body["rates"] == pytest.approx(expected)


# ── the demo households ───────────────────────────────────────────────────────────────────────


@pytest.fixture
async def seeded() -> AsyncIterator[Callable[[str], Awaitable[AsyncSession]]]:
    engines = []

    async def build(household: str) -> AsyncSession:
        engine = create_async_engine(
            "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        engines.append(engine)
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        session = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)()
        await session.run_sync(demo_data.build_household, household)
        await session.commit()
        return session

    yield build
    for engine in engines:
        await engine.dispose()


async def test_the_american_demo_computes_in_dollars(seeded: Callable[[str], Awaitable[AsyncSession]]) -> None:
    session = await seeded("us")
    assert await _base_read(session) == "USD"
    settings = dict((await session.execute(select(AppSetting.key, AppSetting.value))).all())
    assert settings["INSTALLATION_COUNTRY"] == "US"
    # A budget is stored in the base: the rent's is $1,850, written as dollars, not their euros.
    rent = await session.get(Category, "cat_housing")
    assert rent is not None and rent.monthly_budget == 1850.0
    savings = await session.get(Account, "demo-us-savings")
    assert savings is not None and savings.savings_goal == 70000.0


async def test_the_dutch_demo_keeps_the_euro(seeded: Callable[[str], Awaitable[AsyncSession]]) -> None:
    session = await seeded("nl")
    assert await _base_read(session) == "EUR"
