<!-- help
group: transactions
order: 1
summary: Start here when a number is not what you expected. The causes in the order they actually occur, and the one button that fixes most of them.
keywords: wrong, not right, does not match, changed, retroactive, too high, too low, mismatch, recalculated, re-check everything, troubleshooting, why
-->

# When a figure is not what you expected

Almost every wrong-looking number in Balance has one of five causes, and they are not equally likely. This page is them in the order they actually occur, so you can stop at the first one that fits.

Before anything else, one thing is worth knowing: **a figure here is derived**. It is computed from your transactions and from what you have told Balance. So the question is never whether the arithmetic is wrong — it is which input is missing.

:::key Try this first

**Settings → Filing → Re-sort.**

> Files everything again: what you decided, the model, transfers between your own accounts, then every transaction.

It re-does the two decisions Balance makes about every transaction, over everything you have rather than only what arrives next. Most surprising figures are the app not having caught up with something you changed. Pressing it twice changes nothing, so there is no reason to be careful with it.

:::

## 1 · A transfer is counting as spending

**By far the most common, and it makes everything look wrong at once.**

Money you moved to your own savings account only stops counting as spending once Balance can see *both* accounts. Until then it looks like money that left. Your spending is too high, safe to spend is too low, and the forecast is gloomy — all from one missing account.

**Check:** is every account you own in Balance, including the ones at banks you have not linked?

**Fix:** add it, then press **Re-sort**. Figures from months ago will move, and that is the app becoming more right. → [Moving money between your own accounts](moving-money.md)

## 2 · Something is in the figure that you did not expect — or missing from it

The four headline figures count different things on purpose. Before hunting a bug, check you are reading the right question:

| Figure | counts |
|---|---|
| **Your accounts** | what is in the accounts you hold |
| **Safe to spend** | payment accounts only, minus this month's known bills and what is open on your cards |
| **Net worth** | everything owned minus everything owed, house and mortgage included |
| **Spending this month** | only money that left your household |

Savings are deliberately not in safe to spend. A category marked *Exclude from totals* — or one booking marked so in its row menu — is out of income, expenses and cash flow but still in net worth. → [Safe to spend](safe-to-spend.md) · [Categories and rules](categories-and-rules.md)

## 3 · The same payment is in there twice

Usually from importing a statement that overlapped what had already synced. One payment counted twice moves a total by exactly its own amount, which is the tell.

**Check:** **Possible duplicate transactions** for the period in question.

**Fix:** merge them. Merging hides rather than deletes and is always reversible. → [Duplicates](duplicates.md)

## 4 · It is filed in the wrong place

A single miscategorised transaction moves two categories and no total. If a category is wrong but your overall spending is right, this is it — and it is the least alarming of the five.

**Fix:** change it on the transaction, or write a rule and press **Re-sort**. → [Categories and rules](categories-and-rules.md)

## 5 · What Balance thinks is coming is wrong

Only affects the forward-looking figures: safe to spend, the forecast, upcoming bills. A recurring charge that has stopped, or one it never recognized, and every projection is off in the same direction. → [What is coming](forecast-and-subscriptions.md)

## The figure changed and I did nothing

That is normal and it is the app finishing something it could not finish before. The full list of reasons is on [Balances](balances.md); the short version is that all of them are Balance recomputing over history you already have, after something you changed made a better answer possible.

## It does not match my bank

Different question, shorter answer:

1. **Has it synced?** The balance on a linked account is whatever the bank last sent.
2. **Is the link still live?** A lapsed connection stops syncing quietly. → [Your banks](banks-and-consent.md)
3. **Is it a manual account?** Then the balance is the one you typed, moved by transactions since. Retype it. → [Balances](balances.md)

## There is a dash where a number should be

That is deliberate. Balance withholds a figure it cannot compute honestly rather than estimating one — most often a foreign-currency holding with no exchange rate loaded.

A dash means *not measured*. It never means zero.

## None of these fit

Then it is worth reporting rather than working around. Note which figure, which period, and what you expected — and if an error was involved, its request id, from the line under the error or, by its time, from **Settings → Activity log**. → [When Balance shows an error](errors.md)
