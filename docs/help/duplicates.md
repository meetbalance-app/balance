<!-- help
group: transactions
order: 30
summary: Two rows for one payment. How Balance spots them, what merging actually does, and why it is always reversible.
keywords: duplicate, duplicates, merge, merged, hidden, restore, undo, twice, same amount, reviewed, not a duplicate, put back all, old statement, recognise, pending, reservation, hold, declined, recognize
-->

# Duplicates

The same payment can end up in Balance twice: an import that overlapped a sync, a bank that reported a transaction under two references, a statement loaded before anything had synced. It shows as two rows, and it counts twice in every figure.

Balance finds the likely ones and lets you decide. One kind it settles as it arrives: a row an import or a sync brings that the account probably already had from another source is hidden at once, and the import or the sync says how many. It sits under **Hidden** like any merged row, and putting it back is always possible.

## What it looks for

> Same amount, same counterparty, close together in time.

All three have to agree. That is deliberately conservative: two coffees on the same day at the same place are a real pair of payments, and Balance would rather show you a candidate you dismiss than hide a transaction you made.

It is the same question an import asks, so a statement line and the synced copy of the same payment show up here even when the two describe it differently. Two rows that came in together — from one sync, or from one file — are not offered on that ground: the bank listed them as two payments. One pair is offered anyway: two rows without an account number, the same counterparty and description, a day apart — a card payment pending, then booked.

The list is under **Possible duplicate transactions**, and it is empty most of the time:

> No possible duplicates found

Each candidate says how alike the rows are — *identical on every field*, or which field differs and what the two values are. That is usually enough to decide at a glance.

## Merging hides, it does not delete

> **Merging deletes nothing** — the second transaction is hidden and stays reversible.

The earliest-booked row stays — of a pair, or of those you check among three or more; nothing asks twice, because nothing is lost. It takes over the receipts of the rows it hides, and your own name for the counterparty when it has none, and keeps them if you put a row back:

> Merged? Then it sits under **Hidden** and you can always put it back.

The hidden row is out of your figures. Your **bank's** balance is untouched — this is bookkeeping on a copy.

Merged rows live under **Hidden**, with the date they were merged and how many went with each — and beside them any row you hid yourself from the row menu (*hidden by you on …*), which is the same mechanism with no survivor:

> Hidden transactions do not count towards your figures, but they are still in your history. **Putting them back is always possible.**

One exception, on a loan you keep by hand: merging, hiding or putting back a row that would take the loan above zero is refused, and so are undoing the import that brought it and the repair below or its undo; the bar says so. So is importing that file again; a sync leaves such a row as it is. The row stays where it was until the loan has room for it.

## What an import hid

An import that finds a row already in your ledger from another source hides its own copy at once, and its done panel says how many. **Show them under Hidden** on that panel brings you here, showing only that import. Every import that hid something has a heading of its own, with the file's name and the day it ran, and one button that puts all of its rows back at once.

Each row keeps its own button too. A long list comes in pages of two hundred; the button under it loads the next.

Above the list you can narrow it to one account and a period. With a filter on, one button puts back everything the filter shows, and the bar that follows offers to hide it all again.

## A card payment your bank has not booked yet

Your bank can list a card payment as pending and book it a day or two later, often under a new reference, sometimes for a slightly different amount: a tip, or a payment abroad at that day's rate. Once your bank stops listing the pending row, the booking takes its place, and the category, note, tags and receipts you gave the pending row move to it, or to the row it duplicates. A booking you filed yourself keeps what you said of it, including whether it is a transfer and whether it counts in your totals.

A reservation that is released without being booked, such as a hotel's, is hidden as soon as your bank stops listing it, and so is one booked for a very different amount, such as a fuel station's. It sits under **Hidden** as *no longer listed by your bank*. Put it back and it stays; if your bank lists it again, it comes back by itself. A payment your bank declined or canceled is not added at all.

## A whole statement imported twice

One import that ran twice — the same PDF loaded a second time, a month re-imported after a restore — leaves hundreds of pairs, too many to merge by hand. Balance notices this itself: a notification says how many transactions appear a second time, and at the top of **Possible duplicate transactions** a band offers one button:

> **Hide the second copies**

One press merges every pair, by the rules a person would use. The copy that carries your own work — a category you set, a note, a receipt, a split, your own name for the counterparty, **Exclude from totals** — is the one that stays, and takes over a hidden copy's receipts, your name and its exclusion. When neither copy carries any, the earlier one stays. A survivor named after the raw statement line takes the clean name of the copy it hides. A cash row, or a pair you gave two different categories, is left to you.

A copy of the database is taken first. Nothing is deleted: every hidden row sits under **Hidden**, and **Put the last repair back** under the band reverses the whole repair in one press — the rows, the names and what moved.

Rows that came in together, from one file or from your bank, are not a second import: the bank listed the payment twice. Nor is a second equal payment on a fuller statement after an earlier file brought the first, if that statement's rows carry the mark described below. The band counts only what a repeat import left behind.

## An old statement that is not recognized {#an-old-statement-that-is-not-recognised}

Balance recognizes a statement it has seen before by a mark on every row it imported, and statements imported before Balance kept that mark have none. Importing one of those again shows its lines as possible duplicates instead of *Already imported*. At the foot of **Possible duplicate transactions** is the way to fix that:

> Does an old statement come back as possible duplicates when you import it again?

Press **Let Balance recognize it**, pick the account, choose the original file and press **Check**. Balance first says what it would do: how many rows it recognizes, and how many it leaves alone because the file and the account do not hold the same number of rows on that day and amount. Nothing changes until you confirm. No row is added, nothing a row says changes, and a copy of the database is taken first.

## When it is not a duplicate

**Not a duplicate** says these rows are genuinely two payments. Both rows are marked as reviewed, and the pair stops being offered.

It changes no figure, only what Balance asks you about.

## Avoiding them in the first place

Almost every duplicate came from a statement and a sync that overlap. Both orders are caught as they arrive now; see [Importing a statement](importing.md). What still reaches this page is the rest: a bank that re-sent a transaction under a new reference, a pair where neither copy names the counterparty, or rows that came in before this check existed.

## If a figure is out by exactly one payment

A duplicate is the cheapest explanation to check before anything more complicated. Open **Possible duplicate transactions** and look at the period the figure covers. If the list is empty and a figure is still out, [When a figure is not what you expected](figure-not-right.md) has the other four causes in order.
