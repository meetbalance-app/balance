"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { useSyncStatus, useTriggerSync } from "@/hooks/use-api";
import { useRecentActivity } from "@/hooks/queries/activity";
import { DURATION_MS as STRIP_MS } from "@/components/ui/undo-toast";
import { useT } from "@/lib/i18n/context";
import { PHASES as SYNC_PHASES, syncProgressLine } from "@/lib/sync-progress";
import type { ActivityOutcome, ActivityRunning } from "@/lib/types";
import { cn, formatRelativeTime, formatSmartDate, formatTimeOfDay } from "@/lib/utils";
import { instantIsoDate, todayIso } from "@/lib/dates";

/**
 * THE SYNC ROW BECOMES THE ACTIVITY ROW (#1454) — the designer's A4 of 25 September 2026: "Geen
 * eigen plek. De syncknop wordt de activiteitknop: dezelfde plek, dezelfde groef van 2px." The
 * same place — the sync row in the account menu, and its twin in the phone's account sheet — and
 * the same groove, now carrying every long job: a sync, a re-sort, starting over, a retrain, and
 * an import. Her five states, as a row says them (a word, and beside it or
 * under it the rest):
 *
 *   rest     the sync glyph and "updated …", as the row said it before ("zoals nu")
 *   one      the job's word and its counter — "Importing", "1,240 of 3,000" — the groove filling
 *   more     "2 tasks running"; the groove follows the longest — the job furthest from done
 *   done     a tick and the outcome — "Import done", "3,000 transactions" — for the strip's 8 s
 *   failed   a danger dot on the glyph and "Import failed", until the reader opens the list
 *
 * A click on the row opens her list under it, inside the menu or the sheet: what runs, what
 * finished or failed in the last 24 hours, newest first, and "Sync now" at the foot — which does
 * what a click on the row did. The list is the server's (`GET /activity/recent`), so a reload
 * brings it back — an import's too, since the import is a task on the server (#1541).
 *
 * This module holds what the two rows share, the states and the list. Each row keeps its own
 * anatomy: `MenuRow` in `layout/header.tsx`, `Row` in `mobile/mobile-header.tsx`.
 */

type T = ReturnType<typeof useT>;

/** The phases after the accounts, through which a sync's groove stands full. */
const SYNC_AFTER_ACCOUNTS = new Set(["snapshot", "matching", "categorization"]);

/** How far this browser has read the list: a failure newer than this keeps the danger dot. */
const SEEN_KEY = "balance.activity.seen";

/* ONE READING FOR EVERY ROW THAT ASKS. The menu's row and the avatar each hold the hook, and
   opening the list in one has to take the dot off the other (her answer of 25 September, evening:
   "weg als de lijst open is geweest"). A private window keeps it in this page only. */
let seenInPage = 0;
const seenListeners = new Set<() => void>();

function readSeen(): number {
  try {
    return Number(window.localStorage.getItem(SEEN_KEY)) || 0;
  } catch {
    return seenInPage;
  }
}

function writeSeen(newest: number) {
  try {
    window.localStorage.setItem(SEEN_KEY, String(newest));
  } catch {
    seenInPage = newest;
  }
  seenListeners.forEach((listener) => listener());
}

function subscribeSeen(listener: () => void) {
  seenListeners.add(listener);
  return () => {
    seenListeners.delete(listener);
  };
}

/** How far a job is, 0..1 — or null where nothing counts it and a groove would invent a figure. */
function fractionOf(r: ActivityRunning): number | null {
  if (r.total && r.done !== null) return Math.min(1, Math.max(0, r.done / r.total));
  if (r.kind === "sync") return SYNC_AFTER_ACCOUNTS.has(r.phase ?? "") ? 1 : 0;
  return null;
}

function counterOf(r: ActivityRunning, t: T): string | null {
  return r.total && r.done !== null
    ? t("header.accountsOfTotal", { done: r.done, total: r.total })
    : null;
}

/** The part of a job that runs now, in the words the sync and the settings already use for it. */
function phaseOf(r: ActivityRunning, t: T): string | null {
  if (!r.phase || r.phase === r.kind) return null;
  if (r.kind === "sync") return SYNC_PHASES.has(r.phase) ? t(`header.syncPhase.${r.phase}`) : null;
  return t(`settings.tasks.phase_${r.phase}`);
}

/** The number an outcome is remembered by: which field of its detail holds it, and its words. */
const OUTCOME_COUNT: Partial<Record<ActivityOutcome["kind"], [string, string]>> = {
  sync: ["transactions", "activity.count.new"],
  import: ["imported", "activity.count.new"],
  recategorize: ["moved", "activity.count.changed"],
  reset_all: ["moved", "activity.count.refiled"],
  retrain: ["samples", "activity.count.examples"],
};

function countOf(o: ActivityOutcome, t: T): string | null {
  const spec = OUTCOME_COUNT[o.kind];
  const value = spec ? o.detail[spec[0]] : null;
  return spec && typeof value === "number" ? t(spec[1], { count: value }) : null;
}

/** The row's second half in the eight seconds after a job ends. An import counts its transactions. */
function doneCount(o: ActivityOutcome, t: T): string | null {
  const imported = o.detail.imported;
  return o.kind === "import" && typeof imported === "number"
    ? t("header.transactionsCount", { count: imported })
    : countOf(o, t);
}

/** Why a job failed, or which file did: what a failed row says under or beside its word. */
function reasonOf(o: ActivityOutcome): string | null {
  if (typeof o.detail.error === "string") return o.detail.error;
  return typeof o.detail.filename === "string" ? o.detail.filename : null;
}

/** The list's left side: what ended, and of what — the accounts of a sync, the file of an import. */
function nameOf(o: ActivityOutcome, t: T): string {
  const file = typeof o.detail.filename === "string" ? o.detail.filename : null;
  if (o.failed) return [t(`activity.failed.${o.kind}`), file].filter(Boolean).join(" · ");
  const accounts = o.detail.accounts;
  if (o.kind === "sync" && typeof accounts === "number") {
    return t("activity.line.sync", { count: accounts });
  }
  return file ? t("activity.line.import", { file }) : t(`activity.done.${o.kind}`);
}

/** The list's right side: when — the clock today, a word before — and its count or its reason. */
function whenOf(o: ActivityOutcome, t: T): string {
  const at = new Date(o.finished_at);
  const when =
    instantIsoDate(at) === todayIso() ? formatTimeOfDay(at) : formatSmartDate(o.finished_at);
  const reason = typeof o.detail.error === "string" ? o.detail.error : null;
  return [when, o.failed ? reason : countOf(o, t)].filter(Boolean).join(" · ");
}

/** The rows an outcome's import wrote, or 0: what "Import done" adds up over the files. */
function importedBy(o: ActivityOutcome): number {
  return o.kind === "import" && !o.failed && typeof o.detail.imported === "number"
    ? o.detail.imported
    : 0;
}

/** What both rows read: every long job merged into one view of what runs and what ran. */
export function useActivity() {
  const t = useT();
  const { data } = useRecentActivity();
  const { data: sync } = useSyncStatus();
  const { mutate: triggerSync, isPending } = useTriggerSync();

  const running: ActivityRunning[] = [...(data?.running ?? [])];
  /* THE SYNC'S OWN STATUS STAYS ITS SOURCE, as it was for this row: it is asked every two seconds
     while a run lasts and at once after "Sync now", so the row never waits on the slower list to
     show a sync that has just started. */
  if (sync?.is_syncing && !running.some((r) => r.kind === "sync")) {
    running.unshift({
      kind: "sync",
      phase: sync.phase ?? null,
      done: sync.current_account_index ?? null,
      total: sync.accounts_total || null,
    });
  }
  const finished = data?.finished ?? [];

  /* WHAT ENDED WHILE THE PAGE WAS OPEN, and only that: the first answer is history, so a reload
     does not replay the last sync's outcome. Adjusted while rendering, React's way for state that
     follows a value.
     AN IMPORT IS ANNOUNCED ONCE, FOR ALL ITS FILES (#1541): each file's outcome arrives on its own
     while the task goes on, so their rows are added up until no import runs, and then said as one
     — unless one of them failed, which the danger dot says instead. */
  const [news, setNews] = useState<ActivityOutcome | null>(null);
  const [importTally, setImportTally] = useState<{ rows: number; failed: boolean } | null>(null);
  const [lastData, setLastData] = useState(data);
  if (data !== lastData) {
    setLastData(data);
    const arrived =
      lastData && data
        ? data.finished.filter((o) => !lastData.finished.some((p) => p.id === o.id))
        : [];
    const fresh = arrived.find((o) => !o.failed && o.kind !== "import");
    if (fresh) setNews(fresh);
    const files = arrived.filter((o) => o.kind === "import");
    const importing = data?.running.some((r) => r.kind === "import") ?? false;
    if (importing || files.length > 0 || importTally) {
      const tally = {
        rows: (importTally?.rows ?? 0) + files.reduce((sum, o) => sum + importedBy(o), 0),
        failed: (importTally?.failed ?? false) || files.some((o) => o.failed),
      };
      setImportTally(importing ? tally : null);
      if (!importing && !tally.failed) {
        setNews({
          id: `import:${files[0]?.id ?? "ended"}`,
          kind: "import",
          finished_at: files[0]?.finished_at ?? new Date().toISOString(),
          failed: false,
          detail: { imported: tally.rows },
        });
      }
    }
  }
  useEffect(() => {
    if (!news) return;
    const timer = window.setTimeout(() => setNews(null), STRIP_MS);
    return () => window.clearTimeout(timer);
  }, [news]);

  const seenUpTo = useSyncExternalStore(subscribeSeen, readSeen, () => 0);
  const unseen = finished.filter((o) => o.failed && Date.parse(o.finished_at) > seenUpTo);
  const failure = unseen[0] ?? null;

  /** Opening the list is reading it: a failure the row carried has been seen (her A4). */
  function markSeen() {
    const newest = Math.max(0, ...(data?.finished ?? []).map((o) => Date.parse(o.finished_at)));
    if (newest <= seenUpTo) return;
    writeSeen(newest);
  }

  const [only] = running;
  const syncAlone = running.length === 1 && only?.kind === "sync";
  const lastSynced = formatRelativeTime(sync?.last_success_at);
  let label = t("header.sync");
  let meta: string | null = lastSynced ? t("header.updatedWhen", { when: lastSynced }) : null;
  let detail = meta;
  let title: string | undefined;
  let groove: number | null = null;
  let done = false;
  let danger = false;
  if (running.length > 1) {
    label = t("activity.manyRunning", { count: running.length });
    meta = detail = null;
    const counted = running.map(fractionOf).filter((f): f is number => f !== null);
    groove = counted.length > 0 ? Math.min(...counted) : null;
  } else if (only) {
    label = syncAlone ? t("header.syncing") : t(`activity.running.${only.kind}`);
    // A sync keeps the lines it had (#1187): the compact one beside the menu row when there is no
    // counter yet, and the full one under the phone's row and in the menu row's title.
    const full = syncAlone ? syncProgressLine(sync, t) : "";
    meta =
      counterOf(only, t) ??
      (syncAlone ? syncProgressLine(sync, t, "compact") || null : phaseOf(only, t));
    detail = full || meta;
    title = full || undefined;
    groove = fractionOf(only);
  } else if (news) {
    label = t(`activity.done.${news.kind}`);
    meta = detail = doneCount(news, t);
    done = true;
  } else if (failure) {
    label = t(`activity.failed.${failure.kind}`);
    meta = null;
    detail = reasonOf(failure);
    title = detail ?? undefined;
    danger = true;
  }

  return {
    running,
    finished,
    label,
    meta,
    detail,
    title,
    groove,
    done,
    danger,
    dot: failure !== null,
    /** How many failures the reader has not opened the list on — the avatar's name says it. */
    failedCount: unseen.length,
    syncAlone,
    syncing: isPending || running.some((r) => r.kind === "sync"),
    syncNow: (options?: Parameters<typeof triggerSync>[1]) => triggerSync(undefined, options),
    markSeen,
  };
}

type Activity = ReturnType<typeof useActivity>;

/**
 * Her list, under the row that opened it — in the account menu, which stays open, or in the
 * phone's sheet. "Sync now" at the foot is what a click on the row used to do.
 */
export function ActivityList({
  activity,
  onSyncNow,
}: {
  activity: Activity;
  onSyncNow: () => void;
}) {
  const t = useT();
  const { running, finished } = activity;
  return (
    <div
      data-activity-list
      role="group"
      aria-label={t("activity.label")}
      className="flex flex-col gap-[2px]"
    >
      {running.length > 0 && (
        <>
          <span className="label-micro">{t("activity.sectionRunning")}</span>
          <div className="flex flex-col gap-2 pb-3 pt-2">
            {running.map((r) => {
              const fraction = fractionOf(r);
              const counter = counterOf(r, t);
              const word = t(`activity.running.${r.kind}`);
              const name = r.file
                ? `${word} ${r.file}`
                : [word, phaseOf(r, t)].filter(Boolean).join(" · ");
              return (
                <div
                  key={r.kind}
                  data-activity-running={r.kind}
                  className="flex flex-col gap-[6px]"
                >
                  {/* Wraps, never cut (#1660): see the finished rows below. */}
                  <div className="flex flex-wrap justify-between gap-x-2.5 gap-y-[2px] text-[13px]">
                    <span className="min-w-0 break-words font-semibold text-text-primary">
                      {name}
                    </span>
                    {counter && (
                      <span className="ml-auto flex-none tabular-nums text-text-secondary">
                        {counter}
                      </span>
                    )}
                  </div>
                  {fraction !== null && (
                    <span className="h-[2px] rounded-full bg-border">
                      <span
                        className="block h-full rounded-full bg-accent"
                        style={{ width: `${fraction * 100}%` }}
                      />
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
      <span className="label-micro">{t("activity.sectionLastDay")}</span>
      {finished.length === 0 ? (
        <p className="py-2 text-[13px] text-text-muted">{t("activity.empty")}</p>
      ) : (
        <div className="flex flex-col">
          {finished.map((o) => (
            <div
              key={o.id}
              data-activity-outcome={o.kind}
              className={cn(
                // WRAPS, NEVER CUT (#1660). Both sides were truncated, and in the menu's width that
                // left "Model hertr… | 12:37 · 613 voorbee…": two halves of two sentences. When the
                // word and its time do not fit side by side, the time goes to the line below.
                "flex flex-wrap justify-between gap-x-2.5 gap-y-[2px] border-b border-border py-2 text-[13px] last:border-b-0",
                o.failed ? "text-danger" : "text-text-primary",
              )}
            >
              <span className="min-w-0 break-words">{nameOf(o, t)}</span>
              <span
                className={cn(
                  "ml-auto min-w-0 break-words text-right tabular-nums",
                  !o.failed && "text-text-secondary",
                )}
              >
                {whenOf(o, t)}
              </span>
            </div>
          ))}
        </div>
      )}
      <div className="mt-1 flex justify-end border-t border-border pt-3">
        <button
          type="button"
          onClick={onSyncNow}
          disabled={activity.syncing}
          className="btn-ghost disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
        >
          {t("mobile.syncNow")}
        </button>
      </div>
    </div>
  );
}
