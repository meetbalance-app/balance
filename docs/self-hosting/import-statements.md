# Importing bank statements

Statement import is how transactions get into Balance without a PSD2 bank connection — the
path for banks Enable Banking doesn't cover, for history older than what your bank exposes over
PSD2, and for anyone outside the EU/EEA. It lives on the **Transactions** page: the upload
button in the table toolbar opens the import dialog (same place in the mobile app).

## What the import dialog can actually parse

The dialog's file picker offers exactly the formats its parser registry reads, and a gate
(`test_import_format_contract.py`) reads the picker's own list and posts a fixture of each
extension in it to the preflight, so the list cannot drift ahead of the parsers again:

| Format | Status |
|---|---|
| ING CSV export (`.csv`) | **Supported.** All three ING export layouts (payment, savings, foreign-currency). |
| ABN AMRO PDF statement (`.pdf`) | **Supported.** Parsed from the PDF text layer, with OCR fallback for scanned statements. |
| ICS credit-card PDF statement (`.pdf`) | **Supported** (#1552). Parsed from the PDF text layer. The statement names no account of the card, so the account is chosen or created in the review. |
| CAMT.053 (`.xml`) | **Supported** (#102). Any camt.053 namespace version Dutch banks issue; the account is resolved from the statement's own IBAN. Every remittance line and the additional text are read, so a card payment has its merchant, and a batch of payments is one row, marked as one in the review (#1963). |
| MT940 (`.sta`/`.mt940`/`.940`) | **Supported** (#102). An entry whose amount is not the SWIFT comma form is skipped and named in the review, never truncated (#100). A name or IBAN cut across the 65-character lines is read whole, and a direct debit's creditor ID is never taken for the counterparty's IBAN (#1963). |
| OFX and QFX (`.ofx`/`.qfx`) | **Supported** (#1796). OFX 1.x (SGML) and 2.x (XML), bank and credit-card statements; QFX, Quicken's download, reads as OFX. The account is linked by the statement's account number, or its IBAN where the number is one. The dialog only: the API's one-step route does not read it. |
| Other banks' CSVs (`.csv`) | **Supported by their column headers** (#1048). A header that names a date column (`Datum`, `Boekingsdatum`, `Date`, …) and an amount column (`Bedrag`, `Amount`, …) is enough; a direction column (`Af/Bij`, `Debit/Credit`) carries the sign; a debit and a credit column (`Debit`/`Credit`, `Paid out`/`Paid in`, `Money out`/`Money in`, `Bedrag af`/`Bedrag bij`) stand in for the amount column, and a row that fills both or neither is skipped and named (#1076), a zero in the unused one counting as empty (#2023); and `Naam`/`Tegenrekening`/`Omschrijving` fill the rest: Rabobank's `Tegenrekening IBAN/BBAN` and its `Omschrijving-1` to `-3`, joined, and a column of IBANs such as bunq's and ING's English `Counterparty` as the counterparty's account, never its name (#2023). Rabobank, SNS, ASN, Knab, Triodos and bunq exports, and ING's English one, read this way. A row whose date or amount cannot be read is skipped and named in the review. A CSV whose headers name neither is refused; choosing columns by hand is the mapping step of #1076. |

If your bank's CSV names its columns differently, the API endpoint below takes an explicit
`column_mapping`; converting the export to CAMT.053 or MT940, which most banks also offer, is
the other way in.

### Format notes

- **ING CSV:** use the CSV export from ING online banking unmodified — the parser recognises
  the standard header (the `Datum` / `Af Bij` columns) with `;` or `,` delimiters. Dates
  `YYYYMMDD`, Dutch number format, currency from the `Valuta` column where present (EUR
  otherwise).
- **ABN AMRO PDF:** download the official PDF statement. Text-layer PDFs are read from their
  text; scanned/photographed statements go through OCR (installed with Balance) first (scanned
  statements are OCR'd up to 24 pages, a page over 40 million pixels at 200 dpi, between A1 and A0 in size, at a lower resolution; text-layer PDFs have no page cap). Amounts are treated as
  EUR. The PDF prints booking dates as day and month; the year comes from its header ("Datum
  afschrift"), and a row in a month after the header's is from the year before (a January
  statement's December rows). Without that header Balance assumes a year and says once, in the
  file's summary, which year it assumed. The header's previous and new balance and its totals out
  and in are checked against the rows read: the summary says the rows add up, or which total they
  miss and by how much.
- **ICS credit-card PDF** (International Card Services, #1552): download the monthly statement
  PDF. Each row keeps both of its dates: the day of the purchase goes to `transaction_date`, the
  day ICS booked it to `booking_date`. The year comes from the statement date in the header, and a
  row in a month after the header's is from the year before (a January statement's December
  rows). "Af" is money out on the card, "Bij" money in. A purchase in another currency counts in
  euros as ICS booked it; the foreign amount and the rate stay in the row's description, and
  nothing is converted. The header's totals are read beside the rows as a check that the whole
  file was read, and the review's summary says whether the rows add up to them, or which total
  they miss and by how much. The first IBAN on the statement is ICS's own account and is never
  taken for the card's; the rows of every card on one statement go to the one account chosen.
- **OFX and QFX** (#1796): the download most banks outside Europe offer, often labelled OFX,
  Money or Quicken (Web Connect). Per entry: the posted day as the bank wrote it (its time zone
  is not applied), the signed amount, the statement's currency or the entry's own `<CURRENCY>`,
  the payee (`NAME`), the memo as the description, the other account where it is an IBAN, and the
  day of the purchase (`DTUSER`) beside the booking day. An amount has a point before its cents,
  or a comma as some banks write it; a comma before exactly three digits reads two ways, and that
  entry is skipped and named in the review. The bank's own id for an entry (`FITID`) is its
  re-import key, so a later download of the same month with reworded payees is recognised line by
  line. An entry that corrects an earlier one (`CORRECTACTION`) is skipped and named rather than
  booked as a payment of its own. Several statements for one account join into one review; a
  file with statements for two accounts is refused, as a CAMT.053, MT940 or CSV file is. A credit
  card's statement makes the account created from it a card. The ledger balance (`LEDGERBAL`) is
  read as the statement's closing balance, but nothing checks the rows against it yet: an OFX
  statement states no opening balance or totals to check it with. The available balance, pending
  transactions and investment statements are not read.
- Files are capped at 5 MB each; you can drop several files in one batch.

## How an import runs

1. **Preview (nothing is written):** each file is parsed and shown as a review table — every
   row with its date, amount and description, "To check" with the field in words where the
   reader could not read a field of that row for certain (in or out taken from the description,
   a booking line of no kind it knows, a year a card payment moved), and the raw source line it
   came from. What holds for the whole file — a year the file does not give, the statement's own
   totals — is said once, in the file's summary. The "To check" chip shows just those rows.
2. **Account link:** Balance reads the account IBAN from the file (or its name) and auto-links
   an existing account if one matches. Otherwise, pick an account or create a **manual
   account** on the spot, under the detected IBAN, or under a number you type when the file names
   none (at least eight characters, the account form's floor). Import never invents an account
   silently.
3. **Commit:** the selected rows are written to the chosen account, then the normal machinery
   runs over them — rule-based categorisation and internal-transfer (Kruispost) detection.

## Duplicate protection — three layers

- **Same file again:** fully idempotent. Re-importing a file you already imported writes
  nothing (rows get deterministic IDs; existing ones are skipped and reported). After an undo
  (below), importing the same file again brings its rows back.
- **Overlapping exports** (the same transaction in two different files, or one the bank link
  already brought): rows that look like a transaction the account already holds from another
  source — the same amount in the same currency, a booking date within two days, the same
  counterparty — are flagged "Potential duplicate" and start unticked. A row you tick anyway is
  written, and each one the server recognises as a copy is hidden at once behind the transaction
  that was there, reversibly: the done panel counts them, **Show them under Hidden** opens the
  list, and a row put back from there stands as a transaction of its own.
- **Overlap with a synced account:** rows dated between the first and the last day the bank link
  delivered for that account are unchecked by default with a warning banner, but *can* be ticked
  and imported — for the rare case where a sync genuinely missed something. Rows typed by hand or
  imported earlier do not count, so an account that was never linked has no such window.

When the ticked rows include a potential duplicate or a row inside that window, **Import** first
says how many and offers **Import anyway**, **Import only the others** or **Back**.

## Balances, undo and the demo

- **The balance of the account you import into does not move.** Imported rows feed history —
  cashflow, categories, reports — but that account's displayed balance stays whatever sync or
  manual entry set. A manual account created in the dialog has no balance until you state one on
  its account card; until then its figures show a dash.
- **A transfer to an account you keep by hand moves that account.** An imported row that the
  transfer matcher reads as money between this account and one of your own accounts kept by hand
  (a savings pot, say) moves the hand-kept account's balance, as a synced row does — but only
  when the row is dated on or after the day you last stated that balance (the day you made the
  account, if you never did), so a statement already counted in the figure you typed is not
  counted twice. A hand-kept card is never moved this way. Undoing the import gives the move
  back, unless a balance you stated since already counts it.
- **Every import can be undone.** The done panel ends with **Undo this import**: the rows the
  import wrote leave the list and every figure, the way a merged duplicate does. Nothing is
  deleted. A row you have worked on since — a category you chose, a note, a tag, a split, an
  attachment — stays and is counted, and so does a row that another source's copy of the same
  transaction is hidden behind. **Undo** on the bar that follows puts the rows back; later, the
  Hidden tab of *Possible duplicate transactions* lists them per import and puts them back. An
  earlier import is undone through the API: `GET /api/v1/transactions/import/runs` lists the
  imports with their ids, and `POST /api/v1/transactions/import/runs/{id}/undo` undoes one. Rows
  imported by a version from before 21 September 2026 belong to no listed import and are not
  undone this way.
- **A forced re-sync with "clear" is not an undo.** After a copy of the database, it deletes only
  the rows the bank sent, from the day the reload starts, that you have not edited, and fetches
  again what the bank still serves. Imported and hand-typed rows stay, also when they are older
  than the bank's window.
- **Demo instances can preview but not commit** imports.

## The API-only endpoint (generic CSV, CAMT.053, MT940)

For a generic CSV — and for CAMT.053 and MT940 without the review — the backend ships a separate one-step import
endpoint, `POST /api/v1/transactions/import` — real and tested, but wired to no UI, so using it
means `curl` with authentication on the box. It handles generic CSV (with header aliases and a
preview mode at `/import/preview`), CAMT.053 XML and MT940 (`.sta`/`.940`, currency taken from
the statement's balance tags), runs the same categorisation and
transfer detection afterwards, and caps a file at 10,000 rows and 5 MB. A CSV's dates such as
`09/10/2026` are read in one order per file, as in the dialog: a day above 12 in one of them
decides, else your installation's country; send `date_order` (`dmy` or `mdy`) to say it yourself.
Where neither decides (the file does not say, and the country writes the year first), the route
answers 422 with a sentence that asks for `date_order` rather than read every date day first. It
writes in one step:
the preview route reports the format and, for a CSV, the columns it recognised and the first
three rows, never the review of every row the dialog gives, and there is no PSD2-window guard.
Its duplicate protection is otherwise the dialog's: a line already imported is skipped by its id
or its source-line key, and a row that is probably one the account already holds from another
source is written and hidden as its duplicate (`marked_duplicate` in the response). Every run is
stamped like a dialog import (`import_run_id` in the response), so it can be undone the same
way. OFX and QFX go through the dialog only. If that trade-off is acceptable to you: the
parameters are in the API reference at `/api/scalar` on your instance (sign in first — the
reference and the API accept your session, or the machine `API_TOKEN` as a Bearer token).
Otherwise stick to the dialog formats.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| "Balance cannot read this kind of file. Export the statement from your bank as CSV, CAMT.053, MT940, OFX or QFX; from ABN AMRO or ICS, the PDF statement works too." | The file is none of the formats in the support table above. The browser console shows the server's sentence, "Unsupported bank statement format. No parser matched the input." |
| "This OFX or QFX file is cut short, damaged, or holds no bank or card statement. Download it from your bank once more and import the new file." | The OFX or QFX file is cut short, damaged, or holds no bank or card statement (an investment statement is not read). The server's sentence, which starts "The OFX file …" or "The OFX statement …" in the browser console, says which. Download it again. |
| "No transactions were found in this ABN AMRO file. Import the PDF statement itself, or the bank's own export of your transactions." | The file mentions ABN AMRO but no transaction lines were found (the browser console shows the server's sentence, "No ABN AMRO transaction rows detected in file.") — usually a CAMT/MT940 file being misdetected, or a PDF with an unusable text layer *and* failed OCR. |
| A `.txt` file does nothing when dropped | The picker silently ignores extensions it doesn't accept. ABN AMRO import expects the PDF statement itself. |
| "The text-recognition programs that read a scanned statement are missing on this server. Run the installer again to add them." | The OCR tools (Tesseract/Poppler) are missing — the installer normally provides them; re-run it. The server's sentence in the browser console, "Missing OCR runtime dependencies for PDF import", names the missing ones. |
| "The demo does not import files. Your own installation of Balance does." | By design in the demo itself (port 3001), whose server answers "Import is not available in demo mode." Your own installation imports with demo mode on. |
| Rows you ticked are not in the list after the import | Balance recognised them as copies of transactions the account already had from another source and hid them behind those. The done panel counts them, and **Show them under Hidden** opens them, where each can be put back (see above). A row marked *Already imported* cannot be ticked at all. |

## Further reading

- [enable-banking.md](enable-banking.md) — the PSD2 sync path, if your bank is covered
- [first-run.md](first-run.md) — where import fits in initial setup
- [backup-and-recovery.md](backup-and-recovery.md) — imported data lives in the same database
  and the same backups
