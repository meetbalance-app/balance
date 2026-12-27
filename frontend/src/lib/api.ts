import type {
  EraseRequest,
  AccountBalanceAdjustment,
  AccountBalanceTrendPoint,
  AccountFlows,
  AccountMovement,
  AccountRead,
  AccountReconcile,
  AccountsSummary,
  AccountUpdate,
  ActivityFilter,
  ActivityPage,
  ActivityRecent,
  AnnualReport,
  ApiKeyCreate,
  ApiKeyCreated,
  ApiKeyRead,
  AspspList,
  AssistantActResult,
  AssistantAnswer,
  AssistantChatResponse,
  AssistantConversationDetail,
  AssistantConversationSummary,
  AssistantDigest,
  AssistantMemoryItem,
  AssistantModelsResponse,
  AssistantStatus,
  AssistantSuggestion,
  AssistantTestResult,
  AttachmentLinkRequest,
  AuthSessionRead,
  AuthStatus,
  PasswordResetCheckResponse,
  PasswordResetRequest,
  BalanceCorrectionFilter,
  BankImportPreviewResult,
  BankSessionsList,
  BudgetEnvelopeBoard,
  CashflowPoint,
  CategorizationMetricsResponse,
  CategoryBreakdownResponse,
  CategoryCreate,
  CategoryRead,
  ProposalsPreview,
  QuestionsOverview,
  QuestionsStrip,
  TesterSample,
  CategoryTrendMonth,
  CategoryTrendMultiItem,
  ChatMessage,
  CityCoordinatesRead,
  ConnectStart,
  CounterpartyOverview,
  CryptoWallet,
  CryptoWalletCreate,
  CryptoWalletUpdate,
  CurrencyExposure,
  DailySpendResponse,
  DashboardAlert,
  DashboardInsight,
  DashboardPeriodFilter,
  DashboardSummary,
  DateOrder,
  DecisionExplainResponse,
  DoubleImportRepairResult,
  DoubleImportStatus,
  DoubleImportUndoResult,
  DuplicateSuspects,
  EnvelopeMovement,
  EnvelopeMoveResult,
  EnvelopeTargetType,
  EnvelopeTrendMonth,
  FinancialHealthResponse,
  FirstWholeMonth,
  ImportRunRead,
  ImportUndoResult,
  IncomeSource,
  IncomingCandidate,
  InsightsMonth,
  InsightsYears,
  InsightsYearsLens,
  InsightsYearsSlope,
  IntegrationCatalog,
  Investment,
  InvestmentCreate,
  InvestmentSnapshot,
  InvestmentSummary,
  InvestmentUpdate,
  LoanPaymentMark,
  LoanPaymentMarkRead,
  LoginChallengeResponse,
  ManualAccountCreate,
  ManualAsset,
  ManualAssetCreate,
  ManualAssetSummary,
  ManualAssetUpdate,
  ManualAssetValuation,
  MeResponse,
  MilestoneCreate,
  MonthForecast,
  NetWorthEntry,
  NetWorthHistoryPoint,
  NetWorthMilestone,
  NotificationChannelCreate,
  NotificationChannelRead,
  NotificationChannelUpdate,
  NotificationPresetRead,
  OcrRuntimeHealth,
  PaginatedBalanceCorrections,
  PaginatedTransactions,
  PlanSuggestions,
  ProposedAction,
  PushSubscriptionRead,
  RecoveryCodesResponse,
  RecoveryKeyMade,
  RecoveryKeyStatus,
  RecoveryCodesStatus,
  RecurringDuplicate,
  RecurringDuplicateChoice,
  RecurringDuplicateChoiceRead,
  RecurringExpense,
  RecurringIncome,
  ReportArchiveDownloadResult,
  ReportArchiveListResponse,
  ReportDrilldownRequest,
  ReportDrilldownResponse,
  ReportPdfExportRequest,
  ReportPreviewRequest,
  ReportRenderResponse,
  ReportShareRequest,
  ReportShareResponse,
  ReportSubscriptionCreatePayload,
  ReportSubscriptionDispatchRecord,
  ReportSubscriptionRecord,
  ReportSubscriptionUpdatePayload,
  ReportTemplateCreatePayload,
  ReportTemplateRecord,
  ReportTemplateUpdatePayload,
  ReportTemplateVersionRecord,
  ReportXlsxExportRequest,
  RuleCreate,
  RuleDeleteResult,
  RuleRead,
  RuleTestRequest,
  RuleTestResult,
  RuleUpdate,
  RuleWriteResult,
  SafeToSpend,
  SalaryDetection,
  SalaryPeriod,
  SavingsGoal,
  SettlementCandidate,
  SetupBeginResponse,
  SetupConfirmResponse,
  SourceKeyPlan,
  SourceKeysWritten,
  SubscriptionProfile,
  SubscriptionProfileUpsert,
  SimpleFinStatus,
  SyncStatus,
  SystemConfig,
  SystemConfigUpdate,
  SystemConnection,
  SystemHealth,
  SystemVersion,
  TaskListRead,
  TaskRead,
  TotpReenrollBeginResponse,
  TransactionAttachment,
  TransactionFilter,
  TransactionRead,
  TransactionSplit,
  TransactionSubscriptionProfile,
  TransactionSubscriptionProfileUpsert,
  TransactionSummary,
  TransactionTagCount,
  TransferCandidate,
  UnclosedMonth,
  UpdateCheckResponse,
  UpdateStatusResponse,
  WaitlistLaunchResult,
  WaitlistLaunchWords,
  WaitlistLookupResult,
  WaitlistOverview,
  WaitlistUnsubscribes,
  WebAuthnCeremonyOptionsResponse,
  WebAuthnCredentialRead,
  WebAuthnVerifyResponse,
  InstallationRegion,
  RegionOptions,
  RegionWrite,
} from "./types";
import { setupTokenHeaders } from "./auth/setup-token";
import { abortFirstScreen, firstScreenPart, firstScreenRead } from "./first-screen";
import { markLastLiveReadAt } from "./offline-data";
import { READ_DEADLINE_MS, ReadDeadlineError, SLOW_READ_DEADLINE_MS } from "./read-deadline";
import { rememberApiRequestContext } from "./telemetry";

const BASE = "/api/v1";

// CSRF: the double-submit token comes from /auth/login(/totp) or /auth/me and is
// sent as `X-CSRF-Token` on every state-changing request.
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

// 401 handler: set by the AuthProvider so an expired session sends the UI back to
// the login screen without a hard reload.
let onUnauthorized: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

// 423 handler (#2270): the server holds the app lock, and a session it holds locked answers 423
// with `X-App-Locked` on every route but the lock screen's own. Set by the app lock gate, which
// draws the lock over the app; an account lockout's 423 carries no such header.
let onAppLocked: (() => void) | null = null;

export function setAppLockedHandler(handler: (() => void) | null): void {
  onAppLocked = handler;
}

function noticeAppLocked(res: Response): void {
  if (res.status === 423 && res.headers.get("x-app-locked") === "1" && onAppLocked) {
    onAppLocked();
  }
}

function handleStatus(res: Response): void {
  if (res.status === 401 && onUnauthorized) {
    onUnauthorized();
  }
  noticeAppLocked(res);
}

/** A write whose answer is not 2xx is a failure (#1383): the Shops screen's alias change and delete
 *  resolved on a 4xx or 5xx, so the screen said it had saved what the server had refused. */
function refuseUnlessOk(res: Response): void {
  handleStatus(res);
  if (!res.ok) throw new ApiError(res.status, `Request failed with status ${res.status}`);
}

function captureRequestContext(res: Response, method: string, path: string): string | null {
  const requestId = res.headers.get("x-request-id");
  rememberApiRequestContext({
    method,
    path,
    status: res.status,
    requestId,
    at: new Date().toISOString(),
  });
  return requestId;
}

function mutationHeaders(hasBody: boolean): Record<string, string> {
  const headers: Record<string, string> = {};
  if (hasBody) headers["Content-Type"] = "application/json";
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  return headers;
}

function fileNameFromContentDisposition(headerValue: string | null, fallback: string): string {
  if (!headerValue) return fallback;
  const quoted = headerValue.match(/filename="([^"]+)"/i)?.[1];
  if (quoted) return quoted;
  const unquoted = headerValue.match(/filename=([^;]+)/i)?.[1]?.trim();
  return unquoted || fallback;
}

// Item 5.9 — `get()` builds absolute URLs; in an SSR/prerender context `window`
// does not exist. Fall back to a dummy origin so URL parsing doesn't crash. The
// fetch layer is client-only; this guard only prevents a hard throw.
function resolveOrigin(): string {
  return typeof window !== "undefined" ? window.location.origin : "http://localhost";
}

/**
 * THE SIGNAL EVERY READ CARRIES, so a sign-out can abort the reads still on their way (#1379).
 *
 * `queryClient.cancelQueries()` only abandons a fetch whose query function passes the query's own
 * signal on, and none here does: the request went on, and an answer that landed after the
 * sign-out's purge went into the service worker's cache again. One controller for every `get()`,
 * replaced each time it is aborted, so a read sent afterwards is not born aborted.
 */
let readAbort = new AbortController();

/** Abort every read in flight (#1379). Both sign-outs call it before they sign out. */
export function abortPendingReads(): void {
  abortFirstScreen();
  readAbort.abort();
  readAbort = new AbortController();
}

/** A read's own deadline (#1786), for the reads that are slow by nature: milliseconds, or `null`
 *  for none where the backend bounds the wait itself (the bank, the AI provider). */
type ReadOptions = { deadlineMs?: number | null };

/** A read's query, one way for every read: a key left `undefined` or `null` is not sent. The CSV
 *  export fills its URL with it too, so the file is asked for exactly what the list was (#2753),
 *  where a loop of its own could drift from this one (it sent a `null` as the text "null"). */
function setQuery(url: URL, params: Record<string, unknown>): void {
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null) {
      url.searchParams.set(k, String(v));
    }
  });
}

/** The CSV export's address for a list filter: the list's own query, sent the way `get` sends it
 *  (#2753).
 * @internal Test seam (#1560): api-transactions-export-url.test.ts reads the address without a navigation.
 */
export function transactionsExportUrl(filter: TransactionFilter = {}): string {
  /* AN ABSOLUTE URL, because a bare path assigned to `location.href` is resolved against the
     document's base rather than its origin — the same class of defect as the `/login` this
     rule caught in `app-lock-gate.tsx`, where the destination did not exist at all. Here the
     destination is right; making it explicit costs nothing and stops the pattern reading as
     sanctioned. */
  const url = new URL(`${BASE}/transactions/export`, resolveOrigin());
  setQuery(url, filter as Record<string, unknown>);
  return url.toString();
}

async function get<T>(
  path: string,
  params?: Record<string, unknown>,
  { deadlineMs = READ_DEADLINE_MS }: ReadOptions = {},
): Promise<T> {
  const url = new URL(path, resolveOrigin());
  if (params) setQuery(url, params);
  // One controller per read, ended by its deadline or by a sign-out, so the request is dropped
  // and not only the wait for it.
  const read = new AbortController();
  const signOut = readAbort.signal;
  const endRead = () => read.abort();
  signOut.addEventListener("abort", endRead, { once: true });
  let expiredAfter: number | null = null;
  const timer =
    deadlineMs === null
      ? undefined
      : setTimeout(() => {
          expiredAfter = deadlineMs;
          read.abort();
        }, deadlineMs);
  // The cards below the fold wait for the first load's figures, however they travel (#2696).
  const figureEnded = firstScreenRead(url);
  try {
    // The first load of `/` answers its first-screen reads in one request (#2696); a read the
    // bundle could not answer goes out on its own below.
    const bundled = firstScreenPart(url, read.signal);
    const part = bundled && (await bundled);
    if (part) {
      markLastLiveReadAt();
      return part.body as T;
    }
    const res = await fetch(url.toString(), { credentials: "include", signal: read.signal });
    const requestId = captureRequestContext(res, "GET", path);
    if (!res.ok) {
      handleStatus(res);
      throw await apiError(res, "GET", path, requestId);
    }

    // Service worker marks cached offline fallback responses with this header.
    // Only live network reads should advance the "freshness" timestamp.
    const offlineCacheHit = res.headers.get("x-balance-offline-cache") === "hit";
    if (!offlineCacheHit) {
      markLastLiveReadAt();
    }

    return (await res.json()) as T;
  } catch (error) {
    if (expiredAfter !== null && !(error instanceof ApiError)) {
      throw new ReadDeadlineError(path, expiredAfter);
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signOut.removeEventListener("abort", endRead);
    figureEnded?.();
  }
}

/** A POST that only reads names a read's deadline (#1792): the report builder's preview computes
 *  figures and stores nothing, and it said nothing for as long as the preview went unanswered. A
 *  write names none. */
async function post<T>(
  path: string,
  body?: unknown,
  { deadlineMs = null }: ReadOptions = {},
): Promise<T> {
  const read = new AbortController();
  let expiredAfter: number | null = null;
  const timer =
    deadlineMs === null
      ? undefined
      : setTimeout(() => {
          expiredAfter = deadlineMs;
          read.abort();
        }, deadlineMs);
  try {
    const res = await fetch(`${BASE}${path}`, {
      method: "POST",
      credentials: "include",
      headers: mutationHeaders(body !== undefined),
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: timer === undefined ? undefined : read.signal,
    });
    const requestId = captureRequestContext(res, "POST", `${BASE}${path}`);
    if (!res.ok) {
      handleStatus(res);
      throw await apiError(res, "POST", path, requestId);
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  } catch (error) {
    if (expiredAfter !== null && !(error instanceof ApiError)) {
      throw new ReadDeadlineError(`${BASE}${path}`, expiredAfter, "POST");
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "PUT",
    credentials: "include",
    headers: mutationHeaders(true),
    body: JSON.stringify(body),
  });
  const requestId = captureRequestContext(res, "PUT", `${BASE}${path}`);
  if (!res.ok) {
    handleStatus(res);
    throw await apiError(res, "PUT", path, requestId);
  }
  return res.json() as Promise<T>;
}

async function patch<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "PATCH",
    credentials: "include",
    headers: mutationHeaders(true),
    body: JSON.stringify(body),
  });
  const requestId = captureRequestContext(res, "PATCH", `${BASE}${path}`);
  if (!res.ok) {
    handleStatus(res);
    throw await apiError(res, "PATCH", path, requestId);
  }
  return res.json() as Promise<T>;
}

async function del<T = void>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: "DELETE",
    credentials: "include",
    headers: mutationHeaders(false),
  });
  const requestId = captureRequestContext(res, "DELETE", `${BASE}${path}`);
  if (!res.ok && res.status !== 204) {
    handleStatus(res);
    throw await apiError(res, "DELETE", path, requestId);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

// ── Auth ────────────────────────────────────────────────────────────────────

export class ApiError extends Error {
  status: number;
  /** Structured error code from the backend `detail.code` (e.g. `sync.redirect_url_outdated`). */
  code?: string;
  /**
   * The `X-Request-ID` of the failed call.
   *
   * A FIELD, NOT PART OF THE MESSAGE, and that move is the point of this class now. It used to be
   * baked into the message text, which meant every surface that renders `err.message` showed the
   * reader a correlation id and nothing else useful. It is worth keeping — it is the one handle
   * that ties a screen to a log line — but it belongs to whoever is helping, not to the sentence
   * the reader is trying to understand.
   */
  requestId?: string;
  /** The seconds a 429 asks to wait (`Retry-After`), where an auth call's answer names them. */
  retryAfter?: number;
  constructor(status: number, message: string, code?: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

/**
 * A WRITE REFUSED BECAUSE IT WOULD TAKE A HAND-KEPT LOAN ABOVE ZERO (#1574). The server answers 422
 * with this code on every such way: a typed credit, a retyped or moved row, and a row hidden,
 * merged, deleted or put back. A surface that asked says so in the reader's language rather than
 * leaving the row where it was without a word.
 */
export function isLoanInCredit(error: unknown): boolean {
  return error instanceof ApiError && error.code === "loan.in_credit";
}

/**
 * AN AUTH ROUTE'S 401 FOR A SESSION THAT HAS ENDED (#2114). There a 401 is also a refused password
 * or code, so `authRequest` leaves every 401 to its caller; this one is `require_user`'s, in its
 * words. True for it, and the app goes to the sign-in screen as a 401 on any other route sends it.
 */
export function signedOutOnEndedSession(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false;
  if (!error.message.startsWith("Authentication required.")) return false;
  onUnauthorized?.();
  return true;
}

/**
 * Read what the backend actually said about a failure.
 *
 * THE BACKEND WRITES CAREFUL PROSE AND THE FRONTEND USED TO THROW IT AWAY. Every mutation built
 * its own message — `API POST /budgets/envelopes/close-month → 422 …` — so a reader who had just
 * been told, in words, that an earlier month is still open and must be closed first instead read
 * an HTTP verb and a status code. The sentence existed, was correct, was actionable, and never
 * reached a screen. That is not a documentation problem; it is information being destroyed one
 * layer above the place it was produced.
 *
 * A `detail` can be three shapes and only two of them are prose:
 *   • a string — FastAPI's `HTTPException(detail="…")`, the common case, use it verbatim;
 *   • an object — this app's `_sync_error(code, message)` shape, take both;
 *   • a LIST — pydantic's validation errors, which are field/loc/msg records. Those are for a
 *     developer, not a reader, so they are deliberately left alone and the caller falls back to
 *     the technical string. A raw validation dump is worse than the status line it replaces.
 *
 * The body's own `request_id` comes back whatever the shape of `detail` (#2071), for an answer
 * without the header; an unhandled 500 carries both since #2122.
 */
async function readErrorBody(
  res: Response,
): Promise<{ code?: string; message?: string; requestId?: string }> {
  try {
    const body = (await res.clone().json()) as { detail?: unknown; request_id?: unknown };
    const requestId =
      typeof body?.request_id === "string" && body.request_id.trim() ? body.request_id : undefined;
    const detail = body?.detail;
    if (typeof detail === "string" && detail.trim()) {
      return { message: detail, requestId };
    }
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const shaped = detail as { code?: unknown; message?: unknown };
      return {
        code: shaped.code === undefined ? undefined : String(shaped.code),
        message: typeof shaped.message === "string" ? shaped.message : undefined,
        requestId,
      };
    }
    return { requestId };
  } catch {
    // non-JSON error body — nothing to say beyond the status
  }
  return {};
}

/**
 * The error a failed call throws, for every verb.
 *
 * ONE BUILDER SO THE VERBS CANNOT DRIFT. `get` read the structured code and the four mutating
 * verbs did not, which is why exactly one error code in the whole app was ever readable by the
 * UI. Whatever a caller wants — the backend's sentence, the code to route on, the request id to
 * quote — it now gets the same way whichever verb failed.
 *
 * The technical string survives as the FALLBACK, unchanged, for the cases where the server said
 * nothing quotable: a 502 from the proxy, a validation list, an empty body.
 */
async function apiError(
  res: Response,
  method: string,
  path: string,
  requestId: string | null,
): Promise<ApiError> {
  const body = await readErrorBody(res);
  // The header when the response carries one, else the body's own id.
  const id = requestId || body.requestId;
  return new ApiError(
    res.status,
    body.message ??
      `API ${method} ${path} → ${res.status} ${res.statusText} [request_id=${id ?? "n/a"}]`,
    body.code,
    id,
  );
}

/**
 * The failure an unstructured fetch throws (#445).
 *
 * Sixteen call sites bypassed `apiError` and built their own message. Twelve of them interpolated
 * `await res.text()` straight into it, so a reader who hit a 422 on an import was shown the raw
 * JSON body of the response — the technical fallback `apiError` exists to AVOID was not even
 * reached, because these sites never called it. Same builder, same sentence, whichever fetch
 * failed; the request id is captured here too, so a failed upload is as traceable as a failed GET.
 */
async function fetchFailure(res: Response, method: string, path: string): Promise<ApiError> {
  return apiError(res, method, path, captureRequestContext(res, method, path));
}

async function authRequest<T>(
  path: string,
  method: "GET" | "POST" | "DELETE",
  body?: unknown,
  { deadlineMs = null, headers = {} }: ReadOptions & { headers?: Record<string, string> } = {},
): Promise<T> {
  // An auth read names its deadline at its call (#2004). `/auth/status` checks the session once
  // and takes the read deadline. The other reads check it two or three times, and under a long
  // writer's lock each check waits about two seconds: `/auth/me` answers in about six, and a
  // bootstrap that cut it at five opened the app with no CSRF token. They take the slow one.
  const read = new AbortController();
  let expiredAfter: number | null = null;
  const timer =
    deadlineMs === null
      ? undefined
      : setTimeout(() => {
          expiredAfter = deadlineMs;
          read.abort();
        }, deadlineMs);
  try {
    const res = await fetch(`${BASE}/auth${path}`, {
      method,
      credentials: "include",
      headers: { ...mutationHeaders(body !== undefined), ...headers },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: timer === undefined ? undefined : read.signal,
    });
    const requestId = captureRequestContext(res, method, `${BASE}/auth${path}`);
    if (!res.ok) {
      noticeAppLocked(res);
      let detail = res.statusText;
      let code: string | undefined;
      try {
        const data = (await res.json()) as { detail?: unknown };
        if (typeof data?.detail === "string" && data.detail) {
          detail = data.detail;
        } else if (data?.detail && typeof data.detail === "object" && !Array.isArray(data.detail)) {
          // A refusal a screen tells apart by its code, such as a new password's (#2027).
          const shaped = data.detail as { code?: unknown; message?: unknown };
          if (typeof shaped.code === "string") code = shaped.code;
          if (typeof shaped.message === "string") detail = shaped.message;
        }
      } catch {
        /* no JSON body */
      }
      const error = new ApiError(res.status, `${detail} [request_id=${requestId ?? "n/a"}]`, code);
      const wait = Number(res.headers.get("Retry-After"));
      if (res.headers.get("Retry-After") && Number.isFinite(wait) && wait > 0) {
        error.retryAfter = wait;
      }
      throw error;
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  } catch (error) {
    if (expiredAfter !== null && !(error instanceof ApiError)) {
      throw new ReadDeadlineError(`${BASE}/auth${path}`, expiredAfter);
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

export const authApi = {
  status: () =>
    authRequest<AuthStatus>("/status", "GET", undefined, { deadlineMs: READ_DEADLINE_MS }),
  // The setup calls carry the welcome link's setup token where this tab has one (#2467,
  // `lib/auth/setup-token`). The check opens nothing: it tells the setup screen, before the wizard
  // shows, whether this tab's link still works (204) or why not (403 `setup.token_*`; #2623).
  setupCheck: () =>
    authRequest<void>("/setup/check", "POST", undefined, { headers: setupTokenHeaders() }),
  setup: (username: string, password: string) =>
    authRequest<SetupBeginResponse>(
      "/setup",
      "POST",
      { username, password },
      { headers: setupTokenHeaders() },
    ),
  setupConfirm: (username: string, password: string, code: string) =>
    authRequest<SetupConfirmResponse>(
      "/setup/confirm",
      "POST",
      { username, password, code },
      { headers: setupTokenHeaders() },
    ),
  login: (username: string, password: string) =>
    authRequest<LoginChallengeResponse>("/login", "POST", { username, password }),
  // `household` routes this one call to that demo household's backend (#2199,
  // `lib/demo-household.mjs`); without it the cookie decides, as for every other call.
  demoLogin: (household?: "nl" | "us") =>
    authRequest<MeResponse>(
      household ? `/demo-login?household=${household}` : "/demo-login",
      "POST",
      { username: "demo", password: "balance" },
    ),
  loginTotp: (challenge: string, code?: string, recovery_code?: string) =>
    authRequest<MeResponse>("/login/totp", "POST", { challenge, code, recovery_code }),
  webauthnLoginOptions: () =>
    authRequest<WebAuthnCeremonyOptionsResponse>("/webauthn/login/options", "POST", {}),
  webauthnLoginVerify: (challenge_id: string, credential: Record<string, unknown>) =>
    authRequest<MeResponse>("/webauthn/login/verify", "POST", { challenge_id, credential }),
  me: () => authRequest<MeResponse>("/me", "GET", undefined, { deadlineMs: SLOW_READ_DEADLINE_MS }),
  logout: () => authRequest<void>("/logout", "POST"),
  /** The app lock came down here: the server holds this session locked until a passkey unlock (#2270). */
  lockApp: () => authRequest<void>("/app-lock", "POST"),
  /** Every session, passkey and API key — behind the password and the current code (#1759). */
  logoutAll: (current_password: string, totp_code: string) =>
    authRequest<void>("/logout-all", "POST", { current_password, totp_code }),
  /** Every other session; this one, the passkeys and the API keys stay (#2123). */
  logoutOthers: () => authRequest<void>("/logout-others", "POST"),
  /** Behind the password and the current code, like signing out everywhere (#2014). */
  changePassword: (current_password: string, totp_code: string, new_password: string) =>
    authRequest<void>("/change-password", "POST", { current_password, totp_code, new_password }),
  /** What a reset link from the hosting side may do; one refusal for every link that cannot. */
  passwordResetCheck: (token: string) =>
    authRequest<PasswordResetCheckResponse>("/password-reset/check", "POST", { token }),
  /** Spend the link: a new password, with the second factor a `password` link asks. */
  passwordReset: (body: PasswordResetRequest) => authRequest<void>("/password-reset", "POST", body),
  /** How many recovery codes are left — a count, never the codes (#1068). */
  recoveryCodesStatus: () =>
    authRequest<RecoveryCodesStatus>("/recovery-codes", "GET", undefined, {
      deadlineMs: SLOW_READ_DEADLINE_MS,
    }),
  /** A new set, behind the password and the current authenticator code; returned once (#1068). */
  regenerateRecoveryCodes: (current_password: string, totp_code: string) =>
    authRequest<RecoveryCodesResponse>("/recovery-codes/regenerate", "POST", {
      current_password,
      totp_code,
    }),
  /** A new authenticator, behind the password and the current code — or a recovery code (#1235). */
  totpReenrollBegin: (current_password: string, totp_code?: string, recovery_code?: string) =>
    authRequest<TotpReenrollBeginResponse>("/totp/re-enroll/begin", "POST", {
      current_password,
      totp_code,
      recovery_code,
    }),
  /** The first code from the new app; on 204 the old authenticator has stopped (#1235). */
  totpReenrollConfirm: (token: string, code: string) =>
    authRequest<void>("/totp/re-enroll/confirm", "POST", { token, code }),
  /** A passkey signs in on its own, so adding one asks for the password and the code (#1353). */
  webauthnRegisterOptions: (current_password: string, totp_code: string) =>
    authRequest<WebAuthnCeremonyOptionsResponse>("/webauthn/register/options", "POST", {
      current_password,
      totp_code,
    }),
  webauthnRegisterVerify: (challenge_id: string, credential: Record<string, unknown>) =>
    authRequest<WebAuthnVerifyResponse>("/webauthn/register/verify", "POST", {
      challenge_id,
      credential,
    }),
  webauthnAuthenticateOptions: (credential_id?: string | null) =>
    authRequest<WebAuthnCeremonyOptionsResponse>("/webauthn/authenticate/options", "POST", {
      credential_id: credential_id ?? null,
    }),
  webauthnAuthenticateVerify: (challenge_id: string, credential: Record<string, unknown>) =>
    authRequest<WebAuthnVerifyResponse>("/webauthn/authenticate/verify", "POST", {
      challenge_id,
      credential,
    }),
  /** Every passkey of the account, on every device — behind the password and the code (#1583). */
  webauthnResetCredentials: (current_password: string, totp_code: string) =>
    authRequest<void>("/webauthn/credentials", "DELETE", { current_password, totp_code }),
  /* The list and the delete-one of #1084; the wipe-all above stays for "Reset & try again". */
  webauthnListCredentials: () =>
    authRequest<WebAuthnCredentialRead[]>("/webauthn/credentials", "GET", undefined, {
      deadlineMs: SLOW_READ_DEADLINE_MS,
    }),
  /** One passkey, behind the password and the current code (#1759). */
  webauthnDeleteCredential: (id: number, current_password: string, totp_code: string) =>
    authRequest<void>(`/webauthn/credentials/${id}`, "DELETE", { current_password, totp_code }),
  /* Devices and sessions (#1087): the list, and signing one device out; `logoutAll` above ends
     them all, this device included. */
  sessions: () =>
    authRequest<AuthSessionRead[]>("/sessions", "GET", undefined, {
      deadlineMs: SLOW_READ_DEADLINE_MS,
    }),
  revokeSession: (id: number) => authRequest<void>(`/sessions/${id}`, "DELETE"),
};

// ── Sync ──────────────────────────────────────────────────────────────────────

export const api = {
  sync: {
    status: () =>
      get<SyncStatus>(`${BASE}/sync/status`, undefined, { deadlineMs: SLOW_READ_DEADLINE_MS }),
    trigger: () => post<SyncStatus>(`/sync/trigger`),
    /* WHOLE-HISTORY WORK, STARTED RATHER THAN WAITED ON. The synchronous `/sync/rematch-all` holds
       the request open for the whole walk — minutes on a real ledger — and stays for scripts and
       API keys. A browser uses these two instead: start, then poll. */
    startTask: (kind: Exclude<TaskRead["kind"], "import">) => post<TaskRead>(`/tasks/${kind}`),
    // `${BASE}` on the GET and not on the POST, which is this module's own asymmetry: `post`
    // prepends the prefix and `get` does not. Measured the hard way — the start worked and the
    // poll came back 404 from `http://host/tasks`, so the screen knew nothing about a job it had
    // just started.
    listTasks: () => get<TaskListRead>(`${BASE}/tasks`),
    connect: (aspspName = "ABN AMRO", aspspCountry = "NL", batch = false, psuType = "personal") =>
      get<ConnectStart>(
        `${BASE}/sync/connect`,
        {
          aspsp_name: aspspName,
          aspsp_country: aspspCountry,
          batch: batch ? 1 : undefined,
          psu_type: psuType !== "personal" ? psuType : undefined,
        },
        // Enable Banking answers it, and the backend's client bounds the wait (30 s a try).
        { deadlineMs: null },
      ),
    listAspsps: (country: string, psuType = "personal") =>
      get<AspspList>(
        `${BASE}/sync/list-aspsps`,
        { country, psu_type: psuType !== "personal" ? psuType : undefined },
        { deadlineMs: null },
      ),
    listSessions: () => get<BankSessionsList>(`${BASE}/sync/list-sessions`),
    disconnectSession: (sessionId: string) => del(`/sync/disconnect/${sessionId}`),
    forceSync: (
      sessionId: string,
      params: { account_uid: string; clear?: boolean; from_date?: string },
    ) => {
      const p: Record<string, unknown> = { account_uid: params.account_uid };
      if (params.clear) p.clear = "true";
      if (params.from_date) p.from_date = params.from_date;
      const qs = new URLSearchParams(p as Record<string, string>).toString();
      return post<{
        account_id: string;
        from_date: string;
        cleared: boolean;
        deleted: number;
        inserted: number;
        matched: number;
        recategorized: number;
      }>(`/sync/force/${sessionId}?${qs}`);
    },
  },

  // ── SimpleFIN Bridge (#1795) ────────────────────────────────────────────────
  simplefin: {
    status: () => get<SimpleFinStatus>(`${BASE}/simplefin/status`),
    /* The claim goes to the bridge and back; the backend's client bounds the wait (30 s). */
    connect: (setupToken: string) =>
      post<SimpleFinStatus>(`/simplefin/connect`, { setup_token: setupToken }),
    sync: () => post<SyncStatus>(`/simplefin/sync`),
    /** The SimpleFIN account takes over a manual account in its currency (#1838). */
    link: (accountId: string, manualAccountId: string) =>
      post<SimpleFinStatus>(`/simplefin/accounts/${encodeURIComponent(accountId)}/link`, {
        manual_account_id: manualAccountId,
      }),
    disconnect: () => del(`/simplefin`),
  },

  // ── Accounts ────────────────────────────────────────────────────────────────
  accounts: {
    list: () => get<AccountRead[]>(`${BASE}/accounts`),
    /** The list with the hidden ones too, for the section that offers them back (#579). */
    listIncludingHidden: () => get<AccountRead[]>(`${BASE}/accounts?include_hidden=true`),
    summary: () => get<AccountsSummary>(`${BASE}/accounts/summary`),
    flows: (id: string, period: { from_date?: string; to_date?: string } = {}) =>
      get<AccountFlows>(`${BASE}/accounts/${id}/flows`, period),
    /** The accounts panel's order, sent WHOLE: position in the list becomes `sort_order`, from 0
     *  (#1078, F40). One id sent alone would be numbered 0 and lifted above the rest. */
    reorder: (accountIds: string[]) => post<void>(`/accounts/reorder`, { account_ids: accountIds }),
    create: (body: ManualAccountCreate) => post<AccountRead>(`/accounts`, body),
    createForce: (body: ManualAccountCreate) => post<AccountRead>(`/accounts?force=true`, body),
    update: (id: string, body: AccountUpdate) => patch<AccountRead>(`/accounts/${id}`, body),
    delete: (id: string, force?: boolean) => del(`/accounts/${id}${force ? "?force=true" : ""}`),
    reconcile: (id: string) => get<AccountReconcile>(`${BASE}/accounts/${id}/reconcile`),
    balanceHistory: (id: string) =>
      get<AccountBalanceAdjustment[]>(`${BASE}/accounts/${id}/balance-adjustments`),
    movements: (id: string) => get<AccountMovement[]>(`${BASE}/accounts/${id}/movements`),
    balanceTrend: (id: string, days = 90) =>
      get<AccountBalanceTrendPoint[]>(`${BASE}/accounts/${id}/balance-trend?days=${days}`),
    settlementCandidates: (id: string) =>
      get<SettlementCandidate[]>(`${BASE}/accounts/${id}/settlement-candidates`),
  },

  // ── Transactions ─────────────────────────────────────────────────────────────
  transactions: {
    list: (filter: TransactionFilter = {}) =>
      get<PaginatedTransactions>(`${BASE}/transactions`, filter as Record<string, unknown>),
    /** Totals over the WHOLE selection, not one page of it — same filter as `list`. */
    summary: (filter: TransactionFilter = {}, sides = false) =>
      get<TransactionSummary>(`${BASE}/transactions/summary`, {
        ...filter,
        ...(sides ? { sides: true } : {}),
      } as Record<string, unknown>),
    /** The tags the rows carry, by name, with how many carry each — the tag filter's offer (#1077). */
    tags: () => get<TransactionTagCount[]>(`${BASE}/transactions/tags`),
    /** Restated balances, the list's fourth kind; not bookings, so from their own list (#1077). */
    balanceCorrections: (filter: BalanceCorrectionFilter = {}) =>
      get<PaginatedBalanceCorrections>(
        `${BASE}/transactions/balance-corrections`,
        filter as Record<string, unknown>,
      ),
    duplicateSuspects: () => get<DuplicateSuspects>(`${BASE}/transactions/duplicate-suspects`),
    mergeDuplicates: (keep_id: string, hide_ids: string[]) =>
      post<{ merged: number; keep_id: string }>(`/transactions/duplicate-suspects/merge`, {
        keep_id,
        hide_ids,
      }),
    unmergeDuplicates: (ids: string[]) =>
      post<{ restored: number }>(`/transactions/duplicate-suspects/unmerge`, { ids }),
    /** The Undo of a group put back, in one call (#1597): each row hidden again behind the row it
     *  stood behind, or on its own; one its survivor cannot take back stays visible (`left`). */
    hideAgain: (rows: { id: string; duplicate_of_id: string }[]) =>
      post<{ hidden: number; left: number }>(`/transactions/duplicate-suspects/hide-again`, {
        rows,
      }),
    /** The statement imports that ran, newest first (#1041); the screen for it is #1076's. */
    importRuns: (limit = 50) => get<ImportRunRead[]>(`${BASE}/transactions/import/runs`, { limit }),
    /** Undo a statement import (#1041): its untouched rows are hidden, the edited ones kept and counted. */
    undoImportRun: (runId: string) =>
      post<ImportUndoResult>(`/transactions/import/runs/${encodeURIComponent(runId)}/undo`),
    /** Hide one row the way a merged duplicate is hidden (#1234); `unmergeDuplicates` brings it back. */
    hide: (id: string) => post<{ hidden: number }>(`/transactions/${encodeURIComponent(id)}/hide`),
    /** `remember` says whether this becomes a RULE for transactions that do not exist yet. It is
     *  required by the server on purpose — a default would let a caller teach the engine without
     *  saying so — so it is required here too rather than defaulted at the edge. */
    bulkCategorize: (
      transaction_ids: string[],
      category_id: string,
      remember: boolean,
      file_whole = false,
    ) =>
      post<{ updated: number }>(`/transactions/bulk-categorize`, {
        transaction_ids,
        category_id,
        remember,
        file_whole,
      }),
    /** Tags on and off a selection in one call (#1071). Annotations only: nothing else moves. */
    bulkTags: (transaction_ids: string[], add: string[], remove: string[]) =>
      post<{ updated: number }>(`/transactions/bulk-tags`, { transaction_ids, add, remove }),
    suggest: (q: string, limit = 12) =>
      get<{ suggestions: string[] }>(`${BASE}/transactions/suggest`, { q, limit }),
    dateRange: () =>
      get<{ earliest: string | null; latest: string | null }>(`${BASE}/transactions/date-range`),
    cityCoordinates: (city: string) =>
      get<CityCoordinatesRead>(`${BASE}/transactions/city-coordinates`, { city }),
    patch: (
      id: string,
      body: {
        category_id?: string | null;
        is_internal_transfer?: boolean;
        /** Left out of the totals on its own (#604, F13); the balance is untouched. */
        excluded_from_reports?: boolean;
        notes?: string | null;
        tags?: string[] | null;
        counterparty_label?: string | null;
        splits?: TransactionSplit[] | null;
        is_recurring_override?: boolean | null;
        reset_to_default?: boolean;
        /** The five a hand-typed row may change (#1066); refused (422) on a bank row. */
        amount?: number;
        booking_date?: string;
        account_id?: string;
        counterparty_name?: string | null;
        description?: string | null;
      },
    ) => patch<TransactionRead>(`/transactions/${id}`, body),
    /** A hand-typed row only (#1065): the amount goes back to the balance; a bank row is a 409. */
    deleteManual: (id: string) => del(`/transactions/${encodeURIComponent(id)}`),
    /** The rows that could be this row's other leg — same amount the other way, nearest first (#1075). */
    transferCandidates: (id: string) =>
      get<TransferCandidate[]>(
        `${BASE}/transactions/${encodeURIComponent(id)}/transfer-candidates`,
      ),
    /** The pick: the two rows become one internal transfer, each naming the other (#1075). */
    linkTransferPartner: (id: string, partner_id: string) =>
      post<TransactionRead>(`/transactions/${encodeURIComponent(id)}/transfer-partner`, {
        partner_id,
      }),
    getSubscriptionProfile: (id: string) =>
      get<TransactionSubscriptionProfile>(
        `${BASE}/transactions/${encodeURIComponent(id)}/subscription-profile`,
      ),
    upsertSubscriptionProfile: (id: string, body: TransactionSubscriptionProfileUpsert) =>
      put<TransactionSubscriptionProfile>(
        `/transactions/${encodeURIComponent(id)}/subscription-profile`,
        body,
      ),
    deleteSubscriptionProfile: (id: string) =>
      del(`/transactions/${encodeURIComponent(id)}/subscription-profile`),
    createManual: (body: {
      account_id: string;
      booking_date: string;
      amount: number;
      description?: string | null;
      counterparty_name?: string | null;
      category_id?: string | null;
      /** #1074: the kind decides the sign; a transfer carries the internal flag. */
      kind?: "income" | "expense" | "transfer";
      notes?: string | null;
      tags?: string[];
    }) => post<TransactionRead>(`/transactions/manual`, body),

    listAttachmentInbox: (params?: {
      status?: "processing" | "matched" | "unmatched" | "ocr_failed";
      limit?: number;
    }) =>
      get<TransactionAttachment[]>(
        `${BASE}/transactions/attachments/inbox`,
        params as Record<string, unknown> | undefined,
      ),
    uploadReceipt: (file: File, transactionId?: string) => {
      const fd = new FormData();
      fd.append("file", file);
      if (transactionId) fd.append("transaction_id", transactionId);
      return fetch(`${BASE}/transactions/attachments`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/transactions/attachments");
        }
        return (await r.json()) as TransactionAttachment;
      });
    },
    linkAttachment: (attachmentId: number, body: AttachmentLinkRequest) =>
      post<TransactionAttachment>(`/transactions/attachments/${attachmentId}/link`, body),
    unlinkAttachment: (attachmentId: number) =>
      post<TransactionAttachment>(`/transactions/attachments/${attachmentId}/unlink`),
    rerunAttachmentOcr: (attachmentId: number) =>
      post<TransactionAttachment>(`/transactions/attachments/${attachmentId}/rerun-ocr`),
    deleteAttachmentById: (attachmentId: number) =>
      del(`/transactions/attachments/${attachmentId}`),
    attachmentFileUrlById: (attachmentId: number) =>
      `${BASE}/transactions/attachments/${attachmentId}/file`,

    listAttachments: (id: string) =>
      get<TransactionAttachment[]>(`${BASE}/transactions/${id}/attachments`),
    uploadAttachment: (id: string, file: File) => {
      return api.transactions.uploadReceipt(file, id);
    },
    deleteAttachment: (id: string, attachmentId: number) =>
      del(`/transactions/${id}/attachments/${attachmentId}`),
    exportCsv: (filter: TransactionFilter = {}) => {
      window.location.href = transactionsExportUrl(filter);
    },
    bankPreflight: (file: File, targetAccountId?: string, dateOrder?: DateOrder) => {
      const fd = new FormData();
      fd.append("file", file);
      if (targetAccountId) fd.append("target_account_id", targetAccountId);
      // The reader's answer where the preview asked how the file's dates read (#1831).
      if (dateOrder) fd.append("date_order", dateOrder);
      return fetch(`${BASE}/transactions/import/bank/preflight`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/transactions/import/bank/preflight");
        }
        return (await r.json()) as BankImportPreviewResult;
      });
    },
    /** Every reviewed file at once, as the import task on the server (#1541): answered at once
     *  with the task, which `GET /tasks` and the activity row then follow. */
    startImport: (
      files: {
        file: File;
        targetAccountId: string;
        selectedTokens: string[];
        /** The order the file's dates were checked in (#1831), so the commit reads them so too. */
        dateOrder?: DateOrder;
      }[],
    ) => {
      const fd = new FormData();
      for (const item of files) fd.append("files", item.file);
      fd.append(
        "plan_json",
        JSON.stringify(
          files.map((item) => ({
            target_account_id: item.targetAccountId,
            selected_tokens: item.selectedTokens,
            ...(item.dateOrder ? { date_order: item.dateOrder } : {}),
          })),
        ),
      );
      return fetch(`${BASE}/transactions/import/bank/start`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/transactions/import/bank/start");
        }
        return (await r.json()) as TaskRead;
      });
    },
    /** Old imports (#1546): what keying this file's lines onto the account's rows would do. Writes nothing. */
    planSourceKeys: (file: File, accountId: string, dateOrder?: DateOrder) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("account_id", accountId);
      // The reader's answer where the screen asked how the file's dates read (#1866).
      if (dateOrder) fd.append("date_order", dateOrder);
      return fetch(`${BASE}/transactions/import/keys/plan`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/transactions/import/keys/plan");
        }
        return (await r.json()) as SourceKeyPlan;
      });
    },
    /** Write those keys (#1546): the server copies the database first, and refuses if it cannot. */
    writeSourceKeys: (file: File, accountId: string, dateOrder?: DateOrder) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("account_id", accountId);
      // The order the check read the file's dates in (#1866), so the write reads them so too.
      if (dateOrder) fd.append("date_order", dateOrder);
      return fetch(`${BASE}/transactions/import/keys`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/transactions/import/keys");
        }
        return (await r.json()) as SourceKeysWritten;
      });
    },
  },

  // ── Categories ───────────────────────────────────────────────────────────────
  categories: {
    list: () => get<CategoryRead[]>(`${BASE}/categories`),
    /** Every category, the archived ones too — Settings lists those under a line of their own. */
    withArchived: () => get<CategoryRead[]>(`${BASE}/categories`, { include_archived: true }),
    /** The board's order, sent WHOLE. Position in the list becomes `sort_order`, from 0. Not one
     *  move: auto-assign fills in board order until Ready to assign is gone, so a half-written
     *  order would be a priority nobody chose. */
    reorder: (categoryIds: string[]) =>
      post<void>(`/categories/reorder`, { category_ids: categoryIds }),
    /** `{category_id: count}`, empty categories omitted — what orders the picker. */
    usage: () => get<Record<string, number>>(`${BASE}/categories/usage`),
    incomeActive: (months = 12) =>
      get<CategoryRead[]>(`${BASE}/categories/income-active`, { months } as Record<
        string,
        unknown
      >),
    suggest: (params: {
      counterparty_iban?: string | null;
      counterparty_name?: string | null;
      description?: string | null;
      /** The transaction's amount. Only its DIRECTION is read, and it drops a proposal that
       *  contradicts it — a payment out is never income. */
      amount?: number | null;
    }) =>
      get<{
        category_id: string | null;
        suggestions: { category_id: string; confidence: number; source: string }[];
      }>(`${BASE}/categories/suggest`, params as Record<string, unknown>),
    create: (body: CategoryCreate) => post<CategoryRead>(`/categories`, body),
    update: (
      id: string,
      body: Partial<
        Pick<
          CategoryRead,
          | "monthly_budget"
          | "name"
          | "color"
          | "icon"
          | "is_excluded_from_cashflow"
          | "is_archived"
          | "rollover_enabled"
          | "target_amount"
        >
      > & {
        parent_id?: string | null;
        /** Which of the eight kinds reads `target_amount`. Null leaves it unchanged. */
        target_type?: EnvelopeTargetType | null;
        /** Put the envelope aside on the Budgets screen, or bring it back. NOT `is_archived`. */
        is_hidden_from_budgets?: boolean | null;
        /** `YYYY-MM-DD`, for `byDate` and `yearly`. The server clears it itself for the other six. */
        target_date?: string | null;
        /** The day of the month a `monthly` or `refill` target falls due, 1–31. Undefined leaves
         *  it unchanged; an EXPLICIT null clears it, the way `parent_id` is cleared. */
        target_due_day?: number | null;
        /** Skip this target for one month, `YYYY-MM`. Undefined leaves it unchanged; an EXPLICIT
         *  null un-skips it, which is what the reader needs in the month they pressed it. */
        target_snoozed_month?: string | null;
        /** Remove the target entirely. Null means "unchanged" on every other field, so there is
         *  otherwise no way to say an envelope no longer has one. */
        clear_target?: boolean;
        /** Empty string clears it; null leaves it unchanged. */
        note?: string | null;
      },
    ) => patch<CategoryRead>(`/categories/${id}`, body),
    delete: (id: string) => del(`/categories/${id}`),
  },

  // ── Counterparties (#1082) ────────────────────────────────────────────────
  questions: {
    /** The lines the opt-in proposals would send, exactly — sends nothing (#1310). */
    proposalsPreview: () => get<ProposalsPreview>(`${BASE}/questions/proposals/preview`),
    /** Run the nightly proposals job once, now; only when switched on and a key is set. */
    runProposals: () => post<{ started: boolean }>(`/questions/proposals/run`),
    /** The question screen: the share now, the round, and every open question, ranked. */
    overview: () => get<QuestionsOverview>(`${BASE}/questions`),
    startRound: () => post<QuestionsOverview>(`/questions/round`),
    strip: () => get<QuestionsStrip>(`${BASE}/questions/strip`),
    stripSeen: () => post<void>(`/questions/strip/seen`),
    close: (id: string, kind: "dont_know" | "no_trip" | "labelled" | "no_card_payment") =>
      post<void>(`/questions/${encodeURIComponent(id)}/close`, { kind }),
    reopen: (id: string) => del(`/questions/${encodeURIComponent(id)}/close`),
  },
  counterparties: {
    /** One counterparty's figures by the name its rows carry; 404 when no row names it. */
    overview: (name: string) =>
      get<CounterpartyOverview>(`${BASE}/counterparties/${encodeURIComponent(name)}`),
  },

  // ── The tester's label screen and the anonymised export (#1563, #1562) ──────────
  tester: {
    /** The fifty set aside, drawn on the first read; never Balance's choice. */
    sample: () => get<TesterSample>(`${BASE}/tester/sample`),
    /** Fifty new ones; the choices on the old ones go. */
    newSample: () => post<TesterSample>(`/tester/sample`),
    /** One choice, saved at once: a category id, `dont_know`, or null to clear it. */
    choose: (id: string, choice: string | null) =>
      put<TesterSample>(`/tester/choices/${encodeURIComponent(id)}`, { choice }),
    /** The two files, served as downloads; the browser writes them, Balance sends nothing. */
    labelsUrl: () => `${BASE}/tester/labels.csv`,
    exportUrl: () => `${BASE}/tester/export.csv`,
  },

  // ── The owner's waitlist screen (#2080), on the installation that runs the landing ──
  waitlist: {
    /** Confirmed addresses, oldest consent first; with `q`, those holding it. Each read is logged. */
    list: (q?: string, offset = 0, limit = 50) =>
      get<WaitlistOverview>(`${BASE}/system/waitlist`, { q: q || undefined, offset, limit }),
    /** The CSV, served as a download: the browser writes it, and the server logs it. */
    exportUrl: () => `${BASE}/system/waitlist/export.csv`,
    /** An erasure on request: the row goes and leaves nothing. */
    erase: (id: number) => del(`/system/waitlist/${id}`),
    unsubscribes: () => get<WaitlistUnsubscribes>(`${BASE}/system/waitlist/unsubscribes`),
    /** In the body, so the address is in no URL and no access log. */
    lookup: (email: string) =>
      post<WaitlistLookupResult>(`/system/waitlist/unsubscribes/lookup`, { email }),
    launchMail: (texts: Record<"en" | "nl" | "de", WaitlistLaunchWords>) =>
      post<WaitlistLaunchResult>(`/system/waitlist/launch-mail`, { texts }),
  },

  // ── Budget envelopes (A2) ─────────────────────────────────────────────────
  budgets: {
    envelopes: (monthKey?: string) =>
      get<BudgetEnvelopeBoard>(
        `${BASE}/budgets/envelopes`,
        monthKey ? { month_key: monthKey } : undefined,
      ),
    allocate: (body: {
      month_key: string;
      category_id: string;
      amount: number;
      notes?: string | null;
    }) => post<BudgetEnvelopeBoard["items"][number]>(`/budgets/envelopes/allocate`, body),
    adjust: (body: {
      month_key: string;
      category_id: string;
      amount: number;
      notes?: string | null;
    }) => post<BudgetEnvelopeBoard["items"][number]>(`/budgets/envelopes/adjust`, body),
    /** One handling, two postings — the backend refuses to write only half of it. */
    move: (body: {
      month_key: string;
      from_category_id: string;
      to_category_id: string;
      amount: number;
      notes?: string | null;
    }) => post<EnvelopeMoveResult>(`/budgets/envelopes/move`, body),
    /** Past months still holding open rows, oldest first, with what a late close costs (#409). */
    unclosedMonths: () => get<UnclosedMonth[]>(`${BASE}/budgets/envelopes/unclosed-months`),
    /** The board's suggestion for every top-level category, budgeted or not (#1977). */
    planSuggestions: () => get<PlanSuggestions>(`${BASE}/budgets/plan-suggestions`),
    /** Her §7 left column, second kind: what the reader moved in or out, this month. */
    envelopeMovements: (monthKey: string, categoryId: string) =>
      get<EnvelopeMovement[]>(`${BASE}/budgets/envelopes/movements`, {
        month_key: monthKey,
        category_id: categoryId,
      }),
    /** The detail's trend (#1079, F60): what one envelope spent per month, oldest first. */
    envelopeTrend: (monthKey: string, categoryId: string) =>
      get<EnvelopeTrendMonth[]>(`${BASE}/budgets/envelopes/trend`, {
        month_key: monthKey,
        category_id: categoryId,
      }),
    autoAssignPreview: (monthKey: string) =>
      get<{
        month_key: string;
        options: { strategy: string; applies: number; wanted: number }[];
      }>(`${BASE}/budgets/envelopes/auto-assign`, { month_key: monthKey }),
    autoAssign: (body: { month_key: string; strategy: string; category_ids?: string[] | null }) =>
      post<{
        month_key: string;
        strategy: string;
        applies: number;
        wanted: number;
        changed_count: number;
        /** How many envelopes asked, and how many got any — the pill's "2 of 5". */
        eligible_count: number;
        funded_count: number;
        /** The first envelope with something due THIS month that is still empty afterwards. */
        unfunded_dated_category_id: string | null;
        unfunded_dated_category_name: string | null;
      }>(`/budgets/envelopes/auto-assign`, body),
  },

  // ── Categorization governance (A9) ─────────────────────────────────────────
  categorization: {
    metrics: (days = 30) =>
      get<CategorizationMetricsResponse>(`${BASE}/categorization/metrics`, { days }),
    explainTransaction: (transactionId: string) =>
      get<DecisionExplainResponse>(
        `${BASE}/transactions/${encodeURIComponent(transactionId)}/categorization-explain`,
      ),
  },

  // ── Rules ────────────────────────────────────────────────────────────────────
  rules: {
    list: () => get<RuleRead[]>(`${BASE}/rules`),
    create: (body: RuleCreate) => post<RuleWriteResult>(`/rules`, body),
    update: (id: number, body: RuleUpdate) => patch<RuleWriteResult>(`/rules/${id}`, body),
    delete: (id: number) => del<RuleDeleteResult>(`/rules/${id}`),
    test: (body: RuleTestRequest) => post<RuleTestResult>(`/rules/test`, body),
  },

  // ── Reports / Builder (A10) ────────────────────────────────────────────────
  reports: {
    preview: (body: ReportPreviewRequest) =>
      post<ReportRenderResponse>(`/reports/preview`, body, { deadlineMs: READ_DEADLINE_MS }),
    exportPdf: (body: ReportPdfExportRequest) =>
      fetch(`${BASE}/reports/export`, {
        method: "POST",
        credentials: "include",
        headers: mutationHeaders(true),
        body: JSON.stringify(body),
      }).then(async (res) => {
        const requestId = captureRequestContext(res, "POST", `${BASE}/reports/export`);
        if (!res.ok) {
          handleStatus(res);
          throw await apiError(res, "POST", "/reports/export", requestId);
        }
        return res.blob();
      }),
    exportXlsx: (body: ReportXlsxExportRequest) =>
      fetch(`${BASE}/reports/export.xlsx`, {
        method: "POST",
        credentials: "include",
        headers: mutationHeaders(true),
        body: JSON.stringify(body),
      }).then(async (res) => {
        const requestId = captureRequestContext(res, "POST", `${BASE}/reports/export.xlsx`);
        if (!res.ok) {
          handleStatus(res);
          throw await apiError(res, "POST", "/reports/export.xlsx", requestId);
        }
        return res.blob();
      }),
    sharePdf: (body: ReportShareRequest) => post<ReportShareResponse>(`/reports/share`, body),
    listArchives: (params: { page?: number; page_size?: number; q?: string } = {}) =>
      get<ReportArchiveListResponse>(`${BASE}/reports/archive`, params as Record<string, unknown>),
    downloadArchivePdf: (archiveId: string) =>
      fetch(`${BASE}/reports/archive/${encodeURIComponent(archiveId)}/download`, {
        method: "GET",
        credentials: "include",
      }).then(async (res) => {
        const requestId = captureRequestContext(
          res,
          "GET",
          `${BASE}/reports/archive/${encodeURIComponent(archiveId)}/download`,
        );
        if (!res.ok) {
          handleStatus(res);
          throw await apiError(res, "GET", `/reports/archive/${archiveId}/download`, requestId);
        }
        const blob = await res.blob();
        const file_name = fileNameFromContentDisposition(
          res.headers.get("content-disposition"),
          "Balance_Report.pdf",
        );
        return { blob, file_name } as ReportArchiveDownloadResult;
      }),
    deleteArchive: (archiveId: string) => del(`/reports/archive/${encodeURIComponent(archiveId)}`),
    /** The print, served to be shown — her `Openen`: a link for a new tab, no script on the other side. */
    archiveOpenUrl: (archiveId: string) =>
      `${BASE}/reports/archive/${encodeURIComponent(archiveId)}/download?inline=true`,

    listSubscriptions: () => get<ReportSubscriptionRecord[]>(`${BASE}/reports/subscriptions`),
    createSubscription: (body: ReportSubscriptionCreatePayload) =>
      post<ReportSubscriptionRecord>(`/reports/subscriptions`, body),
    updateSubscription: (subscriptionId: string, body: ReportSubscriptionUpdatePayload) =>
      patch<ReportSubscriptionRecord>(
        `/reports/subscriptions/${encodeURIComponent(subscriptionId)}`,
        body,
      ),
    listSubscriptionDispatches: (subscriptionId: string) =>
      get<ReportSubscriptionDispatchRecord[]>(
        `${BASE}/reports/subscriptions/${encodeURIComponent(subscriptionId)}/dispatches`,
      ),
    listTemplates: () => get<ReportTemplateRecord[]>(`${BASE}/reports/templates`),
    createTemplate: (body: ReportTemplateCreatePayload) =>
      post<ReportTemplateRecord>(`/reports/templates`, body),
    updateTemplate: (templateId: string, body: ReportTemplateUpdatePayload) =>
      patch<ReportTemplateRecord>(`/reports/templates/${encodeURIComponent(templateId)}`, body),
    deleteTemplate: (templateId: string) =>
      del(`/reports/templates/${encodeURIComponent(templateId)}`),
    listTemplateVersions: (templateId: string) =>
      get<ReportTemplateVersionRecord[]>(
        `${BASE}/reports/templates/${encodeURIComponent(templateId)}/versions`,
      ),
    /** Her *Terugzetten*, which throws nothing away: the state being left gets its own resting
     *  point first, so a restore is undoable from the same list it was started in. */
    restoreTemplateVersion: (templateId: string, versionNo: number) =>
      post<ReportTemplateRecord>(
        `/reports/templates/${encodeURIComponent(templateId)}/versions/${versionNo}/restore`,
        {},
      ),
    /** The soft lock: claim, refresh, take over or give up the editing lease (her section 19). */
    claimTemplateLease: (
      templateId: string,
      body: { holder: string; takeover?: boolean; release?: boolean },
    ) =>
      post<{ holder: string | null; is_you: boolean; held_for_seconds: number }>(
        `/reports/templates/${encodeURIComponent(templateId)}/lease`,
        body,
      ),
    /** Close the editing session: snapshot whatever is stored right now (her section 19). */
    closeTemplateVersion: (templateId: string) =>
      post<ReportTemplateVersionRecord>(
        `/reports/templates/${encodeURIComponent(templateId)}/versions`,
        {},
      ),
    drilldown: (body: ReportDrilldownRequest) =>
      post<ReportDrilldownResponse>(`/reports/drilldown`, body),
  },

  // ── A statement imported twice (#847) ────────────────────────────────────────
  duplicateImport: {
    /** The stored count — never a scan on this request; `measured` false means ask again. */
    status: () => get<DoubleImportStatus>(`${BASE}/duplicate-import`),
    /** The same repair the command-line tool runs: backup first, second copies hidden. */
    repair: () => post<DoubleImportRepairResult>(`/duplicate-import/repair`, {}),
    /** Puts back exactly what the last repair hid. */
    undo: () => post<DoubleImportUndoResult>(`/duplicate-import/undo`, {}),
  },

  // ── Activity log ─────────────────────────────────────────────────────────────
  activity: {
    /** A page of the log, newest first; `offset` is where the previous page ended. */
    list: (filter: ActivityFilter, offset = 0, limit = 100) =>
      get<ActivityPage>(`${BASE}/activity`, {
        kind: filter.kind,
        date_from: filter.from,
        date_to: filter.to,
        failed: filter.failed ? "true" : undefined,
        q: filter.q?.trim() || undefined,
        limit,
        offset,
      }),
    /** What runs now, and what finished or failed in the last 24 hours (#1454). */
    recent: () => get<ActivityRecent>(`${BASE}/activity/recent`),
  },

  // ── System ───────────────────────────────────────────────────────────────────
  system: {
    config: () => get<SystemConfig>(`${BASE}/system/config`),
    updateConfig: (body: SystemConfigUpdate) =>
      fetch(`${BASE}/system/config`, {
        method: "PUT",
        credentials: "include",
        headers: { ...mutationHeaders(true) },
        body: JSON.stringify(body),
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "PUT", "/system/config");
        }
        return (await r.json()) as SystemConfig;
      }),
    uploadCert: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return fetch(`${BASE}/system/cert`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/system/cert");
        }
        return (await r.json()) as SystemConfig;
      });
    },
    version: () => get<SystemVersion>(`${BASE}/system/version`),
    health: () =>
      get<SystemHealth>(`${BASE}/system/health`, undefined, { deadlineMs: SLOW_READ_DEADLINE_MS }),
    connection: () => get<SystemConnection>(`${BASE}/system/connection`),
    integrations: () => get<IntegrationCatalog>(`${BASE}/system/integrations`),
    downloadLogpack: (lines = 300, includeFrontend = true) =>
      fetch(
        `${BASE}/system/logpack?lines=${encodeURIComponent(String(lines))}&include_frontend=${includeFrontend ? "true" : "false"}`,
        {
          method: "GET",
          credentials: "include",
        },
      ).then(async (res) => {
        if (!res.ok) {
          handleStatus(res);
          throw await fetchFailure(res, "GET", "/system/logpack");
        }
        const blob = await res.blob();
        const file_name = fileNameFromContentDisposition(
          res.headers.get("content-disposition"),
          "balance-logpack.zip",
        );
        return { blob, file_name };
      }),
    ocrHealth: () =>
      get<OcrRuntimeHealth>(`${BASE}/system/ocr/health`, undefined, {
        deadlineMs: SLOW_READ_DEADLINE_MS,
      }),
    fxRates: () =>
      get<{
        base: string;
        rates: Record<string, number>;
        updated_at: Record<string, string>;
        without_a_quote?: string[];
      }>(`${BASE}/system/fx/rates`),
    fxRefresh: () => post<{ updated: number }>(`/system/fx/refresh`),
    merchantStats: () =>
      get<{
        total_merchants: number;
        total_aliases: number;
        logos_cached: number;
        by_source: Record<string, number>;
        by_category: Record<string, number>;
        db_size_bytes: number;
      }>(`${BASE}/system/merchants/stats`),
    merchantSearch: (q: string, limit = 50) =>
      get<
        Array<{
          alias_id: number;
          search_string: string;
          alias_type: string;
          source: string;
          category_id: string;
          merchant_id: number;
          clean_name: string;
        }>
      >(`${BASE}/system/merchants/search?q=${encodeURIComponent(q)}&limit=${limit}`),
    patchMerchantAlias: (aliasId: number, categoryId: string) =>
      fetch(
        `${BASE}/system/merchants/aliases/${aliasId}?category_id=${encodeURIComponent(categoryId)}`,
        {
          method: "PATCH",
          credentials: "include",
          headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        },
      ).then(refuseUnlessOk),
    deleteMerchantAlias: (aliasId: number) =>
      fetch(`${BASE}/system/merchants/aliases/${aliasId}`, {
        method: "DELETE",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
      }).then(refuseUnlessOk),
    restart: () => post<{ accepted: boolean; detail: string }>(`/system/restart`),
    /** Behind the restore's step-up (#1959): a backup holds every table, the sign-in included. */
    downloadOnlineBackup: (currentPassword: string, totpCode: string) =>
      fetch(`${BASE}/system/backup/online`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: new URLSearchParams({ current_password: currentPassword, totp_code: totpCode }),
      }).then(async (res) => {
        if (!res.ok) {
          handleStatus(res);
          throw await fetchFailure(res, "POST", "/system/backup/online");
        }
        const blob = await res.blob();
        const file_name = fileNameFromContentDisposition(
          res.headers.get("content-disposition"),
          "balance-online-backup.db",
        );
        return { blob, file_name };
      }),
    /** Whether the backups have a recovery key, and since when (#2081); never the key. */
    recoveryKeyStatus: () => get<RecoveryKeyStatus>(`${BASE}/system/backup/recovery-key`),
    /** A new recovery key behind the password and the current code, returned this once (#2081); a
        refused one answers 403, since a 401 here would read as an ended session. */
    makeRecoveryKey: (currentPassword: string, totpCode: string) =>
      fetch(`${BASE}/system/backup/recovery-key`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: new URLSearchParams({ current_password: currentPassword, totp_code: totpCode }),
      }).then(async (res) => {
        if (!res.ok) {
          handleStatus(res);
          throw await fetchFailure(res, "POST", "/system/backup/recovery-key");
        }
        return (await res.json()) as RecoveryKeyMade;
      }),
    exportDataUrl: () => `${BASE}/system/export/data`,
    /** A cloud tenant's erase request (#2208): 404 on a self-hosted box. */
    eraseRequest: () => get<EraseRequest>(`${BASE}/cloud/erase-request`),
    /** Behind the password and the current code; a refused one answers 403, as the backup's. */
    requestErase: (currentPassword: string, totpCode: string) =>
      fetch(`${BASE}/cloud/erase-request`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: new URLSearchParams({ current_password: currentPassword, totp_code: totpCode }),
      }).then(async (res) => {
        if (!res.ok) {
          handleStatus(res);
          throw await fetchFailure(res, "POST", "/cloud/erase-request");
        }
        return (await res.json()) as EraseRequest;
      }),
    /** Behind the password and the current code (#1759); a refused one answers 403, since a 401
        here would read as an ended session. */
    restore: (file: File, currentPassword: string, totpCode: string, recoveryKey = "") => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("current_password", currentPassword);
      fd.append("totp_code", totpCode);
      // A copy of another server, or the off-site copy, opens with its recovery key (#2081).
      if (recoveryKey.trim()) fd.append("recovery_key", recoveryKey.trim());
      return fetch(`${BASE}/system/restore`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", "/system/restore");
        }
        return (await r.json()) as {
          accepted: boolean;
          detail: string;
          pre_restore_backup: string;
          restored_version: string | null;
        };
      });
    },
    updateCheck: () =>
      get<UpdateCheckResponse>(`${BASE}/system/update/check`, undefined, {
        deadlineMs: SLOW_READ_DEADLINE_MS,
      }),
    updateStatus: () => get<UpdateStatusResponse>(`${BASE}/system/update/status`),
    applyUpdate: () => post<{ accepted: boolean; detail: string }>(`/system/update/apply`),
  },

  // ── Dashboard ─────────────────────────────────────────────────────────────────
  dashboard: {
    summary: (filter: DashboardPeriodFilter = {}, compare?: string) =>
      get<DashboardSummary>(`${BASE}/dashboard/summary`, {
        ...filter,
        ...(compare ? { compare } : {}),
      } as Record<string, unknown>),
    cashflow: (filter: DashboardPeriodFilter = {}) =>
      get<CashflowPoint[]>(`${BASE}/dashboard/cashflow`, filter as Record<string, unknown>),
    /** The first whole month per scope (#1744): the server's rule of #1538, read and not applied. */
    firstWholeMonth: () => get<FirstWholeMonth>(`${BASE}/dashboard/first-whole-month`),
    categories: (filter: DashboardPeriodFilter = {}) =>
      get<CategoryBreakdownResponse>(
        `${BASE}/dashboard/categories`,
        filter as Record<string, unknown>,
      ),
    financialHealth: (filter: DashboardPeriodFilter = {}) =>
      get<FinancialHealthResponse>(
        `${BASE}/dashboard/financial-health`,
        filter as Record<string, unknown>,
      ),
    salaryPeriods: (count = 24) =>
      get<SalaryPeriod[]>(`${BASE}/dashboard/salary-periods`, { count }),
    salaryDetection: () => get<SalaryDetection>(`${BASE}/dashboard/salary-detection`),
    recurring: () => get<RecurringExpense[]>(`${BASE}/dashboard/recurring`),
    /** The income-side sibling (#405): recurring credits, largest monthly equivalent first. */
    recurringIncome: () => get<RecurringIncome[]>(`${BASE}/dashboard/recurring-income`),
    setRecurringOverride: (keyKind: string, keyValue: string, tab: string) =>
      fetch(
        `${BASE}/dashboard/recurring/overrides/${encodeURIComponent(keyKind)}/${encodeURIComponent(keyValue)}?tab=${encodeURIComponent(tab)}`,
        {
          method: "PUT",
          credentials: "include",
          headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        },
      ).then(async (r) => {
        if (!r.ok && r.status !== 204) {
          handleStatus(r);
          throw await fetchFailure(r, "PUT", "/forecast/recurring-override");
        }
      }),
    deleteRecurringOverride: (keyKind: string, keyValue: string) =>
      del(
        `/dashboard/recurring/overrides/${encodeURIComponent(keyKind)}/${encodeURIComponent(keyValue)}`,
      ),
    // What the reader says a loan payment was (#2953); null lets Balance read it again.
    markLoanPayment: (transactionId: string, mark: LoanPaymentMark | null) =>
      put<LoanPaymentMarkRead>(
        `/dashboard/recurring/loan-payments/${encodeURIComponent(transactionId)}`,
        { mark },
      ),
    // Whether bills told apart under one payee are one bill (#2991); null asks again.
    chooseRecurringDuplicate: (
      duplicate: Pick<RecurringDuplicate, "key_kind" | "key_value" | "streams">,
      choice: RecurringDuplicateChoice | null,
    ) =>
      put<RecurringDuplicateChoiceRead>("/dashboard/recurring/duplicates", {
        key_kind: duplicate.key_kind,
        key_value: duplicate.key_value,
        streams: duplicate.streams,
        choice,
      }),
    pinRecurring: (body: {
      tab: string;
      label?: string;
      counterparty_iban?: string;
      counterparty_name?: string;
    }) => post<void>("/dashboard/recurring/pin", body),
    upsertSubscriptionProfile: (
      keyKind: string,
      keyValue: string,
      body: SubscriptionProfileUpsert,
    ) =>
      put<SubscriptionProfile>(
        `/dashboard/subscriptions/profiles/${encodeURIComponent(keyKind)}/${encodeURIComponent(keyValue)}`,
        body,
      ),
    deleteSubscriptionProfile: (keyKind: string, keyValue: string) =>
      del(
        `/dashboard/subscriptions/profiles/${encodeURIComponent(keyKind)}/${encodeURIComponent(keyValue)}`,
      ),
    alerts: () => get<DashboardAlert[]>(`${BASE}/dashboard/alerts`),
    acknowledgeAlert: (alertId: string, fingerprint: string) =>
      post<void>(`/dashboard/alerts/${encodeURIComponent(alertId)}/ack`, { fingerprint }),
    multiCategoryTrend: (year: number) =>
      get<CategoryTrendMultiItem[]>(`${BASE}/dashboard/multi-category-trend`, { year }),
    insights: () => get<DashboardInsight[]>(`${BASE}/dashboard/insights`),
    forecast: () => get<MonthForecast>(`${BASE}/dashboard/forecast`),
    safeToSpend: () => get<SafeToSpend>(`${BASE}/dashboard/safe-to-spend`),
    currencyExposure: () => get<CurrencyExposure[]>(`${BASE}/dashboard/currency-exposure`),
    annual: (year: number) => get<AnnualReport>(`${BASE}/dashboard/annual`, { year }),
    savingsGoals: () => get<SavingsGoal[]>(`${BASE}/dashboard/savings-goals`),
    incomeSources: (filter: DashboardPeriodFilter = {}) =>
      get<IncomeSource[]>(`${BASE}/dashboard/income-sources`, filter as Record<string, unknown>),
    dailySpend: (filter: DashboardPeriodFilter = {}) =>
      get<DailySpendResponse>(`${BASE}/dashboard/daily-spend`, filter as Record<string, unknown>),
    netWorthHistory: (params: { from_date?: string; to_date?: string } = {}) =>
      get<NetWorthHistoryPoint[]>(
        `${BASE}/dashboard/net-worth-history`,
        params as Record<string, unknown>,
      ),
    netWorthEntries: (params: { from_date: string; to_date?: string }) =>
      get<NetWorthEntry[]>(
        `${BASE}/dashboard/net-worth-entries`,
        params as Record<string, unknown>,
      ),
    categoryTrend: (category_id: string, year: number) =>
      get<CategoryTrendMonth[]>(`${BASE}/dashboard/category-trend`, { category_id, year }),
  },

  // ── Assistant (F1) ────────────────────────────────────────────────────────────
  assistant: {
    ask: (question: string, locale: string) =>
      post<AssistantAnswer>(`/assistant/ask`, { question, locale }),
    chat: (messages: ChatMessage[], locale: string, conversationId?: string | null) =>
      post<AssistantChatResponse>(`/assistant/chat`, {
        messages,
        locale,
        conversation_id: conversationId ?? null,
      }),
    chatStream: async (
      messages: ChatMessage[],
      locale: string,
      handlers: {
        onToken: (text: string) => void;
        onActions: (actions: ProposedAction[]) => void;
        onAnswer: (answer: AssistantAnswer) => void;
        onDone: (source: string) => void;
        onConversation?: (id: string) => void;
        onFollowups?: (followups: string[]) => void;
      },
      conversationId?: string | null,
      signal?: AbortSignal,
    ): Promise<void> => {
      const res = await fetch(`${BASE}/assistant/chat/stream`, {
        method: "POST",
        credentials: "include",
        headers: mutationHeaders(true),
        body: JSON.stringify({ messages, locale, conversation_id: conversationId ?? null }),
        signal,
      });
      if (!res.ok || !res.body) {
        handleStatus(res);
        throw await fetchFailure(res, "POST", "/assistant/chat/stream");
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop() ?? "";
        for (const frame of frames) {
          const dataLine = frame.split("\n").find((l) => l.startsWith("data: "));
          if (!dataLine) continue;
          let evt: {
            type: string;
            text?: string;
            actions?: ProposedAction[];
            answer?: AssistantAnswer;
            source?: string;
            id?: string;
            followups?: string[];
          };
          try {
            evt = JSON.parse(dataLine.slice(6));
          } catch {
            continue;
          }
          if (evt.type === "token" && evt.text) handlers.onToken(evt.text);
          else if (evt.type === "actions" && evt.actions) handlers.onActions(evt.actions);
          else if (evt.type === "answer" && evt.answer) handlers.onAnswer(evt.answer);
          else if (evt.type === "followups" && evt.followups) handlers.onFollowups?.(evt.followups);
          else if (evt.type === "done") handlers.onDone(evt.source ?? "llm");
          else if (evt.type === "conversation" && evt.id) handlers.onConversation?.(evt.id);
        }
      }
    },
    conversations: () => get<AssistantConversationSummary[]>(`${BASE}/assistant/conversations`),
    conversation: (id: string) =>
      get<AssistantConversationDetail>(`${BASE}/assistant/conversations/${id}`),
    deleteConversation: (id: string) => del(`/assistant/conversations/${id}`),
    // An AI provider writes the prose when one is configured; its client bounds the wait.
    digest: (period: string, locale: string) =>
      get<AssistantDigest>(`${BASE}/assistant/digest`, { period, locale }, { deadlineMs: null }),
    memory: () => get<AssistantMemoryItem[]>(`${BASE}/assistant/memory`),
    addMemory: (content: string) => post<AssistantMemoryItem>(`/assistant/memory`, { content }),
    updateMemory: (id: string, content: string) =>
      patch<AssistantMemoryItem>(`/assistant/memory/${id}`, { content }),
    deleteMemory: (id: string) => del(`/assistant/memory/${id}`),
    act: (kind: string, params: Record<string, string | number>) =>
      post<AssistantActResult>(`/assistant/act`, { kind, params }),
    test: () => post<AssistantTestResult>(`/assistant/test`, {}),
    models: (provider: string, apiKey?: string) =>
      post<AssistantModelsResponse>(`/assistant/models`, { provider, api_key: apiKey ?? null }),
    suggestions: () => get<AssistantSuggestion[]>(`${BASE}/assistant/suggestions`),
    status: () => get<AssistantStatus>(`${BASE}/assistant/status`),
    /** "Why?" under a finding on Insights. The server recomputes the finding from the month and its
     *  number, so no figure the page shows is sent back; refused unless Insights with AI is on. */
    insightWhy: ({ month, number, locale }: { month: string; number: 1 | 2 | 3; locale: string }) =>
      post<{ text: string }>(`/assistant/insight-why`, { month, number, locale }),
  },

  // ── Insights ──────────────────────────────────────────────────────────────────────
  insights: {
    /** One calendar month of the page: the running month when `m` is omitted, and a month outside
     *  the ledger's range clamped to it. */
    month: (m?: string) => get<InsightsMonth>(`${BASE}/insights/month`, { m }),
    /** One view of the table "Where your money goes" (#1663): `end` is the window's last year,
     *  or the year shown in the month lens; omitted, the latest. */
    years: (lens: InsightsYearsLens, end?: number) =>
      get<InsightsYears>(`${BASE}/insights/years`, { lens, end }),
    /** "How it shifts" (#1664) for two years; omitted, the server's default pair. Null without two
     *  years to compare. */
    slope: (fromYear?: number, toYear?: number) =>
      get<InsightsYearsSlope | null>(`${BASE}/insights/slope`, {
        from_year: fromYear,
        to_year: toYear,
      }),
  },

  // ── Milestones ────────────────────────────────────────────────────────────────
  // ── Reader preferences ────────────────────────────────────────────────────────
  // The choices that belong to the reader rather than to one browser. `read` returns the WHOLE
  // set in one request: eight round trips before the board can be laid out would put back the
  // split second the layout is wrong, which is the thing this exists to remove.
  preferences: {
    read: () => get<{ items: Record<string, string> }>(`${BASE}/preferences`),
    write: (key: string, value: string) =>
      put<{ items: Record<string, string> }>(`/preferences/${encodeURIComponent(key)}`, { value }),
  },

  // ── The installation's country and timezone (#1799) ─────────────────────────────
  region: {
    read: () => get<InstallationRegion>(`${BASE}/region`),
    options: () => get<RegionOptions>(`${BASE}/region/options`),
    write: (body: RegionWrite) => put<InstallationRegion>(`/region`, body),
  },

  milestones: {
    list: () => get<NetWorthMilestone[]>(`${BASE}/milestones`),
    create: (body: MilestoneCreate) => post<NetWorthMilestone>(`/milestones`, body),
    delete: (id: number) => del(`/milestones/${id}`),
  },

  // ── Investments ───────────────────────────────────────────────────────────────
  investments: {
    list: (includeInactive = false) =>
      get<Investment[]>(`${BASE}/investments`, { include_inactive: includeInactive }),
    summary: () => get<InvestmentSummary>(`${BASE}/investments/summary`),
    create: (body: InvestmentCreate) => post<Investment>(`/investments`, body),
    update: (id: string, body: InvestmentUpdate) => patch<Investment>(`/investments/${id}`, body),
    delete: (id: string) => del(`/investments/${id}`),
    listSnapshots: (id: string) => get<InvestmentSnapshot[]>(`${BASE}/investments/${id}/snapshots`),
    addSnapshot: (id: string, body: { snapshot_date: string; value: number }) =>
      post<InvestmentSnapshot>(`/investments/${id}/snapshots`, body),
    /* One snapshot corrected in place, or removed, the rest kept (#1089). */
    updateSnapshot: (
      id: string,
      snapshotId: string,
      body: { snapshot_date?: string; value?: number },
    ) => patch<InvestmentSnapshot>(`/investments/${id}/snapshots/${snapshotId}`, body),
    deleteSnapshot: (id: string, snapshotId: string) =>
      del(`/investments/${id}/snapshots/${snapshotId}`),
    upoImport: (id: string, file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return fetch(`${BASE}/investments/${id}/upo-import`, {
        method: "POST",
        credentials: "include",
        headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
        body: fd,
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "POST", `/investments/${id}/upo-import`);
        }
        // The snapshots the file wrote, one per row (#1641): it was typed as two counts it never
        // carried, and the line that added them read "NaN".
        return (await r.json()) as InvestmentSnapshot[];
      });
    },
  },

  // ── Manual assets & liabilities (F7) ──────────────────────────────────────────
  assets: {
    list: (includeInactive = false) =>
      get<ManualAsset[]>(`${BASE}/assets`, { include_inactive: includeInactive }),
    summary: () => get<ManualAssetSummary>(`${BASE}/assets/summary`),
    create: (body: ManualAssetCreate) => post<ManualAsset>(`/assets`, body),
    update: (id: string, body: ManualAssetUpdate) => patch<ManualAsset>(`/assets/${id}`, body),
    delete: (id: string) => del(`/assets/${id}`),
    listValuations: (id: string) => get<ManualAssetValuation[]>(`${BASE}/assets/${id}/valuations`),
    /** The bookings that could be the money a debt brought in (#604): the step after saving one. */
    incomingCandidates: (id: string) =>
      get<IncomingCandidate[]>(`${BASE}/assets/${encodeURIComponent(id)}/incoming-candidates`),
    addValuation: (id: string, body: { as_of: string; value: number }) =>
      post<ManualAssetValuation>(`/assets/${id}/valuations`, body),
    /* One valuation corrected in place, or removed, the rest kept (#1089). */
    updateValuation: (id: string, valuationId: string, body: { as_of?: string; value?: number }) =>
      patch<ManualAssetValuation>(`/assets/${id}/valuations/${valuationId}`, body),
    deleteValuation: (id: string, valuationId: string) =>
      del(`/assets/${id}/valuations/${valuationId}`),
  },

  // ── Crypto-wallets (K1) ───────────────────────────────────────────────────────
  crypto: {
    // The switched-off wallets too (#2825, INV-3): the settings list draws their Off pill and
    // Switch back on, and the route answers active wallets only without the flag.
    list: () => get<CryptoWallet[]>(`${BASE}/crypto/wallets?include_inactive=true`),
    create: (body: CryptoWalletCreate) => post<CryptoWallet>(`/crypto/wallets`, body),
    update: (id: string, body: CryptoWalletUpdate) =>
      patch<CryptoWallet>(`/crypto/wallets/${id}`, body),
    delete: (id: string) => del(`/crypto/wallets/${id}`),
    sync: (id: string) => post<CryptoWallet>(`/crypto/wallets/${id}/sync`, {}),
  },

  // ── API Keys ──────────────────────────────────────────────────────────────────
  apiKeys: {
    list: () => get<ApiKeyRead[]>(`${BASE}/apikeys`),
    create: (body: ApiKeyCreate) => post<ApiKeyCreated>(`/apikeys`, body),
    delete: (id: number) => del(`/apikeys/${id}`),
  },

  // ── Notifications / Web Push (X8) ─────────────────────────────────────────────
  notifications: {
    getVapidKey: () => get<{ key: string; enabled: string }>(`${BASE}/notifications/vapid-key`),
    listPresets: () => get<NotificationPresetRead[]>(`${BASE}/notifications/presets`),
    subscribe: (body: {
      endpoint: string;
      keys: Record<string, string>;
      user_agent?: string;
      triggers?: string;
    }) => post<PushSubscriptionRead>(`/notifications/subscribe`, body),
    unsubscribe: (endpoint: string) => {
      return fetch(`${BASE}/notifications/subscribe`, {
        method: "DELETE",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        },
        body: JSON.stringify({ endpoint }),
      }).then(async (r) => {
        if (!r.ok && r.status !== 204) {
          handleStatus(r);
          throw await fetchFailure(r, "DELETE", "/notifications/subscribe");
        }
      });
    },
    listSubscriptions: () => get<PushSubscriptionRead[]>(`${BASE}/notifications/subscriptions`),
    updateTriggers: (id: number, triggers: string) =>
      fetch(`${BASE}/notifications/subscriptions/${id}`, {
        method: "PATCH",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
        },
        body: JSON.stringify({ triggers }),
      }).then(async (r) => {
        if (!r.ok) {
          handleStatus(r);
          throw await fetchFailure(r, "PATCH", `/notifications/subscriptions/${id}`);
        }
        return r.json() as Promise<PushSubscriptionRead>;
      }),
    listChannels: () => get<NotificationChannelRead[]>(`${BASE}/notifications/channels`),
    createChannel: (body: NotificationChannelCreate) =>
      post<NotificationChannelRead>(`/notifications/channels`, body),
    updateChannel: (id: number, body: NotificationChannelUpdate) =>
      patch<NotificationChannelRead>(`/notifications/channels/${id}`, body),
    applyChannelPreset: (id: number, preset_id: string) =>
      post<NotificationChannelRead>(`/notifications/channels/${id}/apply-preset`, { preset_id }),
    deleteChannel: (id: number) => del(`/notifications/channels/${id}`),
    testChannel: (id: number) =>
      post<{ status: string; channel_id: number }>(`/notifications/channels/${id}/test`),
    testPush: () =>
      post<{ status: string; sent: number; total: number }>(`/notifications/push/test`),
  },
};
