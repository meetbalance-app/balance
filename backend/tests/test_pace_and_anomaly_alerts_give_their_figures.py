"""A budget-pace and a subscription-anomaly alert give their figures in every digest (#2174, item 2).

Both kinds carry no message, only an amount, a limit and a percentage, and the one detail function
the mail, the channels and the push share wrote text for a budget overrun and a low balance only.
So the mail said "No details provided.", the channels "No details" and the push the label alone
for these two. The function now writes them as the dashboard does: the projection against the
budget, and the charge against the usual one. A pace alert whose projection is withheld (a planned
payment no rate prices, #1984) gives the least it lands at and prints no projected figure.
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
    return {
        "channels": nc.build_alert_digest([alert])[1],
        "push": push_notifications._build_daily_alert_payload([alert])[1],
        "mail": email_alerts._build_text([], [alert]),
        "mail html": email_alerts._build_html([], [alert]),
    }


PACE = Alert(id="budget_pace:cat_food", kind="budget_pace", severity="warning", label="Groceries",
             base_currency="EUR", amount=_eur("120.00"), limit=_eur("100.00"), pct=120.0,
             category_id="cat_food")
ANOMALY = Alert(id="subscription_anomaly:txn_9", kind="subscription_anomaly", severity="warning",
                label="Streaming", base_currency="EUR", amount=_eur("15.99"), limit=_eur("9.99"),
                pct=60.1)


@pytest.mark.parametrize(
    ("alert", "detail"),
    [
        (PACE, "Projected €120.00 of €100.00 this month (120%)."),
        (ANOMALY, "Charged €15.99 against a usual €9.99."),
    ],
    ids=["budget pace", "subscription anomaly"],
)
def test_the_detail_names_both_figures(alert: Alert, detail: str) -> None:
    assert push_notifications.alert_detail(alert) == detail


@pytest.mark.parametrize("alert", [PACE, ANOMALY], ids=["budget pace", "subscription anomaly"])
def test_no_digest_says_no_details_and_each_gives_the_figures(alert: Alert) -> None:
    texts = _texts(alert)
    assert {where: text for where, text in texts.items() if "No details" in text} == {}

    detail = push_notifications.alert_detail(alert)
    assert detail is not None
    for where, text in texts.items():
        told = detail if where == "mail html" else f"{alert.label}: {detail}"
        assert told in text, (where, text)


def test_a_withheld_projection_gives_the_least_and_no_projected_figure() -> None:
    withheld = PACE.model_copy(update={"amount": None, "pct": 115.0})

    detail = push_notifications.alert_detail(withheld)

    assert detail == "On pace for at least 115% of €100.00: a planned payment has no exchange rate."
    assert "Projected" not in detail and "€0" not in detail


def test_an_anomaly_with_a_withheld_charge_prints_no_figure() -> None:
    withheld = ANOMALY.model_copy(update={"amount": None})

    assert push_notifications.alert_detail(withheld) is None
