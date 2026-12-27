"""The summary endpoint: totals over a WHOLE selection, and the filter reaching all three.

The categorise workbench opens with a sentence that says how much money, how many transactions
and how many counterparties are waiting, and the drawer that leads into it repeats one of those
numbers. Both read this endpoint so they cannot disagree — which only holds if every one of the
three answers the same filter.

The counterparty count is here because it did NOT, and the failure was invisible in the shape a
count usually fails: it reported a plausible number, larger than the transaction count, because
the expression being counted still named the unfiltered table while the query selected from a
filtered subquery.
"""
from __future__ import annotations

from datetime import date

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_summary_counts_only_the_selection(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_sum",
            iban="NL22ABNA0555000111",
            name="Sum",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            # In the selection: two counterparties, one of them twice.
            Transaction(
                id="txn_sum_a",
                account_id="acc_sum",
                booking_date=date(2026, 5, 1),
                value_date=date(2026, 5, 1),
                amount=-30.0,
                currency="EUR",
                description="Groceries",
                counterparty_name="Shop A",
                category_id=None,
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_sum_b",
                account_id="acc_sum",
                booking_date=date(2026, 5, 2),
                value_date=date(2026, 5, 2),
                amount=-20.0,
                currency="EUR",
                description="Groceries again",
                counterparty_name="Shop A",
                category_id=None,
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_sum_c",
                account_id="acc_sum",
                booking_date=date(2026, 5, 3),
                value_date=date(2026, 5, 3),
                amount=50.0,
                currency="EUR",
                description="Refund",
                counterparty_name="Shop B",
                category_id=None,
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            # OUTSIDE the selection: three more counterparties the count must not see. Not under
            # Groceries: the search finds a category by the English name the list shows (TXN-1).
            Transaction(
                id="txn_sum_out1",
                account_id="acc_sum",
                booking_date=date(2026, 5, 4),
                value_date=date(2026, 5, 4),
                amount=-99.0,
                currency="EUR",
                description="Elsewhere",
                counterparty_name="Shop C",
                category_id="cat_shopping",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_sum_out2",
                account_id="acc_sum",
                booking_date=date(2026, 5, 5),
                value_date=date(2026, 5, 5),
                amount=-99.0,
                currency="EUR",
                description="Elsewhere too",
                counterparty_name="Shop D",
                category_id="cat_shopping",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
        ]
    )
    await db_session.commit()

    resp = await client.get(
        "/api/v1/transactions/summary",
        params={"account_id": "acc_sum", "search": "Groceries"},
    )
    assert resp.status_code == 200
    body = resp.json()

    # Two rows match the search inside this account, from ONE counterparty.
    assert body["count"] == 2
    assert body["counterparties"] == 1
    # Absolute, so a debit is counted by its size: 30 + 20.
    assert body["total_abs_eur"] == pytest.approx(50.0, abs=0.005)


@pytest.mark.asyncio
async def test_summary_never_reports_more_counterparties_than_transactions(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """The invariant the original bug broke, stated as an invariant rather than as a number.

    A counterparty count that outruns the transaction count cannot be true of any selection, and
    it is what an unbound expression produces: the filter reaches the rows and not the column
    being counted, so the answer describes the whole ledger.
    """
    db_session.add(
        Account(
            id="acc_inv",
            iban="NL22ABNA0555000222",
            name="Invariant",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id=f"txn_inv_{i}",
                account_id="acc_inv",
                booking_date=date(2026, 6, 1),
                value_date=date(2026, 6, 1),
                amount=-10.0,
                currency="EUR",
                description="Only one of these is in scope",
                counterparty_name=f"Party {i}",
                category_id=None if i == 0 else "cat_groceries",
                is_manual_override=False,
                is_internal_transfer=False,
            )
            for i in range(6)
        ]
    )
    await db_session.commit()

    resp = await client.get(
        "/api/v1/transactions/summary",
        params={"account_id": "acc_inv", "category_ids": "cat_groceries"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["counterparties"] <= body["count"]
    assert body["count"] == 5


@pytest.mark.asyncio
async def test_summary_folds_a_counterparty_name_beyond_ascii(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """'ÉCOLE LYON' and 'école lyon' are one counterparty (#2149): SQLite's own `lower()` folds A
    to Z only and counted them as two; `unicode_lower` folds the É as well."""
    db_session.add(
        Account(
            id="acc_fold",
            iban="NL22ABNA0555000999",
            name="Fold",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id=f"txn_fold_{i}",
                account_id="acc_fold",
                booking_date=date(2026, 6, 2),
                value_date=date(2026, 6, 2),
                amount=-12.0,
                currency="EUR",
                description="School fee",
                counterparty_name=name,
                counterparty_iban=None,
                is_manual_override=False,
                is_internal_transfer=False,
            )
            for i, name in enumerate(("ÉCOLE LYON", "école lyon"))
        ]
    )
    await db_session.commit()

    resp = await client.get("/api/v1/transactions/summary", params={"account_id": "acc_fold"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    assert body["counterparties"] == 1


@pytest.mark.asyncio
async def test_summary_and_list_agree_on_the_same_filter(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """One filter, one total. The sentence describes the rows underneath it or it is noise."""
    db_session.add(
        Account(
            id="acc_agree",
            iban="NL22ABNA0555000333",
            name="Agree",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id=f"txn_agree_{i}",
                account_id="acc_agree",
                booking_date=date(2026, 7, 1),
                value_date=date(2026, 7, 1),
                amount=-5.0,
                currency="EUR",
                description="Row",
                counterparty_name="Party",
                is_manual_override=False,
                is_internal_transfer=False,
            )
            for i in range(4)
        ]
    )
    await db_session.commit()

    params = {"account_id": "acc_agree", "min_amount": -6.0, "max_amount": -4.0}
    listed = (await client.get("/api/v1/transactions", params={**params, "page_size": 1})).json()
    summary = (await client.get("/api/v1/transactions/summary", params=params)).json()

    assert summary["count"] == listed["total"] == 4


# ── #795: the phone list's header is the server's net, not a sum over the loaded rows ────────────
#
# THE NET IS SIGNED, PER CURRENCY, AND LEAVES OWN-ACCOUNT TRANSFERS OUT. The phone list shows
# transfers between your own accounts (`exclude_internal=false`) and its header already left them
# out of the net — money moved between your own accounts is neither income nor spend. That
# exclusion is the field's definition, whatever `exclude_internal` says; `count`, `counterparties`
# and `total_abs_eur` keep following the filter as sent. A soft-merged duplicate is hidden from the
# list and therefore from the net, and a currency with no stored rate makes the net `None` rather
# than a number that is quietly too small (fx.to_eur's own rule).

GBP_QUOTE = "0.83333"  # 1 GBP = 1.20 EUR, an ECB quote with the rate the refresher stores beside it
GBP_RATE = 1.0 / float(GBP_QUOTE)


async def _net_fixture(db_session: AsyncSession, *, with_rate: bool = True, rows: int = 4) -> None:
    db_session.add(
        Account(
            id="acc_net",
            iban="NL22ABNA0555000444",
            # Not "Net": an account's name is searched too (#1389), and "net" is searched below.
            name="Header",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    if with_rate:
        db_session.add(ExchangeRate(currency="GBP", rate=GBP_RATE, quote=GBP_QUOTE, source="ecb"))

    def txn(tid: str, amount: float, currency: str = "EUR", **over: object) -> Transaction:
        fields: dict[str, object] = {
            "id": tid,
            "account_id": "acc_net",
            "booking_date": date(2026, 7, 1),
            "value_date": date(2026, 7, 1),
            "amount": amount,
            "currency": currency,
            "description": "Net row",
            "counterparty_name": "Party",
            "is_manual_override": False,
            "is_internal_transfer": False,
        }
        fields.update(over)
        return Transaction(**fields)

    db_session.add_all(
        [
            # `rows` debits of 10.00 and `rows` credits of 4.00, EUR — signed sum: rows × (-6.00).
            # The credits read "Internet row": "net" is a token of the debits and a substring of
            # the credits, which is what tells a prefix-token search from a substring one (#1161).
            *[txn(f"txn_hdr_d{i}", -10.0) for i in range(rows)],
            *[txn(f"txn_hdr_c{i}", 4.0, description="Internet row") for i in range(rows)],
            # Two pounds: -5.00 and +2.00 GBP → -3.00 GBP → -3.60 EUR at the stored rate.
            txn("txn_hdr_gbp_d", -5.0, "GBP"),
            txn("txn_hdr_gbp_c", 2.0, "GBP"),
            # Own-account transfer: never in the net, whatever the filter says.
            txn("txn_hdr_transfer", -500.0, is_internal_transfer=True, description="Transfer to savings"),
            # A duplicate the reader soft-merged away: hidden from the list, hidden from the net.
            txn("txn_hdr_dup", -10.0, duplicate_of_id="txn_hdr_d0"),
        ]
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_net_is_signed_converted_and_leaves_transfers_and_hidden_duplicates_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _net_fixture(db_session)

    body = (
        await client.get(
            "/api/v1/transactions/summary",
            params={"account_id": "acc_net", "exclude_internal": "false"},
        )
    ).json()

    # 4 × -6.00 EUR + (-3.00 GBP × 1.20) = -24.00 - 3.60.
    assert body["net_eur"] == pytest.approx(-27.6, abs=0.005)
    # The count follows the filter as sent: the transfer IS listed when exclude_internal is false;
    # the hidden duplicate is not.
    assert body["count"] == 4 + 4 + 2 + 1
    assert body["unconvertible_currencies"] == []


async def _walk_every_page(client: AsyncClient, params: dict) -> tuple[float, int, int]:
    """(the net a reader could add up from every page at the phone's size, the list's total, the
    largest page)."""
    per_currency: dict[str, float] = {}
    page, pages, largest, total = 1, 1, 0, 0
    while page <= pages:
        listed = (
            await client.get("/api/v1/transactions", params={**params, "page": page, "page_size": 50})
        ).json()
        pages, total = listed["pages"], listed["total"]
        largest = max(largest, len(listed["items"]))
        for row in listed["items"]:
            if row["is_internal_transfer"]:
                continue
            per_currency[row["currency"]] = per_currency.get(row["currency"], 0.0) + row["amount"]
        page += 1
    return per_currency.get("EUR", 0.0) + per_currency.get("GBP", 0.0) * GBP_RATE, total, largest


@pytest_asyncio.fixture
async def fts_index(db_session: AsyncSession):
    """The search index a real install has (migration 030 + the head triggers), on the test
    database, which never runs the raw-SQL migrations. Created before the rows, so the insert
    trigger indexes them the way it does in production; dropped afterwards because a virtual
    table is not in the ORM metadata and would outlive the test."""
    try:
        await db_session.execute(text(
            "CREATE VIRTUAL TABLE transactions_fts USING fts5("
            "id UNINDEXED, description, counterparty_name, counterparty_iban, "
            "tokenize='unicode61 remove_diacritics 1')"
        ))
    except Exception:  # noqa: BLE001 — the one reason: this SQLite has no FTS5
        pytest.skip("FTS5 not available in this SQLite build")
    await db_session.execute(text(
        "CREATE TRIGGER transactions_fts_ai AFTER INSERT ON transactions BEGIN "
        "INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban) "
        "VALUES (new.id, COALESCE(new.description, ''), COALESCE(new.counterparty_name, ''), "
        "COALESCE(new.counterparty_iban, '')); END"
    ))
    await db_session.execute(text(
        "CREATE TRIGGER transactions_fts_ad AFTER DELETE ON transactions BEGIN "
        "DELETE FROM transactions_fts WHERE id = old.id; END"
    ))
    await db_session.execute(text(
        "CREATE TRIGGER transactions_fts_au AFTER UPDATE ON transactions BEGIN "
        "DELETE FROM transactions_fts WHERE id = old.id; "
        "INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban) "
        "VALUES (new.id, COALESCE(new.description, ''), COALESCE(new.counterparty_name, ''), "
        "COALESCE(new.counterparty_iban, '')); END"
    ))
    await db_session.commit()
    yield
    for stmt in (
        "DROP TRIGGER IF EXISTS transactions_fts_ai",
        "DROP TRIGGER IF EXISTS transactions_fts_ad",
        "DROP TRIGGER IF EXISTS transactions_fts_au",
        "DROP TABLE IF EXISTS transactions_fts",
    ):
        await db_session.execute(text(stmt))
    await db_session.commit()


@pytest.mark.asyncio
async def test_the_header_matches_the_list_it_sits_above(
    client: AsyncClient, db_session: AsyncSession, fts_index: None
) -> None:
    """Walk every page of the list at the phone's page size and add up what a reader could see —
    for every shape a search takes, on the index a real install searches with (#1161).

    The list used to answer a search through an FTS5 prefix match capped at 5,000 ids and the
    summary through LIKE; measured on the owner's ledger, 22 % of single words made them
    disagree, two-word searches in 22 of 28 cases. Each case here is one of those shapes:
    - "Net row"     both paths happened to agree — the weakest form of this test, kept
    - "net"         a token of the debits, a substring of the credits ("Internet row")
    - "row party"   the two words sit in two columns, in the other order
    - "arty"        a mid-word fragment: no token starts with it, so only the fragment search
                    finds it — and that has to be the same decision on both sides
    """
    await _net_fixture(db_session, rows=64)  # 128 EUR rows + 2 GBP + 1 transfer = 131 listed

    base = {"account_id": "acc_net", "exclude_internal": "false"}
    for search in (None, "Net row", "net", "row party", "arty"):
        params = {**base, **({"search": search} if search else {})}
        summary = (await client.get("/api/v1/transactions/summary", params=params)).json()
        seen_net, total, largest = await _walk_every_page(client, params)

        assert largest <= 50, "no request larger than one page"
        assert total > 0, params
        assert summary["count"] == total, params
        assert summary["net_eur"] == pytest.approx(seen_net, abs=0.005), params

    # And the shapes really are what the docstring says. "net" finds the debits and the two
    # pounds, which say "Net row", AND the credits, whose "Internet" holds it: a piece of a word
    # counts whatever the index knows (#1389) — while the index knew "net" it found the 66 alone.
    # The fragment finds every row (every counterparty is "Party"); the two words find every row
    # that has both — the transfer says "Transfer to savings" and has no "row". Neither the row
    # ids nor the account's name carry these words: the account's name is searched, and a fixture
    # named after its own search term measures the fixture.
    assert (await _walk_every_page(client, {**base, "search": "net"}))[1] == 64 + 64 + 2
    assert (await _walk_every_page(client, {**base, "search": "arty"}))[1] == 131
    assert (await _walk_every_page(client, {**base, "search": "row party"}))[1] == 130


@pytest.mark.asyncio
async def test_net_is_none_when_a_currency_has_no_rate_and_the_count_stays_exact(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _net_fixture(db_session, with_rate=False)

    body = (
        await client.get(
            "/api/v1/transactions/summary",
            params={"account_id": "acc_net", "exclude_internal": "false"},
        )
    ).json()

    assert body["net_eur"] is None
    assert "GBP" in body["unconvertible_currencies"]
    assert body["count"] == 11
