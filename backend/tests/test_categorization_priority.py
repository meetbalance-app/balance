"""Direct tests for the categorisation engine: priority tie-break & NULL field (item 8.4)."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization


def _txn(id_: str, *, description: str | None = None, counterparty_name: str | None = None) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=date(2026, 5, 1),
        amount=-10.0,
        currency="EUR",
        description=description,
        counterparty_name=counterparty_name,
    )


@pytest.mark.asyncio
async def test_higher_priority_rule_wins(db_session: AsyncSession) -> None:
    db_session.add_all([
        Rule(pattern=r"shop", match_field="description", category_id="cat_groceries", priority=1),
        Rule(pattern=r"shop", match_field="description", category_id="cat_fixed_costs", priority=10),
    ])
    tx = _txn("tx_prio", description="MEGA SHOP 123")
    db_session.add(tx)
    await db_session.flush()

    changed = await apply_categorization(db_session, [tx])
    assert changed == 1
    # The highest priority (10) wins.
    assert tx.category_id == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_priority_tie_break_by_id_asc(db_session: AsyncSession) -> None:
    first = Rule(pattern=r"tie", match_field="description", category_id="cat_groceries", priority=5)
    second = Rule(pattern=r"tie", match_field="description", category_id="cat_fixed_costs", priority=5)
    db_session.add_all([first, second])
    await db_session.flush()  # assign ids in insert order

    tx = _txn("tx_tie", description="TIE BREAKER")
    db_session.add(tx)
    await db_session.flush()

    changed = await apply_categorization(db_session, [tx])
    assert changed == 1
    # Equal priority → the lowest id wins (the rule added first).
    assert tx.category_id == first.category_id


@pytest.mark.asyncio
async def test_null_match_field_does_not_crash(db_session: AsyncSession) -> None:
    db_session.add(
        Rule(pattern=r"anything", match_field="counterparty_name", category_id="cat_groceries", priority=1)
    )
    # counterparty_name is None → the rule must not crash, no match.
    tx = _txn("tx_null", description="iets", counterparty_name=None)
    db_session.add(tx)
    await db_session.flush()

    changed = await apply_categorization(db_session, [tx])
    # No regex match on a NULL field; falls through to uncategorized.
    assert tx.category_id == "cat_uncategorized"
    assert changed == 1


@pytest.mark.asyncio
async def test_rule_hit_writes_confidence(db_session: AsyncSession) -> None:
    # Every layer now carries a confidence (PR1): a rule hit is high-certainty.
    db_session.add(
        Rule(pattern=r"shop", match_field="description", category_id="cat_groceries", priority=1)
    )
    tx = _txn("tx_conf_rule", description="MEGA SHOP")
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])
    assert tx.category_id == "cat_groceries"
    assert tx.categorization_source == "rule"
    assert tx.categorization_confidence == pytest.approx(0.95)


@pytest.mark.asyncio
async def test_fallback_writes_zero_confidence(db_session: AsyncSession) -> None:
    # The hard fallback (nothing recognised) is uncertain by definition → confidence 0.0.
    tx = _txn("tx_conf_fb", description="volstrekt onbekende tekst", counterparty_name=None)
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])
    assert tx.category_id == "cat_uncategorized"
    assert tx.categorization_confidence == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_a_rule_beats_a_remembered_counterparty(db_session: AsyncSession) -> None:
    """A rule the reader wrote wins over a habit the engine derived.

    THE TESTER'S CASE, in three lines. One payee — a tax office — bills for several different
    things, and the memory is keyed on the counterparty, holding exactly one category per key. With
    `memory` ahead of `rule` the first hand-filed payment taught that key, and every rule written
    afterwards to tell those bills apart was never reached: the first stage to answer wins.

    A rule is an explicit standing instruction; a memory row is something derived from what happened
    once. The instruction goes first. Where no rule matches, the memory still answers — that is the
    stage below, unchanged.
    """
    from app.models.category_memory import CategoryMemory

    db_session.add(
        Rule(
            pattern=r"motorrijtuig",  # allow-dutch: the reader's own rule pattern, a Dutch tax name
            match_field="description",
            category_id="cat_transport",
            priority=0,
        )
    )
    # The counterparty was hand-filed once, so the memory holds one answer for the whole payee.
    db_session.add(
        CategoryMemory(key_kind="name", key_value="belastingdienst", category_id="cat_fixed_costs")
    )
    tx = _txn(
        "tx_rule_over_memory",
        description="Omschrijving: motorrijtuigenbelasting",  # allow-dutch: bank remittance text
        counterparty_name="Belastingdienst",
    )
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_transport"
    assert tx.categorization_source == "rule"


@pytest.mark.asyncio
async def test_memory_still_answers_where_no_rule_matches(db_session: AsyncSession) -> None:
    """The other half, and it is why this is a reordering and not a removal.

    A guard against over-fixing: moving `rule` up must not make the memory unreachable. The same
    counterparty, a payment no rule describes — the remembered category is still the answer.
    """
    from app.models.category_memory import CategoryMemory

    db_session.add(
        Rule(
            pattern=r"motorrijtuig",  # allow-dutch: the reader's own rule pattern, a Dutch tax name
            match_field="description",
            category_id="cat_transport",
            priority=0,
        )
    )
    db_session.add(
        CategoryMemory(key_kind="name", key_value="belastingdienst", category_id="cat_fixed_costs")
    )
    tx = _txn(
        "tx_memory_still",
        description="Omschrijving: inkomstenbelasting",  # allow-dutch: bank remittance text
        counterparty_name="Belastingdienst",
    )
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_fixed_costs"
    assert tx.categorization_source == "memory"


@pytest.mark.asyncio
async def test_a_description_rule_matches_the_text_the_reader_sees(db_session: AsyncSession) -> None:
    """A pattern copied off the screen has to find the row it was copied from.

    Dutch banks cut the remittance at a fixed column, mid-word, and the column keeps that form:
    "Netflix Monthly Su | bscription". The interface glues it back before drawing it, so the reader
    sees "Netflix Monthly Subscription", writes exactly that, and matched nothing — with a rule
    tester that agreed, because it read the same wrapped column.

    Additive: the pattern is searched against the stored value AND the repaired one, so every rule
    that matches today still matches.
    """
    db_session.add(
        Rule(
            pattern=r"Netflix Monthly Subscription",
            match_field="description",
            category_id="cat_fixed_costs",
            priority=0,
        )
    )
    tx = _txn(
        "tx_wrapped_desc",
        description=(
            "SEPA Incasso algemeen doorlopend | Naam: NETFLIX INTERNATIONAL B.V. | "  # allow-dutch: bank remittance labels
            "Omschrijving: Netflix Monthly Su | bscription"  # allow-dutch: bank remittance label
        ),
    )
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_fixed_costs"
    assert tx.categorization_source == "rule"


@pytest.mark.asyncio
async def test_the_repair_is_only_offered_to_description_rules(db_session: AsyncSession) -> None:
    """A guard: the other two fields are stored already cleaned, and must not gain a second reading.

    `counterparty_iban` is normalised on write and `counterparty_name` is rebuilt from the same
    remittance, so re-gluing them would be inventing a value nobody stored. Only the description
    keeps the bank's wrapped form, and only it gets the second look.
    """
    db_session.add(
        Rule(
            pattern=r"NETFLIXINTERNATIONAL",
            match_field="counterparty_name",
            category_id="cat_fixed_costs",
            priority=0,
        )
    )
    tx = _txn(
        "tx_name_not_reglued",
        description="whatever",
        counterparty_name="NETFLIX | INTERNATIONAL",
    )
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_uncategorized"
