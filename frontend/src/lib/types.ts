// Types that match the backend's Pydantic schemas exactly

type TokenStatus = "ok" | "warning" | "expired";

/** A manual account a SimpleFIN account may take over: one in its currency (#1838). */
interface SimpleFinLinkCandidate {
  account_id: string;
  name: string;
  /** Its visible transactions, and the days the first and the last stand on. */
  transactions: number;
  first_booking: string | null;
  last_booking: string | null;
}

/** One account a SimpleFIN Bridge connection syncs (#1795). */
interface SimpleFinAccount {
  account_id: string;
  name: string;
  currency: string;
  last_synced: string | null;
  /** The manual account it took over (#1838), and the day its history starts. */
  linked: { name: string; history_from: string | null } | null;
  /** The manual accounts in its currency it may take over; empty once it took one over. */
  link_candidates: SimpleFinLinkCandidate[];
}

/** One bank connection at SimpleFIN Bridge, and the accounts Balance syncs from it. */
interface SimpleFinInstitution {
  name: string;
  url: string | null;
  accounts: SimpleFinAccount[];
}

/** One entry of the bridge's error list, cleaned by the server before it is shown. */
interface SimpleFinErrorEntry {
  code: string;
  message: string;
  institution: string | null;
  account_name: string | null;
}

/** `GET /simplefin/status`: where the connection stands. The access itself never comes back. */
export interface SimpleFinStatus {
  connected: boolean;
  connected_at: string | null;
  revoked: boolean;
  revoked_message: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  errors: SimpleFinErrorEntry[];
  institutions: SimpleFinInstitution[];
  history_complete: boolean;
  requests_last_day: number;
  request_budget: number;
  next_request_at: string | null;
  next_sync_at: string | null;
  /** Any manual account at all, in any currency: an account with none in its own says so. */
  has_manual_accounts: boolean;
}

export interface SyncStatus {
  status: TokenStatus;
  days_until_expiry: number | null;
  expiry_date: string | null;
  reauth_url: string | null;
  last_sync_at: string | null;
  accounts_synced: number;
  is_syncing: boolean;
  phase?: string | null;
  progress_message?: string | null;
  current_account_id?: string | null;
  current_account_name?: string | null;
  current_date_from?: string | null;
  current_date_to?: string | null;
  accounts_total?: number;
  /** The account the run is on, 1-based, while it fetches transactions — the "3 of 7" on the
   *  menu row and the fraction its groove fills to (#1195). Absent or null outside that phase. */
  current_account_index?: number | null;
  transactions_synced?: number;
  /** Rows the run hid as probably the same booking as an imported or hand-typed row: marked as
   *  its duplicate, reversibly (#1455). */
  marked_duplicate?: number;
  last_error?: string | null;
  /** The newest sync that fetched an account, from the ledger's own record (#1296): survives a
   *  restart, never advances on a failed round, null on an install no bank has ever synced. */
  last_success_at?: string | null;
  /** When the most recent attempt ran, if it failed and no success came after it. */
  last_attempt_failed_at?: string | null;
  last_attempt_error?: string | null;
  /** Per account, what the last run could not do — `<kind>: <diagnostic>` (#716). */
  account_errors?: Record<string, string>;
}

export interface LinkedAccount {
  uid: string;
  name: string | null;
  iban: string | null;
  identification?: string | null;
  /** The stored account this entry stands for, resolved by the backend: its own uid when a row
   *  carries it, else the row an earlier consent created for the same account (by
   *  identification hash), else the row with its IBAN (#1179). Null when nothing stored matches. */
  account_id?: string | null;
}

/** One bank link as `GET /sync/list-sessions` lists it — a provider session, or a local-only
 *  account standing in for one (the backend's `BankSessionRead`, #1030). */
interface BankSession {
  session_id: string;
  accounts: LinkedAccount[];
  valid_until: string | null;
  reconnect_required: boolean;
  no_accounts_from_bank: boolean;
  aspsp_name: string | null;
  aspsp_country: string | null;
  psu_type: string | null;
  can_disconnect: boolean;
  source: "session" | "database_only";
}

export interface BankSessionsList {
  sessions: BankSession[];
  total: number;
}

/** `GET /sync/list-aspsps` (`AspspListRead`): the banks of a country and how long a consent each grants. */
export interface AspspList {
  country: string;
  aspsps: string[];
  consent_days: Record<string, number | null>;
}

/** `GET /sync/connect` (`ConnectRead`). */
export interface ConnectStart {
  auth_url: string;
  message: string;
}

export interface AccountRead {
  id: string;
  iban: string;
  name: string;
  balance: number;
  /** WHETHER `balance` was measured at all. `absent` means nobody stated it — the column is NOT
   *  NULL so the number above is a placeholder, not a figure, and it must never be summed or
   *  rendered as an amount. Null = the row predates this field and still counts (#412).
   *  `transfers` = the one-sided transfer pass topped this account up, so no human stated the
   *  figure but a real movement did; it counts (#594). Never written on a card — nothing but a
   *  person may state a card's balance. */
  balance_source: "provider" | "transactions" | "user" | "transfers" | "absent" | null;
  /** THE DAY `balance` IS TRUE FOR, and the day the transfer pass counts from: a transfer booked
   *  before it was already inside the stated figure (#626). Null = the row predates this field,
   *  and the account's creation day stands in. A reader may state an earlier day when the figure
   *  comes off a statement that reached them late (#634). ISO "YYYY-MM-DD". */
  balance_as_of: string | null;
  currency: string;
  is_active: boolean;
  /** The reader hid this account (#579). Listed only with `include_hidden`; a sync never clears it. */
  hidden_by_user: boolean;
  /** Where the reader placed it in the accounts panel (`POST /accounts/reorder`); null when nobody
   *  has, and then the name decides (#1078, F40). `lib/account-order.ts` reads it. */
  sort_order?: number | null;
  /** False when the reader left it out of every figure (#1078, F41); it stays listed. */
  counts_in?: boolean;
  /** The last day it was open, once the reader closed it (#1078, F21); ISO "YYYY-MM-DD". */
  closed_on?: string | null;
  is_manual: boolean;
  is_own_account: boolean;
  /** `card` is seeded from an ISO 20022 `CARD` account and is NOT spendable money (#126).
   *  `payment_service` is only ever the reader's choice, on a linked account (#1395). */
  manual_account_kind:
    "savings" | "checking" | "card" | "broker" | "debt" | "payment_service" | null;
  /** HOW `manual_account_kind` was decided: `bank` (the provider sent an ISO 20022 code), `name`
   *  (guessed from the account name), `user` (chosen by hand). Null = unknown, typed before this
   *  was recorded and NOT reconstructable — show no provenance rather than a guessed one (#413). */
  account_kind_source: "bank" | "name" | "user" | null;
  /** For a card: the issuer's collection IBAN — the account its monthly settlement is paid TO.
   *  Enable Banking never sends it, so a human enters it. Null means the settlement is not
   *  recognised and the card's spend counts twice (#410). */
  settlement_iban: string | null;
  /** For a card: the payee its payment names, as the reader typed it, for a payment no IBAN
   *  names; Safe to spend keeps that payment out of the bills (#2507). */
  settlement_payee?: string | null;
  savings_goal: number | null;
  savings_target_date: string | null;
  low_balance_threshold: number | null;
  last_synced: string | null;
  created_at: string;
  updated_at: string;
}

/** One payment the reader could point at as "this is what settles my card" (#413). Described the
 *  way they would recognise it — a date, a name and an amount — because they recognise a payment
 *  and do not recognise an IBAN, and so cannot see a typo in one. */
export interface SettlementCandidate {
  counterparty_iban: string;
  counterparty_name: string | null;
  last_date: string;
  last_amount: number;
  occurrences: number;
  currency: string;
}

export interface ManualAccountCreate {
  iban: string;
  name?: string;
  balance?: number;
  currency?: string;
  is_own_account?: boolean;
  account_kind?: "savings" | "checking" | "card" | "broker" | "debt";
  /** ISO "YYYY-MM-DD". Omitted records today. */
  balance_as_of?: string;
}

export interface AccountUpdate {
  name?: string;
  balance?: number;
  /** ISO "YYYY-MM-DD". Only read beside a `balance`; omitted records today. */
  balance_as_of?: string;
  balance_change_reason?: string;
  is_active?: boolean;
  /** Hide (true) or restore (false) — the reader's flag, which no sync touches (#579). */
  hidden_by_user?: boolean;
  /** Leave out of every figure (false) or count again (true) (#1078, F41). */
  counts_in?: boolean | null;
  /** Close on this day, never after today; null reopens (#1078, F21). */
  closed_on?: string | null;
  is_own_account?: boolean;
  manual_account_kind?: "savings" | "checking" | "card" | "broker" | "debt" | "payment_service";
  /** Empty string clears it, which puts the card back in the unrecognised state. */
  settlement_iban?: string | null;
  /** At least four letters or digits; empty string clears it (#2507). */
  settlement_payee?: string | null;
  savings_goal?: number;
  savings_target_date?: string | null;
  low_balance_threshold?: number | null;
}

export interface AccountReconcile {
  account_id: string;
  stored_balance: number;
  derived_balance: number;
  difference: number;
  transaction_count: number;
}

export interface AccountBalanceAdjustment {
  id: number;
  account_id: string;
  old_balance: number;
  new_balance: number;
  delta: number;
  reason: string | null;
  created_at: string;
}

/** One transfer the one-sided pass applied to a hand-kept account, in the pot's own terms (#1196). */
export interface AccountMovement {
  transaction_id: string;
  date: string;
  /** What the pot gained (positive) or lost (negative). */
  amount: number;
  currency: string;
  source_account_id: string | null;
  source_account_name: string | null;
  description: string | null;
}

/** The accounts panel's totals, summed on the server in the base (#1850); null = withheld. @public */
export interface AccountGroupTotal {
  group: "linked" | "manual";
  count: number;
  total_base: number | null;
}

/** `GET /accounts/summary` (#1850): the accounts panel's totals. */
export interface AccountsSummary {
  base_currency: string;
  count: number;
  total_base: number | null;
  groups: AccountGroupTotal[];
  converted: boolean;
  unconvertible_currencies?: string[];
}

/** `GET /accounts/{id}/flows`: one account's money in and out, in the base (#1850); null = withheld. @public */
export interface AccountFlows {
  base_currency: string;
  count: number;
  income: number | null;
  expenses: number | null;
  transfers: number | null;
  net: number | null;
  unconvertible_currencies?: string[];
}

export interface AccountBalanceTrendPoint {
  date: string;
  balance: number;
}

export interface TransactionSplit {
  category_id: string;
  amount: number;
  note?: string | null;
}

export interface TransactionRead {
  id: string;
  account_id: string | null;
  booking_date: string;
  value_date: string | null;
  transaction_date?: string | null;
  amount: number;
  currency: string;
  counterparty_name: string | null;
  counterparty_iban: string | null;
  /** The reader's own name for the counterparty (#1234), beside the bank's text; display only. */
  counterparty_label?: string | null;
  /** The statement import that wrote this row (#1041), if one did — the Hidden tab groups on it. */
  import_run_id?: string | null;
  description: string | null;
  /** The bank's line as it first arrived, written once and never overwritten. */
  original_description?: string | null;
  raw_payload?: Record<string, unknown> | null;
  category_id: string | null;
  is_manual_override: boolean;
  is_locked_by_user?: boolean;
  is_auto_categorized?: boolean;
  is_internal_transfer: boolean;
  /** Left out of the totals on its own (#604, F13); its balance still counts. */
  excluded_from_reports?: boolean;
  /** Set only on the `merged_only` view: the transaction this one was soft-merged into. */
  duplicate_of_id?: string | null;
  matched_transfer_id: string | null;
  /** Account the counterpart leg belongs to — resolved by the server, not by the page (#555). */
  matched_transfer_account_id?: string | null;
  notes: string | null;
  tags: string[] | null;
  splits: TransactionSplit[] | null;
  categorization_source: string | null;
  default_category_id: string | null;
  categorization_confidence: number | null;
  merchant_clean_name?: string | null;
  merchant_id?: number | null;
  merchant_website_url?: string | null;
  counterparty_bank_name?: string | null;
  attachment_count?: number;
  created_at: string;
  updated_at: string;
  is_recurring_override?: boolean | null;
  is_subscription?: boolean;
  is_fixed_cost?: boolean;
  import_source: "psd2" | "statement_import" | "legacy_sync" | "manual";
  /** The account's balance right after this booking (#1077, F19), in its currency; only on a list
   *  of exactly one account sorted by date, and null where the balance is withheld. */
  running_balance?: number | null;
}

export interface CityCoordinatesRead {
  query: string;
  city: string;
  latitude: number;
  longitude: number;
  country_code: string | null;
  source: string | null;
}

type AttachmentOcrStatus = "processing" | "matched" | "unmatched" | "ocr_failed";

export interface AttachmentOcrAmountCandidate {
  amount: number;
  score: number;
  has_decimals: boolean;
  has_currency: boolean;
  line_has_total_keyword: boolean;
}

export interface TransactionAttachment {
  id: number;
  user_id: number | null;
  transaction_id: string | null;
  filename: string;
  storage_path: string;
  /** True when the row names a file that is no longer on disk — offer no download for it. */
  file_missing?: boolean;
  content_type: string;
  file_size: number;
  ocr_status: AttachmentOcrStatus;
  extracted_amount: number | null;
  extracted_date: string | null;
  ocr_amount_candidates?: AttachmentOcrAmountCandidate[];
  created_at: string;
}

export interface AttachmentLinkRequest {
  transaction_id: string;
}

export interface DecisionTraceStep {
  stage: string;
  matched: boolean;
  category_id: string | null;
  source: string | null;
  confidence: number | null;
  detail: Record<string, unknown> | null;
}

export interface DecisionExplainResponse {
  transaction_id: string;
  selected_stage: string;
  category_id: string | null;
  confidence: number | null;
  policy_version_id: string;
  policy_version_label: string | null;
  decided_at: string;
  stage_trace: DecisionTraceStep[];
}

interface StageCoverageRow {
  stage: string;
  decisions: number;
  coverage: number;
}

interface StageDriftRow {
  stage: string;
  current_coverage: number;
  previous_coverage: number;
  delta: number;
}

interface StageTimingRow {
  stage: string;
  samples: number;
  avg_ms: number;
  p95_ms: number;
  max_ms: number;
  previous_avg_ms: number;
  delta_avg_ms: number;
  relative_delta_pct: number;
  regression: boolean;
}

interface RegressionRow {
  stage: string;
  severity: "low" | "medium" | "high";
  delta_avg_ms: number;
  current_avg_ms: number;
  previous_avg_ms: number;
  relative_increase_pct: number;
}

/** The counts behind the one sentence and the one bar on Settings → Categorization. */
interface CategorizationOverview {
  /** Rows Balance was asked to sort: every row except the ones filed by hand. */
  transactions: number;
  sorted_by_balance: number;
  waiting: number;
  hand_filed: number;
  /** False tells nothing-to-measure from zero: no decision was ever recorded. */
  engine_ran: boolean;
  rules: number;
  learned: number;
}

export interface CategorizationMetricsResponse {
  overview: CategorizationOverview;
  window_days: number;
  total_decisions: number;
  precision_proxy: number;
  recall_proxy: number;
  active_policy_version: string | null;
  active_policy_label: string | null;
  last_retrain_at: string | null;
  stage_coverage: StageCoverageRow[];
  stage_drift: StageDriftRow[];
  drift_score: number;
  stage_timing: StageTimingRow[];
  regressions: RegressionRow[];
  regression_count: number;
  regression_score: number;
}

/** Totals over a whole filtered selection — the backend's `/transactions/summary`. */
export interface TransactionSummary {
  /** The installation's base, which both totals are in (#1850). */
  base_currency: string;
  count: number;
  counterparties: number;
  /** Absolute total in the base currency: summed per currency and converted per group, never
   *  raw-added. Null when the selection holds a currency with no rate; the counts stay exact. */
  total_abs_base: number | null;
  /** Signed total in the base currency — debits negative — own-account transfers always left out
   *  (#795). The phone list's header. Null for the same reason as the absolute total. */
  net_base: number | null;
  /** @deprecated The old name of `total_abs_base`, sent until v1.0.0 (#1850). */
  total_abs_eur?: number | null;
  /** @deprecated The old name of `net_base`, sent until v1.0.0 (#1850). */
  net_eur?: number | null;
  unconvertible_currencies?: string[];
  /** The credit and the debit side of the same filter, when asked with `sides` (#2696): each the
   *  answer `direction=credit` or `direction=debit` gives. Null when not asked. */
  sides?: TransactionSummarySides | null;
}

/** The two directions of one selection; a side the filter's own direction leaves out is null. */
interface TransactionSummarySides {
  credit: TransactionSummary | null;
  debit: TransactionSummary | null;
}

/** A row that could be the other leg of a transfer the matcher missed (#1075). */
export interface TransferCandidate {
  id: string;
  account_id: string;
  booking_date: string;
  amount: number;
  currency: string;
  counterparty_name: string | null;
  description: string | null;
  days_apart: number;
}

export interface PaginatedTransactions {
  items: TransactionRead[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  /** Set when the rows carry `running_balance` (#1077, F19): the currency of that one account. */
  running_balance_currency?: string | null;
}

/** One tag the listed transactions carry, and on how many of them (#1077, F43). */
export interface TransactionTagCount {
  tag: string;
  count: number;
}

/** A restated account balance — a kind of its own in the list, never a booking (#1077, F44). */
export interface BalanceCorrection {
  id: number;
  account_id: string;
  /** The local day it was made. */
  day: string;
  /** The new balance less the old, in `currency`. */
  delta: number;
  old_balance: number;
  new_balance: number;
  currency: string;
  reason: string | null;
}

export interface PaginatedBalanceCorrections {
  items: BalanceCorrection[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface BalanceCorrectionFilter {
  from_date?: string;
  to_date?: string;
  account_ids?: string[];
  sort_by?: "booking_date" | "amount";
  sort_dir?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

/** Possible-duplicate groups, and how many of them there really are.
 *
 *  `groups` is capped for payload size, `total_groups` is the count, and `truncated` says even
 *  that is a floor because the scan behind it hit its own bound — a screen showing that number
 *  has to say "more than", not print it. */
export interface DuplicateSuspects {
  groups: TransactionRead[][];
  total_groups: number;
  returned_groups: number;
  truncated: boolean;
}

/** The stored count of rows a statement imported twice left behind (#847) — measured by a
 *  background scan at start and after every import, merge, unmerge and repair, never on the
 *  request. `measured` is false until the first scan has finished; the counts are zero then. */
export interface DoubleImportStatus {
  measured: boolean;
  /** Rows a repair would hide: the later copy of every pair inserted at two different moments. */
  hidden_rows: number;
  /** Every suspect pair, uncapped — the screen's own list is bounded, this is not. */
  pairs: number;
  measured_at: string | null;
  /** A record of an earlier repair exists, so it can be put back. */
  undo_available: boolean;
}

export interface DoubleImportRepairResult {
  hidden: number;
  renamed: number;
  backup: string;
}

export interface DoubleImportUndoResult {
  restored: number;
  hidden_by_run: number;
  names_back: number;
}

interface BankImportAccountResolution {
  detected_iban: string | null;
  /** An ICS card statement's customer number: the card account's own number, which the new
   *  account's number field starts with (#1552). */
  detected_account_number?: string | null;
  /** The card issuer's IBAN from the statement header, offered on the done panel to a card
   *  without a settlement IBAN (#1553). */
  proposed_settlement_iban?: string | null;
  matched_account_id: string | null;
  matched_account_name: string | null;
  needs_manual_linking: boolean;
}

interface BankImportDuplicateMatch {
  transaction_id: string;
  booking_date: string;
  amount: number;
  description: string | null;
  counterparty_name: string | null;
  similarity: number;
}

interface BankImportFieldConfidence {
  booking_date: number;
  amount: number;
  sign: number;
  description: number;
}

export interface BankImportPreviewRow {
  import_token: string;
  line_number: number;
  booking_date: string;
  merchant_name: string;
  description_raw: string;
  amount: number;
  currency: string;
  counterparty_iban: string | null;
  counterparty_name: string | null;
  potential_duplicate: boolean;
  duplicate_match: BankImportDuplicateMatch | null;
  in_psd2_window: boolean;
  /** This account already carries this row's source line: the same statement, imported before
   *  (#794). Decided by the raw line, not by the parsed name, so a parser update cannot undo it.
   *  Skipped on commit; the checkbox is disabled. */
  already_imported: boolean;
  // Evidence / explainability fields
  source_page: number | null;
  source_lines: number[];
  raw_line_excerpt: string;
  parse_strategy: string;
  confidence: number;
  warnings: string[];
  field_confidence: BankImportFieldConfidence;
}

/** A figure a statement's header states that the rows read from it do not reach (#1544). */
interface BankImportTotalsMiss {
  figure: "out" | "in" | "closing";
  /** The figure as the statement states it. */
  statement: number;
  /** The same figure from the rows read. */
  rows: number;
  /** How far apart the two are, never negative. */
  difference: number;
}

/** The totals a statement's header states, checked against the rows read (#1544): the check on the
 *  whole file. The server compares, within half a cent; the dialog only says what it found. */
interface BankImportStatementTotals {
  stated_out: number;
  stated_in: number;
  /** Signed the ledger's way: what is owed on a card is negative. Null where the header has none. */
  opening: number | null;
  closing: number | null;
  adds_up: boolean;
  misses: BankImportTotalsMiss[];
}

/** What OCR could not give from a statement it read (#1644). The dialog says each in its own line:
 *  a page without text and a page past the cap are missing from the rows, and totals it could not
 *  read checked nothing. */
interface BankImportScanReport {
  /** Pages OCR read and got no text from, numbered from 1. */
  pages_without_text: number[];
  /** Pages past the most OCR reads from one file, which were not read, numbered from 1. */
  pages_past_cap: number[];
  /** The header's totals were read, so the rows were checked against them. */
  totals_checked: boolean;
}

/** Which number of a date such as 09/10/2026 is the day: the first (dmy) or the second (mdy). */
export type DateOrder = "dmy" | "mdy";

/** How a CSV's dates such as 09/10/2026 were read (#1831), and what decided it: the reader's
 *  answer, the file (a number above 12 in one place), the installation's country, or nothing, and
 *  then the dialog asks before the file may go in. */
export interface BankImportDateReading {
  order: DateOrder;
  decided_by: "reader" | "file" | "country" | "none";
  /** The first date of the file that reads both ways, as the file writes it, and its two readings. */
  example: string | null;
  example_day_first: string | null;
  example_month_first: string | null;
}

export interface BankImportPreviewResult {
  bank_key: string;
  bank_name: string;
  account_resolution: BankImportAccountResolution;
  total_rows: number;
  psd2_coverage_start: string | null;
  rows: BankImportPreviewRow[];
  /** Entries the parser refused rather than guessed at, one sentence each (#100, #102). */
  skipped_entries?: string[];
  /** The header's totals against the rows read (#1544); null where the file states none. */
  totals?: BankImportStatementTotals | null;
  /** What OCR could not give from a statement it read (#1644); null for a file read without it. */
  scan?: BankImportScanReport | null;
  /** How the file's two-way dates were read (#1831); null for a file without such a date. */
  date_reading?: BankImportDateReading | null;
}

export interface BankImportCommitResult {
  account_id: string;
  total_detected: number;
  selected_for_import: number;
  imported: number;
  duplicates_skipped: number;
  skipped_unselected: number;
  /** Selected rows whose source line the account already carried — skipped, counted apart. */
  already_imported: number;
  /** Rows written this time that look like a row an earlier run wrote (a report, #782). */
  matched_earlier_rows: number;
  /** Rows written this time that are probably one the account already had from another source:
   *  hidden at once as its duplicate, reversibly, and counted within `imported` (#1455). */
  marked_duplicate?: number;
  /** The run this import was stamped with (#1041) — the handle for undoing it; null when nothing was written. */
  import_run_id?: string | null;
  /** Selected rows dated after a closed account's closing day, left out, and their lines (#2172). */
  after_closing_day?: number;
  after_closing_day_lines?: number[];
}

/** One statement import as it happened (#1041); the list for it is #1076's, the type is here so the contract names it. */
export interface ImportRunRead {
  id: string;
  created_at: string;
  filename: string | null;
  account_id: string | null;
  /** csv · camt053 · mt940 · bank-statement (the reviewed path). */
  source_format: string;
  imported: number;
  /** Of those, how many are hidden today — undone, or merged as duplicates. */
  hidden: number;
  /** Of the hidden, how many sit behind ANOTHER row as its duplicate (#1546): what the import marked
   *  as already there from another source, or merged since. "Put back all" on its head restores them. */
  marked_duplicate?: number;
  /** When an undo of this run last hid a row (UTC); null while the run stands. */
  undone_at?: string | null;
}

/** What keying an old statement's rows from its file would do (#1546). Counts only; nothing written. */
export interface SourceKeyPlan {
  account_id: string;
  /** Lines the file was read into. */
  lines: number;
  /** Distinct (booking date, amount) groups among those lines. */
  groups: number;
  /** Rows on the account that would take the key of their line. */
  rows_to_key: number;
  groups_to_key: number;
  /** Left alone: the file and the account hold a different number of rows there. */
  groups_refused: number;
  /** Left alone: a row there already carries a key. */
  groups_already_keyed: number;
  /** How a CSV's two-way dates were read (#1866), as the import preview says it; null when none. */
  date_reading: BankImportDateReading | null;
}

/** What keying the file's rows came to (#1546). */
export interface SourceKeysWritten {
  account_id: string;
  /** Rows that now carry the key of their line; nothing else about them changed. */
  written: number;
  groups_refused: number;
  groups_already_keyed: number;
  /** The database copy taken before writing; empty when nothing was written. */
  backup: string;
}

/** What undoing a statement import came to (#1041): never fewer hidden than promised without saying so. */
export interface ImportUndoResult {
  run_id: string;
  row_count: number;
  hidden: number;
  kept_edited: number;
  /** Rows kept because a duplicate is hidden behind them: a later sync or import (#1577). */
  kept_linked?: number;
  already_hidden: number;
  hidden_ids: string[];
}

export interface PushSubscriptionRead {
  id: number;
  endpoint: string;
  user_agent: string | null;
  triggers: string;
  is_active: boolean;
}

export interface NotificationPresetRead {
  id: string;
  name: string;
  description: string;
  triggers: string;
  supports_push: boolean;
}

export interface NotificationChannelRead {
  id: number;
  name: string;
  channel_type: string;
  target_masked: string;
  triggers: string;
  is_active: boolean;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface NotificationChannelCreate {
  name: string;
  channel_type?: string;
  target_url: string;
  triggers?: string;
  preset_id?: string;
  is_active?: boolean;
}

export interface NotificationChannelUpdate {
  name?: string;
  channel_type?: string;
  target_url?: string;
  triggers?: string;
  preset_id?: string;
  is_active?: boolean;
}

export interface CategoryRead {
  base_currency: string;
  id: string;
  name: string;
  color: string | null;
  icon: string | null;
  monthly_budget: number | null;
  is_system: boolean;
  /** Balance ships this category (#1359): its name is translated and it cannot be deleted. */
  is_shipped?: boolean;
  /** A fixed cost by the owner's list — the set the "Fixed costs" filter lists (#1359). */
  is_fixed_cost?: boolean;
  is_excluded_from_cashflow?: boolean;
  is_archived?: boolean;
  rollover_enabled?: boolean;
  /** What this envelope should HOLD by month end — not what gets put in, which is
   *  `monthly_budget`. `null` means no target; the suggestion then falls back to the trailing
   *  median. Refused on a subcategory, which has no envelope of its own (#408). */
  target_amount?: number | null;
  parent_id?: string | null;
  /** Where the reader placed it (`POST /categories/reorder`); null when nobody has, and then the
   *  name decides. `lib/category-order.ts` reads it the way the board does (#1078, F54). */
  sort_order?: number | null;
  /** `income` for the income category and everything under it, `expense` for the rest — set by
   *  the server from where the category hangs (#1042), the one definition of an income category. */
  kind?: "income" | "expense";
  /** Only on the answer to a move under a group that carries the budget (#2187, ruling A): what
   *  the category's envelope held went with it, per month; a negative amount is a shortfall. */
  money_moved?: CategoryMoneyMoved | null;
}

interface CategoryMoneyMoved {
  /** `out_of_group`: the category left the group; every envelope and the pool kept their balance. */
  direction?: "into_group" | "out_of_group";
  group_id: string;
  group_name: string;
  /** The running month: the only one whose amount below zero is a shortfall. */
  running_month: string;
  months: { month_key: string; amount: number }[];
  /** What Ready to assign did, measured on the board before and after: from the running month to
   *  the month after the last budget row; empty when no month moved. Above zero it rose; null where
   *  only one side could be read. */
  ready_to_assign?: { month_key: string; amount: number | null }[];
  /** How much more it moves in each month after the last entry: a month ahead counts the standing
   *  plan, so a plan the move changed counts once more in every further month. Null when unknown. */
  ready_to_assign_each_month_after?: number | null;
}

export interface CategoryCreate {
  /** OMIT IT. The server's `default_factory` makes `cat_<uuid8>`, and an id derived from the name
   *  is not an id — it is an abbreviation of the name at the moment of creation, wrong from the
   *  first spelling correction anybody makes. Existing categories keep the ids they have: those
   *  are the keys the transactions hang on. */
  id?: string;
  name: string;
  color?: string;
  icon?: string;
  monthly_budget?: number;
  parent_id?: string | null;
}

export type RuleMatchField = "description" | "counterparty_name" | "counterparty_iban";

export interface RuleRead {
  id: number;
  pattern: string;
  match_field: RuleMatchField;
  category_id: string | null;
  priority: number;
  is_active: boolean;
  amount_min: number | null;
  amount_max: number | null;
  created_at: string;
  updated_at: string;
  /** True when the pattern is exactly one counterparty IBAN and the ledger was asked for the
   *  party behind it (the list endpoint only). */
  single_iban?: boolean;
  /** The counterparty name on the most recent transaction with that IBAN; null when the ledger
   *  holds no transaction with the number yet. */
  counterparty_name?: string | null;
  /** The pattern repeats a repeat, so the engine leaves the rule out (#1970). */
  pattern_skipped?: boolean;
  /** Exactly as Balance ships it, switched on: every rule of the reader's goes first (#2025). */
  shipped?: boolean;
}

/** What a rule write did to the transactions already in the ledger.
 *  `matched` is how many the rule reaches; `recategorized` how many actually changed category. */
export interface RuleWriteResult {
  rule: RuleRead;
  matched: number;
  recategorized: number;
  /** Finding the rows ran out of time: nothing was counted, and the next sync files them (#2025). */
  timed_out: boolean;
}

/** What deleting a rule did: the same numbers as a write, without the rule that is gone (#2056). */
export interface RuleDeleteResult {
  matched: number;
  recategorized: number;
  timed_out: boolean;
}

export interface RuleCreate {
  pattern: string;
  match_field?: RuleMatchField;
  category_id?: string | null;
  priority?: number;
  is_active?: boolean;
  amount_min?: number | null;
  amount_max?: number | null;
}

export interface RuleUpdate {
  pattern?: string;
  match_field?: RuleMatchField;
  category_id?: string | null;
  priority?: number;
  is_active?: boolean;
  amount_min?: number | null;
  amount_max?: number | null;
}

export interface RuleTestRequest {
  pattern: string;
  match_field?: RuleMatchField;
  limit?: number;
  /** The engine refuses a transaction outside the rule's range, so the proof applies it too. */
  amount_min?: number | null;
  amount_max?: number | null;
  /**
   * The category the rule is going to assign. With it, the proof leaves out the rows the engine
   * refuses for their direction — a payment out under an income category — and reports them apart.
   */
  category_id?: string | null;
}

interface RuleTestSample {
  id: string;
  booking_date: string;
  amount: number | null;
  counterparty_name: string | null;
  description: string | null;
  matched_value: string;
}

export interface RuleTestResult {
  match_count: number;
  total_scanned: number;
  samples: RuleTestSample[];
  /**
   * Field values the pattern did NOT match, and only when nothing matched at all.
   *
   * A miss is where the reader most needs to see the field: samples are built from hits, and bank
   * descriptions are line-wrapped mid-word, so what is on screen is often not what is searched.
   */
  unmatched_samples: string[];
  /**
   * Matches per calendar month over the twelve months ending with the current one, oldest first.
   *
   * A count says how many rows a pattern reaches; this says whether it reaches them steadily or
   * caught one burst. Matches older than the window are in `match_count` and not here, so the
   * bars are a distribution and never the total.
   */
  months: number[];
  /** First day of the oldest month in `months` — the window is the server's, not the browser's. */
  months_start: string | null;
  /**
   * How many of the matches the reader filed by hand. Saving will not move these; the engine
   * skips them. It is the part of the count that is going to stay where it is.
   */
  already_categorized: number;
  /** Booking date of the oldest match, or null when nothing matched. */
  oldest_match: string | null;
  /**
   * Rows the pattern and range hit but the engine will never file: payments out under the income
   * category the rule names. Not in `match_count`, the samples or the months. Zero without a
   * category in the request.
   */
  refused_by_direction: number;
}

/* `note` is the thirteenth block — a sentence the reader typed, and the only type that reads no
   data. Its `datasource` is absent rather than empty: the backend refuses a note that carries one,
   because a note answered by the planner would be stamped with a scope and printed beside figures
   as though somebody had computed it. */
/* `sparkline` is her §30 (12 September 2026): a quarter-width block with ONE series and no axis,
   whose axis is two lines of words under the line. `filters.lookback` (6 · 12 · 24) is the length
   of the series — the report period gives only its end. */
export type ReportWidgetType =
  | "note"
  | "sankey"
  | "bar"
  | "stacked_bar"
  | "line"
  | "scatter"
  | "radar"
  | "pie"
  | "area"
  | "kpi"
  | "custom_kpi"
  | "table"
  | "statement"
  | "sparkline"
  /* #1668: the Insights table of where the money goes, as a block, answered by the page's own
     service (`years` on its resolved payload) and drawn as the page draws it. No quotation marks
     in this union: `check_paired_sets.py` reads every quoted string in it as a type. */
  | "years_table";

/* Exported since #688: the gallery probe builds a layout of its own, one leading block per
   template, and a hand-rolled shape there would drift from the one the wire validates. */
export interface ReportTemplateLayoutItem {
  widgetId: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ReportTemplateDatasource {
  key: string;
  dimensions: string[];
  metrics: string[];
  filters: Record<string, unknown>;
}

export interface ReportTemplateWidget {
  id: string;
  type: ReportWidgetType;
  /**
   * ABSENT ON A NOTE at runtime — the one block with nothing to fetch, and the backend refuses one
   * that carries a source anyway (her section 22).
   *
   * OPTIONAL SINCE THE PRINTED PAGE LEARNED ABOUT THE NOTE. Every other block has one; the note
   * has none, and the backend refuses a note that carries one.
   */
  datasource?: ReportTemplateDatasource;
  style?: Record<string, unknown>;
}

export interface ReportTemplateConfig {
  layout: ReportTemplateLayoutItem[];
  widgets: ReportTemplateWidget[];
  /**
   * WHICH BLOCKS ARE ON WHICH SHEET, once somebody has managed the pages (her section 21).
   *
   * Absent means the flow decides, which is what every report starts as and most stay. It appears
   * the moment a page is inserted, duplicated, moved or emptied — and an EMPTY page is the reason
   * the field has to exist at all: a flow has no way to say "a sheet with nothing on it", and her
   * section 21 needs one.
   */
  pages?: string[][];
  /**
   * THE REPORT FILTER (her section 23) — two exclusion lists, and no third axis.
   *
   * It lives on the config rather than in `runtime_filters` because it has to travel with the
   * report into the PDF, the workbook, the archive and a scheduled send; `runtime_filters` is
   * per-call and a schedule passes none. Absent means the whole household, which is also her
   * neutral state: the panel starts fully ticked and you tick things OFF, so "no filter" and
   * "nothing excluded" are the same report.
   */
  filters?: {
    exclude_account_ids?: string[];
    exclude_category_ids?: string[];
  };
  /**
   * HER SWITCH IN THE PERIOD PICKER (section 9): "Vergelijk met vorige periode". On, every block
   * that knows a comparison shows its t.o.v.-column; a block that does not know one does not
   * change. ABSENT READS ON — every report saved before this field printed its comparisons, and
   * a saved report may not change shape because a switch appeared. Off travels with the report
   * like the filter does: the planner reads it, so the PDF, the workbook and a scheduled send all
   * answer the same question the screen does. One block can still opt out of an ON report
   * through its own `compareColumn`.
   */
  compare?: boolean;
  /**
   * PAPER IS A PROPERTY OF THE REPORT (her section 4, and `ANTWOORD-canvas-is-papier` §1), so it
   * is saved with it: chosen in her section 13 dialog, kept by *Opslaan als nieuw*, read by a
   * scheduled send. Absent means A4, which is what every report starts as.
   */
  paper?: "a4" | "letter";
  /**
   * THE COVER, when the reader has answered (her section 13: "een voorblad komt erbij vanaf drie
   * pagina's, en is daaronder aan of uit te zetten"). Absent means nobody answered and the flow
   * decides — a cover from three composed pages. Saved for the same reason as `paper`.
   */
  cover?: boolean;
}

interface ReportRenderRequest {
  from_date: string;
  to_date: string;
  locale: string;
  runtime_filters: Record<string, unknown>;
}

export interface ReportPreviewRequest extends ReportRenderRequest {
  config_json: ReportTemplateConfig;
}

export interface ReportXlsxExportRequest extends ReportPreviewRequest {
  file_name: string;
  report_title?: string | null;
  /**
   * THE WORDS THE WORKBOOK PRINTS, in the reader's own language.
   *
   * Every translation in this app lives on this side, so the client sends the words.
   *
   * Keys the server knows: `overview`, `sheet`, `type`, `rows`, `period`, `empty_no_rows`,
   * `empty_source_unavailable`, `empty_filtered_out`, `empty_source_deleted`, plus `column.<key>`
   * for a dataset column and `type.<widget_type>` for a block type. Anything absent falls back to
   * the English the workbook has always printed, so an older client keeps working.
   *
   * Since 12 September 2026 also `source`, `updated` (the two lines the Excel dialog promises on
   * the Report tab), and `notes`, `page`, `note` for the annotation table under the contents.
   */
  labels?: Record<string, string>;
  /**
   * THE ANNOTATION BLOCKS, each with the page it stands on (her section 22: "mee in Excel op het
   * tabblad Rapport met paginanummer"). The planner never sees a note and the page is the sheet's
   * own pagination, so the client says which page. Empty notes do not travel.
   */
  notes?: Array<{ page: number; heading: string | null; text: string }>;
}

/**
 * What a resolved dataset was asked. Stamped by the planner so the client never has to guess
 * which columns a dataset meant — see `resolution-scope.ts`.
 *
 * Optional on the widget below, because an archived report rendered before the stamp existed
 * must still open. Absent means "cannot be checked", which is treated as drawable: refusing to
 * show every report anyone saved last month would be a worse answer than the one it replaces.
 */
/** Which rows a figure counted. Every clause is a separate flag so a reader can see WHICH rule two
 *  widgets disagree about, and a cover page can tell whether one sentence is true of all of them. */
/* Read by the chip on the block — her choice 1f, next to the title and never hover-only, "because
   that is how the card repayment went unnoticed for eight months". */
export interface ReportWidgetScope {
  /** "cashflow" | "spend" | "activity" — a plain string, so an older client and a newer backend
   *  cannot disagree about an enum. */
  name: string;
  excludes_internal_transfers: boolean;
  excludes_duplicates: boolean;
  excludes_own_counterparties: boolean;
  excludes_cashflow_excluded_categories: boolean;
  restricts_accounts: boolean;
  /** Accounts the figure could draw from, or null when it was not restricted. */
  account_ids?: string[] | null;
  account_names?: string[] | null;
  /** Fields this scope does not cover (formula's point-in-time variables). */
  unscoped_fields?: string[];
}

export interface ReportWidgetQuestion {
  datasource_key: string;
  dimensions: string[];
  metrics: string[];
  filters: Record<string, unknown>;
  /** The row limit that applied — the datasource's bounds and default over what was asked (#1269).
   *  Null or absent on a stamp written before it existed. */
  applied_limit?: number | null;
  from_date: string;
  to_date: string;
  /** The window actually READ, when the resolver widened it — a level needs a course, so a stock
   *  series in a one-month report reads two years (`_stock_window`). Null, or absent on a payload
   *  that predates the field, whenever the block simply followed the report. */
  read_from_date?: string | null;
  read_to_date?: string | null;
  /** Where the DATA begins, when the window reaches back past it (her §26.3) — measured on the
   *  source, never on the rows, because a quiet January is not the start of a household. Null on
   *  every report the source can answer in full. */
  data_from?: string | null;
  /** Which rows the figure counted, as opposed to what it was asked. Null for a datasource
   *  that reads no transaction — which a reader must NOT take to mean "all accounts" — and for an
   *  archived payload rendered before the scope existed. */
  scope?: ReportWidgetScope | null;
  /** What the scope's two exclusion nets dropped in this block's window — named on the stamp only
   *  when true here (her answer of 24 September). Null for a scope that excludes no category. */
  left_out?: { categories: boolean; single_bookings: boolean } | null;
  /** What each metric summed to over the WHOLE dataset, before the row limit. A reader shown six
   *  of twenty-five rows can be told what the other nineteen were worth; the page itself can only
   *  add up what it was given. Empty on an archived payload written before this existed. */
  totals?: Record<string, number>;
  /** How many rows the total refused, per metric, over the WHOLE dataset — the reason a
   *  kerncijfer prints under its not-measured mark (her F13). Absent for a metric with no hole,
   *  and on an archived payload written before this existed. */
  unsummed?: Record<string, number>;
  /** The largest row per metric over the WHOLE dataset, before the row limit: the dimension
   *  values that identify it plus a `value`, ranked on absolute magnitude. A superlative is a
   *  claim about the whole set and the page can only rank the rows it was handed. Absent for a
   *  metric whose values are not all numbers, and on an archived payload written before this
   *  existed — in both cases the page says nothing rather than naming a local winner. */
  extremes?: Record<string, Record<string, unknown> & { value: number }>;
}

export interface ReportResolvedWidget {
  widget_id: string;
  widget_type: string;
  datasource_key: string;
  dataset: Array<Record<string, unknown>>;
  question?: ReportWidgetQuestion | null;
  /** Rows the datasource handed the resolver, before the row limit. The document prints every
   * row it is given and names the difference. Optional: a payload that predates the field. */
  total_rows?: number | null;
  /** THE WHOLE DATASET BEHIND A WINDOW — set by the canvas, never on the wire. A table that breaks
   * over sheets is drawn as one window per sheet; her §5 says a column reserves the width of its
   * LARGEST value, so the renderer sizes off this and the head stands still at the break. Absent on
   * every unbroken block, where `dataset` is the whole. */
  whole_dataset?: Array<Record<string, unknown>>;
  /** Whether the drilldown endpoint will answer for this dataset — the single definition.
   * Optional: an archived payload and the headless render session carry no stamp, and a falsy
   * value means the figures simply offer no click. */
  drilldown_supported?: boolean;
  /** WHY this block drew nothing, when it drew nothing — her sections 5 and 23 separate three
   * cases that look identical on a page. `no_rows` is an ANSWER (the period was empty);
   * `source_unavailable` and `filtered_out` are REFUSALS, and each carries its own sentence
   * inside the block's own axes plus its own way forward in the inspector. Absent on an archived
   * payload that predates the field, where the honest reading is "this payload does not say". */
  empty_reason?: "no_rows" | "source_unavailable" | "filtered_out" | "source_deleted" | null;
  /** The years table's whole answer (#1668): the Insights page's own table. */
  years?: InsightsYears | null;
}

export interface ReportRenderResponse {
  template_id: string;
  resolved_widgets: ReportResolvedWidget[];
  warnings: string[];
  generated_at: string;
  /** Held currencies no exact figure converts: their figures are withheld. Optional: an older
   *  backend omits it. */
  fx_estimate_currencies?: string[];
  /** Held currencies whose rate is out of date (#2008). Optional: an older backend omits it. */
  fx_stale_currencies?: string[];
}

export interface ReportTemplateRecord {
  id: string;
  user_id: number;
  name: string;
  description: string | null;
  category: string | null;
  config_json: ReportTemplateConfig;
  is_system: boolean;
  is_favorite: boolean;
  created_at: string;
  updated_at: string;
}

export interface ReportTemplateCreatePayload {
  name: string;
  description?: string | null;
  category?: string | null;
  config_json: ReportTemplateConfig;
  is_favorite?: boolean;
}

export interface ReportTemplateUpdatePayload {
  name?: string;
  description?: string | null;
  category?: string | null;
  config_json?: ReportTemplateConfig;
  is_favorite?: boolean;
}

export interface ReportTemplateVersionRecord {
  id: string;
  template_id: string;
  version_no: number;
  created_at: string;
  created_by_user_id: number | null;
  /* Her section 16 draws four things per line. Three of them are derived from the stored config
     rather than recorded beside it, so a version's description can never disagree with the version
     it describes; the fourth — the period the report stood on — is not recoverable, because a
     period is chosen per render and no template config carries one. */
  pages: number;
  blocks: number;
  /** A KEY, not a sentence: this list is read in twenty-two languages. */
  change_key: string | null;
  change_count: number;
  author_initial: string | null;
}

export interface ReportDrilldownRequest {
  datasource_key: string;
  widget_id?: string;
  dimensions?: string[];
  from_date: string;
  to_date: string;
  runtime_filters?: Record<string, unknown>;
  datasource_filters?: Record<string, unknown>;
  selected_row: Record<string, unknown>;
  /** The report's own filter (`config.filters`), so a bar opens the rows it counted (#2825, RPT-8). */
  report_filter?: Record<string, unknown>;
  limit?: number;
}

export interface ReportDrilldownRow {
  id: string;
  booking_date: string;
  amount: number;
  currency: string;
  account_id: string | null;
  account_name: string | null;
  category_id: string | null;
  category_name: string | null;
  counterparty_name: string | null;
  description: string | null;
  is_internal_transfer: boolean;
}

export interface ReportDrilldownResponse {
  datasource_key: string;
  total_rows: number;
  rows: ReportDrilldownRow[];
}

type ReportExportProfile = "standard" | "comfortable";

export interface ReportPdfExportRequest {
  report_html: string;
  stylesheet_hrefs: string[];
  inline_style_blocks: string[];
  file_name: string;
  export_profile: ReportExportProfile;
  /** The window the print covers and the saved report it came from — the archive row's columns
   *  (her section 16). A Balance preset that was never saved has no id to send. */
  period_from?: string | null;
  period_to?: string | null;
  template_id?: string | null;
  /** The report's own name, so the archive files the print under it and not under the file name. */
  report_title?: string | null;
}

export interface ReportShareRequest extends ReportPdfExportRequest {
  recipient_email: string;
  message?: string | null;
  /** Null or absent keeps the server's own `title · period` (her §14). */
  subject?: string | null;
}

export interface ReportShareResponse {
  sent: boolean;
  recipient_email: string;
  archive_id: string;
  filename: string;
  provider: string;
  mocked_delivery: boolean;
  created_at: string;
}

export interface ReportArchive {
  id: string;
  created_at: string;
  filename: string;
  /** The name the reader saw, verbatim. Null on a row archived before it was stored. */
  title: string | null;
  /* THE REGISTER'S COLUMNS (her section 16) — null on a print that predates them. */
  period_from: string | null;
  period_to: string | null;
  pages: number | null;
  template_id: string | null;
  /** The report it was printed from, today; null when that report is gone or was never saved. */
  template_name: string | null;
  /** That report's description — the line under the name saying what it is. */
  description: string | null;
  /** The rhythm of an active schedule on that report — one muted word behind the name. */
  schedule: "previous_month" | "previous_quarter" | "previous_year" | null;
}

export interface ReportArchiveListResponse {
  items: ReportArchive[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ReportArchiveDownloadResult {
  blob: Blob;
  file_name: string;
}

type ReportSubscriptionFormat = "pdf" | "xlsx";
/**
 * HER THREE RHYTHMS (§24), and the window each one carries — it is not a separate choice.
 * "Maandelijks stuurt de vorige volledige maand, per kwartaal het vorige kwartaal, jaarlijks het
 * vorige jaar. Elke andere invulling levert een zending op die twee keer hetzelfde zegt."
 *
 * The two to-date windows this used to hold are gone from what may be CHOSEN. They are not gone
 * from what may be READ — see `ReportSubscriptionRecord.period_strategy`.
 */
export type ReportPeriodStrategy = "previous_month" | "previous_quarter" | "previous_year";

export interface ReportSubscriptionRecord {
  id: string;
  user_id: number;
  name: string;
  recipient_email: string;
  report_format: ReportSubscriptionFormat;
  template_id: string | null;
  /* A PLAIN STRING ON THE WAY IN, and that is the same split the backend's read model makes. A
     schedule stored before the choices changed still comes back over the wire, and a read type
     narrower than what the database holds is how one stale row takes a whole list down. */
  period_strategy: string;
  locale: string;
  day_of_month: number;
  is_active: boolean;
  last_sent_at: string | null;
  last_sent_period: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  /* HER DIALOG'S "STAAT AAN" STATE (§24): who, when the next one goes and its window, how many
     went. The first is the recipient rows; the other three the endpoint computes. */
  recipients: string[];
  next_run_date: string | null;
  next_period_from: string | null;
  next_period_to: string | null;
  sent_count: number;
}

/** One send of a schedule — her history line `1 aug · juli 2026 · 3 pagina's · Bekijken`. */
export interface ReportSubscriptionDispatchRecord {
  id: string;
  sent_at: string;
  period_from: string;
  period_to: string;
  archive_id: string | null;
  pages: number | null;
  recipients: string[];
  status: "sent" | "failed" | string;
  error: string | null;
}

export interface ReportSubscriptionCreatePayload {
  name: string;
  recipient_email?: string;
  recipients?: string[];
  report_format?: ReportSubscriptionFormat;
  /** Required, never null: a schedule is a report (her section 24), and the server refuses one
   *  without it. */
  template_id: string;
  period_strategy?: ReportPeriodStrategy;
  locale?: string;
  day_of_month?: number;
  is_active?: boolean;
}

export interface ReportSubscriptionUpdatePayload {
  name?: string;
  recipient_email?: string;
  recipients?: string[];
  report_format?: ReportSubscriptionFormat;
  template_id?: string | null;
  period_strategy?: ReportPeriodStrategy;
  locale?: string;
  day_of_month?: number;
  is_active?: boolean;
}

export interface SystemConfig {
  base_currency: string;
  enable_banking_app_id: string;
  enable_banking_app_id_set: boolean;
  enable_banking_redirect_url: string;
  /** False on a cloud tenant: the hosting side fixes the redirect URL and the server refuses it. */
  enable_banking_redirect_url_editable?: boolean;
  /** The settings a cloud tenant's hosting side fixes (#2331), by field name: drawn read-only, a
   *  save of one is refused with 403. Empty on a self-hosted installation. */
  fixed_settings?: string[];
  enable_banking_cert_uploaded: boolean;
  enable_banking_cert_path: string;
  /** True while the redirect URL is still the compiled-in localhost default — nobody has set one. */
  enable_banking_redirect_url_is_default?: boolean;
  /** Scheme and host this request reached the install on; what the screen proposes as the address. */
  enable_banking_installation_origin?: string;
  sync_interval_hours: number;
  transaction_history_mode: string;
  transaction_history_days: number;
  transaction_sync_overlap_days: number;
  transfer_match_window_days: number;
  salary_cycle_enabled: boolean;
  salary_day_auto: boolean;
  salary_day: number;
  salary_detect_window_days: number;
  forecast_income_category_ids: string;
  low_balance_auto: boolean;
  forecast_income_auto: boolean;
  low_balance_threshold: number | null;
  fx_auto_refresh: boolean;
  demo_mode: boolean;
  environment: string;
  api_token_set: boolean;
  cors_origins: string[];
  trusted_proxy_ips: string;
  trusted_proxy_ips_editable: boolean;
  /** BALANCE_DEPLOYMENT (#2208): `cloud` hides the operator's tools; absent on an older backend. */
  deployment?: "selfhost" | "cloud";
  trusted_proxy_ips_proxy: string | null;
  trusted_proxy_ips_in_sync: boolean | null;
  /**
   * After a save that carried an app-id (#1104): how many open bank sessions were made under
   * another app-id than the one just saved. Absent or null on every other read.
   */
  enable_banking_sessions_under_previous_app_id?: number | null;
  ml_auto_retrain: boolean;
  category_proposals_enabled: boolean;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_from: string;
  alert_email_to: string;
  alert_email_enabled: boolean;
  assistant_provider: string;
  assistant_api_key_anthropic_set: boolean;
  assistant_api_key_openai_set: boolean;
  assistant_ollama_url: string;
  assistant_model: string;
  assistant_share_transactions: boolean;
  assistant_insights: boolean;
}

export interface SystemConfigUpdate {
  enable_banking_app_id?: string;
  trusted_proxy_ips?: string;
  enable_banking_redirect_url?: string;
  sync_interval_hours?: number;
  transaction_history_mode?: string;
  transaction_history_days?: number;
  transaction_sync_overlap_days?: number;
  transfer_match_window_days?: number;
  salary_cycle_enabled?: boolean;
  salary_day_auto?: boolean;
  salary_day?: number;
  salary_detect_window_days?: number;
  forecast_income_category_ids?: string;
  low_balance_auto?: boolean;
  forecast_income_auto?: boolean;
  low_balance_threshold?: number;
  fx_auto_refresh?: boolean;
  demo_mode?: boolean;
  ml_auto_retrain?: boolean;
  category_proposals_enabled?: boolean;
  smtp_host?: string;
  smtp_port?: number;
  smtp_user?: string;
  smtp_pass?: string;
  smtp_from?: string;
  alert_email_to?: string;
  alert_email_enabled?: boolean;
  assistant_provider?: string;
  assistant_api_key_anthropic?: string;
  assistant_api_key_openai?: string;
  assistant_ollama_url?: string;
  assistant_model?: string;
  assistant_share_transactions?: boolean;
  assistant_insights?: boolean;
}

interface AssistantRow {
  label: string;
  /** Null when it could not be converted to EUR. The label stays; the number goes. */
  amount: number | null;
  key: string | null;
  unit: string | null;
}

interface AssistantSeriesPoint {
  label: string;
  /** Null when it could not be converted. An empty point stays empty — never a zero. */
  value: number | null;
}

export interface AssistantAnswer {
  understood: boolean;
  intent: string | null;
  entity: string | null;
  period_label: string | null;
  date_from: string | null;
  date_to: string | null;
  value: number | null;
  /** The date `value` is true on, when the period does not already imply it. A figure in a
   *  SENTENCE carries its date in that sentence — prose gets quoted and repeated, so it is the
   *  one surface where a number loses its context the moment it travels. Null means today. */
  as_of?: string | null;
  currency: string;
  rows: AssistantRow[];
  series?: AssistantSeriesPoint[];
  /** "breakdown" → the series is a categorical split (render a proportion/pie chart) rather
   *  than a monthly time series. */
  kind?: string | null;
  source: string;
  txn_count?: number | null;
  /** Non-empty exactly when a figure above is null for want of a rate — the reason to say. */
  unconvertible_currencies?: string[];
}

export interface AssistantSuggestion {
  intent: string;
  example: string;
  /** Figures from the reader's own data for the chip label — an amount, a counterparty or a
   *  category name. Absent for a suggestion that names nothing. */
  params?: Record<string, string | number> | null;
}

export interface AssistantStatus {
  llm_enabled: boolean;
  provider: string | null;
  share_transactions?: boolean;
  /** "Why?" under a finding on Insights: a provider AND Insights with AI switched on. */
  insights_enabled?: boolean;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ProposedAction {
  id: string;
  kind: string;
  summary: string;
  params: Record<string, string | number>;
}

export interface AssistantChatResponse {
  source: string;
  reply: string | null;
  answer: AssistantAnswer | null;
  actions: ProposedAction[];
  followups: string[];
  conversation_id: string | null;
}

export interface AssistantMessageRead {
  role: "user" | "assistant";
  content: string;
  source: string | null;
  actions: ProposedAction[];
  answer: AssistantAnswer | null;
}

export interface AssistantConversationSummary {
  id: string;
  title: string | null;
  updated_at: string;
}

export interface AssistantConversationDetail extends AssistantConversationSummary {
  messages: AssistantMessageRead[];
}

export interface AssistantMemoryItem {
  id: string;
  content: string;
  created_at: string;
}

export interface AssistantModelsResponse {
  models: string[];
  error: string | null;
}

export interface AssistantDigest {
  period: string;
  headline: string;
  body: string;
  ai: boolean;
  facts: Record<string, unknown>;
}

export interface AssistantActResult {
  ok: boolean;
  message: string;
}

export interface AssistantTestResult {
  ok: boolean;
  message: string;
}

/**
 * The activity log — one row per thing that happened (the owner's ruling of 19 September 2026,
 * the designer's panel 39). `event` is `<kind>.<what>`, a key the screen turns into a sentence;
 * `detail` holds the facts that sentence needs — counts, a file name, a pattern — never an amount.
 */
export type ActivityKind =
  | "access"
  | "sync"
  | "import"
  | "rule"
  | "category"
  | "receipt"
  | "backup"
  | "update"
  | "setting"
  /** Every look at the waitlist's addresses, and the launch mail (#2080). */
  | "waitlist"
  /** The backend's own journal (the owner, 19 September 2026: one log, not two), read only when
   * chosen by name and never part of "all kinds". */
  | "journal";

export const ACTIVITY_KINDS: readonly ActivityKind[] = [
  "access",
  "sync",
  "import",
  "rule",
  "category",
  "receipt",
  "backup",
  "update",
  "setting",
  "waitlist",
  "journal",
];

/** The owner's waitlist screen (#2080): one confirmed address, its language and its consent. */
export interface WaitlistEntry {
  id: number;
  email: string;
  locale: string;
  /** When the reader confirmed by their own click (UTC). */
  confirmed_at: string;
}

/** A page of confirmed addresses and the counters beside them. */
export interface WaitlistOverview {
  items: WaitlistEntry[];
  total: number;
  pending: number;
  unsubscribed: number;
  launch_mailed: number;
  launch_waiting: number;
}

interface WaitlistMonth {
  month: string;
  count: number;
}

/** Who unsubscribed and when, as counts: the fingerprints name nobody. */
export interface WaitlistUnsubscribes {
  total: number;
  months: WaitlistMonth[];
}

export interface WaitlistLookupResult {
  unsubscribed: boolean;
  unsubscribed_at: string | null;
}

/** The launch mail in one language, as the owner types it. */
export interface WaitlistLaunchWords {
  subject: string;
  body: string;
}

export interface WaitlistLaunchResult {
  sent: number;
  failed: number;
  /** Mails the server did not take this time (a relay's or a policy's refusal): tried next run. */
  deferred: number;
  remaining: number;
}

export interface ActivityEvent {
  id: number;
  occurred_at: string;
  kind: ActivityKind;
  event: string;
  detail: Record<string, string | number | boolean | null>;
  failed: boolean;
}

export interface ActivityPage {
  items: ActivityEvent[];
  total: number;
  retention_days: number;
  /** The local days of the oldest and newest row the window holds, over ALL rows — null on an
   * empty log. The date range reaches no further than these (the owner, 19 September 2026). */
  span_from: string | null;
  span_to: string | null;
}

export interface ActivityFilter {
  kind?: ActivityKind;
  /** Local calendar days, ISO `YYYY-MM-DD`, both inclusive. */
  from?: string;
  to?: string;
  failed?: boolean;
  q?: string;
}

export interface SystemVersion {
  app_version: string;
  environment: string;
  python_version: string;
  alembic_head: string | null;
  db_size_bytes: number;
  db_path: string;
  uptime_seconds: number;
}

/** The dashboard's own certificate, from the file `TLS_CERT_FILE` names (#1814). */
export interface ConnectionCertificate {
  file: string;
  /** False when the file is missing, unreadable or not a certificate; the rest is then empty. */
  readable: boolean;
  names: string[];
  /** ISO `YYYY-MM-DD`, UTC. */
  expires_on: string | null;
}

/** `GET /system/connection`: what the installer chose, read back for Settings → System (#1814). */
export interface SystemConnection {
  reach: "direct" | "proxy";
  /** The `TRUSTED_PROXY_IPS` entries outside this machine, in order. */
  proxies: string[];
  https: "local" | "proxy" | "none";
  certificate: ConnectionCertificate | null;
  /** `WEBAUTHN_RP_ID`; empty when the name is derived from the address each visit comes in on. */
  passkey_name: string;
  /** The host this visit came in on. */
  visit_name: string;
  passkey_count: number;
  /** Passkeys exist, a name is configured, and this visit's host is not WEBAUTHN_ORIGIN's, else the name. */
  passkey_name_mismatch: boolean;
  /** What the panel says about passkeys on this visit: the table of #2083, decided on the server. */
  passkey_notice: "past_the_proxy" | "mismatch" | "cannot_add" | null;
}

/** Which bank connection an installation's country is offered (#1799): Enable Banking in the EEA
 *  and the UK, SimpleFIN Bridge in the US and Canada, statement import everywhere else. */
export type BankRoute = "enable_banking" | "simplefin" | "import";

/** `GET /region`: the installation's country and timezone, and what the country decides (#1799). */
export interface InstallationRegion {
  /** ISO 3166-1 alpha-2; NL until one is chosen. */
  country: string;
  /** IANA zone: the clock of every day, month and scheduled job. */
  timezone: string;
  /** ISO 4217: what a new account, asset or investment starts in when none is given. */
  currency: string;
  bank_route: BankRoute;
  first_weekday: "mon" | "sun" | "sat" | "fri";
  /** Whether a price index ships for the country; without one Insights shows amounts as spent. */
  price_index: boolean;
  /** Whether the country was ever chosen; until it is, the language writes the notation. */
  chosen: boolean;
  /** ISO 4217: the base currency every combined figure is in (#1851). EUR on an installation from
   *  before the choice. */
  base_currency: string;
  /** Whether the base is fixed: the ledger has data, so it cannot change any more. */
  base_currency_fixed: boolean;
}

interface RegionCountry {
  code: string;
  currency: string;
  bank_route: BankRoute;
  /** The base an installation there starts with: its currency where the ECB quotes it, else EUR. */
  base_currency: string;
}

/** `GET /region/options`: what Settings → Region can choose from. */
export interface RegionOptions {
  countries: RegionCountry[];
  timezones: string[];
  /** Every currency that can be the base: the ECB's and the euro, sorted. */
  base_currencies: string[];
}

export interface RegionWrite {
  country?: string | null;
  timezone?: string | null;
  base_currency?: string | null;
}

export type IntegrationStatus = "in_use" | "failing" | "available" | "off";

export interface IntegrationItem {
  key: string;
  name: string;
  category: string;
  hosts: string[];
  purpose: string;
  data_sent: string;
  auth: string;
  optional: boolean;
  trigger: string;
  /**
   * Her 106: whether anything of yours leaves this box for this call. It is the catalogue's own
   * flag and it decides the row's shape — one line when nothing of yours goes out, the four-line
   * block when it does.
   */
  sends_your_data: boolean;
  docs_url: string;
  alternatives: string[];
  status: IntegrationStatus;
}

export interface IntegrationCatalog {
  items: IntegrationItem[];
}

export interface SystemHealth {
  /** When the sync job is next due, ISO; null when nothing is scheduled or the job is parked. */
  next_sync_at?: string | null;
  version: SystemVersion & { merchant_count?: number };
  storage: {
    db_size_bytes?: number;
    disk_free_bytes?: number;
    disk_total_bytes?: number;
    disk_used_pct?: number | null;
  };
  memory: { total_mb?: number; available_mb?: number; used_pct?: number };
  services: Record<
    string,
    {
      active?: string;
      sub?: string;
      n_restarts?: string;
      memory_mb?: number | null;
      memory_peak_mb?: number | null;
      cpu_seconds?: number | null;
    }
  >;
  ocr: { ready?: boolean };
  /**
   * What the sandbox lets the service write, asked of the filesystem rather than read from the
   * unit file. The service may write its `data` directory and its own `.env` and nothing else; when
   * one of those is refused, saving a setting cannot work — and until this line existed the reader
   * only found that out by pressing Save and meeting "Internal server error."
   */
  writable?: {
    all_ok: boolean;
    targets: { name: string; path: string; writable: boolean; reason: string | null }[];
  };
  disk_alert_threshold_pct: number;
}

export interface UpdateCheckResponse {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string | null;
  release_notes: string | null;
  checked_at: string;
  /** False when the installation's origin is not on GitHub: no release could be asked for (#2237). */
  can_check: boolean;
}

/** GET /system/update/status: what the last in-app update run wrote; `detail` is set on failure. */
export interface UpdateStatusResponse {
  stage: string;
  status: "idle" | "in-progress" | "ok" | "failed";
  previous_commit: string | null;
  started_at: string | null;
  /** How long the running step has taken, counted by the server; null when nothing runs. */
  stage_elapsed_seconds: number | null;
  detail: string | null;
  /** The command that reads the update's journal on this host: its unit, user or system (#2227). */
  journal_command?: string | null;
}

interface OcrRuntimeDependencyStatus {
  available: boolean;
  path: string | null;
  version: string | null;
  error: string | null;
}

export interface OcrRuntimeHealth {
  ready: boolean;
  missing: string[];
  checks: Record<string, OcrRuntimeDependencyStatus>;
  recommended_install_command: string;
}

/** One recorded step in a figure's computation trace (see FigureTrace). EXPORTED since the panel's
 * ledger is drawn in the reader's own language: `lib/figure-steps.ts` maps a step to its message
 * and needs the shape to do it. */
export interface CalcStep {
  op: string;
  label: string;
  /** Null when the step was withheld — an amount in a currency with no rate (#1349). */
  result: number | null;
  count: number;
  currency: string;
  detail: Record<string, unknown> | null;
}

/**
 * Machine-checkable record of how a user-facing figure was computed: ordered steps that
 * reconcile to `result`, plus any self-declared degraded conditions (`flags`).
 */
export interface FigureTrace {
  figure_id: string;
  /** Null when the figure could not be computed at all (#1349). */
  result: number | null;
  currency: string;
  computed_at: string;
  spec_version: string;
  side: string;
  steps: CalcStep[];
  flags: string[];
}

/** One named input to a non-additive figure derivation. `name` is the stable code the panel
 * localises on (`figures.input.*`); `label` is English by design, the fallback. */
export interface DerivationInput {
  name: string;
  label: string;
  value: number;
  unit: string;
  role?: string | null;
  weight?: number | null;
  detail?: Record<string, unknown> | null;
}

/**
 * Machine-checkable record of how a *non-additive* figure was computed: a named `operation`
 * (ratio / weighted_sum / trimmed_mean / composite) over `inputs` that recomputes to `result`.
 * Sibling to FigureTrace for ratios and statistics that don't sum. `result` is null when the
 * figure is undefined for its inputs (e.g. runway when the burn rate is 0).
 *
 * Her rule (the non-digit part of a number is the grip) gives these the same panel as the money
 * figures: `FigureExplain` reads a derivation as inputs and a result.
 */
export interface DerivationTrace {
  figure_id: string;
  result: number | null;
  unit: string;
  operation: string;
  formula: string;
  computed_at: string;
  spec_version: string;
  side: string;
  result_precision?: number | null;
  min_result?: number | null;
  max_result?: number | null;
  inputs: DerivationInput[];
  flags: string[];
}

export interface DashboardSummary {
  base_currency?: string;
  net_worth: number | null; // null: no rate for a held currency — withheld, not estimated
  net_worth_delta_month: number | null; // null: no rate for a held currency — withheld, not estimated
  net_worth_delta_pct: number | null;
  /** A manual asset or liability was valued for the FIRST time inside this period, so the delta
   *  reflects an entry rather than a movement. The card drops its percentage when true. */
  /** A net-worth leg was recorded for the first time inside the period — an entry, not growth. */
  entry_in_period?: boolean;
  total_income_month: number | null; // null: no rate for a held currency — withheld, not estimated
  total_expenses_month: number | null; // null: no rate for a held currency — withheld, not estimated
  cashflow_month: number | null; // null: no rate for a held currency — withheld, not estimated
  investments_total: number | null; // null: no rate for a held currency — withheld, not estimated
  /** EUR total of the active accounts typed as savings. The complement of
   *  `accounts_balance_non_savings`; the two add up to `accounts_balance_total` exactly, because
   *  all three come from ONE walk over the same rows — the walk the net-worth trace's
   *  `sum_accounts` step is built from. Null when a currency held here has no rate, or a card's
   *  sign was never established. */
  accounts_balance_savings?: number | null;
  /** EUR total of every other active account. Untyped accounts land here on purpose: the two
   *  halves are complements rather than two filters, so an account with no kind cannot fall out
   *  of both and make them silently fail to add up. */
  accounts_balance_non_savings?: number | null;
  /** EUR total of every active account balance — no investments, no manual assets. Read from
   *  the net-worth trace's own `sum_accounts` step, so it is the same figure the headline is
   *  built from. Null when that trace is unavailable. */
  accounts_balance_total?: number | null;
  exclude_internal: boolean;
  /** Bookings in the period left out of the totals on their own (#604), not counting one whose whole
   *  category is excluded. */
  left_out_bookings?: number;
  yoy_income?: number | null;
  yoy_expenses?: number | null;
  yoy_cashflow?: number | null;
  yoy_net_worth_delta?: number | null;
  /**
   * The date `net_worth` actually represents: the period end, today for a running period, or in
   * a gap between stored snapshots the day of the last one before it.
   */
  net_worth_as_of?: string | null;
  /** True when `net_worth` was calculated from bookings and dated valuations because its day
   *  precedes the first stored snapshot (#1559). */
  net_worth_computed?: boolean;
  /** On a computed figure, the legs with a member it could not count yet on its day:
   *  'account' | 'investment' | 'crypto' | 'asset' | 'liability'. Empty otherwise. */
  net_worth_unknown_legs?: string[];
  /** On a stored day, true when a part entered later with a value known that day, or a closed
   *  account the snapshot missed up to its closing day (#2164), was added to the snapshot (#1559):
   *  the figure's panel then says so. */
  net_worth_late_entry?: boolean;
  /** On a stored day, true when an account the reader has hidden since was taken off the
   *  snapshot (#1743): the figure is then not the one recorded on that date. */
  net_worth_less_hidden?: boolean;
  /** The date the delta's STARTING stand is true on. Shown only when it differs from the
   *  period start: otherwise "this month" is already complete and true. */
  net_worth_delta_since?: string | null;
  /** Present for the live headline; null otherwise. */
  net_worth_trace?: FigureTrace | null;
  /** Per-currency trace for total_income_month. */
  income_trace?: FigureTrace | null;
  /** Per-currency trace for total_expenses_month. */
  expense_trace?: FigureTrace | null;
  /** Income-minus-expenses trace for cashflow_month. */
  cashflow_trace?: FigureTrace | null;
  /** Per-currency trace for investments_total. */
  investments_total_trace?: FigureTrace | null;
  /**
   * Held currencies no exact figure converts (no ECB quote, no coin price). Every figure that
   * holds one is withheld (`null`), never estimated 1:1. Global rather than per-figure on purpose:
   * a surface without a caption would read as "fine". Empty when every held currency converts.
   */
  fx_estimate_currencies?: string[];
}

export interface DashboardPeriodFilter {
  from_date?: string;
  to_date?: string;
}

export interface IncomeSource {
  base_currency: string;
  name: string;
  /** Null when a currency this source paid in has no rate. The row keeps name and count. */
  total: number | null;
  count: number;
  unconvertible_currencies?: string[];
}

interface DailySpendDay {
  /** The booking date, the date the period and the Expenses KPI count on (#1708). */
  day: string;
  /** Null when an amount that day is in a currency with no rate: withheld, never € 0 (#1708). */
  total: number | null;
  count: number;
}

export interface DailySpendResponse {
  base_currency: string;
  days: DailySpendDay[];
}

export interface SalaryPeriod {
  key: string;
  anchor: string;
  from_date: string;
  to_date: string;
}

export interface SalaryDetection {
  auto: boolean;
  detected: boolean;
  detected_day: number | null;
  months_observed: number;
  effective_day: number;
  effective_window: number;
}

export interface NetWorthMilestone {
  id: number;
  date: string;
  label: string;
  icon: string | null;
  created_at: string;
}

export interface MilestoneCreate {
  date: string;
  label: string;
  icon?: string | null;
}

export interface CashflowPoint {
  base_currency: string;
  month: string;
  /** null when a currency in that month has no rate: unanswerable, not empty. */
  income: number | null;
  expenses: number | null;
  /** null when either operand is — a difference is only as answerable as what it subtracts. */
  net: number | null;
}

export interface CategoryBreakdown {
  category_id: string;
  category_name: string;
  color: string | null;
  icon: string | null;
  total: number | null;
  /** Null where a figure is withheld for want of a rate (#2150), as the two below. */
  percentage: number | null;
  budget: number;
  budget_used_pct: number | null;
  /** Subtree budget usage % (own + child spend ÷ budget) — the canonical "over budget" signal.
   *  Null where the envelope board withheld the ceiling (#1954): no percentage, never 0. */
  budget_used_pct_rollup?: number | null;
  /** What the envelope board counts as spent over the period, and what it lets the category
   *  spend (first month's carry-in + every assignment). Null without a budget (#1335), and null
   *  where a figure is withheld for want of a rate (#2117). */
  board_spent?: number | null;
  board_budget?: number | null;
  expected_pct?: number;
  parent_id?: string | null;
  projected_total?: number | null;
  effective_budget?: number | null;
}

export interface CategoryBreakdownResponse {
  base_currency: string;
  /** Categorized spending slices for the period. */
  items: CategoryBreakdown[];
  /** Sum of the categorized slices, in EUR (the canonical categorized total). */
  grand_total: number | null;
  /** Spend not attributed to any category, in EUR (total_spend − grand_total). */
  uncategorized_total: number | null;
  /** Full period expenses in EUR, counted per split part; equals DashboardSummary.total_expenses_month unless a split crosses a category left out of the totals (#1707). */
  total_spend: number | null;
  /** Signed steps (categorized + uncategorized) reconciling to total_spend. */
  total_spend_trace?: FigureTrace | null;
  // `budget_total` / `budgeted_spent_total` and their traces left with #1255: the Budgets card
  // reads the envelope board (`BudgetEnvelopeBoard.total_spent`, `total_spent_trace`).
}

interface FinancialHealthComponent {
  key: "goals" | "budget" | "networth" | "fixed_costs";
  score: number;
  max: number;
  available: boolean;
  /** The quantity this part was scored from — 0.71 for a 71% fixed-cost ratio. */
  measured?: number | null;
  /** How to read `measured`: a 0–1 share, a count, or a percentage-point delta. */
  measured_kind?: "ratio" | "count" | "delta_pct" | null;
  /** The value of `measured` at which this part scores its full 25. */
  full_at?: number | null;
  better_is?: "lower" | "higher" | null;
}

export interface FinancialHealthResponse {
  /** `null` when fewer than three of the four components could be measured — an absence, not a
   *  score of zero. The server withholds rather than rescaling a grade out of one or two parts. */
  total: number | null;
  grade: "A" | "B" | "C" | "D" | "F" | null;
  components: FinancialHealthComponent[];
  /** Composite derivation of the four component scores + net-worth branch; display-only. */
  financial_health_trace?: DerivationTrace | null;
}

/** The eight target kinds, in the order the chip row reads them: three cadences taken twice —
 *  set aside X again, or top the balance up TO X — and then the two balance targets, one with a
 *  deadline and one without. Named here rather than spelled inline, because the board row and the
 *  update body were two lists of seven that already disagreed with the server about the eighth. */
export type EnvelopeTargetType =
  | "monthly"
  | "refill"
  | "weekly"
  | "weeklyRefill"
  | "yearlySetAside"
  | "yearly"
  | "byDate"
  | "balance";

/** One line of the drawer under a budgeted category's row: what a subcategory spent this month,
 *  gross, with the board's own filters (#1255). */
interface BranchLine {
  category_id: string;
  category_name: string;
  spent_gross: number;
}

export interface BudgetEnvelopeItem {
  base_currency: string;
  envelope_id: string;
  month_key: string;
  category_id: string;
  category_name: string;
  category_color: string | null;
  category_icon: string | null;
  /** The group this envelope sits in: the category's parent, one level deep and no more.
   *  `null` means it has no group and stands on its own in the list. */
  parent_id: string | null;
  /** The group's display name, resolved by the board so the list does not have to fetch the
   *  category tree to write a heading. `null` exactly when `parent_id` is. */
  parent_name: string | null;
  rollover_enabled: boolean;
  status: "open" | "closed";
  /** Last month's `available_amount`, derived (B2) — no column stores it, and a running balance
   *  needs no month to be closed for it to exist. */
  opening_balance: number | null;
  budgeted_amount: number;
  /** Folded from this month's transactions every time it is read, closed months included: a
   *  correction to an old statement reaches the envelope it belongs to. */
  spent_amount: number | null;
  /** `opening_balance + budgeted_amount − spent_amount`. Derived, never stored. */
  available_amount: number | null;
  /** The category's standing target, copied onto the row so the board can show it beside
   *  `available_amount`. `null` when none is set (#408). MEANINGLESS WITHOUT `target_type`: the
   *  same 600 means assign 600 a month, top the balance up to 600, or build 600 by a date. */
  target_amount: number | null;
  /** Which of the eight kinds reads `target_amount`. `null` means no target is set. */
  target_type: EnvelopeTargetType | null;
  /** When a `byDate` target is due, or which day a `yearly` one comes round on. ISO `YYYY-MM-DD`.
   *  Meaningless for the other six kinds. */
  target_date: string | null;
  /** The day of the month a `monthly` or `refill` target falls due, 1–31, or `null` for no day.
   *  A DIFFERENT COLUMN FROM `target_date`, which is a calendar date on a deadline: this recurs
   *  inside every month. It changes no figure — it is what lets the auto-assign pill name an
   *  envelope that falls due this month and is still empty. */
  target_due_day: number | null;
  /** The month, `YYYY-MM`, this target is skipped for. A month key rather than a flag, so the
   *  skip ends by itself when the month turns. `target_needed` is 0 for that month. */
  target_snoozed_month: string | null;
  /** The reader's own note on the envelope. It belongs to the envelope, not to a month. */
  note: string | null;
  /** WHAT THIS ENVELOPE STILL NEEDS THIS MONTH, computed on the server through `target_type`
   *  rather than by subtracting the target from a balance — that is `refill`'s question, and
   *  asking it of all six kinds is what #943 shipped. Never negative. The row's target column,
   *  the below-target filter and `total_to_target` all read THIS figure, so no two of them can
   *  disagree about it. */
  target_needed: number | null;
  suggested_allocation: number;
  /** Recurring charges still expected this month, on the category or anywhere in its branch
   *  (#1611). Positive euros; 0 on any month but the current one. NOT part of `available_amount`
   *  — the money has not left the account yet. */
  planned_amount: number;
  /** What came back into the envelope this month, netted inside `spent_amount` (#1236): the row's
   *  last subline segment when above zero; null, never 0, where unconvertible, printed as a dash. */
  refunded_amount: number | null;
  /** Outflows booked directly on the envelope's own category, gross (#1255). With `branch_lines`
   *  and `refunded_amount` it adds up to `spent_amount`: own + lines − back. */
  own_spent_gross: number | null;
  /** Where within the branch the money went: one line per subcategory that spent, gross, largest
   *  first — the drawer under the dashboard card's row. Empty for a leaf. */
  branch_lines: BranchLine[];
  /** Every category below this one whose bookings count in `spent_amount`, any depth (#2825,
   *  TXN-8): with `category_id`, the categories of the rows the detail lists. Optional so a row
   *  built by hand (a test, a stub) without it lists the envelope's own category. */
  branch_category_ids?: string[];
  planned_count: number;
  /** True when a planned charge has no euro price (#1581): `planned_amount` is then the priced
   *  part only, and the row prints a dash rather than the part as the whole (#1781). */
  planned_unmeasured: boolean;
  /** Each charge behind `planned_amount`, oldest first — the row sums them, the detail lists
   *  them. Empty on every month but the current one. */
  planned_charges: PlannedCharge[];
  planned_next_date: string | null;
  /** `available_amount − planned_amount`, computed on the server: the detail's third figure,
   *  "expected over the end of the month" (#1044). Null when nothing is planned — then there is
   *  no projection, and the detail draws no line — and when a planned charge has no euro price
   *  (#1581): where the envelope lands is then unknown. */
  expected_end_of_month: number | null;
}

/** An envelope put aside on the Budgets screen, and the balance it kept. Not exported: the board
 *  is the only thing that carries these, and an export nothing imports is what `knip` is for. */
interface HiddenEnvelope {
  category_id: string;
  category_name: string;
  /** What it last held. Hiding writes nothing, so this is the last row the category has. */
  balance: number | null;
}

/** One recurring charge still expected out of an envelope this month — her §7 lists them. */
export interface PlannedCharge {
  /** `YYYY-MM-DD`: inside this month, or before it for a charge whose day has passed with
   *  nothing booked yet (#1608). */
  on: string;
  name: string;
  /** Positive euros: the price Safe to spend sets aside for this bill (#1611); null when the bill
   *  is in a currency with no EUR rate (#1581). */
  amount: number | null;
}

/** One counterparty's figures (#1082, F52): `GET /counterparties/{name}`. Money in EUR, folded per
 *  row; a row whose currency has no rate withholds the totals it belongs to and is named in
 *  `unconvertible_currencies`. Internal transfers and hidden duplicates are out. */
interface CounterpartyCategoryShare {
  category_id: string | null;
  category_name: string | null;
  transaction_count: number;
  amount: number | null;
}

interface CounterpartyMonth {
  month: string;
  paid: number | null;
  received: number | null;
  transaction_count: number;
}

export interface CounterpartyOverview {
  base_currency: string;
  name: string;
  /** The reader's own name for it (#1234), when the rows carry one. */
  label?: string | null;
  iban: string | null;
  transaction_count: number;
  paid_total: number | null;
  received_total: number | null;
  first_date: string | null;
  last_date: string | null;
  top_category_id: string | null;
  top_category_name: string | null;
  categories: CounterpartyCategoryShare[];
  months: CounterpartyMonth[];
  unconvertible_currencies: string[];
}

export interface BudgetEnvelopeBoard {
  base_currency?: string;
  month_key: string;
  items: BudgetEnvelopeItem[];
  /** In NONE of the figures above — no row exists for them this month. Listed under their own
   *  line, with the balance each one kept. */
  hidden: HiddenEnvelope[];
  /** The categories that spent this month without an envelope — no row of their own and in no
   *  row's branch — for the line under the board (#1079, F29). Net, like Spent; no category,
   *  uncategorised and internal transfers are not here. Optional so a board built by hand (a test,
   *  a stub) without it simply has no line. */
  outside_category_ids?: string[];
  /** What those categories spent together this month, positive. null: a currency without a rate —
   *  the line keeps the count and drops the amount. */
  outside_spent?: number | null;
  total_budgeted: number;
  total_spent: number | null; // null: no rate for a held currency — withheld, not estimated
  total_available: number | null; // null: no rate for a held currency — withheld, not estimated
  /** A STOCK, not a monthly flow (B2): `accounts_total − total_available`, on `as_of`. NEGATIVE IS
   *  A REAL STATE and it means two different things — on the current month more is in envelopes
   *  than is on the accounts; on a future month next month's income has not landed yet, which is
   *  ordinary. Render it as a number, never clamped. null: a currency has no rate, or
   *  `total_available` is itself withheld — half a subtraction is not an answer. */
  ready_to_assign: number | null;
  /** What was on the active accounts on `as_of`, FX-converted — the meter's right-hand end and the
   *  first term of her sentence, *"van het geld op je rekeningen zit € X in enveloppen"*. Withheld
   *  on the same condition as `ready_to_assign`. */
  accounts_total: number | null;
  /** The peildatum, `YYYY-MM-DD`: today on the current month, the month's last day on any other.
   *  Without it a past month's figure is today's balance under yesterday's heading. */
  as_of: string | null;
  /** What every envelope still lacks to reach its target, summed, each floored at zero — an
   *  envelope over its target lacks nothing and never funds another's shortfall. Envelopes with no
   *  target are not counted. null when `total_available` is withheld, since each shortfall is
   *  measured against it. */
  total_to_target: number | null;
  /** What the envelopes are SHORT this month, as a POSITIVE figure: Σ max(−available, 0). The
   *  third term of the screen's identity — `ready_to_assign + total_available + total_overspent =
   *  accounts_total` — and it is on the wire because a sum with a term in it is only a rule while
   *  that term is on the screen. 0 on a month where nothing is in the red, which is most of them.
   *  null when `total_available` is withheld: an envelope not measured may be short too (#2011). */
  total_overspent: number | null;
  /** WHAT THIS MONTH COSTS: every target's full monthly ask, before a euro of it is assigned.
   *  A different question from `total_to_target`, which is what is still missing — so the screen
   *  carries it as a sentence under the four gauges rather than as a fifth gauge beside them. */
  month_cost: number;
  /** What is likely to come in this month, averaged over the three before it. `null` means those
   *  three months hold no transaction at all, or the ledger has not seen all three from their
   *  first day (#1622), which is no ground to stand on; `0` means they held transactions and no
   *  inflow, which is a fact about the household. */
  expected_income: number | null;
  /** The earliest month this installation has anything in — a transaction or a budgeted envelope —
   *  as `YYYY-MM`, or null on an installation with neither. It is where the month picker stops
   *  paging back: a month before the data begins is an empty screen with a question in it, and
   *  that question has no answer. A property of the installation, not of the month shown. */
  first_month: string | null;
  open_count: number;
  closed_count: number;
  /** The local calendar day this month was closed on, `YYYY-MM-DD`; null while it is still open.
   *  DERIVED from the close's own postings on the server, not stored — a reopen removes them, so
   *  this goes back to null exactly when the envelopes do. */
  closed_on: string | null;
  /** Two signed steps (accounts on the peildatum, minus what is in envelopes) reconciling to
   *  ready_to_assign, plus a rounding adjustment where the cents need one. */
  ready_to_assign_trace?: FigureTrace | null;
  /** Signed macro steps (carried-in + budgeted − spent, plus a rounding adjustment) reconciling to total_available. */
  total_available_trace?: FigureTrace | null;
  /** The Spent gauge's trace: one signed step per envelope (the whole branch, net of refunds) plus
   *  a rounding adjustment — the figure the dashboard's Budgets card prints (#1255). */
  total_spent_trace?: FigureTrace | null;
}

/** A past month whose envelope rows are still open (#409).
 *  `GET /budgets/envelopes/unclosed-months`, oldest first — the Budgets screen draws one line from
 *  it and computes nothing. `reason` is why the catch-up close after a start left it open (#2186),
 *  null when it closes the month itself; `currencies` the codes without a rate with `no_rate`. */
export interface UnclosedMonth {
  month_key: string;
  reason?: "no_rate" | "no_backup" | "left_open" | "not_recorded" | null;
  currencies?: string[];
}

/** The envelope board's suggestion for one top-level category (#1977): its row's
 *  `suggested_allocation`, or, without a row, what its envelope would hold. */
interface PlanSuggestion {
  category_id: string;
  suggested_allocation: number;
}

/** `GET /budgets/plan-suggestions`: what Suggest in the Set budgets dialog fills in, one per
 *  top-level category the board has a suggestion for, budgeted or not. */
export interface PlanSuggestions {
  base_currency: string;
  month_key: string;
  items: PlanSuggestion[];
}

/**
 * One hand-made change to an envelope's balance — her §7 left column, second kind.
 *
 * NOT A SPEND: what left the household is already in that column as a transaction, under its own
 * name. This is money that changed rooms.
 */
export interface EnvelopeMovement {
  base_currency: string;
  /** `YYYY-MM-DD`, local. It sorts against a transaction's booking date. */
  on: string;
  /** Signed: positive arrived in this envelope, negative left it; null when the stored amount is unreadable. */
  amount: number | null;
  /** The envelope on the other side of a move; null means Ready to assign, which the screen
   *  names in the reader's own language. */
  counterpart_name: string | null;
  /** Its category, so a BUILT-IN name can be shown in the reader's language rather than in the
   *  English the column stores — the pair every other name on this board travels as. */
  counterpart_category_id: string | null;
  notes: string | null;
}

/** One month of an envelope's trend — `GET /budgets/envelopes/trend`, oldest first (#1079, F60). */
export interface EnvelopeTrendMonth {
  base_currency: string;
  /** `YYYY-MM`. */
  month_key: string;
  /** What the envelope spent that month, net and the whole branch — the Spent the board printed
   *  for it. Null when a booking in it could not be converted: withheld, never zero. */
  spent_amount: number | null;
}

/** Both sides of a move, so the caller can show what each envelope now holds. */
export interface EnvelopeMoveResult {
  base_currency: string;
  month_key: string;
  moved: number;
  from_envelope: BudgetEnvelopeItem;
  to_envelope: BudgetEnvelopeItem;
}

type RecurringCadence = "weekly" | "monthly" | "quarterly" | "yearly";
/** The income side's cadences: a credit every two weeks (#1829) and one twice a month on fixed days
 *  (#1863) are its own; the bills never have them. */
type RecurringIncomeCadence = RecurringCadence | "biweekly" | "semimonthly" | "fourweekly";
export type SubscriptionStatus = "active" | "paused" | "pending_cancel" | "canceled";
export type SubscriptionBillingCycle = "weekly" | "monthly" | "quarterly" | "yearly" | "unknown";

export interface SubscriptionProfile {
  key_kind: string;
  key_value: string;
  start_date?: string | null;
  contract_end_date: string | null;
  notice_period_days: number | null;
  billing_cycle: SubscriptionBillingCycle | null;
  /** A save of the reader's set or changed the cycle, an empty one included (#2151). */
  billing_cycle_by_reader?: boolean;
  status: SubscriptionStatus;
  created_at: string;
  updated_at: string;
}

export interface SubscriptionProfileUpsert {
  /** Left out, the server keeps the stored one (#2167). */
  start_date?: string | null;
  contract_end_date: string | null;
  notice_period_days: number | null;
  /** Left out, the server keeps the stored one (#2167). */
  billing_cycle?: SubscriptionBillingCycle | null;
  /** The undo of a delete only: the flag the deleted row held, set as given (#2167). */
  billing_cycle_by_reader?: boolean | null;
  status: SubscriptionStatus;
}

export interface TransactionSubscriptionProfile {
  transaction_id: string;
  key_kind: "iban" | "name" | null;
  key_value: string | null;
  is_subscription: boolean;
  is_recurring_override: boolean | null;
  profile_exists: boolean;
  start_date: string | null;
  contract_end_date: string | null;
  notice_period_days: number | null;
  billing_cycle: SubscriptionBillingCycle | null;
  /** A save of the reader's set or changed the cycle, an empty one included (#2151). */
  billing_cycle_by_reader?: boolean;
  status: SubscriptionStatus | null;
}

export interface TransactionSubscriptionProfileUpsert {
  /** Left out, the server keeps the stored one (#2167). */
  start_date?: string | null;
  contract_end_date: string | null;
  notice_period_days: number | null;
  /** Left out, the server keeps the stored one (#2167). */
  billing_cycle?: SubscriptionBillingCycle | null;
  /** The undo of a delete only: the flag the deleted row held, set as given (#2167). */
  billing_cycle_by_reader?: boolean | null;
  status: SubscriptionStatus;
}

/** One recurring credit — the income-side sibling of `RecurringExpense` (#405),
 *  `GET /dashboard/recurring-income`. Derived, read-only; the money fields are null together,
 *  with `unconvertible_currency` naming why, for a credit paid in a currency with no rate. */
export interface RecurringIncome {
  base_currency: string;
  key_kind: string;
  key_value: string;
  label: string;
  counterparty_iban: string | null;
  category_id: string | null;
  category_name: string | null;
  cadence: RecurringIncomeCadence;
  average_amount: number | null;
  last_amount: number | null;
  monthly_equivalent: number | null;
  annual_amount: number | null;
  occurrences: number;
  first_date: string;
  last_date: string;
  next_expected_date: string | null;
  is_active: boolean;
  confidence: number;
  unconvertible_currency?: string | null;
}

export interface RecurringExpense {
  base_currency: string;
  key_kind: string;
  key_value: string;
  label: string;
  counterparty_iban: string | null;
  category_id: string | null;
  category_name: string | null;
  /** "unknown" when no band fits the interval between its bookings, or it has none yet (#2164). */
  cadence: RecurringCadence | "unknown";
  /** Null when this charge is billed in a currency with no rate — the cadence and dates stay. */
  average_amount: number | null;
  last_amount: number | null;
  monthly_equivalent: number | null;
  annual_cost: number | null;
  occurrences: number;
  first_date: string;
  last_date: string;
  next_expected_date: string | null;
  is_active: boolean;
  amount_trend: number | null;
  /** What this item cost per month about a year ago; null when it has no payment that far back. */
  monthly_equivalent_year_ago: number | null;
  /** The currency behind a null amount above — the reason to print beside the dash. */
  unconvertible_currency?: string | null;
  confidence: number;
  website_url: string | null;
  tab_override: string | null;
  is_subscription: boolean;
  is_fixed_cost: boolean;
  subscription_start_date?: string | null;
  contract_end_date: string | null;
  notice_period_days: number | null;
  subscription_billing_cycle: SubscriptionBillingCycle | null;
  /** A save of the reader's set or changed the cycle, an empty one included (#2151). */
  subscription_billing_cycle_by_reader?: boolean;
  subscription_status: SubscriptionStatus | null;
  /** Paused or canceled by the reader, no charge booked since (#2825, TIME-3): nothing is set aside
   *  for it, it has no next charge and it is outside the month's charged and still-to-come total.
   *  Optional so a row built by hand (a test, a stub) without it is a running bill. */
  stopped_by_reader?: boolean;
  notice_warning_days: number | null;
}

type AlertKind =
  | "budget_overrun"
  | "budget_pace"
  /** A card whose settlement IBAN is unset: its spend counts twice until the reader says
   *  which account pays it (#410). Carries no amount — the overstatement is unstateable. */
  | "card_settlement_unknown"
  | "card_sign_unestablished"
  | "duplicate_charge"
  | "low_balance"
  | "sync_error"
  | "goal_risk"
  | "subscription_anomaly"
  | "subscription_notice"
  | "low_disk"
  | "upcoming_bill"
  | "backup_stale"
  | "backup_unverified"
  | "backup_offsite_missing"
  /** No recovery key yet (#2081): until one exists a copy opens only with the server's `.env`. */
  | "backup_recovery_key_missing"
  | "history_gap"
  /** Past months still open: `amount` = how many (#2186). */
  | "month_unclosed"
  /** Info, for fourteen days after the catch-up close closed past months: `amount` = how many. */
  | "months_closed"
  /** A statement imported twice: `amount` = rows a repair would hide, `limit` = suspect pairs.
   *  Read from a stored count, retires itself at zero (#847). */
  | "double_import"
  /** One leg of a transfer stands alone on an account (#603): `amount` = the largest, `count` =
   *  how many, `transaction_id` = that leg, `counterpart_id` = its unmarked other half if found. */
  | "transfer_leg_loose";
type AlertSeverity = "warning" | "critical" | "info";

export interface DashboardAlert {
  id: string;
  kind: AlertKind;
  severity: AlertSeverity;
  label: string;
  amount: number | null;
  limit: number | null;
  pct: number | null;
  message: string | null;
  category_id: string | null;
  account_id: string | null;
  deadline: string | null;
  fingerprint: string | null;
  count?: number | null;
  transaction_id?: string | null;
  counterpart_id?: string | null;
  /** The base the money kinds' `amount` and `limit` are in (#1850); the screens read /region. */
  base_currency?: string | null;
}

export interface CategoryTrendMultiItem {
  base_currency: string;
  category_id: string;
  category_name: string;
  color: string | null;
  /** Length 12, index 0 = January; null for a month in a currency with no rate (#1349). */
  months: (number | null)[];
  /** The first month of this year the LEDGER covers (1–12), or `null` when it covers the whole
   *  year. It separates two zeros that look alike: a month nothing was spent in, which is a fact
   *  about the reader, and a month before any transaction existed, which is a fact about the
   *  installation. A property of the ledger, so every row carries the same value. */
  observed_from_month?: number | null;
}

export type InsightSeverity = "info" | "warning" | "positive";
export type InsightType =
  | "avg_deviation"
  | "salary_delay"
  | "large_debit"
  | "positive_month"
  | "merchant_spike"
  | "price_creep"
  | "new_recurring"
  | "dormant_recurring"
  | "subscription_creep"
  | "duplicate_charge";

export interface DashboardInsight {
  base_currency: string;
  id: string;
  type: InsightType;
  text: string;
  severity: InsightSeverity;
  value: number | null;
  params?: Record<string, string | number> | null;
}

interface DailyActual {
  date: string; // YYYY-MM-DD
  income: number | null;
  expenses: number | null;
  net: number | null;
}

interface ForecastConfidenceFactor {
  key: string;
  score: number;
  weight: number;
}

interface UpcomingRecurring {
  label: string;
  /** Null when the charge is billed in a currency with no rate. The bill is still due. */
  amount: number | null;
  expected_date: string; // YYYY-MM-DD
  category_id: string | null;
  /** On a loan's installment: the payment before it read as an extra, which may have been this one
   *  (#2953). The installment stays set aside until the reader says which it was. */
  payment_in_doubt?: LoanPaymentInDoubt | null;
  /** On a payee's first bill: bills that may be one plan read twice (#2991), asked or answered. */
  duplicate?: RecurringDuplicate | null;
  /** True on a payee's row kept only for its answer (#3065): bills called one that one card's payment
   *  covers. Its amount is zero; it is shown in Safe to spend's list and counts nowhere as a bill. */
  covered_by_card?: boolean;
}

/** Bills told apart under one payee that may be one plan read twice (#2991). */
export interface RecurringDuplicate {
  key_kind: string;
  key_value: string;
  /** The bills the question is about; an answer holds for these only. */
  streams: string;
  /** "suspected": not answered, every bill set aside; "same": one bill; "separate": kept apart. */
  state: "suspected" | "same" | "separate";
}

export type RecurringDuplicateChoice = "same" | "separate";

/** The answer the server stored (#2991); null: asked again. */
export interface RecurringDuplicateChoiceRead {
  key_kind: string;
  key_value: string;
  streams: string;
  choice: RecurringDuplicateChoice | null;
}

/** A loan payment the data cannot tell from an extra repayment (#2953, #2962). */
export interface LoanPaymentInDoubt {
  transaction_id: string;
  booking_date: string; // YYYY-MM-DD
  /** In the base currency; null when its currency has no rate. */
  amount: number | null;
}

export type LoanPaymentMark = "instalment" | "extra";

/** The answer the server stored (#2953); null: Balance reads the payment again. */
export interface LoanPaymentMarkRead {
  mark: LoanPaymentMark | null;
}

/** What is open on one credit card, set aside by Safe to spend (#1824). Positive: owed. */
interface CardBalanceDue {
  account_id: string;
  name: string;
  currency: string;
  /** In the card's own currency. Null: a balance that is not a figure — withheld, not zero. */
  native_amount: number | null;
  /** In EUR. Null: withheld — not a figure, or no rate for the card's currency. */
  amount: number | null;
}

/** `GET /dashboard/first-whole-month` (#1744): the 1st of the first month the ledger saw from its
 *  first day, per scope. Null without a booking in that scope. Read with `isWholeMonth`. */
export interface FirstWholeMonth {
  /** On the cashflow filter: the dashboard's figures, Insights and the copilot. */
  cashflow: string | null; // YYYY-MM-DD
  /** On the envelope board's spend filters. */
  spend: string | null; // YYYY-MM-DD
  /** The first booking day on the cashflow filter, where a per-day figure on it begins (#1975). */
  cashflow_first_day: string | null; // YYYY-MM-DD
  /** The first day with money out on it, where the spending trends have a month (#2150). */
  cashflow_first_spend_day?: string | null; // YYYY-MM-DD
}

export interface SafeToSpend {
  base_currency?: string;
  as_of: string; // YYYY-MM-DD
  currency: string;
  buffer: number | null; // null: no rate for a held currency — withheld, not estimated
  upcoming_bills: number | null; // null: no rate for a held currency — withheld, not estimated
  /** What is open on the credit cards, in EUR (#1824); 0 without a card, null when withheld. */
  card_balances_due: number | null;
  safe_to_spend: number | null; // null: no rate for a held currency — withheld, not estimated
  remaining_days: number;
  per_day: number | null; // null: no rate for a held currency — withheld, not estimated
  monthly_burn: number | null; // null: no rate for a held currency — withheld, not estimated
  runway_months: number | null;
  bills: UpcomingRecurring[];
  /** The cards behind `card_balances_due`, by name. A card's own payment is not in `bills`. */
  cards: CardBalanceDue[];
  /** Per-currency steps (each payment-account currency folded to EUR) reconciling to buffer. */
  buffer_trace?: FigureTrace | null;
  /** Signed steps (buffer minus bills minus card balances, plus a rounding adjustment)
   *  reconciling to safe_to_spend. */
  safe_to_spend_trace?: FigureTrace | null;
  /** Ratio derivation (buffer ÷ monthly burn) recomputing to runway_months; null when burn is 0. */
  runway_trace?: DerivationTrace | null;
  /** Floored-ratio derivation (safe-to-spend ÷ remaining days) recomputing to per_day. */
  per_day_trace?: DerivationTrace | null;
  /** Trimmed-mean derivation of the per-month expense totals recomputing to monthly_burn. */
  monthly_burn_trace?: DerivationTrace | null;
}

export type ManualAssetKind =
  | "property"
  | "vehicle"
  | "valuable"
  | "cash"
  | "receivable"
  | "other_asset"
  | "mortgage"
  | "loan"
  | "credit"
  | "other_liability";

export interface ManualAsset {
  base_currency: string;
  id: string;
  name: string;
  kind: ManualAssetKind;
  current_value: number | null;
  value_base: number | null;
  currency: string;
  notes: string | null;
  is_active: boolean;
  is_liability: boolean;
  last_valued: string | null;
  /**
   * The date the newest dated valuation applies to — `null` when the item has none.
   *
   * NOT `last_valued`, which is stamped with today on every write whatever date the observation
   * carries. Only this one can say how OLD a value is, which is what the ageing block above the
   * list answers for the whole list at once (her panel 35d).
   */
  latest_as_of: string | null;
}

export interface ManualAssetCreate {
  name: string;
  kind: ManualAssetKind;
  current_value: number;
  currency?: string;
  notes?: string | null;
  is_active?: boolean;
}

export type ManualAssetUpdate = Partial<ManualAssetCreate>;

export interface ManualAssetValuation {
  id: string;
  asset_id: string;
  as_of: string;
  value: number | null;
  source: string;
}

export interface ManualAssetSummary {
  /** ISO 4217: the installation's base currency, the one the three totals are in (#1850). */
  base_currency: string;
  /** Null when a currency held here has no rate — never render it as 0. */
  total_assets: number | null;
  total_liabilities: number | null;
  net: number | null;
  asset_count: number;
  liability_count: number;
  /** Each side's total spread over its kinds (V8, #1919): the figures a group head prints. */
  kinds: { kind: string; count: number; value: number | null }[];
  /** The codes without a rate to name beside the dash. The totals are also null when a stored
   *  value cannot be read; this still names only the codes without a rate, so it is empty when
   *  none is missing (#2117). */
  unconvertible_currencies: string[];
}

export interface MonthForecast {
  base_currency: string;
  month: string;
  days_total: number;
  days_elapsed: number;
  actual_income: number | null;
  actual_expenses: number | null;
  actual_net: number | null;
  baseline_income: number | null;
  baseline_expenses: number | null;
  based_on_months: number;
  projected_income: number | null;
  projected_expenses: number | null;
  projected_net: number | null;
  current_net_worth: number | null;
  /** The date the forecast's STARTING stand is true on. Always shown: a projection whose
   *  starting point is unstated cannot be checked. */
  current_net_worth_as_of?: string | null;
  projected_net_worth: number | null;
  /** Current balance of the payment accounts, in EUR — the same buffer safe-to-spend uses. */
  current_balance?: number | null;
  /** That balance projected to month end. THE CARD'S ANSWER since the owner's ruling of
   *  2026-08-04; net worth has a card of its own. Null when the buffer could not be computed. */
  projected_balance?: number | null;
  remaining_days: number;
  remaining_fraction: number;
  expected_income_remaining: number | null;
  expected_expenses_remaining: number | null;
  expected_net_remaining: number | null;
  /** Null until two months have been observed — one month has no spread to judge by (#763). */
  confidence_score: number | null;
  confidence_level: "low" | "medium" | "high" | "unmeasured";
  confidence_factors: ForecastConfidenceFactor[];
  /** Weighted-sum derivation (Σ factor score × weight, clamped to [0,1]) recomputing to confidence_score. */
  confidence_trace?: DerivationTrace | null;
  /** Which transactions counted as income (#1587): the categories picked in Settings
   *  ("chosen"), the recurring-income ones found when none is picked ("detected"), or every
   *  inflow ("all_inflows"). A pick whose every category was deleted is no pick. */
  income_basis?: "chosen" | "detected" | "all_inflows";
  // T3 extensions
  daily_actuals: DailyActual[];
  upcoming_recurring: UpcomingRecurring[];
  salary_expected_date: string | null; // YYYY-MM-DD
}

export interface CurrencyExposure {
  /** The installation's base, which `balance_base` is in (#1850); a holding in it is no exposure. */
  base_currency: string;
  currency: string;
  balance: number | null;
  /** In the base currency; null when withheld. */
  balance_base: number | null;
  /** @deprecated The old name of `balance_base`, sent until v1.0.0 (#1850). */
  balance_eur?: number | null;
  rate: number;
  rate_is_fallback: boolean;
}

/** The backend's `/dashboard/internal-transfer-reconciliation` (#47): no screen reads it yet; its
 *  contract is named here so a reader can (#1850 renamed its two `_eur` fields). Public, so the
 *  dead-code check leaves the three types of that contract alone until a screen reads them.
 *  @public */
export interface ReconciliationOrphan {
  txn_id: string;
  account_id: string | null;
  amount: number;
  /** In the base currency. */
  amount_base: number;
  /** @deprecated The old name of `amount_base`, sent until v1.0.0 (#1850). */
  amount_eur?: number;
  currency: string;
  method: string;
  resolved_target_id: string | null;
  age_days: number;
}

/** @public */
export interface ReconciliationBreakdown {
  iban: number;
  name: number;
  text: number;
  manual_target: number;
  unresolved: number;
}

/** @public */
export interface InternalTransferReconciliation {
  base_currency: string;
  /** In the base currency. */
  residual_base: number;
  /** @deprecated The old name of `residual_base`, sent until v1.0.0 (#1850). */
  residual_eur?: number;
  orphan_count: number;
  orphans: ReconciliationOrphan[];
  paired_total: number;
  one_sided_total: number;
  breakdown: ReconciliationBreakdown;
  downgrade_candidates: number;
  unconvertible_count: number;
  unconvertible_currencies: string[];
}

interface AnnualMonth {
  month: number;
  /** Null when a currency in this month has no rate — never render it as 0. */
  income: number | null;
  expenses: number | null;
  net: number | null;
}

interface AnnualCategory {
  category_id: string | null;
  name: string;
  total: number | null;
}

export interface AnnualReport {
  base_currency: string;
  year: number;
  total_income: number | null;
  total_expenses: number | null;
  total_net: number | null;
  months: AnnualMonth[];
  categories: AnnualCategory[];
  prev_year_income: number | null;
  prev_year_expenses: number | null;
  prev_year_net: number | null;
  /** Non-empty exactly when a total above is null: the currency to name beside the dash. */
  unconvertible_currencies: string[];
}

export interface NetWorthHistoryPoint {
  base_currency: string;
  date: string;
  /** null when unmeasured — the line BREAKS over it rather than dropping to zero. */
  balance: number | null;
  /** Before the first stored snapshot: calculated from bookings and dated valuations (#1559). */
  computed?: boolean;
}

/**
 * A day on which net worth gained a leg it did not have before — not a movement.
 *
 * A leg joins the series on the first point that counts it (#1559): the first day its value is
 * known when that comes before the first stored snapshot, otherwise the first snapshot that holds
 * it. Any surface stating a change across such a day is stating two things at once.
 */
export interface NetWorthEntry {
  date: string;
  /** 'account' | 'investment' | 'crypto' | 'asset' | 'liability' — the word the reader is shown. */
  leg: string;
  count: number;
}

export interface CategoryTrendMonth {
  base_currency: string;
  month: number;
  total: number | null;
}

export interface SavingsGoal {
  base_currency: string;
  account_id: string;
  name: string;
  /** Null when the linked account's currency has no rate: not measured, never € 0 (#1349). */
  current_balance: number | null;
  goal: number;
  progress: number | null;
  target_date: string | null;
  months_remaining: number | null;
  required_monthly: number | null;
  recent_monthly_rate: number | null;
  projected_completion: string | null;
  on_track: boolean | null;
}

export type InvestmentKind = "stock" | "etf" | "fund" | "real_estate" | "pension" | "other";

export type PensionType = "ouderdomspensioen" | "lijfrente" | "orv" | "werkgeverspensioen";

export interface Investment {
  base_currency: string;
  id: string;
  name: string;
  kind: InvestmentKind;
  quantity: number | null;
  current_value: number | null;
  value_base: number | null;
  cost_basis: number | null;
  currency: string;
  is_active: boolean;
  last_valued: string | null;
  created_at: string;
  updated_at: string;
  ticker_symbol?: string | null;
  isin?: string | null;
  // K2: pensioen
  pension_provider?: string | null;
  pension_type?: PensionType | null;
  retirement_age?: number | null;
  expected_monthly_payout?: number | null;
  upo_year?: number | null;
}

interface InvestmentKindTotal {
  kind: string;
  holding_count: number;
  value: number | null;
  priced_value: number | null;
  cost: number | null;
}

/** `GET /investments/summary` (#1850): the investments card's totals. */
export interface InvestmentSummary {
  base_currency: string;
  holding_count: number;
  value: number | null;
  priced_value: number | null;
  cost: number | null;
  kinds: InvestmentKindTotal[];
  unconvertible_currencies: string[];
}

export interface InvestmentCreate {
  name: string;
  kind?: InvestmentKind;
  quantity?: number | null;
  current_value?: number;
  cost_basis?: number | null;
  currency?: string;
  is_active?: boolean;
  ticker_symbol?: string | null;
  isin?: string | null;
  pension_provider?: string | null;
  pension_type?: PensionType | null;
  retirement_age?: number | null;
  expected_monthly_payout?: number | null;
}

export interface InvestmentUpdate {
  name?: string;
  kind?: InvestmentKind;
  quantity?: number | null;
  current_value?: number;
  cost_basis?: number | null;
  currency?: string;
  is_active?: boolean;
  ticker_symbol?: string | null;
  isin?: string | null;
  pension_provider?: string | null;
  pension_type?: PensionType | null;
  retirement_age?: number | null;
  expected_monthly_payout?: number | null;
}

export interface InvestmentSnapshot {
  id: string;
  investment_id: string;
  snapshot_date: string;
  /** In the investment's own currency, not the base (#1850: `value_eur` before). */
  value: number | null;
  /** @deprecated The old name of `value`, sent until v1.0.0 (#1850). */
  value_eur?: number | null;
  source: "manual" | "upo_import";
}

export type CryptoBlockchain = "BTC" | "ETH";

/**
 * The codes whose rate comes from CoinGecko rather than the ECB feed — ONE list.
 *
 * It was two, and they disagreed. `currency-exposure-card` carried a set of six — BTC, ETH, XRP,
 * LTC, SOL, DOGE — under a comment naming `crypto_service` as its source, and that service
 * fetches exactly two. Four of the six could never have a rate in this app at all, so the set
 * claimed to mirror something and contradicted it.
 *
 * Derived from `CryptoBlockchain` so it cannot drift again: the wallets the app can sync ARE the
 * codes whose value it knows. Anything else arriving in a currency column is a currency it has
 * no rate for, which is a dash with a reason and not a category of its own.
 */
export const CRYPTO_CURRENCY_CODES: readonly CryptoBlockchain[] = ["BTC", "ETH"];

export interface CryptoWallet {
  base_currency?: string;
  id: string;
  label: string;
  blockchain: CryptoBlockchain;
  address: string;
  balance_native: number;
  /** In the base currency (#1850: `balance_eur` before). */
  balance_base: number | null;
  /** @deprecated The old name of `balance_base`, sent until v1.0.0 (#1850). */
  balance_eur?: number | null;
  last_synced_at: string | null;
  last_error: string | null;
  is_active: boolean;
}

export interface CryptoWalletCreate {
  label: string;
  blockchain: CryptoBlockchain;
  address: string;
}

export interface CryptoWalletUpdate {
  label?: string;
  is_active?: boolean;
}

/** One run of one long job, as `GET /tasks` reports it. */
export interface TaskRead {
  /** `import` is started at its own route, with its files (#1541), never by `startTask`. */
  kind: "recategorize" | "reset_learning" | "reset_all" | "import";
  status: "running" | "done" | "error";
  /** Which part of a multi-step job is running — a key this app translates, never a sentence. */
  phase: string | null;
  done: number;
  /** Null when the phase cannot be counted; a bar then has no honest denominator to draw. */
  total: number | null;
  started_at: string;
  finished_at: string | null;
  result: Record<string, number>;
  error: string | null;
  /** The file an import is on, by its uploaded name; null for every other kind. */
  file: string | null;
  /** The runs a finished import stamped, one per file that wrote rows — what its undo takes. */
  runs: string[];
}

export interface TaskListRead {
  tasks: TaskRead[];
}

/** A long job, by the name the activity row gives it (#1454). */
type ActivityTaskKind =
  "sync" | "import" | "recategorize" | "reset_learning" | "reset_all" | "retrain";

/** A long job that runs now, as `GET /activity/recent` reports it — an import too, since it is a
 *  task on the server (#1541). */
export interface ActivityRunning {
  kind: ActivityTaskKind;
  /** Which part is running — a key this app translates; null before the first. */
  phase: string | null;
  /** Null when this part cannot be counted: a groove then has no honest denominator. */
  done: number | null;
  total: number | null;
  /** The file an import is on; null (or absent) for every other job. */
  file?: string | null;
}

/** A long job that finished or failed in the last 24 hours. */
export interface ActivityOutcome {
  /** Stable while it is listed, so a new outcome can be told from one already shown. */
  id: string;
  kind: ActivityTaskKind;
  finished_at: string;
  failed: boolean;
  /** Counts, a file name, an error's sentence — never an amount. */
  detail: Record<string, string | number | boolean | null>;
}

/** What the activity row shows: what runs now, and what ran in the last day, newest first. */
export interface ActivityRecent {
  running: ActivityRunning[];
  finished: ActivityOutcome[];
}

/** The "High value" quick filter's size (#2825, TXN-4): 100 or more in the row's own currency, in
 *  or out. One number for the desktop list and the phone's, which read the same `txn_big` key. */
export const HIGH_VALUE_SIZE = 100;

export interface TransactionFilter {
  from_date?: string;
  to_date?: string;
  account_id?: string;
  account_ids?: string[];
  account_iban?: string;
  category_id?: string;
  category_ids?: string[];
  direction?: "debit" | "credit";
  exclude_internal?: boolean;
  exclude_excluded_categories?: boolean;
  /** Only the rows the dashboard's income and expense figures count (#1338). */
  kpi_scope?: boolean;
  /** Only the rows the budget board's Spent counts (#2825, DRL-1). */
  budget_scope?: boolean;
  only_subscriptions?: boolean;
  only_fixed_costs?: boolean;
  import_source?: "psd2" | "statement_import" | "legacy_sync" | "manual";
  /** Return ONLY soft-merged duplicate rows (hidden from normal listings) — the recovery surface. */
  merged_only?: boolean;
  /** Only the rows these statement imports wrote (#1546); sent comma-separated. */
  import_run_ids?: string[];
  search?: string;
  /** One counterparty's rows by its stored name, as its page counts them (#2825, DRL-3). */
  counterparty?: string;
  min_amount?: number;
  /** The size, the amount without its sign, at least this (#2825, TXN-4). */
  min_size?: number;
  max_amount?: number;
  /** The kind of row (#1077, F44): income and spending leave transfers between own accounts out. */
  kind?: "income" | "spending" | "transfers";
  /** Only rows carrying at least one of these tags (#1077, F43); sent comma-separated. */
  tags?: string[];
  /** `amount_first` is the command palette's order (#1557): a figure's amount hits first. */
  sort_by?: "booking_date" | "amount" | "best_match" | "description" | "category" | "amount_first";
  sort_dir?: "asc" | "desc";
  /** With `sort_by: "category"`: every category id in the order its shown name sorts (#1077, F45). */
  category_order?: string[];
  page?: number;
  page_size?: number;
}

// ── Auth ─────────────────────────────────────────────────────────────────────

export interface AuthStatus {
  setup_complete: boolean;
  authenticated: boolean;
  username: string | null;
  totp_enabled: boolean;
  demo_instance: boolean;
  /** Where a hosted tenant's reader asks for a reset link; null on a self-hosted install. */
  forgot_password_url?: string | null;
  /** A hosted installation (#2903): the screens before a session name no server steps. */
  hosted?: boolean;
  /** No account yet and setup opens only to the welcome link's token (a hosted tenant; #2623). */
  setup_token_required?: boolean;
}

/** A reset link minted on the host: `password` asks the second factor, `full` resets 2FA. */
export interface PasswordResetCheckResponse {
  scope: "password" | "full";
  needs_second_factor: boolean;
}

export interface PasswordResetRequest {
  token: string;
  new_password: string;
  totp_code?: string | null;
  recovery_code?: string | null;
}

export interface SetupBeginResponse {
  provisioning_uri: string;
  secret: string;
}

/** Unused and issued recovery codes in the current set (#1068). */
export interface RecoveryCodesStatus {
  remaining: number;
  total: number;
}

export interface RecoveryCodesResponse {
  recovery_codes: string[];
}

/** Setup's last answer: the codes, and the backups' recovery key when setup made one (#2081). Both
 *  are shown once; the key is null when the installation had one already (a setup after a 2FA reset). */
export interface SetupConfirmResponse extends RecoveryCodesResponse {
  recovery_key: string | null;
}

/** Whether the backups have a recovery key, and since when (#2081) — never the key itself. */
export interface RecoveryKeyStatus {
  exists: boolean;
  since: string | null;
}

/** A new recovery key, shown this once, and how many copies on the server were sealed to it. */
export interface RecoveryKeyMade {
  recovery_key: string;
  since: string;
  copies: number;
}

/** A new authenticator from the app (#1235): the QR, its text, and the token the confirm hands back. */
export interface TotpReenrollBeginResponse {
  provisioning_uri: string;
  secret: string;
  /** The pending secret, encrypted and signed by the server; ten minutes; nothing is stored until the confirm. */
  token: string;
}

export interface LoginChallengeResponse {
  challenge: string;
}

export interface MeResponse {
  username: string;
  totp_enabled: boolean;
  csrf_token: string;
}

export interface WebAuthnCeremonyOptionsResponse {
  challenge_id: string;
  options: Record<string, unknown>;
}

export interface WebAuthnVerifyResponse {
  verified: boolean;
  credential_id: string;
}

/** One signed-in device, as Settings → Devices and sessions lists it (#1087). */
export interface AuthSessionRead {
  id: number;
  /** "Safari on iPhone", "Chrome on Windows" — or null when the user agent says nothing readable. */
  device: string | null;
  user_agent: string | null;
  ip_address: string | null;
  created_at: string;
  last_seen_at: string;
  /** The session making this request — the row that reads "this device". */
  current: boolean;
}

/** One registered passkey, as Settings → App lock lists it (#1084). No name: the owner's decision
 *  of 20 September 2026 — the list carries what the model already holds. */
export interface WebAuthnCredentialRead {
  id: number;
  /** The same value `app-lock.ts` stores in the browser that registered it — "this device". */
  credential_id: string;
  device_type: "single_device" | "multi_device" | null;
  backed_up: boolean;
  transports: string[];
  created_at: string;
  last_used_at: string | null;
}

export type ApiKeyScope = "read" | "write" | "sync" | "admin";

export interface ApiKeyRead {
  id: number;
  name: string;
  key_prefix: string;
  scopes: ApiKeyScope[];
  is_active: boolean;
  last_used_at: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApiKeyCreated extends ApiKeyRead {
  plaintext_key: string;
}

export interface ApiKeyCreate {
  name: string;
  scopes: ApiKeyScope[];
  expires_at?: string | null;
  /** The step-up a new key asks for once setup is complete, as a new passkey does (#1584). */
  current_password?: string;
  totp_code?: string;
}

/** One line exactly as the opt-in category proposals would send it. */
interface ProposalExample {
  counterparty: string;
  description: string;
}

/** What the opt-in category proposals would send (#1310) — exactly, before they are switched on. */
/** Why the last proposals run failed (#1383): a reason code, never the error's text; `unreadable`
 *  when the answers kept beside the database cannot be read, so none is used (#1581). */
export type ProposalsFailure =
  "key_refused" | "unreachable" | "credit_exhausted" | "no_answer" | "unreadable";

export interface ProposalsPreview {
  counterparties: number;
  examples: ProposalExample[];
  key_configured: boolean;
  enabled: boolean;
  failure?: ProposalsFailure | null;
}

/** One question on the question screen (#1310): about a counterparty or a trip, never one row. */
export interface QuestionRead {
  id: string;
  /** `card_payment`: a card repayment the matcher could not be sure of (#1843), asked yes or no. */
  kind: "category" | "pattern" | "trip" | "card_payment";
  party: string;
  rows: number;
  row_ids: string[];
  amount_total: number | null;
  amount_min: number | null;
  amount_max: number | null;
  currency: string | null;
  certain: boolean;
  candidates: string[];
  reason: {
    source: "model" | "engine";
    text?: string | null;
    kind?: string | null;
    category_id?: string | null;
  };
  pattern: { months: boolean[]; since: string; count: number; amount: number } | null;
  trip: { country: string; start: string; end: string } | null;
  /** In or out, the rows together (her brief of 25 September 2026); null where that is unknown. */
  direction?: "in" | "out" | null;
  /** The question's latest payments, newest first, three at most. */
  recent?: QuestionPayment[];
  /** A card repayment's two rows (#1843): the payment first, the card's row of it second. */
  legs?: QuestionLeg[];
  /** A pair question: true when the money landed on a card, false between two other own accounts (#1873). */
  on_card?: boolean;
}

/** One payment on a question card: the bank's text and the signed amount. */
interface QuestionPayment {
  id: string;
  booking_date: string;
  description: string;
  amount: number;
  currency: string;
}

/** One row of a card-repayment question, with the account it is on. */
interface QuestionLeg extends QuestionPayment {
  account_id: string;
  account_name: string;
}

export interface QuestionsOverview {
  share: number;
  total_rows: number;
  round: {
    size: number;
    answered: number;
    start_share: number;
    goal_share: number;
    finished: boolean;
    ids: string[];
  } | null;
  questions: QuestionRead[];
  remaining_with_impact: number;
  /** Open questions whose answer files one row, ranked after the rest and largest amount first. */
  remaining_single: number;
}

export interface QuestionsStrip {
  state: "begin" | "resume" | "done" | "none";
  share: number;
  goal: number;
  questions: number;
  open_with_impact: number;
}

// ── The tester's label screen (#1563) ──────────────────────────────────────────────

/** One sampled transaction as the tester chooses for it. It has no field for what Balance chose:
 *  the screen cannot show what it never receives. */
export interface TesterRow {
  id: string;
  /** The booking date, ISO. */
  date: string;
  merchant: string;
  description: string;
  amount: number | null;
  currency: string;
  direction: "in" | "out";
  /** A category id, `dont_know`, or null while none is made. */
  choice: string | null;
}

/** The tester's fifty, in their drawn order, and how many carry a choice. */
export interface TesterSample {
  rows: TesterRow[];
  answered: number;
}

// ── Insights (the page; her brief of 25 September 2026) ──────────────────────────

/** What the month is compared with: the month before, the same month a year earlier, or the
 *  reader's normal (the mean of up to twelve months before it). */
export type InsightsCompareMode = "prev" | "yoy" | "norm";

/** One comparison of the month's three figures. `same_*` is the server's "under € 15 apart". */
export interface InsightsCompare {
  /** "YYYY-MM"; null for the normal, which is no single month. */
  base_month: string | null;
  spent: number;
  income: number;
  over: number;
  d_spent: number;
  d_income: number;
  d_over: number;
  same_spent: boolean;
  same_income: boolean;
  same_over: boolean;
  tone: "frugal" | "expensive" | "ordinary" | "shortfall";
}

/** One expense category over every month of the page: its own spending, FX-folded, split-aware. */
export interface InsightsCategory {
  id: string;
  name: string;
  /** Its family: the parent's id, or its own id when it is a root — never null. */
  family_id: string;
  family_name: string;
  /** Aligned with `InsightsMonth.months`; null for a month a missing rate left unmeasured (#1748). */
  values: (number | null)[];
  /** Each month's own normal, aligned with `months`; null before three months of history. */
  normals: (number | null)[];
  /** The value in the shown month; null when a currency in it has no rate. */
  value: number | null;
  normal: number | null;
  /** The middle half of the months behind the normal (the 4th to the 9th of twelve, sorted). */
  band: [number, number] | null;
  /** (value − reference) / reference × 100; null when the reference is zero. */
  delta_pct: Record<InsightsCompareMode, number | null>;
  /** The same month a year earlier: to `through_day` in the running month, whole otherwise
   *  (#1568); null before the ledger, or in the running month when the ledger did not see it
   *  from its 1st. */
  year_earlier?: number | null;
  /** A month of `values` holds an amount with no EUR rate, so it is null there (#1581). */
  unmeasured?: boolean;
  /** The first month with spending (YYYY-MM): the grid leaves the months before it empty. */
  since?: string | null;
  /** Each month against its own normal, percent, aligned with `months` (#1667). */
  normal_pcts?: (number | null)[];
  /** The thin lines of Over the years (#1666): every year before the three the chart marks in
   *  which it spent something, oldest first, in the prices of the shown year. */
  earlier?: InsightsEarlierYear[];
}

/** One thin line: January to December of an earlier year, EUR in the shown year's prices; null
 *  for a month outside the ledger or one a missing rate made unanswerable. */
interface InsightsEarlierYear {
  year: number;
  values: (number | null)[];
}

/** Eight or more payments abroad within 21 days, read from the bank's own country descriptor. */
export interface InsightsTrip {
  country3: string;
  country2: string | null;
  start: string;
  end: string;
  days: number;
  payments: number;
  category_ids: string[];
}

/** One of the three findings, numbered 01 to 03 (brief §5). `spark` is the twelve months ending at
 *  the shown month; for the share of income kept it is income minus spending. */
export type InsightsFinding =
  | {
      number: 1 | 2 | 3;
      kind: "category_above_normal" | "category_below_normal";
      /** The normal for a whole month, which the note says; `normal` is to today's day in the
       *  running month (#1568). */
      normal_month?: number | null;
      category_id: string;
      value: number;
      normal: number;
      difference: number;
      /** difference / normal × 100; null when the normal is zero. */
      pct: number | null;
      /** A month a missing rate withheld is null: the line breaks there (#1581). */
      spark: (number | null)[];
      trip: InsightsTrip | null;
    }
  | {
      number: 1 | 2 | 3;
      kind: "category_streak";
      category_id: string;
      months: number;
      mean: number;
      normal_before: number;
      /** A month a missing rate withheld is null: the line breaks there (#1581). */
      spark: (number | null)[];
    }
  | {
      number: 1 | 2 | 3;
      kind: "savings_rate";
      category_id: null;
      pct: number;
      normal_pct: number | null;
      /** A month a missing rate withheld is null: the line breaks there (#1581). */
      spark: (number | null)[];
    };

/** Each category's share of spending from January through the shown month, last year and this. */
interface InsightsSlope {
  year: number;
  previous_year: number;
  through_month: number;
  shares: { category_id: string; previous: number; current: number }[];
}

interface InsightsCashflowPoint {
  month: string;
  /** Null when a currency in the month has no rate: withheld, never € 0 (#1581). */
  income: number | null;
  spent: number | null;
  /** Income minus spent; negative is a shortfall. Null when either side is withheld. */
  over: number | null;
  /** Recognised by the words on an income row, never by the calendar. */
  income_extra: "holiday_pay" | "year_end" | null;
}

interface InsightsNetWorthPoint {
  month: string;
  value: number;
  /** The month's point precedes the first stored snapshot and was calculated (#1559). */
  computed?: boolean;
}

/** How many of the twelve months kept something, and which kept the most (brief §8). */
interface InsightsCashflowSummary {
  kept_months: number;
  widest_month: string | null;
  /** Months that spent more than came in: the ochre area (#1581). */
  short_months?: number;
  /** Months with an amount no rate converts: neither kept nor short (#1581). */
  withheld_months?: number;
}

/** Net worth's change over the twelve months up to the shown month (brief §9); `full` is false
 *  when the series is younger and `since` is its first month. */
interface InsightsNetWorthChange {
  value: number;
  since: string;
  full: boolean;
}

/** `GET /insights/month`: one calendar month of the page. Every sum, mean and share in it is the
 *  server's; the page formats and positions them. */
export interface InsightsMonth {
  base_currency: string;
  month: string;
  /** Every calendar month from the ledger's first cashflow month to the running one; empty
   *  without a ledger (#1538). */
  months: string[];
  /** The first month with three observed months before it: the stepper's floor (§14). */
  first_steppable: string;
  history: "none" | "short" | "full";
  /** While the running month is shown, today's day: it and every base count from the 1st to it
   *  (#1568). Null for a past month, which is whole. */
  through_day?: number | null;
  has_previous_year: boolean;
  /** Null without a ledger (#1538): no sum over nothing. A figure a missing rate withheld is null
   *  on its own, and `over` with it (#1581). */
  figures: { spent: number | null; income: number | null; over: number | null } | null;
  compare: Record<InsightsCompareMode, InsightsCompare | null>;
  categories: InsightsCategory[];
  /** The prices the thin lines are in: the shown year's, `available` when the index reaches every
   *  year they draw (#1666). */
  earlier_prices?: {
    year: number;
    available: boolean;
  } | null;
  /** The six largest of the running month, for a reader with no row of their own. */
  default_row: string[];
  /** Every category id, the largest of the last calendar year first: the grid's rows. */
  grid_order?: string[];
  findings: InsightsFinding[];
  trip: InsightsTrip | null;
  /** Every trip begun in one of the three years the chart marks, named at its own month (§3.3). */
  chart_trips?: InsightsTrip[];
  slope: InsightsSlope | null;
  cashflow: InsightsCashflowPoint[];
  cashflow_summary: InsightsCashflowSummary;
  net_worth: InsightsNetWorthPoint[];
  net_worth_high: InsightsNetWorthPoint | null;
  net_worth_change: InsightsNetWorthChange | null;
}

/** "How it shifts" (#1664): each category's share of spending in two chosen years; `running` when
 *  the later one is the year we are in, counted to today. */
export interface InsightsYearsSlope {
  year: number;
  previous_year: number;
  /** The earlier year's first month when it is the ledger's half first year: "2023 (vanaf juni)". */
  previous_from: number | null;
  through_month: number;
  running: boolean;
  shares: InsightsYearsSlopeShare[];
}

/** One category's share of a year's spending, in both years. */
interface InsightsYearsSlopeShare {
  category_id: string;
  previous: number;
  current: number;
}

/** The table "Where your money goes" (#1663): per year, per month of one year, or as a share of
 *  income. */
export type InsightsYearsLens = "year" | "income" | "month";

/** One cell of the table. `shown` is the figure as spent (a percentage in the income lens), `real`
 *  the same in prices of now; `step` is the colour, worked out on the server, null when the cell
 *  is not compared. */
export interface InsightsYearsCell {
  exists: boolean;
  empty: boolean;
  shown: number | null;
  real: number | null;
  deviation: number | null;
  step: -2 | -1 | 0 | 1 | 2 | null;
  running: boolean;
  /** The ledger's half first year, or a month of it: muted and never coloured, as `running`. */
  partial: boolean;
}

export interface InsightsYearsRow {
  /** A category id, or `rest` for Other. */
  id: string;
  name: string | null;
  family_id: string | null;
  family_name: string | null;
  cells: InsightsYearsCell[];
  /** Every full year, oldest first, in prices of now (a share in the income lens). */
  spark: { year: number; value: number }[];
}

interface InsightsYearsFootCell {
  shown: number | null;
  real: number | null;
}

/** Where the arrows lead: the window's last year (or the year) one step back, and forward. */
interface InsightsYearsNav {
  prev: number | null;
  next: number | null;
}

export interface InsightsYears {
  base_currency: string;
  lens: InsightsYearsLens;
  years: number[];
  full_years: number[];
  running_year: number;
  through_month: number;
  /** The ledger's half first year and the month it began in (her answer of 28 September, §1a). */
  partial_year: number | null;
  partial_from: number | null;
  /** The years in view, or the months 1 to 12 in the month lens. */
  columns: number[];
  window: number[];
  shown_year: number | null;
  nav: InsightsYearsNav;
  colour: boolean;
  /** `through`: the index's last month ("YYYY-MM") when today is past it, the months after it
   *  counting at its value (#1984); null when it reaches this month. */
  prices: {
    year: number;
    available: boolean;
    through?: string | null;
  };
  rows: InsightsYearsRow[];
  all_rows: InsightsYearsRow[];
  foot: Partial<Record<"spent" | "income" | "over" | "savings_rate", InsightsYearsFootCell[]>>;
}

/** A booking that could be the money a debt brought in (#604). */
export interface IncomingCandidate {
  transaction_id: string;
  booking_date: string;
  /** As the bank wrote it: the reader checks it against a statement. */
  counterparty_name: string | null;
  amount: number;
  currency: string;
  account_name: string;
  excluded_from_reports: boolean;
}

/** A cloud tenant's request to erase their account (#2208); null when there is none. */
export interface EraseRequest {
  requested_at: string | null;
}
