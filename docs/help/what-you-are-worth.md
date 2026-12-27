<!-- help
group: accounts
order: 5
summary: Net worth — the five things it adds together, why it is a reading at one moment rather than a span, and the reasons it shows a dash instead of a number.
keywords: net worth, assets, liabilities, snapshot, milestones, grown, paid in yourself, value of holdings, crypto, withheld, dash, twelve months
-->

# What you are worth

Net worth is the shortest figure in Balance to define: everything you hold, minus everything you owe, on one day. It is not a score for the month and not a total of anything that happened — it is a reading, and the change printed beneath it is the distance between two such readings. Most of what surprises people about this figure comes down to *which day* it belongs to, and to the days Balance refuses to state it at all.

## The five parts

Five sums and one subtraction. Nothing else is in it.

:::figure five-sums-and-one-subtraction

| Part | What it holds |
|---|---|
| **Accounts** | the balance of every account you have, linked or added by hand |
| **+ Investments** | every holding you have recorded, at whatever value you last typed — Balance does not fetch market prices |
| **+ Crypto** | your wallets, in the base currency |
| **+ Possessions** | property, vehicles, valuables, cash, money owed to you and anything else you entered yourself |
| **− Debts** | the mortgages, loans, credit and other debts you entered yourself |

Every part counts **active rows only**. Only an account has off switches, **Hide** and **Counts in your figures**; an investment, a wallet or an entry is deleted. Either way it leaves the figure at once. Days already recorded keep it — except a hidden, left-out or switched-off account, which leaves those that counted it — and days before your first recording are calculated from what is active now, so it leaves those too. A closed account counts up to its closing day and on no day after it.

Amounts in another currency are converted to the base currency one row at a time, each at the stored rate for its own currency, never added raw.

:::note Crypto is not priced while you look at it

A wallet counts at the value worked out when it last synced successfully — the coins it held then, at that moment's rate. Nothing on the card re-prices it against the market of the moment, and a sync that fails keeps the last good value rather than replacing it with a worse one. A wallet that has never synced counts as 0 until its first sync, and the figure's explanation says so.

:::

## What the card shows {#card-net-worth}

<!-- fig: net_worth.v1 -->

The big figure is your net worth at the **end** of the period the dashboard is set to. Beside it stands the change over that period as a percentage of what you started with; beneath it, the same change as an amount. When you started below zero — more owed than owned — the percentage is taken of the size of that start, so it always points the way your net worth moved: from minus ten thousand dollars to minus eight thousand reads as 20% up, not 20% down.

To the right stand three lines: **Accounts**, **Investments & crypto**, and **Assets − liabilities**. Each of the five parts above lands in exactly one of them, and all three are read off the same calculation that produced the headline rather than worked out a second time — so they add up to it.

With no possession and no debt recorded, that third line prints no amount: it reads **Record them** and leads to **Settings → Assets & liabilities**. A **$0** there is a measurement: what you own and what you owe cancel out exactly.

Under the legs, when part of what you own (before any debt) sits in investments or crypto, one sentence says how much:

> 62% sits in investments and cryptocurrency — the part that moves every day.

On a period that has already ended there is no live breakdown to show, so the three legs give way to two — the balance the period opened at, and what it did — and the sentence becomes a yardstick instead: how that month compares with your average month over the year before. A month in which something was added (an account, a possession, a debt) is left out of that average: its change is an arrival, not a month of saving. With fewer than four month-ends behind it there is no average yet, and the sentence names your first balance instead.

The chevron opens the twelve-month drawer. The **Dashboard detail** switch (**Everything** or **Zen**) puts the card at rest: the legs, the sentence and the chevron fold away, and a small line of the last twelve months takes the space they leave. Under **Customize dashboard** this card can only be turned on or off — it has no compact size and no card menu of its own.

## One moment, not a span

This is the misreading worth naming. Set the dashboard to a year and the headline does not become a year of anything. It is still one reading: your net worth on the last day of that period. The span is the *change* underneath it — the reading at the end of the period, minus the reading from the day before it started.

That baseline has a date of its own. When the day before the period falls in a gap between two readings, Balance falls back to the newest reading before it, and the change then covers more than the period on screen. The card does not say so: the words beneath the figure read *vs. last month* either way. It is the one place on this card where a printed change can quietly span more than it is labeled with, so after a gap in the line read the amount as *since that reading* rather than as a month.

## Today is computed, the past is remembered

One number, two mechanisms.

- **The running period** — anything ending today or later — is computed live, from your accounts and entries as they stand at the moment you look. Delete an investment and the figure moves before the next sync.
- **Any past date** reads the newest stored reading on or before that day, plus anything you entered later whose value that day was already known, less any account hidden, left out, closed or switched off since. A closed account stays in up to its closing day, even after you move that day. A house you enter today with a value from 2020 belongs in every reading since 2020.

Balance stores one reading per day, written after every sync and again at 23:55 each night — always for today. No past day is written afterwards, so a day with no reading stays a gap in the line, not a zero. Beyond two years a weekly tidy keeps only the last reading of each month.

If you page back to a month **earlier than the first reading you have**, Balance calculates it. Each account is walked back from today's balance over its bookings; each possession, debt and investment takes the last value you recorded on or before that day. Where your bank sends its balance with a booking, each day is walked back from the first such balance on or after it instead; only the days after the newest one start from today's balance. A difference between today's balance and your bookings then shows only after that newest balance, not in the years before it. An account whose balance at the bank does not move with its bookings is not walked back at all: it counts today's balance on every day from its first booking. A part counts from the first day its value is known — an account from its first booking or the day you stated its balance for, whichever came first, and a linked account without bookings from its first daily reading; a possession from its first value; a holding with no dated values from the day you last typed its figure — and not before. The figure then carries a caption:

> Calculated from bookings and valuations

When a part was not known yet on that day, the caption names it after a middle dot — *Calculated from bookings and valuations · not known yet: accounts*, for a year before your bank's bookings begin. A wallet has no history, so it never counts on a calculated day. Amounts in another currency use that day's rate, or today's before Balance's rate history begins. A booking in another currency than its account's is different: what it took off the balance depended on your bank's rate that day, which Balance does not have, so the account counts only from the newest such booking on. Restate the balance of an account you keep by hand and every calculated day before it reads the new figure, less what moved since. A calculated day is never stored: the line keeps only what was measured, and the chart draws the calculated months beside it as a dotted line that turns solid at the first stored reading — in the drawer and in the small line on the card at rest.

On a past day the panel behind the currency symbol has no steps to show, because those exist for today only. It says which figure you are looking at instead: on a calculated day, the caption above; on a day with a stored reading, the figure recorded on that date, or that figure plus what you entered later or without the accounts that have since been hidden or are no longer active.

## When it shows a dash instead

Four things stop the figure, and all four do the same thing: withhold it. A dash means *not measured*. It never means zero.

- **A currency with no rate.** You hold something in a currency Balance has no exchange rate for. It is not converted one-for-one and flagged; the whole total is withheld, because a total that is quietly too low looks exactly like a correct one.
- **A card whose sign was never established.** The bank sent a positive balance on a card without saying whether it is money held or money owed. See [Credit cards](credit-cards.md).
- **A balance nobody ever stated.** A bank linked an account but sent no balance with it. The zero stored against it is a placeholder, not a measurement, so every total built on it is withheld. See [Balances](balances.md).
- **A past day before anything you hold has a known value.** Before your first booking, your first valuation and your first daily reading, there is nothing to add up, and an empty sum is not a net worth of zero.

On a day when any of that is true no reading is stored either, so the line has a gap there as well.

With no account in your figures there is nothing to withhold and nothing to compute, and the figure is replaced by a sentence and a button rather than by a zero:

> Connect an account and your net worth appears straight away — balances, investments and possessions together.

## The twelve-month drawer

The drawer covers twelve calendar months — from the first day of the month eleven months back up to today. A small label above the line says how many months the line itself actually spans, which on a young record is fewer.

Beside that label, one line splits the change: how much your net worth has *grown*, how much of that was *paid in* — what came in less what went out over the same months — and the rest, *in value*: what the things you hold gained or lost. The three always add up, so when they cannot honestly be told apart the line gives no split: it says *something was added on …* after a first entry inside the span, *nothing recorded before …* when the line starts later than the twelve months, and stays empty otherwise. What the figure IS, and the steps that add up to it, are one hover away on the figure itself: point at the currency symbol beside your net worth and the panel says what it counts and what each part came to.

The line needs two readings — any two days, not two month-ends — and until they exist the drawer counts down instead of drawing one:

> Measuring growth takes time: from two month-end balances we draw a line. There is one — one to go.

## When something is recorded for the first time

Record an account, an investment, a wallet, a possession or a debt for the first time and your net worth jumps — but nothing about your money changed. Balance was told about a house; you did not buy one that day.

So when anything entered the total inside the period on screen, the card **drops the percentage** and keeps the amount. The percentage is the part that would be absurd: a first house set against a starting figure of a few thousand dollars reads as growth of several hundred percent. On the dashboard card the words beneath the figure then read **after something was added**; a phone drops its percentage too, and in the running month says the same words.

The marker is the first day the entry's value is known — an account's first booking, a possession's first value — when that comes before your first daily reading; otherwise it is the first daily reading that holds the entry. A crypto wallet has no history, so it enters on the first reading after you added it. Backdate a value and the entry moves back with it, because your past net worth now carries it from that day — see [A house, a car, a mortgage, a loan](property-and-debt.md).

The opposite case is not caught. Nothing records the day anything but an account was switched off, so the fall it causes carries no caption.

## On a phone

Net worth is the other half of the dashboard's first card, behind a switch reading **To spend** and **Net worth** that opens on **To spend**. The headline is the same figure over the period the pill at the top of the screen sets, with the change beneath it unless the change is zero. The change says *vs. last month* only for the running month, otherwise *since 31 Aug*.

Two tiles, **Savings** and **Investments**, stand in place of the three legs. Savings adds up the accounts you have typed as savings; Investments is the server's total of your active holdings, apart from the headline's walk. Together they cover only part of the headline: your wallets, possessions, debts and every account not typed as savings are in the figure above and in neither tile. Neither appears on a large screen. A tile falls to a dash under the same rule as the headline — a currency with no rate, or a balance nobody ever stated, is withheld rather than estimated. Both are today's, so a period that ended before today shows neither.

The sentence about the share sitting in investments, the yardstick on a period that has ended, milestones, and the whole twelve-month drawer with its split into grown, paid in and in value are all absent. What the phone has instead is a **Net worth trend** card further down the dashboard, over the same twelve months the drawer covers: the readings as a line, the opening and closing figures under it, the change in the corner, and a break rather than a slope over days nobody measured. With fewer than two readings it says what would fill it:

> Appears once your balances have been recorded on two different days.

Nothing on a phone leads further than that card: the phone has had no Reports tab since 13 September 2026. A pasted link to Insights still opens a reduced screen there, whose third icon is net worth — 3M, 6M, 1Y or All, with the current, highest and lowest reading over whichever you pick. [Reports](reports.md#on-a-phone) says what else that screen holds.

## Milestones {#milestones}

> A milestone marks a date on the line — a move, a payoff, a windfall.

A milestone is a date and a label you give it, and it is yours: Balance never creates one, and no figure reads one. It marks the line and changes nothing.

In the net-worth card's drawer they are markers on the line, and only within the months it draws. **Manage milestones** opens the full list by date, oldest first, including any outside those months; there you add and delete them, and a deletion offers an undo.

The parts you enter yourself are the ones that go stale without saying so: [A house, a car, a mortgage, a loan](property-and-debt.md) covers possessions and debts, and [Brokers and investments](brokers-and-investments.md) covers holdings, which you keep current yourself. [Balances](balances.md) covers where each account balance comes from, which is the first part. And net worth is not money you can spend — that question is [Safe to spend](safe-to-spend.md), which counts payment accounts and nothing else.
