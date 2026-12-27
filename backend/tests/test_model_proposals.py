"""The opt-in model (#1310): what leaves the machine, once per counterparty, and what comes back.

The assertions are the privacy promise, measured on the request itself: no amount, no account
number, no date in what is sent, a person's name as a code, the reader's own answers never asked
about, and every answer matched back to an id that was actually sent.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import model_answers, model_proposals
from app.services.pseudonymise import code_for, install_salt, pseudonymise

SALT = install_salt("test-secret")


@pytest.fixture(autouse=True)
def _cache_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "model_proposals.json"
    monkeypatch.setattr(model_answers, "cache_path", lambda: path)
    monkeypatch.setattr(model_answers, "_cache", None)
    return path


def _tx(id_: str, name: str, description: str | None, amount: float, **extra: object) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=date(2026, 5, 1),
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban="NL91ABNA0417164300",
        description=description,
        **extra,
    )


async def _seed(db: AsyncSession) -> None:
    existing = set((await db.execute(select(Category.id))).scalars().all())
    for cid in ("cat_personal_care", "cat_other_fixed_costs", "cat_groceries"):
        if cid not in existing:
            db.add(Category(id=cid, name=cid, monthly_budget=0.0))
    db.add_all(
        [
            _tx("t1", "Kapsalon Anna", "knippen", -32.5),
            _tx("t2", "Kapsalon Anna", "knippen", -32.5),
            _tx("t3", "Kapsalon Anna", "verven", -61.0),
            _tx("t4", "J. Pouw", "zakgeld mei", -25.0),
            _tx("t5", "Albert Heijn 1234", None, -12.4, is_manual_override=True),
        ]
    )
    await db.flush()


@pytest.mark.asyncio
async def test_what_would_be_sent_is_one_line_per_counterparty_with_names_coded(db_session: AsyncSession) -> None:
    await _seed(db_session)

    groups = await model_proposals.pending_groups(db_session, SALT)

    assert [g["rows"] for g in groups] == [3, 1]  # the most-used first
    assert groups[0]["counterparty"] == "Kapsalon Anna"
    assert groups[0]["description"] == "knippen"  # the most frequent line of the group
    assert groups[1]["counterparty"] == code_for("J. Pouw", SALT)
    assert all("Albert Heijn" not in g["counterparty"] for g in groups)  # the reader's own answer


@pytest.mark.asyncio
async def test_a_run_sends_no_amount_or_account_and_keeps_only_answers_to_ids_it_sent(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session)
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        reply = {
            "proposals": [
                {"id": "g0", "category_id": "cat_personal_care", "certainty": "certain", "alternatives": [],
                 "reason": "Een kapper."},
                {"id": "g1", "category_id": "cat_nonexistent", "certainty": "certain", "alternatives": [],
                 "reason": "?"},
                {"id": "g99", "category_id": "cat_groceries", "certainty": "certain", "alternatives": [],
                 "reason": "invented"},
            ]
        }
        return httpx.Response(200, json={"stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": json.dumps(reply)}]})

    real_client = httpx.AsyncClient
    # httpx is imported inside the run (the boot graph must not carry it for an opt-in), so the
    # client is replaced on the package itself.
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: type("S", (), {"SECRET_KEY": "test-secret"})())

    counts = await model_proposals.run(db_session, api_key="k", language="Dutch")

    prompt = sent[0]["messages"][0]["content"]
    for leak in ("32.5", "61", "NL91ABNA0417164300", "2026-05-01", "Pouw", "Albert Heijn"):
        assert leak not in prompt, leak
    assert sent[0]["model"] == model_proposals.MODEL
    assert counts == {"asked": 2, "answered": 2, "dropped": 1, "held": 0}

    answers = model_answers.load_answers()
    assert answers["name:kapsalonanna"]["category_id"] == "cat_personal_care"
    assert answers["name:kapsalonanna"]["certainty"] == "certain"
    unknown = next(a for k, a in answers.items() if k != "name:kapsalonanna")
    assert unknown["category_id"] is None and unknown["certainty"] == "doubt"  # a category we do not have

    # Asked once: the same counterparties are not pending again under this prompt version.
    assert await model_proposals.pending_groups(db_session, SALT) == []


def test_the_pseudonymiser_codes_a_person_and_leaves_a_business() -> None:
    coded, n = pseudonymise("Mw T M F Streppel-Loing", SALT)
    assert n == 1 and coded.startswith("PERSON-")
    assert pseudonymise("Klap M.", SALT)[0] == pseudonymise("M. Klap", SALT)[0]
    assert pseudonymise("Bakkerij De Vries", SALT) == ("Bakkerij De Vries", 0)
    assert pseudonymise("ATTENT WONEN WELZI", SALT) == ("ATTENT WONEN WELZI", 0)
    # Each name on its own (#1468): a trade word elsewhere in the line no longer keeps a person's
    # name readable, and a legal form directly behind a name still does.
    coded, n = pseudonymise("Tikkie J. Jansen Bakkerij Stroop", SALT)
    assert n == 1 and "Jansen" not in coded and "Bakkerij Stroop" in coded
    assert pseudonymise("J. Jansen B.V.", SALT) == ("J. Jansen B.V.", 0)
    assert pseudonymise("Coolblue, B.V.", SALT) == ("Coolblue, B.V.", 0)  # the comma form (#1723) is no person
    assert pseudonymise("J. Pouw", "another install")[0] != pseudonymise("J. Pouw", SALT)[0]


@pytest.mark.asyncio
async def test_what_the_promise_names_never_leaves_inside_the_description_either(db_session: AsyncSession) -> None:
    """#1468: the fields stay home, but a bank writes the same things into the free text. An IBAN,
    a date, an amount, a person's name beside a business word and a long reference each ride in a
    description here, and none of them may reach the lines that would be sent."""
    db_session.add_all(
        [
            _tx("a1", "Verhuur Oost", "Termijn NL02RABO0123456789 huur", -750.0),
            _tx("a2", "Webwinkel Noord", "Aankoop 05-05-2026 14:32 kado", -20.0),
            _tx("a3", "Eetcafe Zuid", "Terugbetaling EUR 12,50 etentje", 12.5),
            _tx("a4", "Vriendenclub Oost", "Tikkie J. Jansen Bakkerij Stroop", -8.0),
            _tx("a5", "Sportclub West", "Kenmerk 1234567890123 contributie", -30.0),
            # A name that is only boilerplate goes as nothing, not as the raw text it was stripped of.
            _tx("a6", "BEA, Apple Pay", "Bakkerij Stroop", -3.0),
        ]
    )
    await db_session.flush()

    groups = await model_proposals.pending_groups(db_session, SALT)

    sent = " | ".join(f"{g['counterparty']} {g['description']}" for g in groups)
    for leak in ("NL02RABO0123456789", "0123456789", "05-05-2026", "2026", "14:32", "12,50", "Jansen",
                 "1234567890123", "BEA", "Apple Pay"):
        assert leak not in sent, leak
    # What is left is still the line: the words that say what was paid for survive.
    assert {g["counterparty"]: g["description"] for g in groups} == {
        "Verhuur Oost": "Termijn huur",
        "Webwinkel Noord": "Aankoop kado",
        "Eetcafe Zuid": "Terugbetaling etentje",
        "Vriendenclub Oost": f"Tikkie {code_for('J. Jansen', SALT)} Bakkerij Stroop",
        "Sportclub West": "Kenmerk contributie",
        "": "Bakkerij Stroop",
    }


@pytest.mark.asyncio
async def test_each_form_the_promise_names_is_taken_out_on_the_way_out(db_session: AsyncSession) -> None:
    """#1723: each form below reached the lines that would be sent — an amount after a word, also
    with a dot for the thousands; a currency code against the figure or after it; a date with no
    spaces and a time written with an h; a surname in the three mirror shapes a bank writes; the
    last digits of a masked card number. None of them may be in what would be sent."""
    db_session.add_all(
        [
            _tx("f1", "Verhuur Oost", "Huur mei 750", -750.0),
            _tx("f2", "Verhuur West", "Huur mei 1.250", -1250.0),
            _tx("f3", "Eetcafe Zuid", "Terugbetaling EUR12.50 etentje", 12.5),
            _tx("f4", "Eetcafe Noord", "Terugbetaling 13.60EUR etentje", 13.6),
            _tx("f5", "Reisbureau Oost", "Aanbetaling 45 USD reis", -41.0),
            _tx("f6", "Webwinkel Noord", "Aankoop 05mei2026 kado", -20.0),
            _tx("f7", "Webwinkel Zuid", "Aankoop 07JUN26 kado", -20.0),
            _tx("f8", "Webwinkel West", "Aankoop 13h52 kado", -20.0),
            _tx("f9", "JANSEN VAN DER J", "zakgeld", -25.0),
            _tx("f10", "Pouwels, M.", "zakgeld", -25.0),
            _tx("f11", "Van Dijk K", "zakgeld", -25.0),
            _tx("f12", "Tankstation Oost", "Betaalpas ****4821 tanken", -60.0),
            _tx("f13", "Tankstation West", "Kaart XXXX XXXX XXXX 9313 tanken", -60.0),
            # The counterparty's own name keeps a short number: a store number, which is what the
            # model needs to name the shop. The description line keeps none.
            _tx("f14", "Albert Heijn 1234", "boodschappen 86", -86.0),
        ]
    )
    await db_session.flush()

    groups = await model_proposals.pending_groups(db_session, SALT)

    # A person's code is hex, and may hold any of the digits below by chance: it is read without it.
    sent = re.sub(r"PERSON-[0-9A-F]{6}", "", " | ".join(f"{g['counterparty']} {g['description']}" for g in groups))
    for leak in ("750", "1.250", "250", "12.50", "13.60", "EUR", "45", "USD", "05mei2026", "mei2026", "2026",
                 "07JUN26", "13h52", "52", "JANSEN", "Pouwels", "Dijk", "4821", "9313", "86"):
        assert leak not in sent, leak
    assert {g["counterparty"]: g["description"] for g in groups} == {
        "Verhuur Oost": "Huur mei",
        "Verhuur West": "Huur mei",
        "Eetcafe Zuid": "Terugbetaling etentje",
        "Eetcafe Noord": "Terugbetaling etentje",
        "Reisbureau Oost": "Aanbetaling reis",
        "Webwinkel Noord": "Aankoop kado",
        "Webwinkel Zuid": "Aankoop kado",
        "Webwinkel West": "Aankoop kado",
        # The same person gets the same code however the bank writes the name.
        code_for("J. Jansen", SALT): "zakgeld",
        code_for("M. Pouwels", SALT): "zakgeld",
        code_for("K. van Dijk", SALT): "zakgeld",
        "Tankstation Oost": "Betaalpas tanken",
        "Tankstation West": "Kaart tanken",
        "Albert Heijn 1234": "boodschappen",
    }


@pytest.mark.asyncio
async def test_another_providers_legacy_key_is_never_sent_to_anthropic(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1468: the legacy single key holds whichever provider the copilot was set up with. On an
    OpenAI install it is an OpenAI key, and the proposals only ever call api.anthropic.com — so it
    counts there only while the copilot's provider is Anthropic, everywhere the key is asked about."""
    settings = get_settings()
    monkeypatch.setattr(settings, "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_ANTHROPIC", "")
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY", "sk-legacy")
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "openai")

    async def must_not_run(*_args: object, **_kwargs: object) -> dict[str, int]:
        raise AssertionError("the proposals ran with another provider's key")

    monkeypatch.setattr(model_proposals, "run", must_not_run)

    assert model_proposals.proposals_key(settings) == ""
    assert await model_proposals.run_if_enabled() is None
    assert (await client.get("/api/v1/questions/proposals/preview")).json()["key_configured"] is False
    assert (await client.post("/api/v1/questions/proposals/run")).json()["started"] is False
    catalog = (await client.get("/api/v1/system/integrations")).json()["items"]
    assert next(i for i in catalog if i["key"] == "anthropic_proposals")["status"] == "off"

    # The same legacy key on an install whose copilot runs on Anthropic is Anthropic's.
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "anthropic")
    assert model_proposals.proposals_key(settings) == "sk-legacy"
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_ANTHROPIC", "sk-ant")
    assert model_proposals.proposals_key(settings) == "sk-ant"


def test_the_reasons_come_in_the_readers_language() -> None:
    assert model_proposals.language_for("nl") == "Dutch"
    assert model_proposals.language_for('"de"') == "German"
    assert model_proposals.language_for(None) == "English"


def _refused() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", model_proposals.API_URL)
    response = httpx.Response(401, request=request, text='{"error": "invalid x-api-key sk-ant-SECRET"}')
    return httpx.HTTPStatusError("invalid x-api-key sk-ant-SECRET", request=request, response=response)


def _said(status: int, text: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", model_proposals.API_URL)
    response = httpx.Response(status, request=request, text=text)
    return httpx.HTTPStatusError(f"status {status}", request=request, response=response)


# Anthropic's own answer when the account's credit has run out.
_CREDIT = (
    '{"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit '
    'balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade '
    'or purchase credits."}}'
)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (_refused(), "key_refused"),
        (httpx.ConnectError("could not resolve api.anthropic.com"), "unreachable"),
        (httpx.ConnectTimeout("connect timed out"), "unreachable"),
        (httpx.ReadTimeout("read timed out"), "no_answer"),
        (RuntimeError("the proposals service kept answering with a retryable status"), "no_answer"),
        (ValueError("Expecting value: line 1 column 1 (char 0)"), "no_answer"),
        (_said(400, _CREDIT), "credit_exhausted"),
        (_said(402, _CREDIT.replace("invalid_request_error", "billing_error")), "credit_exhausted"),
        (_said(400, '{"type": "error", "error": {"message": "max_tokens: too large"}}'), "no_answer"),
    ],
)
def test_each_failure_has_its_plain_reason(error: Exception, reason: str) -> None:
    """#1383, her answer B5 of 24 September 2026: the reasons, in the switch's own words. A
    connection that timed out while connecting never reached the service; a read that timed out did.
    A credit that ran out is its own reason only when the service says so (her answer of 25
    September 2026); any other refusal is still no answer."""
    assert model_proposals.failure_reason(error) == reason


@pytest.mark.asyncio
async def test_a_failed_call_keeps_the_reason_and_never_the_errors_text(
    db_session: AsyncSession, _cache_in_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reason is kept at the model's call, what was already answered stays, and the raw error —
    here with a key in it — stays in the log and out of the file."""
    await _seed(db_session)
    model_answers.save_answers({"name:earlier": {"category_id": "cat_groceries"}})

    async def refused(*_: object, **__: object) -> list[dict]:
        raise _refused()

    monkeypatch.setattr(model_proposals, "_call", refused)
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: type("S", (), {"SECRET_KEY": "test-secret"})())

    with pytest.raises(httpx.HTTPStatusError):
        await model_proposals.run(db_session, api_key="k")
    assert model_answers.load_failure() == "key_refused"
    assert "name:earlier" in model_answers.load_answers()
    stored = _cache_in_tmp.read_text(encoding="utf-8")
    assert "invalid x-api-key" not in stored
    assert "sk-ant" not in stored


@pytest.mark.asyncio
async def test_an_error_that_is_not_the_models_leaves_the_switch_alone(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that answered and then failed on its own work (re-filing, a commit) did not fail to get
    an answer: the line must not say "no answer" under a switch that just answered."""
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")

    async def answered_then_failed(db: AsyncSession, **_: object) -> dict[str, int]:
        model_answers.save_answers({"name:kapsalonanna": {"category_id": "cat_personal_care"}})
        raise ValueError("the re-filing after the answers failed")

    monkeypatch.setattr(model_proposals, "run", answered_then_failed)

    assert await model_proposals.run_if_enabled() is None
    assert model_answers.load_failure() is None
    assert "name:kapsalonanna" in model_answers.load_answers()


@pytest.mark.asyncio
async def test_a_second_run_is_not_started_while_one_is_going(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner, 24 September 2026: one run at a time. "Try again" during the nightly job must not
    send the same lines to Anthropic twice."""
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")
    calls: list[str] = []

    async def counted(db: AsyncSession, **_: object) -> dict[str, int]:
        calls.append("run")
        return {"asked": 0, "answered": 0, "dropped": 0, "held": 0}

    monkeypatch.setattr(model_proposals, "run", counted)
    async with model_proposals._RUN_LOCK:
        assert await model_proposals.run_if_enabled() is None
    assert calls == []
    assert await model_proposals.run_if_enabled() is not None
    assert calls == ["run"]


@pytest.mark.asyncio
async def test_the_log_carries_the_kind_and_the_status_never_anthropics_text(
    own_session: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The owner let Anthropic's own error text into the log on 24 September 2026, through the
    redaction filter. A refusal can echo what was sent, and a shop's name is nothing the filter
    knows, so the log keeps the kind and the status, as every copilot call does, and never the text;
    the reason stays the switch's (#2154, item 5)."""
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")
    request = httpx.Request("POST", model_proposals.API_URL)
    response = httpx.Response(
        400, request=request, text='{"error": "credit balance too low; counterparty Bakkerij Echo"}'
    )

    async def refused(db: AsyncSession, **_: object) -> dict[str, int]:
        raise httpx.HTTPStatusError("bad request: Bakkerij Echo", request=request, response=response)

    monkeypatch.setattr(model_proposals, "run", refused)
    with caplog.at_level("WARNING", logger=model_proposals.logger.name):
        assert await model_proposals.run_if_enabled() is None
    lines = [r.getMessage() for r in caplog.records if r.name == model_proposals.logger.name]
    assert lines == ["category proposals failed: HTTPStatusError, status 400"]
    assert "Bakkerij Echo" not in caplog.text


@pytest.mark.asyncio
async def test_the_catalogue_says_failing_when_the_switch_does(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner, 24 September 2026: the catalogue shows the switch's status — one truth."""
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")

    async def status() -> str:
        items = (await client.get("/api/v1/system/integrations")).json()["items"]
        return next(i["status"] for i in items if i["key"] == "anthropic_proposals")

    assert await status() == "in_use"
    model_answers.save_answers({}, "key_refused")
    assert await status() == "failing"


@pytest.mark.asyncio
async def test_nothing_left_to_ask_clears_the_reason(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader answered every remaining counterparty by hand after a failure: nothing is pending,
    nothing can fail, and the line must not stand for good with "Try again" doing nothing."""
    model_answers.save_answers({"name:earlier": {"category_id": "cat_groceries"}}, "unreachable")
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: type("S", (), {"SECRET_KEY": "test-secret"})())

    counts = await model_proposals.run(db_session, api_key="k")
    assert counts["asked"] == 0
    assert model_answers.load_failure() is None
    assert "name:earlier" in model_answers.load_answers()


def test_a_reason_this_build_does_not_know_is_no_reason(_cache_in_tmp: Path) -> None:
    """The preview's response model names five codes; any other string in the file must not reach
    it, or the whole preview answers 500."""
    _cache_in_tmp.write_text(json.dumps({"answers": {}, "failure": "some raw error text"}), encoding="utf-8")
    assert model_answers.load_failure() is None


def test_a_file_that_cannot_be_read_is_a_reason_of_its_own(_cache_in_tmp: Path) -> None:
    """#1581: a file that is there and cannot be read leaves every answer unused, so nothing is
    vetoed, and it gave no reason: the switch read as working. No file at all is a model never
    asked, which is no failure."""
    assert model_answers.load_failure() is None
    for unreadable in ("{not json", json.dumps(["answers"]), json.dumps({"failure": "key_refused"})):
        _cache_in_tmp.write_text(unreadable, encoding="utf-8")
        assert model_answers.load_answers() == {}
        assert model_answers.load_failure() == "unreadable"


@pytest.mark.asyncio
async def test_the_switch_and_the_catalogue_say_an_unreadable_file_does_not_work(
    client: httpx.AsyncClient, _cache_in_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One truth (the owner, 24 September 2026), and the truth is that no answer is used (#1581)."""
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")
    _cache_in_tmp.write_text("{not json", encoding="utf-8")

    preview = (await client.get("/api/v1/questions/proposals/preview")).json()
    assert preview["failure"] == "unreadable"
    items = (await client.get("/api/v1/system/integrations")).json()["items"]
    assert next(i["status"] for i in items if i["key"] == "anthropic_proposals") == "failing"


@pytest.mark.asyncio
async def test_the_failure_stands_until_the_first_proposal_that_succeeds(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session)
    model_answers.save_answers({}, "key_refused")
    replies: list[list[dict]] = [
        [],  # a reply with no proposal in it: nothing has succeeded yet
        [{"id": "g0", "category_id": "cat_personal_care", "certainty": "likely", "alternatives": [],
          "reason": "Een kapper."}],
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        reply = {"proposals": replies.pop(0)}
        return httpx.Response(200, json={"stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": json.dumps(reply)}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: type("S", (), {"SECRET_KEY": "test-secret"})())

    # The service answered, so the key was not refused: a reply with no proposal in it is no answer
    # (her answer of 25 September 2026), and that stands until a proposal succeeds.
    await model_proposals.run(db_session, api_key="k")
    assert model_answers.load_failure() == "no_answer"

    await model_proposals.run(db_session, api_key="k")
    assert model_answers.load_failure() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
async def test_a_reply_the_model_did_not_finish_is_no_answer(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, stop_reason: str
) -> None:
    """Her answer of 25 September 2026: a model that refuses, or runs into its length, gave no
    answer, and the switch says so instead of keeping a reason from before."""
    await _seed(db_session)
    model_answers.save_answers({}, "unreachable")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"stop_reason": stop_reason, "content": []})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.core.config.get_settings",
                        lambda: type("S", (), {"SECRET_KEY": "test-secret"})())

    counts = await model_proposals.run(db_session, api_key="k")
    assert counts["answered"] == 0
    assert model_answers.load_failure() == "no_answer"


@pytest.mark.asyncio
async def test_the_preview_says_the_credit_ran_out(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fourth reason reaches the switch: a code the preview did not know was dropped before it,
    and the response model would have refused it."""
    model_answers.save_answers({}, "credit_exhausted")
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)

    preview = (await client.get("/api/v1/questions/proposals/preview")).json()
    assert preview["failure"] == "credit_exhausted"


@pytest.mark.asyncio
async def test_the_preview_says_why_only_while_it_is_switched_on(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_answers.save_answers({}, "key_refused")
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "k")
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", False)

    assert (await client.get("/api/v1/questions/proposals/preview")).json()["failure"] is None

    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    preview = (await client.get("/api/v1/questions/proposals/preview")).json()
    assert preview["enabled"] is True
    assert preview["failure"] == "key_refused"

    # Switched on, but with no key the job never runs: nothing to say "not working" about.
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_ANTHROPIC", "")
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY", "")
    assert (await client.get("/api/v1/questions/proposals/preview")).json()["failure"] is None


@pytest.mark.parametrize(
    ("line", "gone", "kept"),
    [
        ("Termijn NL02 RABO 0123 4567 89 huur", "NL02", "huur"),
        ("Termijn NL02RABO0123456789 huur", "NL02RABO", "huur"),
        ("Aankoop 05-05-2026 14:32 kado", "05-05", "kado"),
        ("Aankoop 05-05 kado", "05-05", "kado"),
        ("Aankoop 5/5 kado", "5/5", "kado"),
        ("Contributie 5 mei 2026", "mei", "Contributie"),
        ("Contributie mei 2026", "2026", "Contributie"),
        ("Terugbetaling € 12 etentje", "12", "etentje"),
        ("Terugbetaling 1.234,56 EUR etentje", "1.234", "etentje"),
        ("Terugbetaling 12 euro etentje", "12", "etentje"),
        ("Terugbetaling 12,- etentje", "12,-", "etentje"),
        ("Factuur 2026004517 abonnement", "2026004517", "abonnement"),
        ("Albert Heijn 1234", "", "Albert Heijn 1234"),
        ("zakgeld mei", "", "zakgeld mei"),
    ],
)
def test_the_scrub_takes_out_what_the_promise_names_and_keeps_a_store_number(line: str, gone: str, kept: str) -> None:
    """#1468: every IBAN, date, time, amount written as one and long digit run leaves the line; a
    short bare number stays, because nothing tells it from a store number."""
    scrubbed = model_proposals._scrub(line)
    if gone:
        assert gone not in scrubbed
    assert kept in scrubbed


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("Starbucks ¥1200", "Starbucks"),
        ("Starbucks 1200¥", "Starbucks"),
        ("PAYPAL *SHOP 1200 JPY", "PAYPAL *SHOP"),
        ("Tim Hortons CAD 45", "Tim Hortons"),
        ("AMZN 1200 SEK", "AMZN"),
        ("Uber 4500 KRW", "Uber"),
        ("Coffee AUD 12", "Coffee"),
        ("Kiosk 120 kr", "Kiosk"),
        ("Kiosk kr 120", "Kiosk"),
        ("1.234,56 kr", ""),
        ("12,34 zł", ""),
        ("Bistro 45 zł", "Bistro"),
        ("₹1,234", ""),
        ("₩12000", ""),
        ("Ramen 1200円", "Ramen"),
    ],
)
def test_an_amount_in_a_counterparty_name_leaves_in_no_currency(name: str, kept: str) -> None:
    """An amount the bank wrote into the name goes whatever its currency, written with a sign or a
    code (#1849): the euro, the dollar, the pound and the franc were the only four it knew, so a yen,
    a krona or a won went to the provider as written. A store number with no currency stays."""
    scrubbed = model_proposals._scrub(name)
    assert scrubbed == kept, scrubbed
    assert model_proposals._scrub(name, description=True) == kept
    assert model_proposals._scrub("Albert Heijn 1234") == "Albert Heijn 1234"


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("Betaald 1 234 567,89 PLN", "Betaald"),
        ("Betaald 1 234,56 EUR", "Betaald"),
        ("Betaling 1 234,56 kr huur", "Betaling huur"),
        ("Huur 1'234.50 CHF", "Huur"),
        ("Huur CHF 1\N{RIGHT SINGLE QUOTATION MARK}234.50", "Huur"),
        ("Betaald 1\N{NARROW NO-BREAK SPACE}234,56 EUR", "Betaald"),
        ("Betaald 1\N{NO-BREAK SPACE}234,56 kr", "Betaald"),
        ("Kiosk 1 200 kr", "Kiosk"),
        ("Betaald 12'500", "Betaald"),
        ("Betaald 1'250", "Betaald"),
        ("Betaald 1 250", "Betaald"),
        ("Huur juni, 1 234 567,89 PLN", "Huur juni"),
        # A phone number is no grouped amount: beside another digit run it leaves whole, as before.
        ("Bel 020 123 4567", "Bel"),
        ("Bel 0612 345 678", "Bel"),
    ],
)
def test_an_amount_grouped_by_a_space_or_an_apostrophe_leaves_whole(name: str, kept: str) -> None:
    """#2144: `_AMOUNT` grouped thousands only by a dot or a comma, so "1 234 567,89 PLN" lost only
    its last group and "Betaald 1 234" reached the provider; the log filter reads these since #2105."""
    scrubbed = model_proposals._scrub(name)
    assert scrubbed == kept, scrubbed
    assert model_proposals._scrub(name, description=True) == kept


def test_the_catalog_says_the_first_round_runs_when_it_is_switched_on() -> None:
    """Switching the proposals on asks at once (`POST /questions/proposals/run`), so the list of
    external services may not say it waits for the night (#1590)."""
    from app.services.integrations_catalog import _CATALOG

    entry = next(item for item in _CATALOG if item.key == "anthropic_proposals")
    assert "straight away when switched on" in entry.purpose
    assert entry.trigger.startswith("When category proposals are switched on")


def test_the_scrub_normalises_every_run_of_white_space() -> None:
    """Two lines that differ only in a newline or a tab are one line, and neither is sent."""
    assert model_proposals._scrub("Bakkerij\tStroop\n") == model_proposals._scrub("Bakkerij Stroop") == "Bakkerij Stroop"
