"""The endpoint routers a start does not answer with, imported and included when first needed (#2973).

Importing the endpoint modules was most of `import app.main`, and a router stood in the way after it
too: FastAPI matches the included routers in order and builds the routes of each one it passes, so
the first screen paid for the routers before its own (measured: docs/rules/backend-architecture.md).

`include(router, module, ...)` includes an endpoint module's router at once, as `include_router`
would. Given `later_under`, the path (within the including router) that every route of the module
lies under, it includes an empty placeholder router at that place instead, and the module waits.
`include_the_rest()` imports each waiting module and includes its router into its placeholder with
the arguments given, so every router stands where it was written and is reached through the same
prefix, tags and dependencies: the routes, their dependencies and the OpenAPI document are the same
as with every router included at once (`tests/test_later_routers.py`).

The app includes the rest before it answers a request whose path lies under one of the waiting
paths (`main._BalanceAPI.__call__`): no route of a waiting router can match any other path, so a
request answers as it would with every router there. Also before the OpenAPI document, and between
answers after the start (`main._warm_route_names`), one module at a time.
"""

from __future__ import annotations

import importlib
import sys
import threading
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from fastapi import APIRouter

from app.api.route_once import endpoint_routers


@dataclass(frozen=True)
class _Waiting:
    module: str
    placeholder: APIRouter
    include_arguments: dict[str, Any]
    under: str


class _Placeholder(APIRouter):
    """A waiting router's place, whose filling leaves the routes built above it standing.

    FastAPI's include caches the routes it built under the version of its router, which counts the
    versions of every router included below it; a change anywhere below makes it rebuild them all.
    Filling the placeholders made it build again every route the start had built. The routers
    above a placeholder hold it, not its routes: its own include, which asks its version directly,
    still sees it filled and builds the new routes, so to the routers above
    (which ask it with the `seen` set of their count) it stays unchanged. Two other caches read that
    count from above and so never see the filling either: FastAPI's OpenAPI document, which
    `main._BalanceAPI.openapi` only makes after `include_the_rest()`, and the frontend routes FastAPI
    collects, which no endpoint router declares."""

    def _get_routes_version(self, seen: set[int] | None = None) -> int:
        return super()._get_routes_version() if seen is None else 0


_waiting: list[_Waiting] = []
_waiting_under: tuple[str, ...] = ()
_including = threading.RLock()


def _import(module: str) -> ModuleType:
    """The endpoint module, its router declaring `route_once.DeclaredRoute`s if this imports it."""
    with endpoint_routers():
        return importlib.import_module(module)


def include(
    router: APIRouter, module: str, *, later_under: str | None = None, **include_arguments: Any
) -> None:
    """Include `module`'s router into `router` now, or, with `later_under`, its place now and the
    router when `include_the_rest()` runs. `later_under` must start every route path of the module
    as included (prefix and the router's own prefix), within `router`. `module` is named in full,
    dotted: the PR test selector reads such a string as an import of the module."""
    global _waiting_under
    if later_under is None:
        router.include_router(_import(module).router, **include_arguments)
        return
    if not later_under.startswith("/") or later_under.endswith("/"):
        raise ValueError(f"{module}: a waiting path starts with '/' and does not end with one")
    placeholder = _Placeholder()
    router.include_router(placeholder)
    with _including:
        _waiting.append(_Waiting(module, placeholder, include_arguments, later_under))
        _waiting_under = (*_waiting_under, later_under)


def waiting_under() -> tuple[str, ...]:
    """The paths, within the including router, under which a router still waits; empty once none does."""
    return _waiting_under


def import_one() -> bool:
    """Import the next waiting module not imported yet, without including it; False when none is left."""
    with _including:
        for waiting in _waiting:
            if waiting.module not in sys.modules:
                _import(waiting.module)
                return True
    return False


def include_the_rest() -> bool:
    """Import and include every waiting router, in the order they were written; True if any was."""
    global _waiting_under
    with _including:
        if not _waiting:
            return False
        try:
            while _waiting:
                waiting = _waiting[0]
                waiting.placeholder.include_router(
                    _import(waiting.module).router, **waiting.include_arguments
                )
                # Off the list once included: a module that fails to import leaves itself and the
                # rest waiting, never one included twice.
                _waiting.pop(0)
        finally:
            _waiting_under = tuple(waiting.under for waiting in _waiting)
        return True
