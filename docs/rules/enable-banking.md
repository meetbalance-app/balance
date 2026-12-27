# Enable Banking (PSD2 AIS) integration

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

Full API reference: [docs/enable-banking-api.md](../enable-banking-api.md).

## 10. Enable Banking API

**Full reference**: [docs/enable-banking-api.md](../enable-banking-api.md)
(summary of <https://enablebanking.com/docs/api/reference/>, AIS only).

Quick recap of what you often need:

- **Auth**: JWT RS256, header `{kid: <APP_ID>, typ: JWT, alg: RS256}`,
  body `{iss: enablebanking.com, aud: api.enablebanking.com, iat, exp ≤ iat+86400}`.
  Send as `Authorization: Bearer <JWT>`. **No** `App-Id` header (not in spec).
  The key is parsed once per key (`_signing_key`, #1776): `jwt.encode` on the PEM bytes parsed
  them on every request, 68 ms of CPU each (measured by #1698). Keyed on the bytes the client
  read, so an uploaded key is parsed by the next client; one entry, so the old key is not kept.
- **Base URL**: `https://api.enablebanking.com`.
- **The browser suite links a mock bank, end to end (#1949).** `scripts/e2e_mock_bank.py` answers
  the endpoints below on loopback with fixed answers and serves the bank's consent page; the E2E
  stack points `ENABLE_BANKING_BASE_URL` at it (and the redirect address at its own callback). The
  client is the real one and signs with a throwaway key; the mock refuses a call whose signature
  does not hold under it, and a redirect address off this machine.
  `frontend/e2e/enable-banking-roundtrip.spec.ts` chooses the bank, consents, comes back on the
  callback and syncs, and is red when the callback does not store the session
  (`docs/rules/config-and-conventions.md` has the harness).
- **A refused key upload says why, by code (#1794).** `POST /system/cert` answers every refusal
  with `{"code", "message"}` (`_cert_refused` in `system.py`, the shape of `_sync_error`):
  `cert.empty`, `cert.too_large` (a 413), `cert.not_pem`, `cert.no_private_key`,
  `cert.unreadable`, `cert.not_rsa`. The settings section shows a sentence of its own per code
  (the refusals table in `sections/enable-banking.tsx`, which also holds `cert.key_too_short` for a
  key below the minimum length) and its general sentence for anything else; a refused file is never
  stored. `test_cert_upload_refusal_codes.py` goes red on a code the section has no sentence for.
- **"Is Enable Banking set up?"** is `eb_app_id_configured(settings.ENABLE_BANKING_APP_ID)` in
  `core/config.py`, never `bool()` on the value (#1096): the field's validator refused an empty
  string, so a fresh install carried the `.env.example` placeholder
  (`your-enable-banking-app-id-here`) and `bool()` called that configured on the startup line, in
  the integrations catalogue, in the config view's `enable_banking_app_id_set` and in the
  logpack's `enable_banking_configured`. The helper reads the placeholder family (and empty) as
  not set; `test_eb_app_id_placeholder.py` pins the four readers. The one raw read left in
  `system.py` picks which certificate path the config view displays — cert handling, and the two
  candidates are the same file unless a custom cert path is set.
- **No app id is a state, not a start failure** (#2251): the validator turns an empty or blank
  `ENABLE_BANKING_APP_ID` into `""` and the backend starts; `.env.example` ships it empty, and an
  existing `.env` that still holds the placeholder reads as not configured without a rewrite.
  `EnableBankingClient()` refuses to be built without a configured id
  (`EnableBankingNotConfiguredError`, an `EnableBankingError`), so `list-aspsps`, `connect`, the
  callback, `/trigger` (when SimpleFIN is not connected either), `force/{session_id}` and
  `disconnect/{session_id}` without `force` (the session stays) answer 400 `sync.not_configured`
  before anything reaches Enable Banking. With SimpleFIN connected, `/trigger` runs the SimpleFIN
  round alone; the scheduled Enable Banking round is not armed (`bank_linked` in
  `job_prerequisites`). `test_eb_app_id_not_configured.py` pins both states, configured and not. A
  refused start writes no round, so the account menu's sync row says "Sync failed" itself, in the
  reader's language, and links to the help section for `sync.not_configured`; the backend's
  sentence goes to the console (`sync-menu-row.test.tsx`, `check-raw-error-text.mjs`).
- **The redirect address is drawn as a beginning plus a fixed tail** (settings panel 2, 20 September
  2026): `_REDIRECT_URL_RE` in `system.py` still refuses anything not ending in
  `/api/v1/sync/callback`, and the settings screen now keeps that tail out of the field — only the
  scheme and host are typed, and the callback-path constant in `sections/enable-banking.tsx` is appended on Save.
  While the stored value is still the compiled-in `localhost` default, the config view says so
  (`enable_banking_redirect_url_is_default`) and offers `enable_banking_installation_origin`, the
  scheme and host THIS request came in on (browser `Origin`, else the forwarded pair from a
  trusted proxy, else the request line), which the screen proposes and the reader corrects. One
  line under the field — https on a name, not an IP literal — is a frontend hint that links to the
  help page `giving-balance-a-name`; it refuses nothing, the server's regex is the only refusal.
- **Disconnect removes the local session only when the provider says the session is gone**
  (404) — any other refusal (401/403 after a key change, a 5xx) is a 502 `sync.provider_error`
  with nothing removed, because the row is what a retry needs (#1101). `?force=true` on
  `DELETE /sync/disconnect/{id}` removes it locally regardless, with the old warning.
- **A missing or unreadable key file is a 400 `sync.cert_missing`, never a 500** (#1099).
  `EnableBankingClient.__init__` raises `EnableBankingCertError` (an `EnableBankingError`, so
  the background jobs that catch those log the sentence instead of a stack); `list-aspsps` and
  `connect` read the file in a dependency before the handler runs and name the setting. The
  other routes build the client inside their `try` and answer through `sync.provider_error`.
- **An RSA key shorter than 2048 bits is never used** (#1791), `MIN_RSA_KEY_BITS` in
  `enable_banking.py`. `POST /system/cert` answers 422 with the length and stores nothing (the
  settings screen shows its own "upload failed" line, not the detail). A shorter key already in
  place is refused by `_signing_key`, the one step every signature takes, with one warning line and
  an `EnableBankingCertError`; the constructor parses the key, so the refusal comes where a missing
  file's does, and `list-aspsps`/`connect` answer 400 `sync.cert_missing` with the sentence. A
  PEM that does not parse still fails at the first signature, as before.
  `tests/test_rsa_key_length_floor.py` covers the upload, the load and the route.
- **The consent asked of a bank is the bank's own maximum** (#1038): `start_auth` with
  `valid_days=None` asks `consent_days` — `maximum_consent_validity` from `/aspsps`, seconds to
  days, the client's default of 90 when the bank does not say. No cap of our own. `list-aspsps`
  carries the figure beside each name as `consent_days`; `test_docs_mechanical_claims.py` reads
  the default from the constant, and the UI copy states that default.
- **A 401 or 403 from Enable Banking on a call that carries only our signature is a 400
  `sync.key_rejected`** (#1106): measured on the dev box — `401 {"code":401,"message":"Wrong
  signature"}` on every call from a key that is not the one behind the certificate registered
  under the app-id. `list-aspsps` (the "Test the key" call) and `connect` translate it through
  `_refused_by_provider`, naming the masked app-id, the setting and the provider's own words;
  every other refusal stays `sync.provider_error` (502). Whether an UNKNOWN app-id gets the same
  status is not measured; the sentence covers both readings ("key and app-id do not belong
  together").
- **A bank return that links nothing reaches the dialog** (#1102): `?error=…` without a
  `code`, or an expired state, sends the browser to `/connected?failed=<code>`
  (`sync.bank_declined` / `sync.invalid_oauth_state`); the static callback page posts `failed`
  on `BroadcastChannel("balance-connect")` — the channel `connected` travels on — and the link
  dialog stops waiting and says which it was. With `redirect=false` the same code is a 400.
- **A finished link is heard on both shells** (#2825, MOB-9): `hooks/use-bank-link-return.ts` is
  the one listener for the return page's `connected` (and, without BroadcastChannel, its
  `balance_connect_done` fallback). It refreshes the sync status, the accounts and the bank links,
  and the desktop dashboard and the phone shell each show its "Account connected"; the phone shell
  mounts instead of the dashboard page on `/`, so a listener there alone never reached a phone.
- **A session row knows the app-id it was made under** (#1104): `enable_banking_sessions.app_id`,
  written once by `upsert_session_db` on creation (never moved by a refresh), backfilled by the
  migration with the app-id configured at that moment. A `PUT /system/config` that carries an
  app-id answers with `enable_banking_sessions_under_previous_app_id` — the open sessions whose
  app-id is not the one saved (null included) — and the screen warns with the count. What Enable
  Banking does with a session under a rotated key is still its answer to give; closing them at
  the provider is the open half of the issue.
- **A closed account is synced no more** (#1078, F21): `sync_all_accounts` asks no `/balances` for
  an entry that settles on a row with `closed_on` (found as `_upsert_accounts` finds it, `_entry_rows`:
  by uid, IBAN or identification hash), `_upsert_accounts` writes no balance on it, the run asks no
  transactions for it after the upsert (its id still counts as live for the lapsed-session notes),
  SimpleFIN's `_write` takes neither from its answer, and `force_sync_account` refuses it (409 at
  `POST /sync/force`) before it takes the sync slot, so the last run's errors on `/sync/status`
  stand (#2172). A reopen (`closed_on: null`) syncs it again from the next run.
- **A re-link is the same account under a new uid, and every call uses the new one** (#1103).
  `Account.id` is the uid of the session that first created the row; a fresh consent issues a new
  uid for the same IBAN, and `_upsert_accounts` keeps the row and its id. `sync_all_accounts`
  therefore fetches the pages under the uid of the session that listed the account this run
  (`live_uid_by_iban`, preferring a uid whose balance call succeeded), never under `Account.id`.
  Measured 15 September 2026: the old uid keeps answering while its session lives at EB, and
  answers `401 CLOSED_SESSION` once that session is gone — balances fresh, transactions none.
- **An account without an IBAN is the same account by its `identification_hash`** (#1179).
  PayPal identifies by e-mail, so the IBAN match never fires and a re-link used to create a
  second row. `_upsert_accounts` now matches such an entry on the hash Enable Banking keeps
  stable across consents, through the session entries that store it (a consent the next one
  closed keeps its rows): the older, active row is the account, the newer duplicate is hidden.
  The hash travels on the entry (`_session_entry_to_raw`, from `/details` or the session entry),
  and `live_uids` — filled by `_upsert_accounts`, keyed by the id the row keeps — is the one map
  the run reads for every later call, whether the match came by IBAN or by hash.
  The panel reads the same key: `list_sessions` and the missing-count treat a stored row as
  represented when a stored session entry (any session, closed ones included) shares an open
  entry's `identification_hash`, and every entry carries `account_id` — the stored row it stands
  for (own uid, else hash, else IBAN) — so the frontend reads the name and the sync date from it.
- **The callback keeps the account list `POST /sessions` delivered** (#1176). `GET /sessions/{id}`
  returns `accounts` as uid strings (and `accounts_data` as uid + `identification_hash`); the
  full `AccountResource` list — IBAN, name — comes once, from the POST, and is what the session
  rows are stored from. A row that was stored without an IBAN repairs itself on the next sync:
  what `/accounts/{uid}/details` resolved is written onto the session entry and the session is
  persisted again, so the panel matches the stored account and a force resync finds it.
- **A new consent closes only the sessions it makes redundant** (#1177). Some banks grant one
  account per consent (ABN AMRO); the callback closes an older open session of the same bank
  when every account it holds is in the new session (`identification_hash`, else IBAN) or its
  consent has run out. One that still holds another account stays open — otherwise each round
  of "restore all" undid the previous one and the counter never reached 0.
- **AIS endpoints**:
  - `GET /aspsps?country=NL&psu_type=personal&service=AIS` — `service=AIS` filters out PIS-only banks; `psu_type` pre-filters for the selected account type (personal/business). Both are passed by `list_aspsps` in `sync.py`.
  - `POST /auth` — start authorisation, returns `{url, authorization_id}`
  - `POST /sessions` — exchange `{code}` for `{session_id, accounts: [...]}`
  - `GET /sessions/{id}` — status + valid_until
  - `DELETE /sessions/{id}` — closes session **and** revokes bank consent
  - `GET /accounts/{uid}/details|balances|transactions[/{txid}]`
- **`psu_type` is critical**: per the spec, a mismatch "can result in authorization failures
  or the inability to see expected accounts." Always pass it. Default `"personal"`;
  expose `"business"` option to users (e.g. Bunq credit cards, corporate accounts).
  `start_auth()` in `enable_banking.py` accepts `psu_type` param. The Connect Bank
  dialog has a Personal/Business toggle that re-fetches the bank list per type.
- **`Transaction` primary key**: `entry_reference` (unique per account, stable).
- **Dates**: `booking_date` = bank processing date (almost always a weekday; banks
  post weekend payments on Monday). `transaction_date` (in payload/`raw_payload`)
  = the actual moment of payment, including weekends. For "when was it actually spent"
  use `transaction_date` with fallback to `booking_date`; for balance/sorting/matching
  `booking_date` remains authoritative, as it is for any figure that must add up to a KPI over a
  period: the Spending-pulse card used `transaction_date` until #1708, and a card payment booked
  across a month boundary fell outside every month it drew. **A row stands on
  `booking_date`, else `value_date`, else `transaction_date`** (#1181): PayPal sends only the
  last, and every one of its transactions used to be skipped. A row with none of the three is
  still refused.
- **`transaction_amount.amount`** is a **string** (decimal `.`). `credit_debit_indicator`
  determines sign (`CRDT` → positive; `DBIT` → negative).
- **An amount and a balance are read as a `Decimal`, exactly (#1848, plan #1811).**
  `sync_service._amount_of_exact` (which reads a SimpleFIN row too) and
  `sync_extractors._balance_figure_exact` (the balances answer, the account details and the
  running balance on a transaction) read the text through the money core's `decimal_from_json`,
  never through `float()`; the sync after them computes in floats until #1849, so `_amount_of` and
  `_balance_figure` hand on one float through `money.to_float_for_unconverted`, the float
  `float()` of the same text gave (`test_bank_feeds_read_amounts_exactly.py`, before and after on
  the same inputs). **A balance must be a finite written number now, as an amount already was
  (#1776):** a balance the bank wrote as NaN, infinity or a figure past what a float holds
  ("1e999") was taken as a NaN or an infinite balance — a NaN written to the account fails at
  commit and takes the sync transaction with it — and is refused now, so the next balance in the
  answer is taken. `float()`'s own additions are refused on both: `true` read as 1.0, "1_000" as
  a thousand, and the digits of another script.
- **`BalanceStatus`** is ISO20022 short code (`CLBD`, `CLAV`, `ITBD`, `ITAV`, `OPBD`, …),
  NOT descriptive names. `_extract_best_balance` (`services/sync_extractors.py`) matches both
  for backwards compatibility.
- **A booked balance wins, in whatever order the bank lists its balances**
  (#1612). A bank can send several types at once, and `_extract_best_balance` ranks them `CLBD`,
  `ITBD`, `OPBD`, `CLAV`, `ITAV`, `OPAV`, `XPCD`, best first; a descriptive name sits at its
  code's rank (`available` at `ITAV`'s); `OPBD`, yesterday's closing booked balance, ranks with the booked ones. A tie keeps the bank's order, and an unranked type
  (`FWAV`, `PRCD`, `INFO`, …) is taken only when no ranked one parses. It used to return the
  first listed balance whose type was in an unordered set, so a bank that listed its available
  balance first had that figure stored as `Account.balance` on every sync: on a current account
  it can include the overdraft limit, and on a card it is usually the credit left rather than
  the amount owed, which the sign rule below then withheld from net worth.
  `test_balance_type_rank.py` tries every order of a multi-balance payload and syncs a card
  that lists its available credit first.
- **A balance has no documented sign field.** The `HalBalances` object EB documents is six fields
  (`name`, `balance_amount`, `balance_type`, `last_change_date_time`, `reference_date`,
  `last_committed_transaction`) — `credit_debit_indicator` sits on a *transaction*, never on a
  balance, and `balance_type` encodes timing/availability, never direction. `get_balances` is an
  untyped passthrough of whatever the bank sent, so `_extract_best_balance` reads an indicator
  **if one arrives** and obeys it (`DBIT` → `-abs`, `CRDT` → `abs`, same rule as the transaction
  path); otherwise the amount is stored verbatim.
- **On a CARD account a positive balance is therefore ambiguous, and is refused rather than
  guessed** (#410, `services/card_balance.py`). It stays in the column as evidence — an absent
  figure must never read as `€ 0` (rule 39) — while `card_balance.measured_money` yields no figure
  (`None`), so every figure built on it is *withheld rather than estimated*. A card the reader typed themselves is
  their own authority and is never withheld. Consequence: with one unverified card, net worth is
  withheld and no balance snapshot is recorded for that card, because a snapshot is replayed as
  fact. The reader resolves it by entering what the card owes.
- **A transaction's `credit_debit_indicator` must never be borrowed for `balance_after_transaction`**
  — it signs the *movement*, not the *position* the movement left behind.
- **A refused `/balances` keeps the last stated figure and leaves a trace** (#1399). When
  `get_balances` raises, the row's `balance`, `balance_source` and `balance_as_of` stay as the
  last measurement wrote them — unless `/details` stated a figure for an opaque account this run,
  or the transaction feed carries a running balance (source `transactions`, dated today). An
  account nothing rescued gets `account_errors[<Account.id>] = "balance_unavailable: status=<code>
  code=<error_code> at <UTC minute>"`: keyed through `live_uids`, so a re-linked account gets it
  under the id the row keeps, and never on a row another session's `/balances` did answer for.
  `force_sync_account` writes the same note. An answer without a readable amount (an empty list,
  an amount that is null) is no figure either (#1776): the row keeps the last one with its date,
  and the note is `balance_unavailable: no readable amount in the answer at <UTC minute>`, in
  both. The warning and the note carry status and code only,
  never the bank's text. The note is process memory: the next run, a reload and a restart clear
  it, and a later note on the same account (a truncated history, a failure) replaces it. The card
  reads it as "balance of <balance_as_of>" (her answer C9 of 25 September 2026), with "The bank
  gave no balance today." as that line's tooltip while the last sync is today's, and after a
  restart still says "balance of <balance_as_of>" whenever that date is earlier than the local day
  of `last_synced`. A column that keeps the error across restarts would be a migration; not built.
- **Full reset + reload deletes only what the bank sends again (#1706).** `force_sync_account` with
  `clear` deleted every row of the account that was not a manual override: an imported statement
  older than the bank's window, with its notes, tags and receipts, never came back. It now deletes
  the rows the bank sent (`raw_payload` a JSON object; an imported or hand-typed row has none)
  dated on or after the day the listing really starts, never a manual override or the survivor of
  a duplicate pair (deleting it would unhide the row it hid). **The listing comes first (#1776).**
  The delete ran before the fetch, from `from_date`; a bank that refused that window sent the rows
  back from 89 days ago only, and the days between were gone. Now the reload lists, then deletes:
  from the shortened day when the bank refused the window, from the day after the oldest day the
  pages reached when they stopped at the cap, and never a row the bank sent back without a
  readable amount or date (it is not written again). When the bank lists a row without an id, the
  reset deletes nothing at all (#2101): that row is not written either and no stored row can be
  told to be it, so its stored copy was lost; the account's note says first that the reset deleted
  nothing, so the 500-character cap cuts a stored gap rather than that, and the answer's `cleared` is
  false, which the panel says in place of "Reload complete" (#2148): `cleared` is true only when the
  delete ran (a capped listing with no readable day deletes nothing either).
  The listing is the one the reload makes anyway, so
  learning the window costs no second one; a listing that fails deletes nothing. Before the delete it copies the
  database into `backups/manual` beside it (`database_backup.copy_database_aside`, the helper the
  categorisation reset uses) and deletes nothing when it cannot. The receipts of the deleted rows
  are deleted through the session, so the model's `after_delete` hook removes each file; the
  foreign key's cascade skipped that hook and left the files on disk.
- **A bank that omits `cash_account_type` still gets its card typed**, from `_CARD_NAME_HINTS`
  (22 locales) plus `_CARD_BRAND_HINTS` gated on `_DEBIT_MARKERS` — "ICS Visa" is a card, "Visa
  Debit" is not. The list is credit-qualified throughout and contains no bare word for "card": the
  asymmetry runs the opposite way to `_SAVINGS_NAME_HINTS`, because a false positive here drops a
  *current* account out of the buffer and withholds net worth.
- **A card's monthly settlement is an internal transfer when the card holds its own row of it**
  (#1553, ADR-0037); without that row it is spending. The matcher pairs it on its own only
  when the card's payment leg names the payer's IBAN; when the issuer names nobody, nothing in the
  data connects the two legs and the spend is subtracted twice. Pairing on the amount is refused —
  it deletes a real expense and a real refund the first time two amounts coincide.
- **`Account.settlement_iban` is the missing fact, and only a human has it** (#410). It is the
  ISSUER's collection IBAN — the account the card is paid AT — which EB never sends, because it
  belongs to the issuer rather than to the card: `_extract_iban_from_account_payload` already
  reads all four places an IBAN can sit on a card's own `AccountResource`. It is deliberately not
  `Account.iban`: that column is unique, two cards from one issuer share a collection IBAN, and
  the sync MERGES accounts by it. Once set, it joins the matcher's IBAN index, so the ordinary
  pairing path links the payment to the card's own row of it, within four days either way. Since
  #1553 it is no longer in `_own_ibans`: there it kept the payment out of every figure whether or
  not the card's row was in Balance. It is never put in `account_ibans` — it says who to PAY the
  card, not what the card is.
- **The effect follows the kind, in every reader** (#416). The column deliberately survives a
  retype away from card, so retyping back restores the answered settlement; its EFFECT must not,
  because the control that clears it only renders on card rows. The matcher applies that guard
  inline, and since #1553 it is the only reader. The two cashflow filters read the column until
  then, through `own_account_ibans.own_iban_select()` — which exists because `_own_ibans` and
  `budget_envelopes._cashflow_spend_filters` each restated the union by hand and so each missed the
  guard the matcher got.
- **Unset means the pre-#410 behaviour, and it says so:** the `card_settlement_unknown` alert
  fires for an active card with transactions and no settlement IBAN. Degrading silently into a
  double-counted figure is the outcome the whole issue exists to prevent.
- **Pagination**: keep calling with `continuation_key` until `null`. Safety cap: 50 pages
  in `EnableBankingClient.get_transactions`, logs warning on truncation.
- **Retries**: `_request_with_retry` does exponential backoff + jitter on `{429, 500, 502, 503, 504}`
  and network errors. Max 3 retries. Respects `Retry-After` up to 30 seconds per retry
  (`_MAX_RETRY_AFTER_SECONDS`, #1700); an unreadable value (`inf`, `nan`, negative, an HTTP date)
  takes the backoff. Do not retry 4xx (except 429).
- **An answer that cannot be read is a provider error, not an empty one** (#1776). A 200 whose
  body is not JSON (empty, an HTML maintenance page) is an `EnableBankingError` naming the status
  and the path, never the body, and is not asked again: as `JSONDecodeError` it stopped the whole
  sync with "Unexpected error during sync", naming no account. A transactions answer without a
  `transactions` list (or JSON that is neither an object nor a list) raises one too, and the
  account fails as on any refusal (`provider_error:`, rolled back, retried by the next run): read
  as an empty listing, it hid the account's pending rows as no longer listed. A session or
  `/details` refresh the sync can do without is skipped as after a refusal.
- **`ErrorCode`s** to consider in retry/error handling:
  `ASPSP_RATE_LIMIT_EXCEEDED`, `ASPSP_TIMEOUT`, `EXPIRED_SESSION`, `REVOKED_SESSION`,
  `WRONG_CONTINUATION_KEY` (session expired mid-pagination → restart sync).
- **A gone session is not an interrupted one (#1972).** `EXPIRED_SESSION`, `REVOKED_SESSION`,
  `CLOSED_SESSION` and a 410 mean the consent itself ended (`is_session_gone`): a transactions
  page refused so notes the account `session_expired: the bank answered status=<code>
  code=<error_code> for this account; link the bank again`, the "link the bank again" headline,
  and rolls it back. Only `WRONG_CONTINUATION_KEY` is `incomplete_sync` ("retried next run"):
  a revoked consent read as one promised a retry that every next run was refused again, beside
  "Sync failed". A session whose `GET /sessions/{id}` answers a status other than `AUTHORIZED` is
  not spoken to at all (backend-architecture, sync flow step 1), and `GET /sync/list-sessions`
  marks a stored one so `reconnect_required`: the card says *Restore needed*, not *Active* (#2115).
- **`WRONG_TRANSACTIONS_PERIOD` (422)** — many PSD2 banks expose only ~90 days of history
  without a fresh SCA and reject a wider `date_from`. `iter_transaction_pages` catches this on
  the first page, clamps `date_from` to `date_to − 89 days` and retries ONCE (banks that allow
  more never hit this path), so a 90-day-limited account syncs what it can instead of failing.
  The shortening is not silent (#1711): it calls `on_truncation("the bank's 90-day window",
  <shortened date_from>)`, so the sync reconciles pending rows from the shortened day only and
  as a listing not read in full (a pending row in the gap is never hidden as "no longer
  listed"), and the account's `/sync/status` note is `transactions_missing:` naming the gap
  (#1776; it was `incomplete_sync:`, whose headline says "retried next run"). The next
  run starts at the latest booking minus the overlap, so the days before the shortened window
  stay missing unless a statement import fills them. The reload on the row menu
  (`force_sync_account`) reads the bank through `get_transactions`, which hands `on_truncation`
  on since #1776: it reconciles from the shortened day as a listing not read in full and writes
  the same note, and the page cap there counts as in the sync. A reset (`clear`) lists first and
  deletes from the shortened day (see the #1706 bullet), so the gap keeps what it had.
  **The gap is stored, so the note stays (#1988).** The note was process memory: the next run,
  which asks nothing of the gap, and a restart wiped it while the gap stayed. Each account's gaps
  now live in the `sync.listing_gaps` app setting (JSON, account id → first day asked, first day
  listed; no migration) and are noted by every run that lists the account, at the start
  (`restore_listing_gap_notes` in `main.py`) and after a reload for every other account. A
  listing read in full, with no cap and no shortening, from on or before a gap's first day takes
  it away, which in practice is a reload from that day after a fresh authorisation; a reload from
  a later day leaves the part before it noted. Within one run a note that run made (a refused
  balance) stands before a gap, a stored one or one the run just found and stored, which is noted
  from the next run on; a cap or unwritten rows still replace it. **The owner's decision B (5
  October 2026):** a bank that never lists further back kept the note for good, and as a
  `sync:account` alert it sent the daily digest every day. A note that says only the stored gaps
  (`listing_gap_notes`) stays on the account and is no alert (`alerts.py`); any other account
  note stays one, also beside a stored gap. And a statement import clears what it covers
  (`fill_listing_gaps`, on the one-step route's three formats, the dialog's commit and so the
  import task, in the import's own commit): its rows form blocks with no more than two weeks
  between two rows, and each block, reaching on each side to the farthest row the account already
  holds within two weeks of its end, takes those days off the gaps. A longer stretch without a row
  is a hole and stays noted. A held row reaches one step only, never as a chain: the bank's rows
  lie days apart on both sides of a short gap, and a chain of them would let a statement for any
  other month clear it. The one step is what lets monthly statements imported one by one join up,
  and the bank's rows at a gap's edges count. A note of the gaps alone follows at once.
- **`date_to` is the reader's day** (`today_local()`), not the UTC date: between midnight and
  02:00 in Amsterdam the UTC date is still yesterday, and a run then asked for nothing of today.
- **Disconnect flow** (`DELETE /api/v1/sync/disconnect/{id}`) first calls
  `EnableBankingClient.delete_session()` so bank consent is also revoked at the ASPSP;
  then local cleanup. 404 from the ASPSP call is tolerated.

---
