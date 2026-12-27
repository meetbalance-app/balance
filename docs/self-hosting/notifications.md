# Notifications & alerts

Balance signals problems and events at two distinct levels. **App-level** notifications tell
*you* about your finances and your bank connections — in-app alerts, web push, notification
channels, email. **Operator-level** signals tell the *admin* that the service itself failed —
`systemctl --failed`, the journal and the dashboard's own notices. They are found in different
places and this page keeps them separate.

## In-app alerts (always on)

The dashboard computes alerts on the fly — nothing to configure to get them:

low disk on the host (warning at 90 % by default, critical at 95 %), sync errors and expiring
bank consents, low account balance (per-account threshold, a global one, or an automatic
threshold of roughly one week of that account's spending), savings-goal pace, budget overrun
(90 %/100 %) and budget pace, duplicate charges, subscription cancel-by reminders and
subscription price anomalies.

Alerts are dismissible; a dismissal expires automatically when the alert's content changes.
Thresholds live in [configuration.md](configuration.md) (`DISK_ALERT_THRESHOLD_PCT`,
`LOW_BALANCE_THRESHOLD`, `LOW_BALANCE_AUTO`).

Once a day at 08:00 (host-local clock) the app assembles the active critical/warning alerts
into a **daily digest** and fans it out to every configured transport below: email, channels,
and web push.

## Web push

**Settings → Notifications → Events**: enable push, pick events per subscription, and use the
"Send test notification" button. Requirements are browser policy: a secure context (HTTPS, or localhost) —
over plain LAN HTTP browsers report push as unsupported (see [expose.md](expose.md)).

The VAPID keys push needs are generated automatically at backend startup and stored in
`backend/.env`. Two consequences: keep `.env` in your backups (a lost key invalidates every
existing browser subscription — they die with a permanent delivery error and have to be
re-subscribed), and optionally set `VAPID_SUBJECT` to your contact address.

**What push delivers:** **Sync error** (an account that could not be synced, or a sync round
that stopped with an error), **Bank connection expiring** (one to three days before a
bank's access ends, checked after each sync), the **Daily digest**, **Large expense**, **Budget
overflow** and **Upcoming bill**. **Bank connection expired**, the **Weekly copilot digest** and
the **Monthly report** go to the channels below only.

## Notification channels (Telegram, Discord, email-to, …)

**Settings → Notifications → Channels**: seven channel services (Telegram, Discord,
Slack, Gotify, Pushover, email, and a custom Apprise URL), all delivered through
[Apprise](https://github.com/caronc/apprise). Each channel has its own event selection and a
per-channel test button. Channel target URLs are encrypted at rest with a `SECRET_KEY`-derived
key — which is one more reason `.env` belongs in your backups, and why `SECRET_KEY` rotation
must go through the rotation script ([backup-and-recovery.md](backup-and-recovery.md)).

A target URL is checked when a channel is saved or changed, and again before every notification
it sends: one whose host is in 169.254.0.0/16 (or fe80::/10), or that reaches one of this app's
own services on this machine — by any of its addresses, `localhost` or its LAN address alike, on
port 8000, 3000, the demo's 8100, 8101 and 3001, or the landing's 3100 — is refused, also when the host
name resolves to one. A mail server named in an email URL's `smtp=` (or an XMPP server in
`xmpp=`) is checked the same way, and so is a file a URL makes Apprise download from a web
address: a key file (`keyfile=`), a `template=`, an email's PGP key (`pgppub=`, `pgpprv=`). A
file on this machine named there (a path or `file://`) is not accepted, as Apprise would read it
as Balance's own service and send on what it holds: host it at a web address instead. A
provider's template name (SendGrid, OneSignal, WhatsApp, Notifyre, SendPulse) is no file and
passes. Such a download follows no redirect, so host the file at its final address, and the token address
inside an `fcm://` key file (`token_uri`) is checked before Apprise asks it for a token. A
Bluesky channel's server, which Bluesky looks up from your handle, is checked before the login
goes there. A Matrix channel goes to the server its URL names and does not look one up from that
host's `.well-known` file: if your homeserver is reached through such a delegation, put the
homeserver's own address in the URL. A web push channel (`vapid://`) is not accepted: it posts to
whatever its subscription file names, which nothing checks, and Balance's own push above covers
your browsers. A target holds one Apprise URL: for two destinations, add two channels. A channel
saved before this check is not contacted either: its row shows the reason under **Send test**
instead. Other services on this machine or your network are fine. A browser's web push
subscription is checked the same way when it subscribes and before each push.
A channel's text is sent as plain text: an email channel receives it escaped, so a label is
shown as written and never as markup.

Channels receive every event push delivers, plus three of their own: **Bank connection
expired** (once the access has lapsed and syncing has stopped), the **Weekly copilot digest**
(Mondays 08:30, skipped when the week had no activity) and the **Monthly report**.

Each channel gets exactly the events it ticks itself, whatever a push subscription ticks, so the
weekly copilot digest reaches a channel with web push switched on as well.

## Email

What the app emails, when SMTP is configured: the daily alert digest (08:00) and report emails
(scheduled report subscriptions at 08:10, plus on-demand shared reports, with the PDF
attached). There are no per-event emails.

There is currently **no Settings screen for SMTP** — set the variables from
[configuration.md](configuration.md) (`SMTP_HOST` empty disables email; `SMTP_PORT`,
`SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`, `ALERT_EMAIL_TO`, `ALERT_EMAIL_ENABLED`). `SMTP_PASS`
lives in `backend/.env`; the rest are app-managed settings without a UI yet, so in practice:
set them all in `.env` before first boot, or via the system-config API.

The STARTTLS upgrade verifies the mail server: its certificate must come from an authority this
machine trusts and name `SMTP_HOST`, otherwise the connection is refused before the password is
sent. A server with a self-signed certificate, or one from a private authority the machine does
not trust, therefore receives nothing; add that authority to the system trust store first. The
email channel under Settings → Notification channels (an Apprise `mailtos://` URL) verifies the
same way unless its URL says `verify=no`.

`SMTP_HOST` meets the same address rule as a channel, with `SMTP_PORT`: the system-config API
refuses to save a link-local server or one of this app's own ports on this machine, and a value
written to `.env` by hand is checked before each mail. A refused server receives nothing; the
backend log says which rule refused it. A mail server on this machine (port 25 or 587) is fine.

Two practical limits: the sender speaks **STARTTLS only** (the classic port-587 flow — plain
port 25 or implicit-TLS port 465 servers fail), and when SMTP is unset only *report* emails
fall back to a local mock outbox (`backend/data/report_share_mock/`) — the daily alert email
just silently does nothing. A scheduled report that lands in that outbox has not been sent, and
its schedule says so: the history line reads *not sent* and the sent count does not move. The
mornings that follow try it again, each leaving another copy in the outbox, so the report still
owed goes out the morning after `SMTP_HOST` is set.

## Operator-level: seeing that the service itself failed

Balance sends no push when one of its own units fails. A failed unit shows in
`systemctl --failed` and in the journal (`journalctl -u balance.service`), and the dashboard shows
its own notices for a full disk and for backups that are late or failing. Detecting a job that
silently *never runs* needs the external heartbeat monitoring described in
[../ops/uptime-monitoring.md](../ops/uptime-monitoring.md).

## Timezones

Every schedule — the 08:00 digest, the 08:10 report subscriptions, the Monday 08:30 copilot
digest, the nightly net-worth snapshot at 23:55, the month close of the budget envelopes at 00:30
on the 1st, the night's backups and prunes — runs on the **installation's time zone**, the one
chosen at the first start or in **Settings → Country and time zone** (Europe/Amsterdam until one
is chosen), whatever zone the host is set to (#1799). The days they count are that zone's too, so
the snapshot records the day that is closing there and the close takes the month that has just
ended there. A changed time zone moves every scheduled job at once, without a restart.

Two things keep the host's clock: the systemd timers of the off-site backup (05:00) and its weekly
verification (Monday 04:30), which systemd runs in the host's own zone (`timedatectl`), and the
one-off jobs a start schedules a minute or two ahead.

## Further reading

- [configuration.md](configuration.md) — every variable named above
- [backup-and-recovery.md](backup-and-recovery.md) — backup timers, `.env`
  in backups
- [expose.md](expose.md) — HTTPS, which unlocks web push
- [copilot.md](copilot.md) — the weekly copilot digest
