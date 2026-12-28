<!-- help
group: planning
order: 10
summary: One figure that answers "how much can I actually spend". What it counts, what it deliberately leaves out, and why it is lower than your balance.
keywords: safe to spend, buffer, free to spend, upcoming bills, card balances due, per day, runway, floor, threshold, payment account
-->

# Safe to spend

Your balance says what is in the account. It does not say how much of that is already promised to somebody else. Safe to spend is the second number: what is left once this month's known bills and card balances are set aside.

It is almost always lower than your balance, and that is the point.

## The sum {#card-safe-to-spend}

<!-- fig: buffer.v1 -->
<!-- fig: safe_to_spend.v2 -->

Four parts, and no cleverness in between:

:::figure the-subtraction-behind-safe-to-spend

| Part | What it is |
|---|---|
| **Buffer** | what is in your **payment accounts** right now, less payments your bank has not booked yet |
| **minus upcoming bills** | recurring bills still due before the end of this month |
| **minus card balances due** | what is open on your credit cards |
| **= safe to spend** | what you can spend now without falling short on those bills or cards |

Balance also spreads it over the days left: a daily companion for when the month has two weeks to run and the number looks bigger than it is.

## What is not in the buffer

**Savings are not in it. Broker cash is not in it.** Only payment accounts count.

That is deliberate. Money you moved to savings is money you decided not to spend; counting it here would undo that decision every month. Move it back and it is in the buffer again.

Your house is not in it either, nor your investments. Those are net worth, which is a different question.

## A payment your bank has not booked yet

A card payment often shows in your bank's list, pending or on hold, a day or more before it is booked. Your bank's balance leaves it out, but the money is spent, so Balance takes it off the buffer at once. When the bank books it, often under a new reference or for a slightly different amount, the booking replaces the pending line. A pending payment to a linked credit card also comes off what is open on that card, never below nothing, so the money is not set aside twice. Money on its way *in* counts only once booked. Nor does a pending line more than about three months old: Balance no longer asks your bank about it, so nothing says it is still pending.

## What counts as an upcoming bill

Bills Balance knows about: the recurring charges it has recognized from your history, still to leave your account before the end of the month. A weekly bill counts once for each week to come. A bill paid from savings or a broker account is left out, being outside the buffer; one charged to a credit card is set aside until it is on the card. It tells you how many:

> Committed to 7 recurring charges

Opening the figure shows the list under a heading that says exactly what it is:

> still leaving your account

**A bill stays in the list until the payment appears at your bank**, not only until its expected day: for a monthly, quarterly or yearly bill, the day of the month it usually goes out (a bank can book it a day or two later). A payment a weekend or holiday moved counts for its own day: rent due on the 1st that went out the Friday before is next expected on the 1st. Until then it is set aside, under its expected day. Once your bank lists a payment Balance recognizes as that bill, booked or pending, the bill leaves the list, so it is not counted twice. A bill still missing a whole cycle after its day (a month for a monthly charge, a year for a yearly one) is taken to have stopped and drops out.

The list closes on its own total, and says where that total already went:

> Already deducted from the amount above

A bill that is not recurring — a one-off invoice, a repair — is not in there. Nor is a direct debit seen once: one payment does not say when the next comes, so it is set aside from the second. Safe to spend is protection against the bills you have every month, not a forecast of your life.

## Your credit cards

What is open on your credit cards is set aside too, under the bills when you open the figure:

> Card balances due

A card paid off next month counts too: that money is certain to leave. With a card open, the line under the figure names both — *Committed to 7 recurring charges and your card balances* — and its amount is the two together, so the buffer minus it is the figure at the top, on a phone too.

A card's payment is that same money, not a bill too: Balance knows it by the card's [settlement account](credit-cards.md) or the payee named on it; otherwise, on a hand-kept card, by its category *Credit card payment*, unless such payees outnumber the cards kept by hand, one paid on two set days of the month counting twice: then each stays a bill. A card is paid once a month, so an account or payee paid on more set days than it has cards, as rent on the 10th and a card on the 25th, keeps its other payments as bills; where Balance cannot tell which is the card's, it takes the one with the least still to pay this month. A weekly payee has no set days: all its payments are the card's. One paid every two weeks, with a few months of history, can read as two set days and keep a payment a bill: more set aside, never less. The day a linked card is paid, the figure does not move. A card kept by hand drops only when you enter its new balance.

## The figure that keeps it company

<!-- fig: monthly_burn.v1 -->
<!-- fig: runway.v1 -->

Safe to spend answers a question about this month. One smaller figure beside it answers a longer one, and it is built on a different number: **what you spend in an ordinary month.**

That rate is a **trimmed mean over six months**: with at least five months of spending, the highest and the lowest are dropped and the rest averaged, so one December or one month away changes it very little — a rate that jumps every time a boiler breaks cannot be spent against. Only months Balance saw from their first day count: the month of your first transaction is left out unless it fell on the 1st, because part of a month averaged as a whole makes your spending look lower and the runway longer. Until one whole month has passed there is no rate, and the runway shows a dash.

**The runway** divides your buffer by that rate: how many months your payment accounts would last if nothing came in and you carried on spending as you do.

Both explain themselves as the money figures do: point at the **mo** after the runway, or the **/day** after the daily allowance, and the panel says what went in and what came out — as the forecast's **%** and the well-being score's **out of 100** do.

It is withheld along with safe to spend itself. If a currency cannot be converted there is no rate to divide by, so a dash appears rather than a runway computed from half your accounts.

## The bar, and how much of the month has gone

**The pace line** measures this month against itself. The room is what is safe to spend plus **what you have actually spent since the 1st**, so the percentage says how much of this month's own room has gone. It sits under a second percentage, how far through the month you are, and together they are the point — 60% of the room used on the 10th is a different month from 60% used on the 25th.

The bar is drawn only when both halves are known. A month's spending that cannot be converted withholds it, the same way an unconvertible balance withholds safe to spend — a bar filled to nothing would be a claim about a figure nobody measured.

## The warnings it can give

**Short of this month's known bills.** The bills due before month end, and what is open on your cards, come to more than the buffer; with a card open the line names the cards too. It is arithmetic, not a judgment: something has to move.

**Your floor.** You can set a lowest acceptable balance, and Balance warns when the buffer, less the bills and the cards, goes under it:

> Lowest point $240, under your floor of $500

**An account that is behind.** Beside the figure stands when it was last updated: the age of its oldest linked account. After three days without news a warning names that account, or says how many: what you paid since is not off yet. An unfinished first sync is named too.

## When it says nothing at all

On a fresh install, or with no account in your figures, there is nothing to compute from, and Balance says so instead of showing a zero:

> As soon as your first transactions arrive, we work out what is free to spend until the end of the month.

A figure it cannot compute honestly is withheld rather than estimated.

## Salary cycle {#setting-salary}

If you are paid on the 25th, the 1st of the month is an arbitrary line to measure from. The salary cycle moves it: a financial month starts on the day your salary lands and runs to the day before the next one, so one month holds one pay packet and the bills that came out of it.

It is off on a fresh install, and everything stays in calendar months until you turn on **Use financial months**, in **Settings → Salary cycle** — a topic of its own, on a large screen and on a phone:

> Every financial month starts on your salary day instead of the 1st.

A salary month is named after the calendar month whose pay day it is built from, so the one starting on 25 May is May, though most of its days fall in June. The current one stops at today.

### Which day it starts on

The start is a real deposit, not a date in a table. Balance looks for money coming in filed under **Salary** itself, within a few days either side of the day it expects, and takes the deposit closest to that day; where two are equally close, the larger one wins. Rows hidden as duplicates are skipped. Where the window holds nothing, the expected day is used.

**Paid more than once a month**, the salary month starts on a payday, usually the first.

**Auto-detect is on by default**, and then the expected day comes from your own history: the median of the days your salary arrived on over the last fourteen months, read round the month's end: the 31st sits beside the 1st. It needs deposits in at least three separate months before it answers, and sizes its search window from how far your pay day wanders — between two and seven days either side. Until there is enough history the card says so, and names the day it falls back to:

> No recurring salary detected yet — using day 25.

Turn auto-detect off and you type the day yourself. The field takes 1 to 31 and the default is 25; a day past the end of a short month is pulled back to the last one, so 31 anchors on the last day of February. A pinned day, and the fallback day while detection has nothing, is searched five days either side; no screen changes that.

:::warn On a phone, a pay day after the 28th is not saved

The mobile settings screen accepts 29, 30 or 31 in the field and stores 28, without saying so. Set a pay day above the 28th on a larger screen, which saves what you enter.

:::

### What changes when it is on

The period picker in the header gains a third tab beside **Month** and **Range**, called **Salary month**, with a stepper and a dropdown covering the last twenty-four of them. The line under the tabs reads the span you chose — 25 Apr – 24 May 2026 · 30 days — worth reading, since the tab, the stepper and the picker's trigger name a salary month by its month alone. Everything the header bounds moves with it, the report builder's copy of the picker included; [What came in and what went out](money-in-and-out.md) sets out which cards follow the header and which ignore it.

**Four figures never see the cycle**, because they never ask the header. Safe to spend is the first: it always measures to the last day of the calendar month, setting aside the bills due before the 31st, not before your next pay day. The envelope board and the month close are the second: an envelope, and its close, belong to a calendar month. The end-of-month projection is the third, and the dashboard's **Budgets** card the fourth: it shows this month's envelopes whatever span the header is set to — [Budgets and envelopes](budgets-and-envelopes.md#card-budget) says why.

### The other setting in the same card

Under the pay day sits **Forecast: income categories**, which is not about the cycle at all:

> Select which categories count as income in the end-of-month projection. This prevents one-off refunds or bonuses from inflating the forecast. Leave empty to detect recurring income categories automatically.

Empty is the default, and a working one: the projection then finds the categories that paid you in at least three of the last six months and are net positive over them. Selecting categories replaces that with your list, chosen from those that took money in and came out net positive over the last twelve months. See [What is coming](forecast-and-subscriptions.md).

## On a phone

Safe to spend and your net worth share the first card on the phone dashboard. A two-way switch at its top reads **To spend** and **Net worth**, and opens on **To spend**. The headline, the per-day figure and the days left are the large screen's, and the period control does not move them: this card asks the server for no period. Unlike a large screen, it does not print the date it measures to.

Under them sit four tiles: the buffer, what is committed with its count, the daily allowance — the per-day figure again — and the runway. No pace line, month-progress percentage, floor warning or list of bills: the tile label's count is all that is left of the list. Beside the heading a pill reads **On track** when safe to spend is zero or above and **Short** when it is below; a withheld figure gets no pill. Your floor is not tested on this card, though an account under its own low-balance threshold still raises an alert, behind the bell in the header.

Two tiles are about the buffer: the **Available buffer** tile is money, the **Coverage** tile is the runway, a count of months with **mo** after it. A large screen calls the runway Coverage too, and leaves the buffer amount off the card.

## If the number looks wrong

Work through it in this order — the first two account for most of it:

1. **Is a transfer counting as spending?** If an account you own is missing, money moved to it looks like money gone. See [Moving money between your own accounts](moving-money.md).
2. **Is a bill missing or doubled?** Check what Balance thinks is recurring — see [What is coming](forecast-and-subscriptions.md).
3. **Is a savings account being treated as a payment account?** Only payment accounts are in the buffer; the account's kind decides that, and you can change it on the account.
4. **Has anything synced today?** The line beside the figure says when.

[When a figure is not what you expected](figure-not-right.md) covers the general case, and [Balances](balances.md) the specific one of a figure that moved on its own.

Safe to spend answers "what is left in the account". If you would rather decide where this month's money goes before you spend it, that is [Budgets and envelopes](budgets-and-envelopes.md) — a different question, and the two do not have to agree.
