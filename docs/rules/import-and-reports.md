# Bank-statement import & reports/PDF

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

### Bank statement import (manual / non-PSD2)

For banks without Enable Banking, or migration. Two paths, both ending in
`match_internal_transfers` + `recategorize_all` (`_finalize_import`). The re-sort takes the rows the
import wrote and every row the match wrote since it started (`account_rematch.changed_since`, the
rematch's window): a synced leg the match paired with an imported row was marked a transfer and kept
its category, Uncategorized, until a full re-sort (#1971).

**A statement is known by its first bytes (#2030, ASVS V5.2.2).** Before any reader runs,
`api/upload_content.py` refuses with 415 and a sentence what is neither a PDF (`%PDF-` within the
first 1024 bytes, where poppler looks: a script-made PDF may open with a line break) nor text —
no NUL byte in the first 8000 bytes, no image signature, and no web page by the tags a browser
sniffs as one — and a file named or sent as a PDF whose bytes are not one: the reader picks its PDF
path by name or type too (`bank_statement_import._looks_like_pdf`), so a portal's "session expired"
page saved as `statement.pdf` went to `pdftotext` and OCR. The dialog's routes (preflight, commit,
the task) and the two keying routes take both; the one-step route and its preview take text only
(`refuse_unless_text`). `test_an_upload_is_known_by_its_first_bytes.py` holds every upload route.
The web-page check looks at the first tag after any leading comment, `<?...?>` or doctype, and
knows `<svg`, `<meta`, `<img` and `<link` too (#2113): an SVG behind its doctype, or a page that
opens with `<meta charset>`, passed as text; CAMT and OFX 2 behind their `<?xml?>` still pass
(`test_a_web_page_behind_its_prologue_is_refused.py`). It steps over each prologue both as an HTML
reader ends it (`<!-->`, `--!>`, `<?x>` and a doctype at its first `>`) and as an XML reader does
(past a `>` in a quoted literal, and past a comment or `<?…?>` in a doctype's internal subset with
a `]` or a quote inside, #2165), and a page behind either reading is a page; a prologue whose end
lies past the 8000 bytes it reads counts as one too, and a tag's name ends at a `/` as well
(#2153: `<svg/onload=…>` and `<!--><html>` passed as text). That holds for each reading on its own
(#2165): a doctype, `<?…>` or comment whose HTML reading ended inside the window passed even when
its XML reading's end lay past it.
**A CSV saved as UTF-16 is text (#2119):** behind its byte order mark (Excel's "Unicode text")
the check judges the text it decodes to, NUL bytes and web page tags alike, and a unit that
decodes to no character is not text (#2153: binary behind the mark passed as text); and
`statement_text.decode_statement` reads it as UTF-16 before it tries UTF-8 and Windows-1252; it
was refused as not text. UTF-16 without its mark, and UTF-32, are still refused. The pension (UPO)
import passes the same check but reads UTF-8 only, so a UTF-16 file is its `upo.unreadable`.

1. **One-step** `POST /transactions/import` (`endpoints/transactions.py::import_transactions`):
   generic delimited CSV (sniffs `,`/`;`/tab), CAMT.053 XML, MT940. **The CAMT.053 and MT940
   parsers are the service layer's since #102** (`services/statement_formats.py`: `parse_camt053`,
   `parse_mt940` as functions of text returning `BankStatementTransaction`, `is_camt053`,
   `is_mt940`, `count_camt053_entries`, the MT940 amount guard); the route adapts their rows through
   `statement_rows_to_transactions`, which keeps the route's ids (`imp_<sha>` of the CAMT
   `NtryRef` where the bank issued one, else the content hash — for MT940 over the details alone,
   `key_description`) and its re-import keys (`raw_line` = `camt_entry_source` /
   `mt940_entry_source`) exactly as before, so a second import of a file imported before the lift
   is still a no-op; `test_camt053_and_mt940_are_one_parser.py` holds the two side by side and
   writes the ids down. **A reused `NtryRef` is another booking (#2825, IMP-2):** a bank may number
   its entries per statement or write a placeholder (`NOTPROVIDED`), so where the ledger already
   holds a CAMT id under another booking day or amount, the route keys the new entry on its day
   and amount too (`_rekey_reused_entry_references`); the same file imported again still finds
   its rows. CSV headers map via
   `_IMPORT_HEADER_ALIASES` (NL+EN per field). **A column of IBANs is never the name (#2023):**
   a name column whose filled cells are all IBANs, check digits held (bunq's and ING's English `Counterparty`, which
   stand before `Name` and `Name / Description`) is the counterparty's IBAN where no column is
   headed so, and the name is the first name column holding anything else, a bare `Name` or `Naam`
   only after one that names the counterparty (KBC heads the account holder `Naam` and the
   counterparty `Naam tegenpartij`, #2825 IMP-1)
   (`bank_importers.with_the_counterparty_columns`, which both routes call over the file's rows); a
   column of names headed `Counterparty` stays the name, as does a name in an IBAN's shape such as
   `AH 1234 Amsterdam`, whose check digits do not hold. Rabobank's `Tegenrekening IBAN/BBAN` is the
   IBAN and its `Omschrijving-1` to `-3` are one description, joined by a space; ING's English
   `Notifications` is the description. The re-import key is the cells and does not move; the ids,
   made of the name, IBAN and description, do for such rows, so a row written before the key (#849)
   and never stamped is known only to the same-booking check, which compares names where one side
   has no IBAN: `scripts.stamp_source_line_hashes` keys such rows first. A `direction` column (`Af Bij`, `Debit/Credit`,
   `CreditDebet`) supplies the sign when the amount is an unsigned magnitude, by the dialog's rule
   (`direction_is_debit`, #1962). **A debit and a credit column
   stand in for the amount column (#1076, F96):** `Debit`/`Credit`, `Debit Amount`/`Credit Amount`,
   `Paid out`/`Paid in`, `Money out`/`Money in`, `Bedrag af`/`Bedrag bij` (Capital One, Citi,
   Lloyds and Halifax, Nationwide, Dutch spreadsheets), never the bare `Af` and `Bij`, which are
   the values of ING's direction column. `bank_importers.debit_credit_amount` reads them for this
   route and for the dialog's generic reader alike, as a `Decimal` by the shared rule that each
   hands on through `to_float_for_unconverted`: the column gives the sign whatever the cell
   says (Citi writes a payment in Credit as `-250.00`), and a row with both cells empty or both
   filled is an error or a skipped row, never a guess; a zero beside an amount is the column the
   row does not use, an empty cell (#2023), and two zeros are still refused. An amount column, where a file has one
   beside the pair (Monzo), wins; the raw line, and with it the re-import key, is every cell as
   before. A pair headed in euros (`Bedrag af (EUR)`, `Debit (EUR)`) names the euro, as the one
   column does. `Transaction Date` is the date only beside the pair and where no other date
   column stands (`bank_importers.with_the_pairs_date`, which both routes call; Capital One,
   Lloyds): beside one amount column it would let in a file refused before whose amount may be
   unsigned beside a direction column no alias names, so Chase's card download stays refused.
   `Transaction Description` is a description header (Lloyds, Halifax). Pinned by
   `test_a_csv_with_debit_and_credit_columns.py`, header shapes from export guides, rows invented.
   Not read yet, outside F96: a file with lines above its header (Nationwide, Bank of America), a
   `£` before an amount, a date written `14 May 2026`, and `Amount (GBP)` (Starling).
   A date is read by the generic reader's `parse_generic_date` (`YYYYMMDD` included) in one order per file, below, and every amount — the ING reader, the ABN AMRO text reader, another bank's CSV,
   this route and the pension (UPO) import — goes through ONE rule,
   `bank_importers.parse_statement_amount` (#1348, the owner's ruling): in a Dutch statement
   "1.234" is 1234; where the format is not known a separator before exactly three digits reads
   two ways and the row is refused with a sentence (`AmbiguousAmount`), never guessed. Idempotent
   via a deterministic id.
   **Every statement reader reads an amount's text as a `Decimal` (#1848, plan #1811):** the
   shared rule (`parse_statement_amount_exact`), CAMT.053 (`_camt053_amount`), MT940 (the
   library's own `Decimal`, kept by `_mt940_amount`), OFX and QFX (`_amount_exact`), the receipt
   reader (`_parse_amount_token_exact`) and SimpleFIN's balance (`read_amount_exact`) read through
   the money core (`decimal_from_text`, `decimal_from_json`), never through `float()`. Since
   #1852 (PR1) the import readers hand that `Decimal` on — the parsed rows, their totals and
   balances, the receipt's amount and candidates — and the float is made once, where an exact
   amount meets a column still `Float`: the ledger row and the import's id
   (`statement_rows_to_transactions` and the statement import route), the receipt's
   `extracted_amount` (`receipt_ocr`), a key's `.2f` text
   (`source_line.key_amount_text`). Each goes through `money.to_float_for_unconverted`, so the
   stored float is the one `float()` of the same text gave, which
   `test_readers_read_amounts_exactly.py` holds per reader, before and after, on the same inputs.
   A receipt token with more than two decimals ("1.234,567") is put on the cent grid from that
   float, as `round(…, 2)` did. Since #1852 (PR3b) the receipt's match query makes no float: it
   reads the payment's `amount_minor` through `transaction_search.amount_within`, at each
   currency's own decimals. SimpleFIN's balance and the sync's readers still hand a float. Two things `float()` read are refused now,
   because no statement writes them and they read as a figure nobody wrote: an underscore between
   digits ("1_000" was a thousand) and the digits of another script. NaN and infinity stay
   refused, and a magnitude past what a float holds is refused where the reader reads it
   (`within_float_range`, #1852), so the row is skipped with its sentence and never fails the
   import at the writer. A magnitude below the least float ("1E-999999999") comes back as the zero
   with its sign that `float()` made of it, before anything reads it exactly: an exact read builds
   a power of ten with as many digits as the exponent and held the backend for minutes.
   The receipt reader reads one decimal as tens of cents (#1861): a separator followed by one or
   two digits is the decimal mark, by three a thousands group, so "12,3" is 12.30 and "0.1" 0.10
   where they read as 123 and 1; a single decimal does not rank as a printed two-decimal amount.
   **The ABN AMRO reader and the UPO import joined it with #1576.** The ABN AMRO reader reads as a
   Dutch statement and repairs no OCR'd figure: "2.50,0" is 250 as printed, where it guessed
   2.500, and the header's totals (#1544) are where a misread shows. A booking line whose amount
   the rule refuses is skipped with a sentence (`line N: …`: the rule's own for a figure that
   reads two ways, "the amount could not be read" for any other, such as a magnitude no float
   holds, never the figure itself), never given the amount of a later line, and the lines under it
   read as under any booking line that carried its amount. The UPO import
   (`endpoints/investments.py::upo_import`) does not know its file's format (`dutch=False`), so
   "1.234,56" and "1234.56" both read, and an amount or an expected payout the rule cannot read
   refuses the file with a 422; the payout used to be dropped without a word. The rule refuses
   infinity and not-a-number too, which `float()` stored: this import builds its rows without the
   write schemas, whose money is finite since #1624. Every refusal of a file carries a code beside
   its English sentence (#1641) — `upo.too_large` (a 413), `upo.unreadable`, `upo.empty`,
   `upo.columns_missing`, `upo.date_invalid`, `upo.amount_ambiguous` (the capital or the payout),
   `upo.amount_invalid` (the capital) and `upo.payout_invalid`, and for a figure with more decimals
   than its currency has `upo.amount_off_grid` (the capital, in the holding's currency) and
   `upo.payout_off_grid` (the payout, in the base) — and the pension row shows a sentence of its own
   for each: nine share a 422, so the status cannot tell them apart. A holding
   that is gone stays a plain 404 and the row shows the general line. A good import answers with
   the snapshots it wrote, and the row counts them. **A row shorter than the header** (#1775: the
   csv module fills the cells it lacks with None, and `.strip()` on it answered 500) is refused
   under the code of the column it lacks — `upo.date_invalid`, `upo.amount_invalid` or
   `upo.payout_invalid` — so the page names that column. **A date the file names twice** reads as
   its last row (#1775), capital and payout, as if the earlier row were not in the file: the route
   overwrites the snapshot a date holds, and row by row the second row deleted the first row's
   snapshot and then answered it (500). Every row is read and checked before one is written.
   **Non-conformant MT940 amounts are rejected — settled (issue #100, 2026-07-24):** SWIFT
   mandates digits with a comma decimal separator and at most two fraction digits, so any
   `:61:` amount outside that form (`10.50`, `10.5`, `1.234,56`, `1,234.56`, …) is dropped
   as a visible skipped row for a human to read; it is never inferred/repaired. Detection
   matches the ACCEPTED form and rejects the complement (widened 2026-07-25 after a review
   found shape-matching missed `10.5` and thousands-separator styles), so an unanticipated
   separator style fails closed instead of truncating silently. An entry is found as the library
   finds one (#2947): a `:61A:` sub-tag, and a tag whose ":" stands alone on the line before (empty,
   space and "-" lines between), are entries too. And it is judged as the library reads it, with the
   library's own pattern: what stands where it reads the amount must be that amount (it reads 15
   characters, the comma included), and an entry without a type code behind the amount, which the
   library merges with the next entry (the earlier amount overwritten, no row reported), is skipped
   the same way, as is an entry longer than 2,048 characters (SWIFT's is about 100; the library's
   pattern backtracks over a long one, `_MT940_ENTRY_MOST_CHARACTERS`); one its pattern cannot read
   refuses the file, as the library would, before it reads a tag. Before the library reads a tag, `parse_mt940` refuses (422) a file with more than
   100,000 tags, or more than 64 `:86:`/`:NS:` tags to one entry (`_MT940_MOST_TAGS`,
   `_MT940_MOST_DETAIL_TAGS`): the library copies an entry's whole details for each one it adds, and a
   5 MB file of `:86:` lines to one entry took 65 s before.
2. **Two-step preflight/commit** `POST /transactions/import/bank/{preflight,commit}`
   (`bank_statement_import.py`) — the check is the **frontend dialog**'s (`import-transactions-dialog.tsx`).
   **The dialog commits as a task on the server (#1541):** `POST /transactions/import/bank/start`
   takes every reviewed file at once with a `plan_json` (per file, in order: `target_account_id`,
   `selected_tokens`), answers 202 with the `import` task, and `services/import_task.py` imports
   the files one after another through the commit route's own `_commit_bank_statement` — so the
   check, the ticked rows, the duplicate marks, the run stamp an undo reads (#1041) and the
   `import.committed` row per file are the commit's. The phases are `read`, `save`, `link`,
   `sort`; the counter is in rows (the chosen rows of the files saved, out of all chosen). The
   bytes wait in `<data dir>/import-uploads/<batch>/<n>` (mode 0600, named by position), under the
   same 5 MB cap per file, and the batch goes when the task ends, done or failed; a batch a stopped
   process left is cleared when the next import is parked, or by `erase_instance.py` (#2022). A file that fails ends the task and
   writes `import.failed` (the file's name and the redacted reason, never an amount or a row). One
   import at a time: a second start is a 409. `/import/bank/commit` stays for scripts, as the
   synchronous task routes do (`test_the_import_is_a_task_on_the_server.py`).
   **A file no reader takes is named, never dropped (#1971):** `import-file-support.isImportFile`
   (an accepted extension or type; Excel's `application/vnd.ms-excel` is not one, so an `.xls`
   no longer comes in by its type to be refused by the server, while a Windows CSV of that type
   comes in by its name) decides per picked or dropped file, and one it refuses stands in the
   batch as an error item with `import.fileUnsupported`, never sent to the preflight. A drop of
   another kind did nothing at all.
   **Pasted rows take the same two routes (#1076, F17):** the dialog sends what the reader pastes
   in its setup step as a `text/plain` file of its own, untrimmed — a table copied with an empty
   first column starts every line with a tab — so the check and the commit read the same bytes and
   neither route knows the rows were pasted. A web page or a spreadsheet copies TAB-separated: the
   generic reader sniffed tabs already, the ING reader takes the separator its header uses most,
   and the ABN AMRO text reader declines a text whose first line is a generic header, as it already
   declined an ING export (`test_pasted_rows_through_the_dialog.py`).
   **A CSV's two-way dates are read in ONE order per file (#1831):** the generic reader read
   `09/10/2026` day first row by row and fell through to month first only on a second number above
   12, so an American file held September and October at once. `bank_importers.csv_date_reading`
   now decides once, over every date of two numbers and a year apart by `/` or `-`: the reader's
   answer (`date_order`, `dmy`/`mdy`) first, then the file (a first number above 12 is day first, a
   second one month first, and both at once decide nothing), then the installation's country
   (`core/region.date_order`: the month-first set of countries from CLDR's short date, and `None` for a
   country that writes the year first), and else day first with `decided_by="none"`. A date that
   does not fit the order is skipped and said, never turned round; a date with dots stays day
   first, and ISO and `yyyymmdd` read one way. The preflight returns it as `date_reading` (order,
   `decided_by`, the first two-way date and its two readings); the dialog asks where the file did
   not decide — the country's answer checked, and with `none` nothing checked and Import disabled
   until answered — and runs the check again with `date_order`. The answer rides along to
   `/import/bank/commit` (`date_order`) and `/import/bank/start` (`plan_json[].date_order`), so the
   commit reads the rows as the review did and finds its tokens
   (`test_a_csv_date_reads_as_its_file_writes_it.py`, `import-date-order.test.tsx`). **The other
   routes read the dates the same way (#1864):** the one-step route decides its CSV's order with
   `csv_date_reading` too and reads each row with `parse_generic_date`; it has no review to ask in,
   so it takes the answer as an optional `date_order` form field, and where nothing decides (the
   file does not say and the country writes the year first) it answers 422 with a sentence that
   asks for `date_order` (#1866), where it read every date day first. The keys routes
   (`/import/keys/plan`, `/import/keys`) take `date_order` and hand it to the check they run
   (`test_the_other_import_routes_read_the_files_dates.py`), and the plan answers how it read the
   dates (`date_reading`, the preview's shape, #1866): the keys screen asks the preview's question
   (`import-date-order-question.tsx`, the one component both screens use), asks for the plan again
   in the order chosen, sends the plan's order with the write, and offers no write while nothing
   decided (`test_the_import_routes_ask_the_date_order.py`, `old-import-keys.test.tsx`). The write
   route holds that line itself (#1869): where nothing decides and no `date_order` came, it answers
   the one-step route's 422 before it copies the database or writes a key, where it keyed the rows
   a day-first reading matched.
   Runs bank-specific parsers, auto-links the account by IBAN, flags duplicates/PSD2-window.
   **The PSD2 window is what the sync delivered (#1457):** the first and the last booking date of
   the account's rows that were neither typed by hand (`manual_`) nor imported by either route
   (`imp_`, which covers `imp_stmt_`); a statement row between them arrives unticked, and an
   account the sync never wrote to has no window. It used to open at the oldest row that was not
   a statement row and never close, so one hand-typed row flagged every later statement row,
   linked account or not (`test_import_psd2_window.py`). **A year the header states is read, not
   guessed:** the ABN AMRO text parser dates a day-and-month row from the "Datum afschrift" date
   at full certainty, beside the label or, as `pdftotext -layout` prints a real statement, on the
   line under it in the label's columns (#1542). As the ICS reader does, a month after the
   header's month is the year before (#1575): a January statement that opens on a 31 December row
   dates it in December of the year before, where the month rollback, which needs a row above to
   see the month rise, left it a year after its statement. The rollback runs only where the header
   states no date. A card payment's own stamp (`dd.mm.yy/hh.mm`)
   states the year as well: a row it dates is never guessed, and where it puts the booking in
   another year than the derived one it wins, with `date_year_from_card_payment`. A year from
   anywhere else (a loose `20xx` in the text, or the current year) is `date_year_guessed`, 0.5 on
   the date and 0.875 on the row. That number is the reader's certainty about the FILE, never
   stored and never the category's, and since #1544 the dialog shows it nowhere: on a real
   statement it was one number on every row. A row says "To check" with the field of THAT row the
   parser could not read for certain (the dialog's map from warning code to field: the date where
   a card payment moved the year, in or out where the sign came from the description, the
   description where the booking line is no kind the parser knows, `description_kind_unknown`);
   a year the file does not state is said once, in the file's summary; the filter is "To check";
   and every warning code is still a sentence in the row's details (a code the dialog does not
   know shows as it came). **The statement's own totals are the check on the whole file
   (#1544):** the ABN AMRO header states the previous and new balance and the totals out and in
   ("Vorig saldo", "Nieuw saldo", "Totaal afgeschreven", "Totaal bijgeschreven"), labels over
   amounts in the labels' columns, and the reader fills `ParsedBankStatement.totals` with them as
   the ICS reader does (below); all four or none. The preflight reads each figure once onto the
   grid of the statement's currency from its float (the readers hand it exact since #1852; a figure
   with more digits than a JSON number carries would otherwise reach the wire, and a sum of the
   rows past what a double holds is no figure, so the check is left out) and names each stated
   figure the rows miss (the total out, the total in, and the opening balance moved by the rows
   against the closing one) and by how much, compared exactly, to the smallest unit of the currency
   (#1849, `_statement_totals`); `adds_up` is no miss. It answers it as `totals`, null for a file
   that states none (CSV, CAMT.053, MT940, or a PDF whose four totals
   were not all read), and the summary says the rows add up, or which figure they miss and by how
   much; the dialog adds nothing up itself. Measured on the owner's statement (89 rows) and his
   two ICS statements (13 and 9 rows): the totals read and the check holds on all three, and no
   row has a field to check.
   **A PDF row's description is the payment's own text (#1543):** the ABN AMRO text parser reads
   the details under a booking as labelled fields, each one string the statement prints in lines
   of 32 characters, cut inside a word as often as between two, and joins a field's lines by where
   the cut fell. The description is the first of "Omschrijving:", "Naam:", the first line under the
   booking without its interest date and card number, and the booking line itself, skipping any
   that carries an amount (the owner's order of 25 September 2026; on his statement 33, 25, 29 and
   2 of 89 rows). A cash withdrawal keeps its booking line: its first line is where the machine
   stood, and the "GEA" is what files it as cash. The kind of booking ("SEPA iDEAL") was every
   row's description until then, and it still feeds the sign hint and the description score. The
   counterparty is the "Naam:", else a card payment's shop, else the bank on its own cost and
   interest lines, and the IBAN is any country's whose check digits hold. A new description or
   name moves a row's id, never its re-import key; a row written before the key existed has none
   and comes back as "Potential duplicate" (below).
   **A row is signed by its column only where the text has columns (#1619):** the ABN AMRO text
   reader finds the credit column from the "Boekdatum … Bedrag bij (credit)" header and reads a row
   whose line reaches it as money in. `pdftotext -layout` sets that header out by position; OCR and
   the dialog's paste box put one space between its labels and between a row's words, so where a
   line ended said how long its words were: a salary on a short line was money out and a direct
   debit on a long one money in, at full certainty. A header with no run of two spaces between
   "Boekdatum" and "Bedrag bij" signs no row by its column: a row under it takes its sign from the
   statement's own marker ("AF", "BIJ"), else from the description. Every sign that neither the
   column nor such a marker states carries `sign_inferred_from_description` (the dialog's "To
   check: in or out") whichever way it went; a row whose description named no debit used to be
   money in without a word (`test_statement_sign_without_columns.py`).
   **The re-import key comes first (#794):** every parser hands over the row's raw source
   (`BankStatementTransaction.raw_line` — the whole block for a statement, every cell for a
   CSV row), and `services/source_line.py` hashes it with the account, date and amount into
   `transactions.source_line_hash`, unique per account where present. A row this account already
   carries under that hash is `already_imported`: skipped on commit, un-tickable in the dialog,
   decided before and instead of the 0.74 name comparison — because a parser release moves every
   parsed field at once while the line in the file stays (measured: 1,519 rows through both
   older defences on one tester's ledger). The one-step routes set the same key from a
   `SourceLineKeyer` (CSV: the cells; MT940: the entry's fields; CAMT: `NtryRef` or the entry
   XML) and refuse known keys via `drop_already_imported`. A name-suspect the reader ticks on
   purpose is imported (until #794 the commit dropped it silently), and since #1455 it is hidden
   at once as a duplicate when the server's own check agrees, below.
   **The key protects a row from the moment it is written and no earlier.** Rows imported before
   #849 carry none (measured 10 September 2026: 9,549 statement rows on the maintainer's ledger,
   nought keyed), and `scripts.stamp_source_line_hashes` (#971) keys them from the original
   statement file — matching on date, amount and order, never on a parsed field, and refusing any
   (date, amount) group where the file and the ledger hold different numbers of rows. A ledger
   rebuilt from scratch through the current import is keyed from its first row; a restored backup
   keeps whatever unkeyed rows it had. What neither the key nor the script can see is a poppler
   upgrade moving `pdftotext`'s layout on one install — the rows keep the old hashes and the next
   import of the same PDF mints new ones; since #1455 the import's second level recognises such a
   line as it arrives, and a pair of that kind written before it stays on the duplicates screen.
   The double-import repair is the way back from a statement imported twice —
   the band on the duplicates screen or `scripts.undo_duplicate_import`, one decision in
   `services/duplicate_import.py` (#847): every pair of `duplicate_pairs.same_movement` uncapped,
   scanned as its two `OR`-free halves (`same_movement_halves`; 0.33 s on 50k rows where the
   single `OR` took 53 s) in a background task at start and after every import, merge, unmerge and
   repair, never on a request; rows that arrived together are no re-import, by the screen's one
   definition (`duplicate_suspects.arrived_together`, #1964: two bank ids, one import run, one
   unstamped moment), and neither are two rows that each carry a source-line key, which the later
   import read apart (a fuller export's second equal payment beside the first, #1964), a copy
   hidden behind either row answering for that row, whoever hid it (this repair, the import of
   #1455, a merge by hand), so a fuller export keyed after an unkeyed first file keeps its second
   payment; two unkeyed rows have nothing to tell them apart, so a fuller export imported before
   #849 can still lose its second payment to the repair; the copy carrying the reader's work
   survives (their own name for the counterparty and a row left out of the totals count since
   #1964) and takes over a hidden copy's label, exclusion and receipts, its own values standing,
   which the undo takes back; the survivor takes the parsed name; cash rows and
   disagreeing clusters are left visible and named; a hidden copy that moved a hand-kept balance
   gives the move back and the undo puts it back (`transfer_matcher.reverse_manual_balance`,
   #1566; a run recorded before that took none back, and its undo puts none back), and either
   refuses whole, before the record is written or spent, when a row's move would take a hand-kept
   loan above zero (#1952: 422 `loan.in_credit` from the route, the sentence and exit 1 from the
   command line, `duplicate_import.LoanWouldBeInCredit`); backup first
   (`take_repair_backup`, the online
   backup API since the app runs it under WAL; a database it cannot copy whole, busy or unreadable,
   is refused rather than copied bare without its log, and the route answers 409, #1984); one run record (`undo_duplicate_import.json` in the
   manual-backups directory) that either side's undo reads and spends.
   **Every import is stamped and can be undone from the app (#1041, owner's decision of 20
   September 2026, form A):** `import_runs` (migration `6b1e9d0c4f27`, expand-only: the table and
   `transactions.import_run_id` with its index) is one row per import — moment, file name,
   account, format, count; never an amount, never a counterparty — written by
   `services/import_runs.stamp_import_run` at the four places an import finalises (the reviewed
   commit, CAMT.053, MT940, CSV), in the same transaction as the rows; the results carry
   `import_run_id`. Just before it, at the same four places, `sync_service.fill_listing_gaps`
   takes the days the rows cover off the account's stored listing gaps (#1988, `enable-banking.md`);
   an undo does not put a gap back. `POST /transactions/import/runs/{id}/undo` (`endpoints/transactions.py`)
   hides the run's rows in ADR-0013's form with each row its own survivor (#1234's shape), keeps
   and counts every row `duplicate_import.carries_work` says the reader touched (`kept_edited`)
   and every row a duplicate from outside the run is hidden behind (`kept_linked`, #1577: a later
   sync or import marked its own copy of the booking so, and hiding this row too would hide the
   booking; a row of an import since undone does not hold it), counts the already hidden, answers
   `hidden_ids` so the dialog's Undo bar can `unmerge` them,
   and is idempotent. Each row it hides takes the steps of hiding one row (#1725): the loan check
   (`_refuse_lifting_a_loan`, row by row, so a refusal — 422 `loan.in_credit`, which the dialog
   says on its bar — leaves the whole undo unwritten) and `_unlink_transfer_pair`, because a link
   the matcher made is not the reader's work and the other leg used to keep it, pointing at a
   hidden row. `GET /transactions/import/runs` (`endpoints/import_runs.py`, read-only)
   lists the runs newest first with what is hidden today — the screen for it is #1076's. Rows
   imported before the stamp carry no run. The list counts what is hidden for all its runs in one
   statement, where it asked two per run (#1597).
   **Importing the same file after an undo brings the rows back (#1348):** every import path
   asks `_existing_after_restoring_undone`, which restores (as `unmerge` does) a row an UNDONE
   run hid as its own survivor before it counts the ids already in the ledger; a row the reader
   hid by hand stays hidden. A row it puts back goes through `same_booking` beside the rows the
   import writes (#1577): a sync after the undo may have brought the booking under the bank's id,
   and the row that comes back is then marked its duplicate instead of standing as a second copy;
   a row found by its id and again by its key is put back once. Only then does a row that stays
   make its balance move again (`_restored_rows_move`, #1952), asked the loan question row by row:
   a move that would take a hand-kept loan above zero refuses the whole import with 422
   `loan.in_credit` (the import task fails the file with the sentence), while a row hidden again
   behind the bank's copy makes no move and asks nothing. On the reviewed commit a row put back, by
   its id or its key, is this import's (#1971): counted under `imported` (no longer under
   `duplicates_skipped` or `already_imported`) and stamped with the new run, so the done panel says
   it and its Undo takes it away again — it read "0 imported, N duplicates" with no Undo. The
   one-step `/import` counts it the same way on its CSV, CAMT.053 and MT940 paths (`_brought_back`,
   #2825 IMP-3), where it counted such a row as a duplicate. A CAMT.053 file with statements for more than one
   account is refused with a sentence (`parse_camt053`) — it used to land on the chosen account.
   Two statements for ONE account number their entries through the file (#1971): the reviewed
   commit's id (`make_import_entry_reference`) holds the number, so the second statement's first
   entry took the first one's id and overwrote it at the commit, uncounted.
   **A CSV holds one account too (#1620):** `bank_importers.csv_own_account` reads the own-account
   column on every row (its own-account headers: ING's "Rekening", Rabobank's "IBAN/BBAN",
   Knab's "Rekeningnummer", bunq's "Account", `account_iban` in this app's own export) and refuses
   a file that names more than one account with a sentence that counts them and never names them;
   a blank cell names no account. The ING reader, the generic reader and the one-step route all
   ask it: the ING reader took the first row's account and booked every row on it, and the other
   two never read the column. Where another bank's CSV names one account by its IBAN, the generic
   reader hands it on as `account_iban`, so the dialog links it as it links an ING export; a name
   in an "Account" column, as a budgeting app's export writes one, is not handed on, or the dialog
   would make an account under it. A CAMT.053 statement for an account named in `<Othr><Id>`
   rather than by IBAN counts as an account too: a file of two such statements passed the check.
   The dialog itself says only that it could not read the file, as for the CAMT.053 and MT940
   refusals (`test_a_csv_for_two_accounts_is_refused.py`).
   **A file that names no currency is in the account's (#1724):** another bank's CSV without a
   currency column (or with an empty cell) leaves the row's `currency` empty — an amount column
   headed in euros ("Bedrag (EUR)") names the euro — and `build_bank_import_preflight` fills in the
   matched account's currency, so the review and the commit both carry it, as the one-step route
   always did. The reader used to fill in EUR, and a USD account got EUR rows: converted at 1.0,
   off the balance walk, and outside the same-booking check, which pairs within one currency. With
   no account known the review still shows EUR; the commit always has one
   (`test_a_csv_without_a_currency_takes_the_accounts.py`).
   **A currency the file names is one that exists (#1886):** a row whose file names a code ISO 4217
   does not list (`XYZ`, `€€€`, the withdrawn `BGN`) is skipped with a sentence that names the code
   (`bank_importers.statement_currency`). The code is the one value a skipped entry's sentence
   carries (#1775 keeps the rest out): three letters, no part of the reader's money or
   counterparty. The reviewed import's preflight checks every reader's rows, so the dialog lists the
   row under `skipped_entries` and the commit, which reads the same preflight, cannot write it; the
   CAMT.053 and MT940 parsers check their own entries, so the one-step route lists them under
   `errors`, as it lists a CSV row that names one. Lower case is read in capitals; a row that names
   no currency takes the account's, which is not judged again (`test_currency_entry.py`).
   **OFX and QFX are a reader of the dialog (#1796, the owner's worldwide launch of 29 September
   2026):** `services/ofx_statement.py` (`is_ofx`, `parse_ofx`, `OfxParser`, registered after MT940
   and before every text reader) reads OFX 1.x — SGML under a header of `KEY:VALUE` lines, which
   must name `OFXHEADER:100` and `DATA:OFXSGML` — through a small strict tokenizer of its own (a tag
   with a value is a leaf whose closing tag is optional, a tag without one opens an aggregate that
   must close innermost first, a known leaf left empty and open is an empty value, and anything
   that is neither a tag nor a value refuses the file), and OFX 2.x — XML under an `<?OFX
   OFXHEADER="200" …?>` instruction — through defusedxml; QFX is OFX 1.x with Quicken's `INTU.`
   tags and reads the same. Bank (`BANKMSGSRSV1/STMTTRNRS/STMTRS`) and card
   (`CREDITCARDMSGSRSV1/CCSTMTTRNRS/CCSTMTRS`) statements; a file of card statements only is
   `bank_key` `ofx_card`, which the dialog reads to make the account it creates a card, as for an
   ICS statement. Per entry: `DTPOSTED` as the booking day the bank wrote (its zone read past, never
   applied; a date that is not one skips the entry), `DTUSER` as `transaction_date`, `TRNAMT` as
   signed (OFX 3.2.9: a point or a comma before the fraction and no thousands separator, so two
   separators, or a comma before exactly three digits, read two ways and skip the entry with #1348's
   reason; a comma before the cents is read, as Santander Brazil's export writes it), the currency
   `<CURRENCY><CURSYM>` where the entry names one (its amount is in it), else `CURDEF` (an
   `<ORIGCURRENCY>` entry is already in `CURDEF`; no `CURDEF` leaves it to the account's, #1724),
   `NAME` (or `PAYEE/NAME`) as the counterparty, `MEMO` else `NAME` as the description, and
   `BANKACCTTO`/`CCACCTTO` as the counterparty IBAN where it is one. The re-import key is
   `source_line.ofx_entry_source`: `FITID:<id>` where the bank issued one, else the entry's leaves
   joined. An entry with `CORRECTACTION` is skipped with a sentence rather than booked beside the
   one it corrects. Each skip says `entry N: …` and never the value (#1775). ONE FILE, ONE ACCOUNT:
   the statements' `ACCTID`s are counted and a file for two accounts is refused with a sentence that
   counts and never names them; statements of one account join in file order. An `ACCTID` that is
   an IBAN is `account_iban`, any other `account_number`, which links the account that keeps it
   where an IBAN goes (#1552). `LEDGERBAL` (`BALAMT`, `DTASOF`) is read as
   `ParsedBankStatement.closing_balance`, the latest one where several statements state one;
   nothing checks the rows against it and the preflight does not pass it on, because OFX states no
   opening balance or totals for `StatementTotals`. `AVAILBAL`, `PENDINGTRANLIST` and investment
   statements are not read. A header, XML or SGML the reader cannot read, a file with no bank or
   card statement, or one whose statements hold no `BANKTRANLIST` is a `ValueError` with a
   sentence that starts "The OFX file", so a 422. The one-step route does not read OFX. Tests:
   `test_ofx_statement_through_the_dialog.py` (an OFX 1.x bank, an OFX 2.x card and a QFX sample,
   a file imported twice, a re-export under other names, the undo); the fuzz tests below cover it.
   **What a reader's library cannot read is still the reader's refusal (#1750):** a CAMT.053 whose
   XML declaration names an encoding with no text codec (`LookupError`), and a CSV with a bare
   carriage return inside an unquoted field or a field over the csv module's limit (`csv.Error`,
   which the generic reader raised already in `matches`), are a `ValueError` with a sentence (one
   for both CSV readers, in `bank_importers.py`), so the preflight answers 422 where it answered
   500. The preview reads a CSV's rows itself and refuses them with the same sentence, and it
   refuses a CAMT.053 the reader refuses with the reader's sentence, where it said "0 entries".
   The one-step `POST /transactions/import` reads a CSV's rows itself too, and refuses them with
   the same sentence since #1775, where it answered 500.
   The three files are fixed examples in `test_import_readers_fuzz.py`.
   **A CAMT.053 is parsed as the text the reader decoded (#2023):** `_camt053_root` encoded that text
   to UTF-8 again and the parser read it under the file's own declaration, so a file in ISO-8859-1
   or windows-1252, declared so, read "Café" as "CafÃ©" on both routes. The text goes to the parser
   now, and a declaration naming an encoding with no codec is still #1750's refusal. An entry
   without `NtryRef` is keyed on its own XML, which the fix moves: it keeps the key it was imported
   under, the XML of the entry as read the old way (`_camt053_read_before`, only where the
   declaration names another encoding than UTF-8 and the text is not ASCII; a file the old reading
   refused had no key of then). Its id moves with the name, so a row written before the key (#849)
   is found by the same-booking check, by the IBAN where the entry names one.
   **Two more refusals that were not the file's (#2023):** the generic CSV reader asked
   `":20:" in head[:64]` to leave MT940 alone and refused a CSV with a time such as 09:20:15; it asks
   the anchored `is_mt940` now. And the preflight's and the commit's row cap counted the rows read,
   so a file of unreadable rows answered 200 listing every one of them; it counts the skipped rows
   too. All six shapes: `test_six_statement_shapes_are_read_right.py`, real bunq, ING (English) and
   Rabobank header rows over invented rows, the keys of then written down.
   **A CAMT.053 amount that is not a finite number is a skipped entry (#1775):** `float()` reads
   "NaN", "inf" and "1e999", and such an entry reached the dialog's check as a row with no amount,
   after which the import answered 409. `parse_camt053` skips it with a sentence that never
   carries the figure (`entry N: The amount is not a finite number…`), as it skips an entry with
   no amount or date, so the check lists it under `skipped_entries` and the one-step route under
   `errors`. An amount or a booking date it cannot read at all is skipped with a sentence that
   names the field and why (`The amount is not a number…`, `The booking date is not a date
   written as year-month-day…`): the words of `float()` and `date.fromisoformat()` quoted the
   value, and `skipped_entries` never carries the entry's own text.
   **A sign or a day the file does not state is never guessed (#1962).** A direction cell that
   says neither in nor out (`Afschrijving`) skips the row with a sentence on both routes
   (`bank_importers.direction_is_debit`, an `AmbiguousAmount`), where the unsigned amount came in
   as money in; ING's `Af Bij` left empty does the same, and `CreditDebet` is a direction header.
   Another bank's direction cell left empty does the same on both routes beside an amount without
   a sign of its own (`debit_by_direction`, #2101); beside `-12,50`, `+12,50` or `(12,50)` the
   amount's sign stands.
   An amount in parentheses that carries a sign as well reads two ways and is refused: `(-12,50)`
   was +12,50. A CAMT.053 entry is skipped with a sentence when its amount is negative (the mark
   gives the sign; a minus beside `DBIT` came in as money in), when its `CdtDbtInd` is missing or
   neither `CRDT` nor `DBIT` (a missing one was a debit; one in small letters is read), or when
   its status (`Sts`, or its `Cd`) is anything but `BOOK`: a pending entry (PDNG) came in as
   booked. A booking day written with a time (`BookgDt/DtTm`) is read, its day the bank's own and
   its zone read past as in OFX, where the value date stood in; an entry with no booking day is
   booked on its value day, `ValDt/Dt` or else `ValDt/DtTm`, where one dated by the value day's
   date and time alone was skipped as having no date (#2119). An MT940 row is booked on the
   `:61:` entry date where the line carries one, where it took the value date, and a currency
   behind the account in `:25:` (`NL91ABNA0417164300EUR`) is no part of the IBAN the dialog links
   by, where the IBAN before it holds its check digits and the whole does not. **The id and the
   re-import key stay where they were:** a row whose booking day moved carries `key_date`, the day
   the import read before, and the one-step route's id and key, the dialog's id and key, the
   duplicates screen's keys and `scripts.stamp_source_line_hashes` are all made of it, so a file
   imported before #1962 is still already imported; a row imported then keeps its value date in
   the ledger. A row imported since stands on its booking day under the value date's key, so
   `source_line.plan_stamp` counts a line whose key any row of the account carries as already
   keyed (#2101): it planned that key onto an unrelated unkeyed row of the value date's amount, and
   the write broke the unique index after the copy. A row written then without a key (before #849, never stamped) under an id the file
   no longer gives is found by the same-booking check alone, and it stands on that day: a moved
   line the check leaves unpaired is paired once more on the day read before, in the days the file
   covered then, against the rows the first pass did not take (`_mark_on_the_day_read_before` on
   both commit routes, the same second pass in `build_bank_import_preflight`).
   `test_camt053_and_mt940_are_one_parser.py` writes the ids and keys of then down.
   **The counterparty of an MT940 or CAMT.053 entry is read from all of it (#1963).** An MT940
   bank cuts the `:86:` details into lines of 65, mid-value: the lines are joined first
   (`sepa_remittance.rejoin_wrapped`), then the SEPA tags and ABN AMRO's labels are read, so a name
   or an IBAN across a line end comes in whole. A line joins the one before it without a space of
   its own, but one it opens with is the bank's and stays (#2119: "J." and " JANSEN" were
   "J.JANSEN"), and so does one the line before ends with (#2153: "J. " and "JANSEN"), read from the
   file's own lines because the library strips it (`_mt940_details_as_written`; the stored
   description and the re-import key keep the library's lines); the spaces of a ` | ` separator are
   the separator's. The labelled fields (`sepa_remittance.parse_structured_remittance`, whose `Naam:`
   is the name a bank-synced row is stored under) join by the same rule; they stripped every line
   first, so "J." and " Jansen" were stored as "J.Jansen" (#2825, FUNC-3). ABN AMRO's own label for an
   acceptgiro's payment reference, `BETALINGSKENM.:` (with or without the dot), is read as a
   `Kenmerk:` field, so it ends the name before it rather than being joined onto it. The name is the
   `/NAME/` tag, else the third field behind ING's `/CNTP/` (account, BIC, name, city; #2119: ING's
   structured rows came in with no name), else ABN AMRO's labels. Where #2119 reads a name it did not
   before, the re-import key does not move and both routes' ids, made of the name, do, as in #2023
   (`test_six_statement_and_receipt_files_are_read.py` writes the keys of then down).
   The account is the `/CNTP/` or `/IBAN/` tag,
   else the `IBAN:` label, else the first bare word whose IBAN check digits hold
   (`_mt940_counterparty_iban`), so an account the description names ahead of the label is not taken,
   and never a direct debit's creditor ID in `/CSID/` or behind `INCASSANT:`, which led the label in
   ABN AMRO's direct debits and was stored as the counterparty's IBAN. The stored description is the
   bank's text as before. A CAMT.053 entry is read from every `TxDtls`, not the first: the
   description is every `Ustrd`, every `AddtlTxInf` and the `AddtlNtryInf`, deduplicated and joined
   by ` | ` as the sync joins remittance lines; the party (the creditor of a debit, the debtor of a
   credit) is the one its payments name, none where they name several; where none names one, the
   name is read from that text, a card payment's merchant before `,PAS` (ABN AMRO's columns of 33
   parted at runs of spaces), where a card payment came in with no name or description. A batch,
   more than one `TxDtls`, stays one row of the entry's amount, as the bank link delivers it, with
   the row warning `batch_entry`, which the dialog says in words. The re-import key does not move;
   the ids move with the name, IBAN and description, as in #2023. Pinned by
   `test_statement_counterparty_survives.py`: fixtures cut at 65 columns, two acceptgiros, a direct
   debit whose description names another account, card payments with their text on the payment, on
   the entry or on both, two batches, the keys of then, and the bank link's copy known as the same
   booking on both routes.
   **One booking, one row, whichever source brought it (#1455; the owner's rule of 24 September
   2026: an import never makes a duplicate).** `services/same_booking.py` is the check every import
   path and the sync run behind their own key. CERTAINLY the same (the source-line hash, the bank's
   id) is skipped as before. PROBABLY the same (another source, the same account, the amount to the
   cent in the same currency — the same `amount_minor` twin since #1849, where it was
   `MONEY_EPSILON` on the float — a booking date within two days,
   the same counterparty: the IBAN where both carry one, else the name or description, one inside
   the other or the dialog's 0.74 ratio) is written and marked `duplicate_of_id` → the row that was
   there, ADR-0013's form, and counted: `marked_duplicate` on both import results and on
   `SyncStatus`, in the `import.committed` and `sync.ran` activity rows when it is not zero, and on
   the dialog's done panel. `unmerge` puts one back; the owner decided the row is marked and
   reported, not asked about. A real repeat stays two rows by three rules: rows that arrive together
   are never compared, nor with the ledger row one of the file's own lines stands for by its key;
   matching is one to one in the fullest pairing (#1577: as many pairs as the window allows, of
   those the smallest total distance in days, a likelier name breaking a tie; successive shortest
   augmenting paths per currency and amount in `pair_arrivals`), and a row a synced booking points
   at stays taken for every later sync; nothing outside the days the arriving file or sync covers
   is compared. The dialog's `potential_duplicate` is the same pairing
   (`build_bank_import_preflight` → `same_booking.pair_arrivals`, each line read against its own
   currency and amount rather than every candidate), so the tick is display. The candidates it reads
   are looked up by that same key, whole minor units of each line's own currency
   (`load_duplicate_candidates`, #2012): rounded to cents, a dinar's 12.345 never met its row
   (`test_a_three_decimal_currency_finds_its_duplicate.py`). The preflight no longer counts a line an UNDONE import hid as already
   imported (`source_line.hashes_an_undo_hid`), and every import path restores such a line by its
   id or its key; an MT940 file whose `:25:` names more than one account is refused like CAMT
   (`parse_mt940`); the dialog asks again for the account the reader picks and no longer falls
   back to the first. One test per acceptance line in `test_import_no_duplicates.py`, the real
   repeat first.
   **The dialog asks before a suspect goes in (#1545):** when the rows about to be imported hold a
   suspect (`potential_duplicate` or `in_psd2_window`; an `already_imported` row cannot be ticked),
   Import first opens a confirmation built from the confirm dialog's own parts, with the count, per
   file when more than one goes in: **Import anyway**, **Import only the others (N)** (the suspects
   are unticked on the review and left out of the commit; not offered when N is 0) or **Back**. A
   file whose every row is a suspect or already imported, at least one a suspect, says so in one
   sentence in its summary. **The target account shows its IBAN (#1547):** every option reads
   name · shortened IBAN (`shortIban`), the active account with the file's IBAN (compared without
   spaces, in capitals) comes first under its own heading, and choosing an account whose IBAN
   differs from the file's puts one line under the field; an account without an IBAN is not warned
   about. Both in `import-transactions-dialog.test.tsx`.
   **Hidden groups what an undo hid per import (her rule of 21 September 2026):**
   `import_runs.undone_at` (migration `d4e7f1a2b3c9`, expand-only, nullable) is stamped by the
   undo route each time it hides at least one row — the undo that last hid something; a repeat
   that hides nothing moves nothing. `TransactionRead.import_run_id` names every row's import and
   `ImportRunRead.undone_at` says on the runs list whether and when it was undone; the dialog's
   Hidden tab reads both and draws one head per undone run — `{filename} · undone {date}`, a
   heading and not a control — over the own-survivor rows of that run, in their usual card without
   a reason line. Merges, hand-hidden rows and rows of a run that still stands stay ungrouped and
   come first. A run undone before the column existed has no date: its rows read `hidden by you`,
   as before.
   **The duplicates screen asks the import's question, and what an import hid is found by that
   import (#1546, owner's decisions of 25 September 2026).** `GET /transactions/duplicate-suspects`
   takes its pairs from `services/duplicate_suspects.offered_pairs`: every pair
   `same_booking.probable_match_similarity` accepts between two rows that did not arrive together (two synced
   rows are two bank ids; two imported rows of one run, or of one insert moment for an import older
   than the stamp, are one file listing a payment twice), joined with every pair the older exact
   rule (`duplicate_pairs.same_movement`) finds, so no group the screen offered before leaves it
   without the reader's decision. `same_booking.py` is read, not changed; the rows are paired in
   memory per account, split where neighbours are not the same amount in whole minor units
   (`same_amount_minor`, the `amount_minor` twin, #1849) and compared only inside the two-day
   window. **Without an IBAN, a day apart is offered too (#1830):** the exact rule's name
   path wants one booking date where its IBAN path allows a day either side, so two rows of one
   sync that name no IBAN — a payment listed pending and booked a day later, as SimpleFIN and OFX
   data without IBANs have it — were offered nowhere. `duplicate_suspects.a_day_apart_without_iban`
   offers two rows with no IBAN, the same counterparty and description, the amounts within the band
   (`within_duplicate_band_minor`, on the twins), one day apart, on the screen only (`test_a_pair_without_an_iban_a_day_apart_is_offered.py`).
   **The answer is cached for ten minutes, and a write that moves a pair clears it:** a hand-typed
   row and its re-typing (#2148), tags on one row or on a selection (a 'duplicate-reviewed' tag
   takes a row off both sides), and the internal-transfer flag moved either way, by the field, a
   category or a reset (#2167, `test_a_reviewed_or_transfer_mark_clears_the_duplicate_cache.py`).
   The #847 repair still acts on the exact rule alone, and its notice counts by it, so two real
   equal purchases on two days are never hidden without the reader. `GET /transactions` takes
   `import_run_ids` (comma-separated); `ImportRunRead.marked_duplicate` counts a run's rows hidden
   behind ANOTHER row (what the import marked, and any merged since). The Hidden tab reads pages of
   200 with "Show more", draws one head per import over those rows — `{filename} · imported {date}
   · already there from another source` with "Put back all N" — filters on account, period and
   import, and puts a filtered set back in one press; a group action gathers its ids from the
   server by the same filter (`hidden-rows.ts`), restores them through `unmerge` in one call, and
   its Undo hides each row again the way it was in one call too
   (`POST /transactions/duplicate-suspects/hide-again`; a hundred ids per call before, and one call
   per row for the Undo, #1597). Both read the group a chunk per statement and hold those rows for
   the call (`_load_rows`), no read per row (#2115). A row its survivor cannot take back (gone, hidden since, or outside
   the duplicate band) stays visible, and so does a row whose hiding would take a hand-kept loan
   above zero (#1574); a put-back that would take one above zero is refused whole, the import
   panel's Undo of an undo included, and the bar says so. The import's done panel opens the
   screen on Hidden, filtered on its runs. **Old imports are keyed from the app**, at the foot of
   the Possibly-duplicate tab: `POST /transactions/import/keys/plan` answers the counts and writes
   nothing, `POST /transactions/import/keys` writes after a database copy (409 without one); both
   live in `endpoints/source_keys.py`, outside the guarded `transactions.py`, and both run the
   script's own code (`source_line.ledger_rows_for_stamp`, `plan_stamp`, `write_stamp`).
   The account IBAN is taken from the **filename** (`<IBAN>_<from>_<to>.pdf`, both ABN+ING name
   exports this way) when present — the generic text parser otherwise grabs the first body IBAN
   (often a creditor's). The displayed `bank_name` is re-derived from that IBAN's bank code via
   `iban_lookup.bank_name_from_iban` (so an ING PDF that only matched the keyword-based ABN text
   parser is not mislabelled "ABN AMRO").
   **A scanned statement is read on every page (#1618):** a PDF whose text layer does not hold two
   dates and two amounts goes through OCR (`receipt_ocr.extract_text_from_document_bytes`), every
   page up to the cap of 24, and the parser gets each page's better read of its two images
   (greyscale and autocontrast), joined in page order. The page loop used to stop at the first
   page whose best read held eight dates and eight amounts, which any full page of a statement
   does, and the text kept was the best read of one page: three scanned pages of ten bookings
   imported the ten of the first, and three short pages the rows of one of them, without a word
   (`test_scanned_statement_every_page.py`: a three-page PDF of images made in the test, with
   poppler and tesseract stood in for). Every page now costs its two tesseract runs, at the
   preflight and again at the commit. A receipt PDF goes through the same loop and still weighs
   each read on its own.
   **A scan says what it could not read, and a mixed PDF is read whole (#1644):** `_ocr_pdf_pages`
   keeps each page's reads under its number, so a page that gave no text is named rather than
   dropped, and when it reaches the cap it asks pdfinfo for the page count and names the pages past
   it. The text comes back as `receipt_ocr.ScannedText`, a `str` carrying both lists, so every
   reader of the text, and every test that stands in for the reader with a plain string, works
   unchanged. The preflight puts them on the wire as `scan` (`pages_without_text`,
   `pages_past_cap`, and `totals_checked`: whether the parser found the header's totals to check
   the rows against), null for a file read without OCR, and the dialog says each in its own line.
   A PDF with a text layer on some pages and scans on the others was read from its text layer
   alone once that held two dates and two amounts, and its scanned pages never. pdftotext ends
   every page with a form feed, a scanned one too, so `_pdf_text_layer_pages` finds the pages
   without a text layer, and OCR reads those in their place (the cap counts scanned pages), each
   read ending its page with a line break. A PDF with a text layer on every page is read as
   before, without OCR (`test_scan_says_what_it_could_not_read.py`).
   **ICS credit-card statements (#1552):** `IcsCardTextParser` reads an ICS (International Card
   Services) PDF from its text layer and is registered BEFORE `AbnAmroTextParser`, whose keyword
   list claims the ABN AMRO BIC in the ICS header (and then found no row). It recognises the file
   by "International Card Services" together with the "Datum transactie / Datum boeking" column
   heads. It returns no `account_iban`: the first IBAN on the statement is ICS's own collection
   account and the second the reader's current account, in the direct-debit sentence. **The
   customer number names the card** (the owner's decision of 25 September 2026): read under
   "ICS-klantnummer" in that label's column (or beside the label in run-together text), eight
   digits or more, it goes on as `ParsedBankStatement.account_number`. The preflight links the
   active account whose `iban` holds it, the column where the account form and the dialog keep a
   number that is not an IBAN (no migration), after an IBAN the file names; the wire carries it as
   `account_resolution.detected_account_number`, and for an unlinked file the dialog's new account
   starts with it in the number field and the kind on card. The transfer matcher's text fallback
   skips a card's number that is no IBAN (`backend-architecture.md`), so the customer number in a
   collection's description makes no transfer. The issuer's IBAN goes on as `ParsedBankStatement.settlement_iban`
   and on the wire as `account_resolution.proposed_settlement_iban` (#1553): the done panel offers
   it to each card of the import that has no settlement IBAN, one quiet line with one button that
   sets it through `PATCH /accounts/{id}` (the settlement dialog's own update, which rematches);
   nothing is set without that press. Each row carries `transaction_date` (the purchase) beside
   `booking_date`, and the bank commit writes it to the column the sync already fills. The year is
   the header's statement date, and a month after the header's month is the year before. "Af" is
   negative, "Bij" positive. A foreign-currency row counts in euros; its foreign amount, currency
   and the rate line under it stay in `description_raw` and `raw_line`, and nothing is converted.
   The header's four totals land in `ParsedBankStatement.totals` (`StatementTotals.misses`: the
   Af rows against new spending, the Bij rows against payments received, and the previous balance
   moved by the rows against the new balance, all within the shared money tolerance, ADR-0003 until ADR-0045 converts it;
   `adds_up` is no miss). #1544 puts it on the wire as the preview's `totals`, beside the ABN AMRO
   header's (above). The
   preflight's text-layer score in `receipt_ocr.py` counts a "12 aug." date, so a good ICS text
   layer is read without OCR (measured on the owner's two statements: 13 and 9 rows, totals
   agreeing, 0.13 s and 0.10 s, no OCR pass; before, the ABN AMRO reader found 0 rows after a
   14.4 s OCR pass). Every card's rows on one statement go to the one account chosen. A file
   without an IBAN makes its account in the dialog under a number the reader types, at least
   eight characters, the account form's floor.

**Adding a bank format (usually a new CSV layout):** write a parser in `app/services/bank_importers.py`
implementing the `BankStatementParser` protocol — `bank_key`, `bank_name`, `matches(text) -> bool`
(recognise the layout by its header signature, e.g. ING's `Af Bij`), and
`parse(text) -> ParsedBankStatement` (emit `BankStatementTransaction`s with a SIGNED `amount`,
`booking_date`, `counterparty_name/_iban`, `description_raw`, `currency`, plus the statement's own
`account_iban` for auto-linking). Register it in `BankImporterFactory.__init__`; `detect_parser`
returns the first `matches`. Reference: `IngCsvParser` (handles all 3 ING layouts +
`,`/`;`/tab delimiters + the `Valuta` column). Add the new extension to the dialog's `accept` filter.
Tests: `test_bank_importers.py` (parser units) + `test_transactions_import.py` (endpoint). A foreign
bank-header literal that trips the English-only gate gets an inline `# allow-dutch: <why>` marker.

- **A merchant bar opens the bookings it counted (#2825, RPT-5)**: the top-merchants block groups on
  `report_planner._clean_merchant_label` of the bank's text, so the drilldown matches a clicked
  `merchant` the same way, in Python over the rows its other keys leave, not on the raw text
  (`test_audit13_rpt_drilldown_merchant_label.py`); `counterparty_name` keeps the raw match.
- **Reports**: the year's FIGURES come from `GET /dashboard/annual?year=` (`dashboard_reports.py`,
  read by the phone's reports screen until #644 puts the builder's templates there). Exact in the
  installation's base since #1849: the year is each currency's year total converted once, the figure
  its categories, the next year's "year before" and the KPI fold, and its twelve months are that
  spread over them (#1999, `grouped_in_base(spread=True)`), so the table adds up; the year before is
  folded the same way (`test_dashboard_endpoints_exact.py`, `test_lines_add_up_to_one_fold.py`). While
  the year asked is still running, the year before stops at the same day (28 February for a 29th;
  #2825, RPT-2), so the phone's pill compares the same span, not part of a year with a whole one
  (`test_audit13_rpt_annual_prev_year_span.py`). The old
  report PRODUCT that hung off it — the annual PDF drawn with ReportLab, the annual workbook,
  `GET /dashboard/annual/export`, the phone's two export buttons, the generated category glossary
  they printed from and the `report_export_i18n.json` strings — is gone (#734, the owner's
  decision of 5 September 2026: remove, not repair; `reportlab` left the dependencies with it).
  The desktop Reports page had already stepped off it, and has since gone itself (Insights
  replaced it on 25 September 2026): its period control was the **same** `PeriodPickerFlyout` the
  dashboard uses, driven by the shared `hooks/use-period-picker.ts` (`usePeriodPicker`, which
  /transactions still carries; its stepping is pinned in `use-period-picker.test.tsx`), so it
  emitted an arbitrary `from_date`/`to_date` range, and its Overview/Cashflow monthly series + KPI
  totals came from the range-native `GET /dashboard/cashflow`, the category views from
  `GET /dashboard/categories`; only its per-category trend chart was calendar-year scoped
  (`/dashboard/category-trend` takes `year=`). What survives of
  `services/reports.py` is the builder's own workbook, now `services/report_workbook.py`, with the
  three defects #734 measured repaired: `Rows` is `total_rows` (what the datasource held, not the
  slice), money is the DEFAULT and the exceptions are the page's two lists (`_INTEGER_METRICS`, a
  `_pct` suffix), and a number is two decimals or a percentage, never `#,##0.##`. Gated in
  `tests/test_report_workbook.py`. A percentage cell holds the planner's points as sent (`50.0` is
  50 %, `delta_pct` and `utilization_pct`) under the format `0.0"%"`, a literal sign: Excel's own
  `0.0%` multiplies by a hundred again and printed +50 % as 5000.0 % (#2009; read as value and
  format together off a sheet the export route built, `tests/test_report_workbook_percent.py`).
  Since #1849 a money cell is a `Decimal` on the base currency's
  grid, the rest line is subtracted in decimals, and the money format carries the base's sign (€,
  $, £, ¥, else its code) and its decimals (`base_currency`, from `fx.get_base_currency`; read
  back from the XLSX bytes in `tests/test_report_workbook_parity.py`).
  The Report tab names the rates the figures stand on, as the PDF's footer does (#2008): a line
  for the held currencies without a rate and one for those whose rate is out of date, in the
  client's words (`fx_estimate`, `fx_stale` in `workbookLabels`), on the export and on a scheduled
  send alike. A column whose cells are lists (a statement line's `flags`, the net-worth line's
  `unknown_legs`) marks the page and is left off the sheet, since no cell holds a list.
- **The statements and the recurring sets are exact (#1849)**:
  `_gross_sides` (the P&L, the cash-flow statement, the flow's ends) is each side's currency
  totals in minor units, a split part on the side of its own sign, converted once into the base;
  a side the currency is not on is a known zero, so a category whose spending is in a currency
  without a quote has a measured income side (#2008: the zero used to be counted in that currency
  and withheld both);
  `_net_worth_breakdown_in_base` (the statement of net worth, the formula's variables) reads each
  line's minor-unit twins, the wallets' `balance_eur` twin as it is, since it is stored in the base,
  the figure net worth counts; a statement's total is its lines added. **On the period's last day
  (RPT-6, #2825):** a period that ended before today is composed on that day from each component's
  history (`net_worth_history.components_on`: an account's walk back, an investment's last dated
  value, an asset's or a debt's last valuation, at that day's quotes), a component not known that
  day (a wallet, which keeps no history, always) withholds its line and the totals, and so does an
  asset, a debt, an investment or a wallet switched off since that may have counted that day; one
  switched off whose last change came before the day was off by then and is left out, and so, on a
  day inside the stored series, is one added after the day whose value that day is not known (the
  series' late entry counts it only once known; #2899); the
  net worth is total assets less total liabilities, and where the history answers the day with
  another figure (`net_worth_on`: a stored snapshot) the totals and the net worth are withheld
  rather than a second net worth printed beside the trajectory's, unless the bookings that reached
  Balance after that snapshot was written (created on a later local day, booked by the period's
  day; `net_worth_history.arrived_after`) make up the difference exactly: then the composed lines,
  which add up by construction, stand (#2899); a period running to today or
  later reads the live figure, as the dashboard does (`test_rpt6_statement_as_of.py`). A holding's
  own figure is a dated value on its `last_valued` day whenever no reading is on that day or later,
  so a reading typed in back-dated stays history there too, on the one-day read and the chart's
  series alike (#2826 APP-5, `test_a_calculated_day_reads_the_holdings_own_figure.py`). **One fold per figure
  (#1999):** the lines of a net-worth step (the accounts' savings half, the rest of them, each other
  leg) are the step's figure spread over them (`exact_figures.spread_signed`: cash held and a card
  owed have two signs), so total assets less total liabilities is the net worth printed under them
  and the copilot's holdings say the same; each side of the P&L is its one fold spread over its
  lines, so `Total expenses` is the KPI's figure where no category nets, and `Net result` is the two
  totals as printed (`test_net_worth_is_folded_one_way.py`, `test_lines_add_up_to_one_fold.py`); the
  cash-flow statement's `Net cash flow` is that `Net result`, in both columns, and the categories the
  P&L prints are spread over it by their exact signed values (`spread_signed`), so its sections add
  up to it (`_profit_and_loss`, `_shares_of_the_net`): its categories' own folds came to a minor unit
  off it, with a P&L and a cash-flow statement over one period in one report. A category on no line
  of the P&L (unmeasured now, or netting to 0 now) is in the result at its own net, so the previous
  column holds every category too (#1999); a column with a withheld category withholds both results
  and its lines keep their own folds. The
  recurring buckets add the detector's `Money` (`ExpenseFigures`; a payment its exact float, read
  as the decimal it is), and `_metric_totals` adds such a figure as it is
  (`test_report_statements_exact.py`).
- **The planner computes in `Money` end to end (#1849, slice S5)**: every dataset hands its cells a
  `Money`, an `Unrounded` or a fold (`_money_cell` refuses anything else), each sent as the number
  `MoneyNumber` sends; the totals and the extremes add and compare the exact figures and leave the
  payload through `exact_figures.json_numbers`, as the years block does. The conversion is the one
  read of `exact_figures.conversion`, so a rate typed in euros per unit (no ECB quote, no coin
  price) withholds what it touches. A withheld figure is None, never a NaN in a row. The money
  flow spreads each side's total, converted once, over its categories (the owner's V8), so its
  legs add up to the hub, and with a leg withheld it draws no Retained or Drawdown, as with the
  transfer withheld. The withheld leg stays off the drawing, deliberately, and is marked (#2008):
  it stands in the dataset as a row without a figure, which the sankey skips, a table prints with
  the dash, and the block names under its head ("Not in the flow, for want of an exchange rate",
  `block-caveats.ts`, on the canvas and on the mailed route). A withheld income leg also makes the
  printed flow's `Total in` the dash, read off the same rows by the same rule (`buildPaperFlow`):
  the drawn legs are then a part, and their sum is no total. **Every column a table prints with its total adds up to it (V8)**:
  `_spread_over_lines` runs on the whole dataset before the totals are taken; converted cells
  (top merchants, the grouped tables) share each currency's total converted once, spread over them
  (`money_agg._spread_fold`), exact ones (the recurring month rows) their sum rounded once
  (`exact_figures.spread`), so 13 payments of 7.99 in the base total 103.87 and 13 converted
  payments of 7.992 print three months at 8.00 under a total of 103.90; lines of both signs are
  spread too (`spread_signed`, #2107), where they kept their own figures and the total was their
  sum. The statement of net worth keeps a card or a loan
  in credit in a currency without a quote as a withheld line, as broker cash, and its total with
  it; the cash-flow statement lists a withheld category in its section, unmeasured and last, and
  withholds that section's net; the P&L lists it apart, before the result, and withholds `Total
  income` and `Total expenses` with `Net result`, since a line in neither section leaves neither
  total the sum of what it holds (#2008, `test_report_says_what_it_did_not_measure.py`). That line
  keeps its own previous net (income less expense), which the previous `Net result` counts, so the
  previous column adds up; it printed 0 there whatever the category held (#2106,
  `test_an_unmeasured_line_keeps_its_previous_column.py`). The
  statement of net worth keeps a wallet that never synced as a Crypto line at 0 with `flags:
  ["crypto_never_valued"]` (the owner's decision of 23 September 2026, #1346), and the block says
  so in the dashboard's sentence. Each net-worth history row carries `computed` and
  `unknown_legs` for the day it prints, and the block names the legs a calculated month did not
  know yet, up to the last such month, in the dashboard's words (#1559). The formula is exact arithmetic (the owner's D5): fractions
  throughout, a power takes a whole exponent of at most a thousand, no number in it may pass
  fifteen thousand bits (judged before a power is taken, so nested powers are refused at once),
  `round()` rounds half away from zero, a withheld variable withholds the value, and the value is
  rounded once, half away from zero, to four decimals. A refused formula (unreadable, an unknown
  name, a power that is not whole, a number too large) fails alone (#731): the planner's
  per-widget warning carries the refusal's own sentence ("The formula is refused: a power takes a
  whole exponent, at most 1000.") and the block draws it in its place; every other block draws,
  and the report answers. Age of money
  walks each booking's amount in the base as an exact fraction and rounds nothing (D10); a booking
  nobody could convert moved the queue by a size nobody knows, so the walk stops there and its
  month and every month after it answer None (#1954) — its NaN once entered the average as a
  purchase zero days old, and leaving it out still drew an age over a queue it could not know
  (`test_age_of_money.py`, `test_report_age_of_money.py`). Measured in
  `test_report_builder_exact.py`, on both bases.
- **Presets and the demo (20 September 2026):** every category id the demo seeds has a
  `categoryNames.<id>` label the sheet can print (`test_demo_categories_have_names.py` — nine of its twenty-five had none and printed English inside a Dutch demo:
  *"de demo is de etalage"*, the owner on 14 September); **the presets say what her drawings say**
  (`template-presets-drawing.test.ts`): both scatters put the count across and the amount up the
  logarithmic axis, Month comparison's line is a full row and its statement compares against the
  same month last year, every table declares 12, Household cashflow's bar and donut declare 6.
- **Report builder + headless PDF**: the click-to-add builder (`/insights/builder` since the
  Insights page of 25 September 2026: `/reports/builder` and `/reports?tab=builder` redirect there
  permanently, `/reports` itself to `/insights`; `components/reports/builder/*`) renders widgets
  server-resolved by
  `report_planner.build_report_render_payload`. **Two report-level choices live on the config,
  never in `runtime_filters`** — the filter (her §23, `config.filters`; a category it leaves out
  takes every subcategory with it, at any depth, and a block that reads split parts skips a part
  under any of them: the panel lists the top-level categories only,
  `test_a_report_filter_leaves_out_the_whole_family.py`) and the period picker's
  "compare with previous period" switch (her §9, `config.compare`; absent reads ON, only `false` is
  stored, and off forces every block's `compare_to` to `none` in the planner; since 13 September a
  statement row then carries NO comparison keys, a comparison that was asked for but whose window
  begins before the source's first datum (inside the block's own scope: a transaction source is
  asked once per scope per render, where a cash-flow block and a merchants block shared the first
  one's day, #2106, `test_each_block_reads_its_own_first_day.py`) — her §26.3, "over die grens heen wordt niet vergeleken"
  — carries `previous`/`delta`/`delta_pct` as `null` (the sheet's "geen vergelijking", her §26.4
  "bestaat niet"), and a measured zero stays `0.0`: `_comparison_window(data_from=…)` refuses the
  window and `_shape_comparison` writes the three states, `test_report_filter.py`) — because a scheduled
  send passes no runtime filters and the PDF, the workbook and the mail must answer the same
  question the screen does; `validate_template_config` keeps both keys, the way it once lost
  `filters`. **The previous period is the period shifted back by the fewest whole calendar months
  that end it before the period starts** (the owner, 9 November 2026), so it never overlaps the
  period: a whole calendar month is compared with the whole month before it (#2752,
  `test_report_previous_period_is_the_calendar_month.py`); a period within one month, a month so far
  included, with the same days a month earlier, 1 – 7 August with 1 – 7 July, a day the earlier
  month does not have taking its last day, so 29 – 31 March reads against 28 February (#2766,
  `test_report_custom_period_compares_the_same_days.py`). A period over a month's end moves back the
  same way, as few months as clear it: a pay period, 25 October – 24 November, against 25 September –
  24 October, 25 December – 5 January against 25 November – 5 December, 15 July – 15 September
  against 15 April – 15 June; whole months, from the 1st to a month's last day, end on the last day
  of the earlier span, so a quarter reads against the quarter before and a year against the year
  before. **The previous year keeps that rule for whole months**: February 2025, to the 28th, reads
  against all of February 2024, the 29th included, and so does the dashboard's `compare=yoy`
  (#2825 RPT-3 and TIME-10, `test_audit13_rpt_previous_year_leap_february.py`).
  `_comparison_window` holds the rule and `previousPeriodOf` (`frontend/src/lib/previous-period.ts`)
  mirrors it for the sheet head's `comparedWith`, so the head names both ranges ("Period
  1 – 7 August 2026 · compared with 1 – 7 July 2026"). **The workbook's first tab is `Report`** (her §22; the Excel dialog promises "titel,
  periode, bron en het moment van bijwerken" on it): title, period, source and update lines, the
  filter line, the contents, and under them the annotation blocks with the page each stands on —
  the client sends `notes[{page, heading, text}]` because the planner never sees a note and the
  page is the sheet's own pagination. **A block tab names its rest** (#1269 rule 46; her §5):
  under the last data row of a block whose datasource held more rows than the slice, one row —
  column A the reader's words (`labels["rest.<widget_id>"]`, the client sends
  `reports.builderUi.xlsx.rest` per cut block; "the other N" is the fallback), each metric column
  the planner's WHOLE total minus what was drawn (a statement's own `kind: total` rows left out
  of the drawn side, as `_metric_totals` leaves them out), nothing for a ratio, and no row at all
  when nothing was cut or no total was stamped (`_rest_row`; `test_report_workbook.py` reads it
  back with openpyxl). A template saved from a report keeps a note's place and not
  its text, and not the report filter — her §23, "een sjabloon gaat naar iedereen"
  (`template-composition.ts:compositionOf`). **The archive is her register (§16):** one list
  **Retention (#1110):** `services/retention.py`, weekly from `main.py` — a `report_archives` row
  older than `REPORT_ARCHIVE_RETENTION_DAYS` (365, `0` = keep) leaves with its file; the same job
  prunes attachments with `transaction_id IS NULL` once `ATTACHMENT_ORPHAN_RETENTION_DAYS` have
  passed since the unlink (`unlinked_at`, stamped by the unlink route; migration `baf6fcf69c55`
  stamped the receipts already in the inbox) or, for one never linked, since the upload — never one
  a transaction holds. It counted from the upload, so an old receipt unlinked today went at the
  next sweep (#1973, `test_an_unlinked_receipt_keeps_its_retention.py`). `test_disk_retention.py`. The cut-off is naive UTC, the clock
  `created_at` is stamped in (`server_default=func.now()`); it was the Amsterdam wall clock, so a
  row went up to two hours early (#1800, `test_retention_cutoff_utc.py`).
  of two kinds — the reader's PRINTS (a `report_archives` row is a fact with a date, carrying since
  12 September its window, its page count read off the PDF bytes by `report_archives.pdf_page_count`,
  and the report it came from) and the Balance presets, which have no date and no window of
  their own. **The shelf holds her twelve (`template-presets.ts`, her order, `template-shelf.test.ts`)
  and one line under them** — her B3 of 3 September: *"Twee sjablonen wachten op gegevens:
  Spaardoelen (meerdere doelen per rekening) en Belastingoverzicht (een aftrekbaarheidsindeling)"*
  (`reports.builderUi.templateWaitingForData`, shown under the unfiltered shelf only). The two
  presets of ours that padded the shelf to fourteen (`board_pack_360`, `annual_masterpiece`) went
  on 13 September with their preset texts. The order is made in the client (`archive-register.ts:sortRegister`: a dash sinks whatever
  the arrow says, the name breaks a tie) because the two kinds live in two places; the endpoint answers
  up to 500 prints with the report's name, description and the rhythm of an active schedule on it.
  **The sparkline is a quarter with one series and no axis (her §30, 12 September):** widget type
  `sparkline`, held by `validate_template_config` to ONE metric and ONE dimension of `month` or
  `week`, with the length of the series on the datasource FILTERS as `lookback` (6 · 12 · 24) — a
  filter and not a style, because it moves the window the planner reads and `widgetQuestion`
  compares filters. The planner answers `_lookback_window` for any block that carries one: that
  many whole periods ending on the report's END, whatever the report's start ("de periode geeft
  het eindpunt, de terugblik de lengte"). `week` is a new time dimension on the three sources the
  block reads (`income_vs_expense_trend`, `cashflow_by_category`, `net_worth_history`), keyed on
  the ISO Monday (`_week_of`) so the keys sort as text like every other period key; a
  `category_id` filter on the two transaction sources keeps ONE category after the fold, grouped
  by `category_id` first so a split's parts land where they were filed
  (`_one_category_or_all`). `cashflow_by_account` knows `week` too, because the panel offers it
  there (#2825 RPT-7, `test_audit13_rpt_account_block_by_week.py`). **A category row carries its id beside its name on every dataset that
  groups by `category`** (`_with_category_id`, 14 September): the `category` column is the stored
  name — English on every install — and the sheet names a curated category by `categoryNames.<id>`
  (`dimension-cell-label.ts`, the pie), which never reached a preset table because no preset asks
  for the id; the workbook (`report_workbook.py`) and the data appendix leave the key out of their
  columns. **A name the planner makes up itself is sent in English and translated by that name**
  (#1683): a flow's `Income` hub, `Drawdown`, `Savings`, `Retained`, `Other income`/`Other
  spending` and the `Uncategorized` of an unfiled flow, a statement's `Total income`/`Net result`
  — the name is the key, `reports.builderUi.serverLabel.<slug>`, which the flow and the statement
  on the sheet always printed by. The data appendix and the shelf tile printed the stored English
  on a Dutch sheet; `dimension-cell-label.ts` now looks up the `source`, `target` and `label`
  columns that way, and the tile spells its cells with it (`report-planner-names-dutch.test.tsx`).
  The planner is unchanged, so a saved template and the payload of a scheduled PDF carry the same
  strings as before, and the headless PDF translates them in the one print document. **Every
  place a name is printed now reads it that way (#1782):** a cell that holds a category carries
  its id beside its name — `category_id` beside `category`, `<column>_category_id` beside any other
  name: a money flow's end (`source_category_id` / `target_category_id`; a flow row has two names
  and one is the hub) and a profit and loss or cash flow line (`label_category_id`); an unfiled
  share is `cat_uncategorized` (`_category_ids_by_name`, a category's name being unique), the
  planner's own nodes and totals carry none — and a cell with an id is named as a category, never
  by the planner's names. **A flow's node is its category's id at its column, or the planner's
  name** (`cellKey`): the planner no longer pads the hub with spaces against a category's name (it
  still keeps its own synthetic names apart), because the sheet trims a name and a category called
  `Income` became the hub again there, its flow dropped as a loop onto itself. The column is part of
  the key since #1686: one category at both ends of a flow (it received and it spent) is two
  nodes, never a pivot left out of both columns or a loop through the hub a Sankey cannot draw
  (`report-flow-in-and-out-apart.test.tsx`). `namedCells`
  (`dimension-cell-label.ts`) maps a block's cells to what they print for the surfaces handed a
  cell without its row — a chart's category tick (looked up before `axisTickLabel` spells it) and
  a flow's nodes on the sheet and the canvas legend; the statement block names its lines through
  `dimensionCellLabel`. The workbook: the export sends, where the sheet's spelling differs from
  what is stored, `category.<id>` for a category and `cell.<column>.<name>` for a planner's name
  (`workbookNameWords`), and `report_workbook.py` reads them the same way round, leaving the ids
  out of its columns — and a block's sheet writes the columns the block asked for, by the
  appendix's rule below (`_asked_columns`), no longer a statement's `group`, `kind` and `signed`. A scheduled workbook (a legacy `report_format: xlsx`
  schedule) has no reader to send them, and stayed English until #1790: the dispatcher asks
  `POST /render/workbook-labels` (`report_pdf_renderer.fetch_workbook_words`) for the same words
  in the schedule's locale — one list, `workbookLabels` in `workbook-labels.ts`, writes both —
  and for the block titles a preset writes in English. Only the names in a block's rows travel;
  without an answer the workbook keeps its English, as a delivery never waits on a word
  (`test_a_scheduled_workbook_speaks_its_language.py`, `workbook-labels/route.test.ts`; the suite
  stubs the hop in `conftest.py`). **A block reads the dimensions it asked for**
  (`askedDimensionKeys`): a statement's `line` off the rows' `label`. The balance preset's donut
  fell back to row zero and drew slices called `asset` and `result`; it now draws one slice per
  line and none for a statement's own totals. **The data appendix prints the columns that were
  asked for** (`summarizeColumns`): those dimensions — a statement's line headed
  `fieldLabel.label` — and the metrics it got back, not every key of row zero; a statement's
  appendix printed its drawing instructions (`group`, `kind`, `signed`, `delta`) and lost
  `previous` and `delta_pct` at six columns (`report-print-appendix-asked-columns.test.tsx`,
  `report-print-axis-names.test.tsx`, `report-flow-category-names.test.tsx`,
  `report-statement-names.test.tsx`, `report-xlsx-cell-names.test.tsx`,
  `test_report_xlsx_labels.py`). **A block whose one category no longer
  exists says so** — `empty_reason: source_deleted`
  (her §26.6, `_names_a_deleted_category`, the sparkline's `filters.category_id` being the only
  reference a block carries by id; accounts are excluded by the report filter, never chosen) — and
  the two inspectors offer her third pair in `BlockSolutionBox`: the category field above, or the
  block's own delete. The drawing lives in `sparkline-block.tsx` (the amount of now, the
  line in the transfer ink, the last point's dot, the zero hairline only when the series crosses
  zero, and the range in time and in money as two lines of words under the line — its axis), the
  print document only hands the block its rows, and neither surface prints the block's own period
  beside its title. **The years table is the Insights table as a block (#1668; her answer to
  #1662, §8: "dit is bouwwerk", no drawing):** widget type `years_table` on datasource
  `insights_years`, and only on each other (`validate_template_config`); its one setting is the
  lens, `filters.lens` (`year`, `income`, `month`), in its own short inspector
  (`years-table-inspector.tsx`). The planner answers it with `insights_years.build_years` for that
  lens, ending in the report's last year (a year between the page's windows gets the eight years
  ending in it), and puts the whole answer on the resolved widget as `years` beside an empty
  dataset: the block and the Insights page are one source. It reads the dashboard's cashflow over
  the whole ledger UNDER THE REPORT FILTER (#1744), which the inspector says: an account the filter
  leaves out leaves the table, and a category it leaves out leaves it as in the category blocks
  (`build_years(report_filter=...)`); it had read every account while the head said "without" one.
  The
  print document draws it with the page's own `YearsTable`, without its controls, under the
  sentence that names the unit (`backend/tests/test_report_years_table.py`). It is the thirteenth
  block in the library, after the statement and before the note. The library counted her twelve
  before it: eleven typed buttons and the note; `area` and
  `custom_kpi` remain as types (saved reports and one preset draw them) and left the palette
  with the Sparkline and Meter slots they stood in for. A statement from the palette is born on
  `profit_loss`, one `line` per row with `compare_to: previous_period` (the widget defaults in the
  studio): it used to be born on the income-versus-expense trend, whose month rows carry no
  `kind`, so `Hoofdregels` kept none of them and the block landed as two column heads over
  nothing — measured 13 September 2026 on the review instance
  (`report-statement-born-drawable.test.tsx`). Every loose on/off in the inspector is a
  switch row (her M6d); a tick exists only in a list of members. Gated in
  `backend/tests/test_report_sparkline.py`, `sparkline-*.test.ts(x)`, `widget-palette.test.tsx`
  and `inspector-switch-or-tick.test.tsx`. **No account at all is `source_unavailable` on every
  empty block**, whatever it reads (#1538, `_empty_reason(no_account=…)`): the sheet says "No data ·
  account not connected", not "No payments in this period". The net-worth series draws nothing
  without an account unless a point in it is not zero: the nightly job stores a 0.00 snapshot
  whether or not an account exists, while a net worth of hand-kept assets alone has no account and
  is real (`test_report_planner_absent_figures.py`, `test_report_templates.py`).
  **The schedule is her dialog per report (§24, 12 September):** `Terugkerend versturen` in the
  `···` menu opens a 480px dialog on the report on the sheet — one schedule per saved report
  (409 on a second), and a sheet that is not a saved report yet is told so with the way forward.
  Rhythm chips (the window follows the rhythm and is a read-only line), the day (1 · 5 · 31 = the
  last day, clamped by the dispatcher; the dispatcher measures each linked account's last booking
  date, of a row the bank booked and not past the pass's day (`same_booking.latest_booked`: no
  hand-typed or imported row, #2825, TIME-9: a standing order or hold listed ahead, rent on the 1st
  among them, read as a complete period), over the linked accounts the totals count
  (`counts_in_totals`: a closed, hidden or left-out account stopped where it stopped), and takes,
  per schedule, the slowest of those that booked since its period began (a quick bank ended the
  wait for a slow one; an account with no booked row yet, a hand-kept one and a quiet one, a
  dormant savings account, hold nothing back; with every account quiet the newest is the edge, so
  a period nothing of has arrived still waits; `test_report_wait_per_bank_account.py`), once per pass and hands it to `is_subscription_due`, so her three days of grace (§24) hold a send back
  until the window's figures are in — measured absent 13 September, the rule had its parameter
  and the dispatcher never passed it; the three days are calendar days from the day the schedule
  fell due (#1629) — the sum of day numbers they replaced asked a schedule on the 31st for day 34,
  so the last day never went out while figures were late — and a send they hold past the month's
  end still carries the window of its due day, which is the date the dispatcher hands
  `dispatch_subscription_once`; last month's due day is looked back to for those three days only,
  and never for a window older than the last one sent), recipients as chips over
  `report_subscription_recipients`
  (the list is what a send goes to; `recipient_email` keeps the first address for code that
  predates the table), and a PDF always — the share link is retired (§15), so `PDF als bijlage` is
  a fact rather than one chip of two, and the dialog sends the active locale rather than asking for
  one. `report_subscriptions.dispatch_subscription_once` renders once and mails every address, and
  writes one `report_subscription_dispatches` row per send pointing at the archived PDF the
  recipients got; a refused mailbox is named on a row that still counts as sent, a send nobody got
  or a render that threw is a `failed` row (`ReportDispatchFailed` says the row is already there,
  so the caller writes no second one). A mail the mailer only wrote to its local outbox (no
  `SMTP_HOST`, so `mocked`) is a send nobody got as well (#1629,
  `backend/tests/test_report_schedule_delivery.py`): a `failed` row with the reason, nothing
  archived, `last_sent_period` left alone so the passes that follow try the window again (to the
  end of the month it fell due in, or through its three days on the last day), and the test route
  answers 502 — it used to be stored as `sent`, and the dialog counted a report nobody had
  received. On a hosted installation a failed SMTP send (`smtplib.SMTPException`, `OSError`) reads
  `Email delivery failed.` in the 502 and in `last_error`, so the mail server's reply never names
  the hosting side's mail host to the customer; the log records the error's type only (#2523,
  `backend/tests/test_report_mailer_smtp_failure.py`). A self-hosted one keeps the reply's text.
  **What a hosted installation may send (#2334).** When the mail server is the hosting side's
  (`hosting_side_mail_server`), every mail — a share, a schedule's delivery, the alert mail — is
  counted first by `services/hosted_mail_limit.py` in the installation's own database (one
  `app_settings` row, `mail.hosted_sends`, the past 24 hours' sends as a time and a digest of the
  address, never the address) and refused past `SMTP_HOSTED_PER_HOUR` (20) mails in an hour,
  `SMTP_HOSTED_PER_DAY` (50) in 24 hours, or `SMTP_HOSTED_RECIPIENTS_PER_DAY` (10) different
  addresses in 24 hours, with one sentence naming the limit; the refused mail never reaches the
  server and is not counted. The limits come from the process environment only, like the SMTP_*
  values. A share answers 429 with the sentence, checked before the render too; a schedule's
  refused address is named in its row's reason like any refusal, so a window nobody got is tried
  again; the alert job fails with it. THE RECIPIENT RULE is the address cap, not a confirmation
  mail to every new address: that mail would itself go to an unconfirmed address chosen by the
  installation, and needs a public confirm page per installation, while the cap bounds how many
  addresses one installation reaches a day and a recurring delivery already carries its way off
  the list. Self-hosted, nothing is counted (`backend/tests/test_hosted_mail_limit.py`). A row
  that does not parse counts as a full day, never as empty. Known gap: `POST /system/restore` puts
  back the copy's row, so a restore of an older backup starts the count again; carrying the row
  across the restore waits for the owner (the restore route is protected).
  `GET /reports/subscriptions/{id}/dispatches` is her history
  (`1 aug · juli 2026 · 3 pagina's · Bekijken`, pages joined off the archive), and the read model
  carries `recipients`, `sent_count` and `next_run_date` with its window
  (`report_subscriptions.next_run`: the next due day whose window has not gone out; a due day that
  has come and whose window has not gone out, as on a schedule set up or switched back on after
  its day, is today, because the next daily pass sends it — #2825 TIME-5,
  `test_audit13_time_schedule_next_send.py`). `Stoppen`
  asks nothing and gives the undo pill; the delete-report dialog names the send that stops, and
  deleting a report deletes its schedule — the foreign key is SET NULL, and a schedule with no
  template is the legacy annual report. The old subscriptions screen (a list of every schedule,
  with an annual option, a locale field and Excel for a template) is gone with its 37 keys. Not
  built: her `vaste periode` box (a report stores no period), a one-click unsubscribe link (the
  mail says "reply to stop"; a public tokenised endpoint is a security decision for the owner).
  Gated in `backend/tests/test_report_schedule_dialog.py`, `report-schedule-dialog.test.tsx`,
  `schedule-window.test.ts` and `delete-report-dialog.test.ts`.
  **The not-measured mark carries her legend, once per block (F13, 12 September):** a block that
  prints `—` anywhere ends with one 10.5px line — `— betekent: niet gemeten. Nul is een meting en
  staat als € 0,00` (`reports.builderUi.paper.dashLegend`, the zero formatted, never typed) — and
  a block that prints none carries nothing. The surface is the block on both routes: the canvas
  has sheets and the mailed document has not, and one line under the same block keeps the canvas
  a preview of the page. `blockPrintsNotMeasured` (`block-footnotes.ts`, beside her §26.1 and
  §26.2 lines) reads what the drawer reads — the tile's whole figure, every statement `amount`,
  every asked-for table cell and stamp, the caption `legendSeries` hands a chart — and a stale
  answer is a notice, never a mark. Reserved on the sheet the way §26.2 is (`extraOf`, and now
  on every window of a split block: `rowsThatFit(h, extra)`), so the line never lands on the
  footer. The stock metrics the drawer never sums live as one exported set in
  `report-column-kinds.ts` with the other column lists, held equal to the planner's by
  `scripts/check_paired_sets.py`. Gated in `dash-legend.test.tsx`, which renders each branch
  through the real drawer and asks the DOM the same question the helper answers.
  **The undo stack reaches everywhere her NALOOP list says (13 September):** every act that
  changes the config — add, duplicate, drag, delete, every inspector setting, the filter, the
  compare switch, every page action — remembers first (`remember` in `report-builder-studio.tsx`),
  and so does a period change; an entry is `{config, period}` because the pane owns the period,
  and a step back hands the window to the pane (`RenderPreviewPane`'s `period` prop), which
  adopts it as the reader's own choice and asks for the figures. A typed run of one text field is
  one entry, so cmd-Z takes back the word and not the letter. Not on the stack: theme, selection,
  scroll, Bijwerken — held since 14 September by `report-gates-of-her-checklist.test.tsx`, with
  T6 (the inspector never takes the focus), R3.11 (a blank report is `Rapport · <periode>`, never
  Naamloos) and the stack living for the session only; each was run once with its fact reversed. A drag keeps everything the drag did not touch (`reorderedConfig`), and with
  an explicit page assignment the dragged block takes the place it was dropped on
  (`page-moves.ts:pagesAfterReorder`); a block added or duplicated lands on a sheet
  (`report-paper.ts:pagesWithBlock`). An empty sheet (§21) stands on the canvas and is stripped
  from the file, so the footer counts what prints: `1 / 2 · 2 / 2` on a two-sheet file with an
  empty sheet between (`report-empty-page-numbering.test.tsx`). Gated in `report-undo-everywhere.test.tsx`,
  `report-reorder-block.test.ts` and `report-add-on-arranged-pages.test.tsx`. **A version closes
  on the report that was left** (§19): the closer is bound to the report's id at render, the hook
  writes its refs after the commit, and a takeover closes the version too
  (`use-report-autosave.test.ts`, `report-version-closes-on-the-left-report.test.tsx`). **A
  change the server has not stored outlives a refetch** (#2537): every autosave PATCH refetches the
  template list, and neither that GET nor the PATCH's own answer replaces the open report while the
  hook's `isUnsaved` says its state differs from the last saved one, so a change made meanwhile goes
  out with the next autosave; every other report takes the server's copy
  (`report-refetch-keeps-the-edit.test.tsx`). The
  versions dialog's head names the report and the count, `Bekijken` on the top row reaches its
  handler (required, no `?.`), every "wanneer" is relative under seven days (her F7/R13,
  `formatRelativeTime`, as is the archive's "bijgewerkt" column), and the dialog promises no
  ninety days: there is no cleanup and the owner ruled on 13 September that there will be none
  before launch. **Block C of the readers' findings (13 September):** the page-1 head prints her
  whole line — `Periode … · vergeleken met juli 2026 · Bron …` — with the compared window the
  canvas computes from the period the way the planner's `_comparison_window` does (a whole month
  as that month, otherwise the range; nothing when `config.compare` is off, and nothing when the
  window starts before the ledger's first booking or there is no ledger — the planner's
  `data_from` rule, fed `/transactions/date-range` as `ledgerStart`, #1538;
  `report-head-compared-with.test.tsx`); the empty sheet is a heading (`Leeg vel`) over one
  sentence, in one word (AUDIT A8); the rail's "Niets gevonden" line reads both lists (her §8:
  `paletteMatches` hands the block count to the library); the `···` menu's "Standaardrapport van
  Balance" sentence prints for one of Balance's own only (`isSystemReport` beside
  `onDeleteReport` — the reason and the act are two fields); the three export dialogs stand her
  failure line UNDER the buttons as drawn (§25); a one-directional money column takes no ink
  (`polarityInk`: only `net`/`delta`/`variance` colour by sign — her F5, "in een lijst waar álles
  uitgaat, is rood ruis"); the save line's clock is the app's language (`formatTimeOfDay`); the
  archive's search is a pill (R27); `Widget verwijderen` stands at 11.5px in all three inspectors
  (her A6); and `Uitgavenpatroon`'s fourth block is the counterparties kerncijfer on the one sheet
  (her sjablonen-14, 4 September — `limit: 500` on its datasource, set when `_dataset_top_merchants`
  still cut before `total_rows` was measured; its "de grootste twintig dekken 61%" caption is the print
  document's `reports.builderUi.kpiCoverage` line under `style.coverage_top` — the N largest drawn
  rows against the stamped whole, and `kpi-coverage.ts` decides when the page may say it: every row
  drawn, a stamped whole, N below the count). `Winst & verlies` no longer promises a fixed/variable
  split the planner does not draw (owner, 13 September: post-launch). **Paper and cover travel with the report** (her §4, §13): `config_json.paper` (`a4` | `letter`,
  absent = A4) and `config_json.cover` (absent = the flow decides, a cover from three composed
  pages) are written by the §13 dialog and the cover chip through `choosePaper` in the studio,
  normalised by `validate_template_config`, kept by *Opslaan als nieuw* and read by the mailed
  route — `report-template-print.tsx` stamps `data-report-paper` / `data-report-cover` above the
  print target and `readReportMeta` reads both off the nearest carrier, so a scheduled send of a
  Letter report goes out on Letter with a Letter cover (they lived in studio state until
  14 September, and every send was A4 with a cover). When no cover was chosen the send route
  applies her rule itself — `pagesOf(config, paper).length >= 3`, the canvas's own count — so a
  one-page report mailed without a choice carries no cover (#1136; until 21 September the route
  stamped `on` whenever the choice was missing; `report-cover-travels.test.tsx`). Her register's A31
  predates that close and still parks this post-launch — lifted by the owner's decision D of 21
  September, which her file does not yet carry. **No contents page on either route**: the
  canvas export never had one, her §24 says the attachment IS the document the PDF step makes,
  and the mailed route's was removed 14 September on the owner's word (`report-pdf-contents.test.ts`
  holds the absence).
  **The scope word says what its window left out** (her answer of 24 September): `question.left_out`
  (`report_scope.left_out_in_window`) reports whether a booking in an excluded category, or one left
  out of the totals on its own (#604), fell in that block's window and scope, and the word gains
  *categories excluded*, *single bookings excluded* or both — never as a standing claim of the
  scope's name. Null for `activity`, which excludes no category.
  **The scope word stands once per scope PER SHEET**
  (her A8, reading (a), 4 September — she was given three readings and picked the one that costs
  the most chips, because a printed page is read on its own and page 3 out of a stack has to say
  for itself what it counted). `cover-scope.ts:carriesScopeWord` is the rule as a pure function;
  the canvas calls it per content sheet and per appendix sheet, in reading order, and hands the
  answer down — a block never decides for itself. A note is outside the rule entirely: it reads
  nothing, so it has no scope to inherit or to pass on, and carries `Geschreven` on every sheet.
  `null` is not silence but a figure that reads no transaction: it says so once, like any other
  scope, and ends the standing one. **On the mailed route the block IS the sheet** — her A8's
  last sentence, added 4 September after this gap was measured and put to her: that document flows
  one column and lets the browser break the pages, so at render time there is no sheet to be the
  unit, and every block therefore carries its own word. It is her rule with the sheet shrunk to a
  block, not an exception to it. Giving that route the builder's own pagination is her
  `OPENSTAAND.md` §12, open and estimated at a day; when it lands, the sentence falls out of A8 and
  `carriesScopeWord` applies there too. The change itself reaches the maintainer as a
  reviewed patch rather than as a commit: the printed document is on the money-path guard list. Two ways to the polished A4 PDF, both finished by
  one shared pipeline `lib/report-pdf-finish.ts` (recharts readiness gate → scrape cover meta off
  `#report-builder-print-target` → inject cover/print-CSS → `page.pdf`), so output is
  identical: (1) **on-demand** — the open builder POSTs its captured DOM to `/render/report-pdf`;
  (2) **headless** — `report_pdf_renderer.generate_template_pdf_bytes` computes the payload,
  stashes it under a single-use TTL id (`report_render_session.py`, in-process), and drives
  `/render/report-template` → Chromium `page.goto`s the authless `/render/report-template/[sessionId]`
  page (server-fetches the payload over loopback with `API_TOKEN`, mounts the SAME
  `ReportPrintDocument`). The render page is exempt from `AuthGate` and forces the i18n locale to
  the payload's; the print document emits the cover chrome labels as `data-pdf-label-*`
  (the "Page/of" words derived from the app-wide `transactions.pageOf` string) — one localization
  source for both paths. The render route's egress is locked to same-origin `/render` + `/_next`.
  Template subscriptions (`report_format` `pdf`|`xlsx`, `template_id`, `period_strategy`) deliver
  the headless PDF or a server-side Excel; **a PDF render failure (Chromium/lib/timeout, raised as
  `ReportPdfRenderError`) fails the send** — no workbook is mailed in its place since #734
  (`dispatch_subscription_once`): the run records a `failed` dispatch row with the reason and the
  schedule's `last_error`, and the next schedule still runs; a late send beats a wrong one. **The
  email body names the artefact it actually carries**, so a workbook (a legacy `report_format:
  xlsx` schedule) reads "An Excel workbook…" instead of claiming a PDF. That sentence was a constant for the life
  of the feature because nothing in the suite ever read a body; `tests/test_report_mailer_body.py`
  now does, in both directions. **The mail's one line is the reader's** (her §24: "één regel met
  het moment van bijwerken"): the dispatcher asks `/render/period-label` for the window AND the
  line — `generatedAt` + `rhythm` in the request, `bodyLine` in the answer ("Je maandelijkse
  rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12.", month as a name, the reader's
  clock) — and `send_report_email(body_line=…)` prints it in place of the `YYYY-MM-DD HH:MM UTC`
  stamp; the heading carries `titel · periode` like the subject. **The clock is the reader's, not
  the process's:** the dispatcher's moment is naive UTC like every audit column, and the route
  runs on a UTC box, so the line printed `04:12` for her `06:12` until 14 September — the request
  now carries the moment with its offset and the zone by name (`timeZone`, the local zone the
  backend keeps in `core/timezone.py`), and the route sets day and clock in that zone (`route.test.ts`,
  `test_report_period_words_clock.py`). The PDF's own "Generated" stamp follows the same rule
  (#1800): the render-session payload carries `generated_at` with its offset and `time_zone` by
  name, and the template route's page dates the report in that zone rather than the headless
  browser's (`formatDateTime(…, timeZone)`; `test_report_schedule_clock.py`,
  `report-one-clock.test.tsx`). **Its money is in the installation's base** (#1928): the payload
  carries `base_currency` beside `country` and `country_chosen`, and the page adopts all three
  before its first frame, so a scheduled report on a dollar installation prints "$" where it
  printed the euro a fresh browser starts with; the code is enough, because the page's own table
  (`lib/money.ts`) knows each currency's decimals and a yen base prints whole yen. A session
  stashed by an older backend has no base and prints the euro
  (`test_report_pdf_payload_base_currency.py`, `report-template-print-base-currency.test.tsx`).
  Without the frontend the stamp
  stands, so a delivery never waits on a sentence. Set `REPORT_PDF_RENDER_URL` only when the frontend isn't on the loopback `:3000`
  (never derived from request headers — SSRF). The template route has a hop of its own: its
  Chromium opens the render page on the frontend `RENDER_SELF_ORIGIN` names (default
  `http://127.0.0.1:3000`), and that page fetches its payload with `API_TOKEN` as bearer — so a
  stack off `:3000` (the e2e sandbox, the `:3010` review instance, the demo on `:3001`) sets BOTH plus one shared
  `API_TOKEN`, which `check_e2e_isolation.py` holds for the harness. **The mailed document says
  what the canvas says about the whole report (§23, 13 September):** the render-session payload
  carries `filtered` (the ids are present) and `excluded_names` (config order, an unresolvable id
  dropped — the studio's rule); the render page hands the filter line, the word `gefilterd` and
  the accounts line to the finisher as hidden lines inside the document, and the finisher prints
  them on the cover and in the running footer (`report-filter-reaches-mail.test.tsx`). **The
  subject's window is the sheet's window:** the dispatcher asks `POST /render/period-label`
  (`report_pdf_renderer.fetch_period_label`) for `1–31 augustus 2026` in the schedule's locale —
  every translation lives in the client, the backend keeps no month table — and falls back to the
  ISO pair only when the frontend cannot answer, so a label never holds a delivery back
  (`test_period_label_hop.py`; the suite stubs the hop in `conftest.py`). **The subject is one
  line (#2026):** `_build_email_subject` folds the report's name and the window onto one line, as
  `_sanitize_subject` does the free subject line; a name with a line break made the mail library
  refuse the header, and every send of that report failed (`test_report_share_subject.py`).
  **The mailed route's stylesheet is on her ladder (A15):** every `font-size` in `buildPrintCss`
  is a rung of the builder's twelve, the cover's wordmark aside (M6c's mark), held by
  `report-print-css-ladder.test.ts` because `check-type-ladder.mjs` sweeps `.tsx` only.
  DOM-contract guard: `report-print-document.test.tsx`.
  **The money flow states what it did not draw, and the number is true — and paper and screen
  draw it differently.** On PAPER (`buildPaperFlow`, since #726) there is one population and one
  cut: every endpoint with its money (`sourceWhole` / `targetWhole`), then at most six destination
  columns and three income segments (the two paper-flow constants at the top of `report-print-document.tsx`) with her
  "smallest branches" share folded away by `foldFlowSide`, so the rest column is
  `everything − what is drawn`, the income bar's shares are shares of the WHOLE income, and a stele
  is the true per-destination total — no "24 of 480" caveat, because no paper figure stands on a
  flow cap. `Savings` and `Retained` are money kept and never take a spending ink. On SCREEN the
  ribbon sankey still cuts three times — flows at 24, legend ranks at 8, each side's list at 5 —
  and says so: the legend remainder is one number over every name the picture does not show, a
  dropped FLOW gets its own sentence, and a pivot is decided over every flow, not over the drawn
  ones. Neither surface's cut is applied twice, which is how `+N more` once could never exceed
  **+3** whatever the data held.
  **In and out apart, per category (#1686, the owner's decision of 1 October 2026).**
  `_dataset_money_flow` no longer nets a category's income against its spending: what came in is a
  source of the hub and what went out a target of it, so € 75 in and € 156.90 out show as both in
  the two columns, where they printed "Uncategorized € 81.90" alone. The hub's tail (`Drawdown` or
  `Retained`) is the same difference as before (`test_money_flow_keeps_in_and_out_apart.py`).
  **The FX caveat travels with the numbers it qualifies.** When a held currency has no rate a figure
  converts at (no ECB quote and no coin price: a rate typed without a quote is none, #1849), the
  running footer names it, and so does the footer for a held currency whose rate has missed too
  many publications (`fx.stale_currencies`, `fx_stale_currencies` beside it on the response and
  the render session, #2008), less the ones the first footer names: a rate typed by hand that has
  aged converts nothing, so it is named once, as missing (#2117). The canvas prints it as the
  footnote's second line
  (`data-paper-fx-stale`), the headless page hands it to the finisher on a hidden line
  (`.report-cover-fx-stale`), `report-fx-stale-disclosure.test.tsx`. The chain is
  `report_planner` → `ReportRenderResponse.fx_estimate_currencies` (on-demand) *and* the render
  session payload (headless) → `data-report-fx-estimate` on `#report-builder-print-target` →
  `report-pdf-finish.ts`. It was computed on every render and printed on none for the life of the
  feature, because every hop dropped it and the print document's prop had no caller; a new export
  path must carry the attribute or its artefacts state nothing.
  `report-fx-disclosure.test.tsx` asserts BOTH paths in one test, so half a repair stays red.
  **A printed table runs on, and names what it did not print.** The document draws every row it
  is given; `thead { display: table-header-group }` repeats the column heads on each page, and the
  table widget alone carries `break-inside: auto` (`data-widget-type="table"`) with its scroll
  container neutralised — a chart split down the middle is unreadable, a scroller cannot fragment
  at all, and without all three the repeating header never renders. Her "minimaal drie rijen na
  de breuk" (§5) is `break-before: avoid` on the last two body rows and on the total — `orphans`
  and `widows` count line boxes, never table rows, and could not fire on this markup — a
  preference Chromium honours where a better break exists (`report-print-tables.test.tsx`). On the
  canvas — and so in the export, which scrapes the sheets — a table that breaks is one WINDOW per
  sheet, each a resolved answer with fewer rows, and the canvas hands every window the whole
  (`whole_dataset`, `types.ts`) so the renderer reserves each figure column off the widest value
  of the whole table, on a zero-height line in the column head: measured 13 September 2026 in the
  exported PDF, the `Amount` head stood at x=405.6 on the first sheet and 317.9 on the next two
  before that (`report-print-head-stands-still.test.tsx`; H4 of `e2e/report-chain.spec.ts`
  reads the boxes back out of the PDF with `pdftotext -bbox-layout`). **A window names its
  pages** (her b4, 14 September): every window but the last carries `Wordt vervolgd op pagina n`
  at its foot, right-aligned, and a continuation's head reads `vervolg van pagina n` in place of
  the bare `(vervolg)`; `report-paper.ts` keeps one footnote line of room in every cut window for
  the foot, and the canvas computes the neighbours off the printed page numbers
  (`windowPagesOf`), so an empty sheet between two windows is never named. It used to draw
  `rows.slice(0, 20)` in silence, which was the only reason the missing header was invisible: at
  twenty rows nothing ever reached a second page. `ReportResolvedWidget.total_rows` carries what
  the datasource handed over before the row limit, so a limited dataset says so on the page. The
  printed flow says so too, under its `Total in` (`flowCut` in `block-footnotes.ts`, key
  `reports.builderUi.paper.flowCut`) — and it never puts `question.totals` in that total's place:
  on a flow the stamp adds every leg through the hub, or a signed net, neither of which is the
  income side (#737, table 1).
  **Its reach, stated:** one datasource still cuts its own list first and is "top N" by name —
  `money_flow` (8), a flow map whose top N is the drawing itself — so for it the count equals the
  rows delivered. `top_merchants` used to be the other (25): measured 13 September 2026, a
  merchants table capped at five drew five rows and no collect line, because a top-25 counted as a
  population of 25. Its default stays 25 but the cut moved to `_apply_row_limit`
  (`_DEFAULT_ROW_LIMITS` in `report_planner.py`), beside the count and the whole-dataset totals,
  so `de overige N — Bedrag: € X` (her §5; template 10's `Grootste tegenpartijen`) prints with an
  honest N. The recurring datasets (fixed costs, subscriptions) cut there too now, for the same
  reason. Test: `test_report_merchants_collect_line.py`.
  **The print CSS is `buildPrintCss()` in `lib/report-pdf-finish.ts` and nothing else.** `globals.css`
  used to carry a 241-line `@media print` block scoped to `body.report-builder-print`, a class no
  code has ever set — inert, but inlined into every export as bytes, and the obvious place to
  "fix" a print rule that would then run nowhere. It is gone; `src/app/print-css-invariants.test.ts`
  fails the day a rule waits on a body class the app's `<body>` does not carry.
- **A bar opens under the report's own filter (#2825, RPT-8)**: `POST /reports/drilldown` takes
  `report_filter` (the config's `filters`, read by `ReportFilter.from_config` as the planner reads
  it) into `scope_for_datasource`, and the preview pane sends the filter of the config it drew, so a
  report without an account or a category no longer lists its rows behind a bar
  (`test_audit13_rpt_drilldown_report_filter.py`, `report-drilldown-showing.test.tsx`).
- **#788 tier 3, measured on the wire (20 September 2026, `test_report_tier3_wire.py`)**: the alias `top_merchants_by_volume` serves the rows and the stamp of `top_merchants` on preview and drilldown and the two alias maps are pinned to each other (rule 5); loosening `exclude_internal` moves income by exactly the flagged transfer and flips only `excludes_internal_transfers` in the stamp (rule 7); `fx_estimate_currencies` names a held currency without a rate and is empty once the rate is loaded (rule 13); rule 58, a scenario's mail saying NOT FACTUAL DATA, left with scenario planning (#1392). On the sheet: Other carries the SUM of the pie's tail (rule 51, `report-print-document.test.tsx`); no `<Tooltip` in the print document and a bar with an unmeasured row prints her mark and F13's line, never a zero (rule 26). Two more on
  21 September: in a three-block preview only the formula's stamp names the variables the cashflow
  scope does not cover, its `liabilities` reads the card the scope excludes, and no neighbour's memo
  is poisoned (rule 8); the drilldown panel's line says how many rows it shows of how many the
  datasource held — driven by a `drilldownRequest`, the prop the canvas uses since #694, so the
  panel opens without a chart click (rule 48, `report-drilldown-showing.test.tsx`). And on
  24 September: a datasource with no scope assignment refuses ONE block — the preview answers 200,
  that block comes back empty with a reason naming it, the block beside it keeps its figures — and
  the canvas draws that reason in the chart's place, before a stale dataset (rule 6,
  `report-canvas-warning.test.tsx`).
- **A drilldown narrows on every period key the bar carries (#2825, RPT-1)**: `month`, `date`, and
  `week` — the Monday of its ISO week (`_week_of`), so a week bar opens its seven days, not the
  report's window (`test_audit13_rpt_drilldown_week.py`).
- **An envelope row's transactions are the ones its actual counts (#2825, DRL-5)**: a part of
  `budget_vs_actual_envelope` that went out, so a refund is neither in the row's
  `transaction_count` nor among the rows its expense-focused drilldown lists
  (`test_audit13_drl_envelope_report_count.py`).
- **A bar's drilldown reads the bar's own category key (#2867)**: the planner folds a row without a
  category into `cat_uncategorized` (`coalesce(Category.id, "cat_uncategorized")`), and
  `POST /reports/drilldown` matches `selected_row.category_id` through the same fold (spelled
  `Category.id IS NULL OR category_id = 'cat_uncategorized'`, so any other id still uses the
  indexed column), and a bar grouped by name too matches its `category` as well: the rows filed
  under `cat_uncategorized` carry its stored name, the rows without one "Uncategorized", two bars
  of one id. So the Uncategorized bar opens the rows it counted, where the stored column matched
  none of them (`test_report_uncategorized_drilldown.py`). Not for a split payment: the drilldown
  matches the category it is filed under, the bar counts its parts (as for every category bar).
  The envelope datasource keeps its branch match.
- **The row limit a block drew with is the one its stamp names (#1269 rule 47, 24 September
  2026)**: one bounds table in the planner (`_ROW_LIMIT_BOUNDS`: 1..5000, the money flow 2..24 a
  side) and one default table (500, the top merchants 25, the flow 8) are read by the cut, the flow
  and the stamp alike; `question.applied_limit` says what applied, and a limit the bounds changed
  is a report-level warning that names the block by title — never `(widget_id=…)`, which the canvas
  would draw in place of the chart. The panel's chips light what the stamp says applied, and a new
  source no longer writes `limit: 200`, a number none of her four chips carries
  (`test_report_row_limit_applied.py`, `widget-properties-panel.test.tsx`).
- **#788 tier 1, the rules that needed a repair before a gate (20 September 2026,
  `test_report_tier1_repairs.py`)**: a balance sheet over a currency with no rate keeps its lines and
  dashes its net worth instead of raising (rule 15, `_rounded_or_none` takes None); a NaN in a
  population is a hole — the stamped total is ABSENT, not null (rule 18, `_metric_totals`), and
  `question.unsummed` counts what the total refuses by the same gate, a NaN and a column mixing
  kinds included, so the print document never falls back to adding the drawn rows (#1954,
  `test_report_metric_totals.py`); rule 20,
  the scenario overlay's rows, left with the overlay (#1392); `money_flow` reads
  `limit` as the count per side and the generic row cap leaves it alone, so the hub balances and
  `total_rows` is the rows delivered (rule 49); the renderer payload carries the planner's
  `warnings` and the print document draws the reason where the chart would be
  (`data-print-warning`, rule 65 — the mailed PDF said "No payments in this period" about a
  refused block); `occurrences` is a count on both sides of the paired-sets gate — the planner's
  integer-metrics set and its client mirror in `report-column-kinds.ts` (rule 67); the named remainder of a statement table leaves the statement's own total rows out
  (rule 41, `isSubtotalRow`). The repairs in the guarded files (`report_planner.py`,
  `report-print-document.tsx`) landed by `APPLY-788-tier-1-repairs.py`, which turned the strict
  expected failures (`until_applyscript_788`, `untilApplyscript788`, the #1116 contract) into
  ordinary tests.
- **Investment value history is a level per holding (#1610, 26 September 2026)**: each bucket of
  `investment_value_history` ends on its last day (the month's, the day itself, or the window's
  when the block asks no time dimension) and never after today, and every holding stands there at
  its latest value on or before that day: an `investment_snapshots` reading, or its own
  `current_value` from the day `last_valued` says it is true for (#1341), the figure winning a
  tie; with neither by then, at `current_value`. The `date` axis draws the window's two edges and
  every day inside it that carries a dated value. A reading is read in the holding's `currency`,
  as the `current_value` it is promoted into is (ADR-0038), and every holding converts on its own,
  at the quotes of the bucket's last day, as net worth on that day does (#1979;
  `net_worth_history.quotes_as_of`, #1688), where every bucket took today's quotes;
  a missing rate withholds the row. The block's `data_from` stamp (`_earliest_datum`) is the first
  dated value of either kind, so the stretch drawn at current values before it is said. It summed
  every reading dated inside a bucket: a holding valued monthly counted twelve times over a year,
  and one not re-valued in the window was missing from the allocation the two investment templates
  draw. Gated in `test_report_investment_value_history.py`.
- **Deps**: `openpyxl`, `pytesseract`, `Pillow`, `pdf2image` (backend).
  Runtime dependency for OCR host/container: `tesseract-ocr` + `poppler-utils`
  (tracked in `backend/system-requirements.txt`; install via
  `backend/scripts/install_system_requirements.sh` or `make setup-system-deps`).
- **The builder's screen, the rest of §20 (20 September 2026)**: on a table the amount column is fixed — ticked, dimmed, *"vast, rechts"* beside it, un-tickable (her row 31; `CheckList`'s `fixed`); the id columns are no longer on offer (they ride with the name since #1135); `week` is a grain a chart can group by on the three sources the planner knows it for; the flow asks her three questions and nothing else (no `Segmentatie`, no `Reeksen`); the multi-selection panel closes from its own corner; the archive's title and empty-state head are serif (her `--font-display: Newsreader`); the send route's footer and page number carry information and are muted, never subtle (R3); the period chip in band 2 starts with a capital (her F6); the K/M form joins symbol and digits with U+00A0 (her F1); the save-as dialogs carry her two sentences (the copy's clean history; the template keeps the composition, not the period, not the figures). The compare switch in the period flyout is her 30×17 track with a 13px knob (M6d, `ToggleTrack size="xs"`).
- **The hosted print template (#2250, part 2; the owner's decision R2 of 12 October 2026).** A
  hosted installation sends a scheduled report's DATA to the shared renderer, which draws it with a
  template built from the same app source and runs no script of the tenant's. The template is
  `frontend/src/print-template/` — `ReportTemplatePrint` and the app's stylesheet, mounted by
  `window.balancePrint({ report, labels })`, which waits for the charts (`previewIsReady`) and then
  finishes the document with the same four steps `finishReportPdf` drives through Playwright
  (`isCanvasPaperDocument`, `finishingOf`, `injectFinish`, `awaitReportFaces` in
  `lib/report-pdf-finish.ts`, shared so the two cannot drift). `npm run build:print-template`
  (`vite.print-template.config.mts`, the bundler vitest already carries) writes it to the frontend's ignored
  print-template directory, with `template.json`: an `id` that is the SHA-256 of every file, so
  the tenant and the renderer name the same build the same way, and the renderer refuses an id it
  does not hold. The app's own faces travel as files of the package, as the in-process page
  loads them, and `index.html` carries the `data-rest` the root layout stamps. Measured 12 October 2026 on a four-page
  report (bar, pie, line and table, Dutch): the template's PDF and the in-process
  `/render/report-template` PDF have the same pages, the same 2,128 text operations in the same
  three faces, the same text and the same pixels at 60 dpi; 4 s against 10 s, browser start
  included. `print-template-artefact.test.ts` prints it the way the renderer does (script on,
  nothing outside the template) and holds that the data's markup is written as text. The renderer
  side and the tenant's sender are separate pull requests.
- **PDF report export needs a headless Playwright Chromium.** The builder PDF is rendered
  by the frontend `/render/report-pdf` **and `/render/report-template`** routes via
  `chromium.launch()` (so a failing *scheduled* PDF subscription is the same browser prereq, not a
  separate bug — though that path degrades to Excel); without the browser
  binary it 500s ("Executable doesn't exist at …/ms-playwright/…/chrome-headless-shell").
  The frontend runs as the non-root **`balance`** service user, so the browser is installed into
  a service-owned location (`PLAYWRIGHT_BROWSERS_PATH`, default `frontend/.playwright-browsers`)
  it can read under sandboxing — not a root-owned cache.
  Where Playwright itself lives depends on how the install was deployed: built from source it is
  in the frontend's dependencies, and on a prebuilt install there are none — the deployment bundle
  carries its own copy, which the script looks for second. It runs that copy's CLI **by path**
  rather than through `npx`: a bundle has no `.bin` directory, and `npx` would quietly fetch
  whatever the registry calls latest, whose browser revision need not be the one the bundle
  expects.
  Installed by `scripts/install_pdf_renderer_deps.sh` (wired into `install.sh` +
  `make setup-system-deps`) and **self-healing on every frontend start** via an
  `ExecStartPre` in `balance-frontend.service` that runs the same script: it installs the
  browser (fast no-op once present) and only runs apt for the OS libraries when the browser
  reports missing ones (`ldd … | grep "not found"`) — so a healthy host pays nothing, and a
  host that missed the dependency step (e.g. an out-of-date installer) auto-repairs on the
  next restart. The second failure mode is exactly that: browser binary present but its OS
  libraries (libatk/libgbm/libasound/…) missing → it starts then dies → "Target page,
  context or browser has been closed" (vs "Executable doesn't exist" when the binary itself
  is absent). `smoke_check.sh` probes the route and warns (non-fatal) if PDF is broken.
  Repair manually with `bash scripts/install_pdf_renderer_deps.sh` + restart the frontend.
  Excel export needs none of this (server-side openpyxl).
  - **Chromium launch flags** (`route.ts`): `--no-sandbox --disable-setuid-sandbox
--disable-dev-shm-usage --disable-gpu`. `--disable-dev-shm-usage` is essential on
    VPS/containers where `/dev/shm` is tiny (~64MB) — without it Chromium crashes on
    launch with "Target page, context or browser has been closed" even though the binary
    exists.
  - **Memory — 3 GB RAM and 2 CPUs, build-bound.** `next build` is the only real spike; runtime
    `node server.mjs` (serves the prebuilt `.next`) is light (~180MB) and PDF/OCR are brief
    on-demand spikes (chromium ~390MB, OCR ~200MB) — the running app is fine on far less.
    Re-measured 16-17 September 2026 under real cgroups with swap forbidden: a cold build peaks at
    **~1,609 MB** with the two settings below, and **2 GB is still not enough** — on a real 2 GB
    Debian VPS it passed 7 of 10, and without those settings 0 of 3. The requirement is 3 GB
    because that is where the run-to-run spread stops crossing the line, not because the peak is
    3 GB. Three things keep the build sane:
    1. **Build once, not on every restart.** `balance-frontend.service` does NOT
       `npm install`/`npm run build` on start (that overlapped the backend → OOM).
       The build happens once per deploy (install.sh / apply_update.sh); a bare
       `systemctl restart` just serves the prebuilt `.next` (instant, low-RAM). **Frontend
       code changes therefore apply via install.sh/apply_update, not a bare restart.**
    2. **Bounded build.** `experimental.cpus: 1` + `workerThreads: false` (next.config.js)
       serialize the per-CPU static-gen workers, plus `NODE_OPTIONS=--max-old-space-size=1536` on
       every build invocation (V8 otherwise sizes its heap from physical RAM). **Neither bounds the
       peak** — measured, moving the cap between 1536 and 768 moved it 73 MB, because the memory is
       the bundler's native allocation. What does move it is switching off the build filesystem
       cache and server source maps (next.config.js): 2376 MB -> ~1609 MB, with the shipped client
       bundle identical. Both are work an install never benefits from — a cache for a later build
       that never happens, and maps that produce byte-identical stack traces.
    3. **install.sh stops the services during the build**, so the build isn't fighting them for
       RAM: an update stops them in step 3, before the tree changes hands, on any box (#2189), and
       a low-memory host has them stopped in step 5 where that did not take; they restart at the
       end. The in-app updater (apply_update.sh,
       backend-triggered) keeps services up, so a machine at the edge should use install.sh.
- **A hosted installation prints on an external renderer (#2250); a self-hosted one never does.**
  Only `BALANCE_DEPLOYMENT=cloud` with `REPORT_RENDERER_URL` and `REPORT_RENDERER_TOKEN` both set
  takes this path (`report_pdf_renderer._hosted_renderer`); anything else — every self-hosted box,
  and a tenant the hosting side gave no token yet — prints in its own Chromium exactly as above.
  On a cloud tenant the address is the process environment's only (#2511), as the mail server is:
  a `REPORT_RENDERER_URL` line in `/data/.env` or a saved setting is ignored, so nothing the
  installation writes can point its reports elsewhere. The token may sit in `/data/.env`, where
  the hosting side puts it.
  On the path, an export or a share asks `/render/report-pdf` for the document instead of the PDF
  (`"output": "document"`): the route composes, without a browser, what the browser would hold at
  `page.pdf()` in `finishReportPdf` — the screen-render wrapper, the build's CSS and the client's
  blocks with every `url()` that is not `data:` or a fragment emptied and every `@import` dropped
  (`selfContainedCss`: the in-process page could never load those either), and the print
  stylesheet `buildPaperCss` of the sheet's size, which is the paper's (`PAPER`, read off the
  payload's `data-report-paper`; no layout to measure). Only a payload taken off the canvas — the
  one shape the studio sends — composes so; the single-column shape needs a DOM and answers 400.
  The backend posts the document to the renderer through `outbound_destination.judged_transport`
  (`hosting_side=True`: the hosting side's address, outside a cloud tenant's public-only rule, #2244)
  with `{"html", "pdf": {"format": "A4", "printBackground": true, "preferCSSPageSize": true},
  "page": {"width": 920, "height": 1400, "deviceScaleFactor": 2}}` — `newPdfPage`'s page and
  `finishReportPdf`'s print options — and the token as a bearer; the token never reaches the
  frontend. A refusal answers 502 with a coded detail the screen turns into a sentence:
  `report_pdf.too_large` (413, and the 422 budgets), `report_pdf.busy` (429 and 503, with the
  renderer's `Retry-After`; an unreachable renderer too) and `report_pdf.failed` (the rest, an
  `external_reference` included — that is a defect in the composition). Measured 12 October 2026
  on a real five-page export: 0.81 MB of document composed in 8 ms, printed by the renderer's own
  code in 0.6–1.0 s at a 175 MB peak, and **the same bytes** as the in-process PDF once the two
  timestamps are blanked — `report-pdf-artefact.test.ts` holds that, and that the document asks
  for nothing outside itself (`src/test/document-references.ts`, the app's reading of the
  renderer's rule). **The scheduled report sends its data (part 2, the owner's R2 of 12 October 2026).** On the
  same path `generate_template_pdf_bytes` posts `{"template": <id>, "report": <the render
  payload>, "labels": …}` to the same renderer instead of parking a render session: the renderer
  draws it with the print template it holds under that id and runs
  no script of ours. The id is read from the frontend's built print-template manifest
  (`frontend/print-template/template.json`, or the file `REPORT_TEMPLATE_MANIFEST` in the process
  environment names — the image's, not a line in `backend/.env`); a hosted installation without a
  well-formed one cannot send a scheduled PDF (`no_template`, logged as an error). The data is
  encoded as the render session's endpoint answers it (pydantic's JSON mode, then
  `jsonsafe.finite`: a Decimal a string, a NaN a null, a moment ISO 8601; the test measures it
  against that endpoint), and the body is serialised once: over 10 MB it is refused before it is
  sent. The whole exchange with the renderer is bounded at 180 s (`_HOSTED_SEND_SECONDS`), however
  its answer arrives. A busy answer — 429, 503, an unreachable renderer, or 409 `template_unknown` while a rollout
  has not reached the renderer — is tried again in the scheduled pass
  (`report_subscriptions._print_patiently`: 30 s doubling five times, at least the renderer's
  `Retry-After`, capped at ten minutes, then up to 30 s of jitter). An answer lost after the job was
  sent — a read timeout, a dropped connection — is not (`no_answer`), since the renderer may still
  be printing; on the screen's export that now reads as failed rather than busy. The pass sends its other formats first; before its first PDF it waits a random part of ten minutes
  (`_HOSTED_SPREAD_SECONDS`), its read ended, so 5,000 tenants whose schedules fall due at one hour
  do not reach the renderer's eight slots at once. The pass commits after every send and before
  every wait, so it holds no write lock while the renderer is asked or waited for; it re-reads each
  schedule before its send and skips one the owner switched off, deleted or moved meanwhile; and no
  wait or new PDF send starts past 14 minutes from its start (`_HOSTED_PASS_SECONDS`). A send's
  data, its attempts and its waits together end at most four minutes past that
  (`_HOSTED_PRINT_GRACE_SECONDS`), or it fails as out of time; a query the cut lands in still runs to
  its end first (SQLite cannot stop one), so the bound is a soft one, and the cut rolls the session
  back and reads the schedule again so the failure is recorded and the pass goes on; the mail after the print is never cut,
  and the two minutes left hold the mail and the archive, so the pass ends inside the 20 minutes the
  cloud waits for it (#2322). Each attempt reads the report's template afresh, so an edit saved
  during a wait is what prints; after the print, before any mail, the pass reads the schedule again
  and skips it, unmailed and unrecorded, when the owner switched it off, deleted it or changed
  anything the attachment was made from meanwhile: its report, format, period, language or name
  (`ScheduleChangedWhilePrinting`). A send it did not reach is
  recorded as failed, with its row in the history, like any other; a schedule deleted while it
  printed does not end the pass. An
  answer that does not start as a PDF, or is over 50 MB, is refused rather than mailed. A send now from the screen is not retried. A self-hosted
  installation does none of this.
  **Playwright moves together:** the hosted renderer pins the same Playwright (and with it the
  same headless shell) as `frontend/package-lock.json`, which is what makes the bytes the same; a
  bump here is announced to the hosting side in the same release.
- **The register of accepted deviations is her `SPEC/afwijkingen.json`, and it is the one place** (v4.4, 21 September 2026, A1–A34, and A35–A36 of 25 September; numbers are never reassigned, gaps included). The repo cites it by number and carries no copy: `check-caption-figures.mjs` A19, `check-type-ladder.mjs` A15, `design-system.md` A16/A17, `report-cover-travels.test.tsx` A31, `render-preview-pane.tsx` A23, `report-print-document.tsx` A19. Her A16 and A19 carry a `geciteerdDoor` field naming the citer; A16–A34 carry `herkomst: "gereconstrueerd"` — the decision stands, the wording was rebuilt from the status of 14 September, her answers of 13 and 14 September and the inventory of 20 September. History: her sync of 19 September reset the file to v4.3 (A1–A15) and the repo carried A16–A34 in a reconstruction of its own from 20 September (report-builder-deviations.md, owner's point 28), deleted in the same commit that made her v4.4 the source, so no number ever stood in two files. Two series share a number: A21 withdraws the A5 (600) of her `ANTWOORD-ontwerpsysteem-2`; the A5 of the register itself (the 9px floor off the phone) stands. A35 (L8-06: the browser's own leave question in `saving`, `failed` and `offline`) and A36 (L2-84: the version initial in the header's shape, no tooltip) were entered by the build at her request of 25 September (evening), with that date; her master copy has to carry them, or her next sync takes them out again. `bronnen.mjs` reads the file from the SPEC root of `refHtml`; without her package it reports MISSING as undeliverable, and on a box with no `local.config.json` at all — CI among them, which runs `design:check` since #1592 — it says NOT RUN and reads nothing.

## PDF fonts

The report cover, running header, footers and wordmark render in the app's
Hanken Grotesk stack, embedded as a base64 `data:` `@font-face` (`frontend/src/lib/report-font.ts`).
The renderer host has no Hanken installed and `/render/report-pdf` blocks all network egress, so a
bare `font-family` change would silently fall back to DejaVu Sans. Details and the regeneration
snippet: [design-system.md](design-system.md).

## Her paper rules, held by tests

**Six paper rules of hers on the sheet (blok 4 of #789, 21 September 2026,
`report-paper-rules.test.tsx`)**: a block with no title of its own prints the default name of
its type, never its id or "Untitled" (her §20, `paperWidgetTitle`); axis ticks stand on her
token `--c-axis-tick` (J11, the sheet's own tick constant) while the flow's links keep the dashboard's
derived tick ink; the values riding the bars and the donut legend's figures are body type with
tabular figures — never the serif at 10.5 (R21); the legend's Other says how many items it
holds (`paper.otherCount` + `_plural`, her §26.2); a category nobody budgeted prints
`paper.noBudget` in the budget cell while variance and utilisation keep the not-measured mark
(s4 #118); a previous period of € 0,00 keeps the mark and prints the planner's `delta` beside
it in the figure face (`data-statement-undivided-delta`, her §26.4). The repairs live in the
guarded print document and landed by the maintainer's `APPLY-789-paper.py`, which turned the
strict expected failures (`untilApplyscript789`, the #1116 contract) into ordinary tests.

**A date on a report axis is a date (#1269 rule 70; her answer of 21 September 2026, "alleen
lijn"):** the generic chart reads its form off the block's type AND its axis
(`loose-date-axis.ts:drawnForm`) — a `bar` or `stacked_bar` whose first dimension is `date` (the
planner's day grain; `month`, `week`, `year` and every category are buckets a bar may claim) draws
as a line, and is a bar again the moment the reader groups by week or month. Nothing is said in
the inspector and nothing is greyed ("de keuze is er simpelweg niet"), and a report saved as a
bar on a date axis prints the same way without a migration. The "vormkiezer" her sentence names
does not exist here — a block is added by type from the library and never changes its picture
(her §20) — so the rule is held where the only free variable is, the axis. On that axis the line
stands on time (`dataKey="ts"`, `scale="time"`, `withMeasuredGaps` breaking the line over a hole:
her "een gat is een gat") while the ledger, the legend and the stamped totals keep reading the
planner's rows; a bucket axis is unchanged. `loose-date-axis.test.ts`,
`report-print-time-axis.test.tsx`; `report-print-axes.test.ts` finds the two time-capable axes by
`xKey`. Open under rule 70: the sparkline places its monthly points by index — month buckets,
not loose dates, so her answer leaves it as it is.
