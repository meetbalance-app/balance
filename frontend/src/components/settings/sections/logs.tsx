"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, FileText, Search } from "lucide-react";
import { useActivityLog, useDownloadLogpack, useSystemConfig } from "@/hooks/use-api";
import { SectionCard, SettingsIntroBand } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { useT } from "@/lib/i18n/context";
import {
  ACTIVITY_KINDS,
  type ActivityEvent,
  type ActivityFilter,
  type ActivityKind,
} from "@/lib/types";
import { cn, formatBytes, formatCount, formatDate, formatTimeOfDay, toIsoDate } from "@/lib/utils";
import { SettingsHelp } from "../settings-help";
import { DateRangeInput, type DateRange } from "@/components/ui/date-range-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { installationToday, instantIsoDate } from "@/lib/dates";

/**
 * THE ACTIVITY LOG — one row per thing that happened. The owner's ruling of 19 September 2026
 * ("een echt logboek, geen onzin erin, geen accesslog") and the designer's panel 39 of the same
 * day. This topic used to show the last two hundred lines of the backend's journal, and measured
 * on the owner's install 9,246 of the 9,344 lines a day were access-log noise: not too long a
 * log, the wrong log. The journal moved to Systeem as a block under the version (panel 21 is
 * superseded and says so itself); this screen answers "what happened".
 *
 * HER ROW: four columns on 964 — kind mark 88 · time 112 · event 232 · detail the rest, gap 16.
 * The kind mark is a quiet text column in the micro-label: nine kinds times a coloured pill per
 * line turns a log into a legend you have to learn first. The time is today's hour, or the day
 * and the hour before that, tabular so the column stands still, and there are no day headings —
 * the time says it already, and a heading per day triples the height of a busy week.
 *
 * LOUD ONLY WHAT FAILED: mark and event in `--c-danger`, the event at 500, the detail one shade
 * darker because that is the sentence you then have to read. No ground, no border, no icon. That
 * holds for a refused login and, for the same reason, for a failed sync and an aborted import.
 *
 * HER FILTERS (second version of panel 39, the same day): four controls side by side, left-aligned,
 * all 36 high — a search field 236×36, "Alle soorten", a DATE RANGE and "Alleen mislukkingen" as
 * a checkbox. They filter the same list and so belong together; a switch off on the right reads
 * as a setting OF the screen rather than a filter ON it. Not a month list: "wat gebeurde er rond
 * 3 september" cannot be asked of a month. The field shows the range in full (1 – 19 sep 2026)
 * and opens a calendar — two clicks for start and end, the same day twice for one day, with
 * today / 7 days / 30 days / all as quiet quick picks.
 *
 * PAGES, not "more": a list that only grows cannot be found again at this volume; with pages the
 * pager stays where it is and you can go back to where you were. THE OWNER'S THREE CHANGES of the
 * same afternoon, over her drawing: the pager stands at the TOP of the list, a page is
 * twenty-five, and the kind and the date range stand on the far right of the filter row with the
 * search and the failures checkbox on the left — the two that narrow the words, then the two that
 * narrow the set.
 *
 * ONE LOG, NOT TWO — the owner: "wat 2 logboeken slaat nergens op". The backend's own journal is
 * the tenth kind, `journal`, chosen by name in the kind select and never part of "Alle soorten":
 * on his box it ran to nine thousand lines a day, and a default list carrying them would be the
 * wrong log again. Its rows read the level as the event and the line as the detail; its ZIP — the
 * diagnostics bundle — sits in the topic's action slot beside Refresh.
 */

const ALL = "__all__";
const PAGE = 25;

/**
 * The event column: `<kind>.<what>` from the wire → the key of its short sentence. A plain map
 * rather than a template so a typo is a missing key here and not a bare `settings.activity.…`
 * on the screen. `rule.switched` reads as two events because the reader asks "was it turned on
 * or off", and the row's `active` flag is what says so.
 */
const EVENT_KEYS: Record<string, string> = {
  "access.login": "settings.activity.event.accessLogin",
  "access.refused": "settings.activity.event.accessRefused",
  "access.setup": "settings.activity.event.accessSetup",
  "access.password_changed": "settings.activity.event.accessPasswordChanged",
  "access.password_reset": "settings.activity.event.accessPasswordReset",
  "access.password_reset_full": "settings.activity.event.accessPasswordResetFull",
  "access.reset_link_issued": "settings.activity.event.accessResetLinkIssued",
  "access.reset_links_revoked": "settings.activity.event.accessResetLinksRevoked",
  "access.passkey_added": "settings.activity.event.accessPasskeyAdded",
  "access.passkey_deleted": "settings.activity.event.accessPasskeyDeleted",
  "access.passkeys_deleted": "settings.activity.event.accessPasskeysDeleted",
  "access.logout_all": "settings.activity.event.accessLogoutAll",
  "access.recovery_codes": "settings.activity.event.accessRecoveryCodes",
  "access.recovery_key": "settings.activity.event.accessRecoveryKey",
  "access.totp_reenroll_begun": "settings.activity.event.accessTotpReenrollBegun",
  "access.totp_reenrolled": "settings.activity.event.accessTotpReenrolled",
  "access.api_key_created": "settings.activity.event.accessApiKeyCreated",
  "access.api_key_deleted": "settings.activity.event.accessApiKeyDeleted",
  "access.setup_refused": "settings.activity.event.accessSetupRefused",
  "access.password_change_refused": "settings.activity.event.accessPasswordChangeRefused",
  "access.password_reset_refused": "settings.activity.event.accessPasswordResetRefused",
  "access.passkey_add_refused": "settings.activity.event.accessPasskeyAddRefused",
  "access.passkey_delete_refused": "settings.activity.event.accessPasskeyDeleteRefused",
  "access.passkeys_delete_refused": "settings.activity.event.accessPasskeysDeleteRefused",
  "access.passkey_unlock_refused": "settings.activity.event.accessPasskeyUnlockRefused",
  "access.logout_all_refused": "settings.activity.event.accessLogoutAllRefused",
  "access.recovery_codes_refused": "settings.activity.event.accessRecoveryCodesRefused",
  "access.recovery_key_refused": "settings.activity.event.accessRecoveryKeyRefused",
  "access.totp_reenroll_refused": "settings.activity.event.accessTotpReenrollRefused",
  "access.api_key_create_refused": "settings.activity.event.accessApiKeyCreateRefused",
  "access.backup_refused": "settings.activity.event.accessBackupRefused",
  "access.restore_refused": "settings.activity.event.accessRestoreRefused",
  "access.erase_requested": "settings.activity.event.accessEraseRequested",
  "access.erase_request_refused": "settings.activity.event.accessEraseRequestRefused",
  "access.other": "settings.activity.event.accessOther",
  "sync.ran": "settings.activity.event.syncRan",
  "sync.failed": "settings.activity.event.syncFailed",
  "import.committed": "settings.activity.event.importCommitted",
  "import.failed": "settings.activity.event.importFailed",
  "import.double_repaired": "settings.activity.event.importDoubleRepaired",
  "import.double_repair_undone": "settings.activity.event.importDoubleRepairUndone",
  "rule.created": "settings.activity.event.ruleCreated",
  "rule.updated": "settings.activity.event.ruleUpdated",
  "rule.switched": "settings.activity.event.ruleSwitchedOn",
  "rule.deleted": "settings.activity.event.ruleDeleted",
  "rule.restored": "settings.activity.event.ruleRestored",
  "rule.withdrawn": "settings.activity.event.ruleWithdrawn",
  "category.created": "settings.activity.event.categoryCreated",
  "category.renamed": "settings.activity.event.categoryRenamed",
  "category.changed": "settings.activity.event.categoryChanged",
  "category.archived": "settings.activity.event.categoryArchived",
  "category.restored": "settings.activity.event.categoryRestored",
  "category.deleted": "settings.activity.event.categoryDeleted",
  "category.rematched": "settings.activity.event.categoryRematched",
  "category.resorted": "settings.activity.event.categoryResorted",
  "category.reset": "settings.activity.event.categoryReset",
  "category.not_remembered": "settings.activity.event.categoryNotRemembered",
  "receipt.uploaded": "settings.activity.event.receiptUploaded",
  "receipt.linked": "settings.activity.event.receiptLinked",
  "receipt.deleted": "settings.activity.event.receiptDeleted",
  "backup.downloaded": "settings.activity.event.backupDownloaded",
  "backup.restored": "settings.activity.event.backupRestored",
  "update.started": "settings.activity.event.updateStarted",
  "update.months_closed": "settings.activity.event.updateMonthsClosed",
  "setting.changed": "settings.activity.event.settingChanged",
  "waitlist.viewed": "settings.activity.event.waitlistViewed",
  "waitlist.searched": "settings.activity.event.waitlistSearched",
  "waitlist.exported": "settings.activity.event.waitlistExported",
  "waitlist.deleted": "settings.activity.event.waitlistDeleted",
  "waitlist.launch_mailed": "settings.activity.event.waitlistLaunchMailed",
  "journal.error": "settings.activity.event.journalError",
  "journal.warning": "settings.activity.event.journalWarning",
  "journal.info": "settings.activity.event.journalInfo",
};

const KIND_KEYS: Record<ActivityKind, string> = {
  access: "settings.activity.kind.access",
  sync: "settings.activity.kind.sync",
  import: "settings.activity.kind.import",
  rule: "settings.activity.kind.rule",
  category: "settings.activity.kind.category",
  receipt: "settings.activity.kind.receipt",
  backup: "settings.activity.kind.backup",
  update: "settings.activity.kind.update",
  setting: "settings.activity.kind.setting",
  waitlist: "settings.activity.kind.waitlist",
  journal: "settings.activity.kind.journal",
};

/** The way in, as `login_audit` names it → the reader's word for it. */
const METHOD_KEYS: Record<string, string> = {
  login_password: "settings.activity.method.password",
  login_totp: "settings.activity.method.totp",
  login_passkey: "settings.activity.method.passkey",
  login_recovery: "settings.activity.method.recovery",
  totp_reenroll_recovery: "settings.activity.method.recovery",
};

/** A rule's field, as the API names it → the word the rules screen already uses for it. */
const FIELD_KEYS: Record<string, string> = {
  description: "settings.activity.field.description",
  counterparty_name: "settings.activity.field.counterparty",
  counterparty_iban: "settings.activity.field.iban",
};

/**
 * The browser out of a user agent, for the access rows — "Firefox", never the 120-character
 * string. The families are tested in the order that disambiguates them: Edge and Chrome both
 * say "Chrome", Chrome and Safari both say "Safari". Anything else is shown as its first word,
 * which is what `curl/8.5.0` and a script's own name reduce to.
 * @internal Test seam (#1560): activity-log-one-row-per-thing.test.tsx names the families alone.
 */
export function browserFamily(agent: string | null | undefined): string | null {
  if (!agent) return null;
  if (/Edg\//.test(agent)) return "Edge";
  if (/OPR\//.test(agent)) return "Opera";
  if (/Firefox\//.test(agent)) return "Firefox";
  if (/Chrome\//.test(agent)) return "Chrome";
  if (/Safari\//.test(agent)) return "Safari";
  const first = agent.split(/[\s/]/)[0];
  return first ? first.slice(0, 24) : null;
}

const str = (v: unknown): string => (v == null ? "" : String(v));
const num = (v: unknown): number => (typeof v === "number" ? v : Number(v) || 0);

export function LogsSection() {
  const t = useT();
  const now = useMemo(() => installationToday(), []);
  const today = toIsoDate(now);

  const [q, setQ] = useState("");
  const [kind, setKind] = useState<string>(ALL);
  /* THE RANGE STARTS EMPTY and takes its default from the log's own span once that is known:
     the owner (19 September 2026) bounded the picker to the days the log covers, and the drawn
     default — this month so far, "1 – 19 sep 2026" — is clamped to those days. */
  const [range, setRange] = useState<DateRange | null>(null);
  const [failedOnly, setFailedOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const { mutateAsync: downloadLogpack, isPending: downloadingLogpack } = useDownloadLogpack();
  // The diagnostics ZIP reads the service journal: the hosting side's on a cloud tenant (#2208).
  const cloud = useSystemConfig().data?.deployment === "cloud";

  /* TWO ONE-ROW QUESTIONS BESIDE THE LIST, both about the whole window and not the filter: how
     many rows there are at all, which is what tells a fresh install from a filter with no hits
     (her two empty states) and carries the span the picker is bounded to; and how many of them
     failed, which is the topic's state. */
  const whole = useActivityLog({}, 1, 1);
  const failures = useActivityLog({ failed: true }, 1, 1);

  const spanFrom = whole.data?.span_from ?? today;
  const spanTo = whole.data?.span_to ?? today;
  const monthStart = toIsoDate(new Date(now.getFullYear(), now.getMonth(), 1));
  const effectiveRange: DateRange = range ?? {
    from: monthStart > spanFrom ? (monthStart > spanTo ? spanFrom : monthStart) : spanFrom,
    to: spanTo,
  };

  const filter: ActivityFilter = useMemo(
    () => ({
      q: q.trim() || undefined,
      kind: kind === ALL ? undefined : (kind as ActivityKind),
      from: effectiveRange.from,
      to: effectiveRange.to,
      failed: failedOnly || undefined,
    }),
    [q, kind, effectiveRange.from, effectiveRange.to, failedOnly],
  );
  /* A new filter starts at page one: page 7 of a question that has two pages is nothing. */
  const setFilterAnd =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };

  /* The list waits for the span: a first request without the default range and a second with it
     would be two answers to one opening. */
  const log = useActivityLog(filter, page, PAGE, whole.data !== undefined);

  const rows = log.data?.items ?? [];
  const total = log.data?.total ?? 0;
  const retentionDays = log.data?.retention_days ?? whole.data?.retention_days ?? 30;
  const wholeTotal = whole.data?.total;
  const failedTotal = failures.data?.total;
  const pageCount = Math.max(1, Math.ceil(total / PAGE));

  /* THE STATE IN THE HEADING: how many things failed in the window, and how big the window is.
     The retention figure stands in the foot AND here — her panel: "het getal staat in de voet én
     in de stand". Thirty days is the owner's number (19 September 2026): "30 dagen is voldoende". */
  useSettingsTopicState(
    wholeTotal === undefined || failedTotal === undefined
      ? null
      : {
          badge:
            failedTotal > 0
              ? t("settings.activity.stateFailedBadge", { count: failedTotal })
              : t("settings.activity.stateNoneFailedBadge"),
          line: t("settings.activity.stateLine", {
            events: t("settings.activity.eventsCount", { count: wholeTotal }),
            days: retentionDays,
          }),
          tone: failedTotal > 0 ? "error" : undefined,
        },
  );

  /**
   * The detail column, one sentence per event out of the facts the row carries. Counts go
   * through `count` so the plural sibling is picked; names and file names are the reader's own
   * words and are shown as they are. Nothing here is an amount: the backend never writes one.
   */
  const detailOf = (row: ActivityEvent): string => {
    const d = row.detail ?? {};
    const parts: string[] = [];
    // Every access event carries the same facts, so one case reads them all (#1961).
    switch (row.kind === "access" ? "access" : row.event) {
      case "access": {
        // The way in where it is the point: what a refused attempt tried, and a passkey or a spent
        // recovery code (#2146). A sign-in with password and code names none: the line says it.
        const method = METHOD_KEYS[str(d.method)];
        if (method) parts.push(t(method));
        if (d.ip) parts.push(str(d.ip));
        const family = browserFamily(str(d.agent));
        if (family) parts.push(family);
        break;
      }
      case "sync.ran":
      case "sync.failed": {
        if (d.error) parts.push(str(d.error));
        if (d.accounts != null)
          parts.push(t("settings.activity.detail.accounts", { count: num(d.accounts) }));
        if (d.transactions != null) {
          parts.push(t("settings.activity.detail.newTransactions", { count: num(d.transactions) }));
        }
        // Rows the run hid as a second copy of a booking an import already wrote (#1455).
        const marked = num(d.marked_duplicate);
        if (marked > 0)
          parts.push(t("settings.activity.detail.markedDuplicate", { count: marked }));
        if (d.scheduled === true) parts.push(t("settings.activity.detail.scheduled"));
        break;
      }
      case "import.committed": {
        if (d.filename) parts.push(str(d.filename));
        parts.push(t("settings.activity.detail.rows", { count: num(d.imported) }));
        const skipped = num(d.duplicates) + num(d.skipped) + num(d.already);
        if (skipped > 0) parts.push(t("settings.activity.detail.skipped", { count: skipped }));
        // Rows written and hidden as a second copy of a row from another source (#1455).
        const marked = num(d.marked_duplicate);
        if (marked > 0)
          parts.push(t("settings.activity.detail.markedDuplicate", { count: marked }));
        break;
      }
      // The file and why it failed (#1541): an import is a task on the server, and its failure
      // is written down so it outlives the tab that started it.
      case "import.failed": {
        if (d.filename) parts.push(str(d.filename));
        if (d.error) parts.push(str(d.error));
        break;
      }
      case "import.double_repaired": {
        parts.push(t("settings.activity.detail.rows", { count: num(d.hidden) }));
        break;
      }
      case "import.double_repair_undone": {
        parts.push(t("settings.activity.detail.rows", { count: num(d.restored) }));
        break;
      }
      case "rule.created":
      case "rule.updated":
      case "rule.switched":
      case "rule.deleted":
      case "rule.restored":
      case "rule.withdrawn": {
        const field = FIELD_KEYS[str(d.field)];
        parts.push(
          field
            ? t("settings.activity.detail.patternOnField", {
                pattern: str(d.pattern),
                field: t(field),
              })
            : str(d.pattern),
        );
        // A shipped rule put back moved nothing yet (#1889): its row leads to the rule instead; one
        // taken out with the country (#1925) carries no count.
        if (!["rule.switched", "rule.restored", "rule.withdrawn"].includes(row.event)) {
          parts.push(t("settings.activity.detail.moved", { count: num(d.moved) }));
        }
        break;
      }
      case "category.renamed":
        parts.push(
          t("settings.activity.detail.renamed", { previous: str(d.previous), name: str(d.name) }),
        );
        break;
      case "category.changed":
        parts.push(str(d.name));
        if (d.fields) parts.push(str(d.fields));
        break;
      case "category.rematched":
        parts.push(t("settings.activity.detail.matched", { count: num(d.matched) }));
        parts.push(t("settings.activity.detail.moved", { count: num(d.moved) }));
        break;
      case "category.resorted":
        parts.push(t("settings.activity.detail.moved", { count: num(d.moved) }));
        parts.push(t("settings.activity.detail.matched", { count: num(d.matched) }));
        parts.push(t("settings.activity.detail.remembered", { count: num(d.remembered) }));
        break;
      case "category.reset":
        parts.push(
          t(
            d.level === "all"
              ? "settings.activity.detail.resetAll"
              : "settings.activity.detail.resetLearning",
          ),
        );
        if (d.level === "all")
          parts.push(t("settings.activity.detail.moved", { count: num(d.moved) }));
        break;
      // A correction saved while what it teaches rolled back (#1971): how many rows taught nothing.
      case "category.not_remembered":
        parts.push(t("settings.activity.detail.rows", { count: num(d.rows) }));
        break;
      case "receipt.uploaded":
      case "backup.downloaded":
        if (d.filename) parts.push(str(d.filename));
        if (d.kilobytes != null) parts.push(formatBytes(num(d.kilobytes) * 1024));
        break;
      case "backup.restored":
        if (d.filename) parts.push(str(d.filename));
        if (d.restored_version) {
          parts.push(t("settings.activity.detail.version", { version: str(d.restored_version) }));
        }
        break;
      case "update.started":
        if (d.from_version) {
          parts.push(t("settings.activity.detail.fromVersion", { version: str(d.from_version) }));
        }
        break;
      // The catch-up close after a start (#2186): how many months, which, and the copy taken first.
      case "update.months_closed":
        parts.push(t("settings.activity.detail.months", { count: num(d.months) }));
        parts.push(
          d.first === d.last
            ? str(d.first)
            : t("settings.activity.detail.monthRange", { first: str(d.first), last: str(d.last) }),
        );
        if (d.backup) parts.push(str(d.backup));
        break;
      case "waitlist.viewed":
      case "waitlist.searched":
      case "waitlist.exported":
      case "waitlist.deleted":
      case "waitlist.launch_mailed":
        // How many rows, never an address: the row holds none (#2080).
        parts.push(t("settings.activity.detail.rows", { count: num(d.rows) }));
        break;
      case "setting.changed":
        parts.push(
          str(d.keys) === "categorization policy"
            ? t("settings.activity.detail.categorizationPolicy")
            : str(d.keys),
        );
        break;
      case "journal.error":
      case "journal.warning":
      case "journal.info": {
        // The writer's last word, then the line itself — the two columns the journal screen had.
        const logger = str(d.logger).split(".").at(-1);
        if (logger) parts.push(logger);
        parts.push(str(d.message));
        break;
      }
      default:
        // A category made, archived, restored or deleted; a receipt linked or deleted: the name.
        if (d.name) parts.push(str(d.name));
        if (d.filename) parts.push(str(d.filename));
    }
    return parts.filter(Boolean).join(" · ");
  };

  const eventOf = (row: ActivityEvent): string => {
    if (row.event === "rule.switched" && row.detail?.active === false) {
      return t("settings.activity.event.ruleSwitchedOff");
    }
    const key = EVENT_KEYS[row.event];
    return key ? t(key) : row.event;
  };

  const timeOf = (row: ActivityEvent): string => {
    const d = new Date(row.occurred_at);
    if (Number.isNaN(d.getTime())) return "";
    const clock = formatTimeOfDay(d);
    return instantIsoDate(d) === today ? clock : `${formatDate(instantIsoDate(d))} ${clock}`;
  };

  const handleDownloadLogpack = async () => {
    setDownloadError(null);
    try {
      const { blob, file_name } = await downloadLogpack({ lines: 300, includeFrontend: true });
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = file_name;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (error) {
      // Its own sentence, not `common.loadError` — that one reads "This card could not be
      // updated.", a dashboard-card line standing in for a log-pack download (#654).
      console.error("[activity] logpack download failed", error);
      setDownloadError(t("settings.activity.downloadFailed"));
    }
  };

  /* THE PAGES ON THE RIGHT OF THE PAGER: the first, the last, the current and its neighbours, an
     ellipsis where a run is skipped. Twenty-five numbered buttons would be a second list. */
  const pageItems = (): (number | "…")[] => {
    const wanted = new Set<number>([1, pageCount, page - 1, page, page + 1]);
    const items: (number | "…")[] = [];
    let previous = 0;
    for (let n = 1; n <= pageCount; n += 1) {
      if (!wanted.has(n)) continue;
      if (previous && n - previous > 1) items.push("…");
      items.push(n);
      previous = n;
    }
    return items;
  };

  return (
    <SectionCard
      help={<SettingsHelp topic="logs" />}
      bare
      icon={FileText}
      title={t("settings.logs.title")}
      description={t("settings.logs.description")}
      action={
        /* Two quiet pills on the topic's own line, words not glyphs (her house rule B): Refresh,
           because the log does not poll, and the diagnostics ZIP that came over with the journal. */
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void log.refetch()}
            disabled={log.isFetching}
            className={cn("btn-ghost text-[13px]", log.isFetching && "is-waiting")}
          >
            {t("settings.activity.refresh")}
          </button>
          {!cloud && (
            <button
              type="button"
              onClick={() => void handleDownloadLogpack()}
              disabled={downloadingLogpack}
              className={cn(
                "btn-ghost text-[13px] disabled:opacity-[var(--disabled-opacity)]",
                downloadingLogpack && "is-waiting",
              )}
              title={t("settings.logsDownloadDiagnostics")}
            >
              {t("settings.activity.diagnosticsZip")}
            </button>
          )}
        </div>
      }
    >
      <div className="space-y-4">
        {downloadError && <p className="text-xs text-danger">{downloadError}</p>}
        {/* THE FILTER ROW, all four 36 high: the search and the failures checkbox on the left,
          the kind and the date range on the far right — the owner's placing over her drawing. */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-full sm:w-[236px]">
            <Search
              size={13}
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted"
            />
            <input
              type="search"
              value={q}
              onChange={(e) => setFilterAnd(setQ)(e.target.value)}
              placeholder={t("settings.activity.searchPlaceholder")}
              aria-label={t("settings.activity.searchPlaceholder")}
              className="h-9 w-full rounded-input border border-border bg-bg-surface pl-8 pr-3 text-[13px] text-text-primary placeholder:text-text-muted focus:border-brand focus:outline-none"
            />
          </div>
          <label className="flex h-9 cursor-pointer items-center gap-2 px-1 text-[13px] text-text-secondary">
            <input
              type="checkbox"
              checked={failedOnly}
              onChange={(e) => setFilterAnd(setFailedOnly)(e.target.checked)}
              className="h-4 w-4 rounded-input border-border accent-brand"
            />
            <span>{t("settings.activity.failedOnly")}</span>
          </label>
          <div
            className="flex w-full flex-wrap items-center gap-2 sm:ml-auto sm:w-auto"
            data-activity-scope
          >
            {/* THE WIDTH SITS ON A WRAPPER: the trigger's own `w-full` wins from a utility passed
              in (`cn` is not tailwind-merge), and a full-width select took a line of its own. */}
            <div className="w-full sm:w-[168px]">
              <Select value={kind} onValueChange={setFilterAnd(setKind)}>
                <SelectTrigger
                  className="h-9 bg-bg-surface text-[13px]"
                  aria-label={t("settings.activity.allKinds")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL}>{t("settings.activity.allKinds")}</SelectItem>
                  {ACTIVITY_KINDS.filter((k) => !(cloud && k === "journal")).map((k) => (
                    <SelectItem key={k} value={k}>
                      {t(KIND_KEYS[k])}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <DateRangeInput
              value={effectiveRange}
              onChange={setFilterAnd(setRange)}
              min={spanFrom}
              max={spanTo}
              aria-label={t("settings.activity.range.label")}
              className="w-full sm:w-auto sm:min-w-[188px]"
            />
          </div>
        </div>

        <section className="card divide-y divide-border-soft overflow-hidden p-0">
          <SettingsIntroBand divided />
          {/* THE PAGER, AT THE TOP — the owner's placing: the range on the left (1 – 25 van 2.481)
            with the retention beside it, the pages on the right. Drawn whenever there are rows;
            with one page the right half is the one page, and the line still says how many rows
            there are and how long they are kept. */}
          {rows.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
              <span className="tabular text-[11.5px] text-text-muted">
                {t("settings.activity.foot", {
                  first: formatCount((page - 1) * PAGE + 1),
                  last: formatCount(Math.min(page * PAGE, total)),
                  total: formatCount(total),
                  days: retentionDays,
                })}
              </span>
              <nav
                className="flex items-center gap-0.5"
                aria-label={t("settings.activity.pages")}
                data-activity-pages
              >
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1}
                  aria-label={t("common.previous")}
                  className="flex h-7 w-7 items-center justify-center rounded-input text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                >
                  <ChevronLeft size={14} strokeWidth={2.2} />
                </button>
                {pageItems().map((item, i) =>
                  item === "…" ? (
                    <span key={`gap-${i}`} className="px-1 text-[11.5px] text-text-muted">
                      …
                    </span>
                  ) : (
                    <button
                      key={item}
                      type="button"
                      onClick={() => setPage(item)}
                      aria-current={item === page ? "page" : undefined}
                      className={cn(
                        "h-7 min-w-7 rounded-input px-1.5 text-[11.5px] tabular transition-colors",
                        item === page
                          ? "bg-bg-tint font-semibold text-text-primary"
                          : "text-text-muted hover:bg-bg-tint hover:text-text-primary",
                      )}
                    >
                      {formatCount(item)}
                    </button>
                  ),
                )}
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.min(pageCount, p + 1))}
                  disabled={page >= pageCount}
                  aria-label={t("common.next")}
                  className="flex h-7 w-7 items-center justify-center rounded-input text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                >
                  <ChevronRight size={14} strokeWidth={2.2} />
                </button>
              </nav>
            </div>
          )}
          {log.isError ? (
            <p className="p-5 text-sm text-danger">{t("common.loadError")}</p>
          ) : rows.length === 0 && !log.isPending ? (
            /* HER TWO EMPTY STATES: a fresh install, and a filter that finds nothing. Told apart by
               the whole window, not by the filter row — a month with nothing in it on an install
               with a history is the second, not the first. */
            <p
              className="p-5 text-sm text-text-muted"
              data-empty={wholeTotal === 0 ? "fresh" : "filter"}
            >
              {wholeTotal === 0
                ? t("settings.activity.emptyFresh")
                : t("settings.activity.emptyFiltered")}
            </p>
          ) : (
            <div className="divide-y divide-border-soft">
              {rows.map((row) => (
                <div
                  key={row.id}
                  data-activity-row={row.event}
                  data-failed={row.failed ? "true" : undefined}
                  className="grid grid-cols-[88px_minmax(0,1fr)] gap-x-4 gap-y-0.5 px-5 py-[9px] sm:grid-cols-[88px_112px_232px_minmax(0,1fr)] sm:items-baseline"
                >
                  <span className={cn("label-micro truncate", row.failed && "text-danger")}>
                    {t(KIND_KEYS[row.kind] ?? "settings.activity.kind.setting")}
                  </span>
                  <span className="tabular whitespace-nowrap text-[11.5px] text-text-muted">
                    {timeOf(row)}
                  </span>
                  <span
                    className={cn(
                      "col-start-2 truncate text-[13px] text-text-primary sm:col-start-auto",
                      row.failed && "font-medium text-danger",
                    )}
                    title={eventOf(row)}
                  >
                    {eventOf(row)}
                  </span>
                  <span
                    className={cn(
                      "col-start-2 break-words text-[13px] leading-[1.45] text-text-secondary sm:col-start-auto",
                      row.failed && "text-text-primary",
                    )}
                  >
                    {detailOf(row)}
                    {/* THE WAY BACK TO THE RULE (#1889): Balance put a shipped rule back in doubt,
                      and the reader who does not want it deletes it there, for good. */}
                    {row.event === "rule.restored" && typeof row.detail?.rule_id === "number" ? (
                      <>
                        {" · "}
                        <Link
                          href={`/settings/rules?rule=${row.detail.rule_id}`}
                          className="text-text-primary underline underline-offset-2 hover:text-brand"
                        >
                          {t("settings.activity.detail.openRule")}
                        </Link>
                      </>
                    ) : null}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </SectionCard>
  );
}
