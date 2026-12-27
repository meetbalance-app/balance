<!-- help
group: transactions
order: 35
summary: The report builder — reports of your own made of blocks, the archive that keeps them, and the ways a report leaves Balance as a PDF, an Excel file or an e-mail. Insights stands where the Reports screen stood.
keywords: reports, report builder, builder, blocks, archive, templates, export, excel, xlsx, pdf, e-mail, schedule, recurring delivery, age of money, insights, phone
-->

# Reports

Reports of your own are made in the report builder: blocks on paper — figures, tables and charts over a period you choose — kept in an archive, and sent out as a PDF, an Excel file or an e-mail.

The Reports screen and its four tabs made way for Insights on 25 September 2026: one page that reads a month against what is normal for you. Insights has a page of its own, [Insights](insights.md); this page covers what stayed, which is the builder and everything that comes out of it.

On a large screen the three-bar icon in the header opens Insights, and the builder is one step on from there, at its own address, `/insights/builder`. Where the Reports tabs used to stand above it, a link leads back to Insights. On a phone there is no way in since 13 September 2026 — the phone draws Dashboard, Transactions and Settings — and what a pasted link still opens there is described at the end.

## Age of money {#age-of-money}

<!-- src: backend/app/services/age_of_money.py sym: age_of_money_series -->

How long ago the money you are spending today arrived. Not a balance and not a total — a measure of how far ahead of yourself you are living.

Every payment out is paid with money that arrived at some point. Balance matches each payment out against the money that funded it, **oldest money first**, and counts the days in between. The figure is the average over your **last ten payments**, which is a few days of an ordinary household's spending — so it moves when the habit moves, not when one large bill lands.

| It says | What that means |
|---|---|
| **3 days** | you are spending this week's pay as it arrives |
| **30 days** | you are a month ahead: today's spending is funded by money earned last month |
| **90 days** | you are three months ahead, which is a buffer most people would call comfortable |

Higher is calmer. There is no target, and Balance does not set one for you.

:::figure oldest-money-is-spent-first

### Why it is a line and never a number on a card

Because it is a trend, and a trend standing among standings gets read as a standing. Put it beside your balance and your safe-to-spend and a reader checks it daily, then takes fright at movement that means nothing — a single large purchase moves an average of ten. So it is a **block you add in the report builder**, drawn as a line over twelve months, with the current value picked out. A year is where a season shows up.

### When it says nothing at all

Under ten payments out, the line is **blank rather than zero**: a zero would claim you spend money the day it arrives, which is about your household, not the data. That is why it is missing on a fresh install.

It is also blank **from the month of a transaction with no exchange rate** onward: nobody can convert what it moved, so no later age is known. Add the rate and the line returns.

### The walk starts before the period

The age of money spent in September depends on when it arrived, maybe years earlier. So the calculation begins at the **first transaction this installation holds**, and only what is *drawn* is limited to your period. Counting from the period's start would show every household living hand to mouth, simply because it could not watch the money arrive.

That is also why importing your older statements changes this figure and no other: you are not adding spending, you are giving that money a birthday.

## The Builder {#builder}

The builder makes reports of your own out of blocks and keeps them. It opens on the sheet; its archive, which **Archive** at the foot of Insights opens directly, reads:

> Everything you built, and the templates Balance ships.

Your own reports stand at the top, and under them the templates that ship with Balance. A template puts the blocks on the page for you, and every one of them can be changed, moved or removed; you can also start with an empty sheet. Two of the shipped templates wait for data Balance does not hold yet, and the shelf says which.

The bar above the sheet does the rest:

- **Save as new report** puts it in the archive, where it keeps its own versions. **Save as template** keeps the composition — the blocks, their settings and the paper — and not the period or the figures.
- **PDF** saves what you see on the canvas as a file, with a cover from three pages on.
- **Download Excel** writes one sheet per block with its figures, and a first sheet with the title, the period, the source and the moment of the last update. Charts arrive as their numbers.
- **Send as PDF** mails the report once, as an attachment.
- **Recurring delivery**, in the **More** menu, sends a saved report again and again: monthly, quarterly or yearly, on the 1st, the 5th or the last day, in the morning, to the addresses you give it. The window follows the send — in September, August goes along — and Balance waits up to three days for new transactions before it sends anyway. Set up or switched back on after its day, the window it missed goes out the next morning, and the dialog says so. A report that is not saved yet cannot be scheduled; the dialog says so and offers to save it.

**What a report cannot measure, it says.** A figure in a currency without an exchange rate is a dash, and so is every total that touches it: on a profit and loss statement with one such category, the category stands apart without a figure and Total income, Total expenses and the net result are dashes too. The money flow cannot draw a category it could not convert, and names it under its title. The PDF names a currency without a rate, and one whose rate is out of date, in its footer; the Excel file names both on its first sheet. The net-worth line says which parts were not known yet on a month Balance calculated from bookings and valuations, and the statement of net worth keeps a crypto wallet that never synced at 0 with the same warning the dashboard gives.

Mail of either kind needs an outgoing mail server, and that is `SMTP_HOST` in `backend/.env`, not a screen. Every PDF Balance makes — saved, mailed once or sent on a schedule — is kept on this machine for a year and then deleted with its file; `REPORT_ARCHIVE_RETENTION_DAYS` sets the year, and 0 keeps them.

## On a phone {#on-a-phone}

Below 768 pixels wide the phone has no Reports tab (the owner's decision of 13 September 2026): its bottom row is Dashboard, Transactions and Settings. Reports are a large-screen matter — Insights and the builder — and the direction after launch is the builder's blocks on the phone, read-only.

A pasted link or a bookmark to `/insights`, to the builder, or to an old `/reports` address still resolves on a phone and opens a reduced screen: the four subjects as icons, a range pill in the corner and a card of totals. Its cash flow icon counts and averages whole months of the year only — ended, and covered by your data from the 1st — so in January, or on a young ledger, its three tiles read a dash. It lights no tab and offers no download. Build and export reports on a larger screen.

## Getting a report out {#exports}

**Files come from the Builder, on a large screen.** Insights offers no download of its own, and neither did the four tabs before it; the two phone buttons that once printed the calendar year as a PDF and an Excel file were removed on 5 September 2026 with the annual report they belonged to. What the Builder produces — a PDF of the sheets it draws, an Excel workbook of the same rows, and a send by e-mail, once or on a schedule — is described under **The Builder**, above. If what you want is the rows rather than a summary, the transaction list exports CSV — see [The transaction list](the-transaction-list.md).

## If a figure here is not what you expected

[When a figure is not what you expected](figure-not-right.md) covers the general case. The figures themselves are defined once, elsewhere: [What came in and what went out](money-in-and-out.md) for income, expenses and where they went, and [What you are worth](what-you-are-worth.md) for net worth.
