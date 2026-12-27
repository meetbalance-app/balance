"""Auto-assign funds an archived or missing head's group where the board draws it: last (#2151, item 5).

The board places its groups by the categories it reads (`useCategories()`), which leave the archived
ones out, so a group under an archived head, or under a head no category row holds, follows every
group under a live head, by its stored name. Auto-assign sorted the heads by `sort_order` and name
whether archived or not, so with the pot short it funded an archived head's group the board draws
near the bottom before the live groups above it. Every envelope asks for the same amount and the
pot has room for one, so who is funded is the order and nothing else.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from tests.test_auto_assign_fills_in_the_board_order import (
    _WANT,
    _assigned,
    _envelope,
    _pot,
    _to_target,
)

pytestmark = pytest.mark.asyncio


def _head(db: AsyncSession, cid: str, name: str, sort_order: int | None, *, archived: bool = False) -> None:
    db.add(Category(id=cid, name=name, monthly_budget=0.0, sort_order=sort_order, is_archived=archived))


async def test_an_archived_head_placed_first_is_funded_after_a_live_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The archived head holds place 0 and the live one place 1: the board draws the live group
    first, so its row is funded."""
    await _pot(db_session, _WANT)
    _head(db_session, "cat_2151_old", "Aa old household", 0, archived=True)
    _head(db_session, "cat_2151_leisure", "Leisure", 1)
    _envelope(db_session, "cat_2151_rent", "Aa rent", "cat_2151_old")
    _envelope(db_session, "cat_2151_cinema", "Zz cinema", "cat_2151_leisure")
    await db_session.commit()

    await _to_target(client)

    # Before: {"Aa rent"}, the archived head's group, sorted first by its place.
    assert set(await _assigned(client)) == {"Zz cinema"}


async def test_an_archived_head_without_a_place_follows_a_live_one_without_a_place(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Neither head is placed, and the archived one comes first by name: the board still draws it
    after the live one."""
    await _pot(db_session, _WANT)
    _head(db_session, "cat_2151_old", "Aa old household", None, archived=True)
    _head(db_session, "cat_2151_leisure", "Leisure", None)
    _envelope(db_session, "cat_2151_rent", "Aa rent", "cat_2151_old")
    _envelope(db_session, "cat_2151_cinema", "Zz cinema", "cat_2151_leisure")
    await db_session.commit()

    await _to_target(client)

    assert set(await _assigned(client)) == {"Zz cinema"}


async def test_a_head_no_category_holds_follows_a_live_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row whose head is gone is drawn after every live group, by the id it stores, which sorts
    before the live head's name here."""
    await _pot(db_session, _WANT)
    _head(db_session, "cat_2151_leisure", "leisure", None)
    _envelope(db_session, "cat_2151_rent", "Aa rent", "cat_2151_gone")
    _envelope(db_session, "cat_2151_cinema", "Zz cinema", "cat_2151_leisure")
    await db_session.commit()

    await _to_target(client)

    assert set(await _assigned(client)) == {"Zz cinema"}


async def test_two_archived_heads_follow_their_names(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Among the heads the board does not place, the stored name decides, not the place: room for
    two, the live group and the archived "Bb" group, never "Zz" placed first."""
    await _pot(db_session, 2 * _WANT)
    _head(db_session, "cat_2151_zz", "Zz old", 0, archived=True)
    _head(db_session, "cat_2151_bb", "Bb old", 9, archived=True)
    _head(db_session, "cat_2151_leisure", "Leisure", 5)
    _envelope(db_session, "cat_2151_a", "Under zz", "cat_2151_zz")
    _envelope(db_session, "cat_2151_b", "Under bb", "cat_2151_bb")
    _envelope(db_session, "cat_2151_cinema", "Cinema", "cat_2151_leisure")
    await db_session.commit()

    await _to_target(client)

    assert set(await _assigned(client)) == {"Cinema", "Under bb"}
