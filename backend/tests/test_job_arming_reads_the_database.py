"""The prerequisite probe is RUN here, against the real schema, on an install that has a bank key.

WHY THIS FILE EXISTS, and it is the more important half of the defect it was written for.
`test_scheduler_job_arming.py` proves what the arming does with a given set of answers — it
monkeypatches `job_prerequisites` away, so it never touches a table. The one end-to-end check that
was run instead was a fresh install booted by hand, and a fresh install has the placeholder
Enable Banking app-id. `bank_linked` reads

    eb_app_id_configured(...) and <a query>

so on that install Python never evaluated the query, and the query named a column that does not
exist (`EnableBankingSession.id`; the key is `session_id`). Every install WITH a bank key raised
`AttributeError`, the broad `except` answered "everything is configured", and because the startup
line only spoke when something was parked, the whole feature did nothing and said nothing.

Three properties, each of which fails against that version:
  1. the probe answers every key it promises, without raising;
  2. it answers them on an install whose app-id IS configured — the case a fresh install cannot
     reach, and which `conftest` already sets up (`ENABLE_BANKING_APP_ID=test-app-id`);
  3. nothing about a working install is reported as a warning.
"""

from __future__ import annotations

import logging

import pytest

import app.main as main
from app.core.config import eb_app_id_configured, get_settings

pytestmark = pytest.mark.asyncio




class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.WARNING:
            self.records.append(record.getMessage())


async def test_the_probe_answers_every_key_it_promises_without_raising(own_session: None) -> None:
    answers = await main.job_prerequisites()

    assert set(answers) == set(main._JOB_PREREQUISITE.values())
    assert all(isinstance(v, bool) for v in answers.values())


async def test_the_test_environment_is_the_case_a_fresh_install_cannot_reach() -> None:
    """If this ever goes False the file above stops testing anything: the `and` short-circuits."""
    assert eb_app_id_configured(get_settings().ENABLE_BANKING_APP_ID), (
        "conftest no longer configures an Enable Banking app-id, so the bank_linked query is "
        "never evaluated here and this file cannot see the defect it exists for"
    )


async def test_a_working_install_produces_no_warning_from_the_probe(own_session: None) -> None:
    """The fallback — arm everything — is for a database that cannot be read. Reaching it on a
    healthy install means a bug in the query, and that is what went unnoticed for a release."""
    handler = _Collect()
    logger = logging.getLogger("app.main")
    logger.addHandler(handler)
    try:
        await main.job_prerequisites()
    finally:
        logger.removeHandler(handler)

    assert handler.records == [], (
        "the probe fell into its own safety net on a healthy database: " + "; ".join(handler.records)
    )


async def test_an_empty_install_parks_the_jobs_that_need_something(own_session: None) -> None:
    """End to end over the real tables: the test database has no wallet, no channel, no report
    subscription and no bank session, so those prerequisites must read False — the answer the
    parking depends on."""
    answers = await main.job_prerequisites()

    assert answers["bank_linked"] is False, "no session rows, yet the bank jobs would be armed"
    assert answers["crypto_wallet"] is False
    assert answers["notification_channel"] is False
    assert answers["report_subscription"] is False
