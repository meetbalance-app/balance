<!-- help
group: transactions
order: 20
summary: Which files Balance reads, what the pre-flight review is protecting you from, and what happens to a transaction you already had.
keywords: import, statement, csv, pdf, ing, abn amro, ics, credit card, preflight, pre-flight, duplicate, unticked, unchecked, older history, upload, paste, spreadsheet
-->

# Importing a statement

Your bank only keeps so much history — often two years — and a link only reaches back as far as your bank allows. A statement file is how you get the rest in.

## What Balance reads

The import dialog takes six kinds of file:

> Upload a bank statement for a pre-flight review: an ING CSV export, an ABN AMRO PDF, a CAMT.053 XML file, an MT940 file, an OFX or QFX file, or another bank's CSV with a date and an amount column.

That is the honest list, plus one: a credit-card statement from ICS (International Card Services), as a PDF. Balance recognizes the format by the file's contents, not its name. A file of another kind, such as an Excel workbook, stays in the list with a sentence that says so, and is not read.

Another bank's CSV is read by its column headers. A date and an amount column are enough, or two amount columns, out and in (Paid out and Paid in, Debit and Credit); a debit/credit column carries the sign, and name, counterparty account, description and currency fill the rest; with no currency, the account's. A CSV without both is refused, not guessed at; a row whose date, amount or direction is unreadable is skipped and named in the review.

An amount that reads two ways is skipped the same way. In another bank's file *1.234* can mean 1,234 or 1.234, and Balance does not choose. In an ING statement and an ABN AMRO PDF the point is always a thousands separator, so there *1.234* is a thousand, and a row whose amount has a decimal point is skipped and named. A figure a scan misprinted is read as it is printed, never repaired by a guess.

A date such as *09/10/2026* reads two ways. A day above 12 in any of the file's dates settles it; otherwise the review asks, with your installation's country's answer chosen, or none where the country writes the year first:

> Which comes first in this file's dates, the day or the month?

An ICS card statement keeps both dates of a row: the day you paid and the day ICS booked it. A purchase in another currency counts in the card's own currency, as ICS booked it; the foreign amount and the rate stay in its description, and Balance converts nothing. The statement prints no IBAN of the card, only your ICS customer number, which is how Balance knows the card; *When the account is not recognized* below says more.

CAMT.053 and MT940 rows carry the bank's booking day.

An OFX or QFX file, the download most banks outside Europe offer (sometimes labeled Quicken), is known row by row by the bank's own id: a month downloaded twice lands once, even with the names reworded.

Several files at once is fine; each is reviewed separately.

**Or paste the rows.** Under the drop area, *Or paste rows from your bank's website or a spreadsheet* opens a box for rows you copied rather than saved. Balance reads them by their column headings, as it reads a file, so copy the heading line too; rows without headings are refused rather than guessed at. After that they are a file like any other: the same review, account choice and undo.

:::note There is a second import route, and it is not in the app

The backend also accepts a generic CSV, CAMT.053 and MT940 through its API, in one step with **no pre-flight review** — a call you make yourself against this box, with no screen. Everything below is about the dialog.

:::

## The pre-flight review

Nothing is written until you say so. Balance reads the file, matches it to one of your accounts by the IBAN inside it, and shows every row it found with a checkbox. Only checked rows are imported.

:::figure what-the-review-leaves-unticked

One kind of row arrives **unchecked and stays that way**; two more arrive unchecked for reasons you can overrule.

### Already in your ledger

Balance remembers every line it imported by the line itself — the text as it stood in the file, with the account, the date and the amount — not by what it made of it. So a statement you imported before is recognized line by line, even after Balance has learned to read its rows differently. Such a row is marked *Already imported*, its checkbox is grayed out, and the file's header counts them: the same line is not written twice. Nor is a row dated after a closed account's closing day; the panel that reports the import counts those.

### Looks like one you already have

Balance found a match among the transactions already on that account. It is flagged *Potential duplicate*, with the evidence a click away: the raw lines it read and which fields agreed. Check it again and it is imported, and hidden at once as a duplicate of the one you had, which you can put back.

### Inside history you already synced

Balance takes the first and the last day your bank link delivered for that account and treats everything between them as already covered. Rows you typed or imported yourself do not count, so an account that was never linked has no such period:

> PSD2 coverage starts on {date} — {count} transactions fall within this window and are unchecked by default.

This is the wider net of the two: a file and an API can describe one payment differently, and the date rule does not care how a row looks.

You can check anything again. Balance says so itself:

> Manually check them if you still want to import them.

## What the review tells you {#what-the-review-tells-you}

**About the whole file**, once, in the summary above its rows:

- *Whether the rows add up.* An ABN AMRO PDF and an ICS card statement print their own totals, and Balance reads the rows against them: *The rows add up to the statement's totals*, with the amounts out and in. When they do not, the summary names each figure that is off — total out, total in or new balance — and by how much: a row is missing or was misread. Nothing stops the import; check the file first.
- *A year the file does not state.* Some statements print only a day and a month. Balance then assumes the year and names it: *Balance assumed 2025; check the dates.*
- *What a scan could not read.* A scanned PDF is read by OCR, as are the scanned pages of a partly scanned one. The summary names a page nothing could be read on, and pages past the number Balance reads from one file: transactions on them are missing from the list. It also says when no totals could be read from the statement's header, so the rows were not checked against them.

**About one row.** A row names the field Balance could not read for certain — *To check: date*, *in or out* or *description*. **To check** above the rows shows only those rows, and clicking a row shows what Balance read, with a sentence per doubt: a card payment's year, in or out read from the description, an unknown kind of booking, a transaction over several lines, several payments booked as one.

**The account.** The account whose IBAN the file carries stands first in the list, under *Matches the IBAN in this file*. Choose one with another IBAN and the review warns you: *The file belongs to a different IBAN*.

**Before a possible duplicate goes in.** A *Potential duplicate*, or a row inside history you already synced, does not go in without a question once you check it again:

> Import {count} possible duplicates?

**Import anyway** imports them all, and Balance hides each one it recognizes as a copy of a transaction you had. **Import only the others** leaves them out, and **Back** returns to the review. When some rows are possible duplicates and the rest already imported, the summary says so: *This statement looks like it is already on this account.* When all were imported before, their count says that instead.

## Import first or sync first

Either order works. Every row that arrives, from a file or from your bank, is checked against what the account already holds. One that is probably a transaction you already have from another source is still written, but hidden at once as its duplicate, and the import or the sync says how many. **Possible duplicate transactions → Hidden** lists them; putting one back is always possible. When an import hid any, **Show them under Hidden** in the panel that reports it opens that list on the rows of that import alone.

Two coffees at one bakery on one day stay two rows: rows that arrive together are never compared with each other, and each transaction you had can stand for one arriving row only. Where the dates leave more than one way to pair them, Balance takes the way that pairs the most rows, with each pair's dates as close as they can be; the review's *Potential duplicate* marks are those same pairs.

## When the account is not recognized {#when-the-account-is-not-recognised}

If the IBAN in the file does not match anything you have, Balance says so rather than guessing:

> Account not automatically linked

You then choose. **Link to existing account** points the file at an account you already have — right when a statement is from a bank you added by hand. **Create new manual account** makes one from the file, taking its name from what you type. Either way the review is done again for the account you chose, so *Already imported* and *Potential duplicate* speak about it.

If the file has no IBAN in it at all, as with a credit-card statement from ICS, **Create new manual account** asks for a number as well: the one you know the account by, at least eight characters. The next statement of such an account goes to it through **Link to existing account**. An ICS statement or an OFX file is the exception: the *Account number* field already holds its number, the kind is *Credit card* for a card, and every later file with that number goes to that account by itself.

## While the files go in {#import-in-flight}

**Import** sends every file at once, and Balance imports them on its own: close the dialog, reload or leave, and it goes on. How far it is and how it went stand on the [activity row](what-balance-does.md#activity-row) in the account menu, each file's outcome for a day. A file that cannot be imported stops the import there, and the row's list names it and why, after a reload too.

## After the import

The import runs the engine over what it wrote. Transfers between your own accounts are matched first, so an imported transfer to your own savings is not counted as spending; then the new rows are filed like any synced row: on their own where Balance is sure, as a question on **Questions** where it is not. The rows you already had are not filed again, except the other half of a transfer the import matched; **Re-sort** in **Settings → Filing** runs the engine over your whole history.

Then check the figures for the months you just filled in. See [Categories and rules](categories-and-rules.md) for filing what came in, and [Moving money between your own accounts](moving-money.md) if the new months contain transfers.

A credit-card statement from ICS also prints the IBAN you pay ICS at. When the card it went to has no settlement IBAN yet, the panel that reports the import offers that one in a line of its own: press **Use as settlement IBAN** to record it, or leave it and nothing is recorded. What the settlement IBAN changes is in [Credit cards](credit-cards.md).

### Taking an import back {#undo-an-import}

Wrong file, or the wrong account? The panel that reports the import ends with **Undo this import**: its rows are hidden, not deleted, and the line says what happened — *312 of 318 rows hidden; 6 you have worked on since were kept*. **Undo** on the bar puts them back; later, **Possible duplicate transactions → Hidden** does.

A row also stays when a later sync or import brought the same transaction and hid its own copy behind it: hiding yours too would take the transaction out of your ledger, so the line counts it among the kept. And importing the same file again after an undo brings its rows back through the same check as any other row, so a transaction your bank sent in the meantime is not listed twice. The panel counts them as imported, and **Undo this import** takes them away again.

## The receipt inbox, which is not an import {#setting-receipt}

A statement file makes transactions. A receipt does not — it attaches to a transaction that is already there.

**Settings → Receipts** is where the paper goes:

> Upload receipts and match what was not matched automatically.

Nothing in here creates, changes or deletes a transaction. A receipt is a file hanging off one, and a receipt you never match moves no figure anywhere.

### Getting one in

Drag files onto the card, or press **Choose files**, or press **Camera**, which opens the camera on a phone. From a transaction you already have open, **Upload file** in its panel attaches one directly — that route skips the inbox entirely, because the destination is already decided.

> png, jpg, webp, heic/heif and pdf · several at once · up to 10 MB each

**10 MB** is the ceiling per file, checked in the browser and again by the backend, which also refuses a file that is not what it says. The browser measures it on the file you picked, before it shrinks a photo for upload — so a 12 MB camera photo is refused rather than compressed and then accepted.

### What Balance does with one

The reading happens here, on this machine. Balance runs OCR over the file, pulls an amount and a date out of it, and then goes looking for the transaction it belongs to:

> Receipt uploaded. OCR is processing in the background.

It links by itself only when the answer is not in doubt:

- money going out, to within **two cents** of the receipt's amount, and in the receipt's currency when it shows one (`€` or `EUR`, `$` or `USD`),
- a booking date within **three days** either side of the receipt's,
- and then either exactly one transaction on the receipt's own date or exactly one in that whole window.

Two plausible candidates and it links neither. Transfers between your own accounts, and rows already hidden as duplicates, are never candidates.

When no date could be read the window becomes anything booked in the **last 120 days** instead, which rarely leaves a single candidate — so it usually waits for you.

A receipt is then in one of four states: *processing* while OCR runs, *matched* once it is attached, *unmatched* when nothing clear was found, and *ocr failed* when the file could not be read at all. Only the first and the last are marked on the line — the list consists of unmatched receipts, so that state says nothing.

Matched ones drop out of the inbox and appear under **Attachments** on the transaction; what stays here still needs a decision from you. Once the list outgrows a screen, one number at the top says how many are waiting for you.

### Matching one by hand

Each receipt is one line — the file, the amount OCR read, its date, its size. Open one and it carries a dropdown of candidates — the transactions whose amount matches what OCR read, to the same two cents, taken from your five hundred most recent rows with transfers between your own accounts left out:

> Only transactions within 2 cents of this amount. You can search in the list.

When none of them matches, it says so rather than narrowing to nothing:

> No exact amount match found; showing recent transactions as fallback.

A search box inside that list finds a row that is not near the top. Choose one, press **Match**, and it is attached.

Above the list Balance also names the other amounts it read on the receipt, as small pills after the sentence that says what the match is on. The percentage beside each is that reading's score measured against the best of them, not a probability that the amount is right — it is a reading aid for you, not a second attempt at matching. The best reading itself is not repeated there: it is the amount on the line.

**Re-run OCR** appears on the *unmatched* and *ocr failed* ones, once the first pass has finished. It reads the same stored file again with the same reader, so press it after installing the OCR programs below, or after an update that changed how receipts are read — not as a second roll of the dice on an unchanged file. A photo you have since cropped or straightened has to be uploaded again.

**Delete** is offered in every state, and it is final:

> The file is removed from the server, so this cannot be undone.

The stored file is removed from disk along with its row, not just hidden. A receipt on the wrong transaction is a different matter: **Unlink** in the transaction's panel sends it back to this inbox.

### When the OCR programs are not installed

Reading a receipt needs two programs on the host: Tesseract for the text, and a PDF page renderer for pdfs. The section probes for both; when they are there it says so in one quiet line at the foot of the card, with their versions, and it speaks up when either is missing:

> OCR runtime is missing required dependencies.

It names which one is gone and prints the command that installs them, `make setup-system-deps`.

Without Tesseract every receipt arrives as *ocr failed*, with no amount and no date read; without the PDF renderer only the pdfs do. Uploading and matching by hand keep working throughout — the inbox becomes a filing job rather than an automatic one.

### Where the files live

They stay on this machine; no part of a receipt is sent anywhere. And they are not inside the nightly database snapshot — see [Backups](backups.md) for what a restore does and does not bring back.
