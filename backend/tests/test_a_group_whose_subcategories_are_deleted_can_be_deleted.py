"""TXN-12 (#2825): a group whose subcategories were all deleted (archived) can be deleted too.

`DELETE /categories/{id}` archives; it refused a group while ANY row named it as parent, archived
ones included, so a reader who deleted each subcategory and then the group was told to move or
delete subcategories they had already deleted. Only a live subcategory holds its group now; a hard
delete still counts every one (an archived child keeps its `parent_id`), and bringing a subcategory
back under a deleted group brings the group back with it.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _group_with_child(client: AsyncClient) -> None:
    for body in (
        {"id": "cat_t12_hobby", "name": "Hobby"},
        {"id": "cat_t12_paint", "name": "Painting", "parent_id": "cat_t12_hobby"},
    ):
        created = await client.post("/api/v1/categories", json=body)
        assert created.status_code in (200, 201), created.text


async def _archived(client: AsyncClient, category_id: str) -> bool:
    shown = {c["id"] for c in (await client.get("/api/v1/categories")).json()}
    return category_id not in shown


async def test_a_group_can_be_deleted_once_its_subcategories_are_deleted(client: AsyncClient) -> None:
    await _group_with_child(client)
    refused = await client.delete("/api/v1/categories/cat_t12_hobby")
    assert refused.status_code == 409, "a live subcategory still holds its group"

    assert (await client.delete("/api/v1/categories/cat_t12_paint")).status_code == 204
    group = await client.delete("/api/v1/categories/cat_t12_hobby")
    assert group.status_code == 204, group.text
    assert await _archived(client, "cat_t12_hobby")


async def test_a_hard_delete_still_counts_an_archived_subcategory(client: AsyncClient) -> None:
    await _group_with_child(client)
    assert (await client.delete("/api/v1/categories/cat_t12_paint")).status_code == 204
    hard = await client.delete("/api/v1/categories/cat_t12_hobby", params={"hard": "true"})
    assert hard.status_code == 409, hard.text
    assert "deleted subcategories" in hard.json()["detail"], "the refusal names what still holds it"


async def test_bringing_a_subcategory_back_brings_its_deleted_group_back(client: AsyncClient) -> None:
    await _group_with_child(client)
    assert (await client.delete("/api/v1/categories/cat_t12_paint")).status_code == 204
    assert (await client.delete("/api/v1/categories/cat_t12_hobby")).status_code == 204

    back = await client.patch("/api/v1/categories/cat_t12_paint", json={"is_archived": False})
    assert back.status_code == 200, back.text
    assert not await _archived(client, "cat_t12_paint")
    assert not await _archived(client, "cat_t12_hobby"), "the subcategory came back under no shown group"
