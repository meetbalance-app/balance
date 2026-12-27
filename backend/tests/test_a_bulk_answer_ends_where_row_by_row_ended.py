"""#1531: one answer of the question screen files its rows in one pass, and ends where filing them
one `record_feedback` at a time ended.

The one pass shares what every row used to read afresh: the rows a propagation can reach and the
verdict on every IBAN among them, the memory index and the merchant cache, one write per memory
key, one alias per name and IBAN, and no second propagation where nothing was learned since the
first. None of that may show in the result. The reference below is the route's loop as it stood
before: one `record_feedback` per row. Both file the same ledger, and the rows, the memory with its
hit counts, the aliases with their merchants, the feedback rows and the engine's decisions must be
the same.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision, CategorizationFeedback
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization, categorization_governance
from app.services.categorization_governance import (
    ensure_active_policy,
    record_feedback,
    record_feedback_bulk,
)
from app.services.merchant_lookup import distinct_merchants_on_iban, distinct_merchants_on_ibans
from tests.conftest import test_engine

IBAN_KAPSALON = "NL91ABNA0417164300"
IBAN_SNACKBAR = "NL02RABO0123456789"
IBAN_SNACKBAR_SPACED = "NL02 RABO 0123 4567 89"
IBAN_COLLECTION = "NL55INGB0001234567"
IBAN_TANKSTATION = "NL77TRIO0987654321"

# The answer: 130 rows over seven counterparties, as (name, IBAN, rows).
_ANSWER = [
    ("Kapsalon Marieke", IBAN_KAPSALON, 40),
    ("Bakkerij Van Dam", None, 30),  # three of them already where the answer puts them
    ("Bakkerij van Dam", None, 10),  # another raw name for the same memory key
    ("Snackbar De Hoek", IBAN_SNACKBAR, 20),  # filed by hand elsewhere once: a split, nothing follows
    ("Webshop Alfa", IBAN_COLLECTION, 15),  # a second merchant on its IBAN: the name alone is the key
    (None, None, 5),  # nothing to remember and nothing to propagate
    ("Tankstation Noord", IBAN_TANKSTATION, 10),  # two of them filed by hand before, elsewhere
]
_SLOTS = [(name, iban) for name, iban, count in _ANSWER for _ in range(count)]
_PARTS = ("transactions", "memory", "aliases", "feedback", "decisions")
_Outcome = dict[str, list[tuple[object, ...]]]


def _id(n: int) -> str:
    """A fixed permutation of the slots, so the counterparties interleave in id order as a
    question's rows do: nothing may depend on them arriving grouped."""
    return f"q{(n * 53) % 131:03d}"


def _ids(name: str | None) -> list[str]:
    return [_id(n) for n, (slot, _) in enumerate(_SLOTS) if slot == name]


def _row(
    id_: str,
    name: str | None,
    iban: str | None,
    category_id: str,
    *,
    description: str = "Pinbetaling",
    source: str | None = "dictionary",
    by_hand: bool = False,
) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 9, 1), amount=-12.5, currency="EUR",
        counterparty_name=name, counterparty_iban=iban, description=description, category_id=category_id,
        categorization_source=source, is_manual_override=by_hand, is_locked_by_user=by_hand,
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession, category_id: str) -> list[str]:
    """Seed the answer and the counterparties' other rows; return the ids the answer files."""
    db.add(Rule(pattern="ABONNEMENT", match_field="description", category_id="cat_entertainment",
                priority=10, is_active=True))
    counted: dict[str | None, int] = {}
    for n, (name, iban) in enumerate(_SLOTS):
        k = counted[name] = counted.get(name, -1) + 1
        start, source, by_hand = "cat_uncategorized", None, False
        if name == "Bakkerij Van Dam" and k < 3:
            start, source = category_id, "dictionary"
        elif name == "Tankstation Noord" and k < 2:
            start, source, by_hand = "cat_transport", "manual", True
        if name == "Snackbar De Hoek" and k % 2:
            iban = IBAN_SNACKBAR_SPACED  # the same account, spaced the way a statement prints it
        db.add(_row(_id(n), name, iban, start, source=source, by_hand=by_hand))
    db.add_all([
        # The counterparty's other rows, filed by the engine: the answer re-files them...
        _row("o_kapsalon_1", "Kapsalon Marieke", IBAN_KAPSALON, "cat_transport", source="ml"),
        _row("o_kapsalon_2", "Kapsalon Marieke", IBAN_KAPSALON, "cat_transport", source="ml"),
        # ...except where the reader's rule decides first.
        _row("o_kapsalon_rule", "Kapsalon Marieke", IBAN_KAPSALON, "cat_transport", description="ABONNEMENT MAART", source="ml"),
        _row("o_bakkerij_1", "Bakkerij Van Dam", None, "cat_shopping"),
        _row("o_bakkerij_2", "Bakkerij Van Dam", None, "cat_shopping"),
        _row("o_snackbar_hand", "Snackbar De Hoek", IBAN_SNACKBAR, "cat_dining", source="manual", by_hand=True),
        _row("o_snackbar_engine", "Snackbar De Hoek", IBAN_SNACKBAR, "cat_transport"),
        _row("o_beta_1", "Beta Store", IBAN_COLLECTION, "cat_shopping"),
        _row("o_beta_2", "Beta Store", IBAN_COLLECTION, "cat_shopping"),
        _row("o_alfa_no_iban", "Webshop Alfa", None, "cat_shopping"),
        _row("o_tankstation_1", "Tankstation Noord", IBAN_TANKSTATION, "cat_transport"),
        _row("o_tankstation_2", "Tankstation Noord", IBAN_TANKSTATION, "cat_transport"),
        _row("o_unrelated", "Supermarkt Zuid", None, "cat_groceries"),
    ])
    await db.flush()
    return [_id(n) for n in range(len(_SLOTS))]


async def _answer_rows(db: AsyncSession, ids: list[str]) -> list[Transaction]:
    """The rows the route reads and hands on, in one order for both runs."""
    found = (await db.execute(select(Transaction).where(Transaction.id.in_(ids)).order_by(Transaction.id))).scalars().all()
    return [txn for txn in found if not txn.is_internal_transfer]


async def _row_by_row(db: AsyncSession, rows: list[Transaction], category_id: str) -> None:
    """The route's loop as it stood before #1531: one `record_feedback` per row."""
    for txn in rows:
        previous = txn.category_id
        if txn.default_category_id is None and not txn.is_manual_override:
            txn.default_category_id = previous
        txn.is_manual_override = True
        txn.is_locked_by_user = True
        txn.category_id = category_id
        txn.memory_declined = False
        await record_feedback(db, transaction_id=txn.id, previous_category_id=previous,
                              corrected_category_id=category_id, feedback_source="bulk_action")


async def _outcome(db: AsyncSession) -> _Outcome:
    """Everything an answer can write, read back from the database."""
    await db.flush()
    queries = {
        "transactions": select(
            Transaction.id, Transaction.category_id, Transaction.default_category_id,
            Transaction.categorization_source, Transaction.categorization_confidence,
            Transaction.is_manual_override, Transaction.is_locked_by_user, Transaction.memory_declined,
        ).order_by(Transaction.id),
        "memory": select(
            CategoryMemory.key_kind, CategoryMemory.key_value, CategoryMemory.category_id, CategoryMemory.hit_count,
        ).order_by(CategoryMemory.key_kind, CategoryMemory.key_value, CategoryMemory.category_id),
        "aliases": select(
            MerchantAlias.search_string, MerchantAlias.alias_type, MerchantAlias.category_id, MerchantAlias.source,
            Merchant.clean_name, Merchant.category_id, Merchant.source,
        ).join(Merchant, Merchant.id == MerchantAlias.merchant_id).order_by(MerchantAlias.search_string, MerchantAlias.alias_type),
        "feedback": select(
            CategorizationFeedback.transaction_id, CategorizationFeedback.previous_category_id,
            CategorizationFeedback.corrected_category_id, CategorizationFeedback.feedback_source,
            CategorizationFeedback.status,
        ).order_by(CategorizationFeedback.transaction_id),
        "decisions": select(
            CategorizationDecision.transaction_id, CategorizationDecision.stage_name,
            CategorizationDecision.chosen_category_id,
        ).order_by(CategorizationDecision.transaction_id, CategorizationDecision.stage_name),
    }
    return {part: [tuple(row) for row in (await db.execute(query)).all()] for part, query in queries.items()}


async def _both_ways(
    db: AsyncSession, category_id: str, ledger: Callable[[AsyncSession, str], Awaitable[list[str]]] = _ledger
) -> tuple[_Outcome, _Outcome, list[str | None]]:
    """File the ledger row by row, roll it all back, and file the same ledger again in one pass."""
    ids = await ledger(db, category_id)
    await _row_by_row(db, await _answer_rows(db, ids), category_id)
    row_by_row = await _outcome(db)
    await db.rollback()
    db.expunge_all()
    ids = await ledger(db, category_id)
    previous = await record_feedback_bulk(db, await _answer_rows(db, ids), category_id, remember=True)
    return row_by_row, await _outcome(db), previous


@pytest.mark.asyncio
@pytest.mark.parametrize("category_id", ["cat_groceries", "cat_salary"])
async def test_the_bulk_answer_ends_where_row_by_row_ended(db_session: AsyncSession, category_id: str) -> None:
    """Groceries: the first row of a counterparty re-files its other rows, which then did not move.
    Salary on payments out: the direction refuses the answer for every other row, so each row is
    filed by itself, and every propagation after a counterparty's first met the rows the first had
    left where they were: the repeat the one pass skips."""
    row_by_row, bulk, previous = await _both_ways(db_session, category_id)

    for part in _PARTS:
        assert bulk[part] == row_by_row[part], part
    assert len(previous) == len(_SLOTS)

    # The ledger does what it is here for, so the comparison is not between two empty results.
    rows = {row[0]: row for row in row_by_row["transactions"]}
    moved = {row[0] for row in row_by_row["feedback"]}
    if category_id == "cat_groceries":
        assert len(moved & set(_ids("Kapsalon Marieke"))) == 1, "the first row re-filed the other 39"
        assert (rows["o_kapsalon_1"][1], rows["o_kapsalon_1"][3]) == ("cat_groceries", "memory")
        assert rows["o_kapsalon_rule"][1] == "cat_entertainment", "the reader's rule still comes first"
        assert rows["o_snackbar_engine"][1] == "cat_transport", "a split propagates nothing"
        assert rows["o_beta_1"][1] == "cat_shopping", "a collection IBAN carries nothing to another merchant"
        assert rows["o_alfa_no_iban"][1] == "cat_groceries"
    else:
        assert len(moved) == len(_SLOTS) - 3, "no row followed another: every row that moved was filed by itself"


@pytest.mark.asyncio
async def test_a_row_that_fails_ends_where_it_ended_row_by_row(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row whose learning fails rolls back to its own savepoint and the others carry on, both
    ways. The one pass drops what it read with that row and reads the ledger the old way after it."""
    real = categorization_governance.learn_merchant_alias

    async def refuses_one_name(db: AsyncSession, counterparty_name: str | None, *args: object, **kwargs: object) -> None:
        if counterparty_name == "Bakkerij Van Dam":
            raise RuntimeError("an alias write that fails")
        await real(db, counterparty_name, *args, **kwargs)

    monkeypatch.setattr(categorization_governance, "learn_merchant_alias", refuses_one_name)
    row_by_row, bulk, _ = await _both_ways(db_session, "cat_groceries")

    for part in _PARTS:
        assert bulk[part] == row_by_row[part], part
    rows = {row[0]: row for row in row_by_row["transactions"]}
    moved = {row[0] for row in row_by_row["feedback"]}
    failed = set(_ids("Bakkerij Van Dam"))
    assert not moved & failed, "a row whose savepoint rolled back keeps no feedback row"
    assert all(rows[id_][1] == "cat_groceries" for id_ in failed), "the filing itself stands"


@pytest.mark.asyncio
async def test_an_answer_reads_the_iban_column_twice(client: AsyncClient, db_session: AsyncSession) -> None:
    """Each row that moved counted its IBAN, and scanned the ledger twice more for the split check
    and the siblings: `upper(replace(counterparty_iban...))` cannot use the index, so each read is a
    full scan of `transactions`, twelve for these four rows before #1531. One answer now reads the
    column twice: the rows its propagations can reach, and the verdict on every IBAN among them."""
    ids = [f"iban_{n}" for n in range(4)]
    for n, id_ in enumerate(ids):
        db_session.add(_row(id_, f"Winkel {n}", f"NL0{n}TEST000000000{n}", "cat_uncategorized", source=None))
    await db_session.commit()

    reads: list[str] = []

    def _on_exec(conn, cursor, statement, params, context, executemany):
        if "replace(transactions.counterparty_iban" in statement:
            reads.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        r = await client.post(
            "/api/v1/transactions/bulk-categorize",
            json={"transaction_ids": ids, "category_id": "cat_groceries", "remember": True},
        )
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)

    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 4}
    assert len(reads) == 2, reads


@pytest.mark.asyncio
async def test_rows_the_engine_will_not_file_there_are_sent_to_it_once(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Salary on four payments out to one hairdresser. The direction refuses the answer for the
    other rows, so no row follows the first and each is filed by itself, and each propagation before
    #1531 sent the engine the rows the first had left where they were: [3, 2, 1]. Nothing was learned
    in between, so the engine answered the same; one pass sends them once."""
    ids = [f"sal_{n}" for n in range(4)]
    for id_ in ids:
        db_session.add(_row(id_, "Kapsalon Marieke", IBAN_KAPSALON, "cat_uncategorized", source=None))
    await db_session.commit()

    real = categorization.apply_categorization
    sent: list[int] = []

    async def counting(session: AsyncSession, transactions: list[Transaction], **kwargs: object) -> int:
        sent.append(len(transactions))
        return await real(session, transactions, **kwargs)

    monkeypatch.setattr(categorization, "apply_categorization", counting)
    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ids, "category_id": "cat_salary", "remember": True},
    )

    assert r.status_code == 200, r.text
    assert sent == [3], sent
    feedback = (await db_session.execute(select(CategorizationFeedback.transaction_id))).scalars().all()
    assert sorted(feedback) == ids, "every row moved by itself, so every row has its feedback row"


@pytest.mark.asyncio
async def test_the_iban_counts_read_at_once_are_the_counts_read_one_by_one(db_session: AsyncSession) -> None:
    named = {
        "NL11AAAA0000000001": ["AH 5678 DORP", "AH 1234 VOORBEELDSTAD"],  # one merchant, two stores
        "NL22BBBB0000000002": ["Fonq", "Beta Store"],  # two merchants: a collection account
        "NL33 CCCC 0000 0000 03": ["Tikkie"],  # a payment channel counts as many
    }
    for n, (iban, names) in enumerate(named.items()):
        for m, name in enumerate(names):
            db_session.add(_row(f"cnt_{n}_{m}", name, iban, "cat_shopping"))
    await db_session.flush()

    asked = ["NL11AAAA0000000001", "NL22BBBB0000000002", "NL33CCCC0000000003", "NL44DDDD0000000004"]
    at_once = await distinct_merchants_on_ibans(db_session, asked)

    assert at_once == {iban: await distinct_merchants_on_iban(db_session, iban) for iban in asked}
    assert at_once == {
        "NL11AAAA0000000001": 1, "NL22BBBB0000000002": 2, "NL33CCCC0000000003": 2, "NL44DDDD0000000004": 0,
    }


def _card_line(n: int) -> str:
    """A card payment's counterparty line: the terminal and the receipt number differ from row to
    row and the shop does not, so every line is a raw name of its own under the shop's one name key."""
    return f"BEA, Betaalpas | CCV*BAKKERIJ DE ZON,PAS{301 + n % 3} | NR:{n:06d}"


async def _card_ledger(db: AsyncSession, category_id: str) -> list[str]:
    """Six card payments at one shop, each through an IBAN of its own, and on each IBAN an older row
    the engine filed elsewhere, with its decision: the benchmark's question, small. Every row brings
    the shop's name key and an IBAN key no other row brings, and no row re-files another, so each
    row is filed by itself and re-files its own older row."""
    policy = await ensure_active_policy(db)
    ids = [f"card_{n}" for n in range(6)]
    for n, id_ in enumerate(ids):
        iban = f"NL{20 + n}ZONB00000000{n:02d}"
        db.add(_row(id_, _card_line(n), iban, "cat_uncategorized", source=None))
        db.add(_row(f"{id_}_older", _card_line(100 + n), iban, "cat_shopping"))
    await db.flush()
    db.add_all(
        CategorizationDecision(
            id=f"catdec_{id_}_older", transaction_id=f"{id_}_older", policy_version_id=policy.id,
            stage_name="dictionary", chosen_category_id="cat_shopping", confidence=0.9, explanation_json={},
        )
        for id_ in ids
    )
    await db.flush()
    return ids


async def _one_answer(db: AsyncSession, category_id: str) -> list[tuple[str, tuple[object, ...]]]:
    """Every statement one answer over the card ledger sends, with its parameters."""
    rows = await _answer_rows(db, await _card_ledger(db, category_id))
    executed: list[tuple[str, tuple[object, ...]]] = []

    def _on_exec(conn, cursor, statement, params, context, executemany):
        executed.append((statement, params))

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        await record_feedback_bulk(db, rows, category_id, remember=True)
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    return executed


@pytest.mark.asyncio
@pytest.mark.parametrize("category_id", ["cat_groceries", "cat_salary"])
async def test_a_known_name_under_a_new_iban_ends_where_row_by_row_ended(
    db_session: AsyncSession, category_id: str
) -> None:
    """Every row brings a new IBAN key beside the name key the first row wrote. The one pass writes
    the new key with the row and adds the name's hit at the end, reads the older rows' decisions
    once and clears only those; the rows, the memory with its hit counts, the aliases and the
    decisions end where filing them row by row ended."""
    row_by_row, bulk, _ = await _both_ways(db_session, category_id, _card_ledger)

    for part in _PARTS:
        assert bulk[part] == row_by_row[part], part
    assert sorted(row[3] for row in row_by_row["memory"]) == [1, 1, 1, 1, 1, 1, 6], (
        "six IBAN keys once each, and the shop's name key six times"
    )


@pytest.mark.asyncio
async def test_an_answer_reads_what_the_engine_reads_once(db_session: AsyncSession) -> None:
    """Each of the six rows re-files its older row, so the engine runs six times, and each run read
    the income ids, the category ids, the rules, the policy and its rows' decisions again: six reads
    of each. One answer reads each of them once."""
    executed = await _one_answer(db_session, "cat_groceries")

    def reads(table: str) -> int:
        return sum(statement.startswith("SELECT") and f"FROM {table}" in statement for statement, _ in executed)

    tables = ("rules", "categories", "categorization_policy_versions", "categorization_decisions")
    assert [reads(table) for table in tables] == [1, 2, 1, 1], [reads(table) for table in tables]


@pytest.mark.asyncio
async def test_a_memory_key_is_written_once_per_answer(db_session: AsyncSession) -> None:
    """Each row brought a new IBAN key, so each row wrote both its keys and cleared and counted the
    shop's name key again: twelve clearings for seven keys. One answer clears each key once, when it
    writes it, and the name key's five later hits are one update at the end."""
    executed = await _one_answer(db_session, "cat_groceries")

    def count(start: str) -> int:
        return sum(statement.startswith(start) for statement, _ in executed)

    assert (count("DELETE FROM category_memory"), count("UPDATE category_memory")) == (7, 1)


@pytest.mark.asyncio
async def test_an_alias_is_read_once_per_answer(db_session: AsyncSession) -> None:
    """Every card line gives the shop's name, whose aliases the first row learned, and an IBAN of its
    own. Each row read the name's aliases again and found them filed here; one answer reads each
    search string once."""
    executed = await _one_answer(db_session, "cat_groceries")

    # Learning reads the whole alias row; the engine's own lookups read its category and source.
    learned = Counter(
        tuple(params[:2]) for statement, params in executed
        if "FROM merchant_aliases" in statement and "merchant_aliases.merchant_id" in statement
    )
    assert learned and set(learned.values()) == {1}, learned
