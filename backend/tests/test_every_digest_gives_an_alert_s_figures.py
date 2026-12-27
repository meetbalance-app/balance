"""Every daily digest gives a budget overrun's and a low balance's figures, as the mail does (#2156, item 3).

Both kinds carry no message, only their amount and limit. The mail wrote "Spent €120.00 of €100.00
(120%)." from them; the channel digest wrote "No details" and the push digest the label alone, so
the three described one alert three ways. One function now writes the detail for all three. A
figure no rate converts is withheld: then no channel prints one, and none prints a zero for it.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.money import Money
from app.schemas.dashboard import Alert
from app.services import email_alerts, push_notifications
from app.services import notification_channels as nc


def _eur(value: str) -> Money:
    return Money(Decimal(value), "EUR")


def _texts(alert: Alert) -> dict[str, str]:
    critical = [alert] if alert.severity == "critical" else []
    warnings = [alert] if alert.severity == "warning" else []
    return {
        "channels": nc.build_alert_digest([alert])[1],
        "push": push_notifications._build_daily_alert_payload([alert])[1],
        "mail": email_alerts._build_text(critical, warnings),
        "mail html": email_alerts._build_html(critical, warnings),
    }


OVERRUN = Alert(id="budget:cat_food", kind="budget_overrun", severity="critical", label="Groceries",
                base_currency="EUR", amount=_eur("120.00"), limit=_eur("100.00"), pct=120.0)
LOW = Alert(id="low_balance:acc_1", kind="low_balance", severity="critical", label="Checking",
            base_currency="EUR", amount=_eur("-20.00"), limit=_eur("50.00"))


@pytest.mark.parametrize(
    ("alert", "detail"),
    [
        (OVERRUN, "Spent €120.00 of €100.00 (120%)."),
        (LOW, "Balance -€20.00 below threshold €50.00."),
    ],
    ids=["budget overrun", "low balance"],
)
def test_the_channels_the_push_and_the_mail_give_the_same_figures(alert: Alert, detail: str) -> None:
    # The html puts the label and the detail in cells of their own; the others write "label: detail".
    told = {where: detail if where == "mail html" else f"{alert.label}: {detail}" for where in _texts(alert)}

    missing = {where: text for where, text in _texts(alert).items() if told[where] not in text}

    assert missing == {}


def test_the_channel_digest_names_what_was_spent_against_the_limit() -> None:
    _title, body = nc.build_alert_digest([OVERRUN])

    assert body == "[CRITICAL] Groceries: Spent €120.00 of €100.00 (120%)."


@pytest.mark.parametrize(
    "alert",
    [
        OVERRUN.model_copy(update={"amount": None, "pct": None}),
        LOW.model_copy(update={"amount": None}),
    ],
    ids=["spent withheld", "balance withheld"],
)
def test_a_withheld_figure_is_printed_by_no_digest(alert: Alert) -> None:
    texts = _texts(alert)

    assert texts["channels"].endswith(f"{alert.label}: No details"), texts["channels"]
    assert texts["push"] == alert.label
    assert f"{alert.label}: No details provided." in texts["mail"]
    for where, text in texts.items():
        assert "€" not in text and "0.00" not in text, (where, text)


def test_a_message_still_outranks_the_figures() -> None:
    told = OVERRUN.model_copy(update={"message": "Told in words."})

    for where, text in _texts(told).items():
        assert "Told in words." in text and "Spent" not in text, (where, text)
