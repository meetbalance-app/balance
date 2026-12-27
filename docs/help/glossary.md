<!-- help
group: system
order: 60
summary: Every word Balance uses that does not explain itself, one line each, with a link to where it is covered properly.
keywords: glossary, words, terms, meaning, definition, jargon, what is, what does this mean, vocabulary, kruispost, envelope, buffer, safe to spend, rollover, provenance
-->

# Words this app uses

Every word Balance uses that does not explain itself, with one line saying what it means here. Where a word is narrower than its everyday sense — and most of them are — the narrowing is the definition. Follow the link at the end of a line to where it is covered properly.

## Money

What the figures count, and what they leave out.

### Assets − liabilities {#g-assets-liabilities}
<!-- src: backend/app/services/net_worth.py sym: LIABILITY_KINDS -->

The net-worth leg for the items you keep under Holdings: property, vehicles and money owed to you, minus mortgages, loans and credit. Only items still active count; the type decides the side, not the sign. → [A house, a car, a mortgage, a loan](property-and-debt.md)

### Age of money {#g-age-of-money}
<!-- src: backend/app/services/age_of_money.py sym: age_of_money_series -->

How long ago the money you are spending today arrived. Balance matches each payment out against the money that came in, oldest money first, and counts the days between; the figure is the average over your last ten payments. It says how far ahead of yourself you are living — a month of it means you are spending money earned a month ago. It is a report block and a line rather than a number on a card, because a trend among standings gets read as a standing. → [Reports](reports.md)

### Available buffer {#g-available-buffer}
<!-- src: backend/app/services/buffer.py sym: compute_buffer_in_base fig: buffer.v1 -->

What is in your active payment accounts right now, less payments your bank has not booked yet, each currency converted to the base currency. Savings, card, broker and loan accounts are not in it. → [Safe to spend](safe-to-spend.md)

### Base currency {#g-base-currency}
<!-- src: backend/app/services/base_currency.py sym: ledger_has_data -->

The one currency every total is in; other currencies convert at the European Central Bank's rate. The country sets it at the first start — its own currency, where that bank quotes one — and under Settings → Country and time zone it can change until the first account, asset, transaction or budget arrives. Then it is fixed. → [Setting up](getting-started.md)

### Based on a {count} month average {#g-based-on-month-average}
<!-- src: backend/app/services/forecast.py sym: build_forecast_in_base -->

How many completed months the forecast's baseline was built from — what it found, up to the six it looks back over. It describes the expense side only; income is worked out a different way. → [What is coming](forecast-and-subscriptions.md)

### Cash flow {#g-cashflow}
<!-- src: backend/app/services/cashflow.py sym: compute_cashflow_in_base fig: cashflow.v1 -->

Income minus expenses over the period you chose, counted only on active bank-linked accounts you have not left out, never a manual one. Internal transfers, payments to an IBAN you own, merged duplicates and excluded categories are all left out. → [What Balance does with your money](what-balance-does.md)

### Currency exposure {#g-currency-exposure}
<!-- src: backend/app/api/v1/endpoints/dashboard_reports.py sym: get_currency_exposure -->

Your accounts in foreign currencies, valued in the base currency. It is a net position, so a foreign card debt counts; investments and crypto wallets are not in it.

### Daily allowance {#g-daily-allowance}
<!-- src: backend/app/services/safe_to_spend.py sym: build_safe_to_spend_in_base fig: per_day.v1 -->

Safe to spend divided by the days left in this month, today counted. It never goes below zero, and it is withheld rather than shown as zero when it cannot be measured. → [Safe to spend](safe-to-spend.md)

### Expenses {#g-expenses}
<!-- src: backend/app/services/cashflow.py sym: compute_cashflow_in_base fig: expenses.v1 -->

Every amount below zero in the period, added up, counted only on active bank-linked accounts you have not left out and never a manual one. Transfers between your own accounts are left out, so moving money to savings is not spending. Another currency is converted at the latest ECB rate first; with a rate missing, the figure is withheld, never estimated.

The gauge shows it as money leaving, with a minus. The explanation adds up the same amounts as a size — the two are the same figure read from two sides, which is why the panel's total carries the gauge's sign rather than the raw magnitude.

### Financial well-being {#g-financial-well-being}
<!-- src: backend/app/services/financial_health.py sym: compute_financial_health fig: financial_health.v2 -->

A score out of 100 from four equal parts: savings goals on track, budgets kept, net-worth growth, fixed costs against income. A part that cannot be measured is dropped and the rest rescaled — and below three measurable parts there is no score, only a dash: two parts cannot carry a reading of everything.

### Fixed-cost ratio {#g-fixed-cost-ratio}
<!-- src: backend/app/services/financial_health.py sym: compute_financial_health -->

The health score's fourth part: recurring charges Balance is reasonably sure of, against the income of the last whole month Balance saw — a full month of charges against a full month of income. Until at least one recurring charge has been recognized, and until there is a month the ledger covered from its first day, the part is dropped rather than scored: none found is not a ratio of zero.

### Grown {#g-grown-net-worth}
<!-- src: frontend/src/components/dashboard/net-worth-breakdown.ts sym: netWorthSpan -->

The change in your net worth over the last twelve whole months — today's figure minus the earliest day in that window. Today's end is recomputed on every read, so it moves during the day.

### Income {#g-income}
<!-- src: backend/app/services/cashflow.py sym: compute_cashflow_in_base fig: income.v1 -->

Every amount above zero in the period, added up, counted only on active bank-linked accounts you have not left out and never a manual one. Transfers between your own accounts are left out, so money arriving from your own savings is not income. Another currency is converted at the latest ECB rate first; with a rate missing, the figure is withheld, never estimated.

Not the same as **Cash flow**, which is this figure minus expenses.

### Income sources {#g-income-sources}
<!-- src: backend/app/api/v1/endpoints/dashboard_trends.py sym: income_sources_in_base -->

Who paid you during the period shown, grouped by counterparty name — or the description where there is none — ranked by total, every payer. Counted on the same transactions as Income: active bank-linked accounts only, no payer that is an IBAN of your own, and no internal transfers, duplicates or excluded categories.

### Net worth {#g-net-worth}
<!-- src: backend/app/services/net_worth.py sym: compute_net_worth_traced fig: net_worth.v1 -->

Everything you hold minus everything you owe: your active accounts, investments, crypto and the possessions you entered, less the debts you entered. Crypto counts at its last wallet sync, not today's price. → [A house, a car, a mortgage, a loan](property-and-debt.md)

### Monthly burn {#g-monthly-burn}
<!-- src: backend/app/services/safe_to_spend.py sym: build_monthly_burn_traced fig: monthly_burn.v1 -->

What you usually spend in a month, taken as a trimmed mean of the last six: with five or more months of spending the highest and the lowest are dropped, so one exceptional month does not set the figure. → [Safe to spend](safe-to-spend.md)

### No exchange rate available {#g-no-exchange-rate-available}
<!-- src: backend/app/services/fx.py sym: to_eur -->

Shown when Balance holds no rate for a currency you own. The amount is not converted at one-to-one: every total touching it is withheld and printed as a dash — not measured, never zero. → [When a figure is not what you expected](figure-not-right.md)

### Not covered by income {#g-topped-up-from-savings}
<!-- src: frontend/src/components/dashboard/cashflow-waterfall.tsx sym: drawerToppedUp -->

The period's shortfall at the foot of the money-flow drawer: spending beyond income, shown as a positive amount. It names no source for the money, and it is not a per-category figure.

### On {date} an account was added {#g-on-date-an-account-was-added}
<!-- src: backend/app/services/net_worth_entries.py sym: LEG_ACCOUNT -->

The note on the net-worth trend naming the day your line gained an item — account, investment, wallet, possession or debt — rather than changed in value. It reads the first day the item's value is known, which a backdated valuation moves back, when that comes before your first daily reading; otherwise it is the first daily reading that holds the item.

### Paid in yourself {#g-paid-in-yourself}
<!-- src: frontend/src/components/dashboard/net-worth-breakdown.ts sym: netWorthSpan -->

Income minus spending over the twelve months the line covers, on bank-linked accounts only: the part of your net-worth change you put there rather than earned. Transfers between your own accounts do not count.

### Possible double charge {#g-possible-double-charge}
<!-- src: backend/app/services/insights.py sym: _duplicate_charge -->

An alert for exactly two recent payments out to the same merchant for the same amount, days apart. A third silences it; a charge already recognized as a subscription never raises it. It merges nothing. → [Duplicates](duplicates.md)

### post {#g-post-money-flow}
<!-- src: backend/app/api/v1/endpoints/_dashboard_helpers.py sym: _external_cashflow_filter -->

One column of Money flow — a spending category's total for the period, never a single transaction. Money moved between your own accounts is not in it, nor is anything on a manual account.

### rate from {date} — may be out of date {#g-rate-may-be-out-of-date}
<!-- src: frontend/src/components/dashboard/currency-exposure-card.tsx sym: STALE_AFTER_HOURS -->

The warning beside currency exposure when the oldest rate behind it is a day old or more. The figure is not withheld — and the date named is the newest rate, not the stale one.

### Rates from the ECB, once a day at 16:00 {#g-rates-from-the-ecb}
<!-- src: backend/app/main.py sym: _scheduled_fx_refresh -->

The exchange rates Balance converts with are the ECB's reference rates, fetched each morning — so they are the previous working day's, and two or three days old over a weekend. Crypto comes from CoinGecko.

### Runway {#g-runway}
<!-- src: backend/app/services/safe_to_spend.py sym: build_runway_traced fig: runway.v1 -->

How many months your available buffer lasts at your usual monthly spending — the buffer divided by the monthly burn. It is a division and not a sum, so it is withheld rather than estimated when either half is missing. → [Safe to spend](safe-to-spend.md)

### Reliability {#g-reliability-forecast}
<!-- src: backend/app/services/forecast.py sym: build_forecast_in_base fig: confidence.v2 -->

A 0–100 score for how much weight this month's forecast can carry — history, month elapsed, income arrived, steadiness of past months. The cone around the line is that score, not a range of outcomes. → [What is coming](forecast-and-subscriptions.md)

### Safe to spend {#g-safe-to-spend}
<!-- src: backend/app/services/safe_to_spend.py sym: build_safe_to_spend_in_base fig: safe_to_spend.v2 -->

What is in your payment accounts right now, minus recurring bills due before month end and what is open on your cards. Savings, broker and loan accounts are not in it, and only bills it has seen recur count. → [Safe to spend](safe-to-spend.md)

### Salary not received {#g-salary-not-received}
<!-- src: backend/app/api/v1/endpoints/dashboard_trends.py sym: get_insights -->

A warning that no salary-category deposit has arrived since the 1st of this month, once your set pay day has passed. A salary paid on the last day of last month still counts as missing.

### savings rate {#g-savings-rate}
<!-- src: backend/app/api/v1/endpoints/_dashboard_helpers.py sym: build_month_forecast -->

The share of this month's projected income the forecast expects you to keep. Internal transfers do not count, and where recurring income categories are known, a bonus or refund is not income. → [What is coming](forecast-and-subscriptions.md)

### Spending pulse {#g-spending-pulse}
<!-- src: backend/app/api/v1/endpoints/dashboard.py sym: get_daily_spend -->

Spending per day over the period you chose, counted on the same transactions as the Expenses figure — bank-linked accounts only, no transfers to your own accounts, nothing left out of totals — and grouped by booking day, as Expenses is. A day Balance cannot convert stays blank.

### Total spending {#g-total-spending}
<!-- src: backend/app/api/v1/endpoints/_dashboard_helpers.py sym: build_category_spend_trace fig: category_spend.v1 -->

Everything that went out over the period shown, split into what a category holds and what none does. The two halves reconcile to the Expenses figure, so the donut and the bar chart above it count the same money once — except a split with a part in a category left out of the totals, which they count per part. → [What came in and what went out](money-in-and-out.md)

### Spent {ratio}× your usual at {name} {#g-spent-ratio-your-usual-at-name}
<!-- src: backend/app/api/v1/endpoints/dashboard_trends.py sym: get_insights -->

What you have spent at one counterparty since the 1st, against its average month over the three before. Only a big enough jump on big enough amounts raises it, and only the largest is shown.

### Value of holdings {#g-value-of-holdings}
<!-- src: frontend/src/components/dashboard/net-worth-breakdown.ts sym: netWorthSpan -->

What is left of the last twelve months' net-worth change once the money you paid in is taken off: mostly your holdings changing in value.

### {pct}% of your income depends on one source {#g-income-depends-on-one-source}
<!-- src: frontend/src/components/dashboard/income-sources.tsx sym: CONCENTRATION_SIGNAL -->

The share of the period's income that came from your single largest payer, measured against every source and counted on the same transactions as Income. It waits until that payer has paid you at least twice, and the wording appears only from 75% up.

## Your bank, and what comes over the link

The vocabulary of the connection itself.

### A connection is valid for 90 days {#g-connection-valid-90-days}
<!-- src: backend/app/services/enable_banking.py sym: start_auth -->

Balance asks for the longest read access your bank grants, 90 days if it says nothing; no setting changes it. The date shown beside a connection is the bank's own answer, which can be shorter. → [Your banks](banks-and-consent.md)

### Acceptgiro {#g-acceptgiro}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: parseRemittance -->

A payment from a pre-printed Dutch giro slip, now largely retired. The badge only repeats what your bank wrote on the first line of its own text; Balance works nothing out.

### access until {#g-access-until}
<!-- src: backend/app/services/enable_banking.py sym: start_auth -->

The day this bank session's read access runs out — each session has its own. Balance asks for the bank's maximum (90 days if unstated) and shows what it granted; no setting can extend it. → [Your banks](banks-and-consent.md)

### Account kind {#g-account-kind}
<!-- src: backend/app/services/buffer.py sym: _buffer_conditions -->

Whether Balance treats an account as checking, savings, card, broker or loan. Savings, card, broker and loan balances stay out of your buffer, which Safe to spend starts from; an untyped account counts as payment. → [Safe to spend](safe-to-spend.md)

### Account type — Personal / Business {#g-account-type-personal-business}
<!-- src: backend/app/services/enable_banking.py sym: psu_type -->

Which kind of customer you are at the bank you are linking. It decides which banks the picker offers, and a mismatch with your account can make the authorization fail or return the wrong accounts.

### App ID {#g-app-id}
<!-- src: backend/app/services/enable_banking.py sym: _make_jwt -->

The identifier of the application you registered with Enable Banking. It travels with every call Balance makes to your banks, so the bank sees them as coming from that application. → [Configuration reference](../self-hosting/configuration.md)

### Balance after {#g-balance-after}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: balanceAfter -->

The account's balance right after this booking, exactly as your bank reported it. Balance never recomputes it, and it shows only on rows where the bank sent one.

### Balance check — Stored balance / Derived from transactions {#g-balance-check-stored-vs-derived}
<!-- src: backend/app/api/v1/endpoints/accounts.py sym: _derived_balance -->

Stored is the balance on record for the account; Derived is what its transactions add up to, on a linked account from its first recorded balance. With nothing missing they are equal. → [Balances](balances.md)

### Balance never deletes transactions during a regular sync {#g-sync-never-deletes}
<!-- src: backend/app/services/sync_service.py sym: _upsert_transactions -->

The promise holds: a sync only inserts and updates, and only a reset you asked for removes rows. Transactions leave your figures other ways — a reversible merge, a deleted account, a deactivated duplicate. → [Your banks](banks-and-consent.md)

### Bank sync {#g-psd2-sync}
<!-- src: backend/app/schemas/transaction.py sym: import_source -->

The origin label a transaction gets when its id carries no other prefix — inferred, not recorded. Enable Banking and SimpleFIN Bridge rows get it, and so can an imported file, so it does not prove a bank sent the row.

### Booked {#g-booked}
<!-- src: backend/app/models/transaction.py sym: booking_date -->

The day your bank cleared the transaction — the date every period filter, total and month boundary is drawn on. Not always the day you paid: the spending heatmap groups by the bank's payment date.

### Certificate (PEM with private key) {#g-certificate-pem-private-key}
<!-- src: backend/app/services/enable_banking.py sym: _make_jwt -->

The private key Enable Banking gave you, which Balance uses to sign every request to them. Despite the name it is never presented as a TLS certificate — it only signs. → [Your banks](banks-and-consent.md)

### check digits match / do not match {#g-iban-check-digits}
<!-- src: frontend/src/lib/iban.ts sym: ibanCheckDigitsValid -->

The line under the IBAN field saying whether its check digits agree with the rest, checked on your own device. It is a warning, not a gate: an IBAN that fails can still be saved.

### consent {#g-consent}
<!-- src: backend/app/services/enable_banking.py sym: start_auth -->

Your bank's standing permission for Balance to read the accounts you picked in one connection. It cannot renew itself: when it lapses, reading stops until you log in at the bank again. → [Your banks](banks-and-consent.md)

### Counterparty {#g-counterparty}
<!-- src: backend/app/services/sepa_remittance.py sym: refine_counterparty_name -->

The other side of a payment — who you paid, or who paid you. Balance tidies the name rather than copying it verbatim, so it can read differently here from on your bank statement. → [Categories and rules](categories-and-rules.md)

### Credit card {#g-credit-card-account-kind}
<!-- src: backend/app/services/card_balance.py sym: CARD_KIND -->

The account kind for a card settled from another account. What it holds is money already spent and not yet paid off: never in your buffer, and set aside by Safe to spend. → [Credit cards](credit-cards.md)

### Creditor ID {#g-creditor-id}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: parseRemittance -->

The SEPA creditor identifier of the party collecting a direct debit, read from the text after your bank's "Incassant:" label. Nothing checks it against the SEPA register, and no rule, match or total uses it.

### derived from the account name {#g-derived-from-the-account-name}
<!-- src: backend/app/services/sync_service.py sym: _seed_account_kind_with_source -->

The note under a synced account's type saying Balance guessed it from words in the account name, not from anything the bank sent. A type the bank stated shows no note. → [Credit cards](credit-cards.md)

### Derived from transactions {#g-derived-from-transactions}
<!-- src: backend/app/api/v1/endpoints/accounts.py sym: _derived_balance -->

A linked account's first recorded balance plus every transaction booked since; any other account's transactions from zero. Merged duplicates left out. A gap means rows the bank and Balance do not share. → [Balances](balances.md)

### Direct debit {#g-direct-debit}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: paymentBadgeFromCode -->

A badge repeating what your bank called the booking: money collected from your account by the payee under a mandate. Balance verifies nothing behind it, and a booking your bank did not name carries none.

### Enable Banking {#g-enable-banking}
<!-- src: backend/app/services/enable_banking.py sym: EnableBankingClient -->

The licensed provider Balance reads your bank through, rather than connecting to the bank itself; you register your own application there. The access is read-only — accounts, balances and transactions — and cannot move money. → [Your banks](banks-and-consent.md)

### Full reset + reload {#g-full-reset-reload}
<!-- src: backend/app/services/sync_service.py sym: force_sync_account -->

Deletes what the bank sent for one account from a date you give, then fetches it again. Imported statements, older rows and rows you filed by hand stay; the database is copied first. → [Your banks](banks-and-consent.md)

### IBAN {#g-iban}
<!-- src: backend/app/services/transfer_matcher.py sym: match_internal_transfers -->

The international account number, and in Balance the key almost everything is matched on: accounts merged, imported statements attached, transfers recognized. Without one, the transfer matcher falls back to name and description. → [Moving money between your own accounts](moving-money.md)

### Internal transfer {#g-internal-transfer}
<!-- src: backend/app/services/transfer_matcher.py sym: match_internal_transfers -->

Money moving between two accounts you hold. It counts as neither income nor spending, so it never shows up as money earned or money gone. → [Moving money between your own accounts](moving-money.md)

### Mandate {#g-mandate}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: parseRemittance -->

The SEPA direct-debit authorization reference a company quotes when it collects from you — it identifies the contract even when the company's name drifts. It shows only on banks that write the word "Machtiging".

### Manual account {#g-manual-account}
<!-- src: backend/app/models/account.py sym: is_manual -->

An account you added yourself rather than through a bank link — savings, checking, credit card or broker — holding the balance you typed. Cash is not a type of its own: type it savings or checking. → [Balances](balances.md)

### Manual accounts {#g-manual-accounts}
<!-- src: backend/app/services/transfer_matcher.py sym: match_internal_transfers -->

An account you add yourself rather than through a bank link: you type its starting balance, and Balance moves it from there by the cash transactions you enter and by matched transfers, either direction. → [Balances](balances.md)

### Mark as internal transfer {#g-mark-as-internal-transfer}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: _CAT_INTERNAL -->

Files this transaction as a move between your own accounts, so it drops out of income, expenses and spending. Unmarking does not give the old category back — the row falls to Uncategorized. → [Moving money between your own accounts](moving-money.md)

### Matched counter-entry {#g-matched-counter-entry}
<!-- src: backend/app/services/transfer_matcher.py sym: matched_transfer_id -->

The transaction on the other side of a transfer Balance has paired. Both sides stop counting as income or spending. A transfer where Balance could only see one side has none. → [Moving money between your own accounts](moving-money.md)

### Own account / This is an account of my own {#g-own-account}
<!-- src: backend/app/models/account.py sym: is_own_account -->

Marks an account as one your household holds, so money reaching its IBAN is a transfer between your own accounts rather than spending — and stays out of cash flow, spending totals and envelope spend. → [Moving money between your own accounts](moving-money.md)

### PDF / statement import {#g-banking-pdf-statement-import}
<!-- src: backend/app/schemas/transaction.py sym: import_source -->

The source mark on a transaction read from a file you uploaded in the import dialog — CSV as well as PDF. A file sent through the backend's API import is marked Bank sync instead. → [Importing a statement](importing.md)

### Periodic {#g-periodic-badge}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: paymentBadgeFromCode -->

Your bank's own word for this payment: a standing order it repeats on a schedule. It is not Balance's own recurring-payment detection, which can disagree with the badge on the same row.

### PSD2 {#g-psd2}
<!-- src: backend/app/api/v1/endpoints/sync.py sym: list_aspsps -->

The EU rule that lets an app read your bank data once you have consented. Balance uses the read-only half only: it can see your accounts, and never moves money. → [Your banks](banks-and-consent.md)

### PSD2 coverage window {#g-psd2-coverage-window}
<!-- src: backend/app/services/bank_statement_import.py sym: build_bank_import_preflight -->

The period your account already holds transactions for, starting at the oldest row that did not come from a reviewed statement import. Statement rows inside it arrive unchecked, but check one and it imports. → [Importing a statement](importing.md)

### Raw payload {#g-raw-payload}
<!-- src: backend/app/services/sync_service.py sym: raw_payload -->

The whole record your bank sent for one booking — not quite raw: Balance adds a city field and its own sync block, and rewrites the lot on every sync. Typed or imported rows have none.

### Redirect URL {#g-redirect-url}
<!-- src: backend/app/core/config.py sym: ENABLE_BANKING_REDIRECT_URL -->

The address your bank returns you to after you sign in — your dashboard's own address ending in /api/v1/sync/callback, matching what you registered with Enable Banking character for character. Not the backend's port. → [When Balance shows an error](errors.md)

### Reference (kenmerk) {#g-reference-kenmerk}
<!-- src: frontend/src/components/dashboard/transaction-parsing.ts sym: parseRemittance -->

The text a payment carries after the Dutch label "Kenmerk:" in your bank's remittance lines, shown as it stands. Display only — nothing matches, categorizes or reconciles on it.

### Reload transactions {#g-reload-transactions}
<!-- src: backend/app/services/sync_service.py sym: force_sync_account -->

Fetches one account again from a date you pick, deleting nothing: stored rows are overwritten, the balance taken again, then transfers and categories recomputed across your whole history. Rows you edited yourself are skipped. → [Your banks](banks-and-consent.md)

### Refresh link {#g-renew-now-renew-all}
<!-- src: frontend/src/lib/reconnect-bank.ts sym: startBankReconnect -->

One login at your bank granting its longest read access again (90 days if unstated). It fetches nothing itself — your history is unchanged and new transactions arrive with the next sync. Where a bank holds several authorizations, this renews the one that ends first. → [Your banks](banks-and-consent.md)

### Restore link {#g-restore-link}
<!-- src: frontend/src/components/dashboard/accounts-panel.tsx sym: missingLinkedCount -->

Reopens the bank-connect dialog for a connection needing attention. It re-authorizes nothing by itself: you sign in again. The counter beside 'Restore all missing' is narrower, so a link can show while it reads zero. → [Your banks](banks-and-consent.md)

### Restore link / Restore needed {#g-banking-restore-link-restore-needed}
<!-- src: frontend/src/components/dashboard/accounts-panel.tsx sym: statusFlags -->

The warning and button on a bank link Balance cannot read — there is no working session behind it. The button does not repair it: it opens the ordinary connect-a-bank dialog, so you authorize afresh. → [Your banks](banks-and-consent.md)

### Settlement account {#g-settlement-account}
<!-- src: backend/app/services/transfer_matcher.py sym: CARD_SETTLEMENT_WINDOW_DAYS -->

The IBAN you pay a credit card at. You tell Balance which it is, because the bank never sends it, so the monthly payment reads as a transfer rather than the same spending counted twice — in each month the card shows that payment arriving. → [Credit cards](credit-cards.md)

### Settlement IBAN {#g-settlement-iban}
<!-- src: backend/app/models/account.py sym: settlement_iban -->

The account your credit-card bill is paid to, not the one it comes from. Your bank never sends it, so you record it yourself; doing so stops the card's spending being counted twice in each month the card shows the payment arriving. → [Credit cards](credit-cards.md)

### Sync interval (hours) {#g-sync-interval-hours}
<!-- src: backend/app/core/config.py sym: SYNC_INTERVAL_HOURS -->

How many hours between automatic syncs — six by default; Settings steps through 1, 2, 3, 4, 6, 8, 12 and 24, the API up to a week (168). A run does more than fetch transactions: it refreshes balances, re-matches transfers and re-categorizes. → [Configuration reference](../self-hosting/configuration.md)

### Sync overlap (days) {#g-sync-overlap-days}
<!-- src: backend/app/services/sync_extractors.py sym: _resolve_transaction_window -->

How far back each follow-up sync re-reads, counted from the newest transaction Balance already holds rather than from today, so a late booking is still picked up. Seven days by default.

### This is an account of my own {#g-this-is-an-account-of-my-own}
<!-- src: backend/app/services/own_account_ibans.py sym: own_iban_select -->

A checkbox saying the account is yours, so money sent to its IBAN stops counting as spending and can be paired with the other half of the transfer. It is on by default. → [Moving money between your own accounts](moving-money.md)

### Token expires in {days}d {#g-token-expires}
<!-- src: backend/app/services/sync_extractors.py sym: _resolve_token_status -->

Days left on whichever bank connection lapses first. At zero the bank refuses and no new transactions arrive; with more than one bank linked, the count says nothing about the others. → [Your banks](banks-and-consent.md)

### Transaction date {#g-transaction-date}
<!-- src: backend/app/models/transaction.py sym: transaction_date -->

The day the bank says the payment actually happened, not the day it cleared; the spending heatmap groups by it. Only a bank sync supplies one — an imported or hand-typed row has none.

### Transaction history (first sync) {#g-transaction-history-first-sync}
<!-- src: backend/app/services/sync_extractors.py sym: _effective_history_days -->

How far back Balance asks your bank for transactions. Despite the name it is not only the first sync: every later sync re-asks the whole window until your stored history reaches back that far. → [Your banks](banks-and-consent.md)

### Transfer window (days) {#g-transfer-window-days}
<!-- src: backend/app/core/config.py sym: TRANSFER_MATCH_WINDOW_DAYS -->

How many days apart the two sides of an internal transfer may be booked and still be paired: two by default, seven at most, counted in either direction. → [Moving money between your own accounts](moving-money.md)

### Unlink {#g-unlink}
<!-- src: backend/app/api/v1/endpoints/accounts.py sym: delete_account -->

In a bank's row menu on the accounts panel (on a phone: Disconnect, in Settings → Bank connections) it revokes the bank's whole permission. The account card's button is Hide: the transactions stay listed but count nowhere, envelopes included. Neither leaves a manual account. → [Your banks](banks-and-consent.md)

### Value date {#g-value-date}
<!-- src: backend/app/models/transaction.py sym: value_date -->

The date your bank uses for interest, shown only when it differs from the booking date. No figure or filter in Balance is calculated from it.

### your floor of {threshold} {#g-your-floor-of-threshold}
<!-- src: frontend/src/components/dashboard/safe-to-spend-card.tsx sym: low_balance_threshold -->

The lowest 'warn me below' amount you set on a payment account — savings, card, broker and loan accounts are left out. The line only shows when your projected low point falls under it. → [Safe to spend](safe-to-spend.md)

## Sorting transactions

How a transaction gets a category, and who decided.

### Categorization rule {#g-categorisation-rule}
<!-- src: backend/app/services/categorization.py sym: _evaluate_rule_stage -->

A pattern you write over a description, counterparty or IBAN, filing matches into a category. It never beats an internal transfer or one you set by hand, and money out cannot become income. → [Categories and rules](categories-and-rules.md)

### Categorized by smart matching {#g-categorised-by-smart-matching}
<!-- src: frontend/src/components/dashboard/transaction-category-cell.tsx sym: CategoryCell -->

The marker meaning the engine filed the category from what you corrected on that counterparty before — or, on an older transaction, from its model, which now only proposes. It carries no percentage. → [Categories and rules](categories-and-rules.md)

### Categorization governance {#g-categorization-governance}
<!-- src: frontend/src/components/settings/sections/categorization-governance.tsx sym: CategorizationGovernanceSection -->

The settings screen about how your transactions were sorted: one sentence with two counts, one bar, the waiting count with the way to Questions beside it, your rules, the switch for proposals from an external model, the Re-sort button, and Start over at the foot. It holds no confidence bar and no stage-order editor. → [Categories and rules](categories-and-rules.md)

### Categorization source {#g-categorization-source}
<!-- src: frontend/src/components/dashboard/transaction-cells.tsx sym: CAT_SOURCE_WORD -->

Which stage of the engine decided this transaction: Bank, Rule, Dictionary, Manual or Model's proposal. It does not record your own edits, so changing a category by hand leaves it as the engine last set it. → [Categories and rules](categories-and-rules.md)

### Category Memory {#g-category-memory}
<!-- src: backend/app/services/category_memory.py sym: lookup_category -->

What Balance has learned to file a counterparty as, keyed on IBAN or name. Only your own filing teaches it: corrections, and a counterparty whose hand-filed rows share one category. It runs after your rules. → [Categories and rules](categories-and-rules.md)

### Dictionary {#g-dictionary}
<!-- src: backend/app/services/merchant_lookup.py sym: lookup_merchant_match -->

The categorization stage that matches a payment's counterparty against a stored merchant list: a curated set shipped with Balance, the chain names of the Places list, and aliases your own corrections taught it. Yours wins. → [Categories and rules](categories-and-rules.md)

### Fallback {#g-fallback}
<!-- src: backend/app/services/categorization.py sym: _evaluate_default_fallback -->

The last stage of the categorization engine and the only one that always answers: anything above zero is proposed as Other Income, everything else, zero included, stays Uncategorized, at zero confidence. Its answer is never filed on its own. → [Categories and rules](categories-and-rules.md)

### Match / Suggestion / Waiting for you / Skipped (explain badges) {#g-explain-badges}
<!-- src: frontend/src/components/dashboard/decision-explain-drawer.tsx sym: decisionKind -->

The labels in a transaction's category explanation. On each step: Match where the step found a category, Suggestion where the model did, Skipped where the step did not answer. On the step that decided, *Waiting for you* instead when Balance kept its answer as a proposal and the transaction waits in Uncategorized; the category is then called the proposed one. No step shows a percentage or an id. → [Categories and rules](categories-and-rules.md)

### ML confidence threshold {#g-ml-confidence-threshold}
<!-- src: backend/app/services/categorization.py sym: _evaluate_ml_fallback -->

How sure the model must be before its answer counts at all. Balance sets it itself — 0.65, or higher where the model measured itself at its last retrain — and no screen offers it. Above it the answer is still never filed on its own: the transaction waits in Uncategorized with the answer as its proposal on Questions. → [How Balance learns](how-balance-learns.md#the-smart-model)

### Not yet sorted {#g-not-yet-sorted}
<!-- src: backend/app/services/categorization_governance.py sym: sorting_overview -->

The transactions waiting for you — Uncategorized, or without a category — counted under *Waiting for you* on Settings → Filing: what no stage could place, and every answer Balance kept as a proposal instead of filing it. Money in that no stage could place waits too, with Other Income as its proposal. → [Categories and rules](categories-and-rules.md)

### payment service {#g-payment-service}
<!-- src: backend/app/services/merchant_lookup.py sym: is_payment_channel -->

A counterparty that collects for a shop rather than being the shop — PayPal, Klarna, Mollie, Adyen and a dozen more. Balance knows them from a fixed built-in list, not from anything in your data.

### Sorted by itself {#g-recognised-merchant}
<!-- src: backend/app/services/categorization_governance.py sym: sorting_overview -->

The transactions Balance filed without you — by your rules and the memory, and by the merchant list and the description where they measured 98 % right for that kind of payment, read from the bank's code — counted in the one sentence on Settings → Filing, and in the share the questions pill shows, against the transactions it was asked about. A transaction you filed by hand, or by answering a question, stands outside both numbers. → [Categories and rules](categories-and-rules.md)

### Re-sort {#g-re-sort}
<!-- src: backend/app/api/v1/endpoints/tasks.py sym: _recategorize -->

The one button under Settings → Filing that runs the whole engine again: it drops the learned names no transaction you filed by hand still carries, reads the counterparty memory from what you filed by hand, retrains the model, matches transfers between your own accounts, then files again every transaction you have not filed yourself. It changes nothing you decided. → [How Balance learns](how-balance-learns.md#re-sort)

### Reset to automatic {#g-reset-to-automatic}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: reset_to_default -->

Only acts on a row you overrode. It forgets what that correction taught — the counterparty's memory, and the shop names it wrote when the row has a default to go back to — and hands the row back to the engine, which files it the way it would any row: an answer outside the 98% cut waits as a question. The counterparty's other rows the correction had re-filed are filed again without it; what your other hand-filed rows of that counterparty say still stands. → [Categories and rules](categories-and-rules.md)

### Stage {#g-stage-categorisation}
<!-- src: backend/app/services/categorization.py sym: _collect_deterministic_evidence -->

One step the categorization engine tries, in a fixed order that no screen changes. The earliest stage with a match wins — unless it would file money going out under an income category; then the next stage wins. → [Categories and rules](categories-and-rules.md)

### Stage / pipeline {#g-stage-pipeline}
<!-- src: backend/app/services/categorization.py sym: _collect_deterministic_evidence -->

One step of the categorization engine; the answer is the first stage in order that matched a category the amount's sign does not contradict. An internal transfer stops at stage one, nothing else is tried. → [Categories and rules](categories-and-rules.md)

### Stage trace {#g-stage-trace}
<!-- src: backend/app/services/categorization.py sym: _trace_step -->

Every categorization stage for one transaction, in order, with what each proposed — including the stages that never ran. More than one can match, and the first match is not always the one that decided. → [Categories and rules](categories-and-rules.md)

### Transaction Code {#g-transaction-code-stage}
<!-- src: backend/app/services/transaction_code.py sym: lookup_by_transaction_code -->

The categorization stage that reads your bank's own code for the kind of booking. Only a salary code names a category, and even that answer waits as a question rather than being filed. What the code mostly does is decide, together with the stage that answered, whether that answer is filed on its own or asked about. → [Categories and rules](categories-and-rules.md)

## Budgets and envelopes

Targets, pools, and what happens at the end of a month.

### /month {#g-monthly-equivalent}
<!-- src: backend/app/services/recurring_expenses.py sym: _MONTHLY_FACTOR -->

Every recurring charge restated as a monthly figure so different rhythms can be added together: a yearly bill counts one twelfth, a quarterly one a third. It uses the typical amount, not the last one. → [What is coming](forecast-and-subscriptions.md)

### Assign / Take back / Move to {#g-allocate-adjust}
<!-- src: backend/app/services/budget_envelopes.py sym: apply_manual_change -->

The three things the assign bar can do, and each one carries its own direction so you never type a minus: Assign puts an amount into an envelope, Take back returns it to Ready to assign, Move to sends it to another envelope. None of them sets a new total and none touches Spent. A move is written as a pair of adjustments carrying one shared id, so the two sides read as one handling. → [Budgets and envelopes](budgets-and-envelopes.md)

### Available {#g-available-envelope}
<!-- src: backend/app/api/v1/endpoints/budgets.py sym: _serialize_item fig: budget_board.v1 -->

What an envelope has left: what it opened with, plus what you budgeted, minus what it has spent. Negative means overspent. It is worked out fresh every time, in every month — a month that has been reads the same way as this one, so correcting something back there works through to today. → [Budgets and envelopes](budgets-and-envelopes.md)

### Budget {#g-budget}
<!-- src: backend/app/api/v1/endpoints/dashboard.py sym: get_categories -->

What a category that CARRIES a budget was budgeted over the period shown: each month's envelope where there is one, and the category's standing monthly ceiling for any month there is not. A budget sits at one level of a branch — either a category and its subcategories share one ceiling, or the subcategories carry their own and the one above them carries none — never both, because the spending of a subcategory is already counted against the one above it. Money carried in from before the period counts once, in the first month, so a leftover is never added twice. Zero means unbudgeted. → [Budgets and envelopes](budgets-and-envelopes.md)

### Budget adherence {#g-budget-adherence}
<!-- src: backend/app/services/financial_health.py sym: compute_financial_health -->

The share of your budgeted categories that stayed inside their ceiling for the period shown, worth up to 25 points of the health score. Spent and ceiling are the envelope board's: its subcategories, refunds and hand-kept accounts count, and the ceiling includes what the month carried in. A category is over when the board says it is. Archived envelopes and ones put aside do not count. → [Budgets and envelopes](budgets-and-envelopes.md)

### Budgeted {#g-budgeted}
<!-- src: backend/app/services/budget_envelopes.py sym: _get_or_create_envelope_for_category -->

This month's allocation to an envelope, kept apart from the balance carried in — Opening plus Budgeted is the month's budget. A new month opens at the category's standing monthly budget until you change it. → [Budgets and envelopes](budgets-and-envelopes.md)

### Carry deficit to next month {#g-carry-deficit-to-next-month}
<!-- src: backend/app/services/budget_envelopes.py sym: _compute_preview_item -->

A month-close setting, and one the board no longer reads. It decides what the close WRITES for an overspent envelope; what you see is worked out from your transactions instead, and there a shortfall never opens the next month — the envelope starts at zero and the shortfall comes out of Ready to assign. The month it happened keeps its red. → [Budgets and envelopes](budgets-and-envelopes.md)

### Close {month} {#g-close-month}
<!-- src: backend/app/services/budget_envelopes.py sym: close_month -->

A button Balance no longer has. Until September 2026 the Envelopes screen (then called Budgets) ended in a foot that locked a month's envelopes and wrote what each one carried; it is gone, and so is the Reopen beside it. What an envelope holds is worked out from your own transactions every time the screen is drawn, so nothing has to be locked for the balance to carry. → [Budgets and envelopes](budgets-and-envelopes.md)

### Committed to {count} recurring charges {#g-committed-to-count-recurring-charges}
<!-- src: backend/app/api/v1/endpoints/dashboard.py sym: get_safe_to_spend -->

How many recurring charges are still to leave your account before this month ends — one per detected pattern, not per payment. A charge past its expected day stays in until the payment appears at your bank, booked or pending. → [Safe to spend](safe-to-spend.md)

### Contract end date {#g-contract-end-date}
<!-- src: backend/app/services/alerts.py sym: _subscription_notice_alerts -->

The day your contract term ends, typed in by you — Balance never detects it. With a notice period filled in too, it warns you before the cancel-by date. Leave either empty and nothing happens. → [What is coming](forecast-and-subscriptions.md)

### Detected cadence {#g-detected-cadence}
<!-- src: backend/app/services/recurring_expenses.py sym: _classify_cadence -->

How often Balance reads a charge as repeating — weekly, monthly, quarterly or yearly. It is a reading, not a setting: the Billing cycle beside it is yours to override, and detection never overwrites your choice. → [What is coming](forecast-and-subscriptions.md)

### Envelope budgets {#g-envelope-budgets}
<!-- src: backend/app/services/budget_rollover.py sym: derive_available_series_in_base -->

One pot per category per month, filled from this month's income. What is left carries into next month by itself, in every category and in full: there is nothing to switch on, and a target does not cap it. What was overspent does not carry: that envelope opens the next month at zero and the shortfall comes out of Ready to assign. → [Budgets and envelopes](budgets-and-envelopes.md)

### Excluded categories {#g-excluded-categories}
<!-- src: backend/app/models/category.py sym: is_excluded_from_cashflow -->

Categories left out of totals — two ship that way, One-off income and Construction deposit, and you can switch any category either way — so their transactions drop out of income, expenses, cash flow, envelope spend and the burn rate behind safe to spend. In envelope spend and every category figure, a split counts part by part: a part under one drops out, the others still count. Net worth does not move: balances are not built from transactions. → [Categories and rules](categories-and-rules.md)

### Median amount {#g-median-amount}
<!-- src: backend/app/services/recurring_expenses.py sym: typical_amount -->

The typical charge for a recurring item — the middle of its charges, not their average, so one odd month cannot drag it. If the last three settled at a new level, they take over. → [What is coming](forecast-and-subscriptions.md)

### Next opening {#g-next-opening}
<!-- src: backend/app/services/budget_rollover.py sym: derive_available_series_in_base -->

What this envelope will start next month with: everything left in it, in full — a target does not cap it — and zero where the month ends in the red. → [Budgets and envelopes](budgets-and-envelopes.md)

### Notice period (days) {#g-notice-period-days}
<!-- src: backend/app/services/alerts.py sym: _subscription_notice_alerts -->

How many days before a contract ends you must give notice. Balance subtracts it from the end date to get your cancel-by date, and warns ahead of that. Without an end date it raises nothing. → [What is coming](forecast-and-subscriptions.md)

### Opening {#g-opening-envelope}
<!-- src: backend/app/services/budget_rollover.py sym: derive_available_series_in_base -->

What last month left in this envelope: whatever it had over, and never less than zero. Every category carries what it has over; it is zero only where last month ended in the red, because a shortfall is not carried forward. Nothing has to be closed for it to be there. → [Budgets and envelopes](budgets-and-envelopes.md)

### Pending cancel {#g-pending-cancel}
<!-- src: backend/app/services/alerts.py sym: _subscription_notice_alerts -->

A status you set on a subscription yourself: notice given, contract not yet ended. All it does is stop the cancel-in-time reminder — the charge stays in the recurring list and its monthly total. → [What is coming](forecast-and-subscriptions.md)

### Pre-close {#g-pre-close}
<!-- src: backend/app/services/budget_envelopes.py sym: _compute_preview_item fig: budget_close.v1 -->

What an envelope holds at the end of a month: what it opened with, plus what you budgeted, minus what was spent. A term in Balance's own bookkeeping, which no screen shows — on the board that same figure is simply the envelope's Available. → [Budgets and envelopes](budgets-and-envelopes.md)

### Reading uncertain {#g-reading-uncertain}
<!-- src: frontend/src/components/dashboard/subscriptions-card.tsx sym: uncertaintyReason -->

The mark on a recurring item Balance is not confident it has read right. It still counts in the recurring totals: the mark is about the reading, not about whether the charge is coming. → [What is coming](forecast-and-subscriptions.md)

### Ready to assign {#g-ready-to-assign}
<!-- src: backend/app/services/budget_envelopes.py sym: compute_ready_to_assign fig: ready_to_assign.v3 -->

The money on your accounts that is not in an envelope yet. It is a balance rather than a monthly total, so it has a date: now on the month you are in, and the last day of any other month. An envelope standing in the red is not counted as money you can assign: what it is short has already left your account, so it is set aside from this figure and the card says how much. Money is in exactly one place — in an envelope, here, or overspent — never in two of them and never nowhere. → [Budgets and envelopes](budgets-and-envelopes.md)

### Recurring {#g-recurring}
<!-- src: backend/app/services/recurring_expenses.py sym: detect_recurring_expenses -->

A payment out to the same counterparty at a steady rhythm — weekly, monthly, quarterly or yearly — with a fairly stable amount, seen enough times recently. Income, internal transfers and payments from an account you hid are never in it. → [What is coming](forecast-and-subscriptions.md)

### Rollover {#g-rollover}
<!-- src: backend/app/services/budget_envelopes.py sym: _compute_preview_item fig: budget_rollover.v1 -->

What an envelope carries into next month: what is left in it, whole, in every category — there is no switch for it. It used to be capped at any target you had set, with anything above going back to Ready to assign; that cap is gone, because how full an envelope is meant to be says nothing about what it may hold. → [Budgets and envelopes](budgets-and-envelopes.md)

### Salary month {#g-salary-month}
<!-- src: backend/app/services/salary_cycle.py sym: effective_anchor -->

An optional financial month, off unless you switch the salary cycle on: it runs from your salary deposit to the day before the next one, instead of from the 1st.

### Savings goal {#g-savings-goal}
<!-- src: backend/app/api/v1/endpoints/dashboard_trends.py sym: get_savings_goals -->

A target amount set on an account. On track or behind is measured from the average growth over the whole calendar months Balance has seen the account, six at most, counting BOTH your own upward balance corrections and money arriving as transactions — so a synced account fed by a standing order has a pace, and can read behind.

### Set back to automatic {#g-set-back-to-automatic}
<!-- src: backend/app/models/recurring_tab_override.py sym: RecurringTabOverride -->

Deletes the override for that counterparty — the tab you moved it to, the name you gave it, the pin that forced it into the list. Detection decides again, so a pinned-only entry can disappear. → [What is coming](forecast-and-subscriptions.md)

### Spent (envelope) {#g-spent-envelope}
<!-- src: backend/app/services/budget_envelopes.py sym: _cashflow_spend_filters -->

Money that left this envelope's category — and every subcategory under it, since the envelope is the whole branch — during the calendar month, less what came back into it: a shop's refund filed under the category lowers Spent, and a month with more back than out reads below zero. In the running month it counts up to today, and a booking dated later counts from its own day. Transfers between your own accounts, duplicate rows, categories kept out of cash flow and the bookings of an account you hid are not in it. It keeps recalculating for good: file a transaction into August today and August's Spent moves, as does everything that follows from it. → [Budgets and envelopes](budgets-and-envelopes.md)

### Spent (envelopes) {#g-spent-envelopes}
<!-- src: backend/app/services/budget_envelopes.py sym: build_board_spent_traced fig: budget_spent.v1 -->

Every envelope's Spent this month added up — each one net of what came back and counting its whole branch — the foot of the envelope board and the figure the dashboard's Budgets card prints. How it is calculated is one line per envelope. → [Budgets and envelopes](budgets-and-envelopes.md)

### Status {#g-status-envelope-month}
<!-- src: backend/app/services/budget_envelopes.py sym: close_month -->

A field in Balance's own bookkeeping that no screen reads. A past month takes a change like any other, worked through into every later month; only a category with no envelope in a fully closed month gets none there, as a new one would reopen it. → [Budgets and envelopes](budgets-and-envelopes.md)

### Subscriptions vs Fixed costs {#g-subscriptions-vs-fixed-costs}
<!-- src: backend/app/services/recurring_expenses.py sym: _subscription_signal_score -->

The two sections of the recurring list. Balance scores each charge and files it under Subscriptions or Fixed costs; moving one yourself overrides that. Only charges still running are listed at all. → [What is coming](forecast-and-subscriptions.md)

### Target {#g-target-envelope}
<!-- src: backend/app/models/category.py sym: target_amount -->

What an envelope should reach, read through the **kind** you give it: assign this much every month, top the balance up to it, this much a week, this much a week topped up rather than added to, build it again every year on that day, put this much aside every year whatever is already in it, build it by a date, or build it with no date at all. The same $600 means something different under each of the eight kinds, and a target with no kind asks for nothing. You can skip a target for one month; it asks again by itself when the month turns. It allocates nothing: it sets the one-click suggestion and drives what the list says an envelope still needs. **It does not cap what rolls over** — an envelope that ends above its target opens the next month above it. → [Budgets and envelopes](budgets-and-envelopes.md)

### Upcoming bills this month {#g-upcoming-bills-this-month}
<!-- src: backend/app/api/v1/endpoints/dashboard.py sym: get_safe_to_spend -->

Recurring charges still to leave your account before this month ends: those expected later this month, and those past their expected day whose payment has not appeared at your bank, booked or pending. A one-off bill, one already gone out, and a charge not yet recognized as recurring are not in it. → [Safe to spend](safe-to-spend.md)

### {count} new subscriptions: +{monthly}/mo {#g-new-subscriptions-creep}
<!-- src: backend/app/services/insights.py sym: _subscription_creep -->

An insight: two or more recurring charges first appeared in the last six months, worth $15 a month together. A charge counts only after a whole billing period without it (a month, a quarter or a year), so a young ledger has none yet. When one has no exchange rate, their total is unknown and the insight does not appear. It never checks they are subscriptions — new rent, insurance or telecom counts. → [What is coming](forecast-and-subscriptions.md)

### {name} is {pct}% pricier than last year {#g-pricier-than-last-year}
<!-- src: backend/app/services/insights.py sym: _price_creep -->

An insight pill: what a recurring bill costs a month now sits 4% or more above what it cost a month a year earlier, a rise of $12+ a year. Both are the figures the subscriptions card shows for it.

### {name} stopped — was {monthly}/mo {#g-stopped-recurring-pill}
<!-- src: backend/app/services/insights.py sym: _dormant_recurring -->

An insight for a charge that used to arrive regularly and has now gone twice its usual interval without one — it may have been canceled, or a payment may have failed. → [What is coming](forecast-and-subscriptions.md)

## Investments and possessions

Things you own that are not money in an account.

### Broker account {#g-broker-account}
<!-- src: backend/app/services/buffer.py sym: _buffer_conditions -->

An account kind for the cash standing ready at your broker. It counts towards net worth but is never part of your buffer or Safe to spend. The holdings you bought are counted separately. → [Brokers and investments](brokers-and-investments.md)

### Investments & crypto {#g-investments-and-crypto}
<!-- src: backend/app/services/net_worth.py sym: compute_net_worth_traced -->

The net-worth leg holding your active investments and crypto wallets — pensions and property entries too, despite the name. None of it counts towards safe to spend, which sees payment accounts only. → [Brokers and investments](brokers-and-investments.md)

### Value of investments {#g-value-of-investments}
<!-- src: backend/app/services/investments_trace.py sym: compute_investments_total_in_base fig: investments_total.v1 -->

What your active investments are worth, one step per currency and each converted to the base currency. Crypto wallets are counted apart from this. → [Brokers and investments](brokers-and-investments.md)

### the part that moves every day {#g-the-part-that-moves-every-day}
<!-- src: frontend/src/components/dashboard/kpi-hero.tsx sym: netWorthLegsFromTrace -->

The share of what you own, before any debt, held in investments and crypto — today's, never a past month's. Much of it is worth whatever was last recorded. → [Brokers and investments](brokers-and-investments.md)

### unrealized gain since purchase {#g-unrealised-gain-since-purchase}
<!-- src: frontend/src/components/dashboard/investments-widget.tsx sym: unrealizedPnl -->

What your holdings are worth above what you paid, on paper only, counted over just those holdings whose purchase price you entered. Holdings without one are in neither the gain nor its percentage. → [Brokers and investments](brokers-and-investments.md)

## Getting in, and staying in

Passwords, second factors and sessions.

### Account temporarily locked after too many attempts {#g-account-temporarily-locked}
<!-- src: backend/app/services/auth_service.py sym: register_failed_attempt -->

Five wrong two-factor codes at sign-in, or five wrong answers in a password change, lock you out for fifteen minutes. A wrong password at sign-in never locks the account; a passkey is never held up. The lock lifts by itself, restarting the count, as a successful sign-in does. → [Signing in and staying safe](security.md)

### API key {#g-api-key}
<!-- src: backend/app/services/api_key_service.py sym: _generate_key -->

A named secret that lets a script in without your password or six-digit code, but only within its permissions and any expiry. Shown once, never again. → [Signing in and staying safe](security.md)

### App lock {#g-app-lock}
<!-- src: frontend/src/lib/security/app-lock.ts sym: unlockWithAppLock -->

A passkey gate on this device only, sitting in front of a session that is already signed in. It is not a second factor for logging in, and it does not sign you out. → [Signing in and staying safe](security.md)

### Download privacy-safe diagnostics {#g-download-privacy-safe-diagnostics}
<!-- src: backend/app/api/v1/endpoints/system.py sym: download_logpack -->

A ZIP of both services' log lines plus runtime metadata — version, migrations, storage, sync status, config names and switches — for handing to someone helping you. IBANs, e-mail addresses and amounts are stripped first.

### External services {#g-external-services}
<!-- src: backend/app/services/integrations_catalog.py sym: build_integration_catalog -->

A read-only list of every third-party service this install or your browser may contact — what each is for, what leaves your server, and whether it is Active, Available or Off. Where you or your browser choose the address — the copilot's AI provider, your notification channels, the browser's push service, the off-site copy — one entry stands for all of them.

### Let the assistant read individual transactions {#g-let-assistant-read-transactions}
<!-- src: backend/app/services/assistant_agent.py sym: _recent_transactions -->

The setting, off by default, that lets the copilot send individual rows to the AI provider. Off, only a shop your question names goes by name; top merchants numbers the rest: shop 1, shop 2. → [The copilot](copilot.md)

### Local only (no AI) / Ollama (on-box / local) {#g-local-only-and-ollama}
<!-- src: backend/app/core/config.py sym: ASSISTANT_OLLAMA_URL -->

Two copilot providers with no cloud service. Local only makes no model call at all; Ollama calls whichever address is configured — this machine by default, but nothing stops it pointing elsewhere. → [The copilot](copilot.md)

### Passkey {#g-passkey}
<!-- src: backend/app/services/webauthn_service.py sym: begin_login -->

A credential your device releases only after a face, fingerprint or PIN check. It stands in for the whole sign-in — password and code both — and can only be created by switching on App lock. → [Signing in and staying safe](security.md)

### Password (at least 12 characters) {#g-password-at-least-12-characters}
<!-- src: backend/app/schemas/auth.py sym: MIN_PASSWORD_LENGTH -->

Twelve characters is the floor and 256 the ceiling; both the form and the server enforce it. Your password is kept only as an Argon2id hash, so it cannot be read back. → [Signing in and staying safe](security.md)

### Permissions {#g-permissions-api-key}
<!-- src: backend/app/api/deps.py sym: _enforce_api_key_scope -->

What an API key may do — read, write, sync or admin — decided by HTTP method and route, not by feature; linking a bank needs write, connecting or disconnecting SimpleFIN admin. Write alone will not read. → [Signing in and staying safe](security.md)

### Recovery code {#g-recovery-code}
<!-- src: backend/app/services/auth_service.py sym: consume_recovery_code -->

Ten codes shown once at two-factor setup, each signing you in exactly once in place of your authenticator code. Balance keeps only their hashes, so they are never shown again; **Recovery codes** in the account menu replaces the set, after your password and an authenticator code. → [Signing in and staying safe](security.md)

### Session {#g-session-signed-in}
<!-- src: backend/app/services/auth_service.py sym: create_session -->

Your signed-in state, held on the server rather than in the cookie. It ends after a week idle or thirty days outright, or when you sign out. Changing your password ends every other session. → [Signing in and staying safe](security.md)

### Two-factor authentication {#g-two-factor-authentication}
<!-- src: backend/app/api/v1/endpoints/auth.py sym: login_totp -->

A six-digit code from your authenticator app, asked for after your password. Balance will not finish setup without it, and each code works once. A recovery code or a passkey stands in for it. → [Signing in and staying safe](security.md)

## The app itself

Words for how Balance works rather than for your money.

### Activity log {#g-activity-log}
<!-- src: backend/app/services/activity_log.py sym: record -->

One row per thing that happened — a sign-in, a sync, an import, a rule, a category, a receipt, a backup downloaded or restored, an update, a setting — written where it happens and kept for thirty days. Never an amount, never a counterparty. → [When Balance shows an error](errors.md#setting-logs)

### Technical log {#g-technical-log}
<!-- src: backend/app/api/v1/endpoints/system.py sym: _read_journal_entries -->

Log lines the backend service wrote to the system journal, redacted before they reach the screen — the tenth kind in **Settings → Activity log**, read only when chosen by name (**Technical**), for the date range set, newest first. → [When Balance shows an error](errors.md#setting-logs)

### App version {#g-app-version}
<!-- src: backend/app/core/version.py sym: resolve_app_version -->

The version of the running backend, read once at start-up from the git checkout it was started from. It describes the code on disk, not necessarily the frontend build your browser is served.

### Command palette {#g-command-palette}
<!-- src: frontend/src/components/command-palette/command-palette.tsx sym: CommandPalette -->

A keyboard-only search box, opened with ⌘K or Ctrl+K, that jumps to a page, an account, a category, a help page, a counterparty, a savings goal or an asset, opens a transaction found by its counterparty or its amount, and runs six actions: add a transaction, sync now, switch theme, hand the theme back to your system, cover the amounts, show shortcuts.

### Demo mode {#g-demo-mode}
<!-- src: backend/app/main.py sym: DEMO_INSTANCE -->

A setting that runs a second, separately seeded copy of Balance alongside your own — its own database, backend and frontend, re-seeded nightly. Your own dashboard goes on showing your real data.

### Download backup / Restore backup {#g-download-backup-restore-backup}
<!-- src: backend/app/api/v1/endpoints/system.py sym: download_online_backup -->

Download hands you an encrypted snapshot of the whole database; Restore puts one back. A backup opens only on an installation running the same SECRET_KEY and schema version — anything else is refused outright. → [Backups](backups.md)

### Environment {#g-environment}
<!-- src: backend/app/core/config.py sym: validate_environment -->

Whether this install runs as 'development' or 'production'. Production is a behavior change, not a label: the Swagger docs go, HSTS is sent, localhost CORS origins are refused, and a weak API token blocks start-up. → [Configuration reference](../self-hosting/configuration.md)

### Export data {#g-export-data}
<!-- src: backend/app/services/data_export.py sym: build_export_bundle -->

One JSON file: your accounts, categories, rules, investments, manual assets and newest 100,000 transactions. Not a backup — budgets, net-worth snapshots, attachments, settings and bank connections are not in it, and nothing reads it back. The file says so itself: its `meta.omitted` lists every collection it leaves out, with the reason, and points at the backup as the copy that carries everything.

### Hidden {#g-hidden-duplicates}
<!-- src: backend/app/models/transaction.py sym: duplicate_of_id -->

The tab holding transactions you merged as duplicates. They count towards no figure and are dropped from the list, from search and from the export, but nothing is deleted and you can put one back. → [Duplicates](duplicates.md)

### Hidden / Put back (duplicates) {#g-hidden-put-back-duplicates}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: unmerge_duplicate_transactions -->

The tab holding the rows you merged as duplicates, and the button that reverses it. A hidden row is out of every listing and figure; putting it back returns it in full, cash balance included. → [Duplicates](duplicates.md)

### High value {#g-high-value}
<!-- src: frontend/src/components/dashboard/transaction-table.tsx sym: applyQuickPreset -->

The transactions quick filter for amounts of 100 or more either way — money coming in and payments out alike, compared without the sign. Results stay inside the header's period.

### In-App vs Push {#g-in-app-vs-push}
<!-- src: frontend/src/components/settings/sections/notification-triggers.ts sym: TRIGGER_ROWS -->

The two columns of the notification matrix. Push is a switch, set per device and only usable once that device is subscribed. The In-App checkmarks are a fixed list, not something you can change. → [Notifications](notifications.md)

### Merge {#g-merge-duplicates}
<!-- src: backend/app/services/transfer_matcher.py sym: reverse_manual_balance -->

Marks one of a suspected pair as a duplicate of the other: it leaves every listing and every figure without being deleted. On a cash row you typed, the account's balance is reversed out too. → [Duplicates](duplicates.md)

### Merge (duplicates) {#g-app-mechanics-merge-duplicates}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: merge_duplicate_transactions -->

Hides the copy you did not keep, from every listing and every figure, by pointing it at the survivor. Nothing is deleted; on a manual account the merge also takes that cash off the balance. → [Duplicates](duplicates.md)

### Migration head {#g-migration-head}
<!-- src: backend/app/api/v1/endpoints/system.py sym: _alembic_head -->

The identifier of the newest database migration shipping with this build, read from the files on disk. It does not say which migration your database is on — pending migrations show the same value.

### Milestone {#g-milestone}
<!-- src: backend/app/models/net_worth_milestone.py sym: NetWorthMilestone -->

A dated label you put on the net-worth line — a move, a payoff, a windfall. It is a date and your label, drawn as a pin; it changes no figure.

### Milestones {#g-milestones}
<!-- src: backend/app/models/net_worth_milestone.py sym: NetWorthMilestone -->

A date on the net-worth line with a label you gave it. It is an annotation and nothing else — no figure reads it. Only the pin on the chart is bounded by the range drawn.

### Notification channels {#g-notification-channels}
<!-- src: backend/app/services/notification_channels.py sym: ALLOWED_NOTIFICATION_CHANNEL_TYPES -->

Outbound destinations you add for alerts — e-mail, Telegram, Slack, Discord, Gotify, Pushover or any Apprise URL. The address is stored encrypted and only ever handed back masked, so it cannot be read out again. → [Notifications](notifications.md)

### Offline — showing cached read-only data {#g-offline-showing-cached-read-only-data}
<!-- src: frontend/public/sw.js sym: API_CACHEABLE_PATHS -->

With no connection Balance replays answers it already has — dashboard, accounts, transactions, the envelope board — only for a request with exactly the same filters. Insights, the report builder and Settings fail. Nothing you change is saved or sent later. Signing out deletes these copies from the device.

### PDF / statement import {#g-pdf-statement-import}
<!-- src: backend/app/schemas/transaction.py sym: import_source -->

The source mark on a transaction read from a file you uploaded in the import dialog — CSV as well as PDF. A file sent through the backend's API import is marked Bank sync instead. → [Importing a statement](importing.md)

### Possible duplicates {#g-possible-duplicates}
<!-- src: backend/app/services/duplicate_suspects.py sym: offered_pairs -->

Two transactions on the same account that may be the same payment: the same amount and currency, booked within two days, the same counterparty, from two sources that did not bring them in together — or, as before, the same counterparty and the same description to the letter within a day. It is a suspicion, not a finding: nothing on the list is hidden until you merge, and pairs across two accounts are never offered. A row an import or a sync brings that is probably one you already had from another source never reaches the list: it is hidden as its duplicate as it arrives. → [Duplicates](duplicates.md)

### Potential duplicate (import) {#g-potential-duplicate-import}
<!-- src: backend/app/services/bank_statement_import.py sym: build_bank_import_preflight -->

A row in the statement you are importing that the account probably already has from another source: the same amount and currency, booked within two days, the same counterparty. Checked, it is imported and hidden at once as a duplicate of the one you had, so it counts nowhere and can be put back. → [Importing a statement](importing.md)

### Pre-flight review {#g-pre-flight-review}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: commit_bank_import -->

The step between reading a statement file and storing anything: nothing is written until you confirm. A checked row flagged as a possible duplicate is written and hidden at once as a duplicate of the one you had, and picking another account runs the review again for that account. → [Importing a statement](importing.md)

### Push notifications {#g-push-notifications}
<!-- src: backend/app/models/push_subscription.py sym: PushSubscription -->

Alerts your browser or phone shows when Balance is not open. Each device is registered separately with its own triggers, so switching it on on your laptop does nothing for your phone. → [Notifications](notifications.md)

### Re-check everything {#g-re-check-everything}
<!-- src: backend/app/api/v1/endpoints/sync.py sym: run_rematch_all -->

The button under Settings → Sync & matching until 21 September 2026; it is now the one Re-sort button under Settings → Filing, which also reads your decisions into the memory and retrains the model first. It never touches a category you set by hand, but can move a manual account's balance. → [Balances](balances.md)

### Receipt inbox {#g-receipt-inbox}
<!-- src: backend/app/services/receipt_ocr.py sym: _find_auto_match_transaction -->

Receipts and PDFs you upload, read on your own machine to pull out the amount and date. Balance links one itself only when one clear candidate stands out; anything else waits for you.

### Reload transactions / Full reset + reload {#g-reload-and-full-reset}
<!-- src: backend/app/services/sync_service.py sym: force_sync_account -->

Reload re-fetches the account, overwriting rows the bank sends again. Full reset first deletes what the bank sent from that date on; imported statements, older rows and rows you filed by hand stay. → [Your banks](banks-and-consent.md)

### Snapshot {#g-snapshot-net-worth}
<!-- src: backend/app/services/sync_service.py sym: record_net_worth_snapshot -->

One row per day holding your net worth in the base currency — accounts, investments, crypto and manual assets, minus manual debts. A missing day stays a gap in the line; it is never filled in later. A day before the first one is calculated from bookings and dated values, and never stored. → [A house, a car, a mortgage, a loan](property-and-debt.md)

### snapshots {#g-snapshots-net-worth}
<!-- src: backend/app/services/sync_service.py sym: record_net_worth_snapshot -->

One net-worth figure stored per day, always for today and never backfilled — a nightly job writes one even on days you did not sync. A missing day is a gap, not a zero. → [A house, a car, a mortgage, a loan](property-and-debt.md)

### Split across categories {#g-split-across-categories}
<!-- src: backend/app/api/v1/endpoints/transactions.py sym: _validate_splits -->

Dividing one transaction's amount across several categories. The parts must add up to the transaction's amount. It changes only which category the money is filed under — your income, expense, cash flow and net-worth totals ignore it. → [Buying a house, taking a loan, paying it back](big-events.md)

### The copilot / Ask Balance {#g-the-copilot-ask-balance}
<!-- src: backend/app/services/assistant_agent.py sym: execute_query -->

Ask questions about your own data. Every figure is computed on your server and a cloud model, if you configure one, only writes the prose — but your questions and those figures then leave the box. → [The copilot](copilot.md)

### VAPID {#g-vapid}
<!-- src: backend/app/services/push_notifications.py sym: auto_generate_vapid_keys -->

The key pair your own server signs push messages with, so the browser can tell a notification came from your Balance. It is generated on the box, not an account with any service. → [Notifications](notifications.md)

### Zen {#g-zen}
<!-- src: frontend/src/hooks/use-rest-mode.tsx sym: RestModeProvider -->

The dashboard setting where every card keeps its title, its answer and one shape, dropping the rest — lists, tabs, legends, timestamps. It changes no figures. A new install starts in Zen, and your choice follows your account to your other devices.
