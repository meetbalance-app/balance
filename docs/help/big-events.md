<!-- help
group: transactions
order: 20
summary: A house purchase or a loan is one enormous line in one month. How to book it so the rest of your figures stay readable.
keywords: house purchase, loan, mortgage, principal, repayment, interest, exclude from cashflow, exclude from totals, one-off, notary, loan payout, exclude from cash flow
-->

# Buying a house, taking a loan, paying it back

Most of what Balance shows you is an average: what you spend in a month, how long your buffer lasts, what an envelope needs. One $300,000 payment ruins every one of those numbers for a year. This page is about keeping that from happening.

:::key The short version

- Keep these one-off amounts out of your totals. For one booking, **Exclude from totals** in its row menu does it; for a kind of payment that comes back, give it **a category of its own and switch on "Exclude from totals"** for it — two ship that way already, **One-off income** and **Construction deposit** — under Settings → Categories.
- Do that for the money you borrow, and for what you pay for the house. Both are movements of capital, not income and not spending.
- **That is only half of it.** Keeping the payment out of the averages says nothing about what you now own or owe. Record the house as an asset and the loan as a debt as well — see [A house, a car, a mortgage, a loan](property-and-debt.md). Saving the debt offers to leave the payout out for you.
- **Interest is not a concept in Balance.** Use one category for the whole mortgage payment; do not try to split it.

:::

## Why a one-off wrecks the averages

Suppose you buy a house and $280,000 leaves your account for the notary. Booked as an ordinary expense, that month shows $282,000 of spending. Every figure built on spending then reads it: your monthly average, your burn rate, how long your buffer lasts, your health score, the forecast for the coming months.

Borrowing has the same problem pointing the other way. $240,000 arriving as income makes that month look like the best month of your life, and it drags the average up for as long as the app looks back.

Neither is wrong about the money. Both are wrong about what the money *was*: capital moving between your accounts and something you own, not the ordinary earning and spending those figures are trying to describe.

## The recommended way

**For one booking: the row menu.** Hover the transaction in the list, open the dots and choose **Exclude from totals**. That one booking leaves income, expenses and cash flow, the trends and envelope spending; it stays in your list, in its account's balance and in your net worth. A bar offers **Undo** for a moment, and afterwards the same place in the menu reads **Count in totals again**. The row itself carries a small *Not in totals* badge beside its description. The transaction's own panel — the one a click on the row opens, and on a phone the only way in — carries the same badge and the same button under **Actions**, with the same **Undo**.

**For a kind of payment that comes back: a category.** Two ship switched off already: **One-off income**, for an inheritance or the proceeds of a sale, and **Construction deposit**, for a mortgage paid out of its construction deposit. For anything else, make a category — "House purchase", "Loan received", whatever you will recognize later — and switch on **Exclude from totals** for it.

1. Go to **Settings → Categories**.
2. Create the category, or pick an existing one.
3. Turn on **Exclude from totals**.
4. Put the transaction in that category.

The toggle says what it does:

> Transactions in this category are not counted in income, expenses and cash flow.

It also keeps them out of the trends and out of envelope spending. The transaction itself stays exactly where it is: still in your list, still searchable, still on the account it belongs to. Nothing is hidden or deleted — it is only kept out of the averages it would distort.

That is why a category is the way for something that recurs. It is visible, it is one click to undo, and it keeps working for the next one without you doing anything.

### And then the other half

Leaving the payment out settles what it does to your *averages*. It says nothing about your net worth, and on its own it leaves that worse than before: $280,000 has left your accounts and nothing has arrived to stand against it, so your net worth drops by the whole amount and nothing questions it.

So do the second thing as well, under **Settings → Assets & liabilities**:

- the house becomes an **asset of the kind Property**, at what you paid for it;
- the mortgage or loan becomes a **debt**, at what you borrowed.

Now the money that left is money you still have, in a different form, and the borrowing shows up as something you owe rather than as the best month of your life. [A house, a car, a mortgage, a loan](property-and-debt.md) walks through both, including which kind to pick and why a debt you never update is a wrong number rather than a missing one.

**One step connects the two halves, in one direction.** When you save a debt, Balance looks for money that came in within a week of that day and within 1% of the amount you typed, and shows what it found in a card that says the debt was saved: date, counterparty, amount and account, with **Yes, this one** beside each. Yes leaves that one booking out of the totals, exactly as the row menu does, and offers **Undo**. **No** — or **Neither**, when it found more than one — closes the step, and it does not come back. It never picks for you, and when nothing matches there is no step at all, so enter the debt within a week of the money arriving or use the row menu afterwards.

That is the only link. Entering a transaction does not prompt a debt, and changing a debt does not touch a transaction.

## The two other ways, and why not

**Leave it as ordinary income or expense.** Honest, and defensible if you only ever look at a single month. But it makes every twelve-month average unusable, and averages are most of what the dashboard is for.

**Mark the transaction as an internal transfer by hand.** This works, and it is tempting. It also sets a flag on that transaction that stops the categorization engine touching it ever again — a side effect you did not ask for and will not remember later. Undoing it takes two steps in the transaction list: press **Remove mark** on the row's two-arrow button, which leaves it in *Uncategorized*, not its old category; then choose **Reset to automatic** in its category picker to hand it back to Balance. You have to know both. **Exclude from totals** does the same job without the hidden state.

## Paying a loan back

The payment is an ordinary expense, and it should usually stay one — a mortgage payment really does leave your household every month, and pretending otherwise makes your spending look smaller than it is.

What you have to remember is the other half: **the debt does not go down on its own.** Lower the mortgage or loan entry yourself, once a year is fine. Until you do, your net worth counts the money as gone but the debt as unchanged. See [A house, a car, a mortgage, a loan](property-and-debt.md).

## Interest

**Balance has no idea what interest is.** There is no interest field, no repayment schedule, and nothing anywhere that separates the interest part of a payment from the part that reduces your debt. On a larger screen, once a mortgage or loan is entered, the panel behind your net worth says so:

> If this loan repays principal, the part that became equity is not visible here — interest and principal are not separated.

So use one category — "Mortgage" — for the whole payment, and leave it at that.

You *can* split a transaction into parts and give each part its own category, so it is technically possible to file $640 as interest and $410 as repayment every month. We do not recommend it, for two reasons. It is manual work on every single payment, forever. And it buys you less than it looks like: a split changes only which category the amount is filed under. It does not change your totals, it does not reduce the debt, and it does not make the app understand your mortgage. You would be doing bookkeeping the app cannot use.

If you want to know what you paid in interest last year, your lender's annual statement has the number, and it is right.
