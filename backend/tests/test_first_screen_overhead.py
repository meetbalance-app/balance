"""What every first-screen part passes on its way, made cheaper without changing it (#2696).

The bundle sends each of its parts through the whole application, so a cost paid per request is
paid twenty-two times on the dashboard's first screen. Two of those costs are gone: the app's own
middlewares are plain ASGI rather than Starlette's BaseHTTPMiddleware, and the two booking clauses
of `Account` are built once. These tests hold what must not move with them; the headers, the log
lines and the figures are held by their own suites.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import aliased
from sqlalchemy.sql import ColumnElement
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import Message, Receive, Scope, Send

from app.api.body_gate import BodyAuthGate
from app.main import _AccessLogMiddleware, _RequestIdMiddleware, _SecurityHeadersMiddleware
from app.main import app as application
from app.models import account as account_module
from app.models.account import Account
from app.models.transaction import Transaction


def test_the_middlewares_keep_their_order_and_only_the_bearer_check_is_base_http() -> None:
    stack = [entry.cls for entry in application.user_middleware]
    ours = [_AccessLogMiddleware, _SecurityHeadersMiddleware, _RequestIdMiddleware]
    # Outermost first: the access log times it all, the request id wraps the gates (a 401 carries it).
    assert [cls for cls in stack if cls in ours] == ours
    assert stack.index(_RequestIdMiddleware) < stack.index(BodyAuthGate)
    assert stack.count(BaseHTTPMiddleware) == 1  # `_require_bearer_token`, inside the request id
    assert stack.index(_RequestIdMiddleware) < stack.index(BaseHTTPMiddleware) < stack.index(BodyAuthGate)


def _sql(clause: ColumnElement[bool]) -> str:
    statement = select(Transaction.id).where(clause)
    return str(statement.compile(dialect=sqlite.dialect()))


def test_the_booking_clauses_are_built_once_and_read_as_a_fresh_build(monkeypatch) -> None:
    built_once = (Account.booked_while_open(), Account.booking_counts_in_totals())
    assert Account.booked_while_open() is built_once[0]
    assert Account.booking_counts_in_totals() is built_once[1]

    monkeypatch.setattr(account_module, "_BUILT_CLAUSES", {})
    fresh = (Account.booked_while_open(), Account.booking_counts_in_totals())
    assert fresh[0] is not built_once[0]
    assert [_sql(c) for c in built_once] == [_sql(c) for c in fresh]


def test_a_clause_asked_through_an_alias_is_the_alias_own() -> None:
    other = aliased(Account)
    through_alias = other.booked_while_open()
    assert through_alias is not Account.booked_while_open()
    assert other.booked_while_open() is not through_alias  # never kept: an alias is made per query
    assert _sql(through_alias) != _sql(Account.booked_while_open())


async def test_a_request_stops_counting_as_in_flight_when_its_answer_starts() -> None:
    """As the BaseHTTPMiddleware it replaces: the count falls at the answer's start, so a body or a
    background task still running does not hold the start-up warm-up back."""
    from app import main as main_module

    seen: list[int] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(main_module._requests_in_flight)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        seen.append(main_module._requests_in_flight)
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message: Message) -> None:
        return None

    before = main_module._requests_in_flight
    scope: Scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
    await _AccessLogMiddleware(inner)(scope, receive, send)
    assert seen == [before + 1, before]
    assert main_module._requests_in_flight == before
