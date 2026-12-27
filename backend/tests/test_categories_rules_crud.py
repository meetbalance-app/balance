"""CRUD coverage for the categories and rules endpoints (item 8.3)."""
from __future__ import annotations

import re
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import rules as rules_endpoint
from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.rule import nested_repeat
from app.services import assistant_agent
from app.services.categorization import (
    RULE_FIELD_MAX_LEN,
    _rule_field_matches,
    compile_rules,
    recategorize_all,
)
from app.services.shipped_rules import SHIPPED_RULES


@pytest.mark.asyncio
async def test_category_crud_lifecycle(client: AsyncClient) -> None:
    create = await client.post(
        "/api/v1/categories",
        json={"id": "cat_test_crud", "name": "Test CRUD", "color": "#f59e0b"},
    )
    assert create.status_code == 201
    assert create.json()["is_system"] is False

    # Duplicate id → 409.
    dup = await client.post(
        "/api/v1/categories",
        json={"id": "cat_test_crud", "name": "Nogmaals"},
    )
    assert dup.status_code == 409

    patched = await client.patch(
        "/api/v1/categories/cat_test_crud", json={"name": "Hernoemd", "monthly_budget": 250.0}
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Hernoemd"
    assert patched.json()["monthly_budget"] == 250.0

    listed = await client.get("/api/v1/categories")
    ids = [c["id"] for c in listed.json()]
    assert "cat_test_crud" in ids


@pytest.mark.asyncio
async def test_category_patch_404(client: AsyncClient) -> None:
    resp = await client.patch("/api/v1/categories/cat_bestaat_niet", json={"name": "x"})
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_category_invalid_color_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/categories",
        json={"id": "cat_badcolor", "name": "Bad", "color": "oranje"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_a_budget_is_refused_under_a_parent_that_already_carries_one(
    client: AsyncClient,
) -> None:
    """ONE BUDGET PER BRANCH. `cat_fixed_costs` carries 1900, and the dashboard rolls a child's
    spending into that ceiling -- so a child claiming as well is the same euro read twice."""
    resp = await client.post(
        "/api/v1/categories",
        json={
            "id": "cat_child_budget_blocked",
            "name": "Child budget blocked",
            "parent_id": "cat_fixed_costs",
            "monthly_budget": 50.0,
        },
    )
    assert resp.status_code == 422
    assert "already carries the budget" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_a_budget_under_an_UNBUDGETED_parent_is_the_whole_point(client: AsyncClient) -> None:
    """The designer's Budgets screen is built on a GROUP: a parent that carries no money of its
    own, holding envelopes that carry theirs. The old rule refused this outright while
    `_without_budgeted_descendants` had said all along that it was fine."""
    group = await client.post(
        "/api/v1/categories",
        json={"id": "cat_group_daily", "name": "Daily", "monthly_budget": 0.0},
    )
    assert group.status_code == 201

    envelope = await client.post(
        "/api/v1/categories",
        json={
            "id": "cat_in_a_group",
            "name": "Groceries in a group",
            "parent_id": "cat_group_daily",
            "monthly_budget": 480.0,
            "target_amount": 500.0,
            "target_type": "refill",
        },
    )
    assert envelope.status_code == 201, envelope.text
    assert envelope.json()["monthly_budget"] == 480.0
    assert envelope.json()["target_amount"] == 500.0


@pytest.mark.asyncio
async def test_a_group_may_not_take_a_budget_over_an_envelope_that_has_one(
    client: AsyncClient,
) -> None:
    """THE OTHER DIRECTION, which the old one-way rule never checked: the collision can arrive from
    above just as easily, by giving the group a budget after its envelopes have theirs."""
    await client.post("/api/v1/categories", json={"id": "cat_grp2", "name": "Grp2", "monthly_budget": 0.0})
    await client.post(
        "/api/v1/categories",
        json={"id": "cat_grp2_child", "name": "Child", "parent_id": "cat_grp2", "monthly_budget": 90.0},
    )

    resp = await client.patch("/api/v1/categories/cat_grp2", json={"monthly_budget": 300.0})

    assert resp.status_code == 422, resp.text
    assert "already carries the budget" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_moving_an_envelope_into_a_group_keeps_its_money(client: AsyncClient) -> None:
    """IT USED TO BE EMPTIED SILENTLY. Reparenting set `monthly_budget` to 0 on the reasoning that
    only a parent may carry one -- and that silent clear is exactly what ruled `monthly_budget` out
    as the target column (#408). A move is now an ordinary move."""
    created = await client.post(
        "/api/v1/categories",
        json={"id": "cat_moved_into_group", "name": "Moved into a group", "monthly_budget": 120.0},
    )
    assert created.status_code == 201
    await client.post("/api/v1/categories", json={"id": "cat_empty_group", "name": "Empty group", "monthly_budget": 0.0})

    moved = await client.patch(
        "/api/v1/categories/cat_moved_into_group", json={"parent_id": "cat_empty_group"}
    )

    assert moved.status_code == 200, moved.text
    assert moved.json()["parent_id"] == "cat_empty_group"
    assert moved.json()["monthly_budget"] == 120.0, "the move must not take the money with it"


@pytest.mark.asyncio
async def test_a_move_into_a_group_that_already_carries_money_is_refused_outright(
    client: AsyncClient,
) -> None:
    """REFUSED RATHER THAN SILENTLY EMPTIED. The reader asked for the envelope to sit there; the
    honest answer is that the group is already claiming, not a move that quietly costs them their
    budget."""
    await client.post(
        "/api/v1/categories",
        json={"id": "cat_keeps_its_budget", "name": "Keeps its budget", "monthly_budget": 120.0},
    )

    resp = await client.patch(
        "/api/v1/categories/cat_keeps_its_budget", json={"parent_id": "cat_fixed_costs"}
    )

    assert resp.status_code == 422, resp.text
    assert "already carries the budget" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_rule_crud_lifecycle(client: AsyncClient) -> None:
    create = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"albert\s+heijn",
            "match_field": "description",
            "category_id": "cat_groceries",
            "priority": 10,
        },
    )
    assert create.status_code == 201
    # The write response wraps the rule alongside what applying it moved (`matched`,
    # `recategorized`) — a rule write is no longer inert on the history already in the ledger.
    rule_id = create.json()["rule"]["id"]

    patched = await client.patch(
        f"/api/v1/rules/{rule_id}", json={"priority": 99, "is_active": False}
    )
    assert patched.status_code == 200
    assert patched.json()["rule"]["priority"] == 99
    assert patched.json()["rule"]["is_active"] is False

    deleted = await client.delete(f"/api/v1/rules/{rule_id}")
    assert deleted.status_code == 200

    # Second delete → 404.
    again = await client.delete(f"/api/v1/rules/{rule_id}")
    assert again.status_code == 404


@pytest.mark.asyncio
async def test_an_amount_bound_can_be_cleared_again(client: AsyncClient) -> None:
    """A PATCH that sends `null` TAKES THE BOUND AWAY, and one that omits the field leaves it.

    It used to do neither: the handler dumped the body with `exclude_none`, which throws away an
    explicit `null` before it reaches the row. The edit form sends all six fields on every save
    and an empty amount box as `null`, so clearing a bound was a no-op that answered 200 and went
    on filtering. Both halves are asserted here, because the fix has to keep the half that worked:
    the inline on/off switch sends `is_active` alone and must not disturb anything else.
    """
    create = await client.post(
        "/api/v1/rules",
        json={
            "pattern": "lunch",
            "match_field": "description",
            "category_id": "cat_groceries",
            "priority": 10,
            "amount_min": 9.0,
            "amount_max": 12.0,
        },
    )
    assert create.status_code == 201
    rule_id = create.json()["rule"]["id"]
    assert create.json()["rule"]["amount_min"] == 9.0

    # A body that does not mention the bounds leaves them alone.
    switched = await client.patch(f"/api/v1/rules/{rule_id}", json={"is_active": False})
    assert switched.status_code == 200
    assert switched.json()["rule"]["is_active"] is False
    assert switched.json()["rule"]["amount_min"] == 9.0
    assert switched.json()["rule"]["amount_max"] == 12.0

    # A body that sends `null` clears them.
    cleared = await client.patch(
        f"/api/v1/rules/{rule_id}", json={"amount_min": None, "amount_max": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["rule"]["amount_min"] is None
    assert cleared.json()["rule"]["amount_max"] is None
    # And the row on the next read agrees — the response is not a nicer copy of a stale row.
    listed = await client.get("/api/v1/rules")
    mine = next(r for r in listed.json() if r["id"] == rule_id)
    assert mine["amount_min"] is None
    assert mine["amount_max"] is None


@pytest.mark.asyncio
async def test_rule_patch_404(client: AsyncClient) -> None:
    resp = await client.patch("/api/v1/rules/999999", json={"priority": 1})
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_a_rule_cannot_be_created_for_internal(client: AsyncClient) -> None:
    """#1956: `cat_internal` is the transfer matcher's conclusion, not a destination (#357). A rule
    aimed there filed every row it matched under Internal with the transfer flag off, so the rows
    read as transfers and still counted. Refused on create and on edit, as a row's PATCH refuses it."""
    refused = await client.post(
        "/api/v1/rules",
        json={"pattern": "spaarrekening", "match_field": "description", "category_id": "cat_internal"},
    )
    assert refused.status_code == 422, refused.text
    assert "conclusion" in refused.json()["detail"]
    assert not [r for r in (await client.get("/api/v1/rules")).json() if r["pattern"] == "spaarrekening"]


@pytest.mark.asyncio
async def test_a_rule_cannot_be_moved_to_internal(client: AsyncClient) -> None:
    """#1956: the edit half of the refusal above."""
    create = await client.post(
        "/api/v1/rules",
        json={"pattern": "spaarrekening", "match_field": "description", "category_id": "cat_groceries"},
    )
    assert create.status_code == 201, create.text
    rule_id = create.json()["rule"]["id"]
    edited = await client.patch(f"/api/v1/rules/{rule_id}", json={"category_id": "cat_internal"})
    assert edited.status_code == 422, edited.text
    assert "conclusion" in edited.json()["detail"]
    mine = next(r for r in (await client.get("/api/v1/rules")).json() if r["id"] == rule_id)
    assert mine["category_id"] == "cat_groceries", "a refused edit changes nothing"
# A REPEAT INSIDE A REPEAT (#1970). On a description of word characters that does not end the way
# the pattern wants, `re` tries every way to split the run between the two repeats: twice the time
# per character. Twenty-four characters hold the old engine for about a second; fifty, for days.
_NESTED = r"^(\w+\s?)+$"


@pytest.mark.asyncio
async def test_a_pattern_that_repeats_a_repeat_is_refused_on_save(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/rules",
        json={"pattern": _NESTED, "match_field": "description", "category_id": "cat_groceries"},
    )
    assert created.status_code == 422, created.text
    assert created.json()["detail"]["code"] == "rules.nested_repeat"

    kept = await client.post(
        "/api/v1/rules",
        json={"pattern": r"^[\w\s]+$", "match_field": "description", "category_id": "cat_groceries"},
    )
    assert kept.status_code == 201, "the same rule written without the inner repeat is saved"
    patched = await client.patch(f"/api/v1/rules/{kept.json()['rule']['id']}", json={"pattern": _NESTED})
    assert patched.status_code == 422, patched.text
    assert patched.json()["detail"]["code"] == "rules.nested_repeat"

    # The preview refuses it as well, with the same code, so the form can say why.
    tested = await client.post("/api/v1/rules/test", json={"pattern": _NESTED})
    assert tested.status_code == 422, tested.text
    assert tested.json()["detail"]["code"] == "rules.nested_repeat"


@pytest.mark.asyncio
async def test_a_stored_pattern_that_repeats_a_repeat_is_never_compiled_by_the_engine(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rule saved before the refusal is skipped by the engine and the suggestion, marked on the
    Rules page, and never handed to the scan behind an edit or a delete.

    What would hold the loop is the pattern run against a description, and a pattern is run only
    once `re` has compiled it: `re.compile`, `re.search` and the rest all compile through
    `re._compile`, so that is asked what it was given while the engine and the suggestion run. The
    scan behind an edit or a delete runs in a thread, so it is asked what it was given too.
    """
    db_session.add(
        Account(
            id="acc1970", iban="NL00TEST0000001970", name="Kas", balance=0.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True,
        )
    )
    db_session.add(
        Transaction(
            id="tx1970", account_id="acc1970", booking_date=date(2026, 5, 4), amount=-12.5,
            currency="EUR", description="A" * 24 + "!", is_manual_override=False,
            is_locked_by_user=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()
    # Once without the rule, so whatever the engine loads on its first run is loaded.
    await recategorize_all(db_session, transaction_ids={"tx1970"}, refresh_subscriptions=False)
    suggest = {"description": "A" * 24 + "!"}
    assert (await client.get("/api/v1/categories/suggest", params=suggest)).status_code == 200
    stored = Rule(pattern=_NESTED, match_field="description", category_id="cat_groceries", priority=100)
    db_session.add_all([stored, Rule(pattern="lunch", match_field="description", category_id="cat_dining")])
    await db_session.commit()

    compile_ = vars(re)["_compile"]
    compiled: list[object] = []

    def noted(pattern: object, flags: object, *rest: object) -> object:
        compiled.append(pattern)
        return compile_(pattern, flags, *rest)

    monkeypatch.setattr(re, "_compile", noted)
    await recategorize_all(db_session, transaction_ids={"tx1970"}, refresh_subscriptions=False)
    assert (await client.get("/api/v1/categories/suggest", params=suggest)).status_code == 200
    monkeypatch.setattr(re, "_compile", compile_)

    assert "lunch" in compiled, "the rule beside it was compiled, so the engine's patterns pass here"
    assert _NESTED not in compiled, "the engine or the suggestion compiled the stored pattern"
    await db_session.refresh(stored)  # the run expired it
    assert compile_rules([stored]) == [], "the engine skips the stored rule"
    listed = await client.get("/api/v1/rules")
    mine = next(r for r in listed.json() if r["id"] == stored.id)
    assert mine["pattern_skipped"] is True, "the Rules page can mark it"
    assert not any(r["pattern_skipped"] for r in listed.json() if r["id"] != stored.id)

    scanned: list[str] = []

    def scan(pattern: re.Pattern[str], *_: object) -> set[str]:
        scanned.append(pattern.pattern)
        return set()

    monkeypatch.setattr(rules_endpoint, "_ids_matching", scan)
    switched = await client.patch(f"/api/v1/rules/{stored.id}", json={"priority": 5})
    assert switched.status_code == 200, switched.text
    assert switched.json()["rule"]["pattern_skipped"] is True
    assert (await client.delete(f"/api/v1/rules/{stored.id}")).status_code == 200
    assert _NESTED not in scanned


@pytest.mark.asyncio
async def test_the_copilot_writes_no_rule_that_repeats_a_repeat(db_session: AsyncSession) -> None:
    ok, _said = await assistant_agent.execute_action(
        db_session, "create_rule", {"pattern": _NESTED, "category": "Boodschappen"}
    )
    assert ok is False
    assert (await db_session.execute(select(Rule))).scalars().all() == []


def test_the_engine_reads_a_field_as_far_as_the_preview_does() -> None:
    """Both stop at the same length, so a slow pattern's time has a bound and the preview's count is
    the engine's: a word past the bound is found by neither."""
    word = re.compile("netflix", re.IGNORECASE)
    assert _rule_field_matches(word, "description", "a" * (RULE_FIELD_MAX_LEN - 7) + "netflix")
    assert not _rule_field_matches(word, "description", "a" * RULE_FIELD_MAX_LEN + "netflix")
    assert rules_endpoint._RULE_TEST_MAX_FIELD_LEN == RULE_FIELD_MAX_LEN


@pytest.mark.parametrize(
    ("pattern", "refused"),
    [
        (_NESTED, True),
        (r"(a+)+", True),
        (r"(a*)*b", True),
        (r"(x+x+)+y", True),
        (r"(?i)(.*,){2,}", True),
        (r"(\w+\s?){1,5}", True),
        (r"^(\d?\d?)+$", True),
        (r"(\s?\w\s?)+!", True),
        (r"^(a|a?)+$", True),
        (r"^[\w\s]+$", False),
        (r"albert\s*heijn|jumbo|lidl", False),
        (r"(\d{2})+", False),
        (r"(ab?)+", False),
        (r"(?:netflix|spotify)+", False),
        (r"NL\d{2}RABO\d{10}", False),
        *((p, False) for s in SHIPPED_RULES for p in s.patterns),
    ],
)
def test_only_a_repeat_of_a_part_that_itself_varies_in_length_is_refused(pattern: str, refused: bool) -> None:
    """A fixed count inside a repeat (`\\d{2}`) or one optional part (`b?`) splits a run one way
    only, so it is no reason to refuse; two parts of varying length (`\\d?\\d?`, `a|a?`) share a run
    in every way, as a repeat inside does. Every pattern Balance ships passes."""
    assert nested_repeat(pattern) is refused
