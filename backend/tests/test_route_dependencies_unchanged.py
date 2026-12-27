"""Every route the app serves keeps the dependencies it had: the gate, the session, the API token (#2973).

The start work of #2973 moves when routes are built and when routers are included, never what a
route requires. This holds that down for every route the app serves, after the routers a start
leaves waiting are included: its methods and path, and every callable in its dependency tree (the
`/api/v1` session gate, `require_user`, the API token of the system routes, each scope a security
dependency asks), as a set of names, against the list in `fixtures/route_dependencies.json`. It reads
dependencies only: middlewares (the body gate, the bearer on `/metrics`), mounts, dependency overrides
and the arguments a dependency factory was given are outside it.

A route added, removed or given another dependency is a red test that names it. When that change is
the intent, write the list again (outside `backend/`, which the suite keeps clean), copy it over the
fixture and read its diff in the pull request:

    BALANCE_WRITE_ROUTE_DEPENDENCIES=/tmp/routes.json uv run pytest tests/test_route_dependencies_unchanged.py -q
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.api import later_routers
from app.main import app

_FIXTURE = Path(__file__).parent / "fixtures" / "route_dependencies.json"


def _name(call: Any) -> str:
    module = getattr(call, "__module__", None) or type(call).__module__
    qualname = getattr(call, "__qualname__", None) or type(call).__qualname__
    return f"{module}.{qualname}"


def _tree(dependant: Dependant) -> list[str]:
    """Each callable in the tree once, with the security scopes it is asked with, sorted."""
    found: set[str] = set()
    stack = [dependant]
    while stack:
        node = stack.pop()
        if node.call is not None:
            scopes = ",".join(sorted(node.own_oauth_scopes or ()))
            found.add(_name(node.call) + (f"[{scopes}]" if scopes else ""))
        stack.extend(node.dependencies)
    return sorted(found)


def _served() -> dict[str, list[str]]:
    later_routers.include_the_rest()
    served: dict[str, list[str]] = {}

    def add(methods: Any, path: str, dependant: Dependant | None) -> None:
        key = f"{','.join(sorted(methods or ()))} {path}"
        assert key not in served, f"two routes answer {key}"
        served[key] = _tree(dependant) if dependant is not None else []

    for route in app.routes:
        if isinstance(route, APIRoute):
            add(route.methods, route.path, route.dependant)
        elif hasattr(route, "effective_route_contexts"):
            for context in route.effective_route_contexts():
                add(
                    getattr(context, "methods", None),
                    context.path,
                    getattr(context, "dependant", None),
                )
    return dict(sorted(served.items()))


def test_every_route_keeps_its_dependencies() -> None:
    served = _served()
    assert len(served) > 300, "the walk found too few routes to be reading the real app"
    written = os.environ.get("BALANCE_WRITE_ROUTE_DEPENDENCIES")
    if written:
        Path(written).write_text(json.dumps(served, indent=1) + "\n")
    expected: dict[str, list[str]] = json.loads(_FIXTURE.read_text())
    assert _differences(served, expected) == {}


def _differences(served: dict[str, list[str]], expected: dict[str, list[str]]) -> dict[str, Any]:
    added = sorted(set(served) - set(expected))
    gone = sorted(set(expected) - set(served))
    changed = sorted(key for key in set(served) & set(expected) if served[key] != expected[key])
    if not (added or gone or changed):
        return {}
    return {
        "added": added,
        "gone": gone,
        "changed": {key: {"now": served[key], "was": expected[key]} for key in changed},
    }


def test_a_dependency_gone_from_one_route_is_named() -> None:
    """Shown able to fail: the API token taken off one system route is reported for that route alone."""
    served = _served()
    key = next(key for key, deps in served.items() if key.endswith(" /api/v1/region"))
    weakened = {
        **served,
        key: [dep for dep in served[key] if dep != "app.api.deps.require_api_token"],
    }
    assert weakened[key] != served[key]
    assert _differences(weakened, served) == {
        "added": [],
        "gone": [],
        "changed": {key: {"now": weakened[key], "was": served[key]}},
    }


def test_the_list_names_the_gates() -> None:
    """The list is read from the app, not written empty: the session gate and the API token are in it."""
    expected: dict[str, list[str]] = json.loads(_FIXTURE.read_text())
    assert "app.api.deps.enforce_auth" in expected["GET /api/v1/dashboard/summary"]
    assert "app.api.deps.require_user" in expected["GET /api/v1/first-screen"]
    assert any(
        "app.api.deps.require_api_token" in deps
        for key, deps in expected.items()
        if key.endswith("/api/v1/system/config")
    )
