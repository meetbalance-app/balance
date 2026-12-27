"""Each endpoint route built once, where it is included (#2973).

FastAPI builds an `APIRoute` when its decorator runs: the dependency analysis of the endpoint and
the validator of its response model, most of what a route costs. An included router's routes are
built again on first use, each with the include's prefix and dependencies, and only that second
build answers a request. The first was 0.22-0.30 s of every start's import, for 329 routes, and
nothing used it.

A router made while `endpoint_routers()` is held (around the import of the endpoint modules in
`api/v1/router.py`) declares `DeclaredRoute`s instead. One keeps what its decorator said, with the
cheap fields normalised as `APIRoute` normalises them, and leaves the rest until something reads
it. FastAPI's include builds each route it answers with from those fields alone (`from_api_route`),
so at run time nothing reads the rest. A route that is read or served directly still builds in
full on the spot, so it behaves as an `APIRoute` would, only later. A router made before or
after the import is an ordinary one. `tests/test_route_built_once.py` holds every route of the
app to an `APIRoute` built from the same arguments.
"""

from __future__ import annotations

import inspect
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from enum import IntEnum
from typing import Any

import fastapi
from fastapi._compat import lenient_issubclass
from fastapi.datastructures import DefaultPlaceholder
from fastapi.dependencies.utils import (
    _is_async_gen_callable,
    _is_gen_callable,
    get_typed_return_annotation,
)
from fastapi.routing import APIRoute, APIRouter, _validate_form_limits
from starlette.responses import Response
from starlette.routing import compile_path, get_name

#: What `APIRoute.__init__` sets beyond the declared fields: what only a request served by the route
#: itself, or its own build, reads.
LEFT_FOR_LATER = frozenset(
    {
        "unique_id",
        "response_fields",
        "dependant",
        "_embed_body_fields",
        "body_field",
        "is_sse_stream",
        "is_json_stream",
        "response_field",
        "stream_item_field",
        "app",
    }
)

#: The fields `APIRoute.__init__` stores as they are passed.
_AS_DECLARED = (
    "summary",
    "response_description",
    "deprecated",
    "operation_id",
    "response_model_include",
    "response_model_exclude",
    "response_model_by_alias",
    "response_model_exclude_unset",
    "response_model_exclude_defaults",
    "response_model_exclude_none",
    "include_in_schema",
    "response_class",
    "dependency_overrides_provider",
    "callbacks",
    "openapi_extra",
    "generate_unique_id_function",
    "strict_content_type",
    "max_body_size",
)

_SIGNATURE = inspect.signature(APIRoute.__init__)
_BUILD = threading.RLock()


class DeclaredRoute(APIRoute):
    """An `APIRoute` whose costly half is built on first read; see the module docstring."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        if _is_async_gen_callable(endpoint) or _is_gen_callable(endpoint):
            # A streaming route's response model depends on the response class of the include:
            # built in full here, as before.
            super().__init__(path, endpoint, **kwargs)
            return
        bound = _SIGNATURE.bind(self, path, endpoint, **kwargs)
        bound.apply_defaults()
        given = bound.arguments
        self.__dict__["_declared"] = (path, endpoint, kwargs)
        self.path = path
        self.endpoint = endpoint
        self.stream_item_type = None
        for field in _AS_DECLARED:
            setattr(self, field, given[field])
        self.form_limits = _validate_form_limits(given["form_limits"])
        self.tags = given["tags"] or []
        self.responses = given["responses"] or {}
        self.name = get_name(endpoint) if given["name"] is None else given["name"]
        self.path_regex, self.path_format, self.param_convertors = compile_path(path)
        methods = ["GET"] if given["methods"] is None else given["methods"]
        self.methods = {method.upper() for method in methods}
        status_code = given["status_code"]
        self.status_code = int(status_code) if isinstance(status_code, IntEnum) else status_code
        self.dependencies = list(given["dependencies"] or [])
        description = given["description"] or inspect.cleandoc(endpoint.__doc__ or "")
        self.description = description.split("\f")[0].strip()
        response_model = given["response_model"]
        if isinstance(response_model, DefaultPlaceholder):
            return_annotation = get_typed_return_annotation(endpoint)
            response_model = (
                None if lenient_issubclass(return_annotation, Response) else return_annotation
            )
        self.response_model = response_model

    def __getattr__(self, name: str) -> Any:
        if name not in LEFT_FOR_LATER:
            raise AttributeError(name)
        with _BUILD:
            declared = self.__dict__.pop("_declared", None)
            if declared is not None:
                path, endpoint, kwargs = declared
                # With the lists as they are now: a dependency added since the declaration is
                # kept, as the include's build keeps it.
                now = {
                    "dependencies": self.dependencies,
                    "tags": self.tags,
                    "responses": self.responses,
                }
                try:
                    APIRoute.__init__(self, path, endpoint, **{**kwargs, **now})
                except BaseException:
                    self.__dict__["_declared"] = declared
                    raise
        return object.__getattribute__(self, name)


class _EndpointRouter(APIRouter):
    """An `APIRouter` that declares `DeclaredRoute`s unless told another route class."""

    def __init__(
        self, *args: Any, route_class: type[APIRoute] = DeclaredRoute, **kwargs: Any
    ) -> None:
        super().__init__(*args, route_class=route_class, **kwargs)


@contextmanager
def endpoint_routers() -> Iterator[None]:
    """While held, `from fastapi import APIRouter` names the router that declares `DeclaredRoute`s."""
    original = fastapi.APIRouter
    setattr(fastapi, "APIRouter", _EndpointRouter)  # noqa: B010 — mypy refuses a plain assignment to a class name
    try:
        yield
    finally:
        setattr(fastapi, "APIRouter", original)  # noqa: B010 — the same assignment, undone
