"""The statement, keying and pension-overview uploads list their 413 and 415 in the API schema (#2113).

Each of these routes refuses a file over its size or row limit with 413 and a file whose first
bytes are not what it reads with 415 (#2030), but their OpenAPI `responses` named neither, so a
client generated from the schema knew of no such answer. The receipt upload already listed both.
"""
from __future__ import annotations

import pytest

from app.main import app

_UPLOADS = [
    "/api/v1/investments/{investment_id}/upo-import",
    "/api/v1/transactions/import/bank/preflight",
    "/api/v1/transactions/import/bank/commit",
    "/api/v1/transactions/import/bank/start",
    "/api/v1/transactions/import/preview",
    "/api/v1/transactions/import",
    "/api/v1/transactions/import/keys/plan",
    "/api/v1/transactions/import/keys",
]


@pytest.mark.parametrize("path", _UPLOADS)
def test_the_upload_lists_its_413_and_415(path: str) -> None:
    responses = app.openapi()["paths"][path]["post"]["responses"]
    assert "413" in responses and responses["413"]["description"], sorted(responses)
    assert "415" in responses and responses["415"]["description"], sorted(responses)


def test_the_routes_kept_the_answers_they_listed_before() -> None:
    paths = app.openapi()["paths"]
    assert {"404", "422"} <= set(paths[_UPLOADS[0]]["post"]["responses"])
    assert "400" in paths["/api/v1/transactions/import"]["post"]["responses"]
    assert {"404", "409"} <= set(paths["/api/v1/transactions/import/keys"]["post"]["responses"])
    assert "404" in paths["/api/v1/transactions/import/keys/plan"]["post"]["responses"]
