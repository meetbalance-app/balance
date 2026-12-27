"""The automatic part (#1310): the engine answers every row, and files only what measured ≥ 98 %.

The owner's decision of 23 September 2026. What must hold:

* a pair inside the cut is filed, exactly as before;
* a pair outside it is HELD — the row waits in Uncategorized with no source, and the engine's answer
  survives in its decision row as the proposal the question screen shows;
* what the reader taught (a rule, a remembered correction, their own alias) is filed whatever the
  cut says, because the cut judges the engine's guesses and not the reader's answers;
* a certain answer of the external model that names another category holds a trusted row back —
  only when the reader switched the model on, and never over a rule.
"""
from __future__ import annotations

import re
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import automatic_filing, model_answers, shipped_rules
from app.services.automatic_filing import (
    HELD_MODEL_VETO,
    HELD_OUTSIDE_CUT,
    HELD_PERSON,
    held_reason,
    reader_taught,
    transaction_code,
)
from app.services.categorization import apply_categorization
from app.services.category_memory import normalize_name, question_key
from app.services.shipped_rules import SHIPPED_RULES, ShippedRule


def _txn(id_: str, name: str, *, code: str | None = None, amount: float = -5.0) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=date(2026, 5, 1),
        amount=amount,
        currency="EUR",
        description=None,
        counterparty_name=name,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
    )


async def _decision(db: AsyncSession, tx_id: str) -> CategorizationDecision:
    await db.flush()  # the engine adds its decision rows without flushing them
    return (
        await db.execute(select(CategorizationDecision).where(CategorizationDecision.transaction_id == tx_id))
    ).scalar_one()


@pytest.mark.asyncio
async def test_a_trusted_pair_is_filed_and_the_same_answer_outside_the_cut_is_held(db_session: AsyncSession) -> None:
    # The same bakery, twice: once from a statement import (no code — inside the cut), once from a
    # synced iDEAL payment (a code the cut does not trust).
    imported = _txn("tx_imported", "Bakkerij Jansen")
    ideal = _txn("tx_ideal", "Bakkerij Jansen", code="SEPA IDEAL TRANSFERS")
    db_session.add_all([imported, ideal])
    await db_session.flush()

    await apply_categorization(db_session, [imported, ideal])

    assert imported.category_id == "cat_groceries"
    assert imported.categorization_source is not None

    assert ideal.category_id == "cat_uncategorized"
    assert ideal.categorization_source is None  # nothing automatic was applied to it
    assert ideal.default_category_id == "cat_uncategorized"  # resetting must not file the guess
    decision = await _decision(db_session, "tx_ideal")
    assert decision.chosen_category_id == "cat_groceries"  # the proposal survives
    assert decision.explanation_json["held"] == HELD_OUTSIDE_CUT


@pytest.mark.asyncio
async def test_a_rule_is_filed_whatever_code_the_row_carries(db_session: AsyncSession) -> None:
    db_session.add(Rule(pattern=r"bakkerij", match_field="counterparty_name", category_id="cat_dining", priority=1))
    tx = _txn("tx_rule", "Bakkerij Jansen", code="SEPA IDEAL TRANSFERS")
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_dining"
    assert (await _decision(db_session, "tx_rule")).explanation_json["held"] is None


@pytest.mark.asyncio
async def test_a_certain_model_answer_holds_a_trusted_row_back(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = question_key(None, "Bakkerij Jansen")
    assert key is not None
    answers = {key: {"category_id": "cat_dining", "certainty": "certain"}}
    monkeypatch.setattr("app.services.categorization.answers_for_veto", lambda enabled: answers)
    tx = _txn("tx_veto", "Bakkerij Jansen")
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_uncategorized"
    decision = await _decision(db_session, "tx_veto")
    assert decision.chosen_category_id == "cat_groceries"
    assert decision.explanation_json["held"] == HELD_MODEL_VETO


@pytest.mark.asyncio
async def test_the_model_is_not_consulted_while_it_is_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_answers, "load_answers", lambda: {"name:x": {"certainty": "certain"}})
    assert model_answers.answers_for_veto(False) == {}
    assert model_answers.answers_for_veto(True) == {"name:x": {"certainty": "certain"}}


def test_held_reason_reads_the_pair_and_only_a_certain_disagreement() -> None:
    assert held_reason("dictionary", None, None, "cat_groceries", None) is None
    assert held_reason("dictionary", None, "SCT INCOMING", "cat_groceries", None) == HELD_OUTSIDE_CUT
    assert held_reason("ml", None, None, "cat_groceries", None) == HELD_OUTSIDE_CUT
    assert held_reason("fallback", None, None, "cat_income_other", None) == HELD_OUTSIDE_CUT
    likely = {"category_id": "cat_dining", "certainty": "likely"}
    agreeing = {"category_id": "cat_groceries", "certainty": "certain"}
    assert held_reason("dictionary", None, None, "cat_groceries", likely) is None
    assert held_reason("dictionary", None, None, "cat_groceries", agreeing) is None


def test_what_the_reader_taught_is_never_held() -> None:
    certain_other = {"category_id": "cat_dining", "certainty": "certain"}
    for stage in ("rule", "memory", "internal_transfer"):
        assert reader_taught(stage, None)
        assert held_reason(stage, None, "SCT INCOMING", "cat_groceries", certain_other) is None
    assert reader_taught("dictionary", {"alias_source": "user"})
    assert not reader_taught("dictionary", {"alias_source": "curated"})


def test_the_code_is_the_description_of_the_bank_code_upper_cased() -> None:
    assert transaction_code({"bank_transaction_code": {"description": " pos national "}}) == "POS NATIONAL"
    assert transaction_code({"bank_transaction_code": {"code": "PMNT"}}) is None
    assert transaction_code(None) is None
    assert transaction_code("not a payload") is None


# ── A RULE BALANCE SHIPS IS BALANCE'S ANSWER, NOT THE READER'S (#1925) ──
# The ten rules a fresh installation carries filed whatever they matched, without the cut and
# without a question, and the drawer called each "one of your rules". A shipped rule exactly as
# Balance shipped it now files only where it measured at the line; the reader's own rules, and a
# shipped rule the reader changed, still file as the reader's.
_GROCERIES = next(s for s in SHIPPED_RULES if s.category_id == "cat_groceries")


def _shipped(shipped: ShippedRule = _GROCERIES, **change: object) -> Rule:
    columns: dict[str, object] = {"pattern": shipped.pattern, "match_field": shipped.match_field,
                                  "category_id": shipped.category_id, "priority": shipped.priority, "is_active": True}
    return Rule(**{**columns, **change})


def test_a_shipped_rule_files_only_where_it_measured_at_the_line(monkeypatch: pytest.MonkeyPatch) -> None:
    shipped = {"rule_id": 1, "match_field": _GROCERIES.match_field, "shipped": _GROCERIES.pattern}
    certain_other = {"category_id": "cat_dining", "certainty": "certain"}
    assert not reader_taught("rule", shipped)
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset(), raising=False)
    assert held_reason("rule", shipped, None, "cat_groceries", None) == HELD_OUTSIDE_CUT
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({_GROCERIES.key}), raising=False)
    assert held_reason("rule", shipped, None, "cat_groceries", None) is None
    assert held_reason("rule", shipped, "SCT INCOMING", "cat_groceries", None) is None, "a rule reads no bank code"
    assert held_reason("rule", shipped, None, "cat_groceries", certain_other) == HELD_MODEL_VETO
    # The reader's own rule, and a shipped one the reader changed: no `shipped` in the detail.
    assert held_reason("rule", {"rule_id": 2, "match_field": "counterparty_name"}, None, "cat_dining", certain_other) is None


@pytest.mark.asyncio
async def test_a_shipped_rule_under_the_line_leaves_the_row_to_the_steps_below_it(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Jumbo's bakery: the shipped groceries rule matches it, and so does the word "bakkerij" one step down.
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset(), raising=False)
    db_session.add(_shipped())
    tx = _txn("tx_shipped_below", "Jumbo Bakkerij")
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    decision = await _decision(db_session, "tx_shipped_below")
    assert decision.stage_name == "description", "the measured step below answers, not the unmeasured rule"
    assert tx.category_id == "cat_groceries" and decision.explanation_json["held"] is None


@pytest.mark.asyncio
async def test_a_shipped_rule_alone_is_a_proposal_and_at_the_line_a_filing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(_shipped())
    alone = _txn("tx_shipped_alone", "Ekoplaza Utrecht")
    db_session.add(alone)
    await db_session.flush()
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset(), raising=False)

    await apply_categorization(db_session, [alone])

    assert alone.category_id == "cat_uncategorized" and alone.categorization_source is None
    decision = await _decision(db_session, "tx_shipped_alone")
    assert (decision.stage_name, decision.chosen_category_id) == ("rule", "cat_groceries")
    assert decision.explanation_json["held"] == HELD_OUTSIDE_CUT

    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({_GROCERIES.key}), raising=False)
    await apply_categorization(db_session, [alone])

    assert (alone.category_id, alone.categorization_source) == ("cat_groceries", "rule")


@pytest.mark.asyncio
async def test_what_the_reader_taught_comes_before_a_shipped_rule_even_at_the_line(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({_GROCERIES.key}), raising=False)
    db_session.add(_shipped())
    # A rule of the reader's own, at a lower priority than the shipped one.
    db_session.add(Rule(pattern=r"ekoplaza", match_field="counterparty_name", category_id="cat_dining", priority=1))
    # And a correction the memory holds for another shop the shipped rule matches.
    db_session.add(CategoryMemory(key_kind="name", key_value=normalize_name("Picnic") or "", category_id="cat_shopping"))
    # A shipped rule the reader changed is theirs: here only its priority.
    transport = next(s for s in SHIPPED_RULES if s.category_id == "cat_transport")
    db_session.add(_shipped(transport, priority=transport.priority + 1))
    rows = [_txn("tx_own_rule", "Ekoplaza Utrecht"), _txn("tx_memory", "Picnic"), _txn("tx_changed", "GVB Amsterdam")]
    db_session.add_all(rows)
    await db_session.flush()

    await apply_categorization(db_session, rows)

    assert [t.category_id for t in rows] == ["cat_dining", "cat_shopping", "cat_transport"]
    changed = await _decision(db_session, "tx_changed")
    assert changed.explanation_json["held"] is None
    rule_step = next(s for s in changed.explanation_json["stage_trace"] if s["stage"] == "rule")
    assert "shipped" not in (rule_step["detail"] or {})


@pytest.mark.asyncio
@pytest.mark.parametrize("correction", ["the row", "the selection bar"])
async def test_the_groceries_rule_files_and_after_one_correction_of_a_row_it_filed_it_asks(
    db_session: AsyncSession, client: AsyncClient, correction: str
) -> None:
    """#1946, acceptance (a): the groceries rule is at the line as it ships, so it files. One
    correction of a row it filed, on the row or on the selection bar, takes it off the line on this
    installation: its next answer is a proposal, as under the line."""
    db_session.add(_shipped())
    filed = _txn("tx_filed", "Ekoplaza Utrecht")
    db_session.add(filed)
    await db_session.commit()
    await apply_categorization(db_session, [filed])
    await db_session.commit()
    assert (filed.category_id, filed.categorization_source) == ("cat_groceries", "rule")

    if correction == "the row":
        response = await client.patch("/api/v1/transactions/tx_filed", json={"category_id": "cat_shopping"})
    else:
        response = await client.post("/api/v1/transactions/bulk-categorize", json={
            "transaction_ids": ["tx_filed"], "category_id": "cat_shopping", "remember": False})
    assert response.status_code == 200, response.text
    assert await shipped_rules.off_the_line(db_session) == {_GROCERIES.key}

    later = _txn("tx_later", "Picnic B.V.")
    db_session.add(later)
    await db_session.flush()
    await apply_categorization(db_session, [later])

    assert (later.category_id, later.categorization_source) == ("cat_uncategorized", None), "it asks"
    decision = await _decision(db_session, "tx_later")
    assert (decision.stage_name, decision.chosen_category_id, decision.explanation_json["held"]) == (
        "rule", "cat_groceries", HELD_OUTSIDE_CUT), "the rule's answer is the proposal"


@pytest.mark.asyncio
@pytest.mark.parametrize("correction", ["the row", "the selection bar"])
async def test_a_correction_of_a_row_the_readers_own_rule_filed_leaves_the_shipped_rule_at_the_line(
    db_session: AsyncSession, client: AsyncClient, correction: str
) -> None:
    """Only a row the shipped rule's key filed counts against it: a row the reader's own groceries rule
    filed is the reader's to correct, also where the shipped pattern matches it (its decision says which rule filed it)."""
    db_session.add(_shipped())
    db_session.add(Rule(pattern=r"jumbo", match_field="counterparty_name", category_id="cat_groceries", priority=1))
    own = _txn("tx_own", "Jumbo Utrecht")
    db_session.add(own)
    await db_session.commit()
    await apply_categorization(db_session, [own])
    await db_session.commit()
    assert (own.category_id, own.categorization_source) == ("cat_groceries", "rule")
    assert re.search(_GROCERIES.pattern, "Jumbo Utrecht", re.IGNORECASE), "the shipped pattern matches this shop too"

    if correction == "the row":
        response = await client.patch("/api/v1/transactions/tx_own", json={"category_id": "cat_dining"})
    else:
        response = await client.post("/api/v1/transactions/bulk-categorize", json={
            "transaction_ids": ["tx_own"], "category_id": "cat_dining", "remember": False})

    assert response.status_code == 200, response.text
    assert await shipped_rules.off_the_line(db_session) == set()


@pytest.mark.asyncio
async def test_a_correction_of_a_row_whose_decision_is_gone_is_judged_by_the_shipped_pattern(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A row whose decision the retention prune dropped: the shipped rule's category and pattern decide."""
    db_session.add(_shipped())
    filed = _txn("tx_pruned", "Jumbo Utrecht")
    db_session.add(filed)
    await db_session.commit()
    await apply_categorization(db_session, [filed])
    await db_session.delete(await _decision(db_session, "tx_pruned"))
    await db_session.commit()
    assert (filed.category_id, filed.categorization_source) == ("cat_groceries", "rule")

    response = await client.patch("/api/v1/transactions/tx_pruned", json={"category_id": "cat_dining"})

    assert response.status_code == 200, response.text
    assert await shipped_rules.off_the_line(db_session) == {_GROCERIES.key}


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmation", ["the row", "a note", "the selection bar"])
async def test_confirming_a_row_the_shipped_rule_filed_in_its_own_category_leaves_the_rule_at_the_line(
    db_session: AsyncSession, client: AsyncClient, confirmation: str
) -> None:
    """Filing a row again where the shipped rule put it is no error: the selection bar notes each row
    before its own check whether the row moved, so `note_correction` must see that it did not."""
    db_session.add(_shipped())
    filed = _txn("tx_same", "Albert Heijn 1234")
    db_session.add(filed)
    await db_session.commit()
    await apply_categorization(db_session, [filed])
    await db_session.commit()
    assert (filed.category_id, filed.categorization_source) == ("cat_groceries", "rule")

    if confirmation == "the row":
        response = await client.patch("/api/v1/transactions/tx_same", json={"category_id": "cat_groceries"})
    elif confirmation == "a note":
        response = await client.patch("/api/v1/transactions/tx_same", json={"notes": "weekly shop"})
    else:
        response = await client.post("/api/v1/transactions/bulk-categorize", json={
            "transaction_ids": ["tx_same"], "category_id": "cat_groceries", "remember": False})

    assert response.status_code == 200, response.text
    assert await shipped_rules.off_the_line(db_session) == set()


def test_a_dictionary_hit_on_a_persons_name_is_asked_under_every_cut() -> None:
    """#2268 (K2-14, K2-15): a hit the lookup marks `person` is a question, with a code or without,
    under every cut, and a legacy name stub of the reader's is no answer of theirs."""
    person = {"alias_source": "places", "person": True}
    for code in (None, "SCT INCOMING"):
        for cut in automatic_filing.CUTS:
            assert held_reason("dictionary", person, code, "cat_groceries", None, cut=cut) == HELD_PERSON
    stub = {"alias_source": "user", "person": True}
    assert not reader_taught("dictionary", stub)
    assert held_reason("dictionary", stub, None, "cat_home", None) == HELD_PERSON
    assert held_reason("dictionary", {"alias_source": "places"}, None, "cat_groceries", None) is None


async def _alias(db: AsyncSession, search_string: str, category_id: str, source: str) -> None:
    merchant = Merchant(clean_name=search_string.title(), category_id=category_id, source=source)
    db.add(merchant)
    await db.flush()
    db.add(MerchantAlias(merchant_id=merchant.id, category_id=category_id, search_string=search_string,
                         alias_type="name", source=source))
    await db.flush()


@pytest.mark.asyncio
async def test_a_persons_name_the_places_list_holds_is_asked_and_the_shops_still_file(
    db_session: AsyncSession,
) -> None:
    """#2268 (K2-14, K2-19): "Albert Jansen" is a person whatever a places list holds, so the row waits
    with the hit as its proposal; Albert Heijn, Kruidvat and a cash withdrawal still file, and a
    deposit at the cash machine is no cash. Aliases seeded by hand, not by the curated loader (K2-26)."""
    await _alias(db_session, "albert", "cat_groceries", "places")
    await _alias(db_session, "albert heijn", "cat_groceries", "curated")
    await _alias(db_session, "kruidvat", "cat_health", "curated")
    await _alias(db_session, "geldmaat", "cat_cash", "curated")
    rows = [
        _txn("tx_person", "Albert Jansen", amount=-25.0),
        _txn("tx_ah", "Albert Heijn 1234 Amsterdam", amount=-25.0),
        _txn("tx_kruidvat", "Kruidvat", amount=-10.0),
        _txn("tx_cash", "Geldmaat Amsterdam", amount=-50.0),
        _txn("tx_deposit", "Geldmaat Storting", amount=200.0),
    ]
    db_session.add_all(rows)
    await db_session.flush()

    await apply_categorization(db_session, rows)

    person, ah, kruidvat, cash, deposit = rows
    assert person.category_id == "cat_uncategorized"
    decision = await _decision(db_session, "tx_person")
    assert decision.chosen_category_id == "cat_groceries"
    assert decision.explanation_json["held"] == HELD_PERSON
    assert ah.category_id == "cat_groceries"
    assert kruidvat.category_id == "cat_health"
    assert cash.category_id == "cat_cash"
    assert deposit.category_id != "cat_cash"
    assert (await _decision(db_session, "tx_deposit")).chosen_category_id != "cat_cash"
