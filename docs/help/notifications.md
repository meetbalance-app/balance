<!-- help
group: system
order: 30
summary: Which events Balance can tell you about, the two places a notification can arrive, and what has to be set up on the machine before anything leaves it.
keywords: notification, notifications, alert, alerts, push, web push, vapid, telegram, apprise, digest, trigger, dashboard
-->

# Notifications

Balance can tell you when something happens. Where it tells you is a grid: **which event**, crossed with **how you hear about it**.

> Choose per event how you want to be notified.

## The two places

**On the dashboard.** Always available, needs nothing set up, and works with no internet beyond your own network. Some events are shown there regardless of what you choose:

> Always shown on dashboard

**On your device.** A real notification, on the phone or desktop that opened Balance. This one has requirements, and they are the reason it is sometimes grayed out.

## What it can tell you about {#setting-notif-matrix}

| Event | When |
|---|---|
| Large expense | a transaction goes over an amount you set |
| Budget overrun | a category reaches 90% of its monthly budget, and again at 100% |
| Upcoming bill | a recognized recurring cost is due within three days |
| Bank connection expiring | a bank link expires within three days |
| Bank connection expired | a link has expired or been revoked, and syncing has stopped |
| Sync failed | a bank sync did not complete; once, not every run |
| Daily digest | a morning summary of alerts, budgets and account health |
| Weekly copilot digest | a recap of what changed and what to watch |

The two bank ones are worth switching on. Bank connection expired, like the weekly copilot digest, is never sent as a push notification, so it has no switch for your device: switch it on for a channel instead. A lapsed link stops syncing quietly, and quietly is exactly how you find out three weeks late — see [Your banks](banks-and-consent.md).

## When push is not available

Three separate things stop Web Push, and Balance shows the same line for all three rather than a
dead switch:

> Push notifications aren't available in this browser (it needs Web Push support).

**The browser cannot.** Web Push is not supported everywhere. Here the line is exactly right.

**The server has it switched off.** `PUSH_NOTIFICATIONS_ENABLED=false` on this machine.

**The server has no key.** Web Push needs a VAPID key pair generated on this box.

In the last two the wording blames the browser for a choice made on the server: on a current
browser, check this machine first.

**You said no** is the fourth, and it is named on its own — a browser permission you declined
has to be changed in the browser, not here.

> Browser access denied. Please enable notifications in your browser settings.

All four are recoverable, and none of them affects the dashboard alerts.

## Sending somewhere else {#setting-notifications}

Beyond the dashboard and the device, Balance can hand a notification to a delivery service — Telegram, or anything Apprise can reach. That is **Settings → Notification channels**, and it is opt-in: nothing is configured out of the box and nothing leaves your machine until you add a destination.

An address you add is stored encrypted, and Balance never shows it in full again. That matters when you delete one:

> "Home phone" will be removed. Its address is stored encrypted and never shown in full, so this cannot be undone.

To have it back, you retype it.

:::note What sending a notification means for your privacy

A dashboard alert never leaves the box. A push notification goes through the browser vendor's push service. A channel goes to whatever service you pointed it at.

Balance sends a short message, never your transaction list: a large expense names its counterparty, amount and date, an upcoming bill its name and amount, the daily digest up to three alerts with amounts. That passes through whoever delivers it. That is inherent to notifications, and it is why every one of these is opt-in.

:::

## Dashboard alerts {#dashboard-alerts}

The dashboard half has no switches. It has numbers: a threshold per alert, most of them already set, and one line at the top of the dashboard showing the first alert, observation or bill due this month. With none of those, it says so rather than showing a zero:

> Nothing needs your attention.

That line sits on the dashboard, not on every page.

### Low balance

The only threshold with a field of its own. Click an account on the accounts panel to open it, and set the **Warn me below** amount. Leave it empty and Balance works one out instead:

> Empty or 0 → we pick one ourselves, from your spending pace.

That automatic figure is about a week of that account's own outflow — transfers between your own accounts do not count towards it — measured over roughly the last three months, rounded to the nearest $10 and never below $50. It is worked out per account, so a busy checking account and a quiet one do not end up sharing a number.

Three kinds of account never raise this alert, each for its own reason:

| Account kind | Why it is left out |
|---|---|
| Savings | it is not what you pay bills from |
| Credit card | its balance is below zero by design, so it would warn every day |
| Broker | a low cash balance is the normal state — the money is meant to be invested |

An account whose balance no bank has ever reported is left out too. A figure nobody measured is below every threshold, so warning on it would be the loudest claim on the screen and the least true.

Thresholds are in the base currency, so a foreign balance is converted first — 30,000 forints, about $75, is under $100 — and one without an exchange rate raises nothing.

Behind the per-account fields sits one shared threshold, covering every account without a field of its own: **Default low-balance warning** in **Settings → Notifications**, saved in the app ahead of `backend/.env`. It is **0**, off, out of the box, so the automatic figures are what usually fire. An amount above zero beats the automatic figure on every account you left empty, even while **Automatic** hides the field; with that switch off and no amount, an account with no threshold of its own never warns.

### The thresholds you do not set

None of these has to be switched on, and none of them has a field in the app:

:::figure two-budget-alerts-that-never-overlap

| Alert | Fires when | Where the number is |
|---|---|---|
| Budget | a category passes 90% of its budget for the month, and again as critical at 100%. A payment Balance cannot convert makes the category's spending unknown, and raises neither | fixed |
| Budget pace | what the category has spent plus the payments still planned this month would land at 110% of the budget or more — and only while actual spend is still under 90%, so the two never fire together. A category with no planned payment raises none: the sum is the envelope's own *expected over the end of the month* ([Budgets](budgets-and-envelopes.md)), and it is made of payments Balance has recognized, not of a rate. With a planned payment no exchange rate prices, it appears only once the priced ones reach 110%: *at least* | fixed |
| Upcoming bill | a recognized recurring cost is expected within three days | fixed |
| Low disk | the disk holding the database is 90% full or has fewer than 2 GB free; critical from 95% or under 1 GB | `DISK_ALERT_THRESHOLD_PCT`, `DISK_ALERT_MIN_FREE_GB` |
| Backup out of date, unverified, or with no off-site copy | after two days, thirty days and seven days respectively — the three are explained in [Backups](backups.md) | three settings in `backend/.env` |

Where a number lives in the configuration file, setting it to 0 switches that alert off.

Two things are called a large expense, and they measure differently. The **notification** in the grid above fires on a single debit of $500 or more — that amount is `LARGE_DEBIT_THRESHOLD` — and is checked each morning, not at sync time: each debit once, also one the bank lists days late. The **dashboard** version has no fixed amount at all: it names the largest debit of the last thirty days, and only when that debit is more than twice your average day's spending.

### What marking one as seen does

In the notification panel each alert carries a checkmark, labeled *Mark as seen*, and the checkmark on the line itself clears every alert at once. Neither is a permanent dismissal. Balance stores a digest of what the alert said — its wording, how serious it was, the amount and the limit — and brings the alert back the moment any of that changes. In practice a budget alert returns on the next transaction in that category, and a low-balance alert on the next movement on the account, while the condition holds. When it stops holding, the alert goes on its own.

Only alerts can be marked seen, and **No recovery key for the backups** cannot: it stays until you make a key. The other two things sharing that line — an observation about your spending, and a bill about to leave — have no checkmark; they go when they stop being true.

### The same list, by email

An installation can also have each morning's alerts sent to an email address. The setting that allows it is on out of the box, but nothing is sent until an SMTP host and a recipient are filled in, and both of those live in `backend/.env` rather than on a screen — this is a separate path from the email channel under **Settings → Notification channels**, which is configured in the app. It runs once a day at 08:00 on the machine's clock and sends nothing when there is nothing to report. What it sends is the alert list as computed rather than the list you are looking at: marking an alert as seen hides it on the dashboard, and the next morning's email still carries it. It is the same run that produces the daily digest in the grid above.

## What Balance notices on its own

One of the two things sharing that line with the alerts is an observation. An alert has a threshold — a number you set, or one Balance ships. An observation has none: it is a pattern found in figures you already have. There is nothing to switch on, nothing to set and no checkmark to clear. It is on the line while it is true, and gone when it stops being.

Only the first notification is on the line itself, and alerts come first, so an observation reaches the line only when nothing is alerting. Behind the star and the count beside it is a panel listing every notification, the one on the line included. With a single notification there is no star, because there is nothing left to open.

While Balance has questions for you — about counterparties it would not file on its own — the panel, when it is there, opens on one more line, above every notification, and it counts questions rather than transactions:

> {count} questions about your spending

The whole line goes to **Questions**. It has no checkmark: a question leaves when you answer it. See [Categories and rules](categories-and-rules.md).

An observation is one sentence with the figures that made it:

> {name} is {pct}% pricier than last year ({annual} more/yr)

One sentence has no room to say what put it there. There are nine that can appear, and this is what each of them is measuring:

| The observation | What has to be true |
|---|---|
| A recurring bill is creeping up | a recognized recurring charge, still running, averaging at least $5 a time, billed monthly, quarterly or yearly, and either a subscription, a fixed cost or a direct debit, is at least 4% more expensive than a year ago **and** the rise is worth at least $12 a year. Both levels are the ones the subscriptions card shows for it: what it costs a month now, and what it cost a month a year ago |
| A new recurring charge | a charge still running, first seen in the last 75 days after a whole billing period without it, worth at least $8 a month, seen at least twice. Three at most |
| A recurring charge stopped | a charge seen at least four times, worth at least $5 a month, and regular enough that Balance's own confidence in it is at least a half, whose last one is more than twice its usual gap ago — and no more than a year ago. Three at most |
| Your recurring costs are climbing | at least two recurring charges, still running, started in the last six months, each at least $2 a month, together at least $15 a month. It counts a charge only after a whole billing period without it. A new charge with no exchange rate makes that total unknown, and then this one does not appear |
| A positive month | last calendar month took in more than it paid out |
| A category above its own average | this month's spending so far in a category is more than 15% above its average over the three whole calendar months before this one — averaged over the months it had any spending in, and at least two of them must have. A month counts only when your first transaction is on or before its 1st. Two categories at most |
| A large debit | the biggest single payment out of the last 30 days, when it is more than twice your average day's spending over those same 30 days — and only once those 30 days hold at least twelve payments out, because without them there is no normal day to be twice of. This is the dashboard half of the large expense described above |
| Salary not received | nothing has come in under **Salary** so far this month, and three working days have passed since the day it was expected |
| A shop you spent far more at than usual | a shop you paid in at least two of the previous three whole months (counted the same way), usually at least $25 a month, at least $75 this month, and at least 2.5 times its usual level. One at most, and it is left out when the four kinds above it have already produced five |

The amounts are as on a base currency the size of the dollar. On another base currency each is the same money as a round figure: ¥500 where the table says $5.

The first four are worked out by a separate engine and take up to the first five places, ordered by how serious that engine rates them; the other five follow in the order above, and the whole list stops at nine.

**The salary one counts from the day Balance detected.** Balance can work your pay day out from your own history — the salary cycle, see [Safe to spend](safe-to-spend.md#setting-salary) — and this observation uses that answer. So a salary that lands on the 28th is measured from the 28th, even while settings still say 25, and one due on the 1st that books on the 31st is on time. If you switched **Auto-detect** off in **Settings → Salary cycle** and typed a day yourself, it counts from that day. When Auto-detect is on and there is too little history to read a day from, it says nothing: the stored day is a default nobody observed, and a salary cannot be late for it.

**Four of the nine count more than your totals do.** The positive month, the category average, the large debit and the shop spike stay inside the cash flow definition: accounts a bank syncs while they are still active, with payments to your own accounts, excluded categories and bookings you took out on their own left out. The four about creeping, new, stopped and climbing recurring charges come from the recurring-payments engine, which leaves out the same three but also reads accounts you keep by hand. The salary one simply looks for money in under **Salary**, on any account you have not hidden. Rows hidden as duplicates are out of all nine; internal transfers are out of eight, the salary one having no such filter.

**On a phone** the line becomes the bell described under *On a phone* below. Each observation appears there in the longer sentence the backend built rather than the short one the line draws — some of them with cents, where the line always rounds to whole amounts — and in English, whatever language the rest of the app is in.

Nothing about an observation is stored. There is no seen state to clear and no way to dismiss one. The browser asks for the list again every ten minutes, and each time it is worked out from scratch.

## On a phone

The phone dashboard has no alert line. The bell holds it instead: a dot when an alert, an observation or a question is waiting, and a sheet listing the alerts, worded as on a larger screen, and the observations, under a line that counts the questions Balance has about your spending and opens **Questions**. With none of the three, it says so:

> You're all caught up.

The third thing that shares that panel on a larger screen is not in the sheet. Bills about to leave are missing, so nothing here replaces the upcoming-bill alert with the fuller row that runs to month end; on a phone you get the alert, three days ahead.

The cross beside an alert does what **Mark as seen** does on a larger screen, though it is labeled as a close button. There is no **Mark all as seen**, and the observations carry no cross at all.

The grid at the top of this page is not on the phone. **Settings → Notification channels** there is the list alone — a dot for active, the name, the kind and the masked address, each with an icon button that sends a test — and it says where the rest is:

> Add or edit channels on a larger screen.

That includes push, which is per-device: a phone-width screen never draws the switch that subscribes a browser, and subscribing a larger screen subscribes that screen. The low-balance threshold is out of reach for a different reason — **Warn me below** sits on an account card, and the phone has no accounts panel. See [Balances](balances.md).

## If nothing arrives

Work down in this order:

1. **Is the trigger switched on** for the channel you expected, in the grid?
2. **Is push active on this device?** It is per-device, so a phone and a laptop are set up separately. The screen says *Notifications will be delivered to this browser*, beside **Switch off**.
3. **Did the event actually happen?** A budget alert needs a budget; an upcoming-bill alert needs a recognized recurring cost — see [What is coming](forecast-and-subscriptions.md).
4. **Is it on the dashboard but not on your device?** Then the event fired and delivery is the problem, which is a much shorter list to check.
