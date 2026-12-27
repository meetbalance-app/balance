"""Converting to the curated engine must not cost the user anything they authored.

An install made before the curated merchant list keeps the Wikidata + built-in dumps
forever. The only tool that removed them was ``reset_categorisation``, which also deletes
every rule, wipes learned memory, and clears ``is_manual_override`` and ``is_locked_by_user``
on every transaction — so the choice was a mis-categorising engine or losing your own work.

``refresh_curated_categorisation`` is the half that only removes data nobody chose. These
tests are the contract for that promise, and they guard FOUR distinct kinds of user-authored
artefact, because each can be destroyed by a different mistake:

1. **rules** — a broadened ``DELETE FROM rules``;
2. **manual overrides** — re-categorisation walking over a hand-set category;
3. **locks** — the same, on a transaction the user explicitly pinned;
4. **user-learned merchant aliases** — and this one is the subtle trap.

``merchant_aliases.merchant_id`` is ``ON DELETE CASCADE`` and the app runs with
``PRAGMA foreign_keys = ON``, so deleting a built-in MERCHANT silently deletes any ``user``
alias hanging off it. ``reset_categorisation`` can delete merchants directly because it
discards user aliases anyway; here that same statement would quietly destroy exactly what
this pass promises to keep. The alias test below sets up that precise shape — a
hand-corrected alias attached to a built-in merchant — so the trap cannot be reintroduced by
a later "simplification" without a red test.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.curated_categorisation_refresh import (
    refresh_curated_categorisation,
    unaudited_alias_count,
)


async def _ensure_curated_categories(session: AsyncSession) -> None:
    """Give the test DB every category the curated list points at.

    ``merchants.category_id`` is a foreign key, and the shared fixture seeds only a handful
    of categories while the curated list spans seventeen. A real install has them all from
    the migrations, so this closes a test-environment gap rather than papering over a bug —
    without it the seed step fails on the FK before the pass can be judged at all.
    """
    from app.models.category import Category
    from app.services.merchant_seed import load_curated

    existing = set((await session.execute(select(Category.id))).scalars().all())
    for category_id in load_curated():
        if category_id not in existing:
            session.add(
                Category(
                    id=category_id,
                    name=category_id.removeprefix("cat_").replace("_", " ").title(),
                    color="#888888",
                    monthly_budget=0.0,
                    icon="tag",
                    is_system=False,
                )
            )
    await session.flush()


async def _seed_pre_curated_install(session: AsyncSession) -> dict[str, int]:
    """An install as it looked before the curated list: bulk dumps plus the user's own work."""
    await _ensure_curated_categories(session)
    session.add(
        Account(
            id="acc_pre",
            iban="NL94TEST0000000094",
            name="Pre-curated",
            balance=1000.0,
            currency="EUR",
            is_active=True,
        )
    )

    # The unaudited bulk imports the curated list replaces.
    wikidata = Merchant(clean_name="Bulk Import BV", category_id="cat_groceries", source="wikidata")
    builtin = Merchant(clean_name="Builtin Store", category_id="cat_groceries", source="builtin")
    # A merchant the user created themselves — must survive untouched.
    user_merchant = Merchant(clean_name="Buurtsuper", category_id="cat_groceries", source="user")
    session.add_all([wikidata, builtin, user_merchant])
    await session.flush()

    session.add_all(
        [
            MerchantAlias(
                merchant_id=wikidata.id,
                category_id="cat_groceries",
                search_string="bulkimportbv",
                alias_type="name",
                source="wikidata",
            ),
            MerchantAlias(
                merchant_id=builtin.id,
                category_id="cat_groceries",
                search_string="builtinstore",
                alias_type="name",
                source="builtin",
            ),
            # THE TRAP: a hand-corrected alias hanging off a BUILT-IN merchant. Deleting that
            # merchant row cascades this away.
            MerchantAlias(
                merchant_id=builtin.id,
                category_id="cat_transport",
                search_string="mijneigencorrectie",
                alias_type="name",
                source="user",
            ),
            MerchantAlias(
                merchant_id=user_merchant.id,
                category_id="cat_groceries",
                search_string="buurtsuper",
                alias_type="name",
                source="user",
            ),
        ]
    )

    session.add(
        Rule(
            pattern="ALBERT HEIJN",
            match_field="counterparty_name",
            category_id="cat_groceries",
            priority=10,
            is_active=True,
        )
    )

    booked = today_local() - timedelta(days=3)
    session.add_all(
        [
            Transaction(
                id="tx_override",
                account_id="acc_pre",
                booking_date=booked,
                amount=-25.0,
                currency="EUR",
                description="Bulk Import BV",
                category_id="cat_transport",
                is_manual_override=True,
            ),
            Transaction(
                id="tx_locked",
                account_id="acc_pre",
                booking_date=booked,
                amount=-15.0,
                currency="EUR",
                description="Builtin Store",
                category_id="cat_fixed_costs",
                is_locked_by_user=True,
            ),
            Transaction(
                id="tx_plain",
                account_id="acc_pre",
                booking_date=booked,
                amount=-40.0,
                currency="EUR",
                description="Builtin Store",
                category_id="cat_groceries",
            ),
        ]
    )
    await session.flush()
    return {"builtin_id": builtin.id, "user_merchant_id": user_merchant.id}


async def _user_aliases(session: AsyncSession) -> set[str]:
    rows = await session.execute(
        select(MerchantAlias.search_string).where(MerchantAlias.source == "user")
    )
    return set(rows.scalars().all())


@pytest.mark.asyncio
async def test_the_four_user_authored_things_survive(db_session: AsyncSession) -> None:
    """Rules, manual overrides, locks and user-learned aliases: all four unchanged."""
    await _seed_pre_curated_install(db_session)
    rules_before = (
        await db_session.execute(select(func.count()).select_from(Rule))
    ).scalar_one()
    aliases_before = await _user_aliases(db_session)
    assert aliases_before == {"mijneigencorrectie", "buurtsuper"}

    await refresh_curated_categorisation(db_session, log=lambda _m: None)
    await db_session.flush()

    # 1. Rules — resetcat does `DELETE FROM rules`; this must not.
    rules_after = (await db_session.execute(select(func.count()).select_from(Rule))).scalar_one()
    assert rules_after == rules_before, "a user-authored rule was deleted"

    # 2 + 3. The hand-set category and the locked one both stand.
    override = await db_session.get(Transaction, "tx_override")
    assert override is not None
    assert override.category_id == "cat_transport", "a manual override was re-categorised"
    assert override.is_manual_override is True, "the manual-override flag was cleared"

    locked = await db_session.get(Transaction, "tx_locked")
    assert locked is not None
    assert locked.category_id == "cat_fixed_costs", "a locked transaction was re-categorised"
    assert locked.is_locked_by_user is True, "the lock flag was cleared"

    # 4. The user's own aliases — including the one attached to a deleted built-in merchant,
    #    which an `ON DELETE CASCADE` would have taken silently.
    assert await _user_aliases(db_session) == aliases_before, (
        "a user-learned merchant alias was deleted — most likely by cascading from its "
        "merchant row instead of deleting aliases by their own source"
    )


@pytest.mark.asyncio
async def test_the_unaudited_dumps_are_actually_removed(db_session: AsyncSession) -> None:
    """The point of the pass: without this it preserves everything and achieves nothing."""
    await _seed_pre_curated_install(db_session)
    assert await unaudited_alias_count(db_session) == 2

    result = await refresh_curated_categorisation(db_session, log=lambda _m: None)
    await db_session.flush()

    assert await unaudited_alias_count(db_session) == 0
    assert result.aliases_removed == 2
    assert result.curated_added > 0, "the curated list was not seeded"


@pytest.mark.asyncio
async def test_a_merchant_still_carrying_a_user_alias_is_kept(db_session: AsyncSession) -> None:
    """The built-in merchant row survives precisely because a user alias still points at it.

    This is the mechanism that makes the guarantee above hold, asserted directly so a
    refactor cannot satisfy the alias test by some other means while reintroducing the
    cascade for the next alias someone adds.
    """
    ids = await _seed_pre_curated_install(db_session)

    await refresh_curated_categorisation(db_session, log=lambda _m: None)
    await db_session.flush()

    kept = await db_session.get(Merchant, ids["builtin_id"])
    assert kept is not None, (
        "the built-in merchant was deleted even though a user alias still referenced it — "
        "its aliases would have cascaded away"
    )
    assert await db_session.get(Merchant, ids["user_merchant_id"]) is not None

    # And the wikidata merchant, whose only alias was its own, IS gone.
    orphans = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM merchants WHERE source = 'wikidata'")
        )
    ).scalar_one()
    assert orphans == 0, "the unreferenced wikidata merchant should have been removed"


@pytest.mark.asyncio
async def test_running_twice_changes_nothing_the_second_time(db_session: AsyncSession) -> None:
    """The precondition is the ledger — its own success is what stops it running again."""
    await _seed_pre_curated_install(db_session)

    first = await refresh_curated_categorisation(db_session, log=lambda _m: None)
    await db_session.flush()
    assert first.aliases_removed or first.merchants_removed or first.curated_added

    second = await refresh_curated_categorisation(db_session, log=lambda _m: None)
    await db_session.flush()

    assert second.aliases_removed == 0
    assert second.merchants_removed == 0
    assert await unaudited_alias_count(db_session) == 0


@pytest.mark.asyncio
async def test_a_fresh_install_is_a_no_op(db_session: AsyncSession) -> None:
    """Nothing unaudited exists post-cutover, so the startup hook never does any work."""
    assert await unaudited_alias_count(db_session) == 0
