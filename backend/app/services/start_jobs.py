"""The start's one-off repairs run once per revision of the job: not at every start (#1528), and
not at every deploy (#1597).

Two jobs the start schedules repair what an earlier release left behind, and after their first pass
there is nothing left for them to do: the memory prune (`category_memory.prune_derived_memory`,
which reads every hand-filed row and every memory row) and the re-sort of the filings from before
the 98 % cut (`automatic_filing.filings_outside_the_cut`, a `json_extract` over every row the engine
filed, then `recategorize_all` over what it finds). Run at every start, the re-sort holds the event
loop for seconds just after a restart, and every dashboard call in that window waits.

WHAT RUNS THEM AGAIN is what can make them necessary again:

* NEW CODE FOR THE JOB: a new cut, a new rule for what supports a memory. Each job has a revision
  (`JOB_REVISIONS`), raised in the commit that gives it work again, and the marker holds the
  revision it ran at, never the version the install reports, which every deploy moves (#1597).
* ANOTHER LEDGER: a database restored from before the jobs ran, or the demo's own. The marker is a
  row in that database's `app_settings`, never a file beside it — the places marker beside the
  database told a restored copy it was done (#1383) — so a restored copy brings the marker it had,
  or none. `settings_store.load_settings_overrides` reads only `DB_MANAGED_KEYS`, so the row never
  becomes a setting.
* A RUN THAT FAILED writes no marker, and the next start runs the job again.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.services.automatic_filing import SHIPPED_RULES_AT_THE_LINE
from app.services.shipped_rules import SHIPPED_RULES

# THE REVISION OF EACH JOB (#1597). Raise a job's number in the commit that gives it work to do
# again (a new cut for the re-sort, a new rule for what supports a memory), and the next start runs
# it once. A deploy that leaves the number alone runs nothing.
JOB_REVISIONS: dict[str, int] = {
    "prune_derived_memory": 1,
    "resort_filings_outside_the_cut": 1,
    # The rules and names a categorisation reset took before #1889 (`main._restore_shipped_categorisation`).
    "restore_shipped_categorisation": 1,
    # Raised by every earlier pattern a shipped rule keeps (`shipped_rules.bring_up_to_date`, #1925).
    "upgrade_shipped_rules": sum(len(rule.earlier) for rule in SHIPPED_RULES),
    # What waited only for the old cut's bank codes (#1914), or for a shipped rule's line, whose keys
    # raise it by themselves (#1925): `main._scheduled_file_what_the_new_cut_files`.
    "file_what_the_new_cut_files": 1 + len(SHIPPED_RULES_AT_THE_LINE),
}


def _revision(job: str) -> str:
    return f"revision {JOB_REVISIONS[job]}"


async def done_for_this_version(session: AsyncSession, job: str) -> bool:
    """Whether ``job`` already ran on this database at its current revision."""
    row = await session.get(AppSetting, f"start_job.{job}")
    return row is not None and row.value == _revision(job)


async def mark_done_for_this_version(session: AsyncSession, job: str) -> None:
    """Record on this database that ``job`` ran at its current revision. Commits."""
    key = f"start_job.{job}"
    row = await session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=_revision(job)))
    else:
        row.value = _revision(job)
    await session.commit()
