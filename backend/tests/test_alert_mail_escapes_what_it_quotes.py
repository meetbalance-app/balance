"""The HTML of an outgoing mail carries what it quotes as text, never as markup (#1762).

An alert's label and detail, a report's name, the one-line body, the sender's message and
the unsubscribe note come from data: a category, a counterparty, what someone typed.
Each is escaped with `html.escape` where the builder puts it into HTML, so `<`, `>`, `&` and both
quotes arrive as entities and the only tags in the body are the template's own.

The daily alert digest and the copilot digest are plain text handed to Apprise, which delivers
them to an HTML target (an email channel) as well as to text ones. They are declared text
(`body_format=TEXT`), so Apprise escapes them for the HTML target and leaves them as they are for
a text one.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.core.timezone import now_utc
from app.schemas.dashboard import Alert
from app.services import email_alerts, report_mailer
from app.services import notification_channels as channels

QUOTED = '<a href="https://x.test">klik</a>'
ESCAPED = "&lt;a href=&quot;https://x.test&quot;&gt;klik&lt;/a&gt;"


def _alert(**overrides: Any) -> Alert:
    fields: dict[str, Any] = {"id": "a:1", "kind": "budget_overrun", "severity": "critical", "label": "Groceries"}
    fields.update(overrides)
    return Alert(**fields)


@pytest.mark.parametrize(
    "alert",
    [
        pytest.param(_alert(label=QUOTED), id="label"),
        pytest.param(_alert(message=QUOTED), id="detail"),
        pytest.param(_alert(severity="warning", label=QUOTED, message=QUOTED), id="warning"),
    ],
)
def test_the_alert_mail_escapes_what_it_quotes(alert: Alert) -> None:
    critical = [alert] if alert.severity == "critical" else []
    warnings = [alert] if alert.severity == "warning" else []

    html = email_alerts._build_html(critical, warnings)

    assert ESCAPED in html
    assert "<a" not in html, "the alert template puts no link in the body"
    # The plain-text part is text: it carries the words as written.
    assert QUOTED in email_alerts._build_text(critical, warnings)


def _report_html(**overrides: Any) -> str:
    fields: dict[str, Any] = {
        "report_name": "Household report",
        "generated_at": now_utc(),
        "custom_message": None,
        "attachment_label": "A PDF copy of your report",
    }
    fields.update(overrides)
    return report_mailer._build_email_html(**fields)


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"report_name": QUOTED}, id="report_name"),
        pytest.param({"heading": QUOTED}, id="heading"),
        pytest.param({"body_line": QUOTED}, id="body_line"),
        pytest.param({"custom_message": QUOTED}, id="custom_message"),
        pytest.param({"unsubscribe_note": QUOTED}, id="unsubscribe_note"),
    ],
)
def test_the_report_mail_escapes_what_it_quotes(overrides: dict[str, Any]) -> None:
    html = _report_html(**overrides)

    assert ESCAPED in html
    assert "<a" not in html, "the report template puts no link in the body"


def test_the_senders_message_keeps_its_line_breaks() -> None:
    html = _report_html(custom_message=f"first\n{QUOTED}")
    assert f"first<br />{ESCAPED}" in html


# Apprise loads every plugin on first use, and one imports `imghdr`. The ini filter that makes
# first-party deprecations errors matches the module prefix `app`, which `apprise` shares.
_APPRISE_LOADS = pytest.mark.filterwarnings("ignore:'imghdr' is deprecated:DeprecationWarning")


@pytest.fixture
def delivered(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What Apprise's JSON channel would post, captured instead of sent."""
    import apprise.plugins.custom_json as custom_json

    posts: list[dict[str, Any]] = []

    class _Ok:
        status_code = 200
        content = b""
        text = ""

    def request(method: str, url: str, **kwargs: Any) -> _Ok:
        posts.append(json.loads(kwargs["data"]))
        return _Ok()

    monkeypatch.setattr(custom_json.requests, "request", request)
    return posts


@_APPRISE_LOADS
def test_the_digest_reaches_an_html_channel_as_text(delivered: list[dict[str, Any]]) -> None:
    title, body = channels.build_alert_digest([_alert(label=QUOTED, message=QUOTED)])

    channels._send_to_apprise_url("json://hooks.example.test/digest?format=html", title=title, body=body)

    (post,) = delivered
    assert "&lt;a" in post["message"] and "&quot;https://x.test&quot;" in post["message"]
    assert "<a" not in post["message"]


@_APPRISE_LOADS
def test_the_digest_reaches_a_text_channel_as_written(delivered: list[dict[str, Any]]) -> None:
    title, body = channels.build_alert_digest([_alert(label=QUOTED)])

    channels._send_to_apprise_url("json://hooks.example.test/digest", title=title, body=body)

    (post,) = delivered
    assert QUOTED in post["message"]
