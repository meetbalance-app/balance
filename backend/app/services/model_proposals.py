"""Ask an external model about each counterparty once, at night, and keep its answer (#1310).

OPT-IN, OFF BY DEFAULT (``CATEGORY_PROPOSALS_ENABLED``), in this shape:

* **what leaves the machine** — per counterparty, its name and one description line as the bank
  writes them, payment metadata stripped (`strip_payment_metadata`), every IBAN, masked card number,
  date, time, amount and run of five or more digits the bank wrote into the text itself taken out,
  and from the description every number (`_scrub`), and a person's name replaced by a code that is
  the same for the same person (`pseudonymise`). Never an amount, an account number, an IBAN, a date
  or a balance. The category tree and the owner's twenty rules go with it as the fixed instruction;
* **once per counterparty** — an answer is kept (`model_answers.py`) and the same counterparty is
  never asked again under the same prompt version: the counterparty is the unit the memory already
  learns on;
* **at night, in requests of at most 100** — a row that waits already waits; above ~100 items per
  request a model has been measured inventing 2-3 % of the ids, so every answer is matched back to
  an id that was actually sent and anything else is dropped;
* **a proposal, never a filing** — the model files nothing. A certain answer is the first proposal
  on the question screen, and it can hold the engine's own automatic filing back when it names
  another category (`automatic_filing.py`). That is all it can do.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import sys
import time
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.money import ISO_4217
from app.core.timezone import now_utc
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import model_answers, questions
from app.services.category_memory import question_key
from app.services.merchant_lookup import strip_payment_metadata
from app.services.pseudonymise import install_salt, pseudonymise

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)

API_URL: Final = "https://api.anthropic.com/v1/messages"
MODEL: Final = "claude-opus-5"
PROMPT_VERSION: Final = "2026-09-23"
BATCH: Final = 100
# At most this many counterparties per night, the most-used first: a first run on a large ledger
# spreads over a few nights instead of sending thousands of lines at once.
NIGHTLY_CAP: Final = 1000
_TIMEOUT: Final = 900.0
_RETRYABLE: Final = frozenset({429, 500, 502, 503, 504, 529})

RULES: Final = """1. A child category beats its parent whenever a child fits; the parent is only for what fits no child.
2. A direct debit or standing order with no recognisable counterparty is "unknown" — never the parent Vaste Lasten.
3. A fashion web shop, a second-hand clothing platform or a clothing boutique = cat_clothing, never cat_shopping.
4. A standing payment to a private person with a pocket-money-like description = cat_other_fixed_costs.
5. Bought things that are neither clothing nor home furnishing = cat_shopping (a television, an electronics web shop, a book).
6. What furnishes or equips the house = cat_home, however small.
7. A trade word in the line = cat_groceries: bakkerij, slagerij, vishandel/viskraam, slijterij.
8. The baker rule works on the line, not on what you know: no trade word, and an eatery stays cat_dining.
9. A trade word used as a surname behind a first name is a person's name, not a business type.
10. A card payment at the terminal of an institution that is not a shop (school, hospital) = the canteen = cat_dining.
11. A health insurer's premium = cat_insurance; its reimbursement (money in) = cat_health.
12. Bank interest = cat_loans; pure bank charges stay cat_other_fixed_costs.
13. A recurring digital service = cat_subscriptions.
14. An ATM marker decides before any name = cat_cash.
15. Money back follows the shop when the shop is known, and otherwise waits — never income.
16. A lottery = cat_other_entertainment.
17. Lease (car lease, private lease) = cat_transport.
18. A construction-deposit disbursement = cat_construction_deposit; renovation work out = cat_renovation.
19. A charity = cat_charity; a lottery stays cat_other_entertainment.
20. Tikkie, PayPal, Mollie and other payment services: file only when the line says what was paid for; otherwise "unknown"."""

SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "category_id": {"type": "string", "description": 'a category id from the list, or "unknown"'},
                    "certainty": {"type": "string", "enum": ["certain", "likely", "doubt"]},
                    "alternatives": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "up to two other category ids that are defensible, most likely first",
                    },
                    "reason": {"type": "string", "description": "short reason for the reader, at most 12 words"},
                },
                "required": ["id", "category_id", "certainty", "alternatives", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["proposals"],
    "additionalProperties": False,
}

_LANGUAGE = {"nl": "Dutch", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese"}


def _prompt(items: list[dict[str, str]], categories: str, language: str) -> str:
    return f"""Task: propose a category for every counterparty below. You are given the counterparty text and the description line, both as the bank writes them, with the payment metadata removed — nothing else. There are no amounts, no account numbers and no dates here, by design: this runs for a private person who chose to let a model read the names on the statement and nothing more. A code like PERSON-7F3A2B stands for a private person's name.

Category list (one per line: id — name; "Parent › Child" marks a child):
{categories}

The owner's twenty rules. They win over everything else, including your own reading:
{RULES}

Certainty: "certain" only when the text makes the category unmistakable, or one of the rules applies literally. "likely" when it is the most likely reading but another category is defensible — then name that other one in "alternatives". "doubt" when a person should look: a person's name, a payment service with no purpose, a code, a machine, an employer you cannot place. Where you cannot place it at all, use category_id "unknown" with certainty "doubt". Never use cat_internal or cat_uncategorized.

"reason" is for the reader, in {language}, at most 12 words, and says WHY — it is what they read beside your proposal.

Return exactly one proposal per id below, no more, no fewer.

{json.dumps(items, ensure_ascii=False)}"""


async def _call(client: httpx.AsyncClient, key: str, prompt: str) -> list[dict[str, Any]]:
    body = {
        "model": MODEL,
        "max_tokens": 16000,
        "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "medium"},
        "messages": [{"role": "user", "content": prompt}],
    }
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    for attempt in range(5):
        response = await client.post(API_URL, headers=headers, json=body, timeout=_TIMEOUT)
        if response.status_code in _RETRYABLE:
            await asyncio.sleep(min(90, 5 * 2**attempt))
            continue
        response.raise_for_status()
        data = response.json()
        if data.get("stop_reason") in ("refusal", "max_tokens"):
            return []
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        proposals = json.loads(text).get("proposals", [])
        return proposals if isinstance(proposals, list) else []
    raise RuntimeError("the proposals service kept answering with a retryable status")


async def _category_list(db: AsyncSession) -> tuple[str, frozenset[str]]:
    rows = (await db.execute(select(Category.id, Category.name, Category.parent_id, Category.is_archived))).all()
    names = {cid: name for cid, name, _parent, _archived in rows}
    offered = [
        (cid, name, parent)
        for cid, name, parent, archived in sorted(rows)
        if not archived and cid not in (CAT_INTERNAL, CAT_UNCATEGORIZED)
    ]
    lines = [f"{cid} — {names[parent] + ' › ' if parent in names else ''}{name}" for cid, name, parent in offered]
    return "\n".join(lines), frozenset(cid for cid, _name, _parent in offered)


# WHAT THE PROMISE NAMES, TAKEN OUT OF THE TEXT ITSELF (#1468). The fields that hold an amount, a
# date or an account number never leave; but a bank writes the same things into the description as
# free text ("Termijn NL02RABO… huur", "Aankoop 05-05-2026 14:32"), and `strip_payment_metadata`
# only knows the boilerplate around a name. So every IBAN, masked card number, date, time, amount
# and run of five or more digits (a payment reference, a customer number) goes before a line is
# counted, also written tight: "EUR12.50", "12.50EUR", "1.250", "05mei2026", "13h45" (#1723). A
# lower-case IBAN loses its digits to the last rule. What stays in the counterparty's name: a bare
# whole number of up to four digits, because nothing tells it from a store number ("Albert Heijn
# 1234"), which is what the model needs to name the shop. A description line keeps no number
# (#1723): there "Huur mei 750" is an amount, and the words say what was paid for without it; only
# digits with a letter directly behind them stay ("2e termijn"), a word rather than an amount. Every
# quantifier has a ceiling, for the reason `merchant_lookup` gives.
_IBAN: Final = re.compile(r"\b[A-Z]{2}\d{2}(?:[A-Z0-9]{11,30}|(?: [A-Z0-9]{4}){2,7}(?: [A-Z0-9]{1,3})?)\b")
# A masked card number with the digits it still shows: "****1234", "XXXX XXXX XXXX 1234", "5412 **** 1234".
_CARD: Final = re.compile(r"(?<![A-Za-z0-9])(?:\d{4,6}[ -]?)?(?:[*xX•]{2,12}[ -]?){1,4}\d{2,4}(?!\d)")
_MONTH: Final = (
    r"(?:jan(?:uari|uary)?|feb(?:ruari|ruary)?|mrt|maart|mar(?:ch)?|apr(?:il)?|mei|may|jun[ei]?|"  # allow-dutch: month names, data
    r"jul[iy]?|aug(?:ustus|ust)?|sep(?:t(?:ember)?)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE: Final = re.compile(
    r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?!\d)"  # 05-05-2026, 2026-05-01, 5/5/26, 2026-05-01T14:32
    r"|\b\d{1,2}[-/.]\d{4}\b|\b\d{4}[-/.]\d{1,2}\b"  # 05-2026, 2026-05
    r"|\b\d{1,2}[-/]\d{1,2}\b"  # 05-05, 5/5: a day and a month with no year
    r"|(?<!\d)\d{1,2}[:hu]\d{2}(?::\d{2})?(?!\d)"  # 14:32, 13h45, 13u45
    r"|\b\d{1,2}\s{0,3}" + _MONTH + r"(?:\s{0,3}\d{2,4})?\b"  # a day and a month name, a year optional: 5 mei, 05MEI26
    r"|\b" + _MONTH + r"\s{0,3}\d{4}\b",  # a month name and a year: mei 2026, mei2026
    re.IGNORECASE,
)
# A currency beside an amount: a sign, a word a bank writes for one, or an ISO 4217 code (#1849).
_SIGN: Final = "[$\u00a2-\u00a5\u058f\u060b\u07fe\u07ff\u09f2\u09f3\u09fb\u0af1\u0bf9\u0e3f\u17db\u20a0-\u20c0\ua838\ufdfc\ufe69\uff04\uffe0\uffe1\uffe5\uffe6\u5143\u5186]"
_WORD: Final = r"(?:EUR|USD|GBP|CHF|kr|kn|zł|Kč|Ft|lei|Rs|RM|Rp|(?-i:" + "|".join(sorted(ISO_4217)) + "))"
_UNIT: Final = rf"(?:{_SIGN}|(?:{_WORD}|euro)\b)"
_SPACED: Final = r"\s'\u2019"  # digit groups split by a space or an apostrophe, as the log filter reads them (#2105)
# Such a number counts only clear of another digit run on both sides, which `_DIGITS` takes whole (#2144).
_GROUPED: Final = rf"(?<![\d.,])(?<!\d[{_SPACED}/-])(?<!\d[.,][{_SPACED}/-])-?\d{{1,3}}(?:[{_SPACED}]\d{{3}}){{1,6}}"
_CLEAR: Final = rf"(?!\d|[.,{_SPACED}/-]\d)"
_AMOUNT: Final = re.compile(
    rf"(?:{_SIGN}|\b{_WORD}(?![A-Za-z]))\s{{0,2}}"  # a currency, then the number:
    rf"(?:{_GROUPED}(?:[.,]\d{{1,2}}(?!\d)|{_CLEAR})|-?\d[\d.,]{{0,20}})"  # € 1 234, CHF 1'234.50, EUR 12,50, ¥1200
    rf"|{_GROUPED}(?:[.,]\d{{1,2}}(?!\d)(?:\s{{0,2}}{_UNIT})?|\s{{0,2}}{_UNIT}|{_CLEAR})"  # 1 234,56 PLN, 1 200 kr, 1'250
    rf"|-?\b\d{{1,3}}(?:[.,]\d{{3}}){{0,6}}[.,]\d{{1,2}}(?!\d)(?:\s{{0,2}}{_UNIT})?"  # 1.234,56 EUR, 12.50EUR
    r"|\b\d{1,3}(?:[.,]\d{3}){1,6}(?![.,]?\d)"  # 1.250: a thousands dot and no cents
    rf"|\b\d{{1,12}}\s{{0,2}}{_UNIT}"  # 12 euro, 45 USD, 1200 JPY, 1200¥
    r"|\b\d{1,12},-",  # 12,- (a whole amount, Dutch style)
    re.IGNORECASE,
)
_DIGITS: Final = re.compile(r"\d(?:[ ./-]?\d){4,40}")
_NUMBER: Final = re.compile(r"\d{1,40}(?![\dA-Za-z])")  # what a description line has left
_SPACES: Final = re.compile(r"\s+")


def _scrub(text: str, *, description: bool = False) -> str:
    """The line with every IBAN, masked card number, date, time, amount and long digit run taken
    out; a description line loses every number left after that as well (#1723)."""
    for pattern in (_IBAN, _CARD, _DATE, _AMOUNT, _DIGITS, *((_NUMBER,) if description else ())):
        text = pattern.sub(" ", text)
    return _SPACES.sub(" ", text).strip().strip(" ,;:-/|")


# THE PREVIEW READS A MEMO, not the whole ledger. The Filing settings read it on every visit and,
# while a retry runs, every five seconds for three minutes, and each read ran the four patterns
# above and the name codes over every row. It is kept under the questions' ledger version (#1527),
# which moves at every commit that wrote the rows, with the stored answers and the salt in the key:
# a run that answered a counterparty takes it out of the next read. A write from another process
# shows within ten minutes, as there.
_MEMO_SECONDS: Final = 600.0
# Off under pytest, like the questions' memo: the suite's per-test reset stays authoritative. The
# tests of the memo switch it on.
_MEMO_ENABLED = "pytest" not in sys.modules
_memo: tuple[tuple[Any, ...], float, list[dict[str, Any]]] | None = None


async def pending_groups(db: AsyncSession, salt: str, *, limit: int | None = NIGHTLY_CAP) -> list[dict[str, Any]]:
    """The counterparties to ask about: the reader's own answers are never asked about, a
    counterparty already answered under this prompt version is not asked again, and the most-used
    come first. Each carries the ONE line that would be sent — the preview shows exactly this."""
    global _memo
    # The version and the answers are read BEFORE the rows, as the questions read theirs (#1527).
    version = questions.ledger_version(db)
    answered = model_answers.load_answers()
    memo_key = (version, salt, answered)
    usable = _MEMO_ENABLED and version is not None
    memo = _memo
    if usable and memo is not None and memo[0] == memo_key and time.monotonic() < memo[1]:
        return memo[2][:limit] if limit is not None else list(memo[2])
    rows = (
        await db.execute(
            select(Transaction.counterparty_iban, Transaction.counterparty_name, Transaction.description).where(
                Transaction.duplicate_of_id.is_(None),
                Transaction.is_manual_override.is_(False),
                Transaction.is_internal_transfer.is_(False),
            )
        )
    ).all()
    lines: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    for iban, name, description in rows:
        key = question_key(iban, name, description)
        if key is None:
            continue
        # No fallback to the raw name when stripping leaves nothing: the raw text is exactly what the
        # stripping keeps home (#1468), and a line with neither half left has nothing to ask.
        stripped_name = _scrub(strip_payment_metadata(name or ""))
        stripped_desc = _scrub(strip_payment_metadata(description or ""), description=True)
        if not (stripped_name or stripped_desc):
            continue
        lines[key][(stripped_name, stripped_desc)] += 1
    groups: list[dict[str, Any]] = []
    for key, counter in lines.items():
        if answered.get(key, {}).get("prompt_version") == PROMPT_VERSION:
            continue
        (name, description), _count = counter.most_common(1)[0]
        groups.append(
            {
                "key": key,
                "rows": sum(counter.values()),
                "counterparty": pseudonymise(name, salt)[0],
                "description": pseudonymise(description, salt)[0],
            }
        )
    groups.sort(key=lambda g: (-g["rows"], g["key"]))
    if usable:
        _memo = (memo_key, time.monotonic() + _MEMO_SECONDS, groups)
    return groups[:limit] if limit is not None else list(groups)


async def run(db: AsyncSession, *, api_key: str, language: str = "English") -> dict[str, int]:
    """Ask about what is pending, keep the answers, and let a certain disagreement hold back the
    engine's own filing at once. Returns counts, never content."""
    from app.core.config import get_settings
    from app.services.categorization import recategorize_all

    salt = install_salt(get_settings().SECRET_KEY)
    groups = await pending_groups(db, salt)
    if not groups:
        # Nothing left to ask, so nothing can fail: a reason kept from an earlier run would stand
        # under the switch for good, with "Try again" doing nothing (the reader answered the rest).
        if model_answers.load_failure():
            model_answers.save_answers(dict(model_answers.load_answers()))
        return {"asked": 0, "answered": 0, "dropped": 0, "held": 0}
    import httpx  # here, not at module scope: the boot graph must not carry it for an opt-in

    categories, known = await _category_list(db)
    answers = dict(model_answers.load_answers())
    answered = dropped = 0
    async with httpx.AsyncClient() as client:
        for start in range(0, len(groups), BATCH):
            chunk = groups[start : start + BATCH]
            sent = {f"g{i}": g for i, g in enumerate(chunk)}
            items = [
                {"id": gid, "counterparty": g["counterparty"], **({"description": g["description"]} if g["description"] else {})}
                for gid, g in sent.items()
            ]
            try:
                proposals = await _call(client, api_key, _prompt(items, categories, language))
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                # The reason is kept HERE, at the model's own call, and nowhere else: an error before
                # the first request or after the answers came in is not the model failing, and must
                # not put "no answer" under a switch that just answered. What earlier batches of
                # this run answered is kept with it.
                with contextlib.suppress(OSError):
                    model_answers.save_answers(answers, failure_reason(exc))
                raise
            for proposal in proposals:
                group = sent.get(str(proposal.get("id")))
                if group is None:
                    dropped += 1  # an id that was never sent: invented, so it goes
                    continue
                category = proposal.get("category_id")
                certainty = proposal.get("certainty")
                answers[group["key"]] = {
                    "category_id": category if category in known else None,
                    "certainty": certainty if certainty in ("certain", "likely", "doubt") and category in known else "doubt",
                    "alternatives": [a for a in proposal.get("alternatives") or [] if a in known and a != category][:2],
                    "reason": str(proposal.get("reason") or "")[:200],
                    "asked_at": now_utc().isoformat(),
                    "prompt_version": PROMPT_VERSION,
                    "model": MODEL,
                }
                answered += 1
            # The reason stands until the first proposal that succeeds (her answer B5). A reply with
            # no proposal in it (the model refused, ran into its length, or named only ids that were
            # never sent) is no answer.
            failure = None if answered else "no_answer"
            model_answers.save_answers(answers, failure)

    # A certain answer that names another category takes back the engine's own filing now, not at
    # the next sync. Only engine-filed rows of those counterparties are re-run.
    vetoed = {key for key, a in answers.items() if a.get("certainty") == "certain" and a.get("category_id")}
    ids: set[str] = set()
    if vetoed:
        rows = (
            await db.execute(
                select(Transaction.id, Transaction.counterparty_iban, Transaction.counterparty_name,
                       Transaction.description, Transaction.category_id).where(
                    Transaction.duplicate_of_id.is_(None),
                    Transaction.is_manual_override.is_(False),
                    Transaction.is_locked_by_user.is_(False),
                    Transaction.categorization_source.is_not(None),
                )
            )
        ).all()
        for tx_id, iban, name, description, category in rows:
            key = question_key(iban, name, description)
            if key in vetoed and answers[key]["category_id"] != category:
                ids.add(tx_id)
    if ids:
        await recategorize_all(db, transaction_ids=ids, refresh_subscriptions=False)
        await db.commit()
    logger.info("category proposals: asked %d, answered %d, dropped %d invented ids, re-ran %d rows",
                len(groups), answered, dropped, len(ids))
    return {"asked": len(groups), "answered": answered, "dropped": dropped, "held": len(ids)}


def language_for(locale: str | None) -> str:
    return _LANGUAGE.get((locale or "").strip().strip('"').split("-")[0].lower(), "English")


async def reader_language(db: AsyncSession) -> str:
    """The language the reasons are written in: the reader's own, as the app stores it."""
    from app.models.reader_preference import ReaderPreference

    row = await db.get(ReaderPreference, "locale")
    return language_for(row.value if row else None)


# ONE RUN AT A TIME (the owner, 24 September 2026). "Try again" clicked twice, or clicked while the
# nightly job runs, sent the same lines to Anthropic twice. Both callers come through here, in one
# process, so a lock in this process is the whole answer.
_RUN_LOCK = asyncio.Lock()


def proposals_key(settings: object) -> str:
    """The key the proposals may send, and they only ever send it to Anthropic (#1468): the
    copilot's own rule for Anthropic (#1960), so an OpenAI install's legacy key never goes there."""
    from app.services.llm_providers import provider_key

    return provider_key(settings, "anthropic")


async def run_if_enabled() -> dict[str, int] | None:
    """The nightly job's body: nothing at all unless the reader opted in and a key is configured,
    and nothing while a run is already going. Never raises — a failure is logged by its kind and
    status alone: Anthropic's own error text, logged redacted since 24 September 2026, can echo the
    lines sent (#2154). The reason code the Filing switch shows is kept by `run`, at the model's own
    call (#1383)."""
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    settings = get_settings()
    if not settings.CATEGORY_PROPOSALS_ENABLED:
        return None
    key = proposals_key(settings)
    if not key:
        logger.info("category proposals are on but no Anthropic key is configured; nothing sent")
        return None
    import httpx

    from app.services.llm_providers import error_kind

    if _RUN_LOCK.locked():
        logger.info("category proposals: a run is already going; this one is not started")
        return None
    async with _RUN_LOCK, AsyncSessionLocal() as db:
        try:
            return await run(db, api_key=key, language=await reader_language(db))
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            logger.warning("category proposals failed: %s", error_kind(exc))
            return None


def failure_reason(exc: Exception) -> str:
    """Why a call to the model failed, as the code the Filing switch names (#1383).

    Her answer B5 of 24 September 2026: the switch says why it does not work in plain words, never
    the raw error — that stays in the log. So a code is kept, not the text: a refused key, a service
    that could not be reached (a connection that failed or timed out while connecting), a credit
    that has run out (only when the service itself says so, her answer of 25 September 2026), and
    everything else the model did not answer (a read timeout, retryable statuses to the end, a body
    that is not the answer).
    """
    import httpx

    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
    if status in (401, 403):
        return "key_refused"
    # Anthropic says it in its own words, with a 400 or a 402: "Your credit balance is too low".
    # Any other refusal stays "no answer".
    said = exc.response.text.lower() if isinstance(exc, httpx.HTTPStatusError) else ""
    if status in (400, 402) and "credit balance" in said:
        return "credit_exhausted"
    if isinstance(exc, httpx.TransportError) and not isinstance(exc, (httpx.ReadTimeout, httpx.WriteTimeout)):
        return "unreachable"
    return "no_answer"
