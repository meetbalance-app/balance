<!-- help
group: planning
order: 30
summary: What Balance thinks is coming — the end-of-month projection and the recurring charges behind it — and how to correct it when it is wrong.
keywords: forecast, projection, end of month, recurring, subscription, subscriptions, fixed costs, renewal, notice period, cancel, salary, runway
-->

# What is coming

Two things in Balance look forward. The **forecast** projects the rest of this month, and **subscriptions** are the recurring charges it is projecting from. They are the same machinery seen from two ends, which is why they are on one page.

## The end-of-month forecast {#card-forecast}

<!-- fig: confidence.v2 -->

:::figure three-windows-on-one-month

It reads a pattern out of your own history and carries it to the last day: what you usually earn, what usually goes out, and what is already known to be due. It says which it is:

> Based on a 3 month average

**It needs a pattern before it can find one.** On a young install it says so rather than drawing a line through two data points — and a month Balance only saw the tail of, because the bank link or the first import started partway through it, is not one of the months it averages:

> A projection appears here once there is a month of income and spending to read a pattern from.

**Paid every two weeks, a month with three paydays expects all three.**

**The band around the line is confidence, not a range of outcomes.** It widens as the projection gets less certain. It is a score drawn as a shape, not a statistical interval — Balance's own description says exactly that, and it is worth taking literally. **It waits for two months.** Part of the score is how steady your past months were, and one month has no spread to judge that by — so with a single month behind it the card draws the projection with no band and no percentage.

**The line is laid out on the calendar.** The solid part — what has already happened — runs as far along the axis as the month has gone by, and the dashed part covers the rest, so three days in, the solid part is a tenth of the line.

**Savings you keep by hand are not in it**, and that follows from what the projection reads rather than from a rule about them: it works from income and expenses — money that moved — while net worth counts what you own. A manual savings account has a balance and no transactions, so it lands in the second and never in the first. They are yours, they count towards what you own, and they are not part of what flows through your month.

## What Balance thinks is recurring {#card-subscriptions}

Balance recognizes repeated charges from your history: same counterparty, similar amount, regular spacing. Those become the recurring costs behind the forecast, and the bills that [Safe to spend](safe-to-spend.md) sets aside.

Two charges to the same counterparty on days of their own — 120 on the 20th and 300 on the 28th, say — are two bills, each expected on its own day, on one row at what both cost a month; one that stops no longer counts. A direct debit paid once is not on this card yet: one payment does not say how often it comes, so until it goes out a second time it is no monthly cost here or in the forecast, and no bill in Safe to spend. A charge you marked as recurring, or one under a mandate, whose spacing fits no week, month, quarter or year — every 75 days, say — has an unknown rhythm and counts at a twelfth of what it costs a year: 100 every 75 days is 40.56 a month.

It leaves out what your reports leave out: a payment in a category you excluded from cash flow, a booking you took out of the totals on its own, and a payment to one of your own accounts — also one you marked as no transfer. So a standing order into your own savings is not a fixed cost here, and the fixed costs and subscriptions in a report list the same charges as this card.

:::figure what-makes-a-charge-recurring

Two lists, and the split is by kind rather than by size. **Subscriptions** are things you signed up to and could cancel. **Fixed costs** are the rest — rent, insurance, a loan payment.

When a charge is in the wrong list, move it: **Move to Subscriptions**, or set it back to automatic. Your decision is kept.

## Renewal dates and notice periods

A subscription can carry the contract facts Balance cannot see for itself, and this is the part that saves actual money. The subscription's edit panel has two fields for them, **Contract end date** and **Notice period (days)**, and the reminder needs both: the last day to cancel is the contract end minus the notice period.

- **From 45 days before that day**, the row carries a small badge with the days left, and the dashboard tells you to cancel in time. The badge's tooltip:
  > Cancel before 14 March or it renews
- **From the start of the notice period until the contract end**, the edit panel says so, with the days left until the contract end:
  > Notice period window is open

A status other than **Active** stops all of it: a subscription pending cancel, paused or canceled gets no badge, no dashboard notice and no panel warning.

None of this is filled in for you. A bank transaction says what was paid, never what you agreed to. A subscription row missing both fields carries a small marker that opens the panel, labeled:

> Add a contract end date and a notice period to a subscription to get a cancel-in-time reminder.

A row missing one of the two names it in the row instead, *add end date* or *add notice period*, and that opens the panel too.

Balance never cancels anything. It has no way to and would not be asked to — it can only read your accounts. What it can do is tell you in time.

## When the forecast is wrong

The forecast is only as good as what it thinks is recurring, so check that first.

**A charge is missing.** It has not repeated often enough or regularly enough to be recognized, or the counterparty name changes each time — a common trick with card payments through a payment processor. There is nothing to fix in the forecast; fix it in the list of recurring charges.

**A charge is counted that has stopped.** Something you canceled is still in the projection. Open its latest payment in the transaction list — on a larger screen, a click on its name on the card finds them — and press **Not recurring** under **Actions**; a payment older than about thirteen months does not offer it. Balance asks first; then every payment to that counterparty leaves the recurring list, the forecast and the bills Safe to spend sets aside, and a bar offers **Undo** for a moment. Left alone, a stopped charge drops out by itself about two periods after its last payment: two months for a monthly one.

**A one-off is being treated as recurring.** Two similar payments to the same place can look like a pattern. **Not recurring** takes it out the same way; if you put it on the list yourself, **Remove override** in the same panel sets it back to automatic instead. The mark sits on the one payment you pressed it on, and that payment's panel offers **Recurring again** to put it back. After about thirteen months that payment is older than anything Balance reads for this, so a charge that is still running then comes back: mark its latest payment again.

**The projection is wildly high or low.** Look at the basis line first — "based on a 1 month average" is a very different claim from "3 month". A single unusual month drags a short average badly.

**Everything is off by the same shape.** Then it is probably not the forecast. A transfer between your own accounts that is counting as spending distorts every figure that reads spending, and it is the most common cause by a distance — see [Moving money between your own accounts](moving-money.md).
