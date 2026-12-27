<!-- help
group: accounts
order: 25
summary: Money you move between your own accounts is not spending. How Balance recognizes the two halves, why it can only do it once both sides exist, and how to fix a pair it missed.
keywords: transfer, internal transfer, savings, own account, kruispost, moving money, between accounts, not an expense, matched, counter-entry, window, paypal, payment service, counted twice
-->

# Moving money between your own accounts

Sending $500 from your checking account to your savings is not an expense. Nothing left your household; it is in a different pocket. Balance knows this, but it can only know it when it can see **both pockets**.

That one condition explains most of the surprising figures in this app.

:::figure the-internal-transfer

## What Balance looks for

A transfer is two lines: money leaving one account and the same money arriving in another. Balance pairs them when all of these hold:

- one line is **money out**, and the account it went to is one Balance knows you own
- the other line is **money in**, for **exactly the same amount**
- the two accounts name each other — the IBAN on each line is the other account. Where your bank sends no IBAN for the other side, the name it sends counts instead, when it is the name of exactly one of your accounts (case, spaces and punctuation aside), or when the description carries the IBAN or the name of exactly one of them; a name shorter than eight characters is not read from a description
- the two dates are **close together**

Both lines then stop counting as income or spending, and the detail panel of each says *Internal transfer* and names the account the other line is on.

"Close together" is a setting: **Settings → Sync & matching → Transfer window (days)**.

> Max days difference between debit/credit of an internal transfer.

The default is two days, which covers a weekend. Raise it if your bank is slow to post the receiving side; lowering it makes false pairs less likely if you often move identical amounts.

## The one condition, and what happens when it is not met

:::warn Both sides have to exist first

If the receiving account is not in Balance yet, there is no second line to pair with. The money leaving is then, as far as the app can tell, money that left — so it counts as **spending**, and it lands in whatever category fits.

Nothing is broken and nothing is lost. But your spending for that month is too high, and it stays too high until the other account exists.

**The fix is two steps, and the second one is the one people skip:**

1. Add the missing account — link the bank, or add it by hand from the accounts panel on the dashboard.
2. Press **Re-sort** in **Settings → Filing**.

The first step lets Balance see the account. The second makes it look again at history it has already been through. Without it the pairing only happens for transactions that arrive from now on.

:::

This is also why figures move retroactively. You add a savings account today, press the button, and last March's spending drops by $500 — because a payment that looked like spending has just been recognized as a move. That is the app becoming more right, not less. See [Balances](balances.md) for the other reasons a figure shifts.

## Savings, brokers and where each one goes

The three "not my checking account" cases are handled differently, and picking the wrong one is what causes double counting:

| What it is | Where it goes | What that means |
|---|---|---|
| A savings account, anywhere | an **account** — added from the accounts panel on the dashboard | money moved into it is a transfer, not spending |
| The **cash** sitting at your broker | an **account**, kind *broker* | same: paying it in is a transfer |
| The **things you bought** with that cash | **investments** — Settings → Assets & liabilities | valued separately; see [Brokers and investments](brokers-and-investments.md) |

The trap is entering the same money twice: once as broker cash and again as the value of the holdings you bought with it. [Brokers and investments](brokers-and-investments.md) is about exactly that.

A transfer between a savings account and a broker account is an ordinary internal transfer — both are accounts, so the rules above apply unchanged.

## A payment through PayPal {#payment-service}

A purchase paid through PayPal arrives twice when PayPal and your bank are both linked: on the PayPal account as a payment to the shop, and on your bank a day or so later as a payment of the same amount to PayPal — the money PayPal took to pay for it. Both lines are money out, so the pairing above cannot join them, and the purchase counts twice.

Tell Balance which account is PayPal. Open that account's card and, under **Account kind**, choose **Payment service, like PayPal**. The row is offered on accounts your bank links, not on accounts you keep by hand. From then on:

- **The payment on PayPal counts,** because it is the line that names the shop, and it keeps its category — the one you gave it, too.
- **Your bank's payment to PayPal does not.** It is marked as an internal transfer, it names the PayPal payment it paid for, and it is filed under internal transfers.
- **A refund works the other way around.** The refund on PayPal counts; the money PayPal sends back to your bank does not.
- **There is no low-balance warning on it.** A payment service's balance is zero on an ordinary day.

Balance joins the two lines when your bank's line is a payment to a payment service — to PayPal itself, if the account's name says PayPal — for the same amount to the cent, in the same currency, at most four days apart. Each PayPal payment pairs with one bank line, the nearest in date first.

**A bank payment to PayPal with nothing beside it on PayPal stays spending.** Your PayPal history does not reach back as far as your bank's, and an older payment is still money that left. The same goes when the PayPal payment stops counting — hidden as a duplicate, left out of the totals, marked as a transfer — or when you give the account another kind again: the bank line counts once more the next time Balance looks for transfers. Changing the kind starts that look straight away.

A bank line you filed or marked yourself stays as you left it, here as everywhere else.

## When Balance gets a pair wrong

Two lines that are not a pair can look like one — the same amount to the same place in the same week. And a genuine pair can be missed when a bank posts the other side outside the window, or reports a different amount because of a fee.

You can decide either way, per transaction, with the two-arrow button that appears beside a row's menu when you point at the row — on a larger screen only; a phone and the detail panel have no such switch:

- **Mark as internal transfer** — this is a move, not spending.
- **Remove internal transfer mark** — this is not a move.

Marking asks first; removing the mark does not:

> This will classify the transaction as an internal transfer between your own accounts. The category will be updated accordingly.

**Your decision is final.** A transaction you have marked or unmarked by hand is never changed back by the engine, not by a sync and not by **Re-sort**. That is deliberate: the automatic pass is a good guess, and you are not. Removing the mark says what a transaction is not, not what it is, so one left in *Uncategorized* is asked about on **Questions**.

### Naming the other leg {#link-the-other-leg}

Marking one row says *this is a move*; it does not say which row on the other account is the other half. Open the transaction and press **Link the other leg**. Balance lists the rows on your other accounts that carry the same amount the other way within two weeks, nearest date first — the pair the engine missed because the bank posted it a few days late is usually the top one. Press the right row and the two become one transfer: both drop out of spending and income, each names the other's account, and neither is touched by the engine again. A row that already has a partner offers **Change the other leg** instead, and the old partner is freed. Taking the mark off one of the two frees the other as well, and Balance files that one again; when it cannot, it asks about it on **Questions**. If the amounts differ — a fee taken on the way — the list stays empty: two different amounts are two different payments to Balance, and the mark above is the tool for that case.

Balance also tells you when it has half a pair. A row marked as a move with no matching leg on the other account shows up in the notifications, one line per account — *One leg of a transfer stands alone: $40,000 on Savings* — because until it is resolved the figures count that move as spending or income. The line offers the two decisions above: **Mark the other leg as a transfer**, when a row of the same size stands unmarked on the other account, and **Not a transfer**, which takes the mark off this one. It disappears the moment neither is needed.

## The short version

- Money between your own accounts is not spending — once Balance can see both accounts.
- Add every account you own before you spend time correcting figures.
- After adding one, press **Re-sort**.
- If a pair is wrong, say so on the transaction. Your word stands.
