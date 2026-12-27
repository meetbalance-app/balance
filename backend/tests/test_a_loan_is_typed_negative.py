"""A hand-kept loan typed as a positive figure is refused, with a sentence (#1332).

Net worth sums balances as they stand; a debt counts because it is negative. A loan typed the natural
way — 15000 — therefore ADDED fifteen thousand: checking 1000 plus that loan came to 16000 where the
same loan as a manual liability gives -14000. The owner's decision of 23 September 2026 is to refuse
the positive figure rather than flip its sign, so every way of arriving at one is closed here: the
create route, a new balance on a debt account, and a positive account being made a debt.

And the three ways after it (#1574), through one check (`loan_in_credit`): a credit typed onto the
loan or a typed row retyped into one, a typed row moved onto or off it, and the transfer pass, which
leaves the balance where it stood rather than take a loan above zero. And the last remainder, by the
owner's decision of 27 September 2026 that a loan never goes above zero: a row taken away (hidden on
its own, behind its copy or again with a group put back, or deleted) gives back the move it made, a
row put back makes it again, whether a typed row's own amount or a transfer the pass booked against
the loan, and a step that would take the loan above zero is refused. A step that lowers it is not.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.account import DEBT_MUST_BE_NEGATIVE, LOAN_IN_CREDIT_CODE, LOAN_WOULD_BE_IN_CREDIT
from app.services.transfer_matcher import match_internal_transfers, would_lift_a_loan_into_credit

pytestmark = pytest.mark.asyncio


async def _create(client: AsyncClient, iban: str, balance: float, kind: str) -> dict:
    response = await client.post(
        "/api/v1/accounts", json={"iban": iban, "name": "x", "balance": balance, "account_kind": kind}
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_a_positive_loan_is_refused_on_create_with_the_sentence(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/accounts",
        json={"iban": "NL91LOAN0000013321", "name": "Mortgage", "balance": 15000.0, "account_kind": "debt"},
    )
    assert response.status_code == 422, response.text
    assert DEBT_MUST_BE_NEGATIVE in response.text
    listed = await client.get("/api/v1/accounts")
    assert not any(row["iban"] == "NL91LOAN0000013321" for row in listed.json())


async def test_a_negative_loan_and_a_zero_one_are_created(client: AsyncClient) -> None:
    owed = await _create(client, "NL91LOAN0000013322", -15000.0, "debt")
    assert owed["balance"] == pytest.approx(-15000.0)
    paid_off = await _create(client, "NL91LOAN0000013323", 0.0, "debt")
    assert paid_off["balance"] == pytest.approx(0.0)


async def test_a_positive_balance_on_a_loan_is_refused_on_update(client: AsyncClient) -> None:
    loan = await _create(client, "NL91LOAN0000013324", -15000.0, "debt")
    response = await client.patch(f"/api/v1/accounts/{loan['id']}", json={"balance": 14000.0})
    assert response.status_code == 422, response.text
    assert DEBT_MUST_BE_NEGATIVE in response.text
    still = await client.patch(f"/api/v1/accounts/{loan['id']}", json={"balance": -14000.0})
    assert still.status_code == 200, still.text
    assert still.json()["balance"] == pytest.approx(-14000.0)


async def test_a_positive_account_cannot_be_made_a_loan(client: AsyncClient) -> None:
    savings = await _create(client, "NL91LOAN0000013325", 2500.0, "savings")
    response = await client.patch(f"/api/v1/accounts/{savings['id']}", json={"manual_account_kind": "debt"})
    assert response.status_code == 422, response.text
    both = await client.patch(
        f"/api/v1/accounts/{savings['id']}", json={"manual_account_kind": "debt", "balance": -2500.0}
    )
    assert both.status_code == 200, both.text
    assert both.json()["manual_account_kind"] == "debt"


async def _balance(client: AsyncClient, account_id: str) -> float:
    return float((await client.get(f"/api/v1/accounts/{account_id}")).json()["balance"])


async def _typed_row(client: AsyncClient, account_id: str, amount: float, kind: str) -> Response:
    return await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account_id, "booking_date": "2026-09-20", "amount": amount, "kind": kind},
    )


async def test_a_typed_credit_cannot_take_a_loan_above_zero(client: AsyncClient) -> None:
    """#1574, the first way: a credit typed onto the loan, or a typed row retyped into a larger one."""
    loan = await _create(client, "NL91LOAN0000015741", -100.0, "debt")
    refused = await _typed_row(client, loan["id"], 150.0, "income")
    assert refused.status_code == 422, refused.text
    assert LOAN_WOULD_BE_IN_CREDIT in refused.text
    assert await _balance(client, loan["id"]) == pytest.approx(-100.0)

    repaid = await _typed_row(client, loan["id"], 60.0, "income")
    assert repaid.status_code == 201, repaid.text
    assert await _balance(client, loan["id"]) == pytest.approx(-40.0)
    retyped = await client.patch(f"/api/v1/transactions/{repaid.json()['id']}", json={"amount": 150.0})
    assert retyped.status_code == 422, retyped.text
    assert await _balance(client, loan["id"]) == pytest.approx(-40.0)


async def test_a_row_moved_onto_or_off_a_loan_cannot_take_it_above_zero(client: AsyncClient) -> None:
    """#1574, the second way: a typed row moved between two hand-kept accounts, either direction."""
    loan = await _create(client, "NL91LOAN0000015742", -100.0, "debt")
    jar = await _create(client, "NL91LOAN0000015743", 0.0, "savings")
    credit = await _typed_row(client, jar["id"], 150.0, "income")
    assert credit.status_code == 201, credit.text
    onto = await client.patch(f"/api/v1/transactions/{credit.json()['id']}", json={"account_id": loan["id"]})
    assert onto.status_code == 422, onto.text
    assert LOAN_WOULD_BE_IN_CREDIT in onto.text

    debit = await _typed_row(client, loan["id"], 50.0, "expense")  # the loan grows to -150
    assert debit.status_code == 201, debit.text
    assert (await _typed_row(client, loan["id"], 120.0, "income")).status_code == 201  # paid to -30
    off = await client.patch(f"/api/v1/transactions/{debit.json()['id']}", json={"account_id": jar["id"]})
    assert off.status_code == 422, off.text
    assert await _balance(client, loan["id"]) == pytest.approx(-30.0)
    assert await _balance(client, jar["id"]) == pytest.approx(150.0)


async def test_the_transfer_pass_cannot_take_a_loan_above_zero(db_session: AsyncSession) -> None:
    """#1574, the third way: repayments from a linked account. 60 of the 100 owed moves the loan to
    -40; a 150 that would take it above zero is still a transfer, and moves nothing."""
    created = datetime(2026, 1, 1, 12, 0)
    db_session.add_all([
        Account(id="chk_1574", iban="NL91CHKX0000015744", name="Current", balance=900.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=created),
        Account(id="loan_1574", iban="NL91LOAN0000015745", name="Car loan", balance=-100.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
                created_at=created),
    ])
    await db_session.flush()
    day = date(2026, 5, 10)
    db_session.add_all([
        Transaction(id=tid, account_id="chk_1574", booking_date=day, value_date=day, amount=amount,
                    currency="EUR", counterparty_iban="NL91LOAN0000015745", counterparty_name="Car loan",
                    is_internal_transfer=False, is_manual_override=False)
        for tid, amount in (("t_repay_60", -60.0), ("t_repay_150", -150.0))
    ])
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()
    loan = await db_session.get(Account, "loan_1574")
    too_much = await db_session.get(Transaction, "t_repay_150")
    assert loan is not None and too_much is not None
    assert loan.balance == pytest.approx(-40.0)
    assert too_much.is_internal_transfer is True
    assert too_much.moved_manual_account_id is None


async def _hidden(db_session: AsyncSession, transaction_id: str) -> bool:
    row = await db_session.get(Transaction, transaction_id)
    assert row is not None
    return row.duplicate_of_id is not None


async def test_hiding_a_typed_debit_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, the fourth way: a debit typed on the loan and hidden gives the loan its amount back.
    One that would take it above zero is refused, with the sentence and its code; one that leaves
    it at zero is hidden."""
    loan = await _create(client, "NL91LOAN0000015746", -100.0, "debt")
    debit = await _typed_row(client, loan["id"], 50.0, "expense")  # the loan grows to -150
    assert debit.status_code == 201, debit.text
    assert (await _typed_row(client, loan["id"], 150.0, "income")).status_code == 201  # paid off
    refused = await client.post(f"/api/v1/transactions/{debit.json()['id']}/hide")
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == {
        "code": LOAN_IN_CREDIT_CODE,
        "message": LOAN_WOULD_BE_IN_CREDIT,
    }
    assert await _balance(client, loan["id"]) == pytest.approx(0.0)
    assert not await _hidden(db_session, debit.json()["id"])

    small = await _typed_row(client, loan["id"], 20.0, "expense")  # -20
    assert small.status_code == 201, small.text
    hidden = await client.post(f"/api/v1/transactions/{small.json()['id']}/hide")
    assert hidden.status_code == 200, hidden.text
    assert hidden.json() == {"hidden": 1}
    assert await _balance(client, loan["id"]) == pytest.approx(0.0)


async def test_deleting_a_typed_debit_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, the same for a typed debit deleted: refused above zero, deleted below it."""
    loan = await _create(client, "NL91LOAN0000015747", -100.0, "debt")
    debit = await _typed_row(client, loan["id"], 50.0, "expense")  # -150
    assert debit.status_code == 201, debit.text
    assert (await _typed_row(client, loan["id"], 120.0, "income")).status_code == 201  # paid to -30
    refused = await client.delete(f"/api/v1/transactions/{debit.json()['id']}")
    assert refused.status_code == 422, refused.text
    assert LOAN_WOULD_BE_IN_CREDIT in refused.text
    assert await _balance(client, loan["id"]) == pytest.approx(-30.0)
    assert await db_session.get(Transaction, debit.json()["id"]) is not None

    small = await _typed_row(client, loan["id"], 20.0, "expense")  # -50
    assert small.status_code == 201, small.text
    deleted = await client.delete(f"/api/v1/transactions/{small.json()['id']}")
    assert deleted.status_code == 204, deleted.text
    assert await _balance(client, loan["id"]) == pytest.approx(-30.0)


async def test_a_typed_debit_merged_into_its_copy_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, a bulk hide: a typed debit hidden behind its copy is refused as one hidden on its own
    is, and merged once the loan can take it back."""
    loan = await _create(client, "NL91LOAN0000015748", -100.0, "debt")
    first = await _typed_row(client, loan["id"], 50.0, "expense")
    copy = await _typed_row(client, loan["id"], 50.0, "expense")  # typed twice: -200
    assert first.status_code == 201 and copy.status_code == 201, copy.text
    assert (await _typed_row(client, loan["id"], 180.0, "income")).status_code == 201  # to -20
    body = {"keep_id": first.json()["id"], "hide_ids": [copy.json()["id"]]}
    refused = await client.post("/api/v1/transactions/duplicate-suspects/merge", json=body)
    assert refused.status_code == 422, refused.text
    assert LOAN_WOULD_BE_IN_CREDIT in refused.text
    assert await _balance(client, loan["id"]) == pytest.approx(-20.0)
    assert not await _hidden(db_session, copy.json()["id"])

    assert (await _typed_row(client, loan["id"], 60.0, "expense")).status_code == 201  # -80
    merged = await client.post("/api/v1/transactions/duplicate-suspects/merge", json=body)
    assert merged.status_code == 200, merged.text
    assert merged.json()["merged"] == 1
    assert await _balance(client, loan["id"]) == pytest.approx(-30.0)


async def test_hiding_a_put_back_row_again_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, the other bulk hide: the Undo of a group put back leaves a typed debit visible, counted
    as `left`, while hiding it again would take the loan above zero, and hides it once it would not."""
    loan = await _create(client, "NL91LOAN0000015749", -100.0, "debt")
    debit = await _typed_row(client, loan["id"], 50.0, "expense")  # -150
    assert debit.status_code == 201, debit.text
    debit_id = debit.json()["id"]
    assert (await client.post(f"/api/v1/transactions/{debit_id}/hide")).json() == {"hidden": 1}
    put_back = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": [debit_id]}
    )
    assert put_back.json() == {"restored": 1}  # -150 again
    assert (await _typed_row(client, loan["id"], 120.0, "income")).status_code == 201  # paid to -30
    again = {"rows": [{"id": debit_id, "duplicate_of_id": debit_id}]}
    kept = await client.post("/api/v1/transactions/duplicate-suspects/hide-again", json=again)
    assert kept.status_code == 200, kept.text
    assert kept.json() == {"hidden": 0, "left": 1}
    assert await _balance(client, loan["id"]) == pytest.approx(-30.0)
    assert not await _hidden(db_session, debit_id)

    assert (await _typed_row(client, loan["id"], 30.0, "expense")).status_code == 201  # -60
    hidden = await client.post("/api/v1/transactions/duplicate-suspects/hide-again", json=again)
    assert hidden.json() == {"hidden": 1, "left": 0}
    assert await _balance(client, loan["id"]) == pytest.approx(-10.0)


async def test_putting_a_typed_credit_back_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, a row put back makes its move again: a typed credit hidden (which lowers the loan and
    is never refused), then put back after the loan was paid down, would take it above zero and
    stays hidden; once it fits, it goes back. The Hidden tab's put-back, the Undo after a hide and
    a group put back all come through this route."""
    loan = await _create(client, "NL91LOAN0000015753", -100.0, "debt")
    credit = await _typed_row(client, loan["id"], 60.0, "income")  # -40
    assert credit.status_code == 201, credit.text
    credit_id = credit.json()["id"]
    assert (await client.post(f"/api/v1/transactions/{credit_id}/hide")).json() == {"hidden": 1}
    assert await _balance(client, loan["id"]) == pytest.approx(-100.0)
    assert (await _typed_row(client, loan["id"], 80.0, "income")).status_code == 201  # -20
    body = {"ids": [credit_id]}
    refused = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json=body)
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == LOAN_IN_CREDIT_CODE
    assert await _balance(client, loan["id"]) == pytest.approx(-20.0)
    assert await _hidden(db_session, credit_id)

    assert (await _typed_row(client, loan["id"], 50.0, "expense")).status_code == 201  # -70
    put_back = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json=body)
    assert put_back.status_code == 200, put_back.text
    assert put_back.json() == {"restored": 1}
    assert await _balance(client, loan["id"]) == pytest.approx(-10.0)
    assert not await _hidden(db_session, credit_id)


_CURRENT_B = "chk_1574b"
_LOAN_B = "loan_1574b"
_LOAN_B_IBAN = "NL91LOAN0000015755"


async def _a_loan_the_pass_moved(db_session: AsyncSession, rows: dict[str, float]) -> None:
    """A hand-kept loan of 100 and a current account whose rows name the loan's IBAN: the one-sided
    pass reads each as a transfer with the loan and moves it (`moved_manual_account_id`)."""
    created = datetime(2026, 1, 1, 12, 0)
    db_session.add_all([
        Account(id=_CURRENT_B, iban="NL91CHKX0000015754", name="Current", balance=900.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                created_at=created),
        Account(id=_LOAN_B, iban=_LOAN_B_IBAN, name="Car loan", balance=-100.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
                created_at=created),
    ])
    await db_session.flush()
    day = date(2026, 5, 10)
    db_session.add_all([
        Transaction(id=tid, account_id=_CURRENT_B, booking_date=day, value_date=day,
                    amount=amount, currency="EUR", counterparty_iban=_LOAN_B_IBAN,
                    counterparty_name="Car loan", is_internal_transfer=False,
                    is_manual_override=False)
        for tid, amount in rows.items()
    ])
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()
    for tid in rows:
        row = await db_session.get(Transaction, tid)
        assert row is not None and row.moved_manual_account_id == _LOAN_B


async def test_hiding_a_bank_row_that_moved_the_loan_cannot_take_it_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, a bank row: the pass booked a payout of 500 from the loan against it, twice (the
    statement came in twice), and hiding either row gives the loan its 500 back. Hidden on its own,
    merged into its copy or hidden again with a group, that is refused while it would take the loan
    above zero, and done once it would not."""
    await _a_loan_the_pass_moved(db_session, {"t_payout_1574": 500.0, "t_payout_1574b": 500.0})
    assert await _balance(client, _LOAN_B) == pytest.approx(-1100.0)
    assert (await _typed_row(client, _LOAN_B, 1060.0, "income")).status_code == 201  # -40

    hide = await client.post("/api/v1/transactions/t_payout_1574/hide")
    assert hide.status_code == 422, hide.text
    assert hide.json()["detail"]["code"] == LOAN_IN_CREDIT_CODE
    merge_body = {"keep_id": "t_payout_1574", "hide_ids": ["t_payout_1574b"]}
    merge = await client.post("/api/v1/transactions/duplicate-suspects/merge", json=merge_body)
    assert merge.status_code == 422, merge.text
    again = {"rows": [{"id": "t_payout_1574b", "duplicate_of_id": "t_payout_1574"}]}
    kept = await client.post("/api/v1/transactions/duplicate-suspects/hide-again", json=again)
    assert kept.status_code == 200, kept.text
    assert kept.json() == {"hidden": 0, "left": 1}
    assert await _balance(client, _LOAN_B) == pytest.approx(-40.0)
    assert not await _hidden(db_session, "t_payout_1574")
    assert not await _hidden(db_session, "t_payout_1574b")

    assert (await _typed_row(client, _LOAN_B, 500.0, "expense")).status_code == 201  # -540
    merged = await client.post("/api/v1/transactions/duplicate-suspects/merge", json=merge_body)
    assert merged.status_code == 200, merged.text
    assert merged.json()["merged"] == 1
    assert await _balance(client, _LOAN_B) == pytest.approx(-40.0)
    assert (await _typed_row(client, _LOAN_B, 480.0, "expense")).status_code == 201  # -520
    hidden = await client.post("/api/v1/transactions/t_payout_1574/hide")
    assert hidden.json() == {"hidden": 1}
    assert await _balance(client, _LOAN_B) == pytest.approx(-20.0)


async def test_putting_a_bank_row_back_cannot_take_a_loan_above_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574, a bank row put back: a repayment of 60 the pass booked against the loan, hidden (which
    lowers the loan and is never refused) and put back after the loan was paid down, would take it
    above zero and stays hidden; once it fits, it goes back and moves the loan again."""
    await _a_loan_the_pass_moved(db_session, {"t_repay_1574": -60.0})
    assert await _balance(client, _LOAN_B) == pytest.approx(-40.0)
    hidden = await client.post("/api/v1/transactions/t_repay_1574/hide")
    assert hidden.json() == {"hidden": 1}
    assert await _balance(client, _LOAN_B) == pytest.approx(-100.0)
    assert (await _typed_row(client, _LOAN_B, 80.0, "income")).status_code == 201  # -20

    body = {"ids": ["t_repay_1574"]}
    refused = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json=body)
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == LOAN_IN_CREDIT_CODE
    assert await _balance(client, _LOAN_B) == pytest.approx(-20.0)
    assert await _hidden(db_session, "t_repay_1574")

    assert (await _typed_row(client, _LOAN_B, 50.0, "expense")).status_code == 201  # -70
    put_back = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json=body)
    assert put_back.json() == {"restored": 1}
    assert await _balance(client, _LOAN_B) == pytest.approx(-10.0)


async def test_a_synced_loan_and_a_savings_account_are_not_held_to_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574 asks only of a hand-kept loan: a synced loan's figure is the bank's, and hiding a row on
    it moves nothing; a hand-kept savings account may stand above zero."""
    day = date(2026, 5, 10)
    db_session.add(
        Account(id="syn_loan_1574", iban="NL91SYNC0000015750", name="Mortgage", balance=-30.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="debt", created_at=datetime(2026, 1, 1, 12, 0))
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="t_syn_1574", account_id="syn_loan_1574", booking_date=day, value_date=day,
                    amount=-50.0, currency="EUR", counterparty_name="Bank",
                    is_internal_transfer=False, is_manual_override=False)
    )
    await db_session.commit()
    synced = await client.post("/api/v1/transactions/t_syn_1574/hide")
    assert synced.status_code == 200, synced.text
    assert synced.json() == {"hidden": 1}
    mortgage = await db_session.get(Account, "syn_loan_1574")
    assert mortgage is not None
    assert mortgage.balance == pytest.approx(-30.0)

    jar = await _create(client, "NL91LOAN0000015751", 0.0, "savings")
    debit = await _typed_row(client, jar["id"], 50.0, "expense")  # -50
    assert debit.status_code == 201, debit.text
    assert (await _typed_row(client, jar["id"], 100.0, "income")).status_code == 201  # 50
    kept = await client.post(f"/api/v1/transactions/{debit.json()['id']}/hide")
    assert kept.status_code == 200, kept.text
    assert await _balance(client, jar["id"]) == pytest.approx(100.0)


async def test_a_step_that_lowers_a_loan_is_never_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574 asks only of a step that raises the loan. A typed credit hidden or deleted, and a typed
    debit put back, lower it, so they go through even on a loan already in credit, from before the
    check."""
    day = date(2026, 5, 10)
    db_session.add(
        Account(id="old_loan_1574", iban="NL91LOAN0000015752", name="Old loan", balance=50.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="debt", created_at=datetime(2026, 1, 1, 12, 0))
    )
    await db_session.flush()
    db_session.add_all([
        Transaction(id=tid, account_id="old_loan_1574", booking_date=day, value_date=day,
                    amount=amount, currency="EUR", counterparty_name="Repayment",
                    is_internal_transfer=False, is_manual_override=False, duplicate_of_id=behind)
        for tid, amount, behind in (
            ("manual_1574credit01", 30.0, None),
            ("manual_1574credit02", 10.0, None),
            ("manual_1574debit03", -5.0, "manual_1574debit03"),  # hidden before
        )
    ])
    await db_session.commit()
    hidden = await client.post("/api/v1/transactions/manual_1574credit01/hide")
    assert hidden.status_code == 200, hidden.text
    assert hidden.json() == {"hidden": 1}
    deleted = await client.delete("/api/v1/transactions/manual_1574credit02")
    assert deleted.status_code == 204, deleted.text
    put_back = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["manual_1574debit03"]}
    )
    assert put_back.status_code == 200, put_back.text
    assert put_back.json() == {"restored": 1}
    loan = await db_session.get(Account, "old_loan_1574")
    assert loan is not None
    assert loan.balance == pytest.approx(5.0)


async def test_the_check_reads_each_move_the_way_the_step_makes_it(db_session: AsyncSession) -> None:
    """#1574, the check beside the step it mirrors (`reverse_manual_balance`), rule by rule, so the
    money modules' mutation run finds nothing in it alive: a move the pass booked on the day the
    loan's balance was stated counts and one from the day before does not; a move in another
    currency counts converted; a row imported onto the loan itself moved nothing; half a euro above
    zero is refused, and a row of nothing on a loan already in credit is no step at all."""
    stated = date(2026, 5, 10)
    loan = Account(
        id="loan_1574c", iban="NL91LOAN0000015756", name="Car loan", balance=-100.0,
        currency="EUR", is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="debt", balance_as_of=stated, created_at=datetime(2026, 1, 1, 12, 0),
    )
    db_session.add_all([loan, ExchangeRate(currency="USD", rate=0.8, source="ecb")])
    await db_session.flush()

    def row(
        tid: str, amount: float, *, day: date = stated, currency: str = "EUR",
        on: str = "chk_1574c", moved: str | None = "loan_1574c",
    ) -> Transaction:
        return Transaction(id=tid, account_id=on, booking_date=day, value_date=day, amount=amount,
                           currency=currency, moved_manual_account_id=moved)

    # A payout of 150 the pass booked against the loan: given back, it takes -100 to +50.
    assert await would_lift_a_loan_into_credit(db_session, row("t_on_the_day", 150.0), sign=-1)
    before = row("t_day_before", 150.0, day=date(2026, 5, 9))
    assert not await would_lift_a_loan_into_credit(db_session, before, sign=-1)
    # 120 dollars at 0.8 moved the loan by 96 euros: given back, -100 goes to -4.
    in_dollars = row("t_in_dollars", 120.0, currency="USD")
    assert not await would_lift_a_loan_into_credit(db_session, in_dollars, sign=-1)
    imported = row("imp_1574c", -150.0, on="loan_1574c", moved=None)
    assert not await would_lift_a_loan_into_credit(db_session, imported, sign=-1)

    loan.balance = 0.0
    half = row("manual_1574c_half", -0.5, on="loan_1574c", moved=None)
    assert await would_lift_a_loan_into_credit(db_session, half, sign=-1)
    loan.balance = 50.0
    nothing = row("manual_1574c_zero", 0.0, on="loan_1574c", moved=None)
    assert not await would_lift_a_loan_into_credit(db_session, nothing, sign=-1)
