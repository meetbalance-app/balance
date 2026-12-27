<!-- help
group: accounts
order: 10
summary: Where each balance comes from, why one you typed yourself is different, and the handful of reasons a figure moves after the fact.
keywords: balance, today, current balance, adjust, manual account, changed, retroactive, recalculated, sync
-->

# Balances

Every account in Balance has a balance, but they do not all come from the same place, and that is the difference worth knowing. One is reported to you. One is stated by you. They behave differently, and almost every "why is this number different from my bank app" moment comes down to which of the two you are looking at.

## Where the number comes from

**A linked bank account reports its own balance.** Balance stores whatever the bank sent with the last sync and does not compute it. If it disagrees with your banking app, the sync is behind — not the arithmetic.

**When the bank sends more than one balance**, Balance takes the current booked balance whenever the bank sends one: the money on the account, not what you may still spend. The available balance a bank often sends beside it can include your overdraft limit, and on a credit card it is usually the credit you have left rather than what you owe. So a banking app that shows the available balance can differ from Balance by that limit, with neither of them wrong.

**When the bank sends the transactions but not the balance**, Balance keeps the last balance the bank did send and tells you how old it is. The line under the figure reads *balance of* and the date of that figure, with the bank's error code under it; on the day of that sync, hold the pointer on the line and it says why: *The bank gave no balance today.* After a restart the error code is gone but the date is not: a balance older than the last sync keeps saying *balance of* until the bank sends a new one.

**The line under a linked account's balance** draws that balance day by day over the period the screen behind the accounts panel is showing: the period in the dashboard's title, or the one picked on **Transactions** — where **All time** reaches back as far as the line goes — or, under the report builder, this year so far. It has no period of its own, and on a screen without a period picker it shows this month so far. Under it stand the period's name and the lowest and highest balance, both taken from the days the line draws. The line starts on the first day Balance recorded that balance, reaches back two years at most, and breaks over a day with no record rather than drawing a slope nobody measured. On a broker's cash account the same period decides which of the values you entered are drawn as points.

**A manual account holds the balance you typed.** Beside the amount there is a date, filled in with today, and the form says:

> The date this balance is true for. Bank and import movements after this date count from here; what you record by hand always counts.

The number is a *measurement you made*, and the date says when you made it. Balance takes it as true for that day and moves it from there — up when money arrives, down when money leaves — for transactions dated on or after it, reported by the bank or imported from a statement. A transfer in another currency is converted first, at the rate Balance holds then; with no rate yet, it waits, unmarked, and moves the balance once the rate arrives. A currency the ECB never publishes gets none, on either side: that transfer is marked, and the balance stays as stated. Such an account says so under its balance: *No rate for AED: a transfer in another currency does not move this balance.* A dollar account fed from dirhams reads *a transfer in AED* instead. A transaction you record by hand is different: it is your own fact, not a report, so it always counts, whatever its date. And the reconcile action (setting the balance to the sum of the transactions) is for linked accounts only — on a manual account the balance *is* your statement.

Leave the date alone if you are reading the figure off your bank right now. Change it when you are not: a statement dated the twentieth that reaches you on the twenty-third is true for the twentieth, and setting it says so. Anything booked on the twenty-first and twenty-second was not on that statement, so it still has to count.

Transactions dated *before* that day do not move it. They were already inside the number you typed. This matters most for transfers: add a savings account you have had for years to Balance today with its real balance, and three years of transfers to it are not added on top.

## Changing a balance you typed

Open the account and use **Adjust balance manually**. Do it whenever the real balance and the shown one have drifted apart — a bank you cannot link, interest posted, a correction. Retyping the balance is a new measurement, not a repair: it says "this is true now", and Balance carries on from there.

Restating the balance also moves the day Balance counts from, so a transfer that was already inside the figure you just typed is not added twice. Typing the same number back counts too: confirming that a balance is still right is a measurement, and Balance treats it as one.

The date sits beside the amount here too, on both screens where you can restate a balance, and it starts at today each time you open the field.

:::note What it counts from

The day you last stated the balance — not the day you added the account, and not the day of the sync. That day is yours to set, so a statement a few days old does not have to be recorded as if it were today.

:::

## Why a balance changes when you did nothing

These are the reasons a figure moves on its own. All of them are the app finishing something it could not finish earlier.

| What happened | What moves |
|---|---|
| A sync arrived | new transactions, and the bank's own balance |
| You added an account you own, and money had been going to it | those payments stop counting as spending — see [Moving money between your own accounts](moving-money.md) |
| You marked an account as your own, or stopped | the same, in whichever direction |
| A transfer found its other half | one line becomes a pair and leaves your spending |
| You merged two rows as duplicates | the hidden one stops counting |
| You said a transfer to or from an account you keep by hand was not one | the amount it moved on that account is taken back, unless the balance you last typed there is dated after the transfer |
| You changed a category to or from one that is excluded | income, expenses and cash flow move; net worth does not |

Only the first of those needs the internet. The rest are the app recomputing over history you already have, which is why they can happen minutes after you changed something small.

If none of those explains what you are looking at, [When a figure is not what you expected](figure-not-right.md) works through the rest.

## The button that makes it happen now

Most of the above only takes effect the next time the engine runs. You can run it on demand: **Settings → Filing → Re-sort**.

> Files everything again: what you decided, the model, transfers between your own accounts, then every transaction.

Press it after you add an account by hand, mark one as your own, write a rule, or import a statement. Pressing it twice changes nothing.

## Balances in another currency {#card-currency}

One card on the dashboard reads across all of these balances at once. **Currency exposure** answers a single question: how much of what you hold is not in the base currency, and therefore how much of it moves when a rate moves.

:::figure the-same-balance-two-values

The card is drawn only when there is something to draw it for. At least one active account has to be in a currency other than the base currency; hold nothing else and the card is not there — no zero, no empty state. In the app that absence is explained in one place, the **Customize dashboard** list, where the card keeps its row, grayed, with one line beside its name:

> appears as soon as you have an account in a foreign currency

**It counts accounts, and nothing else.** Every active one in a foreign currency, whatever kind: a checking account, a savings pot, a card. The headline adds up the foreign ones in the base currency as they stand now, not over the period the dashboard header names. Further down, the card sets that total against the total of *all* your accounts, those in the base currency included — the share, the amount it is a share of, and one bar. What you owe on a card subtracts from that ground, so the ground is a net figure; and when your accounts together come to zero or less, the share and its bar are not drawn.

**Investments, crypto wallets and the possessions and debts you typed in are outside it.** A fund priced in another currency, a bitcoin wallet, a house valued abroad — each counts in [what you are worth](what-you-are-worth.md), and none of them is an account. A foreign fund held in a base-currency broker account is not exposure here.

**Where the rates come from.** Hover or focus the dotted words **exchange rates** in the line under the amount:

> Rates from the ECB, once a day at 16:00.

When one of the currencies on the card is bitcoin or ether, that note is replaced by one naming both sources:

> Currency rates from the ECB (daily at 16:00), crypto rates from CoinGecko.

The European Central Bank publishes once a working day, in the afternoon; Balance fetches at six the next morning, so the rate in use is the one published the day before. Each row prints its rate as units per euro, the way the ECB quotes it — 1.0870 means 1.0870 units to the euro, not the reverse. The date on the card is when that rate last **changed**, not when Balance last looked: on a day the ECB does not publish there is nothing new to store, so the stored rate ages.

**After a day, the card says so.** The amount goes pale and a warning joins the line under it:

> rate from 26 Jul — may be out of date

Read that as "at least one of the rates behind this card is a day old or more", not as a statement about the date it names. The age is measured on the **oldest** rate behind the card, while the date printed is the **newest**. With one foreign currency they are the same rate and the line is exact. With two that were last updated on different days, the warning names the fresher date while the older rate is the reason it appeared. The **rate** date in the card's subtitle is that same newest one.

:::note Two clocks, not one

The card draws its line at a day. Elsewhere Balance waits until two publications have gone by without reaching it, and a weekend or a day the ECB is closed publishes nothing, so it does not count: a figure that folded such a rate, in a currency you hold, says so in its panel, in the warning color. A report says it once: its PDF in the footer, its Excel file on the first sheet. Two thresholds for two jobs — the card carries the stricter one.

:::

**A currency with no rate at all is not valued one-for-one.** The row stays, because saying which currencies you hold is the point of the card, and you still see the holding in its own currency. Its base-currency column becomes a dash, and so does the headline:

> No exchange rate available

One unconvertible currency blanks the whole answer rather than its own line, and the share goes with it — a total you cannot finish adding is not a number. The rate beside that row still reads 1.0000: that is what stands in the column when no rate was found, not a conversion that happened.

The same dash with no warning beside it means something else — an account whose balance was never established, which is usually a card ([Credit cards](credit-cards.md) works through that one). Then the row with the empty base-currency column is the one to look at; and if no row has one, the account that cannot be stated is in the base currency, which this card does not list.

To fetch rates by hand, **Settings → System → Exchange rates** says how many are loaded and offers **Refresh rates**. You should rarely need it: while you hold foreign currency, the daily refresh runs on its own.

## Exchange rates {#setting-fx}

The section above says where a rate comes from and how to read one. **Settings → System → Exchange rates** is the setting that decides whether it arrives at all.

**The daily fetch is not a switch you flip.** It runs when the install holds something that is not in the base currency, and stays idle when it does not. Holding is counted widely — a transaction, an account, an investment, a house or a loan, even an account you switched off — and the test runs again every morning, so a new account in another currency is picked up the next day, with no restart. A crypto wallet counts too, unless your base is the rate table's own currency. With only the base currency the fetch does nothing, and nothing is missing: the base is worth one by definition.

One setting overrides that gate. `FX_AUTO_REFRESH` makes the daily fetch run whatever the install holds; it is off by default, and there is no control for it anywhere in the app.

Bitcoin and ether are not in the ECB feed and do not wait for the morning. Those two are fetched from CoinGecko every four hours, on every install, whether or not you hold any — which is why they are in the loaded-currency count on an install that has never held either.

**Refresh rates** ignores all of that and fetches the whole ECB list on the spot. It is worth one press before you add an account in a currency you have never held: the manual-account form can only offer what the rate table already holds.

**A fetch that fails writes nothing.** No network, or a feed Balance cannot read, and every stored rate stays exactly as it was while the count beside the button does not move. Nothing is estimated and nothing is discarded — the rate in use ages instead, which is the case the warning on the currency card is there for.

The count includes the base currency, which needs no rate, so it never reads zero: a table with nothing in it still counts one.

**A currency with no rate is not valued one for one.** It is left unconverted, and every total that touches it is withheld — set out in full above. That is why this setting is worth a look: the rates decide which of your figures can be answered at all.

## Balance check {#balance-check}

**Balance check** is where you hold the balance on record for a linked account against that account's own transactions. Open an account in the accounts panel — the card opens on a click — and the button sits at the foot of it.

| Row | What it is |
|---|---|
| **Stored balance** | the balance on record for the account, whoever stated it |
| **Derived from transactions** | the account's first recorded balance plus every transaction booked since, or every transaction from zero before one is recorded. Duplicates left out |
| **Difference** | the first minus the second |

Less than a cent apart, and the panel says the balance is correct. Further apart than that, it says:

> Difference indicates missing transactions. The balance is the source of truth.

**It only reads.** The panel carries no action — three figures and one sentence — so no balance is ever corrected from here. A manual account has no Balance check; the same place on its card opens **Changes in balances**, which lists every time that balance was restated by hand, not everything that has moved it.

### Where the sum starts

Balance only fetched a window of history, so a linked account's sum starts from the balance recorded for its first day and adds what was booked after it. With nothing missing the difference is zero. [How far back the first sync goes](banks-and-consent.md) covers the window.

The check sees only rows that went missing after the first sync: one the bank had already counted then but never sent sits inside that first balance.

Rows you merged as [duplicates](duplicates.md) are left out of the derived figure on purpose. All three figures are in the account's own currency. A transaction in another currency than the account's is converted into the account's before it is added, at the rates Balance holds now. When one is in a currency Balance has no rate for, the panel prints no sum and says:

> This check can't run yet: a currency on this account has no exchange rate.

### When the stored balance is a placeholder

:::warn A stored zero can mean "nobody ever said"

An account's balance cannot be blank in the database. When a bank links an account and reports no balance at all, Balance has to write something, so it writes zero and marks the account as never measured.

:::

That mark is respected everywhere a figure is added up. Your net worth, Safe to spend and the total across your accounts are withheld rather than computed with a zero standing in, and the account's own card shows a dash where its balance would be. **This panel is the exception.** It prints the placeholder as a stored balance of zero, so the difference comes out the size of the entire derived sum, and an account nobody ever measured looks like one that has lost every transaction it had.

The card's headline is what tells the two apart: a dash there means nobody measured the balance, a number there means somebody did. [Credit cards](credit-cards.md) works through the other reason a balance is withheld, which is a card whose sign was never established.

Nothing on this screen mends it. The account counts again the moment something measures the balance — the next sync in which the bank does report one, or a sync where the bank sends no account balance but does send a running balance alongside the transactions, which Balance takes instead and records as derived from them.

## Accounts you keep by hand

Every account that does not arrive through a bank link is added and kept on the **accounts panel** — the same panel your linked accounts are on. A savings account at a bank you cannot link, cash in a tin, a credit card, the money standing ready at your broker: all of it lives there, on a card of its own.

Settings used to hold a second list of the same accounts, with different powers: it could set a savings goal and the account kind, and it could not set the alert threshold or mark an account as not your own. It is gone. Everything is on the card now, which is the one place that also shows the balance the settings are about.

### The form

**Add account** opens seven fields. A statement import makes an account with a name and a kind instead: it takes the statement's number, or has you type one when the file has none, and the account starts with no balance — a dash — until you state one on its card.

**Account kind** comes first, because it decides what the balance does everywhere else. The chosen row prints the consequence, in the app's own words:

| Kind | What the form says it does |
|---|---|
| **Savings account** | not spendable, and transfers into it are not an expense |
| **Checking account** | spendable — Safe to spend counts it |
| **Credit card** | settled from another account, which you choose on the card |
| **Broker account** | only the money standing ready at your broker; your investments stay under Assets & liabilities |
| **Loan or mortgage** | money owed: it lowers your net worth and is never counted as spendable |

A loan or mortgage account you keep by hand takes its balance as a negative amount — a loan of $15,000 is typed `-15000` — and the form refuses a positive one, because Balance adds balances as they stand. A transaction you type, change or move that would take it above zero is not saved. Hiding, deleting or putting back a transaction that would do the same is refused, and Balance says why — that goes for a payment on a linked account that moved the loan, too. A repayment from a linked account that would take it above zero leaves the balance where it stood — restate it yourself when the loan is paid off.

It opens on **Savings account**, and the choice is not final: the same picker sits in the account's own settings drawer, for accounts you keep by hand and accounts your bank syncs alike. A loan or mortgage account your bank syncs is typed **Loan or mortgage** by itself, from the code the bank sends; a synced loan whose balance arrives positive is withheld from the totals until you set it, the way an unsettled card is, rather than counted as money you have. Retype deliberately rather than often: the kind decides everything the table above says.

**IBAN** is required, and it is what lets Balance recognize money moving between your own accounts. It does not have to be a real IBAN: eight characters of anything unique will pass, which is how account numbers, cash and cards get in. From the fifteenth character the check digits are tested as you type, and the bank is named when Balance recognizes it — a failed check is a warning beside the field, not a refusal. **Add** stays grayed until the field holds eight characters. An IBAN that already belongs to another account is refused.

**Name** may be left empty. The account is then called after its kind, and the placeholder shows which name that would be.

**Current balance** starts at zero. It is a measurement rather than a starting stake — what that means is at the top of this page. **Balance date** beside it starts at today; a credit card has no date.

**Currency** defaults to the currency of the installation's country, which is usually the base currency. The list is the rate table itself, with bitcoin and ether left out, because a currency Balance cannot convert would put a dash on your totals instead of a number. While the rates are still on their way it falls back to three common currencies; once they arrive it is exactly what the table holds, which on an install that has never fetched a rate is the base currency alone.

**This is an account of my own** is on:

> Transfers to this account do not count as spending.

Switch it off and they do, which is the right answer for an account that is not yours.

### The rows underneath

Each account is a card you edit in place. Press its name, or the balance of an account you keep by hand, and it becomes a field: Enter or the checkmark beside it saves, Escape leaves it as it was, and there is no undo.

A savings account carries its goal as well, in the account's own settings drawer under the kind: **Set a goal** opens a small editor empty, and once there is a goal, the bar with what the account holds against the target opens it filled — the target amount, the target date and **Save**, the same editor the goal's row on the Savings goals card opens. It refuses an empty amount: a goal is taken away with **Remove goal**, which offers **Undo** for a few seconds, and the date can go back to *No date*. What the bar measures, and what the date buys, is under [Budgets and envelopes](budgets-and-envelopes.md#card-goals).

The trash icon asks first, and its button says how many transactions go with the account. Deleting removes the account and every transaction on it, and nothing brings those back.

### Accounts your bank does sync

A linked account gets the same kinds, in the same picker, on its own card, and one more at the end: **Payment service, like PayPal**, for an account that holds no money and pays each purchase from your bank — [Moving money](moving-money.md#payment-service) says what it changes. Setting one to savings counts it in your savings total and leaves it out of spendable balance.

What you pick wins for good: a later sync only ever fills in a kind that is still empty, so it cannot overwrite you. Under the picker you may see **derived from the account name**, which means Balance guessed the kind from words in the name and the guess is worth checking. **set by you** means you chose it. No line at all means either that the bank stated the kind or that the account was typed before Balance began recording where a kind came from — so no line is not proof the bank said it.

Retyping an account to a credit card asks straight away which payment settles it, unless that card already has one recorded. [Credit cards](credit-cards.md) explains why that question matters more than it looks.

## On a phone

There is no accounts panel on a phone. Nothing opens an account card, so **Adjust balance manually**, **Balance check** and **Changes in balances** have no phone equivalent — and a linked account's balance is never shown on its own there. It reaches the screen only folded into a total, such as the dashboard's **Savings** figure.

Settings on a phone is a tree of its own, so the paths above are the larger-screen ones. Manual accounts is a top-level entry, **Settings → Manual accounts**, and it is for reading: one card per account with its balance, its goal and a progress bar, and a trash icon that asks first, in the same dialog as the larger screen: how many transactions go with the account, and that this cannot be undone. Nothing is deleted until you confirm there. Adding an account, renaming one, setting a goal or a target date, restating a balance, and retyping the kind of an account your bank syncs are all on a larger screen.

**Settings → Sync & matching** on a phone is one line of description and a card pointing elsewhere; **Re-sort** lives under **Settings → Filing**, on both:

> Full management is available on a larger screen.

**Settings → System** on a phone carries no **Exchange rates** block either, so the count of loaded rates and **Refresh rates** are a larger-screen job as well. The daily fetch is the machine's work and runs either way.

**Currency exposure** is on the phone dashboard, and it is the list without the answer. Every currency you hold is a row — the base currency included, which the card above leaves out — with its total in the base currency and a bar for its share of everything you hold. What is missing is the headline the card exists for: how much of what you hold is not in the base currency, the share that is of your total, each holding in its own currency, the rate it was converted at, the date of that rate, and the out-of-date warning. Adding the foreign rows up is left to you, and how fresh a rate is can only be read on a larger screen. The list also starts one currency later — it wants two currencies rather than one foreign one, so an install holding a single currency, whichever it is, does not draw it at all.

## A balance is not the same as what you can spend

Four figures in Balance add up different parts of the same accounts, and only one of them is "the money in my accounts". If a figure surprises you, check which question it is answering before you check the arithmetic:

- **Your accounts** — what is in the accounts you hold.
- **Safe to spend** — what is left of that once the month's known obligations are set aside.
- **Net worth** — everything you own minus everything you owe, including a house and a mortgage.
- **Spending this month** — only money that left your household, which is why a transfer to your own savings is not in it.
