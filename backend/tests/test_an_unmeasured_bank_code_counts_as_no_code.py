"""A bank code that was never measured counts as no code, or as the kind of payment it names (#1914).

The cut of 23 September 2026 filed a dictionary or description answer only when its (stage, bank
code) pair was on an allowlist measured on the owner's ledger. A code of another bank was never on
it, so every answer beside it became a question: a tester at another bank saw 328 of his 2,507
transactions filed. The owner's decision of 2 October 2026 turns the rule around: an answer of those
two stages is held only when its pair was MEASURED and stayed under the 98 % line, and a code never
measured is judged like no code, which measured above 98 % for both stages. The tester's bank writes
its codes in Dutch, and an IDEAL or ONLINE BANKIEREN payment is the same kind as the owner's SEPA
IDEAL TRANSFERS or SCT INCOMING, which measured under the line: so by default an unmeasured code is
read for its family first, and takes the verdict the owner's ledgers gave that family.

What must hold:

* an unmeasured code that names no family, beside a dictionary answer, is filed — by the engine,
  by the salary pass, and left filed by the start job's selector;
* a code measured below the line (SEPA IDEAL TRANSFERS) still makes the answer a question, and so
  does a tester's code of the same family (IDEAL, ONLINE BANKIEREN), while a card payment, a direct
  debit or a cash withdrawal in his words is filed;
* the model's certain veto still holds a row back beside an unmeasured code;
* on the owner's ledgers nothing changes under any of the three cuts: every one of the nineteen
  pairs measured there is held exactly when the allowlist held it.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services import automatic_filing
from app.services.automatic_filing import (
    CUT_ALLOWLIST,
    CUT_FAMILIES,
    CUT_NO_CODE,
    CUTS,
    HELD_MODEL_VETO,
    HELD_OUTSIDE_CUT,
    filings_outside_the_cut,
    held_reason,
    payment_family,
)
from app.services.categorization import apply_categorization, salary_held
from app.services.categorization_governance import latest_decisions
from app.services.merchant_lookup import bulk_upsert_aliases

# A code of another bank that names no family (an ISO 20022 domain-family-subfamily code, the shape a
# Rabobank-like payload carries): never seen on the owner's ledgers.
UNMEASURED = "PMNT-RCDT-ESCT"
MEASURED_BELOW = "SEPA IDEAL TRANSFERS"
CERTAIN_OTHER = {"category_id": "cat_dining", "certainty": "certain"}

# THE NINETEEN PAIRS MEASURED ON THE OWNER'S TWO LEDGERS (DEV and production, 2 October 2026, counts
# only), and the allowlist of 23 September 2026 that decided them until #1914. Written out here
# rather than imported, so a change to either set in the module is a change this test sees.
MEASURED_DICTIONARY = (
    None, "POS NATIONAL", "SDD-CREDITOR", "SEPA IDEAL TRANSFERS", "POS INTERNATIONAL",
    "ATM US ON THEM NATIONAL", "SCT INCOMING", "ATM US ON THEM INTERNATIONAL",
    "SCT BATCHES CRED INDIVUALS", "ATM DEPOSIT", "SCT SINGLE OUTG",
)
MEASURED_DESCRIPTION = (
    None, "POS NATIONAL", "PERIODICAL TRANSFER", "POS INTERNATIONAL", "SEPA IDEAL TRANSFERS",
    "SCT SINGLE OUTG", "SCT INCOMING", "SDD-CREDITOR",
)
ALLOWLIST_OF_23_SEPTEMBER = {
    ("dictionary", None), ("dictionary", "POS NATIONAL"), ("dictionary", "POS INTERNATIONAL"),
    ("dictionary", "SDD-CREDITOR"), ("dictionary", "ATM US ON THEM NATIONAL"),
    ("description", None), ("description", "POS NATIONAL"), ("description", "PERIODICAL TRANSFER"),
}
MEASURED_PAIRS = [("dictionary", code) for code in MEASURED_DICTIONARY] + [
    ("description", code) for code in MEASURED_DESCRIPTION
]


def _txn(id_: str, name: str, *, code: str | None, amount: float = -5.0, description: str | None = None,
         category: str | None = None, source: str | None = None) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=amount, currency="EUR",
        description=description, counterparty_name=name, category_id=category,
        categorization_source=source, is_manual_override=False,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
    )


def _filed(stage: str, code: str | None, cut: str | None = None) -> bool:
    return held_reason(stage, None, code, "cat_groceries", None, cut=cut) is None


def test_nineteen_pairs_were_measured_and_the_families_cut_is_the_default() -> None:
    assert len(set(MEASURED_PAIRS)) == len(MEASURED_PAIRS) == 19
    assert automatic_filing.CUT == CUT_FAMILIES
    assert set(CUTS) == {CUT_ALLOWLIST, CUT_NO_CODE, CUT_FAMILIES}


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize(("stage", "code"), MEASURED_PAIRS)
def test_every_pair_measured_on_the_owners_ledgers_is_held_exactly_as_before(
    stage: str, code: str | None, cut: str
) -> None:
    before = None if (stage, code) in ALLOWLIST_OF_23_SEPTEMBER else HELD_OUTSIDE_CUT
    assert held_reason(stage, None, code, "cat_groceries", None, cut=cut) == before


MEASURED_CODES = sorted({code for _stage, code in MEASURED_PAIRS}, key=lambda code: code or "")


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("stage", ["dictionary", "description"])
@pytest.mark.parametrize("code", MEASURED_CODES)
def test_a_code_measured_at_any_stage_keeps_the_allowlists_verdict_at_every_stage(
    code: str | None, stage: str, cut: str
) -> None:
    """A code that occurs on the owner's ledgers is no unmeasured code: beside the stage it was not
    counted for — a dictionary answer beside PERIODICAL TRANSFER, the salary pass's description beside
    SCT BATCHES CRED INDIVUALS — it keeps the allowlist's verdict, so nothing changes on his kind of
    ledger. Only a code measured nowhere is read for its family or counts as no code."""
    before = None if (stage, code) in ALLOWLIST_OF_23_SEPTEMBER else HELD_OUTSIDE_CUT
    assert held_reason(stage, None, code, "cat_groceries", None, cut=cut) == before


def test_an_unmeasured_code_that_names_no_family_is_judged_like_no_code() -> None:
    for stage in ("dictionary", "description"):
        for code in (UNMEASURED, "XYZ"):
            assert _filed(stage, code)
            assert _filed(stage, code, CUT_NO_CODE)
            assert not _filed(stage, code, CUT_ALLOWLIST)
    # Every other stage keeps its behaviour: the model and the fallback are never filed on their own.
    for cut in CUTS:
        assert held_reason("ml", None, UNMEASURED, "cat_groceries", None, cut=cut) == HELD_OUTSIDE_CUT
        assert held_reason("fallback", None, UNMEASURED, "cat_income_other", None, cut=cut) == HELD_OUTSIDE_CUT
        assert held_reason("txn_code", None, None, "cat_salary", None, cut=cut) == HELD_OUTSIDE_CUT


def test_a_testers_codes_take_the_verdict_of_their_family() -> None:
    """The codes of tester AB's bank (2 October 2026), generic labels; none occurs on the owner's
    ledgers. What the owner's ledgers measured of each kind of payment decides."""
    for code in ("BETAALAUTOMAAT", "INCASSO", "GELDAUTOMAAT"):
        assert _filed("dictionary", code), code
    for code in ("IDEAL", "IDEAL | WERO", "ONLINE BANKIEREN", "OVERSCHRIJVING", "VERZAMELBETALING"):
        assert not _filed("dictionary", code), code
    # the description stage measured the card payment above the line and the direct debit below it
    assert _filed("description", "BETAALAUTOMAAT")
    for code in ("INCASSO", "IDEAL", "IDEAL | WERO", "ONLINE BANKIEREN"):
        assert not _filed("description", code), code
    # The plain rule files every one of them; the allowlist none.
    for code in ("IDEAL", "ONLINE BANKIEREN", "INCASSO"):
        assert _filed("description", code, CUT_NO_CODE)
        assert not _filed("dictionary", code, CUT_ALLOWLIST)


# Every code a family names, in the spelling a bank writes it, and words that merely look like one.
FAMILY_CODES = [
    ("BETAALAUTOMAAT", "pos"), ("PINBETALING", "pos"), ("KAARTBETALING", "pos"), ("CARD PAYMENT ABROAD", "pos"),
    ("POS NATIONAL", "pos"), ("Kartenzahlung", "pos"), ("DEBITKARTENZAHLUNG", "pos"),
    ("SDD-CREDITOR", "direct_debit"), ("DIRECT DEBIT", "direct_debit"), ("INCASSO", "direct_debit"),
    ("EUROINCASSO", "direct_debit"), ("SEPA-Lastschrift", "direct_debit"), ("SEPA-BASISLASTSCHRIFT", "direct_debit"),
    ("GELDAUTOMAAT", "atm"), ("Geldautomat", "atm"), ("ATM DEPOSIT", "atm"),
    ("IDEAL", "ideal"), ("IDEAL | WERO", "ideal"), ("WERO", "ideal"), ("SEPA IDEAL TRANSFERS", "ideal"),
    ("SCT INCOMING", "transfer"), ("SCT SINGLE OUTG", "transfer"), ("SEPA CREDIT TRANSFER", "transfer"),
    ("TRANSFER", "transfer"), ("BANK TRANSFER", "transfer"), ("ONLINE BANKING", "transfer"),
    ("ONLINE BANKIEREN", "transfer"), ("INTERNETBANKIEREN", "transfer"), ("TELEFONISCH BANKIEREN", "transfer"),
    ("OVERSCHRIJVING", "transfer"), ("OVERBOEKING", "transfer"), ("Überweisung", "transfer"),
    ("Echtzeitüberweisung", "transfer"),
    ("SCT BATCHES CRED INDIVUALS", "batch"), ("VERZAMELBETALING", "batch"), ("Sammelüberweisung", "batch"),
    ("PERIODICAL TRANSFER", "periodical"), ("STANDING ORDER", "periodical"), ("PERIODIEKE OVERBOEKING", "periodical"),
    ("PERIODIEKE OVERSCHRIJVING", "periodical"), ("Dauerauftrag", "periodical"), ("SEPA-DAUERAUFTRAG", "periodical"),
    # A short Latin token is a whole word, never part of one; a word that merely starts like a
    # family's word names nothing.
    ("POSTBANK", None), ("ATMOSFEER", None), ("SCTX", None), ("SDDX", None), ("IDEALE", None),
    (UNMEASURED, None), (None, None),
]


@pytest.mark.parametrize(("code", "family"), FAMILY_CODES)
def test_a_code_is_read_for_its_family(code: str | None, family: str | None) -> None:
    """Upper-cased; on whole words, and a German compound's stem inside a word as well. iDEAL comes
    before the transfer its English code also spells, a standing order and a batch before the plain
    transfer."""
    assert payment_family(code) == family


def test_the_families_verdicts_are_the_owners_measurements() -> None:
    """Derived from the two lists, never written out: held where every code of the family measured
    for that stage stayed under the line, filed where one of them cleared it, none where none was
    measured (a code of that family then counts as no code)."""
    assert automatic_filing._FAMILY_HELD == {
        ("dictionary", "pos"): False,
        ("dictionary", "direct_debit"): False,
        ("dictionary", "atm"): False,
        ("dictionary", "ideal"): True,
        ("dictionary", "transfer"): True,
        ("dictionary", "batch"): True,
        ("description", "pos"): False,
        ("description", "periodical"): False,
        ("description", "direct_debit"): True,
        ("description", "ideal"): True,
        ("description", "transfer"): True,
    }


def test_the_models_veto_still_holds_beside_an_unmeasured_code() -> None:
    for cut in (CUT_NO_CODE, CUT_FAMILIES):
        assert held_reason("dictionary", None, UNMEASURED, "cat_groceries", CERTAIN_OTHER, cut=cut) == HELD_MODEL_VETO
    # and beside a code measured below the line the pair holds it first, as before
    assert held_reason("dictionary", None, MEASURED_BELOW, "cat_groceries", CERTAIN_OTHER) == HELD_OUTSIDE_CUT


@pytest.mark.asyncio
async def test_the_engine_files_a_dictionary_answer_beside_an_unmeasured_code(db_session: AsyncSession) -> None:
    # A shop the shipped list knows, so the dictionary answers and not the reader.
    await bulk_upsert_aliases(db_session, [("Harlo Brood", "cat_groceries", "harlo brood", "name")], source="curated")
    rows = {
        "tx_other_bank": UNMEASURED,
        "tx_card": "BETAALAUTOMAAT",
        "tx_ideal": MEASURED_BELOW,
        # the code compares upper-cased, as `transaction_code` reads it
        "tx_lower": MEASURED_BELOW.lower(),
        "tx_testers_ideal": "iDEAL",
    }
    txns = [_txn(tx_id, "Harlo Brood", code=code) for tx_id, code in rows.items()]
    db_session.add_all(txns)
    await db_session.flush()

    await apply_categorization(db_session, txns)
    await db_session.flush()

    filed = {t.id: (t.category_id, t.categorization_source) for t in txns}
    assert filed == {
        "tx_other_bank": ("cat_groceries", "dictionary"),
        "tx_card": ("cat_groceries", "dictionary"),
        "tx_ideal": ("cat_uncategorized", None),
        "tx_lower": ("cat_uncategorized", None),
        "tx_testers_ideal": ("cat_uncategorized", None),
    }
    decisions = {
        d.transaction_id: (d.stage_name, d.chosen_category_id, d.explanation_json["held"])
        for d in (await db_session.execute(select(CategorizationDecision))).scalars()
    }
    assert decisions == {
        "tx_other_bank": ("dictionary", "cat_groceries", None),
        "tx_card": ("dictionary", "cat_groceries", None),
        "tx_ideal": ("dictionary", "cat_groceries", HELD_OUTSIDE_CUT),
        "tx_lower": ("dictionary", "cat_groceries", HELD_OUTSIDE_CUT),
        "tx_testers_ideal": ("dictionary", "cat_groceries", HELD_OUTSIDE_CUT),
    }


def test_the_salary_pass_files_beside_an_unmeasured_code() -> None:
    def paycheck(code: str) -> Transaction:
        return _txn("pay", "Vrelmop Bouw BV", code=code, amount=3000.0)

    assert salary_held(paycheck(UNMEASURED), None) is None
    assert salary_held(paycheck("SCT INCOMING"), None) == HELD_OUTSIDE_CUT
    assert salary_held(paycheck("ONLINE BANKIEREN"), None) == HELD_OUTSIDE_CUT
    # measured on the owner's ledgers for the dictionary only: the allowlist held it, and still does
    assert salary_held(paycheck("SCT BATCHES CRED INDIVUALS"), None) == HELD_OUTSIDE_CUT


@pytest.mark.asyncio
async def test_the_start_jobs_selector_leaves_a_filing_beside_an_unmeasured_code(db_session: AsyncSession) -> None:
    db_session.add_all([
        _txn("old_other_bank", "Plimsy Grob", code=UNMEASURED, category="cat_groceries", source="dictionary"),
        _txn("old_card", "Plimsy Grob", code="BETAALAUTOMAAT", category="cat_groceries", source="dictionary"),
        _txn("old_ideal", "Plimsy Grob", code=MEASURED_BELOW, category="cat_groceries", source="dictionary"),
        _txn("old_testers_ideal", "Plimsy Grob", code="IDEAL", category="cat_groceries", source="dictionary"),
        _txn("old_model", "Tandu Wexel", code=UNMEASURED, category="cat_shopping", source="ml"),
    ])
    await db_session.commit()

    assert await filings_outside_the_cut(db_session) == {"old_ideal", "old_testers_ideal", "old_model"}


async def _held(db: AsyncSession, tx_id: str) -> str | None:
    await db.flush()
    decision = (await latest_decisions(db, [tx_id]))[tx_id]
    return decision.explanation_json["held"]


@pytest.mark.asyncio
async def test_a_re_sort_after_a_cut_change_rewrites_why_the_decision_waited(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A decision that still names the same stage and category was kept as it stood, its reason with
    it: after this cut a re-sort filed the row and its decision still said it waited outside the cut.
    The labels file and the start job read that reason, so a changed reason is a changed decision."""
    await bulk_upsert_aliases(db_session, [("Harlo Brood", "cat_groceries", "harlo brood", "name")], source="curated")
    card = _txn("card", "Harlo Brood", code="BETAALAUTOMAAT")
    db_session.add(card)
    await db_session.flush()

    monkeypatch.setattr(automatic_filing, "CUT", CUT_ALLOWLIST)  # the cut the row was decided under
    await apply_categorization(db_session, [card])
    assert card.category_id == "cat_uncategorized"
    assert await _held(db_session, "card") == HELD_OUTSIDE_CUT

    monkeypatch.setattr(automatic_filing, "CUT", CUT_FAMILIES)  # the update
    # And the labels measured it at the line: until then a re-sort keeps the held row waiting (#1926).
    monkeypatch.setattr(automatic_filing, "CUTS_ON_THE_LABELS", {CUT_FAMILIES: (189, 189)})
    await apply_categorization(db_session, [card])
    assert (card.category_id, card.categorization_source) == ("cat_groceries", "dictionary")
    assert await _held(db_session, "card") is None
