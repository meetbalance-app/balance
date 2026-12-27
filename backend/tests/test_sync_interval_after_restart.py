"""The sync interval chosen in Settings holds after a restart (#1630).

`SYNC_INTERVAL_HOURS` is DB-managed: Settings stores it in `app_settings`, and the start loads those
rows into the override layer that `get_settings()` reads. `app.main` also holds `settings`, one
object built when the module is imported, from `.env` and the defaults alone, and the scheduler was
built from that object. So with no key in `.env` and 24 hours chosen in Settings, every restart put
the job back on six hours while the panel, which asks `get_settings()`, said 24. A change made
while the backend ran never showed it: the config PUT reschedules the running job from
`get_settings()` (`reschedule_sync_job`), and only the next start undid it.

The registration is reachable only through the lifespan, which no test runs, so the start is read
from its source, the way `test_sync_demo_gating.py` reads the bank jobs. But the value is measured,
not the spelling of the line: each expression the sync job takes its interval from is found in the
lifespan's syntax tree and evaluated in `app.main`'s own namespace, after a stored value has been
loaded the way the start loads it.
"""

from __future__ import annotations

import ast
import inspect

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.config import apply_db_overrides, get_settings
from app.models.app_setting import AppSetting
from app.services.settings_store import DB_MANAGED_KEYS, load_settings_overrides


def _lifespan() -> ast.AsyncFunctionDef:
    return next(
        node
        for node in ast.walk(ast.parse(inspect.getsource(main)))
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan"
    )


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    """Every call in `tree` to a function or a method called `name`."""
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and name in (getattr(node.func, "id", None), getattr(node.func, "attr", None))
    ]


def _interval_read(lifespan: ast.AsyncFunctionDef, use: str) -> ast.expr:
    """The expression one use of the sync interval evaluates. A name the lifespan assigns once
    stands for what was assigned to it, so the read is found where the value is taken."""
    if use == "trigger":
        (registration,) = [
            call
            for call in _calls(lifespan, "add_job")
            if any(
                kw.arg == "id"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value == "sync_all_accounts"
                for kw in call.keywords
            )
        ]
        trigger = next(kw.value for kw in registration.keywords if kw.arg == "trigger")
        assert isinstance(trigger, ast.Call)
        expr = next(kw.value for kw in trigger.keywords if kw.arg == "hours")
    elif use == "first_run":
        (call,) = _calls(lifespan, "_sync_first_run_from_ledger")
        expr = call.args[0]
    else:
        (call,) = _calls(lifespan, "interval_phase_seconds")
        expr = call.args[1]
    if isinstance(expr, ast.Name):
        name = expr.id
        assigned = [
            node.value
            for node in ast.walk(lifespan)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
        ]
        if len(assigned) == 1:
            return assigned[0]
    return expr


@pytest.mark.asyncio
@pytest.mark.parametrize("use", ["trigger", "first_run", "phase"])
async def test_a_restart_builds_the_sync_job_on_the_interval_chosen_in_settings(
    db_session: AsyncSession, use: str
) -> None:
    """The issue's case: no key in `.env`, so six hours; 24 chosen in Settings; a restart. What the
    start hands the trigger, the first run from the ledger (#1112) and the instance's phase is 24,
    and it is read after the start loads the stored rows, not before."""
    lifespan = _lifespan()
    read = _interval_read(lifespan, use)
    (load,) = _calls(lifespan, "load_settings_overrides")
    db_session.add(AppSetting(key="SYNC_INTERVAL_HOURS", value="24"))
    await db_session.commit()
    try:
        await load_settings_overrides(db_session)
        # The two sources disagree here, or this test could not tell them apart.
        assert get_settings().SYNC_INTERVAL_HOURS == 24
        assert main.settings.SYNC_INTERVAL_HOURS == 6

        assert eval(compile(ast.Expression(read), "<lifespan>", "eval"), vars(main)) == 24
        assert read.lineno > load.lineno
    finally:
        apply_db_overrides({})


def test_after_the_load_the_start_reads_no_db_managed_key_off_the_import_time_object() -> None:
    """Only the sync interval was read there; the rule covers every DB-managed key and every read,
    the start-up log line included, so the next key the start reads cannot repeat this."""
    lifespan = _lifespan()
    (load,) = _calls(lifespan, "load_settings_overrides")

    stale = sorted(
        {
            node.attr
            for node in ast.walk(lifespan)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "settings"
            and node.attr in DB_MANAGED_KEYS
            and node.lineno > load.lineno
        }
    )

    assert stale == []
