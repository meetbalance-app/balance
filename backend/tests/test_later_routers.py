"""The routers a start does not answer with wait, and answer as if they had been there (#2973).

`later_routers` leaves the endpoint routers the sign-in and the first screen do not read out of the
start, each with a placeholder at its place, and includes them when a request under their paths
first comes, before the OpenAPI document, or between answers after the start. Held here:

* with the rest included, the app answers with the same routes as with every router included at
  once: paths, methods, order, names, ids, tags, models, the include's dependencies down the whole
  tree (the session gate, the API token), the dependency-override provider, the metric label of
  every route, and the same OpenAPI document;
* before, it answers with exactly the others, in the same order, and no route of a waiting router
  lies outside the path it waits under, so a request elsewhere answers as before;
* a request under a waiting path includes them first, and answers as with every router there;
* the import loads none of the waiting modules, the first screen and the sign-in read none of them,
  and the warm includes them only between answers;
* the warm builds each route once: including the rest leaves the routes built before standing.

Each runs in a process of its own: an earlier test may have included them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter

from app.api import later_routers

_BACKEND = Path(__file__).resolve().parents[1]

_ANSWERING = """
import asyncio, dataclasses, enum, hashlib, json, sys
import app.api.later_routers as later

if sys.argv[1] == "at_once":
    include = later.include
    def at_once(router, module, *, later_under=None, **arguments):
        include(router, module, **arguments)
    later.include = at_once

import app.main as main
from fastapi.datastructures import DefaultPlaceholder
from fastapi.params import Depends
from prometheus_fastapi_instrumentator.routing import get_route_name
from starlette.requests import Request

def name(value):
    if isinstance(value, DefaultPlaceholder):
        return ["default", name(value.value)]
    if isinstance(value, Depends):
        return ["depends", name(value.dependency), value.use_cache, value.scope]
    if isinstance(value, enum.Enum):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [name(v) for v in value]
    if isinstance(value, set):
        return sorted(name(v) for v in value)
    if isinstance(value, dict):
        return {str(k): name(v) for k, v in value.items()}
    if callable(value):
        return f"{getattr(value, '__module__', '')}.{getattr(value, '__qualname__', repr(value))}"
    return repr(value)

def tree(dependant):
    return [
        name(dependant.call), dependant.path, dependant.use_cache,
        sorted(p.name for p in dependant.query_params + dependant.path_params + dependant.body_params),
        sorted(p.name for p in dependant.header_params + dependant.cookie_params),
        [tree(d) for d in dependant.dependencies],
    ]

def field(f):
    return None if f is None else [f.name, repr(f.field_info.annotation)]

SKIP = {"path", "methods", "original_route", "starlette_route", "app", "path_regex", "param_convertors", "dependant",
        "response_field", "stream_item_field", "response_fields", "dependency_overrides_provider"}

def answering():
    rows = []
    for route in main._routes_as_they_are_reached(main.app.routes):
        row = {"type": type(route).__name__, "path": getattr(route, "path", None),
               "methods": sorted(getattr(route, "methods", None) or [])}
        if dataclasses.is_dataclass(route) and getattr(route, "dependant", None) is not None:
            row.update({f.name: name(getattr(route, f.name)) for f in dataclasses.fields(route) if f.name not in SKIP})
            row["response_field"] = field(route.response_field)
            row["response_fields"] = {str(k): field(v) for k, v in route.response_fields.items()}
            row["overrides_from_the_app"] = route.dependency_overrides_provider is main.app
            row["module"] = route.endpoint.__module__
            row["tree"] = tree(route.dependant)
            scope = {"type": "http", "method": sorted(route.methods)[0], "path": route.path_format.replace("{", "").replace("}", ""),
                     "root_path": "", "app": main.app, "query_string": b"", "headers": []}
            row["label"] = get_route_name(Request(scope), True)
        rows.append(row)
    return rows

out = {"waiting": list(later.waiting_under())}
out["before"] = answering()

async def a_request_under_each():
    from httpx import ASGITransport, AsyncClient
    from app.core.database import engine
    from app.models.base import Base
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    codes = {}
    async with AsyncClient(transport=ASGITransport(app=main.app, raise_app_exceptions=False), base_url="http://test") as ac:
        for path in sys.argv[2:]:
            response = await ac.get(path)
            try:
                body = response.json()
            except ValueError:
                body = response.text[:80]
            detail = body.get("detail") if isinstance(body, dict) else type(body).__name__
            codes[path] = [response.status_code, repr(detail), len(later.waiting_under())]
    return codes

out["codes"] = asyncio.run(a_request_under_each())
out["waiting_after_the_requests"] = list(later.waiting_under())
later.include_the_rest()
out["after"] = answering()
out["openapi"] = hashlib.sha256(json.dumps(main.app.openapi(), sort_keys=True, default=str).encode()).hexdigest()
print(json.dumps(out))
"""

_DOCUMENT = """
import hashlib, json, sys
import app.api.later_routers as later

if sys.argv[1] == "at_once":
    include = later.include
    def at_once(router, module, *, later_under=None, **arguments):
        include(router, module, **arguments)
    later.include = at_once

import app.main as main
document = json.dumps(main.app.openapi(), sort_keys=True, default=str)
print(json.dumps({"openapi": hashlib.sha256(document.encode()).hexdigest(), "paths": len(json.loads(document)["paths"])}))
"""

_START = """
import asyncio, importlib, json, sys
import app.main as main
from app.api import later_routers as later

modules = [w.module for w in later._waiting]
out = {
    "modules": modules,
    "under": {w.module: w.under for w in later._waiting},
    "imported_by_the_import": sorted(m for m in modules if m in sys.modules),
}
if sys.argv[1] == "handlers":
    routers = {m: importlib.import_module(m).router for m in modules}
    out["handlers"] = sorted(
        m for m, r in routers.items()
        if r.on_startup or r.on_shutdown or type(r.lifespan_context).__name__ != "_DefaultLifespan"
    )

imports = []
import_one = later.import_one

def a_request_comes_after_the_first_import():
    imports.append(main._requests_in_flight)
    imported = import_one()
    if len(imports) == 1:
        main._requests_in_flight = 1
    return imported

async def warm():
    main._requests_in_flight = 1
    task = asyncio.create_task(main._warm_route_names(0))
    await asyncio.sleep(0.3)
    out["imported_during_a_request"] = sorted(m for m in modules if m in sys.modules)
    out["waiting_during_a_request"] = len(later.waiting_under())
    later.import_one = a_request_comes_after_the_first_import
    main._requests_in_flight = 0
    for _ in range(3000):
        if imports:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.3)
    out["imports_while_the_next_request_runs"] = len(imports)
    main._requests_in_flight = 0
    await asyncio.wait_for(task, 60)
    out["imports_in_flight"] = imports
    out["waiting_after_the_warm"] = len(later.waiting_under())

if sys.argv[1] == "warm":
    asyncio.run(warm())
print(json.dumps(out))
"""

_BUILDS = """
import asyncio, collections, json
import fastapi.routing as routing

builds = collections.Counter()
build = routing._EffectiveRouteContext.from_api_route.__func__

def counted(cls, *, original_route, include_context):
    builds[(include_context.path_for(original_route), *sorted(original_route.methods))] += 1
    return build(cls, original_route=original_route, include_context=include_context)

routing._EffectiveRouteContext.from_api_route = classmethod(counted)
import app.main as main
from app.api import later_routers as later

asyncio.run(main._warm_route_names(0))
out = {"waiting": len(later.waiting_under()), "builds": sum(builds.values()), "routes": len(builds)}
out["twice"] = sorted(" ".join(key) for key, count in builds.items() if count > 1)[:5]
for _ in main._routes_as_they_are_reached(main.app.routes):
    pass
out["builds_after_a_walk"] = sum(builds.values())
print(json.dumps(out))
"""


def _in_a_fresh_process(code: str, *args: str, database: Path | None = None) -> dict[str, object]:
    env = dict(os.environ)
    if database is not None:
        env["DATABASE_URL"] = f"sqlite+aiosqlite:///{database}"
    out = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", code, *args],
        cwd=_BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert out.returncode == 0, out.stderr[-3000:]
    result: dict[str, object] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


#: What the mobile dashboard (`mobile-dashboard.tsx`, its header and cards) and the desktop budget
#: card (`budget-overview.tsx`) read when they open: a first screen too, so none may wait.
MOBILE_AND_BUDGET_CARD_PATHS = (
    "/api/v1/accounts",
    "/api/v1/activity/recent",
    "/api/v1/budgets/envelopes",
    "/api/v1/categories",
    "/api/v1/dashboard/alerts",
    "/api/v1/dashboard/cashflow",
    "/api/v1/dashboard/categories",
    "/api/v1/dashboard/currency-exposure",
    "/api/v1/dashboard/daily-spend",
    "/api/v1/dashboard/first-whole-month",
    "/api/v1/dashboard/forecast",
    "/api/v1/dashboard/income-sources",
    "/api/v1/dashboard/insights",
    "/api/v1/dashboard/multi-category-trend",
    "/api/v1/dashboard/net-worth-history",
    "/api/v1/dashboard/recurring",
    "/api/v1/dashboard/safe-to-spend",
    "/api/v1/dashboard/savings-goals",
    "/api/v1/dashboard/summary",
    "/api/v1/investments",
    "/api/v1/investments/summary",
    "/api/v1/questions/strip",
)


def _first_screens() -> list[str]:
    from app.api.v1.endpoints.first_screen import FIRST_SCREEN_PATHS

    return sorted({"/api/v1/auth/status", *FIRST_SCREEN_PATHS, *MOBILE_AND_BUDGET_CARD_PATHS})


def _requests(waiting: list[str]) -> list[str]:
    """A path under each waiting router, every first screen's reads, the sign-in's and none at all."""
    return [
        *_first_screens(),
        "/api/v1/no-such-route",
        "/api/v1/budget",
        *(f"/api/v1{under}" for under in waiting),
        *(f"/api/v1{under}/1" for under in waiting),
    ]


@pytest.fixture(scope="module")
def start() -> dict[str, object]:
    return _in_a_fresh_process(_START, "handlers")


@pytest.fixture(scope="module")
def runs(
    start: dict[str, object], tmp_path_factory: pytest.TempPathFactory
) -> tuple[dict[str, object], dict[str, object]]:
    under = start["under"]
    assert isinstance(under, dict) and len(under) >= 15, under
    paths = _requests(sorted(under.values()))
    # Each on an empty ledger of its own: the requests answer as the gate answers, not as a
    # missing table does.
    directory = tmp_path_factory.mktemp("later_routers")
    return (
        _in_a_fresh_process(_ANSWERING, "at_once", *paths, database=directory / "at_once.db"),
        _in_a_fresh_process(_ANSWERING, "waiting", *paths, database=directory / "waiting.db"),
    )


def test_with_the_rest_included_the_app_answers_as_with_every_router_at_once(
    runs: tuple[dict[str, object], dict[str, object]],
) -> None:
    at_once, waiting = runs
    assert at_once["waiting"] == [], at_once["waiting"]
    assert isinstance(waiting["waiting"], list) and len(waiting["waiting"]) >= 15
    after, full = waiting["after"], at_once["before"]
    assert isinstance(full, list) and len(full) > 300, len(full)
    assert after == full
    assert at_once["after"] == full
    assert all(row["overrides_from_the_app"] for row in full if "tree" in row)
    assert waiting["openapi"] == at_once["openapi"]


def test_the_first_openapi_document_is_the_whole_one() -> None:
    first = _in_a_fresh_process(_DOCUMENT, "waiting")
    assert first == _in_a_fresh_process(_DOCUMENT, "at_once")
    assert isinstance(first["paths"], int) and first["paths"] > 250, first


def test_before_it_answers_with_exactly_the_others_and_no_waiting_route_lies_elsewhere(
    start: dict[str, object], runs: tuple[dict[str, object], dict[str, object]]
) -> None:
    at_once, waiting = runs
    full = at_once["before"]
    modules, under = start["modules"], start["under"]
    assert isinstance(full, list) and isinstance(modules, list) and isinstance(under, dict)
    assert waiting["before"] == [row for row in full if row.get("module") not in modules]
    outside = [
        (row["module"], row["path"])
        for row in full
        if row.get("module") in modules
        and not row["path"].startswith(f"/api/v1{under[row['module']]}")
    ]
    assert outside == []
    assert sum(row.get("module") in modules for row in full) > 100


def test_a_request_answers_as_with_every_router_there_and_only_one_under_them_includes_them(
    runs: tuple[dict[str, object], dict[str, object]],
) -> None:
    at_once, waiting = runs
    codes, expected, under = waiting["codes"], at_once["codes"], waiting["waiting"]
    assert isinstance(codes, dict) and isinstance(expected, dict) and isinstance(under, list)
    assert {p: c[:2] for p, c in codes.items()} == {p: c[:2] for p, c in expected.items()}
    # The sign-in's, every first screen's (the bundle's, the mobile dashboard's, the budget card's)
    # and the paths no route answers include nothing; the first request under a waiting router
    # includes them all.
    assert not [p for p in _first_screens() if p.startswith(tuple(f"/api/v1{u}" for u in under))]
    assert not [p for p in _first_screens() if codes[p][:2] == [404, "'Not Found'"]]  # each a route
    for path in [*_first_screens(), "/api/v1/no-such-route", "/api/v1/budget"]:
        assert codes[path][2] == len(under), path
    first_under = next(p for p in codes if p.startswith(tuple(f"/api/v1{u}" for u in under)))
    assert codes[first_under][2] == 0
    assert waiting["waiting_after_the_requests"] == []


def test_the_import_loads_no_waiting_module_and_no_waiting_router_has_a_start_handler(
    start: dict[str, object],
) -> None:
    # A start handler or a lifespan of a router included after the start would never run.
    assert start["imported_by_the_import"] == [], start
    assert start["handlers"] == [], start


def test_the_warm_imports_nothing_beside_a_request_and_includes_the_rest_between_answers() -> None:
    out = _in_a_fresh_process(_START, "warm")
    assert out["imported_during_a_request"] == [], out
    assert isinstance(out["waiting_during_a_request"], int) and out["waiting_during_a_request"] >= 15
    assert out["imports_while_the_next_request_runs"] == 1, out
    assert out["imports_in_flight"] == [0] * len(out["imports_in_flight"]), out
    assert out["waiting_after_the_warm"] == 0, out


def test_a_module_that_fails_to_import_waits_and_none_is_included_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = APIRouter()
    monkeypatch.setattr(later_routers, "_waiting", [])
    monkeypatch.setattr(later_routers, "_waiting_under", ())
    later_routers.include(api, "app.api.v1.endpoints.milestones", later_under="/milestones")
    later_routers.include(api, "app.api.v1.endpoints.no_such_module", later_under="/nothing")
    first = later_routers._waiting[0].placeholder
    with pytest.raises(ModuleNotFoundError):
        later_routers.include_the_rest()
    assert later_routers.waiting_under() == ("/nothing",)
    assert len(first.routes) == 1
    with pytest.raises(ModuleNotFoundError):
        later_routers.include_the_rest()
    assert len(first.routes) == 1
    with pytest.raises(ValueError, match="waiting path"):
        later_routers.include(api, "app.api.v1.endpoints.milestones", later_under="/milestones/")


def test_the_warm_builds_each_route_once() -> None:
    # FastAPI's include rebuilds every route below it when a router there changes; filling the
    # placeholders made the warm build again all the start had built (545 builds for 326 routes).
    out = _in_a_fresh_process(_BUILDS)
    assert out["waiting"] == 0, out
    assert isinstance(out["routes"], int) and out["routes"] > 300, out
    assert out["twice"] == [], out
    assert out["builds"] == out["routes"] == out["builds_after_a_walk"], out
