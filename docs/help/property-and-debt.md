<!-- help
group: accounts
order: 40
summary: How to enter a house, a car, a mortgage or a loan — and the one thing you have to keep doing afterwards.
keywords: house, property, mortgage, loan, car, vehicle, debt, liability, net worth, valuation, WOZ
-->

# A house, a car, a mortgage, a loan

Things you own that no bank reports, and debts that no bank reports either, are entered by hand. They are what turns a picture of your accounts into a picture of your net worth.

:::key The short version

- A house is **Property**, a car is **Vehicle**, a mortgage is **Mortgage**, a personal loan is **Loan**. Assets are added to your net worth, debts are subtracted.
- Always type the value as a **positive** number. Whether it counts up or down follows from the kind, not from a minus sign.
- **Nothing updates these for you, and nothing reminds you.** A mortgage entered once and never touched again is a wrong number in your net worth, every day, silently.

:::

## Entering one {#setting-assets}

Under **Settings → Assets & liabilities**, everything you own and owe stands in one list: the house, the car, your investments and the mortgage. **Add** asks for a name, the kind and today's value.

The kinds are fixed. Assets: property, vehicle, valuable, cash, receivable, other. Investments: stock, ETF, fund, pension, other investment — each a holding, with fields of its own described in [Brokers and investments](brokers-and-investments.md). Debts: mortgage, loan, credit, other. The kind is what decides the sign, so a mortgage of $240,000 is typed as `240000`, not as a negative number — Balance subtracts it because it is a mortgage.

Above the list stand one figure and one bar for all of it. The figure is what your net worth counts for these entries: everything you own here, investments included, minus everything you owe, each converted from its own currency into your base currency first. In the bar your debts stand together at the right end, in clay, as **Debts**; in the list they come last, the largest first. Every entry keeps its own value and currency in its row, written out in full. When a currency has no exchange rate, that entry stays in the list at its own value and comes last on its side, after the owned entries Balance could price or after the priced debts; the figure and the bar are left out rather than shown without it, and a line under the list names the currency. The figure, the bar and the counts wait until your assets and your investments have both been read; a read that fails with nothing earlier to show says so under the list, with **Try again**.

Every entry keeps a history. The value you type when you create it becomes the first dated observation, and every later update adds another, or replaces that day's. You can look back at how a value moved over time.

**Saving a debt asks one question.** A loan often arrives as money on your account, and that money is not income. So when you save a debt, Balance looks for a booking that came in within a week of that day and within 1% of the amount you typed, and shows it in a card that says the debt was saved: date, counterparty, amount and account, with **Yes, this one** and **No**. With two or more it shows each with its own **Yes, this one**, and **Neither** under them — it never picks one for you. **Yes** keeps that booking out of income, expenses and cash flow; the booking itself stays, and so does your balance, and **Undo** sits beside the answer. **No** closes the step, and it does not come back. When nothing matches, there is no step at all.

:::warn A debt you never update is a wrong number, not a missing one

**This is the failure to watch for, because it does not look like a failure.**

Balance never changes these values, and no mortgage payment leaving your account touches the mortgage entry. All it does is mark a value that has stood too long, on **Assets & liabilities** and nowhere else: after a year for a house, a valuable or another asset, half a year for a vehicle or an investment, a month for cash, money owed to you and every debt. The row of a house, a car or a debt carries no mark; a holding's row on the same list does, after six months — see [Brokers and investments](brokers-and-investments.md). A block under the list counts everything on it that is behind, holdings included, and names at most three, the oldest first, each with its age. Open an entry and its **Value history**, and the history says **Behind** with its months, in years from two years on. No message reaches you, and your net worth carries no mark.

So a mortgage you entered at $240,000 three years ago still says $240,000 today. You have paid it down, but your net worth does not know, and it will not tell you it does not know. It simply shows a number that is too low, month after month, and it looks exactly as confident as a correct one.

The same is true in the other direction for a house: a value from four years ago quietly holds your net worth down, or up, depending on the market.

**Set yourself a rhythm and keep it.** Once a year is enough for most people, and there is a natural moment for it: your mortgage statement and the yearly property valuation both arrive in the first months of the year. Update both when they do.

:::

## Updating a value

:::figure a-value-that-stood-still

Open the entry and record a new value. You can date it in the past if you are catching up — a valuation you enter for last March is stored on that date and takes its place in the history.

**A wrong entry is corrected, not wiped.** Each row of the history carries a pencil and a cross: the pencil turns the row into its own date and value fields, the cross removes that one observation and leaves the rest. Whichever observation is newest afterwards is the entry's current value, so correcting last year's figure changes nothing above the list and correcting the latest one does. A row cannot be moved onto a date another row already holds — one value per day — and the row says so rather than saving. Where a value did not come from your own hands, a small label under the date says where it came from.

One thing to know: **a backdated value counts in your past net worth only for an entry Balance did not have yet.** Enter a house today with a value from March and your net worth counts it from March on: every daily reading since then gains it, and before your first reading the figure is calculated from it. A value you backdate on an entry Balance already had does not rewrite the readings it took while the entry was there — those are frozen daily observations. Correcting March's value of a mortgage you entered last year improves the history of that entry, not the reading Balance took in March. To take something you sold out of the past, record a value of 0 on the day you sold it. An entry has no off switch, and deleting it has no date and takes its value history with it.

## What happens when you pay off a loan

A mortgage or loan payment leaving your account is an ordinary expense, and the debt does not move.

That is worth stating plainly, because the arithmetic is the wrong way around if you forget: the money has left your account, so your accounts went down, but the debt is still recorded at its old size. **Your net worth drops by the full payment, as though the money vanished.** Only when you lower the debt yourself does the picture correct itself.

See [Buying a house, taking a loan, paying it back](big-events.md) for how to book the payments themselves.

## Where a house goes

A house is an **asset of the kind Property**, and that is the one place for it. The investment kinds on the same list offer no real estate.

It is about where the entry lands, not the arithmetic: an asset sits on the balance statement next to the mortgage that belongs to it, which is how you actually read a house — the thing and the debt on it, together. An investment sits among your funds, where a house is the one thing that is not a fund.

A house entered as an investment of the kind "real estate" before that keeps its kind, its value and its history, and adds to your net worth as it always did. In the list and its bar it already stands with the property, under the one heading. To make it a Property entry itself, add it here as Property and delete the holding; the holding's value history stays behind with it.

## What Balance does not do

- **It does not reduce a debt when you pay it.** You do that.
- **It does not split a mortgage payment into interest and repayment.** There is no interest concept in the app at all.
- **It does not come to tell you that a value is old.** The mark on **Assets & liabilities** is all there is.
- **It does not pair a house with its mortgage.** Enter only the mortgage and your net worth swings hard negative, and nothing questions it.
