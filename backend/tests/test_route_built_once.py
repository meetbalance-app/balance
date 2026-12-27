"""Each endpoint route is built once, where it is included, and answers as before (#2973).

The endpoint routers declare `route_once.DeclaredRoute`s, which leave the costly half of an
`APIRoute` until something reads it; FastAPI's include builds the routes that answer requests from
the declared fields alone. Held here:

* the declared fields equal those of an `APIRoute` built from the same arguments, for every route of
  the app, and what is left for later is exactly the rest; read, it builds in full and equals the
  `APIRoute` too;
* the routes the app answers with (paths, names, ids, dependencies down the whole tree, models) and
  its OpenAPI document are the same with and without the declared routes;
* the import builds almost no route, and serving every route leaves the declared half unbuilt.

Each runs in a process of its own: an earlier test may have read a route and built it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]

_DECLARED = """
import json
from fastapi.routing import APIRoute, _IncludedRouter
import app.main as main
from app.api.later_routers import include_the_rest
from app.api.route_once import LEFT_FOR_LATER, DeclaredRoute
include_the_rest()
from fastapi.dependencies.utils import _is_async_gen_callable, _is_gen_callable
streams = lambda e: _is_async_gen_callable(e) or _is_gen_callable(e)  # built in full at once

def declared(routes):
    for route in routes:
        if isinstance(route, _IncludedRouter):
            yield from declared(route.original_router.routes)
        elif isinstance(route, DeclaredRoute) and not streams(route.endpoint):
            yield route

def same(a, b):
    if hasattr(a, "pattern"):
        return a.pattern == b.pattern
    if hasattr(a, "field_info"):
        return (a.name, repr(a.field_info.annotation)) == (b.name, repr(b.field_info.annotation))
    if hasattr(a, "dependencies") and hasattr(a, "call"):
        return (a.call, a.path, [p.name for p in a.query_params + a.path_params + a.body_params]) == (
            b.call, b.path, [p.name for p in b.query_params + b.path_params + b.body_params]
        ) and len(a.dependencies) == len(b.dependencies) and all(
            same(x, y) for x, y in zip(a.dependencies, b.dependencies)
        )
    if isinstance(a, dict) and a and hasattr(next(iter(a.values())), "field_info"):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b

routes = list(declared(main.app.routes))
out = {"declared": len(routes), "unbuilt": 0, "fields_differ": [], "fields_missing": [], "built_differs": []}
for route in routes:
    if "_declared" not in route.__dict__:
        continue
    out["unbuilt"] += 1
    path, endpoint, kwargs = route.__dict__["_declared"]
    plain = APIRoute(path, endpoint, **kwargs)
    full = set(vars(plain))
    eager = set(vars(route)) - {"_declared"}
    if eager != full - LEFT_FOR_LATER or not LEFT_FOR_LATER <= full:
        out["fields_missing"].append([path, sorted(full ^ (eager | LEFT_FOR_LATER))])
    out["fields_differ"] += [[path, k] for k in sorted(eager & full) if not same(vars(route)[k], vars(plain)[k])]
    route.dependant
    out["built_differs"] += [
        [path, k] for k in sorted(full - {"app"}) if not same(vars(route)[k], vars(plain)[k])
    ]
print(json.dumps(out))
"""

_ANSWERING = """
import contextlib, hashlib, json, sys
if sys.argv[1] == "plain":
    import app.api.route_once as route_once
    route_once.endpoint_routers = contextlib.nullcontext
import app.main as main
main.later_routers.include_the_rest()

def tree(dependant):
    return [
        getattr(dependant.call, "__qualname__", repr(dependant.call)),
        dependant.path,
        sorted(p.name for p in dependant.query_params + dependant.path_params + dependant.body_params),
        sorted(p.name for p in dependant.header_params + dependant.cookie_params),
        dependant.use_cache,
        [tree(d) for d in dependant.dependencies],
    ]

def field(f):
    return None if f is None else [f.name, repr(f.field_info.annotation)]

answering = []
for route in main._routes_as_they_are_reached(main.app.routes):
    row = [type(route).__name__, getattr(route, "path", None), sorted(getattr(route, "methods", None) or [])]
    if getattr(route, "dependant", None) is not None:
        row += [
            route.name, route.unique_id, route.status_code, [str(t) for t in route.tags],
            route.include_in_schema, repr(route.response_class), repr(route.response_model),
            field(route.response_field), field(route.body_field),
            {str(k): field(v) for k, v in route.response_fields.items()}, sorted(map(str, route.responses)),
            tree(route.dependant),
        ]
    answering.append(row)
document = json.dumps(main.app.openapi(), sort_keys=True, default=str)
from fastapi.routing import _IncludedRouter
from app.api.route_once import DeclaredRoute
from fastapi.dependencies.utils import _is_async_gen_callable, _is_gen_callable
streams = lambda e: _is_async_gen_callable(e) or _is_gen_callable(e)  # built in full at once

def declared(routes):
    for route in routes:
        if isinstance(route, _IncludedRouter):
            yield from declared(route.original_router.routes)
        elif isinstance(route, DeclaredRoute) and not streams(route.endpoint):
            yield route

print(json.dumps({
    "answering": answering,
    "openapi": hashlib.sha256(document.encode()).hexdigest(),
    "declared": len(list(declared(main.app.routes))),
}))
"""

_BUILDS = """
import asyncio, json, sys
import fastapi.routing as fr
counted = {"import": 0}
build = fr._populate_api_route_state
def counting(*a, **k):
    counted[phase] += 1
    return build(*a, **k)
phase = "import"
fr._populate_api_route_state = counting
from fastapi.routing import _IncludedRouter
import app.main as main
from app.api.route_once import DeclaredRoute
from fastapi.dependencies.utils import _is_async_gen_callable, _is_gen_callable
streams = lambda e: _is_async_gen_callable(e) or _is_gen_callable(e)  # built in full at once

def declared(routes):
    for route in routes:
        if isinstance(route, _IncludedRouter):
            yield from declared(route.original_router.routes)
        elif isinstance(route, DeclaredRoute) and not streams(route.endpoint):
            yield route

phase = "served"
counted[phase] = 0
asyncio.run(main._warm_route_names(0))
main.app.openapi()

async def serve():
    from httpx import ASGITransport, AsyncClient
    from app.api.v1.endpoints.first_screen import FIRST_SCREEN_PATHS
    paths = ["/health", "/api/v1/auth/status", *sorted(FIRST_SCREEN_PATHS)]
    async with AsyncClient(
        transport=ASGITransport(app=main.app, raise_app_exceptions=False), base_url="http://test"
    ) as ac:
        return sorted({(await ac.get(path)).status_code for path in paths})

counted["codes"] = asyncio.run(serve())
routes = list(declared(main.app.routes))
print(json.dumps({**counted, "declared": len(routes), "unbuilt": sum("_declared" in r.__dict__ for r in routes)}))
"""


def _in_a_fresh_process(code: str, *args: str) -> dict[str, object]:
    out = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", code, *args],
        cwd=_BACKEND,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    result: dict[str, object] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


def test_a_declared_route_holds_what_an_api_route_holds_and_builds_into_one() -> None:
    out = _in_a_fresh_process(_DECLARED)
    assert isinstance(out["declared"], int) and out["declared"] > 300, out
    assert out["unbuilt"] == out["declared"], out
    assert out["fields_missing"] == [], out
    assert out["fields_differ"] == [], out
    assert out["built_differs"] == [], out


def test_the_app_answers_with_the_same_routes_and_documents_the_same_api() -> None:
    declared = _in_a_fresh_process(_ANSWERING, "declared")
    plain = _in_a_fresh_process(_ANSWERING, "plain")
    answering = declared["answering"]
    assert isinstance(answering, list) and len(answering) > 300
    assert isinstance(declared["declared"], int) and declared["declared"] > 300, declared[
        "declared"
    ]
    assert plain["declared"] == 0
    assert answering == plain["answering"]
    assert declared["openapi"] == plain["openapi"]


def test_the_import_builds_almost_no_route_and_serving_them_all_builds_no_declared_one() -> None:
    out = _in_a_fresh_process(_BUILDS)
    assert isinstance(out["declared"], int) and out["declared"] > 300, out
    # The app's own routes and the one router imported before the endpoints.
    assert isinstance(out["import"], int) and out["import"] < 10, out
    # Each answering route built once, from the declared fields; none of the declared ones itself.
    assert isinstance(out["served"], int) and out["served"] >= out["declared"], out
    assert out["unbuilt"] == out["declared"], out
    # Requests answered through the declared routes' own routers build none of them either.
    assert isinstance(out["codes"], list) and 200 in out["codes"], out
