"""The public demo is a sandbox for the data, and it talks to no one (#1636).

The demo subprocess started from the operator's process environment and read the operator's
`backend/.env` as well (`Settings` reads that file by its path, and the demo runs from `backend/`),
and `enforce_auth` lets everyone in there. So an anonymous visitor could have the box send requests
into its own network (an Apprise channel and its test, `/assistant/models` with an Ollama address
of their choosing), push with the operator's VAPID key, fill the data directory through report
shares, and sign a login challenge the real instance accepted, since both held one SECRET_KEY.

Measured here:

- every route that sends something out, or stores an address to send to, answers the demo gate's
  own 404 in the demo subprocess and reaches none of the calls that leave the box; the operator's
  backend keeps each of them, and the demo keeps the reads its seeded screens draw from;
- the environment `main.demo_subprocess_env` builds carries no value of the operator's file or
  process beyond what a process needs to start and the proxies it trusts, names an empty env file
  of its own, and holds a SECRET_KEY and a machine token that are not the operator's; the settings
  the demo reads from it validate as a production demo;
- a login challenge and a pending authenticator signed in the demo do not verify on the real
  instance;
- the jobs that send or fetch come off the demo's scheduler before it starts, measured on the
  source of `app.main` the way `test_sync_demo_gating.py` measures the bank jobs, because the
  registration is reachable only through the lifespan.

The demo is detected the way the routes detect it, `deps._is_demo_subprocess()`: the
`DEMO_INSTANCE` setting and the `BALANCE_DEMO_SUBPROCESS` marker, set in the environment here as
`main.py` hands them to the process it spawns. Every address below is a loopback or an RFC 5737
documentation address, so no fixture names a real network.
"""

from __future__ import annotations

import inspect
import json
import os
import stat
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from httpx import AsyncClient

import app.main as main
from app.api.v1.endpoints import reports as reports_endpoints
from app.core import pending_totp, security
from app.core.config import Settings, eb_app_id_configured, get_settings
from app.services import assistant_agent, crypto_service, llm_providers, push_notifications
from app.services import notification_channels as channel_service
from app.services import report_subscriptions as report_subscription_service

_TEST_CERT = Path(__file__).parent / "fixtures" / "test_cert.pem"
_BTC = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
# The gate's own answer, the one `/system` and `/sync` give. A handler's 404 names what it could not
# find ("Notification channel not found."), so a missing row cannot pass for the gate. The app wraps
# every error in its envelope (`detail`, `error`, `request_id`), so the detail is read out of it.
_GATE = (404, "Not found.")

# (method, path, body): every route that sends something out of the box, or stores an address to
# send to. The bodies are ones a visitor could send; the gate answers before any of them is read.
_CLOSED_IN_THE_DEMO: list[tuple[str, str, dict[str, object] | None]] = [
    (
        "POST",
        "/api/v1/notifications/subscribe",
        {"endpoint": "https://push.service.test/sub/1", "keys": {"p256dh": "key", "auth": "auth"}},
    ),
    ("POST", "/api/v1/notifications/push/test", None),
    (
        "POST",
        "/api/v1/notifications/channels",
        {"name": "Home network", "target_url": "json://127.0.0.1:11434/hook"},
    ),
    ("PATCH", "/api/v1/notifications/channels/1", {"target_url": "json://192.0.2.1/hook"}),
    ("POST", "/api/v1/notifications/channels/1/test", None),
    (
        "POST",
        "/api/v1/assistant/models",
        {"provider": "ollama", "api_key": "http://127.0.0.1:11434"},
    ),
    ("POST", "/api/v1/assistant/test", None),
    ("POST", "/api/v1/reports/share", {}),
    ("POST", "/api/v1/reports/archive/demo-arc-1/share", {}),
    ("POST", "/api/v1/reports/subscriptions", {}),
    ("PATCH", "/api/v1/reports/subscriptions/demo-sub-monthly", {}),
    ("POST", "/api/v1/reports/subscriptions/demo-sub-monthly/test", None),
    ("POST", "/api/v1/crypto/wallets", {"label": "Mine", "blockchain": "BTC", "address": _BTC}),
    ("POST", "/api/v1/crypto/wallets/demo-wallet-btc/sync", None),
]


@contextmanager
def _process(*, demo_instance: bool, marker: bool) -> Iterator[None]:
    """The environment a backend process starts with, as `main.py` sets it for the demo. Settings
    are cached, so the cache is dropped once the environment is set and again once it is back."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DEMO_INSTANCE", "true" if demo_instance else "false")
            if marker:
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            else:
                mp.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)
            get_settings.cache_clear()
            yield
    finally:
        get_settings.cache_clear()


@pytest.fixture
def demo_subprocess() -> Iterator[None]:
    """The process `main.py` spawns on :8100: the flag and the marker."""
    with _process(demo_instance=True, marker=True):
        yield


@pytest.fixture
def doors_out(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each call by which these routes leave the box, replaced by a note that it was made."""
    opened: list[str] = []

    def door(name: str) -> Callable[..., Awaitable[None]]:
        async def opened_door(*_args: object, **_kwargs: object) -> None:
            opened.append(name)
            raise AssertionError(f"reached out of the box: {name}")

        return opened_door

    for module, attribute, name in (
        (channel_service, "send_test_notification", "notification channel"),
        (push_notifications, "send_push", "web push"),
        (llm_providers, "list_models", "AI provider models"),
        (assistant_agent, "test_connection", "AI provider test"),
        (reports_endpoints, "generate_report_pdf_bytes", "report render"),
        (reports_endpoints, "send_report_email", "report mail"),
        (report_subscription_service, "dispatch_subscription_once", "report schedule"),
        (crypto_service, "sync_wallet", "blockchain lookup"),
    ):
        monkeypatch.setattr(module, attribute, door(name))
    return opened


@pytest.mark.parametrize(
    ("method", "path", "body"),
    _CLOSED_IN_THE_DEMO,
    ids=[f"{method} {path}" for method, path, _ in _CLOSED_IN_THE_DEMO],
)
async def test_no_route_out_of_the_box_exists_in_the_demo(
    client: AsyncClient,
    demo_subprocess: None,
    doors_out: list[str],
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    resp = await client.request(method, path, json=body)

    assert (resp.status_code, resp.json()["detail"]) == _GATE
    assert doors_out == []


async def test_the_operators_backend_keeps_every_route(
    client: AsyncClient, doors_out: list[str]
) -> None:
    """`DEMO_INSTANCE` without the marker is the operator's backend, the one that spawns the demo.
    The gate reads both, as every demo gate has since #1117, so nothing changes there."""
    with _process(demo_instance=True, marker=False):
        channel = await client.post(
            "/api/v1/notifications/channels",
            json={"name": "Phone", "target_url": "gotifys://gotify.example.org/balance-test"},
        )
        wallet = await client.post(
            "/api/v1/crypto/wallets", json={"label": "Cold", "blockchain": "BTC", "address": _BTC}
        )
        await client.post(f"/api/v1/notifications/channels/{channel.json()['id']}/test")

    assert (channel.status_code, wallet.status_code) == (201, 201)
    # The test went as far as the call out of the box, which this fixture keeps shut.
    assert doors_out == ["notification channel"]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/notifications/channels",
        "/api/v1/notifications/presets",
        "/api/v1/notifications/subscriptions",
        "/api/v1/notifications/vapid-key",
        "/api/v1/crypto/wallets",
    ],
)
async def test_the_demo_keeps_the_reads_its_seeded_screens_draw(
    client: AsyncClient, demo_subprocess: None, path: str
) -> None:
    """The seed gives the demo two channels and a wallet so their screens show something; those
    screens read these, and a read sends nothing."""
    assert (await client.get(path)).status_code == 200


# What an operator's backend/.env holds that is the operator's alone.
_OPERATOR_FILE_SECRETS = {
    "SECRET_KEY": "operator-signing-key-7f3a9c2e5b8d1f4a6c0e9b2d5a8f1c3e",
    "API_TOKEN": "operator-machine-token-4b7e1a9d3c6f0b2e8a5d7c1f",
    "ENABLE_BANKING_APP_ID": "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b",
    "SMTP_HOST": "smtp.operator.test",
    "SMTP_USER": "mailer-of-the-operator",
    "SMTP_PASS": "mail-pass-of-the-operator-91",
    "ASSISTANT_API_KEY_ANTHROPIC": "sk-ant-of-the-operator-000111222333",
    "ASSISTANT_API_KEY_OPENAI": "sk-of-the-operator-444555666777",
    "ASSISTANT_OLLAMA_URL": "http://192.0.2.20:11434",
    "ETHERSCAN_API_KEY": "etherscan-key-of-the-operator-1234",
    "VAPID_PRIVATE_PEM_B64": "b3BlcmF0b3ItdmFwaWQtcHJpdmF0ZS1rZXk",
    "WEBAUTHN_RP_ID": "passkeys.operator.test",
}
# What it holds that the demo needs to start as the same kind of instance behind the same proxy:
# production needs the first two, and the visitor's own address the third.
_OPERATOR_FILE_SHARED = {
    "ENVIRONMENT": "production",
    "CORS_ORIGINS": '["https://app.operator.test"]',
    "TRUSTED_PROXY_IPS": "127.0.0.1,::1,192.0.2.10",
}
# And settings the demo must not follow either.
_OPERATOR_FILE_REST = {
    "ASSISTANT_PROVIDER": "anthropic",
    "DEMO_INSTANCE": "true",
    "LANDING_PAGE": "true",
    "ENABLE_BANKING_CERT_PATH": str(_TEST_CERT),
}
# The operator's process: what systemd hands the unit, an `EnvironmentFile=` included, and a key an operator
# set in a unit override rather than the file. The environment wins over the file, so that is the
# value a copied environment carried furthest.
_OPERATOR_PROCESS_SECRETS = {
    "OPERATOR_WEBHOOK_URL": "https://hooks.operator.test/balance-alerts-9f8e7d",
    "OPERATOR_WEBHOOK_TOKEN": "tk-alerts-of-the-operator-556677",
    "ASSISTANT_API_KEY": "legacy-assistant-key-of-the-operator",
}
_OPERATOR_PROCESS = {
    "PATH": "/opt/balance/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin",
    "PYTHONUNBUFFERED": "1",
    "MALLOC_ARENA_MAX": "2",
    **_OPERATOR_PROCESS_SECRETS,
}


@contextmanager
def _only(environ: Mapping[str, str]) -> Iterator[None]:
    """This process's environment is exactly `environ` for the block: what a process started with
    `env=environ` sees. Put back, name for name, afterwards."""
    with pytest.MonkeyPatch.context() as mp:
        for name in list(os.environ):
            mp.delenv(name)
        for name, value in environ.items():
            mp.setenv(name, value)
        yield


@pytest.fixture
def operator_cfg(tmp_path: Path) -> Settings:
    """The operator's settings, read the way the operator's backend reads them: its `.env` file and
    its process environment, and nothing else."""
    env_file = tmp_path / "operator.env"
    lines = {**_OPERATOR_FILE_SECRETS, **_OPERATOR_FILE_SHARED, **_OPERATOR_FILE_REST}
    env_file.write_text(
        "".join(f"{name}={value}\n" for name, value in lines.items()), encoding="utf-8"
    )
    with _only(_OPERATOR_PROCESS):
        cfg = Settings(_env_file=env_file)
    # Read, both halves: what the demo lacks below is absent, not unread.
    assert _OPERATOR_FILE_SECRETS["SMTP_PASS"] == cfg.SMTP_PASS
    assert _OPERATOR_PROCESS_SECRETS["ASSISTANT_API_KEY"] == cfg.ASSISTANT_API_KEY
    assert _OPERATOR_FILE_SHARED["TRUSTED_PROXY_IPS"] == cfg.TRUSTED_PROXY_IPS
    return cfg


def _demo(
    operator_cfg: Settings, demo_dir: Path, household: str = "nl"
) -> tuple[dict[str, str], Settings]:
    """The demo subprocess's environment, and the settings the subprocess reads from it: that
    environment and the env file it names, as nothing else is there to read."""
    env = main.demo_subprocess_env(
        operator_cfg,
        demo_db_url=f"sqlite+aiosqlite:///{demo_dir.parent}/balance_demo.db",
        demo_dir=demo_dir,
        environ=_OPERATOR_PROCESS,
        household=household,
    )
    with _only(env):
        # Defaults that name a path are computed when the class is defined, in THIS process; the
        # subprocess computes them under its own data directory. The certificate's is the one a
        # validator opens, so it is named here and the test never stats the install's certificate.
        demo = Settings(_env_file=env["BALANCE_ENV_FILE"], ENABLE_BANKING_CERT_PATH=_TEST_CERT)
    return env, demo


def test_the_demo_starts_with_nothing_of_the_operators(
    operator_cfg: Settings, tmp_path: Path
) -> None:
    demo_dir = tmp_path / "data" / "demo"
    env, demo = _demo(operator_cfg, demo_dir)

    carried = json.dumps(env) + demo.model_dump_json()
    for name, value in {**_OPERATOR_FILE_SECRETS, **_OPERATOR_PROCESS_SECRETS}.items():
        assert value not in carried, f"the demo carries the operator's {name}"

    # An env file of its own, empty, in a directory of its own that only the service user opens.
    env_file = Path(env["BALANCE_ENV_FILE"])
    assert env_file.parent == demo_dir
    assert env_file.read_text(encoding="utf-8") == ""
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(demo_dir.stat().st_mode) == 0o700
    assert env["BALANCE_DATA_DIR"] == str(demo_dir)
    # What a process needs to start comes along.
    assert env["PATH"] == _OPERATOR_PROCESS["PATH"]

    # Keys of its own.
    assert demo.SECRET_KEY != operator_cfg.SECRET_KEY
    assert demo.API_TOKEN == main.demo_api_token(operator_cfg.API_TOKEN) != ""
    assert not eb_app_id_configured(demo.ENABLE_BANKING_APP_ID)
    # No one to talk to, and no landing page of the operator's to restart on :3100.
    assert (demo.SMTP_HOST, demo.ASSISTANT_PROVIDER, demo.ETHERSCAN_API_KEY) == ("", "", "")
    assert demo.VAPID_PRIVATE_PEM_B64 == ""
    assert demo.PUSH_NOTIFICATIONS_ENABLED is False
    assert demo.LANDING_PAGE is False
    # The same kind of instance, behind the same proxy, and a demo: every demo gate reads the flag
    # beside the marker.
    assert (demo.ENVIRONMENT, demo.CORS_ORIGINS) == ("production", operator_cfg.CORS_ORIGINS)
    assert demo.TRUSTED_PROXY_IPS == operator_cfg.TRUSTED_PROXY_IPS
    assert demo.DEMO_INSTANCE is True
    assert env["BALANCE_DEMO_SUBPROCESS"] == "true"


@pytest.mark.parametrize(("household", "port", "directory"), main.DEMO_BACKENDS)
def test_both_demo_backends_start_with_nothing_of_the_operators(
    operator_cfg: Settings, tmp_path: Path, household: str, port: int, directory: str
) -> None:
    """The demo has two backends since #1822, one per household (`main.DEMO_BACKENDS`). The
    American one is built by the same `demo_subprocess_env` from the same operator settings, so it
    carries the flag and the marker every demo gate reads (#1117, #1572, #1636, the operator alerts),
    keys of its own and an empty file of its own, and it differs from the Dutch one only in where it
    keeps its data and which household its renders name."""
    env, demo = _demo(operator_cfg, tmp_path / "data" / directory, household)
    dutch, _ = _demo(operator_cfg, tmp_path / "data" / "dutch", "nl")

    carried = json.dumps(env) + demo.model_dump_json()
    for name, value in {**_OPERATOR_FILE_SECRETS, **_OPERATOR_PROCESS_SECRETS}.items():
        assert value not in carried, f"the {household} demo carries the operator's {name}"
    assert Path(env["BALANCE_ENV_FILE"]).read_text(encoding="utf-8") == ""
    assert (env["BALANCE_DEMO_SUBPROCESS"], demo.DEMO_INSTANCE) == ("true", True)
    assert demo.SECRET_KEY not in {operator_cfg.SECRET_KEY, dutch["SECRET_KEY"]}
    assert main.demo_api_token(operator_cfg.API_TOKEN) == demo.API_TOKEN

    own = {"BALANCE_ENV_FILE", "BALANCE_DATA_DIR", "SECRET_KEY", "REPORT_PDF_RENDER_URL"}
    assert set(env) == set(dutch)
    assert {name for name in env if env[name] != dutch[name]} <= own
    assert 8100 <= port <= 8101 and len({p for _h, p, _d in main.DEMO_BACKENDS}) == 2


def test_the_lifespan_starts_one_demo_backend_per_household() -> None:
    """Measured on the source, like the jobs above: the spawn is reachable only through the
    lifespan. Every backend comes from `DEMO_BACKENDS`, with the environment `demo_subprocess_env`
    builds for its household, seeded with that household, on its own port."""
    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan("):]
    spawn = lifespan[lifespan.index("for _household, _port, _dir_name in DEMO_BACKENDS:"):]
    spawn = spawn[: spawn.index("async def _reset_demo_db(")]
    assert "household=_household," in spawn
    assert 'demo_dir=data_dir() / _dir_name,' in spawn
    assert '"scripts.seed_demo_db", "--household", household' in spawn
    assert '"--port", str(_port),' in spawn
    assert "env=_demo_env," in spawn
    assert '"8100"' not in spawn and '"8101"' not in spawn, "a port written out beside DEMO_BACKENDS"
    assert [household for household, _p, _d in main.DEMO_BACKENDS] == ["nl", "us"]


def test_every_start_gives_the_demo_a_new_key_and_an_empty_file(
    operator_cfg: Settings, tmp_path: Path
) -> None:
    demo_dir = tmp_path / "demo"
    first, _ = _demo(operator_cfg, demo_dir)
    # Anything a run left in the file.
    Path(first["BALANCE_ENV_FILE"]).write_text(
        "VAPID_SUBJECT=mailto:left@over.test\n", encoding="utf-8"
    )

    second, demo = _demo(operator_cfg, demo_dir)

    assert second["SECRET_KEY"] != first["SECRET_KEY"]
    assert Path(second["BALANCE_ENV_FILE"]).read_text(encoding="utf-8") == ""
    assert demo.VAPID_SUBJECT == "mailto:admin@balance.local"


def test_a_token_signed_in_the_demo_does_not_open_the_real_instance(
    operator_cfg: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The login challenge is an HMAC over `user_id:expiry:nonce:stamp` and the pending authenticator
    one over `user_id:expiry:session:stamp:ciphertext`. Neither names its instance, and the demo's one
    user has id 1, as a real install's does: under one key, a challenge the demo signed was one the
    real instance's second step accepted."""
    _, demo = _demo(operator_cfg, tmp_path / "demo")

    monkeypatch.setattr(security, "get_settings", lambda: demo)
    challenge = security.sign_login_challenge(1, "stamp")
    pending = pending_totp.sign_pending_totp(1, "session", "stamp", "JBSWY3DPEHPK3PXP")
    assert security.verify_login_challenge(challenge) == (1, "stamp")  # the demo reads its own

    monkeypatch.setattr(security, "get_settings", lambda: operator_cfg)
    assert security.verify_login_challenge(challenge) is None
    assert pending_totp.verify_pending_totp(pending, user_id=1, session_stamp="session", stamp="stamp") is None


def test_the_jobs_that_send_or_fetch_come_off_the_demos_scheduler() -> None:
    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan("):]
    silent = set(main._DEMO_SILENT_JOBS)

    # Every job that waits for something to send to or fetch from is on the list: a notification
    # channel, a mail route, a report schedule, a wallet, a foreign currency. Left off: the banks,
    # Enable Banking and SimpleFIN (never registered in the demo, #1117, #1795), and the receipts
    # (read on the box).
    waits_for_the_outside = {
        job
        for job, need in main._JOB_PREREQUISITE.items()
        if need not in {"bank_linked", "simplefin_connected", "receipts"}
    }
    assert waits_for_the_outside <= silent
    assert "nightly_category_proposals" in silent  # Anthropic, once the reader opts in

    # Taken off under the demo predicate, after every registration and before the start.
    removal = lifespan.index("scheduler.remove_job(_job_id)")
    guard = lifespan.rfind("if _is_demo_subprocess():", 0, removal)
    start = lifespan.index("scheduler.start()")
    assert guard != -1
    assert "for _job_id in _DEMO_SILENT_JOBS:" in lifespan[guard:removal]
    assert guard < removal < start
    assert "scheduler.add_job(" not in lifespan[guard:start]
    for job_id in silent:
        # Registered, and above the guard, or taking it off would fail the demo's start.
        assert 0 <= lifespan.find(f'id="{job_id}"') < guard, job_id


def test_a_job_taken_off_before_the_start_is_gone() -> None:
    """What the lifespan relies on: an unstarted scheduler keeps its jobs as pending, and
    `remove_job` takes one off there (it raises for an id the scheduler does not hold)."""
    scheduler = AsyncIOScheduler()
    scheduler.add_job(print, trigger=IntervalTrigger(hours=1), id="daily_budget_check")

    scheduler.remove_job("daily_budget_check")

    assert scheduler.get_job("daily_budget_check") is None
