"""Tests for the rules test/preview endpoint (F4)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def _seed(db_session: AsyncSession) -> None:
    from app.core.timezone import today_local

    # Last month, not fixed dates: the preview's bars are the twelve months ending with today's,
    # and a refused payment can only be shown missing from a bar it would otherwise have filled.
    last_month = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
    db_session.add(
        Account(
            id="acc_rule_test",
            iban="NL01TEST0000000001",
            name="Test",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id="rt_1",
                account_id="acc_rule_test",
                booking_date=last_month,
                amount=-23.45,
                currency="EUR",
                counterparty_name="Albert Heijn 1234",
                description="AH BETAALAUTOMAAT",
            ),
            Transaction(
                id="rt_2",
                account_id="acc_rule_test",
                booking_date=last_month.replace(day=2),
                amount=-9.99,
                currency="EUR",
                counterparty_name="Albert Heijn Online",
                description="Boodschappen",
            ),
            Transaction(
                id="rt_3",
                account_id="acc_rule_test",
                booking_date=last_month.replace(day=3),
                amount=-50.0,
                currency="EUR",
                counterparty_name="Shell",
                description="Tanken",
            ),
        ]
    )
    await db_session.flush()


@pytest.mark.asyncio
async def test_rule_test_counts_and_samples(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": r"albert\s*heijn", "match_field": "counterparty_name", "limit": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 2
    assert body["total_scanned"] == 3
    assert len(body["samples"]) == 2
    names = {s["counterparty_name"] for s in body["samples"]}
    assert names == {"Albert Heijn 1234", "Albert Heijn Online"}


@pytest.mark.asyncio
async def test_the_proof_applies_the_amount_range_the_engine_applies(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The count belongs to the rule about to be SAVED, range and all.

    The request could not carry the range at all, so the proof counted the pattern alone while the
    engine refuses anything outside the bounds (`categorization.py`, immediately after the field
    match). A rule drawn for a 9-to-12 lunch reported every lunch there has ever been — and the
    reader had no way to find out, because the proof is the only thing on that screen that claims
    to predict the engine.

    THE SIGN IS THE OTHER HALF OF THE SAME FACT. Amounts are stored signed and money out is
    negative, so the range for a 23.45 expense is −24 to −23 and not 23 to 24. Both directions are
    asserted here, because that is the mistake the screen's own hint is now about.
    """
    await _seed(db_session)
    both = {"pattern": r"albert\s*heijn", "match_field": "counterparty_name", "limit": 5}

    # Without a range: both Albert Heijn rows, −23.45 and −9.99.
    resp = await client.post("/api/v1/rules/test", json=both)
    assert resp.json()["match_count"] == 2

    # A range that holds only the larger expense.
    resp = await client.post("/api/v1/rules/test", json={**both, "amount_max": -20.0})
    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 1
    assert [s["counterparty_name"] for s in body["samples"]] == ["Albert Heijn 1234"]
    # The rows outside the range were scanned; they simply are not matches.
    assert body["total_scanned"] == 3

    # A range that holds only the smaller one, from the other side.
    resp = await client.post("/api/v1/rules/test", json={**both, "amount_min": -15.0})
    assert resp.json()["match_count"] == 1
    assert [s["counterparty_name"] for s in resp.json()["samples"]] == ["Albert Heijn Online"]

    # Both bounds together, holding neither.
    resp = await client.post(
        "/api/v1/rules/test", json={**both, "amount_min": -5.0, "amount_max": 0.0}
    )
    assert resp.json()["match_count"] == 0

    # AND THE UNSIGNED VERSION OF THE SAME RANGE MATCHES NOTHING — the trap the hint names.
    resp = await client.post(
        "/api/v1/rules/test", json={**both, "amount_min": 9.0, "amount_max": 24.0}
    )
    assert resp.json()["match_count"] == 0


@pytest.mark.asyncio
async def test_rule_test_respects_limit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": ".", "match_field": "description", "limit": 1},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 3
    assert len(body["samples"]) == 1


@pytest.mark.asyncio
async def test_rule_test_invalid_regex_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "(", "match_field": "description"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_rule_test_no_matches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "zzz_nooit", "match_field": "description"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 0
    assert body["samples"] == []


@pytest.mark.asyncio
async def test_rule_test_times_out_on_slow_pattern(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pattern too slow to evaluate returns 422 instead of pinning the event loop (#49 / #10).

    The scan is patched to a GIL-releasing sleep so the wall-clock timeout fires deterministically
    without depending on a specific machine's regex-backtracking speed.
    """
    import time

    from app.api.v1.endpoints import rules as rules_endpoints

    def _slow_scan(pattern, rows, limit, match_field, month_index, *bounds):  # noqa: ANN001, ANN002, ANN202 - test stub
        time.sleep(1.0)  # releases the GIL, so wait_for(timeout) can fire
        return 0, [], [], [0] * 12, 0, None, 0

    monkeypatch.setattr(rules_endpoints, "_scan_rule_matches", _slow_scan)
    monkeypatch.setattr(rules_endpoints, "_RULE_TEST_TIMEOUT_SECONDS", 0.05)

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "x", "match_field": "description", "limit": 5},
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    # A code, because an invalid pattern is a 422 as well and the screen says something else then.
    assert detail["code"] == "rules.test_timed_out"
    assert "backtracking" in detail["message"].lower()


@pytest.mark.asyncio
async def test_the_preview_reads_every_transaction_not_the_newest_ten_thousand(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count covers the whole table, as the save does (#1391).

    The preview stopped at the 10,000 newest rows while saving the rule re-files the whole table,
    so an owner with more than 20,000 transactions read "160 of 10,000" for a rule that reaches
    far more. Here the only matches are the 50 OLDEST of 10,050 rows — exactly the ones a
    newest-first cap drops — and the number after "of" is every transaction.
    """
    from app.api.v1.endpoints import rules as rules_endpoints

    # The test proves the count, not the time budget: under coverage tracing on a busy runner the
    # real two-second limit could turn it into a timeout that says nothing about this bug.
    monkeypatch.setattr(rules_endpoints, "_RULE_TEST_TIMEOUT_SECONDS", 60.0)
    db_session.add(
        Account(
            id="acc_rule_all",
            iban="NL01TEST0000000010",
            name="Whole table",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    await db_session.flush()
    first = date(1996, 1, 1)
    # A Core insert, because ten thousand ORM objects would make this the slowest test in the file.
    await db_session.execute(
        insert(Transaction),
        [
            {
                "id": f"all_{i}",
                "account_id": "acc_rule_all",
                "booking_date": first + timedelta(days=i),
                "amount": -10.0,
                "currency": "EUR",
                "counterparty_name": "Old Bakery" if i < 50 else f"Shop {i}",
                "description": "Card payment",
            }
            for i in range(10_050)
        ],
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "old bakery", "match_field": "counterparty_name", "limit": 1},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 50
    assert body["total_scanned"] == 10_050
    assert body["oldest_match"] == first.isoformat()


@pytest.mark.asyncio
async def test_a_reimported_copy_counts_in_neither_number(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row hidden as a re-imported duplicate is not a transaction of its own (#1391).

    The number after "of" is the count of transactions, so the copy is in neither the matches
    nor the total — even when it matches the pattern exactly as its original does.
    """
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="rt_dup",
            account_id="acc_rule_test",
            booking_date=date(2026, 5, 1),
            amount=-23.45,
            currency="EUR",
            counterparty_name="Albert Heijn 1234",
            description="Card payment",
            duplicate_of_id="rt_1",
        )
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": r"albert\s*heijn", "match_field": "counterparty_name", "limit": 5},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["match_count"] == 2
    assert body["total_scanned"] == 3
    assert "rt_dup" not in {s["id"] for s in body["samples"]}


@pytest.mark.asyncio
async def test_the_tester_reads_the_description_the_way_the_engine_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The tester and the engine have to agree, and the agreement is the whole point of the tester.

    Both read `getattr(tx, field)`, which is why the tester faithfully reproduced a miss it could
    not explain. Now that the engine gives a description rule a second reading — the bank's wrapped
    lines glued back the way the screen glues them — the tester has to give it the same one, or the
    button that exists to predict the engine would start contradicting it.
    """
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="rt_wrapped",
            account_id="acc_rule_test",
            booking_date=date(2026, 5, 9),
            amount=-13.99,
            currency="EUR",
            counterparty_name="NETFLIX INTERNATIONAL B.V.",
            description=(
                "SEPA Incasso algemeen doorlopend | "  # allow-dutch: bank remittance label
                "Omschrijving: Netflix Monthly Su | bscription"  # allow-dutch: bank remittance label
            ),
        )
    )
    await db_session.flush()

    res = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "Netflix Monthly Subscription", "match_field": "description", "limit": 5},
    )

    assert res.status_code == 200
    body = res.json()
    assert body["match_count"] == 1
    assert [s["id"] for s in body["samples"]] == ["rt_wrapped"]


@pytest.mark.asyncio
async def test_zero_matches_shows_what_the_engine_actually_reads(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A miss is where the reader most needs to see the field, and where it said the least.

    The form printed "0 of 12828" and stopped. Every sample carries the matched value, and samples
    only exist for hits — so precisely when the pattern found nothing, the one screen that could
    have shown the difference between what is on the screen and what is in the column went silent.
    """
    await _seed(db_session)

    res = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "nothing here matches this", "match_field": "description", "limit": 5},
    )

    assert res.status_code == 200
    body = res.json()
    assert body["match_count"] == 0
    assert body["unmatched_samples"], "a miss has to show what was searched"
    assert any("BETAALAUTOMAAT" in value for value in body["unmatched_samples"])


@pytest.mark.asyncio
async def test_a_hit_offers_no_unmatched_samples(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other branch: when the pattern works, the examples are the matches, not the misses."""
    await _seed(db_session)

    res = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "BETAALAUTOMAAT", "match_field": "description", "limit": 5},
    )

    assert res.status_code == 200
    body = res.json()
    assert body["match_count"] >= 1
    assert body["unmatched_samples"] == []


# ── #852: the field named for the fragment handed back the haystack ─────────────────────────────

_LONG_DESCRIPTION = (
    "SEPA INCASSO ALGEMEEN DOORLOPEND | IBAN: NL02ABNA0123456789 | BIC: ABNANL2A "
    "| NAAM: NETFLIX INTERNATIONAL B.V. | MACHTIGING: MANDAAT 5512 | "
    "OMSCHRIJVING: ABONNEMENT MEI 2026 | KENMERK: 20260501-0001-XYZ"
)


@pytest.mark.asyncio
async def test_matched_value_is_the_fragment_and_not_the_whole_field(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`matched_value` documents itself as "the substring of the tested field that matched" and was
    filled with the field, up to 2000 characters of it.

    On a `|`-joined bank remittance carrying labels, an IBAN, a mandate id and a purpose, the
    fragment the pattern actually caught is what tells the reader whether their rule matched the
    thing they meant or something incidental beside it — the whole question the Test button exists
    to answer.
    """
    db_session.add(
        Account(
            id="acc_matched_value",
            iban="NL01TEST0000000077",
            name="Test",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add(
        Transaction(
            id="mv_1",
            account_id="acc_matched_value",
            booking_date=date(2026, 5, 1),
            amount=-12.99,
            currency="EUR",
            counterparty_name="Netflix",
            description=_LONG_DESCRIPTION,
        )
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "MANDAAT 5512", "match_field": "description", "limit": 5},
    )

    assert resp.status_code == 200
    samples = [s for s in resp.json()["samples"] if s["id"] == "mv_1"]
    assert samples, "the pattern matches this row"
    matched = samples[0]["matched_value"]
    assert "MANDAAT 5512" in matched, "it must still contain what matched"
    assert len(matched) < len(_LONG_DESCRIPTION), (
        f"matched_value is the haystack, not the needle: {len(matched)} of "
        f"{len(_LONG_DESCRIPTION)} characters"
    )


@pytest.mark.asyncio
async def test_rule_test_reports_months_origin_and_oldest(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The three figures the uitwerking draws: the twelve bars, what stays put, and how far back.

    The window is anchored to the server's local today, so the rows are seeded relative to it
    rather than on fixed dates — a fixture pinned to a calendar month would pass for a month and
    then start failing on its own.
    """
    from app.core.timezone import today_local

    today = today_local()
    this_month = today.replace(day=1)
    long_ago = date(today.year - 3, today.month, 1)

    db_session.add(
        Account(
            id="acc_rule_months",
            iban="NL01TEST0000000009",
            name="Months",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id="rm_1",
                account_id="acc_rule_months",
                booking_date=this_month,
                amount=-10.0,
                currency="EUR",
                counterparty_name="Vattenfall",
                description="Energie",
            ),
            Transaction(
                id="rm_2",
                account_id="acc_rule_months",
                booking_date=this_month,
                amount=-11.0,
                currency="EUR",
                counterparty_name="Vattenfall",
                description="Energie",
                is_manual_override=True,
            ),
            # Outside the twelve-month window: counted in the total, absent from the bars.
            Transaction(
                id="rm_3",
                account_id="acc_rule_months",
                booking_date=long_ago,
                amount=-12.0,
                currency="EUR",
                counterparty_name="Vattenfall",
                description="Energie",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "vattenfall", "match_field": "counterparty_name", "limit": 5},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["match_count"] == 3
    assert len(data["months"]) == 12
    assert data["months"][-1] == 2, "both rows in the current month land in the last bar"
    assert sum(data["months"]) == 2, "the row from three years back is outside the window"
    start = date.fromisoformat(data["months_start"])
    assert start.day == 1
    assert (today.year * 12 + today.month) - (start.year * 12 + start.month) == 11, (
        "twelve months ending with this one means the oldest is eleven back, not twelve"
    )
    assert data["already_categorized"] == 1
    assert data["oldest_match"] == long_ago.isoformat()


@pytest.mark.asyncio
async def test_rule_test_months_are_empty_without_a_match(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A pattern that finds nothing reports twelve zeros and no oldest date — not an absent list,
    which the histogram would have to guess at."""
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/rules/test",
        json={"pattern": "zzzz-nothing", "match_field": "description", "limit": 5},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["months"] == [0] * 12
    assert data["already_categorized"] == 0
    assert data["oldest_match"] is None


@pytest.mark.asyncio
async def test_the_proof_applies_the_direction_rule_the_engine_applies(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A rule aimed at an income category never files a payment out — and the preview says so (#1018).

    The engine refuses that combination at every stage, the reader's rule included, so a preview
    that counted every row the pattern hit reported matches the rule was never going to make.
    With the category the rule assigns, those rows leave the count and are reported apart; without
    it, or with a spending category, nothing changes — a refund under Boodschappen is allowed.
    """
    from app.core.timezone import today_local

    await _seed(db_session)
    db_session.add(
        Transaction(
            id="rt_4",
            account_id="acc_rule_test",
            # This month, and the seeded payments last month: every row is inside the twelve bars,
            # so the sum of 1 below holds only if the two refused payments stay out of them.
            booking_date=today_local().replace(day=1),
            amount=15.0,
            currency="EUR",
            counterparty_name="Albert Heijn retour",
            description="Retour",
        )
    )
    await db_session.flush()

    # No category: pattern and range only, as before.
    plain = await client.post(
        "/api/v1/rules/test",
        json={"pattern": r"albert\s*heijn", "match_field": "counterparty_name", "limit": 5},
    )
    assert plain.status_code == 200
    assert plain.json()["match_count"] == 3
    assert plain.json()["refused_by_direction"] == 0

    # An income category: the two payments out are refused and counted apart; the refund stays.
    income = await client.post(
        "/api/v1/rules/test",
        json={
            "pattern": r"albert\s*heijn",
            "match_field": "counterparty_name",
            "limit": 5,
            "category_id": "cat_salary",
        },
    )
    assert income.status_code == 200
    body = income.json()
    assert body["match_count"] == 1
    assert body["refused_by_direction"] == 2
    assert [s["counterparty_name"] for s in body["samples"]] == ["Albert Heijn retour"]
    assert sum(body["months"]) == 1, "a refused row is not a match in any month either"

    # A spending category: the refund is not a contradiction, so nothing is refused.
    spend = await client.post(
        "/api/v1/rules/test",
        json={
            "pattern": r"albert\s*heijn",
            "match_field": "counterparty_name",
            "limit": 5,
            "category_id": "cat_groceries",
        },
    )
    assert spend.status_code == 200
    assert spend.json()["match_count"] == 3
    assert spend.json()["refused_by_direction"] == 0
