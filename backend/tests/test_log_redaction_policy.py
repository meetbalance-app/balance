from __future__ import annotations

import io
import json
import logging
import sys
import time

import pytest

from app.core.logging import JsonLogFormatter, SensitiveDataFilter
from app.core.redaction import redact_sensitive_text


def test_redact_sensitive_text_masks_iban_email_bearer_and_names() -> None:
    raw = (
        'payload={"counterparty_name":"Jane Doe"} '
        "counterparty_name=John Doe "
        "iban=NL91ABNA0417164300 "
        "email=john.doe@example.com "
        "Authorization: Bearer abc.def.ghi"
    )

    redacted = redact_sensitive_text(raw)

    assert "Jane Doe" not in redacted
    assert "John Doe" not in redacted
    assert "NL91ABNA0417164300" not in redacted
    assert "john.doe@example.com" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "[NAME_REDACTED]" in redacted
    assert "[IBAN_REDACTED]" in redacted
    assert "[EMAIL_REDACTED]" in redacted
    assert "Authorization: Bearer [REDACTED]" in redacted


def test_redact_masks_bare_amount_fields_but_not_counts() -> None:
    raw = "balance=1234.56 amount=-99,90 saldo: 50000 retries=3 status=404 duration_ms=120"
    redacted = redact_sensitive_text(raw)
    assert "1234.56" not in redacted
    assert "99,90" not in redacted
    assert "50000" not in redacted
    assert redacted.count("[AMOUNT_REDACTED]") == 3
    # Non-money numerics must survive — they are the diagnostic signal.
    assert "retries=3" in redacted
    assert "status=404" in redacted
    assert "duration_ms=120" in redacted


def test_redact_masks_url_credentials() -> None:
    redacted = redact_sensitive_text("db=postgresql://admin:s3cr3t@db.host:5432/balance")
    assert "s3cr3t" not in redacted
    assert "admin" not in redacted
    assert "postgresql://[REDACTED]@db.host:5432/balance" in redacted
    # A credential-less SQLite URL is untouched.
    assert redact_sensitive_text("sqlite+aiosqlite:///./data/balance.db") == (
        "sqlite+aiosqlite:///./data/balance.db"
    )


def test_redact_consumes_bare_bearer_token() -> None:
    # The token after "Bearer" must be consumed, not just the word "Bearer".
    redacted = redact_sensitive_text("called with Bearer eyJ0eXAientirelysecret.payload.sig here")
    assert "eyJ0eXAientirelysecret" not in redacted
    assert "Bearer [REDACTED]" in redacted


def test_json_formatter_redacts_exception_traceback() -> None:
    formatter = JsonLogFormatter()
    try:
        raise ValueError("auth failed for iban=NL91ABNA0417164300")
    except ValueError:
        record = logging.LogRecord(
            "t", logging.ERROR, __file__, 1, "boom", (), sys.exc_info()
        )
    payload = json.loads(formatter.format(record))
    assert "exception" in payload
    assert "NL91ABNA0417164300" not in payload["exception"]
    assert "[IBAN_REDACTED]" in payload["exception"]


def test_sensitive_data_filter_redacts_runtime_log_output() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(SensitiveDataFilter())

    logger = logging.getLogger("tests.redaction.runtime")
    original_handlers = list(logger.handlers)
    original_level = logger.level
    original_propagate = logger.propagate

    try:
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False

        logger.info(
            "sync-failure counterparty_name=Alice Example iban=NL91ABNA0417164300"
        )

        payload = json.loads(stream.getvalue().strip())
        assert payload["level"] == "INFO"
        assert "Alice Example" not in payload["message"]
        assert "NL91ABNA0417164300" not in payload["message"]
        assert "[NAME_REDACTED]" in payload["message"]
        assert "[IBAN_REDACTED]" in payload["message"]
    finally:
        logger.handlers.clear()
        for existing in original_handlers:
            logger.addHandler(existing)
        logger.setLevel(original_level)
        logger.propagate = original_propagate


# ── Redaction gaps surfaced by CodeQL #12 (Enable Banking error bodies) ────────
#
# Each case is a shape that a real Enable Banking 4xx body can carry and that the
# original filter let through unredacted. The assertions prove the *sensitive value*
# is gone — over-masking (e.g. swallowing an adjacent word) is the accepted safe
# direction for a redaction filter, so we never assert that neighbouring text survives.


def test_iban_grouped_and_spaced_is_redacted() -> None:
    # Canonical printed IBAN form (groups of four). The original _IBAN_RE only
    # matched the compact form, so this survived in clear text.
    redacted = redact_sensitive_text("IBAN NL91 ABNA 0417 1643 00 blocked")
    assert "NL91 ABNA 0417 1643 00" not in redacted
    assert "NL91" not in redacted
    assert "[IBAN_REDACTED]" in redacted


def test_iban_lowercase_in_json_is_redacted() -> None:
    # _IBAN_RE was the only pattern without (?i); a lowercased IBAN slipped through.
    redacted = redact_sensitive_text('{"iban":"nl91abna0417164300"}')
    assert "nl91abna0417164300" not in redacted
    assert "[IBAN_REDACTED]" in redacted


def test_owner_name_field_is_redacted() -> None:
    # `_`-prefixed name fields (owner_name, creditor_name, …) defeated the \b anchor
    # in the name patterns, so the counterparty's real name leaked.
    kv = redact_sensitive_text("owner_name: Jan de Vries")
    assert "Jan de Vries" not in kv
    assert "[NAME_REDACTED]" in kv

    js = redact_sensitive_text('{"owner_name":"Jan de Vries"}')
    assert "Jan de Vries" not in js
    assert "[NAME_REDACTED]" in js


def test_nested_json_balance_amount_is_redacted() -> None:
    # _AMOUNT_KV_RE needs field:value adjacency; a nested {"amount": …} object
    # separated the field name from the number, so the balance survived.
    redacted = redact_sensitive_text(
        '{"balance":{"amount":"1234.56","currency":"EUR"}}'
    )
    assert "1234.56" not in redacted
    assert "[AMOUNT_REDACTED]" in redacted


def test_plain_compact_iban_still_redacted() -> None:
    # The pre-existing baseline must keep working after widening the pattern.
    redacted = redact_sensitive_text("iban=NL91ABNA0417164300")
    assert "NL91ABNA0417164300" not in redacted
    assert "[IBAN_REDACTED]" in redacted


# ── Card numbers (Luhn-gated) and E.164 phone numbers ──────────────────────────


def test_redacts_luhn_valid_card_numbers() -> None:
    assert "[CARD_REDACTED]" in redact_sensitive_text("card 4111111111111111 number")
    # Space-separated grouping is still caught.
    assert "[CARD_REDACTED]" in redact_sensitive_text("paid with 4111 1111 1111 1111 today")


def test_does_not_redact_non_luhn_digit_runs() -> None:
    # A 16-digit run that fails the Luhn check is not a card and must be left intact
    # (avoids clobbering request ids / references).
    out = redact_sensitive_text("ref 4111111111111112 xyz")
    assert "[CARD_REDACTED]" not in out
    assert "4111111111111112" in out


def test_redacts_e164_phone_numbers() -> None:
    assert "[PHONE_REDACTED]" in redact_sensitive_text("phone +31612345678 here")


def test_phone_and_card_patterns_leave_plain_amounts_alone() -> None:
    out = redact_sensitive_text("total 1234.56 eur and 42 items")
    assert "[PHONE_REDACTED]" not in out
    assert "[CARD_REDACTED]" not in out
    assert "1234.56" in out


# ── truncation must bound the substitution work, not just the output ──


def test_max_length_truncates_before_substitution_not_after() -> None:
    """The cap must bound the regex work on pathological input; a naive truncate-after
    still scans the full string first. Sensitive data inside the kept prefix must still
    redact (truncating first must not skip substitution on what's kept)."""
    text = "x" * 400 + " iban=NL91ABNA0417164300 email=john.doe@example.com " + "y" * 200
    out = redact_sensitive_text(text, max_length=500)
    assert "NL91ABNA0417164300" not in out
    assert "john.doe@example.com" not in out
    assert out.endswith("…")
    assert len(out) <= 501


def test_max_length_bounds_pathological_input_cost() -> None:
    huge = "a" * 2_000_000 + " iban=NL91ABNA0417164300"
    out = redact_sensitive_text(huge, max_length=100)
    assert len(out) <= 101


# ── a long logged string reads in linear time (#2171, item 9) ──
# The filter runs every record through these patterns with no length cap (`SensitiveDataFilter`).
# The e-mail pattern's unbounded local part, and the URL-credentials pattern's unbounded scheme,
# were retried from every start in a long run of letters: 50,000 of them took seconds, on the
# event loop when a request logged them. CPU time, not the wall clock, so a busy box does not
# make it red; and a bound far from both sides: the bounded patterns read each line in at most
# half a second, the unbounded ones took 49 to 85 s of CPU time on them (measured on 16 October 2026; the
# first two lines are longer than the third because on 50,000 letters they took only 6 and 18 s).


@pytest.mark.parametrize(
    "text",
    ["a" * 100_000, "AB" * 100_000 + "$1", "a" * 50_000 + "@" + "b." * 25_000],
    ids=["letters", "capitals-and-a-dollar", "an-at-and-a-long-domain"],
)
def test_a_long_run_of_letters_is_read_in_linear_time(text: str) -> None:
    started = time.process_time()
    redact_sensitive_text(text)
    assert time.process_time() - started < 5.0


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        ("from " + "j" * 64 + "@example.com today", "j" * 64 + "@example.com"),
        ("to first.last+tag@mail.example.org", "first.last+tag@mail.example.org"),
        ("x@y.com_z@w.org", "z@w.org"),
        ("svn+ssh-and-a-long-scheme-name://owner:hunter2-pass@host/x", "hunter2-pass"),
    ],
)
def test_the_bounded_patterns_still_mask_what_they_masked(line: str, secret: str) -> None:
    assert secret not in redact_sensitive_text(line)


@pytest.mark.parametrize(
    "line",
    [
        "Reconnect: closing stale session {} for ING/NL",
        "force_sync provider error for session={} account=1",
        "Skipped auth session touch due SQLite lock (session_id={}).",
        "Enable Banking GET /sessions/{} -> 404",
        '{{"session_id": "{}"}}',
        "{{'session_id': '{}'}}",
    ],
)
def test_a_session_id_keeps_only_its_start(line: str) -> None:
    session = "4f1c2d3e-aaaa-4bbb-8ccc-1234567890ab"

    once = redact_sensitive_text(line.format(session))

    assert once == line.format("4f1c2d3e…")
    assert redact_sensitive_text(once) == once


def test_an_id_that_is_no_session_stays_whole() -> None:
    line = "request_id=4f1c2d3e-aaaa-4bbb-8ccc-1234567890ab"
    assert redact_sensitive_text(line) == line
