"""Mechanical doc-claim guards.

- The open (no-session) route prefixes documented in docs/rules/security.md must equal
  the code's _OPEN_AUTH_PREFIXES — this class regressed twice before (N5, /founding).
- The consent-duration figures in the UI copy (en.json) must equal the validity the code
  actually requests from Enable Banking. Enforced: the copy was corrected to 90 days, so
  the strict xfail this carried was removed. Any future drift now fails outright.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

from app.api.deps import _OPEN_AUTH_PREFIXES

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


def test_open_auth_prefixes_match_security_doc() -> None:
    doc = (REPO_ROOT / "docs" / "rules" / "security.md").read_text(encoding="utf-8")
    # The doc lists the open prefixes as backticked route tokens like `/auth/setup*`.
    documented = {
        "/api/v1" + token.rstrip("*")
        for token in re.findall(r"`(/(?:auth|sync|waitlist|founding)[^`]*)`", doc)
    }
    in_code = set(_OPEN_AUTH_PREFIXES)
    assert documented == in_code, (
        "docs/rules/security.md's open-route list has drifted from "
        f"deps._OPEN_AUTH_PREFIXES.\n  documented-only: {sorted(documented - in_code)}\n"
        f"  code-only: {sorted(in_code - documented)}"
    )


def test_security_policy_names_the_open_routes() -> None:
    # #1731: SECURITY.md said every /api/v1 route needs a session or the machine token, while
    # deps.py serves a list of routes with neither. The policy names that list, prefix by prefix.
    doc = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    documented = {token.rstrip("*") for token in re.findall(r"`(/api/v1/[^`]*)`", doc)}
    missing = sorted(set(_OPEN_AUTH_PREFIXES) - documented)
    assert not missing, f"SECURITY.md does not name these open routes: {missing}"


def test_consent_days_copy_matches_code() -> None:
    source = (BACKEND_DIR / "app" / "services" / "enable_banking.py").read_text(
        encoding="utf-8"
    )
    # The figure the code asks when the bank does not say what it grants (#1038): the copy states
    # that default; the bank's own maximum, asked first, is the bank's to state.
    match = re.search(r"DEFAULT_CONSENT_DAYS\s*=\s*(\d+)", source)
    assert match, "DEFAULT_CONSENT_DAYS not found in enable_banking.py"
    valid_days = match.group(1)

    en = json.loads(
        (REPO_ROOT / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8")
    )

    # EVERY STRING, NOT TWO NAMED ONES. This read `settings.sessions.description` and
    # `mobile.banksIntro` by key, and on 5 September 2026 the first was deleted along with the
    # screen it belonged to — so the test died on a `KeyError` rather than on the claim it exists
    # to check. A named key is a test that rots the moment the copy moves; the question is "does
    # any sentence in this app state a consent duration the code does not request", and that
    # question is asked of all of them.
    #
    # The pattern stays narrow on purpose. "2 days before", "within 7 days" and "{count} of 7 days"
    # are durations too, and none of them is a consent — matching those would make this fire on
    # copy it knows nothing about.
    def _strings(node: object) -> list[str]:
        if isinstance(node, str):
            return [node]
        if isinstance(node, dict):
            return [s for child in node.values() for s in _strings(child)]
        return []

    checked = 0
    for text in _strings(en):
        day_figures = set(re.findall(r"(\d+)-day|valid for (\d+) days", text))
        flattened = {d for pair in day_figures for d in pair if d}
        if not flattened:
            continue
        checked += 1
        assert flattened <= {valid_days, "90"}, (
            f"UI copy mentions consent duration(s) {sorted(flattened)} but the code "
            f"requests {valid_days} days: {text!r}"
        )
    assert checked, (
        "no UI string states a consent duration any more. Either the copy moved and this pattern "
        "no longer reaches it, or the app stopped telling readers how long a bank link lasts."
    )


def test_period_figures_are_described_at_the_latest_rate() -> None:
    # #1729: income and expenses fold a whole period through ONE map of quotes, the latest ECB ones
    # `fx.load_quotes` holds — never a rate per booking day. Their definitions said "the day's rate".
    from app.services.cashflow import compute_cashflow_in_base

    parameters = inspect.signature(compute_cashflow_in_base).parameters
    assert "quotes" in parameters
    assert not {"day", "on", "as_of"} & set(parameters)
    en = json.loads(
        (REPO_ROOT / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8")
    )
    for spec in ("expenses_v1", "income_v1"):
        definition = en["figures"]["def"][spec]["definition"]
        assert "day's rate" not in definition, f"{spec}: {definition}"
        assert "latest ECB rate" in definition, f"{spec}: {definition}"


def test_value_eur_is_described_in_the_investments_currency() -> None:
    # #1729: a snapshot's `value_eur` is stored and read in the investment's own currency
    # (`investments._promote` copies it into `current_value`; `net_worth_history` reads it in the
    # holding's currency). Its API description said EUR. The field is `value` since #1850.
    from app.schemas.investment import (
        InvestmentSnapshotCreate,
        InvestmentSnapshotRead,
        InvestmentSnapshotUpdate,
    )

    for model in (InvestmentSnapshotRead, InvestmentSnapshotCreate, InvestmentSnapshotUpdate):
        description = model.model_fields["value"].description or ""
        assert "EUR" not in description, f"{model.__name__}: {description}"
        assert "investment's currency" in description, f"{model.__name__}: {description}"


# The name the help gives each Settings topic `registry.ts` locks in the demo (#1783). A topic
# locked there and missing here fails: name it in the help's demo paragraph, then here.
_DEMO_LOCKED_IN_THE_HELP = {
    "enable-banking": "bank connections",
    "simplefin": "simplefin",
    "sync": "sync",
    "salary-cycle": "salary cycle",
    "crypto": "crypto wallets",
    "notifications": "notifications",
    "notification-channels": "channels",
    "app-lock": "app lock",
    "api-keys": "api keys",
    "sessions": "devices and sessions",
    "assistant": "copilot",
    "region": "country and time zone",
    "system": "system",
    "integrations": "external services",
    "trusted-proxies": "reverse proxy",
    "logs": "activity log",
}


def test_the_help_names_every_topic_locked_in_the_demo() -> None:
    # #1783: the help named six of the fourteen locked topics, and said the endpoints under the
    # blur answer the demo as they answer anyone, which #1636 ended.
    registry = (REPO_ROOT / "frontend/src/components/settings/registry.ts").read_text(encoding="utf-8")
    locked = {
        topic
        for topic, body in re.findall(r'id: "([a-z-]+)",(.*?)(?=\n  \{|\n\];)', registry, re.S)
        if "demoLocked: true" in body
    }
    assert locked, "no demo-locked topic read from registry.ts: the pattern no longer fits it"
    help_page = (REPO_ROOT / "docs/help/what-balance-does.md").read_text(encoding="utf-8")
    paragraph = next(p for p in help_page.split("\n\n") if "Not available in demo" in p).lower()
    assert sorted(locked - set(_DEMO_LOCKED_IN_THE_HELP)) == [], "locked with no name in the help"
    unnamed = sorted(t for t in locked if _DEMO_LOCKED_IN_THE_HELP[t] not in paragraph)
    assert unnamed == [], f"the help's demo paragraph does not name: {unnamed}"
    assert "refuses" in paragraph and "not there at all" in paragraph, paragraph


def test_the_help_says_what_the_retrain_gate_counts() -> None:
    # #1790: since #1780 the gate counts transactions, each once however often it was corrected,
    # and only those the model trains on. The help said "20 or more corrections", which a row
    # corrected twice made two of.
    from app.services.categorization_ml import RETRAIN_MIN_NEW_FEEDBACK, retrain_if_new_feedback

    gate = inspect.getsource(retrain_if_new_feedback)
    assert "func.distinct(CategorizationFeedback.transaction_id)" in gate, "the gate counts otherwise"
    assert ".where(*_TRAINING_ROWS)" in gate, "the gate reads other rows than the training"
    help_page = (REPO_ROOT / "docs/help/how-balance-learns.md").read_text(encoding="utf-8")
    line = next(line for line in help_page.splitlines() if line.startswith("- After a sync"))
    assert f"{RETRAIN_MIN_NEW_FEEDBACK} or more of the transactions it trains on" in line, line
    assert "counts once" in line, line


def test_the_help_names_only_the_retrain_triggers_the_code_has() -> None:
    # #1794: the list opened with "After every 20 corrections", a trigger nothing runs. The rule of
    # 20 is read by the sync's post-phase and the Sunday job; Re-sort and a bulk assign of five or
    # more retrain without it. Each bullet here names one of those four, and each is in the code.
    from app.api.v1.endpoints import tasks, transactions
    from app.services import categorization_ml

    help_page = (REPO_ROOT / "docs/help/how-balance-learns.md").read_text(encoding="utf-8")
    listed = help_page.split("**When it retrains.**", 1)[1].split("\n\n")[1]
    bullets = [line for line in listed.splitlines() if line.startswith("- ")]
    assert [b.split(",")[0] for b in bullets] == [
        "- After a sync",
        "- Every Sunday at 05:00",
        "- As the second step of **Re-sort**",
        "- After one answer on **Questions** — or a bulk assign in the transaction list — filed five or more transactions",
    ], bullets

    sync_source = (BACKEND_DIR / "app/services/sync_service.py").read_text(encoding="utf-8")
    assert "await retrain_if_new_feedback(session)" in sync_source, "the sync's post-phase gate"
    main_source = (BACKEND_DIR / "app/main.py").read_text(encoding="utf-8")
    assert re.search(r'_scheduled_ml_retrain,\s*trigger=_cron\(5, 0, day_of_week="sun"\)', main_source)
    assert "retrain_model(session)" in inspect.getsource(tasks), "Re-sort retrains"
    assert transactions._BULK_RETRAIN_MIN_CORRECTIONS == 5
    assert transactions._BULK_RETRAIN_MIN_INTERVAL_S == 15 * 60
    # "Before there is a model every correction counts": the gate reads no cut-off without one.
    gate = inspect.getsource(categorization_ml.retrain_if_new_feedback)
    assert "cutoff: datetime | None = None" in gate and "if cutoff is not None:" in gate, gate
    assert "every correction counts" in bullets[0], bullets[0]
