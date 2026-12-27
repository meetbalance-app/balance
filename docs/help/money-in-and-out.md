<!-- help
group: transactions
order: 5
summary: The six dashboard cards that count what came in and what went out. The one rule most of them share, the three cards that do not follow it, and what each figure leaves out.
keywords: income, expenses, cashflow, money flow, waterfall, spending pulse, per day, peak, category trends, heat ribbon, riser, income vs expenditure, revenue, expenditure, income sources, concentration, well-being, gauges, booking date, period, manual account, cash flow
-->

# What came in and what went out

Six cards on the dashboard answer the same family of question: what came in, what went out, and where it went. They do not all count the same transactions, and nothing on screen says which ones each of them counts. This page is the rule most of them share, then each card in turn — the figure it puts in the big slot, and what it leaves out.

## What counts as money in and money out

Income, Expenses, Cash flow, Money flow and Income vs. expenditure all read one set of transactions. A transaction is in that set only when all five of these are true.

:::figure what-crossed-your-household

| A transaction must be | Which rules out |
|---|---|
| on an account a bank syncs, and still active | everything on a manual account, and anything on a linked account you deleted or the sync switched off |
| paid to or from a party you do not hold | money moved to an IBAN of your own — a missing counterparty IBAN counts as external |
| not marked an internal transfer | a transfer Balance matched, and one you marked yourself |
| not a row hidden as a duplicate | the hidden half of a merged pair |
| in a category that is not excluded from totals, and not excluded on its own | the categories excluded from totals — **One-off income** and **Construction deposit** ship that way, and any you switched off yourself — and a booking you took out in its row menu |

The first line catches most people. **A manual account contributes nothing to any of these figures.** Money you imported from a statement onto an account you keep by hand is in your list, in your balances and in your net worth, and it is in none of the five figures above. Neither is an account you deleted, or one the sync switched off as a technical duplicate.

The last line is a switch you own, in two places. On a category, **Exclude from totals** says exactly what it does:

> Transactions in this category are not counted in income, expenses and cash flow.

You set those in **Settings → Categories**, and the Income gauge carries an eye with a count when any income category is excluded. The same words in a transaction's row menu take that one booking out, and the eye names those too, on a line of their own. The eye explains the Income figure, so it counts only what was left out of income: excluded income categories and incoming bookings taken out. What spending leaves out is not in it.

Together these five are the answer to "why is my figure lower than my bank app's". The bank counts everything that crossed the account. Balance counts what crossed your household.

:::note The three built on their own query count what the gauges count

**Spending pulse**, **Category trends** and **Income sources** are built on their own query, and all three use the rule at the top of this page: accounts a bank syncs while they are still active, counterparties that are not an IBAN you own, and no internal transfers, rows hidden as duplicates, excluded categories or bookings you took out on their own. A manual account reaches none of them, exactly as it reaches no gauge.

What still differs is the grouping, not the set: Spending pulse groups by the day the money was spent, and Category trends by category and month.

:::

## The period they are measured over

The header sets the period: a month, a range, or — once you have set up a salary cycle — a salary month. The quick picks are this week, the current month, the previous one and this year; beside them, look-backs of 3 or 12 months, 3 or 5 years, and all time. With nothing chosen it is the current month: the 1st up to today. A month you step back to runs to its own last day. The period travels in the address once you change it — `?month=2026-08`, `?from=…&to=…` or `?salary=…` — so a reload, the back button or a link you send opens on the same one.

The period is matched on the **booking date** — the day your bank filed the transaction, not the day you paid. A purchase made on 31 January and booked on 2 February is in February for every figure on this page.

Two cards ignore the header entirely. **Category trends** has its own year stepper; **Income vs. expenditure** always shows the last twelve months. **Spending pulse** follows the header until you step it to another month, and then it does not.

## Amounts in another currency

Every figure converts each currency separately before anything is added, and never adds two currencies raw. The rates come from the European Central Bank's daily feed and are refreshed once a day.

When a currency in the period has no rate, the figure holding it is withheld — a dash, not an estimate. A dash means *not measured*; it never means zero. Withholding is per figure, so Income can be withheld while Expenses stands, and Cash flow falls with either of them.

## The four gauges {#card-kpi-bar}

<!-- fig: cashflow.v1 -->
<!-- fig: income.v1 -->
<!-- fig: expenses.v1 -->

Four cells across the top of the board, named **Gauges** in Customize dashboard. The card has no heading of its own, only the four labels.

- **Income** — every amount above zero in the period, added up.
- **Expenses** — every amount below zero, added up, and shown as a negative figure with a minus in front of it.
- **Cash flow** — Income minus Expenses. What the period added or took away, not what is in your accounts.
- **well-being** — a score out of 100. Not money, and covered below.

All four are drawn as whole amounts, no cents.

Click the Income cell and the transaction list at the foot of the board filters to money in, and scrolls to itself; click Expenses and it filters to money out. Cash flow and well-being do not filter anything.

Income and Expenses are built to carry their comparison as a **percentage**; Cash flow carries its as an **amount**. That split is deliberate: a percentage change on a figure that crosses zero says nothing, and the amount is the part you can act on.

**Month on month, a month that has ended is set against the month before it.** Choose a whole month that is over and the card asks the server for that month and the one before it, so each pill compares the month on screen with its own previous month — never with today. The month before counts only when your records reach back to its 1st; a month they start partway through is only partly counted, so then there is no pill. Where either month's Income or Expenses was withheld for a missing rate, that cell carries no pill — and where this month's Cash flow was, its pill shows a dash. A period that is not one whole calendar month, such as a salary cycle, carries no month-over-month pill.

**Except on the month you are in.** There the Expenses cell compares like with like: what you spent from the 1st to today against what you spent from the 1st to the same day last month, as an amount with its direction and no cents — *$214 more than to 20 Sep*. A month in progress against a whole month would say "−38 %" on the 20th of every month, which is a figure nobody can act on. The panel behind the figure names the two windows it compared. Income and Cash flow carry no month-over-month pill while the month is still running, for the same reason.

The **YoY** pill on the Cash flow cell switches all three comparisons to the same dates a year back; a whole month reads against that whole month, so February keeps a leap year's 29th. Zen removes the pill and puts the mode back to month on month, so you are never left reading a comparison you cannot see named — so in Zen every comparison you see is with the month before. Where this period's own figure was withheld for a missing rate, the cell shows a dash, with no comparison beside it.

The eye on the Income cell opens the income categories you excluded:

> Not counted in income, expenses or cash flow — but they are in your net worth.

When nothing in the period contributed, all four figures give way to one line:

> As soon as your first transactions arrive, your month stands here in four numbers.

That is a count of contributing transactions, not a test for zero. A period whose income and spending happened to cancel out still shows its figures, because zero is a measurement and empty is an absence.

### The well-being score

<!-- fig: financial_health.v2 -->

Four parts, 25 points each.

- **Savings goals** — the share of your goals on track. Full marks when all of them are. A goal without a target date has no pace to keep and counts once reached, so undated goals can drop this part and leave the score a dash.
- **Budget adherence** — the share of your budgeted categories that stayed inside their limit, a parent counted together with its children. Full marks when none went over.
- **Net-worth growth** — where your net worth went over roughly the last four months. Full marks at 5% up. The trend needs a whole month inside it; until then it falls back to the period's own change, at the same 5% — but only when that change covers the whole period. On a first sync there is one balance record, and on the second day the "change" would be one day's movement presented as the period's; both are dropped rather than scored, and what is left is whether your net worth is above zero.
- **Fixed-cost ratio** — the recurring charges Balance is at least half sure of, against the income of the last whole month Balance saw: a full month of charges against a full month of income, so the part does not swing with where in the month you are. Full marks at 30% or less. Until Balance has actually recognized a recurring charge — it needs the same one three times — and until there is a month your ledger covered from its first day, this part is dropped: nothing found is not the same as nothing owed.

A part with no input is dropped rather than scored zero. A fresh install has no budgets and no net-worth history, and scoring those as failures would grade you on things you have not set up yet.

**What dropping a part does to the score.** The parts that remain are rescaled to 100, so each one that drops out hands its 25 points to the others. That only holds up while most of the picture is visible, and **below three measurable parts there is no score at all** — the cell shows a dash, no letter grade. Two parts would each decide half of a reading of your whole finances.

The drawer opens on **four parts of 25** and lists all four, with a dash beside each part that had no data — so the parts you can see do not add up to the score above them, and neither the cell nor the drawer says how many of the four the score was built from. A closing line in the drawer names the weakest part that *was* measured and the value at which it would score full marks.

## Money flow {#card-cashflow}

<!-- fig: cashflow.v1 -->

Where the period's money went. The card is not a cascade: a thin strip across the top is your income, and under it stands one stem per spending category, largest first, all rising from a shared baseline.

The figure at the top of this card is a **name**, not an amount. Balance walks your income down through the posts in that order and names the first one whose step lands below the line — the category where your income ran out. That stem is the dark one.

> that is where your income ran out — the dark part it still covered, the rest it did not

When income covered the whole period there is no crossing, so the card names the biggest post instead, under the label **largest post**:

> your income covered the whole period — $412 left over

And when one post is half the period's spending or more, that dominance replaces the reading line rather than joining it, naming the post and the share of the month income covered.

A **post** is one category's total for the period, never a single transaction, and a split transaction is counted in the categories of its parts. Seven posts are named. Past seven the smallest fold into one **Other categories** column, and that column opens up one more category at a time — to twelve columns at most — for as long as the pooled column would otherwise be the tallest thing on the card. Spending with no category is a post like any other: named when it is big enough, folded into Other when it is not. That is why the posts come to the Expenses gauge exactly — except for a split with a part in an excluded category, where the gauge counts or drops the whole booking by the category it is filed under.

The strip above the stems is the coverage: dark for the share of your spending income paid for, hatched for the rest, with a hairline where income ran out. The stems are scaled against the **biggest post**, not against your income, so their heights compare posts with each other.

There is no footnote under the shape: it would repeat the reading line above the bar, which is what tells you which way the period went:

> your income covered the whole period — $412 left over

and, when it did not:

> that is where your income ran out — the dark part it still covered, the rest it did not

The drawer breaks each post into the part income covered and the part that did not, and closes on **Not covered by income** — the period's whole shortfall. That closing figure is never smaller than the drawer's own trigger line, which counts only the posts income never reached at all; the difference is the uncovered half of the post income ran out inside. In a covered month the closing row is not drawn.

**It does not say where the rest came from, and that is deliberate.** Until 30 August 2026 all three of these sentences said your savings account made up the difference. The card never checked: it reads the sign of one subtraction — income minus spending — and never looks at what is in savings, which the same response already carries. Rendered against no savings account, an empty one and one holding $500, the sentence came out word for word the same. It could not be repaired with a threshold either, because the figure the card holds is a balance as it stands **today**, and a balance today never proves money left it over a period. So the sentences name the shortfall and stop there — true whether or not you have savings, and true whatever they hold.

No amount is printed on the strip, on the stems or on the names under them. Hovering a name shows that post's total, the per-post amounts are in the drawer, and the period's totals are in the gauges above.

When the period holds neither income nor spending:

> The cascade appears here as soon as this period has income and spending in it.

An income withheld for a missing rate takes the card to that same state, because every part of the shape is measured against income.

## Spending pulse {#card-spend-pulse}

What a day of this period costs you, and which days the money left on.

The figure is the period's spending divided by the days that have **already happened** — days you spent nothing included. That is why it is lower than most people expect, and lower by a different amount every month.

**It stops at your first transaction.** A period can reach back further than your data does — twelve months on an account you connected last week — and the days before you had one are not days you spent nothing on. They are days Balance knows nothing about. So the division ends at the oldest transaction the card counts, and the label says which day that was: *average per day since 28 Aug*. Once your history is longer than the period you picked, the label goes back to plain *average per day*, because then the two are the same window.

The total beside it never changes with the period's shape — those days carry nothing, so they add nothing. Only the division moved. Before 30 August 2026 it did not: the same six transactions read as $52 a day over “All” and $0 a day over twelve months, and the card told a new reader they spend nothing per day.

The strip is one bar per day, in three states worth keeping apart: a bar (you spent), a short stub (you spent nothing, and that was measured), and no mark at all (the day has not happened, it comes before your first transaction, or a payment on it cannot be converted yet). There is no tooltip on it, on purpose.

**A day Balance cannot convert is not a day without spending.** A payment in a currency with no exchange rate yet leaves its day blank. The average per day and the total then show a dash, and the peak and the busiest weekday are not named.

**The scale can be cut.** When the second-biggest day is under a third of the biggest, the strip is drawn against the second day and the peak bar carries a break mark, so one enormous day cannot flatten the rest of the month into hairlines. Every amount printed on the card is still the true peak. To a screen reader:

> the scale is broken: the peak day runs off the top and its bar carries a break mark

**Which day a payment lands on.** The day the bank booked it — the date the period is chosen on and the Expenses figure counts on. A card payment made on 31 January and booked on 2 February is drawn on 2 February, so each payment is in exactly one month's strip.

The card has its own month stepper — back, forward, and a dot that returns it to the dashboard's period — and the subtitle changes to the month name to say it has been stepped. Zen puts it back to the dashboard's period and closes the drawer, so nobody is left reading the wrong month.

Under the strip, seven bars: each weekday's average over the days your data covers, busiest one marked. They wait until every weekday has come round twice, so a young ledger, or a month not yet two weeks in, has none. The drawer buckets the period into real calendar weeks — w27, w28 and so on — rather than into chunks of seven days from the 1st, and marks a week the period only reaches part-way into.

When there is no spending in the period:

> The day pattern appears here as soon as there is spending in this period.

This card counts what the Expenses gauge counts, under the rule at the top of this page, on the day the bank booked it.

## Category trends {#card-category-trend}

Which spending categories grew, and in which months each of them was heavy: one row per category, one cell per month, dark where the month was heavy.

**It has its own year stepper and never follows the dashboard's period.** A calendar year, January to December; next year stays unavailable until you are in it. The header is read for one thing only: if it names a single month of the year you are looking at, that column is marked on the month strip.

Every category with spending that year gets a row, the biggest year total first. Five rows show, and **See all** opens the rest.

The heat is scaled **per row**, against that row's own busiest month. A dark cell in one row and a dark cell in the row beneath it are not the same amount. Cells for the month you are in carry a hatch because the month is unfinished, and months that have not happened are drawn as empty outlines rather than zeros.

**The figure at the top changes unit.** When Balance can name a fastest riser, the figure is a percentage — that category's year total against last year's. When it cannot, the figure is an amount instead: the year's spending across the categories on the card. The figure itself is not labeled; what tells the two apart is the line under it, which is either the riser's sentence or the year with a count of categories.

A riser is picked from every category that had spending last year over the same full months, and only from those that grew — so a category with no spending last year can never be the riser, however much it grew this year.

The share the card gives for its biggest category is a share of the categories on the card, not of all your spending.

This card counts what the Expenses gauge counts, under the rule at the top of this page. It also drops spending with **no category at all** — that is left out of every row and out of the year total.

When the year you are looking at has no rows, the card says which of three things happened. With nothing anywhere, or only income so far:

> A trend needs two months before it has a direction. You have none yet.

With one month behind you:

> A trend needs two months before it has a direction. You have one — one to go.

And when you have plenty of history but stepped onto an empty year, it names that year instead.

## Income vs. expenditure {#card-income-trend}

What came in and what went out, month by month, over the last twelve months. The legend calls them Revenue and Expenditure; they are the Income and Expenses figures again, one point per month.

**The window is not the dashboard's period.** It starts on the 1st of the month eleven months back and ends today, whatever the header says. The header is read for one thing only: the month it names is marked on the axis. Set the header to a quarter, a year or a range and nothing is marked.

The figure is what you kept in an average month — average income minus average expenses — and the line under it names the divisor: the whole months only, so not the month you are in, nor a month your transactions begin partway through.

A month with no transactions at all produces no point. The line breaks over it rather than sloping through, and the average divides by the months that came back rather than by twelve. One whole month that cannot be converted blanks all three averages, not only its own: an average with a hole in it is a hole. The month you are in blanks nothing, since the averages never read it.

Like the other trend cards, it counts by the rule at the top of this page, so an install with only manual accounts in it sees it empty:

> This card compares a full month. The first comparison lands on 1 September.

It is compact by default, so out of the box you get the shape and the figure without the legend or the period line. **Customize dashboard** switches it to full.

## Income sources {#card-income-sources}

Who paid you during the period on the header, ranked by how much.

A source starts as the payer's name your bank sent, or the transaction's description where there is no name, or **Unknown** where there is neither. Your browser then tidies it before the list is drawn — a payment-processor prefix is stripped, a card or reference tail is cut, the name is title-cased, and two spellings of one employer merge into one row. So the rows on screen are not always the rows the server sent.

The figure is what came in during the period. Beside it, the share of that total from your single largest payer — once that payer has paid you at least twice. One payment is an arrival, not a source: with a single payer the share is 100% by construction, so until the second payment the card shows the figure and the list and holds back the share and its signal. Below 75% the card states that share plainly; at 75% and above the wording changes to name it as a risk, and the card's signal lights:

> 83% of your income depends on one source

Six payers are listed. The rest fold into one **+ N other sources** row, which keeps its own segment on the share bar.

**Every payer comes back.** The server sends all of the period's payers, largest first — its ceiling of a thousand bounds the response, not the list — so the figure at the top of the card is the whole of what came in, and every share is measured against that whole.

It counts money in under the rule at the top of this page: a manual account does not reach it, and money you moved in from an IBAN you own is not a payer.

One payer held in a currency with no rate withholds the whole total, and every share on the card with it. There is no dash in the big slot for that: the figure and the line under it are not drawn at all, and the rows keep their names with a dash where the amount and the share would be.

When nothing came in:

> A source appears here as soon as money comes in from a counterparty more than once.

The list does not wait for that: one payment in already puts a payer on it. What waits for the second payment is the share and its signal, above.

It is compact by default — the total, the line under it and the share bar, with the named list as detail.

## On a phone

All six are on the phone dashboard, in a fixed order you cannot change: there is no **Customize dashboard** and no card menu. Nothing about the phone changes *which* transactions a figure counts — it asks the same endpoints — so every rule on this page holds there too.

Two cards are renamed: **Spending pulse** is **Spending pattern**, and **Income vs. expenditure** is **Income vs expenses**. The fourth gauge is a different figure rather than a renamed one — not the well-being score but **Savings rate**, cash flow as a percentage of income, which shows a dash whenever income is not above zero or your transactions do not reach back to the 1st of the period's last month. The **Cash flow** tile names the period, or reads *net this month* for the running one.

The gauges become four tiles carrying no comparison at all: no year-back pill, no eye for the categories you excluded, and nothing to tap — the transaction list they would filter is on its own tab. They abbreviate from $10,000 up, printing $12.3K where the gauges print $12,340.

Money flow is a list rather than a cascade: income, then up to seven spending rows, then a **Net** line, with that same net amount in the corner where a large screen names the category your income ran out in. The rows are a large screen's posts — a subcategory under its own name, spending with no category as one more — and past six the smallest fold into one **Other categories** row, drawn last, that never opens up. So income minus all the rows is the net. There is no coverage strip and no drawer.

**Spending pattern** is a calendar rather than a strip: days as squares, weeks in columns, darker where more went out, with the busiest day named under it. Only the days you spent on are drawn dark; every other square is empty, whether nothing went out that day or the day has not happened yet. The figure beside its heading is the per-day average of a large screen. There is no stepper, no weekday bars and no drawer.

The last three are shorter versions of themselves. Category trends draws the current year only, up to eight rows, with no year stepper and no fastest-riser figure. Income sources lists six payers with no concentration wording and no pooled row for the rest, though the total in the corner still counts every payer the server sent. Income vs expenses draws paired bars per month instead of two lines, and prints no average.

The period control is a sheet rather than a popover, and it offers this month, last month, the last 3 months, the year to date and the last 12 months, plus a month stepper. There is no range and no salary month, so a phone always measures in calendar months.

## If one of these figures is not what you expected

Work through it in this order.

1. **Is an account of yours missing?** Money moved to an account Balance cannot see looks like money gone. See [Moving money between your own accounts](moving-money.md).
2. **Is a manual account involved?** Nothing on one reaches the gauges or any card on this page.
3. **Are you comparing two cards that count different things?** Check the rule at the top of this page before checking the arithmetic.
4. **Is the same payment in there twice?** See [Duplicates](duplicates.md).
5. **Is a category excluded that should not be, or the other way around?** See [Categories and rules](categories-and-rules.md).

[When a figure is not what you expected](figure-not-right.md) covers the general case, and [Words this app uses](glossary.md) collects the one-line definitions for the terms on these cards.

These cards are all about money that has already moved. What you can still spend is a different question — [Safe to spend](safe-to-spend.md) — and deciding where this month's money goes before it goes is [Budgets and envelopes](budgets-and-envelopes.md).
