"""A shop name is pinned only to a category a row can be filed under (#1948).

The pencil on the Shops screen (`PATCH /system/merchants/aliases/{id}`) wrote whatever id came in.
The API fuzzer sent `cat_student_loan`, a category only the US tree ships, to a Dutch database. An
id that does not exist, an archived one, and the two that are no destination (`cat_uncategorized`,
`cat_internal`, which the picker leaves out) are refused with a 422 that names the id, and the
alias keeps its category. "No category" (an empty id, the picker's own row) and a system category
that IS a destination, such as other income, still go through.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    ("category_id", "refused"),
    [
        ("cat_student_loan", True),
        ("cat_education", True),  # archived below
        ("cat_uncategorized", True),
        ("cat_internal", True),
        ("", False),
        ("cat_income_other", False),
    ],
)
async def test_a_shop_name_takes_only_a_category_a_row_can_be_filed_under(
    client: AsyncClient, db_session: AsyncSession, category_id: str, refused: bool
) -> None:
    archived = await db_session.get(Category, "cat_education")
    assert archived is not None
    archived.is_archived = True
    merchant = Merchant(clean_name="Grelvo Punt", category_id="cat_groceries", source="curated")
    db_session.add(merchant)
    await db_session.flush()
    alias = MerchantAlias(
        merchant_id=merchant.id, category_id="cat_groceries", search_string="grelvo punt",
        alias_type="name", source="curated",
    )
    db_session.add(alias)
    await db_session.commit()

    resp = await client.patch(
        f"/api/v1/system/merchants/aliases/{alias.id}", params={"category_id": category_id}
    )

    await db_session.refresh(alias)
    if refused:
        assert resp.status_code == 422, resp.text
        assert category_id in resp.json()["detail"]
        assert (alias.category_id, alias.source) == ("cat_groceries", "curated")
    else:
        assert resp.status_code == 200, resp.text
        assert (alias.category_id, alias.source) == (category_id, "user")
