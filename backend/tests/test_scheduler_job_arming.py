"""A job whose prerequisite is missing does not wake up — and arms itself when it arrives.

WHAT THIS IS FOR. Thirteen of the twenty-eight scheduled registrations need something configured
before they can do anything: a linked bank, a crypto wallet, a notification channel, a report
subscription, a receipt, a foreign currency, somewhere to deliver an alert. Measured on 16
September 2026, the cost of letting them wake anyway is not memory and not CPU (all twenty-eight
together are 0.22 s of CPU a day) — it is what they do around the wake-up: 36 CoinGecko calls a
week on a box with no wallet, 44 sync tracebacks a week on a box with an app-id and no linked bank.

The two halves that must hold, and which no other test covers:
  · a missing prerequisite parks the job (no next fire time, so it never runs), and
  · a prerequisite that ARRIVES arms it again without a restart — otherwise parking would be a
    trap: link a bank, and nothing syncs until someone restarts the backend.
"""

from __future__ import annotations

from typing import Any

import pytest

import app.main as main

pytestmark = pytest.mark.asyncio


class _FakeJob:
    def __init__(self, job_id: str) -> None:
        self.id = job_id
        self.next_run_time: object | None = object()


class _FakeScheduler:
    """Enough of APScheduler to record what was paused and resumed."""

    def __init__(self, job_ids: list[str]) -> None:
        self._jobs = {job_id: _FakeJob(job_id) for job_id in job_ids}
        self.running = True
        self.paused: list[str] = []
        self.resumed: list[str] = []

    def get_job(self, job_id: str) -> _FakeJob | None:
        return self._jobs.get(job_id)

    def pause_job(self, job_id: str) -> None:
        self.paused.append(job_id)
        self._jobs[job_id].next_run_time = None

    def resume_job(self, job_id: str) -> None:
        self.resumed.append(job_id)
        self._jobs[job_id].next_run_time = object()


def _prereqs(**overrides: bool) -> dict[str, bool]:
    answer = dict.fromkeys(set(main._JOB_PREREQUISITE.values()), False)
    answer.update(overrides)
    return answer


async def test_a_fresh_install_parks_every_job_that_needs_something_it_has_not_got(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No bank, no wallet, no channel, no subscription, no receipt, one EUR account."""
    monkeypatch.setattr(main, "job_prerequisites", lambda: _async(_prereqs()))
    scheduler = _FakeScheduler(list(main._JOB_PREREQUISITE))

    armed, parked = await main.arm_conditional_jobs(scheduler)

    assert armed == []
    assert parked == sorted(main._JOB_PREREQUISITE)
    # The two that cost real calls on a box that cannot use them.
    assert "crypto_fx_refresh" in parked  # 36 CoinGecko calls a week
    assert "sync_all_accounts" in parked  # a traceback every six hours


async def test_a_bank_arriving_arms_its_jobs_without_a_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduler = _FakeScheduler(list(main._JOB_PREREQUISITE))
    monkeypatch.setattr(main, "job_prerequisites", lambda: _async(_prereqs()))
    await main.arm_conditional_jobs(scheduler)
    assert scheduler.get_job("sync_all_accounts").next_run_time is None

    monkeypatch.setattr(main, "job_prerequisites", lambda: _async(_prereqs(bank_linked=True)))
    armed, parked = await main.arm_conditional_jobs(scheduler)

    assert set(armed) == {"sync_all_accounts", "daily_token_expiry_check"}
    assert "sync_all_accounts" not in parked
    assert scheduler.resumed == ["daily_token_expiry_check", "sync_all_accounts"] or sorted(
        scheduler.resumed
    ) == ["daily_token_expiry_check", "sync_all_accounts"]


async def test_an_unreadable_prerequisite_leaves_every_job_armed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A database that cannot be read must never be the reason the sync stops running."""

    monkeypatch.setattr(main, "AsyncSessionLocal", _Exploding)

    answer = await main.job_prerequisites()

    assert answer == dict.fromkeys(set(main._JOB_PREREQUISITE.values()), True)


async def test_nothing_is_paused_twice_and_the_pass_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "job_prerequisites", lambda: _async(_prereqs(crypto_wallet=True)))
    scheduler = _FakeScheduler(list(main._JOB_PREREQUISITE))

    first_armed, first_parked = await main.arm_conditional_jobs(scheduler)
    paused_after_first = list(scheduler.paused)
    second_armed, second_parked = await main.arm_conditional_jobs(scheduler)

    assert (first_armed, first_parked) == (second_armed, second_parked)
    assert scheduler.paused == paused_after_first, "a second pass paused an already-parked job"
    assert scheduler.resumed == [], "a second pass resumed a job that was already armed"


async def test_every_prerequisite_key_is_one_the_probe_answers() -> None:
    """The map and the probe are two lists that must not drift: a job pointing at a key the probe
    never returns would be armed forever by the `.get(key, True)` fallback, silently."""
    import inspect

    source = inspect.getsource(main.job_prerequisites)
    for key in sorted(set(main._JOB_PREREQUISITE.values())):
        assert f'"{key}":' in source, f"{key} is claimed by a job but never answered by the probe"


class _Exploding:
    def __call__(self) -> Any:
        raise RuntimeError("no database")


def _async(value: dict[str, bool]) -> Any:
    async def _run() -> dict[str, bool]:
        return value

    return _run()
