<!-- help
group: transactions
order: 8
summary: The table every other figure is a sum of. What a row shows, what each filter really does, what opening a row adds, and the three filters that do not do what their names say.
keywords: transactions, list, table, row, badge, filter, filters, search, quick filter, high value, preset, sort, best match, amount, paging, split, detail, drawer, panel, source, provenance, psd2, csv, export, apple pay, tag, tags, kind, internal transfers, balance correction, running balance
-->

# The transaction list

This is every payment Balance knows about, as one table you can filter. A row is one payment as your bank booked it, plus whatever Balance has worked out about it since. Nothing here is projected or estimated, which makes it the place to start when a figure elsewhere looks wrong.

## The list {#card-transactions}

Two places, one table. On the dashboard it is a card that follows the period in the header, unless you switch it to **All time**. Under **Transactions** it is a full page with the period picker the dashboard uses, in its head: it opens on **All time** — a list is an archive — and a preset or your own two dates narrows it. The period travels in the address, so a reloaded or shared link opens where it says; a link with one day in it opens on that day, written in full. On a phone the app draws its own simpler version of the same list: the same transactions and most of the same filters, grouped by day, with a load-more button instead of page arrows — and of the search grammar below only the plain words work there — a figure, a date or an IBAN among them — and none of the prefixes, because the phone sends what you type as plain words.

Every row carries a checkbox at its left edge, shown when the pointer reaches the row; the checkbox in the column head takes or releases the whole page. While anything is checked the filter row gives way to a bar in the head — the count on the left, **Clear selection** on the right — and the actions that work on the selection stand between them. **Category** files every checked row under the category you pick, at once, and teaches nothing: a handful of rows can be the exception, so their counterparties are not remembered. A whole counterparty is settled on **Questions**. **Tags** puts the tags you type on every checked row and lists the tags those rows already carry, each with a × that takes it off them — one change, one receipt. Tags are notes on a row: adding or removing them changes no category and teaches nothing. The selection belongs to the filter it was made in: change a filter and it is dropped; turn a page or sort, and it stays.

Ten rows to a page, newest first; a page counter and two arrows appear above the rows once there is a second page. Every column head sorts. Clicking **Date** or **Amount** sorts on that column — latest or largest first, then the other way around, then back to newest first. **Description** and **Category** start at A instead: on the name the row shows, and on the category as it reads in your language, with a transfer sorted as **Internal transfer** — over everything that matches your filters rather than the page on screen, and newest first among rows that read the same. **More options** holds the same choices as a list with one more entry, **Sort by best match**: while you search, rows whose amount is the figure you typed come first, then rows whose counterparty carries your words, each group newest first. Without a search it is the date order, and the list never switches to it by itself. On a phone **Sort** in the filters offers the date, the amount and best match.

The pill beside the title counts rows matching your filters, not money. Two things about that count cannot be seen on screen:

- **Internal transfers are in it.** The dashboard's figures are summed with money you moved between your own accounts left out. This list keeps it. See [Moving money between your own accounts](moving-money.md).
- **Rows you merged as duplicates are not** — not in the list, not in search, not in the export. See [Duplicates](duplicates.md).

Under the rows a line gives three figures for everything that matches your filters — not for the page on screen, so turning a page does not move them: **In**, what came in; **Out**, what went out; and **Net**, the two together. They are summed on the server, per currency and converted, and like the net line on a phone they leave transfers between your own accounts out, while the rows and the count above keep them. They are not the dashboard's **Income** and **Expenses**, which leave out more — see [What came in and what went out](money-in-and-out.md). A dash in place of a figure means a currency in the selection has no exchange rate.

Beside the search box, **Income**, **Expenses**, **Internal transfers** and **Balance corrections** each narrow the list to one kind of row, one at a time. **Income** and **Expenses** leave money moved between your own accounts out, as the three figures under the rows do, and **Internal transfers** shows only that money. **Balance corrections** is not a kind of payment: it lists every time an account's balance was stated anew — typed in on the account, or reconciled with its transactions — on the day it happened, with the balance before, the balance after and the difference. No money moved, so these rows are in no total, open nothing when clicked and have no figures under them or **CSV** export, and a search, a tag, a category, a source or an amount filter finds none of them. **Tags** lists the tags your transactions carry and how many carry each; pick one or more and the list keeps every row that carries any of them.

Filter on exactly one account and leave the order on the date, and a fifth column appears: **Running balance**, what was left on that account after each payment. The newest payment on the account reads the balance the dashboard shows for it, and every row differs from the one above it by exactly the amount of the one above. A payment your filters leave out still counts between the rows around it. Sort otherwise or choose a second account and it goes. An account you keep by hand never shows one: its balance moves with restatements and with transfers booked on other accounts, so no walk down its own payments would be true. A dash in the column means the balance itself is not known — the same dash the dashboard shows for that account. A payment in another currency than the account's stops the column: every payment before it shows a dash, as what it took off in the account's currency is not on file.

Clicking the **Income** or **Expenses** figure on the dashboard scrolls you here and narrows the list to exactly the rows that figure counts: internal transfers, categories excluded from your totals, accounts you keep by hand or have switched off, and money to or from one of your own accounts all drop out, and a banner names what you clicked. Arriving from a category or a subscription is a weaker filter than it looks — it filters on that category or that text and nothing else, so internal transfers and excluded categories stay in. Until you clear the banner, the count means something narrower, and the three figures under the rows are left out: they cannot yet be narrowed the same way.

## What a row shows

Four columns: the counterparty, its category, the date, the amount.

The name is not always what your bank sent. Balance prefers the full name written in the payment message to the bank's truncated one, reduces a card-terminal line to the shop that was paid, and uses a tidied merchant name where it recognizes one. Under it sit the account, what is left of the bank's description, and the first three of your tags.

The amount is in the transaction's own currency and is never converted here. Money in carries a plus and the income color; money out carries the minus your bank gave it. An internal transfer takes neither: it is drawn in the transfer color, because moving your own money is neither income nor spending, and the row names both accounts with an arrow between them when the matching counter-entry happens to be on the same page.

### The badges

Some badges repeat your bank's own word for the payment. Balance relabels what the bank wrote and verifies nothing behind it, so a payment described in no recognized terms carries no badge.

| Badge | What your bank called it |
|---|---|
| **Transfer** | a credit transfer — the ordinary "move money to an account" payment |
| **Periodic** | a standing order it repeats on a schedule |
| **Direct debit** | money collected from you by the payee under a mandate |
| **Acceptgiro** | a payment from a pre-printed Dutch giro slip |
| **iDEAL**, **PIN**, **ATM** | paid through iDEAL, at a card terminal, or cash from a machine |

**Transfer** is the bank's payment type, not a statement about whose accounts were involved. A transfer between two accounts of your own usually carries it as well, because that is what the bank called the payment. What marks a row as internal is the color of the amount and the pair of account names — never the badge.

The rest are Balance's own conclusions. **Subscriptions** and **Fixed costs** come from its recurring-payment detection, which reads different evidence and can disagree with **Periodic** on the same row, or from your own choice in the panel; a row that qualifies for both shows only **Subscriptions**. A paperclip with a number means files are attached; a wallet mark — **Apple Pay**, **G Pay**, **Samsung Pay** — is read out of the card descriptor.

## Where a row says it came from

The small icon under the date names the origin — **Bank sync**, **Sync (legacy)**, **PDF / statement import** or **Manual** — in its tooltip. The first two share the same globe, so hovering is the only way to tell those apart.

None of it was recorded when the row arrived. Balance works the label out afterwards from the shape of the transaction's identifier: one prefix means the import dialog wrote it, another means you typed it, an identifier starting with a digit is called a legacy sync, and anything else is called a bank sync — a row from Enable Banking or from SimpleFIN Bridge. It is a guess, and it goes wrong in two known ways.

- A genuine bank transaction whose reference begins with a digit is labeled **Sync (legacy)**. Nothing is wrong with the row.
- A CSV, CAMT.053 or MT940 file loaded through the API rather than through the import dialog is labeled **Bank sync**. Those rows do get an import prefix, but a shorter one than the label test looks for — the dialog's own import writes the longer form, and only that form is recognized.

The source filter under **More options** offers three of the four. There is no option for **Sync (legacy)**. Picking **Bank sync** narrows the list to the rows from a bank link, Enable Banking or SimpleFIN Bridge, read by the same identifier test as the label, so it makes the same two mistakes.

**PDF / statement import** and **Manual** are plain prefix matches and work normally.

## Finding things

The search box takes ordinary words, and a small grammar written down nowhere on screen:

> Search by name, amount, date or IBAN…

| You type | What you get |
|---|---|
| `albert heijn` | every word must match somewhere — the counterparty, your own name for it, the shop name Balance shows for it, the description or the bank's original one, the counterparty's IBAN or your own account's, the category, the account, your notes or your tags — not necessarily the same one. A piece of a word is enough, in any capitals: `ijn` finds Heijn and `école` finds École. A number of fewer than four digits is not looked for in an IBAN, where it would stand by chance; the last four digits of one still find it |
| `12,50` | a figure is an amount as well as text: every payment of 12.50 in or out, beside the rows whose text holds it. `-12,50` and `€ 12,50` find the same payments, `1.234,56` is read with its thousands point, and `1.250` finds both 1,250 and 1.25, because the search cannot tell which you meant. A figure never searches the transaction id |
| `45` | a figure you are still typing is the start of an amount as well, the way the list prints it: `45` finds 45.67 before you type the cents, and 450 to 459.99 and 4,500 to 4,599.99 with it; `45,` finds 45.00 to 45.99 and `45,6` 45.60 to 45.69, in or out. The list stays in date order, so those rows stand among the rows whose text holds the figure; **Sort by best match** puts only the rows of exactly that amount first, and the [command palette](what-balance-does.md#command-palette) puts all of them first |
| `25-09-2026` | a date: the rows booked that day, and `2026-09-25`, `25 sep 2026` or `25 september 2026` say the same. `25 sep` is that day in any year, `sep 2026` or `september 2026` the month, and `september` on its own that month in any year — beside other words too, as in `albert september`. Month names are read in English, Dutch and German, a short one like `sep` only next to a day or a year. Rows whose text holds what you typed are found as well |
| `NL91 ABNA 0417 1643 00` | an IBAN, with or without its spaces: the rows with that counterparty, and every row on your own account when it is yours |
| `merchant:albert` | exactly what typing `albert` on its own does; the prefix is stripped and the word is searched everywhere. It restricts nothing |
| `iban:NL91ABNA0417164300` | only transactions on that account — it matches your own account's IBAN, not the counterparty's |
| `amount>50` | amount of 50 or more — written the way you write any amount, so `amount>12,50` works too |
| `amount<-100` | amount of −100 or less: payments out of 100 or more |

Those last two compare the **signed** amount, which is the thing to hold on to. What leaves your account is stored as a negative number — the form for adding one by hand says so:

> Negative = expenditure, positive = income

So `amount>50` finds money coming in and `amount<-50` finds money going out, and the same holds for the **Min amount** and **Max amount** boxes under **More options**. A range whose minimum is above its maximum is dropped rather than quietly returning nothing:

> Min amount is greater than max amount — the amount filter is ignored until you fix the range.

The count above the list, the three figures under it, the net line on a phone and the CSV export all search the same way as the list, so they describe the rows you see — a very common word is not cut off at any number of matches. The list asks once you stop typing for a quarter of a second, not at every letter. A category Balance ships is found by its Dutch and English name in any screen language; one you made, by its own.

**More options** also holds an IBAN box — again your own account's — a counterparty box that behaves like an ordinary search word rather than a counterparty-only filter, and lists of accounts and categories. The badge on the button counts what is set, and each filter you set also appears as a chip you can remove, with **Clear all** at the end of that row. **Save current filters** keeps the set under a name, up to twelve of them, in this browser, not in your account, so presets do not follow you to another device.

The **CSV** button exports the current selection rather than the current page. Every filter reaches it, the source and two quick filters below included; the file lists the rows newest first, whatever the sort. Above fifty thousand rows it refuses rather than truncates.

### The quick filters

Three chips at the foot of **More options**; **Fixed costs** is not quite what its name suggests.

- **Subscriptions** shows what the recurring-payment detection calls a subscription, plus whatever you have marked as one yourself.
- **Fixed costs** shows eleven categories: Fixed Costs and every category that ships under it — Donations & charities, Insurance, Loans & Repayments, Other Fixed Costs, Subscriptions, Tax & Benefits and Phone & Internet — plus Rent & Mortgage and Gas, Water & Electricity under Housing, and Childcare under Children. That list cannot be configured, and it does not follow the category tree: a category you add under Fixed Costs yourself is not in it. It is also a different test from the **Fixed costs** badge on a row, which comes from the recurring detection, so the chip and the badge can disagree.
- **High value** keeps the rows of 100 or more either way — money in and money out, the rent and the mortgage included — and clears the direction. Its chip, **High value**, takes it off again; the **Min amount** and **Max amount** boxes stay as they were, so `amount<0` beside it leaves only the large payments out.

## Opening a row

Click a row — anywhere except the category cell and the two buttons that appear when you hover, which do their own jobs. A panel opens with the amount at the top and everything the bank sent underneath: the value date and the payment date where they differ from the booking date, the counterparty's IBAN, the payment method, **Balance after** as the bank reported it, and the SEPA fields **Reference (kenmerk)**, **Mandate** and **Creditor ID** where your bank writes them. None of it is computed, and a field your bank did not send is not shown at all.

What the panel adds over the row: notes and tags, attachments, a category you can change, a button that explains how the current one was chosen, and — on payments out only — marking as a subscription or a fixed cost, with contract dates and a notice period, or as **Not recurring** when Balance counts a charge that is not one — see [What is coming](forecast-and-subscriptions.md). That marking applies to the counterparty rather than to the one row, so every payment from them follows it.

Saving is not in one place, and it is worth knowing which is which. The footer's **Save** commits the notes, the tags and the contract fields. The category, the subscription, fixed-cost and **Not recurring** buttons and the attachment actions take effect the moment you use them. **Split across categories** has a **Save** of its own.

The row menu — the dots that appear when you hover — is quicker for a few jobs: every transaction from that counterparty across all time, **an overview of that counterparty** — one page with what you paid them and what they paid you over all time, how many rows over which span, where they were filed, the last twelve months as bars, and the list itself filtered on the name, the only part of it that still shows the rows of an account you hid — filtering on the row's category, starting a categorization rule, copying an IBAN or a transaction id, and the raw record as the bank sent it.

**Exclude from totals**, just above **Hide this row**, is for a booking that is real but is not income or spending — a loan paid out onto your account, say. It takes that one row out of income, expenses and cash flow, the trends and envelope spending, and leaves it in the list, in the account's balance and in your net worth. It does not ask, because nothing disappears; a bar offers **Undo** for a moment, and the menu then reads **Count in totals again**. The row carries a small *Not in totals* badge beside its description — unless its whole category is already out of the totals, which says it. The panel carries the same badge and the same button under **Actions**, which is the route on a phone, where there is no row menu. A kind of payment that keeps coming back is better served by a category with the same switch — see [Buying a house, taking a loan, paying it back](big-events.md).

Marking a row as an internal transfer asks first, and says what it will do:

> This will classify the transaction as an internal transfer between your own accounts. The category will be updated accordingly.

## Splitting one payment

A supermarket trip that was half groceries and half a birthday present can be divided across categories, under **Split across categories** in the panel:

:::figure the-parts-add-up-to-the-whole

> Not split yet. The parts must add up to {amount}.

The figure it names is the transaction's own signed amount, so for a payment out it is negative — a $48.60 payment asks the parts to add up to −$48.60. The rules are strict on purpose: every part needs a real category, no part may be zero, every part must carry the same sign as the transaction, and the parts must add up to its amount exactly, to the smallest unit of its currency. Anything else is refused rather than saved. To undo a split, remove every part and save.

**What a split changes** is which category the money is filed under. Category totals, the category charts and envelope spend all follow the parts, so a part filed into a budgeted category counts against that envelope even when the transaction's own category is something else. The list filtered to a category shows the whole row, and its footer adds only the parts in that category. Choosing another category for a split transaction, in the list or for a selection, files the whole of it there: its parts go, and the money moves with it. The category in the transaction's own panel, beside its parts, leaves them as they are.

**What a split leaves alone** is every total. The row still shows one amount, your balance does not move, and income, expenses, cash flow and net worth are unchanged — the parts add up to the number the transaction already was. A split is filing, not arithmetic.

## Entering one by hand {#manual-transaction}

Some money never reaches a bank feed: a note out of your wallet, a friend paying you back in cash. The plus is the first of the small buttons at the top of the list, and it names itself **Add transaction** when you hover it — the same button on the dashboard card and on the Transactions page. On a phone it is the round button in the bottom right corner of the Transactions tab. The key **n** opens the form on either of the two pages that draw this list, and **Add manual transaction** in the command palette opens it from any screen by going to the Transactions page first — see [Getting anywhere quickly](what-balance-does.md#command-palette). The form is headed **Manual transaction**, and clicking outside it does not close it, so a misclick beside a half-filled form throws nothing away.

### Which accounts take one

Only the accounts you keep by hand. The first field is the account picker, and it offers your manual accounts and nothing else. An account a bank syncs is not in the list and cannot be reached another way: the server refuses one outright, because a row you typed onto a synced account would be contradicted by the next sync. Every kind of manual account is offered — a manual savings account, credit card or broker account included.

With no manual account set up the picker reads **No manual accounts yet** and **Save** stays grayed. Add an account first, under **the accounts panel on the dashboard** — see [Balances](balances.md).

### What you can put in it

| Field | What it takes |
|---|---|
| **Account** | one of your manual accounts; the first one is filled in for you |
| **Date** | any day up to today, and today is what it opens on |
| **Kind** | **Expense**, **Income** or **Transfer** — three pills, and Expense is pressed when the form opens |
| **Amount** | typed without a sign for an expense or an income: the kind decides it. For a transfer the sign is yours — negative leaves this account, positive arrives on it. Blank and zero are refused |
| **Description** | free text, up to 500 characters |
| **Counterparty (optional)** | free text, up to 255 characters — this is the counterparty |
| **Category** | one of your categories, Uncategorized and the transfer category aside, or **No category**, which leaves the filing to Balance. Not offered for a transfer: that row is filed under the transfer category, the way a matched pair is |
| **Notes** and **tags** | the same two fields the row's panel has — a note of up to 2000 characters, and tags you add one at a time with Enter or a comma; a word still in the tag field when you press Save counts |

The kind decides the sign, and the hint under the amount says so; a transfer keeps the sign you typed. The amount is stored in the account's own currency, whichever that is. A row saved as a transfer carries the internal mark from the start, so it is neither income nor spending anywhere the figures are summed — the same standing a matched pair gets.

If the amount is missing or zero the form says so and saves nothing:

> Please enter a valid amount.

:::note No category means Balance files it

Leave the category on **No category** and the row is filed the moment you save it, the way a row from your bank is: by your rules, your earlier corrections, the merchant list and the other steps in [Categories and rules](categories-and-rules.md). What Balance is not sure of waits in Uncategorized and comes up on **Questions**, and a rule you write later, the next sync or **Re-sort** can still file it. A category you pick in the form is yours instead: nothing overwrites it, the same as one you set on the row afterwards.

:::

### What the row counts towards

Saving does two things: it writes the row, and it moves that account's stored balance by the amount. It is not the only thing that moves a manual balance — [Balances](balances.md) has the rest.

After that it is an ordinary transaction on a manual account, and that is the part worth reading twice, because **most of the dashboard's money figures leave manual accounts out altogether**. [What came in and what went out](money-in-and-out.md) sets out that rule, the cards that follow it and the three that do not. Two things it does not cover:

- the envelope board counts it. Spending on an account you keep by hand is still spending, so it lands in that envelope's **Spent** — see [Budgets and envelopes](budgets-and-envelopes.md)
- safe to spend counts it only when the account's kind is **Checking account**, and a manual account opens as a **Savings account** unless you chose otherwise — see [Safe to spend](safe-to-spend.md)

Saved as an expense or an income it is an ordinary payment, and one left on **No category** is read like a bank row in one more way: the transfer check that runs with every sync, import and **Re-sort** reads it too. Paired with a bank row that moved the same amount to or from this account, or naming another of your own accounts, it then counts as a move between your own accounts — see [Moving money between your own accounts](moving-money.md). The other account's balance stays as you set it: a row you typed never moves another balance by itself. A row with a category you picked is left out of that check. To say yourself that a row is a transfer, save it with the **Transfer** kind, or mark it on the row afterwards.

### Changing or removing a row you typed

A row you entered by hand is yours, all of it. Open it, and under **Typed by hand** you can change the amount, the date, the account it sits on, the counterparty and the description; **Save** writes them with whatever else you changed in the panel. The account's balance follows: a new amount moves it by the difference, moving the row to another account gives the old one the amount back and takes it from the new one. A split that no longer adds up to the new amount is refused rather than quietly kept — fix the split first.

**Delete transaction**, under the same fields, removes the row and gives the amount back to the account's balance. It asks first, naming the amount and the account; the receipts and the split go with the row, and there is no way back.

Neither applies to a row that came from a bank or a statement. Those keep the bank's amount, date, account, counterparty and description; what you can change there is everything the panel adds — the category, the notes, the tags, the attachments and the split — and a bank row you want gone is hidden, not deleted.

### Hiding a bank row, and naming its counterparty {#hide-a-row}

**Hide this row**, last in the row menu, takes a bank row out of the list and out of every figure the way merging a duplicate does: nothing is deleted, the row keeps its history, and a synced row stays hidden through the next sync rather than coming back as new. It asks first, then offers **Undo** for a moment; after that the row waits under **Possible duplicate transactions → Hidden**, marked *hidden by you*, with the same **Put back** as a merged duplicate — see [Duplicates](duplicates.md).

The bank's text for a counterparty is often not a name — a shop code, a city, a payment reference. Open the row and, above the notes, **Your name for this counterparty** takes the name you would use. It travels with the panel's **Save**, stands as the row's name in the list with the bank's text as a small label beside it, and heads the counterparty's own page. It is a label and nothing more: rules, the memory and the model keep matching on the text the bank sent, so a rule that worked keeps working.

## When it shows nothing

With filters on, nothing matching them:

> No transactions match the active filters. Try adjusting or clearing your filters.

With no filters at all, though the card's period still applies:

> No transactions match the current filters. Adjust the period or filters, or sync again to fetch new transactions.

## On a phone

A row on the phone carries three things: the counterparty, its category and the amount. The date has become the heading above the group rather than a column, and the account, what is left of the bank's description, your tags, the badges and the source icon are not on the row at all. Opening it opens the same panel as on a larger screen, with all of them inside.

One line the table does not have sits above the list, under the filter chips: how many rows are loaded, and the net. The net is worked out on the server over everything that matches your filters — not over the rows on screen, so it does not move when you load more — and it leaves transfers between your own accounts out. The count beside the title is every matching row; under **All** that includes the transfers the net leaves out. The list arrives fifty rows at a time; **Load more** fetches the next fifty and keeps what is there, until the button disappears because there is nothing further. A dash instead of the net means a currency in the selection has no exchange rate.

Filtering is three chips — **All**, **Income**, **Expenses** — and a sheet holding sort, the two quick filters, an amount range, your accounts and your categories. **Income** and **Expenses** mean what they mean on a larger screen: money in or out that is not a move between your own accounts, so under either chip the rows, the count, the net and the export leave transfers out, and **All** keeps them. There is no source filter, no IBAN or counterparty box, no saved presets and no **High value**. Sort is by date or by amount and does not reverse: newest first, or largest first. Largest is measured on the **signed** amount, so sorting by amount brings the biggest money coming in to the top and leaves the biggest payments out at the far end of the list.

**Export**, in the row of more actions, sends the filters the list is using, the two quick filters and the chip included.

With nothing matching, the phone says one line, and the same one whether filters are on or off:

> No transactions found

Neither the sentence saying what to try next nor the **Clear all** button is on it.

## What is covered elsewhere

Three jobs live on this table and have their own pages: changing a category, writing a rule and the backlog that **Questions** settles are [Categories and rules](categories-and-rules.md); the duplicates button, which appears once Balance has found a suspect pair, or while any transaction is hidden (it then opens on **Hidden**), is [Duplicates](duplicates.md); the import button and its pre-flight review are [Importing a statement](importing.md).

If a figure elsewhere does not match what you count here, [When a figure is not what you expected](figure-not-right.md) works through the reasons in the order they occur.
