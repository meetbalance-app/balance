# Phone shortcuts

Balance installs as a PWA, so the two things people usually mean by "native niceties" — a
home-screen widget and a watch complication — are not available to it. Both require a signed app
bundle (WidgetKit on iOS, an `AppWidgetProvider` in an APK on Android); there is no web API for
either. The `widgets` member exists in the manifest spec but only Edge on the Windows 11 Widgets
Board implements it.

What *is* available costs nothing and is set up below: a long-press menu on Android, and a Siri
Shortcut on iOS that reads a figure out loud or shows it on the Lock Screen.

## Android and Windows: the long-press menu

Nothing to set up. Once Balance is installed to the home screen, long-pressing its icon (Chrome on
Android) or right-clicking it on the taskbar (Edge on Windows) offers **Transactions**, **Insights**
and **Settings** as direct entries.

Safari does not implement manifest shortcuts, so an iPhone home-screen icon has no such menu. That
is what the next section is for.

## iOS: a Siri Shortcut that reads a figure

This works with Balance as it ships — no plugin, no Apple Developer account, no extra software on
the box.

**1. Make a read-only API key.** In Balance, go to *Settings → API keys* and create a key with the
**read** scope (the default). Copy it once; it is not shown again.

> With local TLS on (the default) the key crosses your network encrypted; only with local TLS
> turned off and nothing else doing TLS in front of Balance does it travel in the clear. It is a
> read-only key on a LAN-only service, but treat it like a password: do not put it in a shortcut
> you share, and revoke it in the same screen if a phone goes missing.

**2. Let the iPhone trust the box.** The dashboard's certificate comes from the installation's own
authority, which the iPhone must trust first, or the Shortcut cannot connect: follow
[Trust the local CA](expose.md#trust-the-local-ca), including the last switch under Certificate
Trust Settings. With local TLS off there is nothing to trust; use `http://` below instead.

**3. Build the Shortcut.** In the iOS Shortcuts app, add one action:

- **Get Contents of URL**
  - URL: `https://<your-box>:3000/api/v1/dashboard/safe-to-spend`, with the name the
    dashboard opens by
  - Method: `GET`
  - Headers: `X-API-Key` → the key you just made

Then add **Get Dictionary Value** for the key `safe_to_spend`, and finish with **Show Result** or
**Speak Text**.

**4. Handle the case where there is no number.** Every money field in that response is nullable on
purpose: when Balance holds a currency it has no exchange rate for, it withholds the figure rather
than estimating it at 1:1. So `safe_to_spend` can legitimately be `null`, and a shortcut that
prints it raw will announce "null".

Add an **If** on the dictionary value: if it *has any value*, speak it; otherwise speak something
like "Balance kan dit bedrag nu niet omrekenen". That is the honest reading — not "€ 0".

**5. Put it somewhere.** A Shortcut can be given a home-screen icon, added to the Lock Screen, bound
to the Action Button, or run by voice ("Hey Siri, veilig om uit te geven").

### Other figures worth a shortcut

Any `GET` under `/api/v1/` works with the same key. Useful ones:

| endpoint | field |
|---|---|
| `/api/v1/dashboard/safe-to-spend` | `safe_to_spend`, `per_day`, `runway_months` |
| `/api/v1/dashboard/summary` | `net_worth`, `cashflow_month` |
| `/api/v1/budgets/envelopes` | `ready_to_assign` |

All of them are nullable for the same reason, so the same `If` applies. Each is a plain number in
the installation's base currency, which every one of these answers names in `base_currency` (`EUR`,
`USD`, …), so a shortcut can say which currency it is reading out.

### If it does not work

- **401** — the header name is `X-API-Key`, spelled exactly that way, and the key must be active.
- **403** — the key is missing the `read` scope.
- **Cannot connect** — the phone must be on the same network as the box, and the URL is the
  frontend's address (port 3000 by default), not the backend's; the backend is loopback-only.
- **A certificate error, or "could not connect securely"** — the iPhone does not trust the local
  authority yet, or the URL uses a name the certificate does not carry: see step 2.
