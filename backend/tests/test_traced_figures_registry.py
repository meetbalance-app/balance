"""Phase-3 auditable-numbers (design Part 3): the trace-enforcement gate.

Enforces the two mechanical invariants of the programme across ALL traced figures at once, plus a
ratchet — see ``app.schemas.traced_figures`` for the honest scope (attachment + reconciliation, NOT
formula-correctness; a grow-mode ratchet, NOT a hard "every money figure must be traced" gate):

  * attachment/registration — every ``*_trace`` field that ships is a registered figure;
  * reconciliation — every trace a traced endpoint emits reproduces the number it ships with;
  * ratchet — the count of present traced figures never drops below the floor.
"""
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.figure_trace import DerivationTrace, FigureTrace
from app.schemas.traced_figures import (
    PERIOD_SCOPES,
    TRACED_FIGURE_FLOOR,
    TRACED_FIGURES,
    discover_trace_fields,
    expected_figures,
)


def test_every_present_trace_field_is_registered():
    """Attachment ratchet: a ``*_trace`` field cannot ship without a registry entry (same kind)."""
    registered = {(tf.response_model, tf.field_name): tf.kind for tf in TRACED_FIGURES.values()}
    discovered = discover_trace_fields()
    unregistered = {key: kind for key, kind in discovered.items() if key not in registered}
    assert not unregistered, f"trace fields shipped without a TRACED_FIGURES entry: {unregistered}"
    # Registered kind must match how the field is actually typed (additive vs derivation).
    for key, kind in discovered.items():
        assert registered[key] == kind, f"{key} registered as {registered[key]} but typed {kind}"


def test_floor_holds_and_registry_is_well_formed():
    """Ratchet floor + registry sanity (unique ids, non-empty specs, known kinds)."""
    assert len(discover_trace_fields()) >= TRACED_FIGURE_FLOOR
    figure_ids = [tf.figure_id for tf in TRACED_FIGURES.values()]
    assert len(figure_ids) == len(set(figure_ids))  # ids are unique
    for tf in TRACED_FIGURES.values():
        assert tf.figure_id and tf.spec_version
        assert tf.kind in {"additive", "derivation"}
        # A typo here would silently drop the figure out of every expected set, which is the
        # exact blindness period_scope was added to remove.
        assert tf.period_scope in PERIOD_SCOPES, f"{tf.figure_id}: {tf.period_scope}"


def test_the_one_backend_only_figure_is_marked_and_no_other():
    """#893: `monthly_burn` is computed, traced and shown by nothing — on purpose, the designer's
    ruling of 20 September 2026 — and the registry says so, so a sweep of 'every shown figure has a
    grip' leaves it out on record. Every other figure is shown, and a second `shown=False` is a
    decision to record here, not a default to drift into."""
    unshown = sorted(tf.figure_id for tf in TRACED_FIGURES.values() if not tf.shown)
    assert unshown == ["dashboard.monthly_burn"], unshown


def test_response_models_allowlist_covers_every_schema_with_a_trace_field():
    """Superset guard for the scan surface (#173): ``response_models()`` is a hardcoded
    allowlist, so a NEW schema carrying a trace-typed field would be invisible to the attachment
    sweep above. Import every ``app.schemas`` module, walk all BaseModel subclasses, and require
    each one with a trace field to be in the allowlist."""
    import importlib
    import pkgutil

    from pydantic import BaseModel

    import app.schemas as schemas_pkg
    from app.schemas.traced_figures import _trace_kind, response_models

    for mod in pkgutil.iter_modules(schemas_pkg.__path__):
        importlib.import_module(f"app.schemas.{mod.name}")

    def all_subclasses(cls: type) -> Iterator[type]:
        for sub in cls.__subclasses__():
            yield sub
            yield from all_subclasses(sub)

    allowlisted = set(response_models())
    offenders = sorted(
        f"{model.__module__}.{model.__name__}.{field_name}"
        for model in set(all_subclasses(BaseModel))
        if model.__module__.startswith("app.schemas.") and model not in allowlisted
        for field_name, field in model.model_fields.items()
        if _trace_kind(field.annotation) is not None
    )
    assert not offenders, (
        "schemas carry a trace-typed field but are missing from "
        f"traced_figures.response_models(): {offenders}"
    )


def _find_traces(node: Any) -> Iterator[dict]:
    """Yield every trace-shaped dict anywhere in a JSON response body."""
    if isinstance(node, dict):
        if "figure_id" in node and "result" in node and ("steps" in node or "operation" in node):
            yield node
        for value in node.values():
            yield from _find_traces(value)
    elif isinstance(node, list):
        for item in node:
            yield from _find_traces(item)


def _assert_consistent(trace: dict) -> None:
    """A trace reproduces the number it ships with (additive reconciles / derivation recomputes)."""
    if "operation" in trace:
        assert DerivationTrace.model_validate(trace).recomputes(), trace["figure_id"]
    else:
        assert FigureTrace.model_validate(trace).reconciles(), trace["figure_id"]


@pytest.mark.asyncio
async def test_all_emitted_traces_reconcile_and_are_registered(
    client: AsyncClient, db_session: AsyncSession
):
    """Reconciliation + attachment, swept over TWO periods against an EXACT expected set.

    Two things changed here, and both close the same hole. The sweep used to run one round over
    the current month and assert a COUNT (`>= floor - 1`). A count cannot see a figure that
    emits live and breaks on a historical read — net worth is exactly that shape, since its
    trace is computed for the live headline only — and it cannot see one figure disappearing
    while another appears. The expected set now comes from the registry's period_scope, and the
    assertion is set EQUALITY per round, so a figure that stops emitting names itself.
    """
    account = Account(
        id="acc_registry_sweep", iban="NL00REGISTRY001", name="Sweep", balance=1000.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    today = today_local()
    this_month_start = today.replace(day=1)
    prev_month_end = this_month_start - timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)
    # One expense in each month: the historical round needs real figures of its own, or it would
    # pass on emptiness rather than on the traces reconciling.
    for row_id, day in (("reg_sweep_exp", this_month_start), ("reg_sweep_prev", prev_month_start)):
        db_session.add(
            Transaction(id=row_id, account_id=account.id, booking_date=day,
                        amount=-90.0, currency="EUR", category_id="cat_groceries",
                        is_internal_transfer=False),
        )
    await db_session.commit()

    periods = {
        "current": {"from_date": this_month_start.isoformat(), "to_date": today.isoformat()},
        "historical": {"from_date": prev_month_start.isoformat(),
                       "to_date": prev_month_end.isoformat()},
    }
    endpoints = [
        ("/api/v1/dashboard/summary", True),
        ("/api/v1/dashboard/categories", True),
        ("/api/v1/dashboard/safe-to-spend", False),
        ("/api/v1/dashboard/forecast", False),
        ("/api/v1/budgets/envelopes", False),
        # close-preview is a GET (no mutation) so it is safe to sweep; its two totals reconcile too.
        ("/api/v1/budgets/envelopes/close-preview", None),
        ("/api/v1/dashboard/financial-health", True),
    ]

    for period_name, period in periods.items():
        seen: set[str] = set()
        bodies: dict[str, Any] = {}
        for path, takes_period in endpoints:
            if takes_period is None:
                params: dict[str, str] | None = {"month_key": today.strftime("%Y-%m")}
            else:
                params = period if takes_period else None
            body = bodies[path] = (await client.get(path, params=params)).json()
            for trace in _find_traces(body):
                _assert_consistent(trace)
                assert trace["figure_id"] in TRACED_FIGURES, (
                    f"emitted unregistered figure {trace['figure_id']}"
                )
                seen.add(trace["figure_id"])

        expected = expected_figures(period_name)
        assert seen == expected, (
            f"{period_name} round: missing {sorted(expected - seen)}, "
            f"unexpected {sorted(seen - expected)}"
        )

        # The totals tie out to each other where they overlap, and to the one expense of the
        # period: 90.00 in groceries, nothing uncategorised. A trace reconciles to its own figure,
        # so a figure off by itself — the breakdown reading the KPI twice, 90 categorised and 90
        # "uncategorised" — reconciled and passed; this read `MONEY_EPSILON > 0` (#1726).
        summary = bodies["/api/v1/dashboard/summary"]
        breakdown = bodies["/api/v1/dashboard/categories"]
        assert summary["total_expenses_month"] == pytest.approx(90.0, abs=MONEY_EPSILON)
        assert breakdown["grand_total"] == pytest.approx(90.0, abs=MONEY_EPSILON)
        assert breakdown["uncategorized_total"] == pytest.approx(0.0, abs=MONEY_EPSILON)
        assert breakdown["total_spend"] == pytest.approx(
            summary["total_expenses_month"], abs=MONEY_EPSILON
        ), period_name
