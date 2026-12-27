"""Every place in the schema that holds a category id — one list (#1357).

WHY ONE LIST. A writer that keeps its own misses some: a repoint that skips the parts inside
`transactions.splits` or the saved report filters leaves them pointing at a category that no longer
exists, and a hard delete that checks some of the places lets the rest dangle (or, for a merchant's
NOT NULL column under a SET NULL key, fail on the database). The hard delete reads this list, and
`tests/test_category_holders_are_all_listed.py` walks the models and refuses a category column, a
JSON column or a Text column that is on neither side of it.

WHAT "BLOCKS" MEANS. A holder that blocks makes a hard delete answer 409 while it still points at
the category: the reader moves it first. A holder that does not block either belongs to the
category and goes with it (its envelopes, its memory rows — CASCADE) or is a record of the past
that its key sets to NULL (which category a decision chose, what a correction replaced).

TEXT, AND ONE FILE (#1587). Three places keep an id where the walk cannot see one: the forecast's
income categories (`app_settings`, a comma-separated list), the picker's recent categories and the
Insights row (`reader_preferences`, JSON arrays in a Text column), and the external model's answers
(`model_proposals.json`, beside the database). None blocks; a hard delete takes the id out of each,
`release_category` in its transaction and `model_answers.forget_category` after it. Left in, the
first would make the forecast count no income once every chosen category is gone, and the last would
veto the engine's filing on the word of a deleted category.

A MIGRATION DOES NOT IMPORT THIS. A migration is frozen at the schema it was written for, so each
one that repoints carries its own copy of the list as it stood then; this module is the list as it
stands now.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import column as sa_column
from sqlalchemy import select
from sqlalchemy import table as sa_table
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.expression import ColumnClause

from app.core.config import get_settings
from app.models.app_setting import AppSetting
from app.models.reader_preference import ReaderPreference


@dataclass(frozen=True)
class ColumnHolder:
    table: str
    column: str
    #: True: a hard delete waits until this column no longer points at the category.
    blocks_hard_delete: bool
    #: What the reader is told to do when it blocks.
    detail: str = ""


@dataclass(frozen=True)
class JsonHolder:
    table: str
    column: str
    blocks_hard_delete: bool
    detail: str = ""


COLUMN_HOLDERS: tuple[ColumnHolder, ...] = (
    ColumnHolder("transactions", "category_id", True,
                 "Category is still linked to transactions. "
                 "Use soft-delete (archive) or re-categorize transactions first."),
    # What "Back to automatic" returns a row to; a dead id there would come back on the row.
    ColumnHolder("transactions", "default_category_id", True,
                 "Category is still the automatic filing of one or more transactions. "
                 "Re-sort them first."),
    ColumnHolder("rules", "category_id", True,
                 "Category is still referenced by one or more rules. "
                 "Update or delete those rules first."),
    # NOT NULL under a SET NULL key: deleting the category under a merchant fails on the database.
    ColumnHolder("merchants", "category_id", True,
                 "Category is still the category of one or more merchants. Move them first."),
    # No foreign key at all: a delete would leave the alias filing into a category that is gone.
    ColumnHolder("merchant_aliases", "category_id", True,
                 "Category is still the category of one or more merchant names. Move them first."),
    # RESTRICT: the database refuses the delete while a correction names it as the answer.
    ColumnHolder("categorization_feedback", "corrected_category_id", True,
                 "Category is the answer of one or more corrections you made. "
                 "Archive it instead."),
    # The category's own rows: they go with it (CASCADE).
    ColumnHolder("budget_envelopes", "category_id", False),
    ColumnHolder("category_memory", "category_id", False),
    # A record of the past: its key sets it to NULL.
    ColumnHolder("categorization_decisions", "chosen_category_id", False),
    ColumnHolder("categorization_feedback", "previous_category_id", False),
)

JSON_HOLDERS: tuple[JsonHolder, ...] = (
    # A list of parts, each with its own `category_id`; `money_agg` sums a part under it (#1024).
    JsonHolder("transactions", "splits", True,
               "Category is still used by a split part of a transaction. "
               "Move that part to another category first."),
    # `filters.exclude_category_ids` and a widget's `datasource.filters.category_id`: a saved
    # exclusion of a dead id is silently lifted.
    JsonHolder("report_templates", "config_json", True,
               "Category is still used by a saved report. Change that report first."),
    # A template's earlier versions: history, kept as it was saved.
    JsonHolder("report_template_versions", "config_json", False),
)

#: JSON columns that hold no LIVE category id, each with the reason.
JSON_NOT_HOLDERS: dict[tuple[str, str], str] = {
    ("activity_events", "detail_json"): "a record of what happened, by name",
    ("api_keys", "scopes"): "permission names",
    ("assistant_messages", "actions"): "a past answer",
    ("assistant_messages", "answer"): "a past answer",
    ("categorization_decisions", "explanation_json"): "why a past decision was taken",
    ("categorization_policy_versions", "stage_order_json"): "stage names",
    ("categorization_policy_versions", "thresholds_json"): "numbers",
    ("enable_banking_session_accounts", "raw_payload"): "the bank's payload",
    ("enable_banking_sessions", "raw_payload"): "the bank's payload",
    ("model_training_runs", "metrics_json"): "numbers",
    ("push_subscriptions", "keys"): "browser keys",
    ("report_runs", "params_json"): "the parameters of a past run",
    ("report_runs", "output_json"): "the output of a past run",
    ("transaction_attachments", "ocr_amount_candidates"): "numbers",
    ("transactions", "raw_payload"): "the bank's payload",
    ("transactions", "tags"): "the reader's tags",
}

#: Text columns whose rows, by key, hold category ids in a shape of their own (#1587). None blocks a
#: hard delete: each is a choice or a shortcut, and `release_category` takes the id out.
TEXT_HOLDERS: dict[tuple[str, str], tuple[str, ...]] = {
    # A comma-separated list: the forecast's income categories. With every id in it gone, income was
    # filtered down to nothing and the forecast printed 0 without a word.
    ("app_settings", "value"): ("FORECAST_INCOME_CATEGORY_IDS",),
    # JSON arrays of ids: the picker's recently used categories, and the Insights page's row of six,
    # which keeps a gone id's place as an empty slot.
    ("reader_preferences", "value"): ("categorize.recent", "insights.row"),
}

#: Text columns that hold no category id, each with the reason.
TEXT_NOT_HOLDERS: dict[tuple[str, str], str] = {
    ("api_keys", "key_hash"): "a hash",
    ("assistant_messages", "content"): "a past message",
    ("auth_users", "totp_secret"): "a secret",
    ("budget_envelope_postings", "notes"): "the reader's note",
    ("notification_channels", "last_error"): "an error message",
    ("notification_channels", "target_encrypted"): "an encrypted address",
    ("push_subscriptions", "endpoint"): "a browser's push address",
    ("report_subscription_dispatches", "error"): "an error message",
    ("report_subscription_dispatches", "recipients"): "e-mail addresses",
    ("report_subscriptions", "last_error"): "an error message",
}

#: `reader_preferences` keys a hard delete leaves as they are, each with the reason. Two of them do
#: name category ids, and keep them for the reason given.
PREFERENCE_NOT_HOLDERS: dict[str, str] = {
    "app-lock-onboarding": "a dismissed prompt",
    "dashboard.config": "the board's cards and columns",
    "dashboard.rest": "a flag",
    "investments.first-value-notice": "a dismissed notice",
    "loans.payment-marks": "transaction ids and a mark each",
    "locale": "a language",
    "questions.state": "questions by counterparty, and the round",
    "recurring.duplicate-choices": "payee keys, the bills each answer was for, and the answer",
    "tester.labels": "the tester's answers as given; the file prints a gone category's id without a name",
    "theme": "light or dark",
    "txn.presets": "saved filters as saved; without its id a filter on one category would widen to all",
    "welcome-card": "a route",
}


def ids_in_json(value: Any) -> set[str]:
    """Every category id a stored JSON value names: a `category_id` key, or a `*category_ids` list."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "category_id" and isinstance(item, str):
                found.add(item)
            elif key.endswith("category_ids") and isinstance(item, list):
                found.update(x for x in item if isinstance(x, str))
            else:
                found |= ids_in_json(item)
    elif isinstance(value, list):
        for item in value:
            found |= ids_in_json(item)
    return found


async def first_blocking_holder(db: AsyncSession, category_id: str) -> str | None:
    """The reader-facing reason a hard delete must wait, or None when nothing blocks it."""
    for holder in COLUMN_HOLDERS:
        if not holder.blocks_hard_delete:
            continue
        col: ColumnClause[Any] = sa_column(holder.column)
        hit = await db.execute(
            select(col).select_from(sa_table(holder.table, col)).where(col == category_id).limit(1)
        )
        if hit.first() is not None:
            return holder.detail
    for json_holder in JSON_HOLDERS:
        if not json_holder.blocks_hard_delete:
            continue
        # FK-less JSON cannot be searched in SQL; the rows that carry a value are read and walked.
        # There are few of them (split rows, saved reports), and this is a manual API call.
        jcol: ColumnClause[Any] = sa_column(json_holder.column)
        rows = await db.execute(
            select(jcol).select_from(sa_table(json_holder.table, jcol)).where(jcol.is_not(None))
        )
        if any(category_id in ids_in_json(_decoded(v)) for v in rows.scalars()):
            return json_holder.detail
    return None


async def release_category(db: AsyncSession, category_id: str) -> bool:
    """Take a category's id out of every Text holder, in ``db``'s transaction (#1587).

    Returns True when a setting changed, so the caller re-reads the settings layer once the delete
    is committed. A list that came from `.env` is overridden in the database, as a save from the
    settings page does. The Insights row keeps its places: the page fills an unknown slot where it
    stands (her brief, section 6), so the id's slot is emptied rather than closed up and the
    reader's other categories stay where they were put. The model's answers are a file, not a row:
    `model_answers.forget_category` releases them after the commit.
    """
    settings_changed = False
    for key in TEXT_HOLDERS[("app_settings", "value")]:
        setting = await db.get(AppSetting, key)
        raw = setting.value if setting is not None else str(getattr(get_settings(), key))
        ids = [s.strip() for s in raw.split(",") if s.strip()]
        if category_id not in ids:
            continue
        value = ",".join(i for i in ids if i != category_id)
        if setting is None:
            db.add(AppSetting(key=key, value=value))
        else:
            setting.value = value
        settings_changed = True
    for key in TEXT_HOLDERS[("reader_preferences", "value")]:
        preference = await db.get(ReaderPreference, key)
        if preference is None:
            continue
        held = _decoded(preference.value)
        if not isinstance(held, list) or category_id not in held:
            continue
        if key == "insights.row":
            released = ["" if i == category_id else i for i in held]
        else:
            released = [i for i in held if i != category_id]
        # Compact, the way the browser's `JSON.stringify` writes it.
        preference.value = json.dumps(released, separators=(",", ":"))
    return settings_changed


def _decoded(value: Any) -> Any:
    # A lightweight `table()` column has no JSON type, so SQLite hands back the stored text.
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value
