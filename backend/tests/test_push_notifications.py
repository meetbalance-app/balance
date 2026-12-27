"""The push service can stop without saying so — issue #294.

Every other notification path in this app is observable: a channel failure surfaces in the
dispatch log, an email failure raises. Web Push is the one that goes quiet by design. `send_push`
returns `(0, 0)` when VAPID is not configured and `(0, 0)` when the keys fail to load, and both
are indistinguishable from "nothing matched the trigger" at every call site — `notify_sync_error`,
`notify_token_expiry` and `notify_daily_alert_digest` all discard the return value. A box whose
VAPID keys were never generated, or whose `.env` lost them in an update, reports a healthy service
that has not delivered anything for months.

So these pin the SILENCE as much as the delivery: what a caller gets when there are no keys, when
the PEM is corrupt, and when the browser has forgotten the subscription. The three of them are the
paths that turn the service off, and none of them was covered.

The seam is `sys.modules`: `send_push` does `from pywebpush import webpush` inside its own loop and
`_load_vapid` imports `py_vapid` lazily, so the fake goes in the module table rather than over an
already-bound name.
"""
from __future__ import annotations

import base64
import json
import sys
import types
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.push_subscription import PushSubscription
from app.schemas.dashboard import Alert
from app.services import push_notifications as push

# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------


async def _subscription(
    db: AsyncSession,
    *,
    endpoint: str,
    triggers: str,
    is_active: bool = True,
) -> PushSubscription:
    sub = PushSubscription(
        endpoint=endpoint,
        keys={"p256dh": "test-p256dh", "auth": "test-auth"},
        user_agent="pytest",
        triggers=triggers,
        is_active=is_active,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return sub


class _Refused(Exception):
    """`WebPushException` as `send_push` reads it: the push service's response, not its text (#2021)."""

    def __init__(self, status: int) -> None:
        super().__init__(f"Push failed: {status}")
        self.response = types.SimpleNamespace(status_code=status)


class _FakeWebPush:
    """Stands in for `pywebpush.webpush`, recording calls and raising what it is told to."""

    def __init__(self, raises_for: dict[str, Exception] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._raises_for = raises_for or {}

    def __call__(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)
        endpoint = kwargs["subscription_info"]["endpoint"]
        if endpoint in self._raises_for:
            raise self._raises_for[endpoint]


@pytest.fixture
def fake_webpush(monkeypatch: pytest.MonkeyPatch) -> _FakeWebPush:
    """Install a fake `pywebpush` module and pretend VAPID is configured.

    `_load_vapid` is replaced rather than fed a real key: what it returns is opaque to `send_push`
    (it hands the object straight to `webpush`), so a real EC key would only slow the test down.
    `_load_vapid` gets its own tests below, against real keys.
    """
    sender = _FakeWebPush()

    def _install(raises_for: dict[str, Exception] | None = None) -> _FakeWebPush:
        sender._raises_for = raises_for or {}
        return sender

    fake_module = types.ModuleType("pywebpush")
    fake_module.webpush = sender
    monkeypatch.setitem(sys.modules, "pywebpush", fake_module)
    monkeypatch.setattr(push, "_load_vapid", lambda: ("vapid-object", "app-server-key"))
    sender.install = _install
    return sender


def _alert(severity: str, label: str, message: str | None = None) -> Alert:
    return Alert(
        id=f"alert_{label}",
        kind="budget_overrun",
        severity=severity,
        label=label,
        message=message,
    )


# --------------------------------------------------------------------------------------
# normalize_push_triggers — the only validation between the API and the stored column
# --------------------------------------------------------------------------------------


def test_normalize_keeps_the_caller_s_order_and_drops_repeats() -> None:
    """Order is the reader's, not ours: the column is echoed back to the settings UI verbatim."""
    assert push.normalize_push_triggers("daily_alerts, budget ,daily_alerts") == "daily_alerts,budget"


def test_normalize_refuses_an_unknown_trigger() -> None:
    """A typo must not be stored: `send_push` filters by exact string, so an unknown trigger is a
    subscription that silently never fires."""
    with pytest.raises(ValueError, match="Unsupported push trigger 'budgt'"):
        push.normalize_push_triggers("budget,budgt")


def test_normalize_refuses_an_empty_list() -> None:
    with pytest.raises(ValueError, match="At least one push trigger"):
        push.normalize_push_triggers(" , ")


def test_every_allowed_trigger_survives_normalisation() -> None:
    """The default written into new subscriptions must itself be valid — otherwise every new
    device is created in a state the validator would reject."""
    assert push.normalize_push_triggers(push.DEFAULT_PUSH_TRIGGERS) == push.DEFAULT_PUSH_TRIGGERS


# --------------------------------------------------------------------------------------
# _get_vapid_claims — issue #294 item 2, and it does not say what the issue expected
# --------------------------------------------------------------------------------------


def test_the_claims_carry_the_configured_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_settings(monkeypatch, VAPID_SUBJECT="mailto:ops@example.invalid")
    assert push._get_vapid_claims() == {"sub": "mailto:ops@example.invalid"}


def test_the_claims_are_a_fresh_dict_on_every_call() -> None:
    """WHY THIS IS THE REAL TEST FOR "AN EXPIRED CLAIM", AND WHY THERE IS NO `exp` ASSERTION.

    #294 asks that the claims carry an `exp` in the future. They do not, and they should not:
    `pywebpush` fills both `exp` (now + 12h) and `aud` in itself when they are absent or stale
    (`pywebpush/__init__.py:462-466`). Setting our own would only add a second clock to disagree
    with.

    What it fills them into is OUR dict — "Remember, passed structures are mutable in python"
    (`pywebpush/__init__.py:460`). A module-level claims constant would therefore be stamped with
    an `exp` on the first send and keep it forever, and every push after twelve hours would come
    back 401 from a service that logs a warning nobody reads. Building a new dict per call is what
    makes that impossible, so that is what gets pinned."""
    first = push._get_vapid_claims()
    first["exp"] = 1  # what pywebpush does to the dict it is handed
    assert "exp" not in push._get_vapid_claims()


# --------------------------------------------------------------------------------------
# _load_vapid — the first of the two ways the service turns itself off
# --------------------------------------------------------------------------------------


def _with_settings(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    settings = get_settings()
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value, raising=False)


def test_no_keys_means_no_vapid(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_settings(monkeypatch, VAPID_PRIVATE_PEM_B64="", PUSH_NOTIFICATIONS_ENABLED=True)
    assert push._load_vapid() is None


def test_push_disabled_means_no_vapid_even_with_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """The switch wins over the keys: a box that generated keys once and then turned push off must
    not keep delivering."""
    _with_settings(
        monkeypatch,
        VAPID_PRIVATE_PEM_B64="not-empty",
        PUSH_NOTIFICATIONS_ENABLED=False,
    )
    assert push._load_vapid() is None


def test_a_corrupt_pem_returns_none_instead_of_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    """THE QUIET FAILURE THIS ISSUE IS ABOUT. A truncated or re-encoded `.env` value must not take
    down the caller — `notify_sync_error` runs inside the sync path — but the swallow is exactly
    what makes a dead push service look healthy. Pinned so it stays deliberate."""
    _with_settings(
        monkeypatch,
        VAPID_PRIVATE_PEM_B64=base64.b64encode(b"not a pem at all").decode(),
        PUSH_NOTIFICATIONS_ENABLED=True,
    )
    assert push._load_vapid() is None


def test_a_real_key_pair_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The positive control: without it, every test above passes on a service that can never load
    any key at all."""
    from py_vapid import Vapid

    vapid = Vapid()
    vapid.generate_keys()
    _with_settings(
        monkeypatch,
        VAPID_PRIVATE_PEM_B64=base64.b64encode(vapid.private_pem()).decode(),
        VAPID_APPLICATION_SERVER_KEY="server-key",
        PUSH_NOTIFICATIONS_ENABLED=True,
    )

    loaded = push._load_vapid()
    assert loaded is not None
    _instance, public_key = loaded
    assert public_key == "server-key"


def test_generated_keys_can_be_read_back_by_the_loader(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """THE ROUND TRIP — #294 item 1. Generation and loading are separate code paths that agree
    only by convention: generation base64s a PEM into `.env`, loading base64-decodes it back. A
    change to either encoding leaves a box that generates keys at startup and then cannot use them,
    reporting nothing.

    `BALANCE_ENV_FILE` points the writer at tmp: `auto_generate_vapid_keys` resolves its target
    through `config.env_file_path()`, the one resolver every reader and writer of `.env` shares
    since the trusted-proxies screen. It used to be `Path(__file__).parents[2] / ".env"` with no
    injection point, and this test redirected `push.__file__` — which, once the resolver landed,
    would have sent the write to the deployment's own `.env` while the assertion below looked in
    tmp. CI caught it (PR #1151, shard 3/4); the real file on the box was not written.
    """
    monkeypatch.setenv("BALANCE_ENV_FILE", str(tmp_path / ".env"))

    push.auto_generate_vapid_keys()

    env_path = tmp_path / ".env"
    written = dict(
        line.split("=", 1) for line in env_path.read_text().splitlines() if "=" in line
    )
    assert written.keys() >= {
        "VAPID_PRIVATE_PEM_B64",
        "VAPID_PUBLIC_PEM_B64",
        "VAPID_APPLICATION_SERVER_KEY",
    }
    assert env_path.stat().st_mode & 0o777 == 0o600, "a private key file must not be world-readable"

    _with_settings(
        monkeypatch,
        VAPID_PRIVATE_PEM_B64=written["VAPID_PRIVATE_PEM_B64"],
        VAPID_APPLICATION_SERVER_KEY=written["VAPID_APPLICATION_SERVER_KEY"],
        PUSH_NOTIFICATIONS_ENABLED=True,
    )
    assert push._load_vapid() is not None, "generated a key pair the loader cannot read"

    # The browser gets this one verbatim as `applicationServerKey`: an uncompressed P-256 point is
    # 65 bytes, which is 87 base64url characters once the padding is stripped.
    assert len(written["VAPID_APPLICATION_SERVER_KEY"]) == 87
    assert "=" not in written["VAPID_APPLICATION_SERVER_KEY"]


def test_generating_keys_twice_replaces_rather_than_appends(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second run must leave ONE value per key. Two `VAPID_PRIVATE_PEM_B64=` lines in `.env` is a
    file whose meaning depends on which one the loader reads last."""
    monkeypatch.setenv("BALANCE_ENV_FILE", str(tmp_path / ".env"))

    push.auto_generate_vapid_keys()
    push.auto_generate_vapid_keys()

    lines = (tmp_path / ".env").read_text().splitlines()
    assert sum(line.startswith("VAPID_PRIVATE_PEM_B64=") for line in lines) == 1


# --------------------------------------------------------------------------------------
# send_push — routing
# --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_vapid_nothing_is_sent_and_nothing_is_counted(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`(0, 0)` — the same answer as "no subscription wanted this". Every caller discards it, which
    is why the service can be off for months without a single line in the log."""
    await _subscription(db_session, endpoint="https://push.invalid/1", triggers="sync_error")
    monkeypatch.setattr(push, "_load_vapid", lambda: None)

    assert await push.send_push(db_session, "sync_error", title="t", body="b") == (0, 0)


@pytest.mark.asyncio
async def test_only_subscriptions_that_asked_for_the_trigger_receive_it(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    await _subscription(db_session, endpoint="https://push.invalid/wants", triggers="budget,sync_error")
    await _subscription(db_session, endpoint="https://push.invalid/other", triggers="daily_alerts")

    sent, total = await push.send_push(db_session, "sync_error", title="t", body="b")

    assert (sent, total) == (1, 1)
    assert [call["subscription_info"]["endpoint"] for call in fake_webpush.calls] == [
        "https://push.invalid/wants"
    ]


@pytest.mark.asyncio
async def test_an_inactive_subscription_is_never_woken(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """Deactivation is how an expired subscription is retired. If the query stopped filtering on it,
    the service would spend every send re-attempting endpoints the browser has already forgotten."""
    await _subscription(
        db_session,
        endpoint="https://push.invalid/retired",
        triggers="sync_error",
        is_active=False,
    )

    assert await push.send_push(db_session, "sync_error", title="t", body="b") == (0, 0)
    assert fake_webpush.calls == []


@pytest.mark.asyncio
async def test_the_test_trigger_reaches_every_active_subscription(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """"test" is the settings page's "send me one now" button. It deliberately bypasses the
    per-subscription filter — a reader debugging a silent device has not enabled a trigger for it."""
    await _subscription(db_session, endpoint="https://push.invalid/a", triggers="budget")
    await _subscription(db_session, endpoint="https://push.invalid/b", triggers="daily_alerts")

    sent, total = await push.send_push(db_session, "test", title="t", body="b")

    assert (sent, total) == (2, 2)


@pytest.mark.asyncio
async def test_the_payload_carries_the_four_fields_the_service_worker_reads(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """The service worker reads `title`, `body`, `url` and `trigger` off the JSON. A renamed key
    here is a notification that arrives blank, which no backend test would otherwise catch."""
    await _subscription(db_session, endpoint="https://push.invalid/1", triggers="budget")

    await push.send_push(db_session, "budget", title="Over budget", body="Groceries", url="/budgets")

    payload = json.loads(fake_webpush.calls[0]["data"])
    assert payload == {
        "title": "Over budget",
        "body": "Groceries",
        "url": "/budgets",
        "trigger": "budget",
    }


@pytest.mark.asyncio
async def test_the_call_shape_pins_the_library_contract(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#294 item 3 — the arguments `pywebpush.webpush` is given; the session follows no redirect
    (#1993), and a push service that does not answer is given up on after ten seconds (#1983):
    `timeout` defaults to None, which waits for ever on the event loop.

    A renamed keyword in a `pywebpush` or `cryptography` bump would otherwise surface as a 401 from
    a push service in production rather than as a red test here, and a 401 is invisible: `send_push`
    logs a warning and returns a count nobody reads."""
    _with_settings(monkeypatch, VAPID_SUBJECT="mailto:ops@example.invalid")
    await _subscription(db_session, endpoint="https://push.invalid/1", triggers="budget")

    await push.send_push(db_session, "budget", title="t", body="b")

    call = fake_webpush.calls[0]
    assert set(call) == {
        "subscription_info", "data", "vapid_private_key", "vapid_claims", "requests_session", "timeout"
    }
    assert call["timeout"] == 10
    assert call["subscription_info"] == {
        "endpoint": "https://push.invalid/1",
        "keys": {"p256dh": "test-p256dh", "auth": "test-auth"},
    }
    assert call["vapid_private_key"] == "vapid-object", "the loaded key, not the raw PEM"
    assert call["vapid_claims"] == {"sub": "mailto:ops@example.invalid"}
    assert call["requests_session"].max_redirects == 0


# --------------------------------------------------------------------------------------
# send_push — failure handling, the second way the service goes quiet
# --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_gone_subscription_is_deactivated_and_the_change_is_persisted(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """410 Gone is the browser saying the subscription no longer exists. Retiring it is the only
    reason this service has a write path at all — and it must survive the request, hence the commit."""
    sub = await _subscription(db_session, endpoint="https://push.invalid/gone", triggers="budget")
    sub_id = sub.id  # read before expiring: an expired attribute lazy-loads outside the greenlet
    fake_webpush.install({"https://push.invalid/gone": _Refused(410)})

    sent, total = await push.send_push(db_session, "budget", title="t", body="b")

    assert (sent, total) == (0, 1), "a failed delivery must not be counted as sent"
    db_session.expire_all()
    stored = (
        await db_session.execute(select(PushSubscription).where(PushSubscription.id == sub_id))
    ).scalar_one()
    assert stored.is_active is False


@pytest.mark.asyncio
async def test_a_network_error_leaves_the_subscription_alone(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """THE ASYMMETRY THAT MATTERS. A push service that is briefly unreachable must not cost the
    reader their subscription — only 404/410/403 mean "permanently gone". Without this, one outage
    silently unsubscribes every device and nothing ever notifies again."""
    sub = await _subscription(db_session, endpoint="https://push.invalid/flaky", triggers="budget")
    sub_id = sub.id  # read before expiring: an expired attribute lazy-loads outside the greenlet
    fake_webpush.install({"https://push.invalid/flaky": RuntimeError("connection reset by peer")})

    sent, total = await push.send_push(db_session, "budget", title="t", body="b")

    assert (sent, total) == (0, 1)
    db_session.expire_all()
    stored = (
        await db_session.execute(select(PushSubscription).where(PushSubscription.id == sub_id))
    ).scalar_one()
    assert stored.is_active is True


@pytest.mark.asyncio
async def test_one_dead_device_does_not_stop_the_others(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """The loop must not abort on the first raise: the reader's phone should still buzz when their
    old laptop's subscription has expired."""
    await _subscription(db_session, endpoint="https://push.invalid/dead", triggers="budget")
    await _subscription(db_session, endpoint="https://push.invalid/alive", triggers="budget")
    fake_webpush.install({"https://push.invalid/dead": _Refused(410)})

    sent, total = await push.send_push(db_session, "budget", title="t", body="b")

    assert (sent, total) == (1, 2)


# --------------------------------------------------------------------------------------
# the daily digest payload
# --------------------------------------------------------------------------------------


def test_the_digest_title_counts_both_severities() -> None:
    title, _body = push._build_daily_alert_payload(
        [_alert("critical", "Sync failed"), _alert("warning", "Over budget")]
    )
    assert title == "Balance alerts: 1 critical, 1 warning"


def test_a_digest_with_no_critical_alerts_does_not_claim_one() -> None:
    title, _body = push._build_daily_alert_payload([_alert("warning", "Over budget")])
    assert title == "Balance alerts: 1 warning"


def test_the_digest_body_stops_at_three_and_counts_the_rest() -> None:
    """A push body is truncated by the OS, not by us. Listing five alerts loses the fifth silently;
    "+2 more" tells the reader there is something they have not seen."""
    alerts = [_alert("warning", f"Alert {i}") for i in range(5)]

    _title, body = push._build_daily_alert_payload(alerts)

    assert body.count(" | ") == 3
    assert body.endswith("+2 more")


def test_an_alert_without_a_message_contributes_its_label_alone() -> None:
    """Otherwise the body reads "Over budget: " with a dangling colon."""
    _title, body = push._build_daily_alert_payload([_alert("warning", "Over budget", message=None)])
    assert body == "Over budget"


@pytest.mark.asyncio
async def test_an_empty_digest_sends_nothing(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """The daily job runs whether or not there is anything to say. A push that reads
    "Balance alerts: 0 warning" every evening trains the reader to dismiss the channel."""
    await _subscription(db_session, endpoint="https://push.invalid/1", triggers="daily_alerts")

    await push.notify_daily_alert_digest(db_session, [])

    assert fake_webpush.calls == []


@pytest.mark.asyncio
async def test_the_digest_reaches_a_subscription_that_asked_for_it(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    await _subscription(db_session, endpoint="https://push.invalid/1", triggers="daily_alerts")

    await push.notify_daily_alert_digest(db_session, [_alert("critical", "Sync failed", "ING")])

    payload = json.loads(fake_webpush.calls[0]["data"])
    assert payload["trigger"] == "daily_alerts"
    assert payload["title"] == "Balance alerts: 1 critical, 0 warning"
    assert payload["body"] == "Sync failed: ING"


@pytest.mark.asyncio
async def test_the_two_single_shot_notifiers_route_to_their_own_triggers(
    db_session: AsyncSession,
    fake_webpush: _FakeWebPush,
) -> None:
    """Both are fired from the sync path. Routing them to the wrong trigger would deliver a bank
    warning to a reader who only asked for budget alerts."""
    await _subscription(
        db_session,
        endpoint="https://push.invalid/ops",
        triggers="sync_error,token_expiry",
    )

    await push.notify_sync_error(db_session, "ING returned 500")
    await push.notify_token_expiry(db_session, "ING", 1)

    triggers = [json.loads(call["data"])["trigger"] for call in fake_webpush.calls]
    assert triggers == ["sync_error", "token_expiry"]
    bodies = [json.loads(call["data"])["body"] for call in fake_webpush.calls]
    assert bodies == ["ING returned 500", "ING — 1 day remaining"]
