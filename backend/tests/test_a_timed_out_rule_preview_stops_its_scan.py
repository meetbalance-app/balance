"""A rule scan that runs out of time stops too (#1597).

The rule preview's time limit answered the request with a 422, but a thread cannot be cancelled
from outside, and the scan ran on through the rest of the table after the answer had gone. The
re-file after a rule is saved has the same shape: its time limit skipped the re-file and the scan
went on. Both set a stop when they stop waiting, and the scan reads it before every row. Here the
first row holds the scan until the wait is over, and no row after it is read.
"""
from __future__ import annotations

import asyncio
import re
import threading
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import rules as rules_endpoints
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

ROWS = 20


async def _rows(db: AsyncSession) -> None:
    """Twenty card payments, every one a match for the pattern ``card``."""
    db.add(Account(id="acc_rule_stop", iban="NL01TEST0000001597", name="Stop", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    await db.execute(
        insert(Transaction),
        [
            {
                "id": f"stop_{i}", "account_id": "acc_rule_stop",
                "booking_date": date(2026, 5, 1) + timedelta(days=i), "amount": -10.0,
                "currency": "EUR", "counterparty_name": f"Shop {i}", "description": "Card payment",
            }
            for i in range(ROWS)
        ],
    )
    await db.flush()


async def test_the_scan_ends_with_the_timed_out_answer(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _rows(db_session)
    released = threading.Event()
    finished = threading.Event()
    read: list[str] = []
    real_match, real_scan = rules_endpoints._rule_field_match_span, rules_endpoints._scan_rule_matches

    def held_match(*args: Any) -> Any:
        read.append(args[-1])
        released.wait(5)  # the first row holds the scan until the answer is out
        return real_match(*args)

    def scan(*args: Any) -> Any:
        try:
            return real_scan(*args)
        finally:
            finished.set()

    monkeypatch.setattr(rules_endpoints, "_rule_field_match_span", held_match)
    monkeypatch.setattr(rules_endpoints, "_scan_rule_matches", scan)
    monkeypatch.setattr(rules_endpoints, "_RULE_TEST_TIMEOUT_SECONDS", 0.05)

    try:
        response = await client.post(
            "/api/v1/rules/test",
            json={"pattern": "card", "match_field": "description", "limit": 5},
        )
    finally:
        released.set()

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "rules.test_timed_out"
    assert await asyncio.to_thread(finished.wait, 5), "the scan did not end"
    # The row it was on when the answer went, and none of the others.
    assert len(read) <= 1, f"the scan read {len(read)} of {ROWS} rows after its answer"


async def test_a_timed_out_re_file_stops_its_scan_too(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saving a rule re-files the rows it reaches, under a time limit of its own. Past it the re-file
    is skipped, and the scan stops with it rather than reading the rest of the table."""
    await _rows(db_session)
    released = threading.Event()
    finished = threading.Event()
    read: list[str] = []
    real_ids = rules_endpoints._ids_matching

    class _Held:
        """The compiled pattern, its first search held until the wait is over."""

        def __init__(self, pattern: re.Pattern[str]) -> None:
            self._pattern = pattern

        def search(self, value: str) -> re.Match[str] | None:
            read.append(value)
            released.wait(5)
            return self._pattern.search(value)

    def held(pattern: re.Pattern[str], *rest: Any) -> set[str]:
        try:
            return real_ids(_Held(pattern), *rest)
        finally:
            finished.set()

    monkeypatch.setattr(rules_endpoints, "_ids_matching", held)
    monkeypatch.setattr(rules_endpoints, "_REAPPLY_SCAN_TIMEOUT_SECONDS", 0.05)

    try:
        moved = await rules_endpoints._reapply_rule_change(db_session, [("description", "card")])
    finally:
        released.set()

    assert moved is None  # nothing counted: the next sync re-files the whole table (#2025)
    assert await asyncio.to_thread(finished.wait, 5), "the scan did not end"
    assert len(read) <= 1, f"the scan read {len(read)} of {ROWS} rows after the wait ended"
