"""A cold start answers `/auth/status` without building every route first (#2827, F4).

Measured on 15 November 2026 on a five-year invented ledger, the same box before and after:

* the first request after a start took 0.26-0.37 s, of which 0.27-0.31 s was the metrics
  middleware naming the route: the instrumentator flattens every route before it matches one, and
  FastAPI builds an included router's prefixed routes on first use, so all 325 were built for
  `/auth/status`. Read one at a time, the walk stops at the match with only the auth router built
  (29), and the rest are built after the start (`main._warm_route_names`);
* the lifespan asked the curated merchant list whether this database lacks a name, 0.1-0.2 s, only
  to schedule a job 30 s later. The job asks it now;
* importing the app walked the 340,000 objects it builds in three full collections of the garbage
  collector, about 0.1 s, and the next full collection walked them again. It runs none now, and
  freezes what it built.

The route and collection counts run in a process of their own: any earlier test may have built the routes.
"""
from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import os
import re
import subprocess
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from prometheus_fastapi_instrumentator import routing as instrumentator_routing
from starlette.requests import Request

import app.main as main

_BACKEND = Path(__file__).resolve().parents[1]

_COUNT_BUILDS = """
import asyncio, json
import fastapi.routing as fr
from starlette.requests import Request
from prometheus_fastapi_instrumentator.routing import get_route_name
import app.main as main

built = [0]
make = fr._EffectiveRouteContext.from_api_route.__func__

def counting(cls, **kw):
    built[0] += 1
    return make(cls, **kw)

fr._EffectiveRouteContext.from_api_route = classmethod(counting)

def name(path, method="GET"):
    scope = {"type": "http", "method": method, "path": path, "root_path": "", "app": main.app,
             "query_string": b"", "headers": []}
    return get_route_name(Request(scope), should_include_root_path=True)

out = {"status": name("/api/v1/auth/status"), "built_for_status": built[0]}
asyncio.run(main._warm_route_names(0))
out["built_in_all"] = built[0]
built[0] = 0
out["health"] = name("/health")
out["built_for_health_after_warming"] = built[0]
print(json.dumps(out))
"""


def _in_a_fresh_process(code: str, *args: str) -> dict[str, object]:
    out = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", code, *args],
        cwd=_BACKEND, env=dict(os.environ), capture_output=True, text=True, timeout=120, check=True,
    )
    result: dict[str, object] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


def test_naming_the_first_request_builds_only_its_own_router_and_the_warm_builds_the_rest() -> None:
    out = _in_a_fresh_process(_COUNT_BUILDS)
    assert out["status"] == "/api/v1/auth/status"
    total = out["built_in_all"]
    assert isinstance(total, int) and total > 200, out
    assert isinstance(out["built_for_status"], int) and out["built_for_status"] < total / 4, out
    assert out["health"] == "/health"
    assert out["built_for_health_after_warming"] == 0, out


_HEALTH_FIRST = """
import asyncio, json
import fastapi.routing as fr
from httpx import ASGITransport, AsyncClient
import app.main as main

built = [0]
make = fr._EffectiveRouteContext.from_api_route.__func__

def counting(cls, **kw):
    built[0] += 1
    return make(cls, **kw)

fr._EffectiveRouteContext.from_api_route = classmethod(counting)

async def run():
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
        r = await ac.get("/health")
    return {"status": r.status_code, "body_status": r.json().get("status"), "built": built[0]}

print(json.dumps(asyncio.run(run())))
"""


def test_the_first_health_check_after_a_start_builds_no_route() -> None:
    """Whoever waits for a start polls `/health`; behind the routers, its first answer waited for all
    300-odd of them to be built (about 0.23 s, #2973)."""
    out = _in_a_fresh_process(_HEALTH_FIRST)
    assert out["status"] == 200, out
    assert out["body_status"] in ("ok", "degraded"), out
    assert out["built"] == 0, out


_WARM_WAITS_FOR_ANSWERS = """
import asyncio, json
import fastapi.routing as fr
import app.main as main

built = [0]
make = fr._EffectiveRouteContext.from_api_route.__func__

def counting(cls, **kw):
    built[0] += 1
    return make(cls, **kw)

fr._EffectiveRouteContext.from_api_route = classmethod(counting)

async def run():
    out = {}
    main._requests_in_flight = 1
    warm = asyncio.create_task(main._warm_route_names(0))
    await asyncio.sleep(0.3)
    out["built_during_a_request"] = built[0]
    main._requests_in_flight = 0
    await asyncio.wait_for(warm, 30)
    out["built_after_it"] = built[0]
    built[0] = 0
    main._requests_in_flight = 1
    await asyncio.wait_for(main._warm_route_names(0, wait_at_most=0.05), 30)
    out["already_built_rebuilt"] = built[0]
    return out

print(json.dumps(asyncio.run(run())))
"""

_WARM_STOPS_WAITING = """
import asyncio, json
import fastapi.routing as fr
import app.main as main

built = [0]
make = fr._EffectiveRouteContext.from_api_route.__func__

def counting(cls, **kw):
    built[0] += 1
    return make(cls, **kw)

fr._EffectiveRouteContext.from_api_route = classmethod(counting)
main._requests_in_flight = 1
asyncio.run(asyncio.wait_for(main._warm_route_names(0, wait_at_most=0.05), 30))
print(json.dumps({"built": built[0]}))
"""


_WARM_AFTER_THE_FILL = """
import asyncio, json, sys
import fastapi.routing as fr
import app.main as main

built = [0]
make = fr._EffectiveRouteContext.from_api_route.__func__

def counting(cls, **kw):
    built[0] += 1
    return make(cls, **kw)

fr._EffectiveRouteContext.from_api_route = classmethod(counting)

async def run():
    out = {}
    fill = asyncio.get_running_loop().create_future()
    warm = asyncio.create_task(main._warm_route_names(0, after=fill))
    await asyncio.sleep(0.3)
    out["built_during_the_fill"] = built[0]
    fill.set_result(None)
    await asyncio.wait_for(warm, 30)
    out["built_after_it"] = built[0]
    return out

async def never_ends():
    fill = asyncio.get_running_loop().create_future()
    await asyncio.wait_for(main._warm_route_names(0, wait_at_most=0.05, after=fill), 30)
    return {"built": built[0], "fill_still_running": not fill.done()}

print(json.dumps(asyncio.run(never_ends() if sys.argv[1:] == ["never"] else run())))
"""


def test_the_warm_builds_nothing_while_the_start_fills_the_memos_and_the_rest_after() -> None:
    out = _in_a_fresh_process(_WARM_AFTER_THE_FILL)
    assert out["built_during_the_fill"] == 0, out
    assert isinstance(out["built_after_it"], int) and out["built_after_it"] > 200, out


def test_a_fill_that_does_not_end_keeps_the_warm_waiting_only_so_long() -> None:
    out = _in_a_fresh_process(_WARM_AFTER_THE_FILL, "never")
    assert out["fill_still_running"] is True, out
    assert isinstance(out["built"], int) and out["built"] > 200, out


def test_the_warm_builds_nothing_beside_a_request_and_the_rest_between_answers() -> None:
    out = _in_a_fresh_process(_WARM_WAITS_FOR_ANSWERS)
    assert out["built_during_a_request"] == 0, out
    assert isinstance(out["built_after_it"], int) and out["built_after_it"] > 200, out
    assert out["already_built_rebuilt"] == 0, out


def test_a_request_that_does_not_end_keeps_the_warm_waiting_only_so_long() -> None:
    out = _in_a_fresh_process(_WARM_STOPS_WAITING)
    assert isinstance(out["built"], int) and out["built"] > 200, out


async def test_a_request_counts_as_in_flight_until_its_answer_also_when_it_fails() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_db

    seen: list[int] = []

    async def counting_db() -> AsyncGenerator[None, None]:
        seen.append(main._requests_in_flight)
        yield None

    async def failing_db() -> AsyncGenerator[None, None]:
        seen.append(main._requests_in_flight)
        raise RuntimeError("fixture-canary")
        yield None

    before = main._requests_in_flight
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            main.app.dependency_overrides[get_db] = counting_db
            await ac.get("/health")
            main.app.dependency_overrides[get_db] = failing_db
            failed = await ac.get("/health")
    finally:
        main.app.dependency_overrides.pop(get_db, None)
    assert failed.status_code == 500
    assert seen == [before + 1, before + 1]
    assert main._requests_in_flight == before


def _the_librarys_own_walk() -> object:
    """A second copy of the instrumentator's routing module, with its eager `_effective_routes`."""
    path = inspect.getfile(instrumentator_routing)
    spec = importlib.util.spec_from_file_location("_instrumentator_routing_as_shipped", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._effective_routes is not main._routes_as_they_are_reached
    return module


def _a_path_for(template: str) -> str:
    return re.sub(r"\{[^}:]+:path\}", "a/b", re.sub(r"\{[^}:]+\}", "1", template))


def test_every_route_gets_the_label_the_library_gives_it() -> None:
    assert instrumentator_routing._effective_routes is main._routes_as_they_are_reached
    main.later_routers.include_the_rest()
    shipped = _the_librarys_own_walk()
    formats = (getattr(c, "path_format", None) for c in main._routes_as_they_are_reached(main.app.routes))
    templates = sorted({f for f in formats if f})
    assert len(templates) > 200
    probes = [(_a_path_for(t), "GET") for t in templates] + [(_a_path_for(t), "DELETE") for t in templates]
    probes += [("/api/v1/no-such-route", "GET"), ("/api/v1/auth/status/", "GET"), ("/", "GET")]
    for path, method in probes:
        scope = {"type": "http", "method": method, "path": path, "root_path": "", "app": main.app,
                 "query_string": b"", "headers": []}
        assert instrumentator_routing.get_route_name(Request(scope), True) == (
            shipped.get_route_name(Request(scope), True)  # type: ignore[attr-defined]  # a module loaded by path
        ), (method, path)


def _lifespan() -> ast.AsyncFunctionDef:
    return next(
        node
        for node in ast.walk(ast.parse(inspect.getsource(main)))
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan"
    )


def test_the_start_fills_the_first_screens_memos_and_warms_the_routes_after_them() -> None:
    """The lifespan hands the memo fill it starts to the route warm, as the one task it creates (#2973)."""
    lifespan = _lifespan()
    warms = [
        call for call in ast.walk(lifespan)
        if isinstance(call, ast.Call) and ast.unparse(call.func) == "asyncio.create_task"
        and ast.unparse(call.args[0]).startswith("_warm_route_names(")
    ]
    assert len(warms) == 1, [ast.unparse(call) for call in warms]
    assert ast.unparse(warms[0].args[0]) == "_warm_route_names(after=first_screen_memos.filling())"


def test_the_start_asks_the_curated_list_nothing_and_always_plans_the_seed() -> None:
    lifespan = _lifespan()
    assert "curated_seed_needed" not in ast.unparse(lifespan)
    (job,) = [
        call for call in ast.walk(lifespan)
        if isinstance(call, ast.Call) and ast.unparse(call.func) == "scheduler.add_job"
        and any(k.arg == "id" and ast.unparse(k.value) == "'first_run_merchant_seed'" for k in call.keywords)
    ]
    assert ast.unparse(job.args[0]) == "_scheduled_curated_seed_if_needed"
    trigger = next(k.value for k in job.keywords if k.arg == "trigger")
    assert ast.unparse(trigger) == "DateTrigger(run_date=datetime.now() + timedelta(seconds=30))"
    parents = {child: node for node in ast.walk(lifespan) for child in ast.iter_child_nodes(node)}
    node: ast.AST = job
    while node is not lifespan:
        node = parents[node]
        assert not isinstance(node, ast.If), "the seed is planned at every start"


@pytest.mark.parametrize("needed", [True, False])
async def test_the_seed_job_seeds_only_when_the_list_has_names_the_database_lacks(
    monkeypatch: pytest.MonkeyPatch, needed: bool
) -> None:
    from app.services import merchant_seed

    seeded: list[bool] = []

    async def gap(_session: object) -> bool:
        return needed

    async def seed() -> None:
        seeded.append(True)

    monkeypatch.setattr(merchant_seed, "curated_seed_needed", gap)
    monkeypatch.setattr(main, "_scheduled_first_run_seed", seed)
    await main._scheduled_curated_seed_if_needed()
    assert seeded == ([True] if needed else [])


async def test_a_seed_job_that_cannot_ask_seeds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import merchant_seed

    async def broken(_session: object) -> bool:
        raise RuntimeError("unreadable")

    async def seed() -> None:
        raise AssertionError("no seed without an answer")

    monkeypatch.setattr(merchant_seed, "curated_seed_needed", broken)
    monkeypatch.setattr(main, "_scheduled_first_run_seed", seed)
    await main._scheduled_curated_seed_if_needed()


# The libraries a start does not use, loaded where they are used: the passkey and OCR set of #2291
# (`test_the_start_loads_what_it_uses.py`) and, since F4, the statement reader (mt940), the report
# workbook (openpyxl), the models (sklearn, scipy) and the notification senders (apprise, pywebpush).
_LOADED_WHERE_USED = ("mt940", "openpyxl", "sklearn", "scipy", "apprise", "pywebpush")

_COUNT_COLLECTIONS = f"""
import gc, json, sys
before = gc.get_threshold()
frozen_before = gc.get_freeze_count()
import app.main
print(json.dumps({{
    "full_collections": gc.get_stats()[2]["collections"],
    "threshold_kept": gc.get_threshold() == before,
    "frozen": gc.get_freeze_count() - frozen_before,
    "left_tracked": len(gc.get_objects()),
    "loaded": sorted(m for m in {_LOADED_WHERE_USED!r} if m in sys.modules),
}}))
"""


def test_the_import_runs_no_full_collection_freezes_what_it_built_and_loads_no_unused_library() -> None:
    """The import leaves some 340,000 objects for the life of the process; the collector's oldest
    generation walked them all three times while it ran (about 0.1 s) and again at the next full
    collection. Now none during the import, the result frozen, and the thresholds as they were."""
    out = _in_a_fresh_process(_COUNT_COLLECTIONS)
    assert out["full_collections"] == 0, out
    assert out["threshold_kept"] is True, out
    frozen, left = out["frozen"], out["left_tracked"]
    assert isinstance(frozen, int) and isinstance(left, int), out
    assert frozen > 100_000 and left < frozen / 10, out
    assert out["loaded"] == [], out
