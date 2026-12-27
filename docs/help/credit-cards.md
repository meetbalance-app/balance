<!-- help
group: accounts
order: 20
summary: Why a card is treated as a debt, and why Balance needs to know which account settles it.
keywords: card, credit card, settlement, issuer, double counted, safe to spend, dash
-->

# Credit cards

A credit card is the one account where a balance is something you owe rather than something you have, and Balance treats it that way throughout. The one thing it cannot work out on its own is which of your accounts pays the card.

:::key The short version

- A credit card is not money you have. Balance treats it as a debt: it stays out of your buffer, Safe to spend sets aside what is open on it, it never raises a low-balance warning, and on the balance statement it sits under liabilities.
- **Tell Balance which account pays the card.** Without that, the same spending is counted twice — once when you buy, once when the card is settled.
- You pick the settlement account from payments you have actually made, not by typing an IBAN.

:::

## How an account becomes a card

When you link a bank, Balance asks the bank what kind of account each one is. If the bank says it is a card, that is what it becomes. Banks that say nothing are typed from the account name instead — names containing "credit card", or a brand like Visa, Mastercard, American Express or Diners.

If your bank sends nothing useful and the name gives nothing away, the account stays untyped, and an untyped account is treated as an ordinary payment account. You can set the type yourself on the account, and your choice always wins.

## What changes once an account is a card

Four things, and they are independent of each other.

**It is left out of the buffer, and set aside in Safe to spend.** A savings balance is money you have and chose not to spend. A card balance is money you have already spent and not yet settled. Counting it as spendable would inflate the figure by exactly the amount you still owe, so Safe to spend subtracts what is open on the card instead, on its own line: **Card balances due**. See [Safe to spend](safe-to-spend.md).

**It is filed as a debt.** On the balance statement, cards appear on their own line under liabilities, showing the amount owed.

**It never raises a low-balance warning.** A card balance is below zero by design — being in debt is what a card is for. A warning that fires every day for as long as you owe anything is a warning nobody reads.

**Its balance can be withheld rather than guessed.** See below.

## Why Balance needs to know which account pays the card

:::figure the-card-settlement

Every purchase on a linked card is an expense on the day you make it. That is correct, and it is what you want.

The problem is the monthly payment. When your checking account pays the card, the money goes to the card issuer's collection account — a party you do not hold. Nothing in Balance can tell that payment apart from any other payment to an outside party, so it counts as an expense too.

Say you spend $400 on the card this month and pay the card in full at the end of it. The purchases are $400 of expenses. The payment to the issuer is another $400 leaving your checking account. Balance reports $800 spent, where $400 actually left your household.

:::warn What the double count reaches

That overstatement runs through everything built on spending: your expenses, your burn rate, your runway, the forecast, and every envelope. It is silent — every figure looks exactly as confident as a correct one.

:::

Balance says so out loud when it is happening. On the card you will see:

> settlement account unknown — this spending counts twice

and in your notifications, under the card's own name:

> Spending on this card is counted twice — set the IBAN you pay it at

Once you record it, the monthly payment is an internal transfer everywhere — on the dashboard, in reports, in the assistant and in envelope spending — in every month the card books it as money in, for the same amount, within four days of it leaving your checking account. A payment the card does not show stays an expense: if that month's purchases are in Balance they count twice; if not, the payment is the one place that spending shows. In [Safe to spend](safe-to-spend.md#your-credit-cards) it keeps the payment from counting as a bill besides the card's balance.

**In the United States and Canada** a card is paid without an IBAN: name the payee your bank shows, under the dialog. One card takes one payment a month to that payee out of the bills; paid on more set days, as the 10th and the 25th, it keeps the others as bills. A weekly payee has no set days, so all its payments are the card's; one paid every two weeks, with a few months of history, can read as two set days and keep a payment a bill: more set aside, never less. Otherwise its category does: see [SimpleFIN Bridge](simplefin.md#the-same-rules-as-every-bank).

## Setting the settlement account

There are three ways in through the same dialog, and one without it:

1. The line on the card itself. The sentence that states the problem is also the button that fixes it.
2. The line under **Account kind** in the card's **Account settings**, showing the recorded account: change it, or choose **"I don't know yet"**.
3. The notification, which takes you straight there.

The dialog asks **"Which payment settles this card?"** and offers payments you have made in the past year — most-repeated first, at most twelve, each with the counterparty's name, the last date and the last amount.

It works this way on purpose. You recognize a payment you made; you do not recognize an IBAN, so you cannot spot a typo in one. And a wrong IBAN fails silently — it never matches anything again.

### From an ICS statement

Importing a statement from ICS adds one more way in, without the dialog. The statement prints the IBAN ICS collects at, and when the card has no settlement IBAN yet, the panel that reports the import offers that one in a single line. Press **Use as settlement IBAN** to record it; leave it, and nothing is recorded. See [Importing a statement](importing.md).

### If there is nothing to choose from

A card you have never paid from this app has nothing to recognize. The dialog then opens on a plain field:

> No payment to this card found yet. Enter the IBAN shown on your statement.

You can switch to that field yourself with **"I'll type the IBAN myself"** if the payment you want is not in the list.

### If you are not sure

Choose **"I don't know yet"**. That withdraws the answer rather than deleting anything, and the card goes back to saying what is wrong with it:

> The warning comes back until you give the answer.

Use this if you have pointed at the wrong payment. A wrong answer is worse than no answer: there is no notification, no warning on the card, and your figures are quietly too high. No answer at least announces itself.

## If you change the account type later

The settlement account only has an effect while the account is typed as a card. Retype it to something else and the monthly payment starts counting as an expense again.

The value itself is kept, so retyping it back to a card restores the answer you already gave — you do not have to look it up twice.

## When the balance shows a dash instead of a number

Balance would rather show you nothing than a number it cannot stand behind, so a withheld balance appears as "—", and any figure that would have included it — net worth, Safe to spend — is withheld too.

There are two reasons this happens on a card.

**The sign was never established.** Banks do not always say whether a balance is held or owed. When the bank says, Balance believes it; when it says nothing, a negative amount is what is outstanding. But a *positive* amount on a card can be "you owe $250" or "you are $250 in credit", and guessing wrong moves your net worth by $500. So it is refused instead.

**The bank sent no balance at all.** When an account is first linked and the bank reports no balance, Balance has to store something, and a stored zero reads exactly like a bank saying "you hold nothing". The account is marked as unmeasured instead, and left out of totals.

In both cases the way out is the same: open the card and enter the balance yourself. Stating the balance counts as a measurement even if the number you type is the one already shown, so an account the bank never reports can be settled by typing the figure from your statement.

A balance you typed yourself is never withheld for either reason. The ambiguity being refused belongs to the bank; you are the authority on a number you entered by hand.

## Cards you keep by hand

A card that is not linked to a bank works the same way in every respect above, with two differences. Nothing syncs it, so its purchases never reach your dashboard spending figures at all — its balance is whatever you last entered, and it is up to you to keep that current.

And the settlement account matters here for a different reason, so the card says a different thing about it:

> settlement account unknown — your payment to this card counts as spending

Not *counted twice*: the double count needs the purchases counted a first time, and on a card nobody syncs they never arrive. What does happen is that the payment you make to the card leaves your checking account towards the issuer, and that counts as spending. On a card whose purchases never arrive, it is the one place that spending shows, so it stays spending with the settlement account recorded too. The settlement account turns it into a transfer only when the card itself shows the payment arriving — on a card you keep by hand, when you have entered that row or imported the card's statement.

**Paying the card does not change its balance here.** For a savings account it would: money arriving from your bank is a transfer, counted from the balance you typed. A card is the other way around: paying it settles spending that, on a card nobody syncs, was never recorded. So Balance leaves the figure alone, because adding the payment would turn a year of repayments into thousands of dollars of *savings* and raise your net worth by everything you paid off. Until you enter the new balance, Safe to spend counts that payment twice: once as it leaves your checking account, once as what is still open on the card.

That leaves you two honest ways to keep such a card:

- **Enter the balance from your statement now and then.** One number, typed as a negative amount, and every figure in Balance is right until your next purchase.
- **Enter the purchases as you make them,** as manual transactions on the card. More work, and it also puts that spending into your categories and budgets — which the card cannot do on its own.

What you should not do is record only the repayments. If Balance sees payments arriving on a card and never a single expense, the balance stops meaning anything, and it says so under the figure:

> Only repayments have been recorded on this card, never any spending — so this balance is not what you owe.
