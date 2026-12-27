"""The rules Balance ships, and what the reader decided about them (#1889, #1925).

A fresh installation carries ten categorisation rules, seeded by `001_initial_schema` and left by
three later migrations as the oldest pattern of each below: `SHIPPED_RULES` is the one source, held
to `alembic upgrade head` by `tests/test_shipped_rules.py`. A tightened pattern keeps the earlier
ones (`ShippedRule.earlier`), so a rule that holds one is still recognised, and the start gives an
untouched one the current pattern (`bring_up_to_date`). `Rule` has no column that tells a shipped
rule from the reader's, and one would be a migration: a shipped rule is recognised by its content.

THE READER'S DECISION IS PERMANENT. A shipped rule the reader deleted or changed is theirs to
decide, written down in `app_settings` (`DECISIONS_KEY`), not only in the activity log, which is
pruned after thirty days. No restore or reset brings it back, but state decides what *Start over*
keeps and what leaves with the country to come back: off and on again is as shipped (`as_shipped`).

IN DOUBT, IT COMES BACK. A shipped rule that is missing, without a decision on record and without a
`rule.deleted` for it in the log, is restored, and the log says so with a `rule.restored` row that
leads to the rule, where Delete takes it away for good. Never under a regional set of the country's
own: the ten are the Dutch set, and leave (`follow_the_country`).

ONE ERROR AND IT ASKS AGAIN (#1946). A row a shipped rule filed that the reader corrects takes that
rule off the line here for good (`OFF_THE_LINE_KEY`): no reset clears it.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import region
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.activity_log import record

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ShippedRule:
    pattern: str
    match_field: str
    category_id: str
    priority: int
    earlier: tuple[str, ...] = ()  # oldest first

    @property
    def key(self) -> tuple[str, str]:
        return (self.pattern, self.match_field)

    @property
    def patterns(self) -> tuple[str, ...]:
        return (self.pattern, *self.earlier)


# Each category is used once.
SHIPPED_RULES: tuple[ShippedRule, ...] = (
    ShippedRule(
        r"albert\s*heijn|jumbo|lidl|\baldi(?![a-z])|^plus\b|\*\s*plus\b|^dirk\s*$|^dirk\s+\d"
        r"|^dirk\s+v(an)?\s*d(en)?\s*broek|ekoplaza|picnic",
        "counterparty_name", "cat_groceries", 100,
        earlier=(r"albert\s*heijn|jumbo|lidl|aldi|plus\b|dirk|ekoplaza|picnic",),
    ),
    ShippedRule(r"ovpay|connexxion|arriva|qbuzz|gvb", "counterparty_name", "cat_transport", 80),
    ShippedRule(r"thuisbezorgd|uber\s*eats|deliveroo", "counterparty_name", "cat_dining", 80),
    ShippedRule(r"salaris|loon|salary|payroll", "description", "cat_salary", 70),
    ShippedRule(r"hypotheek|\bhuur\b|mortgage", "description", "cat_housing", 70),
    ShippedRule(r"kpn|t-mobile|vodafone|tele2|simpel\b|ziggo|odido", "counterparty_name", "cat_telecom", 75),
    ShippedRule(r"zorgverzekering|zorgpremie|\bcz\b|vgz\b|menzis|achmea|ditzo", "counterparty_name", "cat_insurance", 72,
                earlier=(r"zorgverzekering|zorgpremie|cz\b|vgz\b|menzis|achmea|ditzo",)),
    ShippedRule(r"belasting|toeslagen|cak\b|rdw\b|motorrijtuig", "counterparty_name", "cat_tax", 65),
    ShippedRule(r"h&m\b|zara\b|zalando|primark|uniqlo|mango\b|only\b|we\s*fashion", "counterparty_name", "cat_clothing", 65),
    ShippedRule(
        r"aflossing|\blening|krediet|schuld|hypotheek\s*aflossing|persoonlijke\s*lening|studieschuld|drp\b",
        "description", "cat_loans", 80,
        earlier=(r"aflossing|lening|krediet|schuld|hypotheek\s*aflossing|persoonlijke\s*lening|studieschuld|drp\b",),
    ),
)
_BY_KEY = {(pattern, s.match_field): s for s in SHIPPED_RULES for pattern in s.patterns}

DECISIONS_KEY = "shipped_rules.decided"
Decision = Literal["deleted", "changed"]
OFF_THE_LINE_KEY = "shipped_rules.off_the_line"


def _alternatives(pattern: str) -> set[str]:
    return {part.strip().lower() for part in pattern.split("|") if part.strip()}


def _keeps_half(shipped: ShippedRule, pattern: str) -> bool:
    mine = _alternatives(pattern)
    return any(2 * len((theirs := _alternatives(p)) & mine) >= len(theirs) for p in shipped.patterns)


def _second(moment: datetime | None) -> datetime | None:
    return moment.replace(microsecond=0) if moment is not None else None


def origin(rule: Rule, seconds: Collection[datetime] = ()) -> ShippedRule | None:
    """The shipped rule `rule` is, or was before the reader edited it; `None` for the reader's own.

    The same pattern on the same field is that rule, in whatever state. A rule edited before this
    module existed has another pattern, and is recognised by what an edit keeps: the field and the
    category (each shipped rule has a category of its own), and either half of its alternatives or
    a `created_at` in a second a migration seeded rules in (`seconds`, read off the rules that still
    carry a shipped pattern by `seeded_seconds`). An id is no sign: SQLite hands the same ids out again after a
    reset, because the table has no AUTOINCREMENT.
    """
    if (shipped := _BY_KEY.get((rule.pattern, rule.match_field))) is not None:
        return shipped
    for shipped in SHIPPED_RULES:
        if rule.match_field != shipped.match_field or rule.category_id != shipped.category_id:
            continue
        if _keeps_half(shipped, rule.pattern):
            return shipped
        if _second(rule.created_at) in seconds:
            return shipped
    return None


def as_shipped(rule: Rule) -> ShippedRule | None:
    """The shipped rule `rule` is, exactly as this or an earlier release shipped it; `None` once the
    reader changed anything of it, switching it off included. Such a rule is Balance's (#1925)."""
    shipped = _BY_KEY.get((rule.pattern, rule.match_field))
    if shipped is None or (rule.category_id, rule.priority, rule.is_active, rule.amount_min, rule.amount_max) != (
        shipped.category_id, shipped.priority, True, None, None
    ):
        return None
    return shipped


def seeded_seconds(rules: list[Rule]) -> set[datetime]:
    """The seconds a migration seeded the rules in that still carry a shipped pattern."""
    return {s for r in rules if (r.pattern, r.match_field) in _BY_KEY and (s := _second(r.created_at))}


async def decisions(db: AsyncSession) -> dict[tuple[str, str], str]:
    """What the reader decided about a shipped rule, keyed by its current key, whatever pattern it had."""
    row = await db.get(AppSetting, DECISIONS_KEY)
    try:
        items = json.loads(row.value) if row is not None else []
    except ValueError:
        logger.warning("Shipped rules: the recorded decisions could not be read; none are assumed.")
        return {}
    held: dict[tuple[str, str], str] = {}
    for item in items:
        if isinstance(item, dict) and {"pattern", "field", "decision"} <= item.keys():
            key = (item["pattern"], item["field"])
            key = shipped.key if (shipped := _BY_KEY.get(key)) is not None else key
            if held.get(key) != "deleted":
                held[key] = item["decision"]
    return held


async def record_decision(db: AsyncSession, shipped: ShippedRule, decision: Decision) -> None:
    """Write the reader's decision about `shipped` down for good; a deletion outweighs a change. The caller commits."""
    held = await decisions(db)
    if held.get(shipped.key) == "deleted":
        return
    held[shipped.key] = decision
    await _write_decisions(db, held)


async def _write_decisions(db: AsyncSession, held: dict[tuple[str, str], str]) -> None:
    value = json.dumps(
        [{"pattern": p, "field": f, "decision": d} for (p, f), d in sorted(held.items())],
        ensure_ascii=False,
    )
    row = await db.get(AppSetting, DECISIONS_KEY)
    if row is None:
        db.add(AppSetting(key=DECISIONS_KEY, value=value))
    else:
        row.value = value
    # Flushed, so the next read in this session sees it: the sessions here do not autoflush, and an
    # unflushed row is invisible to `get`.
    await db.flush()


async def off_the_line(db: AsyncSession) -> frozenset[tuple[str, str]]:
    """The shipped rules a correction took off the line here, by key; all of them when the record is unreadable."""
    row = await db.get(AppSetting, OFF_THE_LINE_KEY)
    try:
        items = json.loads(row.value) if row is not None else []
    except ValueError:
        logger.warning("Shipped rules: the corrections on record could not be read; every shipped rule asks.")
        return frozenset(s.key for s in SHIPPED_RULES)
    keys = {(str(item.get("pattern")), str(item.get("field"))) for item in items if isinstance(item, dict)}
    return frozenset(shipped.key for key in keys if (shipped := _BY_KEY.get(key)) is not None)


async def record_off_the_line(db: AsyncSession, shipped: ShippedRule) -> None:
    """Write down for good that a correction took `shipped` off the line here. The caller commits."""
    held = await off_the_line(db)
    if shipped.key in held:
        return
    value = json.dumps([{"pattern": p, "field": f} for p, f in sorted(held | {shipped.key})], ensure_ascii=False)
    row = await db.get(AppSetting, OFF_THE_LINE_KEY)
    if row is None:
        db.add(AppSetting(key=OFF_THE_LINE_KEY, value=value))
    else:
        row.value = value
    await db.flush()


async def note_correction(db: AsyncSession, txn: Transaction, previous_category_id: str | None) -> None:
    """The reader re-filed `txn` away from `previous_category_id`: the shipped rule its latest rule decision names (none
    kept: a rule's filing in its category, on a row a pattern of it matches) goes off the line here. The caller commits."""
    shipped = next((s for s in SHIPPED_RULES if s.category_id == previous_category_id), None)
    if shipped is None or txn.categorization_source != "rule" or txn.category_id == previous_category_id:
        return
    from app.services.categorization import _rule_field_matches
    from app.services.categorization_governance import latest_decisions

    decision = (await latest_decisions(db, [txn.id])).get(txn.id)
    if decision is not None and decision.stage_name == "rule":
        steps = (decision.explanation_json or {}).get("stage_trace") or ()
        detail = next((s.get("detail") or {} for s in steps if isinstance(s, dict)
                       and s.get("stage") == "rule" and s.get("matched")), {})
        filed = _BY_KEY.get((str(detail.get("shipped")), str(detail.get("match_field")))) is shipped
    else:
        value = getattr(txn, shipped.match_field, "") or ""
        filed = any(_rule_field_matches(re.compile(p, re.IGNORECASE), shipped.match_field, value)
                    for p in shipped.patterns)
    if filed:
        await record_off_the_line(db, shipped)


async def note_reader_change(db: AsyncSession, rule: Rule, decision: Decision) -> None:
    """Before the reader deletes or changes `rule`: when it is a shipped one, record the decision."""
    rules = list((await db.execute(select(Rule))).scalars().all())
    if (shipped := origin(rule, seeded_seconds(rules))) is not None:
        await record_decision(db, shipped, decision)


async def keep_on_reset(db: AsyncSession) -> set[int]:
    """The rules *Start over* leaves: each exactly as shipped (#1925), none under a regional set."""
    if region.categorisation_region() is not None:
        return set()
    return {rule.id for rule in (await db.execute(select(Rule))).scalars() if as_shipped(rule) is not None}


async def follow_the_country(db: AsyncSession) -> list[tuple[str, str]]:
    """The country moved into a regional set: take out each rule exactly as shipped, logged, and forget
    any decision on it, so it comes back with the country (state decides, #1925); return their
    `(match_field, pattern)` to re-file. Out of one: `restore_missing`. The caller commits."""
    if region.categorisation_region() is None:
        await restore_missing(db)
        return []
    gone = [(rule, shipped) for rule in (await db.execute(select(Rule))).scalars()
            if (shipped := as_shipped(rule)) is not None]
    held = await decisions(db)
    kept = {key: decided for key, decided in held.items() if key not in {shipped.key for _rule, shipped in gone}}
    if kept != held:
        await _write_decisions(db, kept)
    for rule, _shipped in gone:
        record(db, kind="rule", event="rule.withdrawn", detail={"pattern": rule.pattern, "field": rule.match_field})
        await db.delete(rule)
    await db.flush()
    return [(rule.match_field, rule.pattern) for rule, _shipped in gone]


async def bring_up_to_date(db: AsyncSession) -> int:
    """Give each rule exactly as an earlier release shipped it the current pattern, logged. The caller commits."""
    rules = list((await db.execute(select(Rule))).scalars().all())
    held = {(r.pattern, r.match_field) for r in rules}
    moved = 0
    for rule in rules:
        shipped = as_shipped(rule)
        if shipped is not None and shipped.key not in held:
            rule.pattern = shipped.pattern
            held.add(shipped.key)
            record(db, kind="rule", event="rule.updated",
                   detail={"pattern": rule.pattern, "field": rule.match_field, "moved": 0, "fields": "pattern"})
            moved += 1
    if moved:
        await db.flush()
        logger.info("Gave %d shipped categorisation rule(s) this release's pattern.", moved)
    return moved


async def restore_missing(db: AsyncSession) -> list[Rule]:
    """Put back each shipped rule this database lacks. The caller commits.

    Lacks means: no rule with its pattern on its field in any state, no edited version of it
    (`origin`), and no decision of the reader's about it. A category the database no longer has
    keeps its rule out, logged. Each rule put back gets a `rule.restored` row in the activity log
    with its id, so the row leads to the rule. None where a regional set is loaded (#1798, #1925).
    """
    if region.categorisation_region() is not None:
        logger.info("Shipped rules not restored: this installation loads a regional set of its own.")
        return []
    rules = list((await db.execute(select(Rule))).scalars().all())
    seconds = seeded_seconds(rules)
    present = {shipped.key for r in rules if (shipped := origin(r, seconds)) is not None}
    decided = await decisions(db)
    categories = set((await db.execute(select(Category.id))).scalars().all())
    restored: list[Rule] = []
    for shipped in SHIPPED_RULES:
        if shipped.key in present or shipped.key in decided:
            continue
        if shipped.category_id not in categories:
            logger.info("Shipped rule for %s not restored: the category is not in this database.",
                        shipped.category_id)
            continue
        rule = Rule(pattern=shipped.pattern, match_field=shipped.match_field,
                    category_id=shipped.category_id, priority=shipped.priority, is_active=True)
        db.add(rule)
        restored.append(rule)
    if restored:
        await db.flush()
        for rule in restored:
            record(db, kind="rule", event="rule.restored",
                   detail={"pattern": rule.pattern, "field": rule.match_field, "rule_id": rule.id})
    return restored


async def adopt_logged_deletions(db: AsyncSession) -> int:
    """Turn each `rule.deleted` of a shipped rule still in the activity log into a decision.

    The log keeps thirty days; the decision keeps for good. Read once, at the restore of the first
    start after #1889, so a rule the reader removed before the decision was written down stays
    removed. Returns how many it wrote. The caller commits.
    """
    written = 0
    events = (await db.execute(
        select(ActivityEvent.detail_json).where(ActivityEvent.event == "rule.deleted")
    )).scalars().all()
    for detail in events:
        pattern, field = (detail or {}).get("pattern"), (detail or {}).get("field")
        if not isinstance(pattern, str) or not isinstance(field, str):
            continue
        shipped = _BY_KEY.get((pattern, field))
        if shipped is None:
            # An edited shipped rule that was deleted: its field and half its alternatives.
            shipped = next((s for s in SHIPPED_RULES if s.match_field == field and _keeps_half(s, pattern)), None)
        if shipped is not None:
            await record_decision(db, shipped, "deleted")
            written += 1
    return written


async def adopt_earlier_edits(db: AsyncSession) -> int:
    """Record each shipped rule the reader edited before #1889 as changed, so no reset brings the
    original back beside, or after, their version. Returns how many. The caller commits."""
    rules = list((await db.execute(select(Rule))).scalars().all())
    seconds = seeded_seconds(rules)
    decided = await decisions(db)
    written = 0
    for rule in rules:
        shipped = origin(rule, seconds)
        if shipped is None or shipped.key in decided or as_shipped(rule) is not None:
            continue
        await record_decision(db, shipped, "changed")
        decided[shipped.key] = "changed"
        written += 1
    return written
