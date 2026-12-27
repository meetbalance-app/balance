"""A crypto wallet is linked once, whatever case its address is written in.

`create_wallet` refuses a second link of the same address (409, "This wallet address is already
linked.") and compared the text exactly. An Ethereum address is hex: the checksum casing a wallet app
copies and the lower case an exchange prints are one account; a bech32 Bitcoin address is
case-insensitive too. So the other casing was linked as a second wallet, synced to the same balance,
and net worth counted the coins twice. A legacy Bitcoin address is case-sensitive and keeps being
compared as written. Found by the functional audit of 13 November 2026.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crypto_wallet import CryptoWallet
from app.services import crypto_service

pytestmark = pytest.mark.asyncio

#: The EIP-55 specification's own example address, in its checksum casing.
CHECKSUMMED = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"
BECH32 = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
LEGACY = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the test must not reach the network")

    monkeypatch.setattr(crypto_service, "refresh_crypto_rates", refuse)
    # By its path: importing the money module here would put this test on its mutation list.
    monkeypatch.setattr("app.services.fx.refresh_rates", refuse)


async def _link(client: AsyncClient, blockchain: str, address: str) -> int:
    answer = await client.post(
        "/api/v1/crypto/wallets",
        json={"label": f"{blockchain} {address[:6]}", "blockchain": blockchain, "address": address},
    )
    return answer.status_code


@pytest.mark.parametrize(
    ("blockchain", "first", "second"),
    [
        pytest.param("ETH", CHECKSUMMED, CHECKSUMMED.lower(), id="eth-checksum-then-lower"),
        pytest.param("ETH", CHECKSUMMED.lower(), CHECKSUMMED, id="eth-lower-then-checksum"),
        pytest.param("BTC", BECH32, BECH32.upper(), id="bech32-lower-then-capitals"),
        pytest.param("ETH", CHECKSUMMED, CHECKSUMMED, id="eth-as-written"),
        pytest.param("BTC", LEGACY, LEGACY, id="legacy-as-written"),
    ],
)
async def test_the_same_address_in_another_case_is_refused(
    client: AsyncClient, blockchain: str, first: str, second: str
) -> None:
    assert await _link(client, blockchain, first) == 201
    assert await _link(client, blockchain, second) == 409
    listed = (await client.get("/api/v1/crypto/wallets")).json()
    assert len(listed) == 1, [w["address"] for w in listed]


async def test_a_legacy_bitcoin_address_is_compared_as_written(client: AsyncClient) -> None:
    # Base58 is case-sensitive: another casing is another string, so it is not folded into the
    # first. (It is no valid address either; the schema's pattern only checks the alphabet.)
    assert await _link(client, "BTC", LEGACY) == 201
    assert await _link(client, "BTC", LEGACY.swapcase()) == 201
    assert len((await client.get("/api/v1/crypto/wallets")).json()) == 2


async def test_two_casings_linked_before_are_refused_a_third_time(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Linked before the fix, both casings are rows; a third link must answer 409, not fail on them.
    db_session.add_all(
        [
            CryptoWallet(id="cw_case_a", label="A", blockchain="ETH", address=CHECKSUMMED),
            CryptoWallet(id="cw_case_b", label="B", blockchain="ETH", address=CHECKSUMMED.lower()),
        ]
    )
    await db_session.commit()

    assert await _link(client, "ETH", CHECKSUMMED.upper().replace("0X", "0x")) == 409
