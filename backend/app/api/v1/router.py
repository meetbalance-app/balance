from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import require_api_token
from app.api.later_routers import include

# Each endpoint route built once, where it is included below, not also when its decorator runs
# (`route_once`). A router with `later_under` is imported and included at its place when a request
# first needs it, or between answers after the start (`later_routers`): the sign-in, the first
# screen, the mobile dashboard and the budget card read only the others.

api_router = APIRouter()

include(api_router, "app.api.v1.endpoints.auth", prefix="/auth", tags=["auth"])
include(api_router, "app.api.v1.endpoints.sync", prefix="/sync", tags=["sync"])
# The bank connection for the US and Canada, with the reader's own setup token (#1795).
include(
    api_router,
    "app.api.v1.endpoints.simplefin",
    prefix="/simplefin",
    tags=["simplefin"],
    later_under="/simplefin",
)
include(api_router, "app.api.v1.endpoints.accounts", prefix="/accounts", tags=["accounts"])
include(
    api_router, "app.api.v1.endpoints.transactions", prefix="/transactions", tags=["transactions"]
)
# A statement imported twice: the stored count, the repair, the undo — see endpoints/duplicate_import.py.
include(
    api_router,
    "app.api.v1.endpoints.duplicate_import",
    prefix="/duplicate-import",
    tags=["duplicate-import"],
    later_under="/duplicate-import",
)
include(
    api_router,
    "app.api.v1.endpoints.waitlist",
    prefix="/waitlist",
    tags=["waitlist"],
    later_under="/waitlist",
)
include(
    api_router,
    "app.api.v1.endpoints.founding",
    prefix="/founding",
    tags=["founding"],
    later_under="/founding",
)
include(
    api_router, "app.api.v1.endpoints.attachments", prefix="/transactions", tags=["attachments"]
)
include(
    api_router,
    "app.api.v1.endpoints.transfer_candidates",
    prefix="/transactions",
    tags=["transactions"],
)
include(
    api_router, "app.api.v1.endpoints.import_runs", prefix="/transactions", tags=["transactions"]
)
# Old imports keyed from their original file, at the duplicates screen (#1546) — see endpoints/source_keys.py.
include(
    api_router, "app.api.v1.endpoints.source_keys", prefix="/transactions", tags=["transactions"]
)
# The list's tags and its balance corrections (#1077) — reads, beside the guarded list itself.
include(
    api_router,
    "app.api.v1.endpoints.transaction_list_extras",
    prefix="/transactions",
    tags=["transactions"],
)
include(
    api_router,
    "app.api.v1.endpoints.investments",
    prefix="/investments",
    tags=["investments"],
)
include(api_router, "app.api.v1.endpoints.assets", prefix="/assets", tags=["assets"])
include(
    api_router,
    "app.api.v1.endpoints.crypto",
    prefix="/crypto/wallets",
    tags=["crypto"],
    later_under="/crypto/wallets",
)
include(api_router, "app.api.v1.endpoints.categories", prefix="/categories", tags=["categories"])
include(
    api_router,
    "app.api.v1.endpoints.counterparties",
    prefix="/counterparties",
    tags=["counterparties"],
    later_under="/counterparties",
)
include(api_router, "app.api.v1.endpoints.questions", prefix="/questions", tags=["questions"])
include(api_router, "app.api.v1.endpoints.budgets")
include(
    api_router,
    "app.api.v1.endpoints.categorization",
    prefix="/categorization",
    tags=["categorization"],
    later_under="/categorization",
)
include(
    api_router, "app.api.v1.endpoints.rules", prefix="/rules", tags=["rules"], later_under="/rules"
)
include(
    api_router,
    "app.api.v1.endpoints.reports",
    prefix="/reports",
    tags=["reports"],
    later_under="/reports",
)
# The Insights page, one calendar month per request — see endpoints/insights_page.py.
include(
    api_router,
    "app.api.v1.endpoints.insights_page",
    prefix="/insights",
    tags=["insights"],
    later_under="/insights",
)
include(api_router, "app.api.v1.endpoints.dashboard", prefix="/dashboard", tags=["dashboard"])
# The first screen's reads in one request (#2696): each part dispatched to its own route above.
include(api_router, "app.api.v1.endpoints.first_screen", prefix="/first-screen", tags=["dashboard"])
include(
    api_router,
    "app.api.v1.endpoints.assistant",
    prefix="/assistant",
    tags=["assistant"],
    later_under="/assistant",
)
include(api_router, "app.api.v1.endpoints.milestones", later_under="/milestones")
include(api_router, "app.api.v1.endpoints.preferences", tags=["preferences"])
include(
    api_router,
    "app.api.v1.endpoints.notifications",
    prefix="/notifications",
    tags=["notifications"],
    later_under="/notifications",
)
# The long jobs, started and polled rather than waited on — see endpoints/tasks.py.
include(
    api_router, "app.api.v1.endpoints.tasks", prefix="/tasks", tags=["tasks"], later_under="/tasks"
)
# One row per thing that happened, read with four filters — see endpoints/activity.py.
include(api_router, "app.api.v1.endpoints.activity", prefix="/activity", tags=["activity"])
# The tester's label screen and the anonymised export beside it (#1562, #1563) — see endpoints/tester.py.
include(
    api_router,
    "app.api.v1.endpoints.tester",
    prefix="/tester",
    tags=["tester"],
    later_under="/tester",
)
include(
    api_router,
    "app.api.v1.endpoints.api_keys",
    dependencies=[Depends(require_api_token)],
    later_under="/apikeys",
)
include(
    api_router,
    "app.api.v1.endpoints.system",
    prefix="/system",
    tags=["system"],
    dependencies=[Depends(require_api_token)],
)
# The installation's country and timezone (#1799), behind the gate of the system settings.
include(
    api_router,
    "app.api.v1.endpoints.region",
    prefix="/region",
    tags=["region"],
    dependencies=[Depends(require_api_token)],
)
# What the installer chose — proxy or direct, who does HTTPS, the passkey name (#1814): a read of
# its own beside system.py, behind the same gate.
include(
    api_router,
    "app.api.v1.endpoints.system_connection",
    prefix="/system",
    tags=["system"],
    dependencies=[Depends(require_api_token)],
)
# A cloud tenant's two routes (#2208): the waker's background status, the erase request.
include(
    api_router,
    "app.api.v1.endpoints.cloud",
    prefix="/cloud",
    tags=["cloud"],
    dependencies=[Depends(require_api_token)],
    later_under="/cloud",
)
# The owner's waitlist screen (#2080): behind the same gate, never under the prefixes the landing forwards.
include(
    api_router,
    "app.api.v1.endpoints.waitlist_admin",
    prefix="/system/waitlist",
    tags=["waitlist"],
    dependencies=[Depends(require_api_token)],
    later_under="/system/waitlist",
)
