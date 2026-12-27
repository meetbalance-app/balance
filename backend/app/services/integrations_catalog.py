"""Catalog of the external services Balance, or the browser it serves, calls at runtime.

A single, honest source of truth for "what does this self-hosted app phone out to" — surfaced
read-only under Settings → External services so the owner can see which third-party APIs the app
itself uses, for what, what data leaves the box, and which are active on this install.

Every host the install or its browser reaches is a row, and
`tests/test_integrations_catalog_hosts.py` holds the list to the code: a web address written into
the product names a host listed here, or is named there as not a call. Where the address is the
owner's or the browser's to choose — the assistant's AI provider, a notification channel, the
browser's push service, the off-site copy — one row stands for the kind rather than one per provider
(#919): Balance cannot know that host before it is chosen. Left off, and the help says so: links the
reader opens, and the packages installing and updating fetch.

Static metadata + a cheap per-install status (in_use / available / off). No secrets here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import eb_app_id_configured, get_settings

IntegrationCategory = Literal[
    "banking", "fx", "investments", "crypto", "ai", "notifications", "enrichment", "system"
]
# `failing`: switched on, and its last run failed — the same fact the Filing switch shows under
# itself (the owner, 24 September 2026: one truth). Only the category proposals keep such a fact.
IntegrationStatus = Literal["in_use", "failing", "available", "off"]
# `api_key_optional` is its own value and not a flag on `api_key`, because the two are different
# answers to "do I need a key": one refuses without one, the other works and asks for more room.
# Etherscan said "API key" on the Auth line and hid "Works keyless" at the end of its trigger,
# where a reader looking for the answer to that question does not look (her panel 20).
IntegrationAuth = Literal["none", "api_key", "api_key_optional", "jwt", "vapid", "user_configured"]


@dataclass(frozen=True, slots=True)
class Integration:
    key: str
    name: str
    category: IntegrationCategory
    hosts: tuple[str, ...]
    purpose: str
    data_sent: str
    auth: IntegrationAuth
    optional: bool
    trigger: str
    # Does anything of the OWNER'S leave this box for this call? The settings screen asks the
    # catalog rather than the status: the detail block exists to say what goes out, so a service
    # that sends nothing of yours has nothing to report there and gets one line instead of four.
    # A public lookup — a rates file, a SPARQL query, a place name — is False.
    sends_your_data: bool
    docs_url: str = ""
    alternatives: tuple[str, ...] = field(default_factory=tuple)


# Where `main.scalar_bundle` serves the API reference's script from; an install without the file
# sends the browser to jsDelivr for it.
_SCALAR_BUNDLE = Path(__file__).resolve().parents[1] / "static" / "scalar.standalone.js"


_CATALOG: tuple[Integration, ...] = (
    Integration(
        "enable_banking", "Enable Banking", "banking", ("api.enablebanking.com",),
        "Syncs bank accounts and transactions over PSD2 (AIS — read-only, no payments).",
        "OAuth consent + account/transaction reads. No payment initiation.",
        "jwt", optional=False,
        trigger="Scheduled bank sync + on-demand connect/sync.",  # interval filled in from the setting below
        sends_your_data=True,
        docs_url="https://enablebanking.com",
    ),
    # The other call the BROWSER makes (#919): a linked bank's logo is an image on
    # enablebanking.com whose address is the bank's name, so the request says which bank you use.
    Integration(
        "enable_banking_logos", "Enable Banking (bank logos)", "banking", ("enablebanking.com",),
        "Shows a linked bank's logo beside its accounts.",
        "Which bank you use — the logo's address names it. Your browser asks, not the server.",
        "none", optional=True,
        trigger="When the accounts panel shows a bank linked through Enable Banking.",
        sends_your_data=True,
    ),
    # The US and Canada's bank link (#1795): the user's own SimpleFIN Bridge subscription. Its two
    # hosts are the only ones the client speaks to (`simplefin.BRIDGE_HOSTS`, #1993).
    Integration(
        "simplefin", "SimpleFIN Bridge", "banking", ("beta-bridge.simplefin.org", "bridge.simplefin.org"),
        "Syncs bank accounts and transactions in the United States and Canada, with your own "
        "SimpleFIN Bridge subscription (read-only, no payments).",
        "The setup token once, to claim the access; then the access as the sign-in of each read, "
        "and the dates asked for. No payments.",
        "user_configured", optional=True,
        trigger="Every six hours at a slot chosen when you connect, and on Sync now, while SimpleFIN "
        "is connected.",
        sends_your_data=True,
        docs_url="https://www.simplefin.org",
    ),
    Integration(
        "ecb", "European Central Bank", "fx", ("www.ecb.europa.eu",),
        "Daily currency exchange rates (EUR base), for multi-currency net worth, kept per day so "
        "a booking converts at its own day's rate.",
        "Nothing — downloads a public daily rates file, and once its last ninety days.",
        "none", optional=True,
        trigger="FX refresh when you hold more than one currency.",
        sends_your_data=False,
        docs_url="https://www.ecb.europa.eu/stats/eurofxref/",
    ),
    Integration(
        "coingecko", "CoinGecko", "crypto", ("api.coingecko.com",),
        "Crypto market prices (e.g. BTC, ETH) for valuation.",
        "Coin identifiers only.",
        "none", optional=True,
        trigger="Crypto sync — only when you have a crypto wallet.",
        sends_your_data=True,
    ),
    Integration(
        "btc_explorers", "Blockstream", "crypto", ("blockstream.info",),
        "Bitcoin wallet balances from a public block explorer.",
        "Your public BTC address(es). A balance read only.",
        "none", optional=True,
        trigger="Crypto sync — only with a BTC wallet.",
        sends_your_data=True,
    ),
    Integration(
        "etherscan", "Etherscan", "crypto", ("api.etherscan.io",),
        "Ethereum wallet balances.",
        "Your public ETH address(es). A balance read only.",
        "api_key_optional", optional=True,
        trigger="Crypto sync — only with an ETH wallet.",
        sends_your_data=True,
    ),
    # The one place ledger text leaves the box for a model, and so it is listed where the reader
    # looks for exactly that (#1310): opt-in, off by default, one line per counterparty with a
    # person's name coded and its text scrubbed. The assistant's own providers stay on its screen.
    Integration(
        "anthropic_proposals", "Anthropic (category proposals)", "ai",
        ("api.anthropic.com",),
        "Proposes a category for a counterparty the engine is unsure about — once per counterparty, straight away when switched on and at night after that.",
        "A counterparty's name and one description line; a name written as initials and a surname is replaced by a code, a first name on its own goes as written. No amounts, account numbers or dates, also where the bank wrote one into the text; a bare number of up to four digits stays in the name, as it is usually a shop's number.",
        "api_key", optional=True,
        trigger="When category proposals are switched on under Filing, and nightly while they stay on.",
        sends_your_data=True,
    ),
    # The assistant's own provider, one row for the three it can use: the host is the one the owner
    # picks, so the row stands for the kind (the owner's decision on #919). Ollama runs where the
    # owner points it — this box by default, and then nothing leaves. "Why?" on Insights also
    # sends a recognised trip's country, days and payments, which no total covers (#1589).
    Integration(
        "assistant_ai", "AI provider (assistant)", "ai",
        ("api.anthropic.com", "api.openai.com", "your Ollama server (ASSISTANT_OLLAMA_URL)"),
        "Lets the assistant understand a question in your own words, hold a conversation, write its digest and explain a finding on Insights — only with a provider you choose.",
        "Your question and the conversation, your category and account names, totals worked out here, a short summary of this month and up to 30 facts it remembers about you; for a finding on Insights, a trip abroad as its country, its number of days and its number of payments, never its dates. Single transactions only if you let it read them. With Ollama, all of it stays on the server you name.",
        "api_key", optional=True,
        trigger="When you ask the assistant something, when it writes its digest, and when you ask why a finding on Insights stood out (only with Insights with AI switched on).",
        sends_your_data=True,
    ),
    # What leaves the box is the map ITSELF (#1312): the browser asks CARTO for the pin's tiles.
    Integration(
        "carto", "CARTO (map tiles)", "enrichment",
        ("basemaps.cartocdn.com",),
        "Draws the map around a transaction's place, from OpenStreetMap data.",
        "The map area around a transaction's place, at street level — so it says where you paid. Your browser asks, not the server.",
        "none", optional=True,
        trigger="When you open a transaction's place and Balance knows where it is.",
        sends_your_data=True,
    ),
    # The header's update check, unasked, of a GitHub origin (#919, #2237); an update downloads here too.
    Integration(
        "github", "GitHub (updates)", "system", ("api.github.com", "github.com"),
        "Checks whether a newer Balance release is out, so the header can offer it; an update you start downloads from here.",
        "The version this install runs. Nothing about your finances.",
        "none", optional=True,
        trigger="While someone is signed in: on page load, then once an hour.",
        sends_your_data=False,
    ),
    # The API reference's script. The installer downloads a copy from here, and only where that
    # download failed does the page send the browser here for it (`main.scalar_bundle`).
    Integration(
        "jsdelivr", "jsDelivr (API reference)", "system", ("cdn.jsdelivr.net",),
        "The script behind the API reference page, when this install holds no copy of its own.",
        "Nothing — downloads a public script file. Your browser asks, not the server.",
        "none", optional=True,
        trigger="When you open the API reference and the installer's copy of the script is missing.",
        sends_your_data=False,
    ),
    # The two servers the OWNER names. The host is theirs, so the row names the setting rather than
    # an address; what it can say is that Balance sends there, and what.
    Integration(
        "smtp", "Mail server (SMTP)", "notifications", ("your mail server (SMTP_HOST)",),
        "Sends e-mail alerts and scheduled reports.",
        "The alert or the report itself — amounts, categories and account names included — to the addresses you set.",
        "user_configured", optional=True,
        trigger="When an e-mail alert fires, or a report schedule is due.",
        sends_your_data=True,
    ),
    # Every channel type — Discord, Telegram, Slack, Pushover, Gotify, e-mail, any Apprise
    # address — as one row: the address is the one the owner types, so the host is theirs to name
    # (the owner's decision on #919).
    Integration(
        "notification_channels", "Notification channels", "notifications",
        ("the address each channel you add names",),
        "Alerts and the assistant's digest to Discord, Telegram, Slack, Pushover, Gotify, e-mail or any other address you add.",
        "The alert's title and text, which can name an account, a category or an amount.",
        "user_configured", optional=True,
        trigger="When an alert fires that a channel you added is set to receive.",
        sends_your_data=True,
    ),
    # The push service of the browser push was switched on in: its address came with the
    # subscription, so the row names the four the common browsers use. The message is encrypted for
    # the device (Web Push), and the service carries it without being able to read it.
    Integration(
        "web_push", "Web push", "notifications",
        ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com", "*.notify.windows.com"),
        "Push alerts to a browser or phone you switched them on in, through that browser's own push service.",
        "The alert, encrypted for your device: the push service sees that a message went to it and when, not what it says.",
        "vapid", optional=True,
        trigger="When an alert fires that you chose for push.",
        sends_your_data=True,
    ),
    # The operator's off-site copy (`backup_offsite.sh`, on its own daily timer). The remote is
    # theirs; the status is the stamp that script leaves beside the snapshots.
    Integration(
        "offsite_backup", "Off-site backup", "system",
        ("the rclone crypt remote you name (BALANCE_BACKUP_RCLONE)",),
        "Keeps a copy of the day's database snapshot on another machine.",
        "The whole database, encrypted by the crypt remote before it leaves. A remote that does not encrypt is refused and gets nothing.",
        "user_configured", optional=True,
        trigger="Daily, by the off-site backup timer, once a remote is named.",
        sends_your_data=True,
    ),
    # A hosted installation's printer (#2250): the hosting side names it, a self-hosted one never
    # calls it — its own browser prints, as always.
    Integration(
        "report_renderer", "Report renderer (hosted)", "system",
        ("the hosting side's report renderer (REPORT_RENDERER_URL)",),
        "Prints a saved, shared or scheduled report as a PDF for a hosted installation, instead of its own browser.",
        "A saved or shared report as the finished page, and a scheduled report as its data "
        "(the figures, the period, the report's title and the names of the accounts and "
        "categories it leaves out), to be printed with this installation's print template — "
        "amounts, categories and account names included; the PDF comes back on the same "
        "connection and the renderer keeps nothing.",
        "api_key", optional=True,
        trigger="When a report is saved, shared or scheduled as a PDF, on a hosted installation only.",
        sends_your_data=True,
    ),
)


async def build_integration_catalog(db: AsyncSession) -> list[dict[str, object]]:
    """Return the catalog with a per-install status: ``in_use`` (configured / has data),
    ``available`` (keyless, used on demand), or ``off`` (optional, not set up)."""
    settings = get_settings()

    # Cheap data-presence checks for the DB-gated integrations.
    from app.models.crypto_wallet import CryptoWallet
    from app.models.enable_banking_session import EnableBankingSession
    from app.models.notification_channel import NotificationChannel
    from app.models.push_subscription import PushSubscription

    crypto_wallets = await db.scalar(select(func.count()).select_from(CryptoWallet)) or 0
    bank_sessions = await db.scalar(select(func.count()).select_from(EnableBankingSession)) or 0
    # A count only: the channel's address is encrypted, and the row does not need it.
    channels = (
        await db.scalar(
            select(func.count())
            .select_from(NotificationChannel)
            .where(NotificationChannel.is_active.is_(True))
        )
        or 0
    )
    push_subscriptions = (
        await db.scalar(
            select(func.count())
            .select_from(PushSubscription)
            .where(PushSubscription.is_active.is_(True))
        )
        or 0
    )

    import asyncio

    from app.core import version
    from app.services import simplefin_sync

    simplefin_on = await simplefin_sync.is_active(db)
    asks_github = settings.OPERATOR_ACTIONS and await asyncio.to_thread(version.origin_slug) is not None

    def _status(key: str) -> IntegrationStatus:
        if key == "simplefin":
            return "in_use" if simplefin_on else "off"
        if key == "enable_banking":
            return "in_use" if eb_app_id_configured(settings.ENABLE_BANKING_APP_ID) else "off"
        if key in {"coingecko", "btc_explorers", "etherscan"}:
            return "in_use" if crypto_wallets else "off"
        if key == "anthropic_proposals":
            from app.services import model_answers
            from app.services.model_proposals import proposals_key

            enabled = settings.CATEGORY_PROPOSALS_ENABLED and proposals_key(settings)
            if not enabled:
                return "off"
            return "failing" if model_answers.load_failure() else "in_use"
        if key == "enable_banking_logos":
            # Only a bank behind a consent gets its logo; an account kept by hand shows a letter.
            return "in_use" if bank_sessions else "off"
        if key == "github":
            # No route with operator actions off (#1120), no call for an origin off GitHub (#2237).
            return "in_use" if asks_github else "off"
        if key == "smtp":
            return "in_use" if settings.SMTP_HOST.strip() else "off"
        if key == "notification_channels":
            return "in_use" if channels else "off"
        if key == "web_push":
            return "in_use" if push_subscriptions else "off"
        if key == "assistant_ai":
            from app.services.llm_providers import active_config

            return "in_use" if active_config() else "off"
        if key == "offsite_backup":
            # The stamp `backup_offsite.sh` leaves. Only a copy that went through is Active: a
            # remote refused for not encrypting was sent nothing, and reads Off like one never named.
            from app.services import backup_health

            return "in_use" if backup_health.latest_offsite_run()[1] == "ok" else "off"
        if key == "report_renderer":
            from app.services.report_pdf_renderer import hosted_renderer_in_use

            return "in_use" if hosted_renderer_in_use() else "off"
        if key == "jsdelivr":
            return "off" if _SCALAR_BUNDLE.is_file() else "available"
        # ECB, the map tiles — keyless, used as part of normal operation.
        return "available"

    # Balance Cloud offers Anthropic and OpenAI, not Ollama (#2328): the row names no server a
    # tenant cannot choose.
    def _no_ollama_here(it: Integration) -> bool:
        return it.key == "assistant_ai" and settings.BALANCE_DEPLOYMENT == "cloud"

    def _hosts(it: Integration) -> list[str]:
        return [h for h in it.hosts if "Ollama" not in h] if _no_ollama_here(it) else list(it.hosts)

    def _data_sent(it: Integration) -> str:
        return it.data_sent.split(" With Ollama,")[0] if _no_ollama_here(it) else it.data_sent

    def _trigger(it: Integration) -> str:
        # Derived from the setting so the text cannot drift from it (it said "Hourly" against 6 h).
        if it.key == "enable_banking":
            return f"Bank sync every {settings.SYNC_INTERVAL_HOURS} h + on-demand connect/sync."
        return it.trigger

    return [
        {
            "key": it.key,
            "name": it.name,
            "category": it.category,
            "hosts": _hosts(it),
            "purpose": it.purpose,
            "data_sent": _data_sent(it),
            "auth": it.auth,
            "optional": it.optional,
            "trigger": _trigger(it),
            "sends_your_data": it.sends_your_data,
            "docs_url": it.docs_url,
            "alternatives": list(it.alternatives),
            "status": _status(it.key),
        }
        for it in _CATALOG
    ]
