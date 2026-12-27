"use client";

import { useEffect, useState } from "react";
import { cn, formatSmartDate, formatTimeOfDay } from "@/lib/utils";
import { Workflow, ChevronLeft, ChevronRight } from "lucide-react";
import {
  useSystemConfig,
  useSystemHealth,
  useUpdateSystemConfig,
  useSyncStatus,
  useSyncSessions,
} from "@/hooks/use-api";
import { SectionCard, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingRow, SettingRows } from "../settings-row";
import { useFixedSetting } from "../fixed-setting";
import { SettingsWorking } from "../settings-working";
import { useT } from "@/lib/i18n/context";
import { SettingsHelp } from "../settings-help";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

/**
 * The hours the interval stepper may stop on: the divisors of 24, so a day always holds a whole
 * number of syncs and the uitwerking always has a figure to show.
 */
const INTERVAL_STEPS = [1, 2, 3, 4, 6, 8, 12, 24] as const;

/**
 * The next allowed interval in `direction`, from ANY current value — including one stored outside
 * the list, which the config field still accepts (1..168). From 5 that is 6 going up and 4 going
 * down, so a box that was set to 5 by hand or by an older build steps back onto the ladder rather
 * than being stuck off it.
 */
function stepFrom(current: number, direction: 1 | -1): number {
  const steps: number[] = [...INTERVAL_STEPS];
  const up = steps.find((h) => h > current);
  const down = steps.filter((h) => h < current).pop();
  // `?? current` is the end of the ladder: the arrow that would leave it is disabled anyway.
  return direction === 1 ? (up ?? current) : (down ?? current);
}

export function SyncSettingsSection() {
  const t = useT();
  const { data: config } = useSystemConfig();
  const fixedBy = useFixedSetting();
  const update = useUpdateSystemConfig();
  // `next_sync_at` rides on health; see the comment in endpoints/system.py for why not SyncStatus.
  const { data: health } = useSystemHealth();
  const { data: syncStatus } = useSyncStatus();
  const { data: sessions } = useSyncSessions();
  const [draft, setDraft] = useState<{
    sync_interval_hours?: number;
    transaction_history_mode?: string;
    transaction_history_days?: number;
    transaction_sync_overlap_days?: number;
    transfer_match_window_days?: number;
  }>({});
  // `{kind, text}`, not a bare string: this card drew the FAILURE text inside a green
  // success toast, so "something went wrong" arrived in the colour that means it did not.
  // `enable-banking.tsx` has carried the two-field shape since it was written.
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  /* WHEN THIS RUNS, AND WHEN IT LAST DID — her panels 28c and 30. `useSyncStatus` is the query
     the header already mounts and polls, so this costs no request.

     THE SAVED INTERVAL, NEVER THE STEPPER'S DRAFT: this says what the scheduler DOES, and a
     draft says what it would do after Save. `numVal` reads the draft and is also declared below
     the early return, so it is out of reach here by construction.

     "LAST" IS THE LAST SYNC THAT SUCCEEDED, FROM THE LEDGER (#1296): `last_success_at` is read
     from the activity log the sync writes, so it survives a restart, never moves forward on a
     round that failed, and is null on an install no bank has ever synced — a seeded ledger's
     stamps are not a sync that happened. The in-process `last_sync_at` still drives the
     dashboard refresh; it no longer drives this line. ABOVE THE EARLY RETURN, because every hook
     must be. */
  const lastSyncAt = syncStatus?.last_success_at ?? null;
  const lastAttemptFailedAt = syncStatus?.last_attempt_failed_at ?? null;
  /* A BANK IS LINKED NOW — a provider session, not a local-only stand-in. "Last" outlives a
     disconnect since #1296 (the log keeps the newest success past its thirty days), so a date
     alone no longer says the sync job exists: with no bank linked the scheduler parks it. Unknown
     while the sessions load, which reads as not linked — the quiet direction. */
  const bankLinked = (sessions?.sessions ?? []).some((s) => s.source === "session");
  const scheduled = Boolean(health?.next_sync_at) || (bankLinked && Boolean(lastSyncAt));

  /* HER "BALANCE KIJKT NIET MEER", the second half of her step-6 answer: *"dezelfde planner draait
     voor de bankkoppelingen, en daar is een stille stilstand duurder dan hier."* It covers the case
     the error line structurally cannot — not "tried and failed" but "never tried".

     THE SIGNAL IS THE SCHEDULER'S OWN, NOT AN AGE, and that is better than what Crypto could do.
     `next_sync_at` comes straight from APScheduler (`endpoints/system.py:1161`) and is null when no
     scheduler is running — a fact, where an age is an inference. It is ALSO null when the job is
     parked for having no linked bank, which is why this waits for a linked bank AND `lastSyncAt`:
     a sync is due, and the job has run before.

     IT CANNOT CRY WOLF AFTER A DISCONNECT, and it used to. `lastSyncAt` is durable since #1296 —
     read from the ledger, kept past a restart and past the log's thirty days — so on its own it
     held this notice up for good on an install that was, correctly, not syncing. Nor while health
     is still loading: an absent answer is not a missing next run. Better quiet than a false
     alarm. */
  const notWatching = bankLinked && Boolean(lastSyncAt) && Boolean(health) && !health?.next_sync_at;
  /* THE SOONEST CONSENT STILL RUNNING, for the sentence in the uitwerking. A session with no
     `valid_until` is a local-only stand-in and has nothing to expire; one already past is the
     reconnect banner's business, not this line's. */
  /* THE CLOCK IS READ ONCE, IN AN EFFECT, and not during render: `Date.now()` in a render body is
     an impure call the React compiler refuses, and it is right to — the same render would give a
     different answer at a different moment. Same three lines as `crypto.tsx`, for the same reason. */
  const [nowMs, setNowMs] = useState<number | null>(null);
  useEffect(() => {
    const id = setTimeout(() => setNowMs(Date.now()), 0);
    return () => clearTimeout(id);
  }, []);
  const soonestConsent = (() => {
    const now = nowMs;
    if (now === null) return null;
    const live = (sessions?.sessions ?? [])
      .map((session) => ({
        bank: session.aspsp_name ?? "",
        at: session.valid_until ? new Date(session.valid_until).getTime() : NaN,
      }))
      .filter((c) => c.bank && Number.isFinite(c.at) && c.at > now)
      .sort((a, b) => a.at - b.at);
    const first = live[0];
    return first ? { bank: first.bank, days: Math.ceil((first.at - now) / 86_400_000) } : null;
  })();
  useSettingsTopicState(
    config && scheduled
      ? {
          badge: t("settings.sync.stateEvery", { count: config.sync_interval_hours }),
          line: lastSyncAt
            ? t("settings.sync.stateLast", { when: formatSmartDate(lastSyncAt) })
            : t("settings.sync.stateNoRunYet"),
        }
      : null,
  );

  if (!config) return null;

  const numVal = (
    k:
      | "sync_interval_hours"
      | "transaction_history_days"
      | "transaction_sync_overlap_days"
      | "transfer_match_window_days",
  ) => draft[k] ?? (config[k] as number);
  const historyMode = draft.transaction_history_mode ?? config.transaction_history_mode;
  const dirty = Object.entries(draft).some(
    ([k, val]) =>
      val !== undefined && val !== (config[k as keyof typeof config] as number | string),
  );

  async function save() {
    setMsg(null);
    try {
      await update.mutateAsync(draft);
      setDraft({});
      setMsg({ kind: "ok", text: t("settings.sync.saved") });
    } catch {
      setMsg({ kind: "error", text: t("common.actionFailed") });
    }
  }

  const historyOptions: Array<{ value: string; label: string }> = [
    { value: "auto", label: t("settings.sync.historyAuto") },
    { value: "ytd", label: t("settings.sync.historyYtd") },
    { value: "12m", label: t("settings.sync.history12m") },
    { value: "24m", label: t("settings.sync.history24m") },
    { value: "custom", label: t("settings.sync.historyCustom") },
  ];

  // Plumbing knobs a single user never tunes — kept editable but tucked behind an
  // "Advanced" disclosure so the default sync surface stays at the one knob that matters
  // (frequency). The help text (already translated) explains each.
  const advancedFields: Array<{
    key: "transaction_sync_overlap_days" | "transfer_match_window_days";
    label: string;
    help: string;
    min: number;
    max: number;
  }> = [
    {
      key: "transaction_sync_overlap_days",
      label: t("settings.sync.overlapLabel"),
      help: t("settings.sync.overlapHelp"),
      min: 0,
      max: 60,
    },
    {
      key: "transfer_match_window_days",
      label: t("settings.sync.matchWindowLabel"),
      help: t("settings.sync.matchWindowHelp"),
      min: 0,
      max: 7,
    },
  ];

  /* THE DAY BAR. `next_sync_at` is the scheduler's own next fire time (new on /system/health);
     everything else on the bar is derived from it and the interval, walking backwards to the
     start of that day. Without it there is nothing to draw — "every 6 hours" has no moment —
     so the block says so rather than inventing a clock. */
  const interval = Math.max(1, numVal("sync_interval_hours"));
  const perDay = interval > 0 && 24 % interval === 0 ? 24 / interval : null;
  /* WHERE THE STEPPER MAY STOP — the owner's ruling of 17 September 2026: the interval may only
     take a value the uitwerking below can turn into a frequency. It used to step 1..168 by one,
     so sixteen of the first twenty-four hours (5, 7, 9, 10, 11, 13...) left "DE UITWERKING" with
     no answer at all and the number above it meaningless — which is the designer's own reason for
     the uitwerking in the first place: a bare interval is a number with no feel to it.
     `INTERVAL_STEPS` are the divisors of 24, so a day always holds a whole number of syncs. */
  const atFirstStep = stepFrom(interval, -1) >= interval;
  const atLastStep = stepFrom(interval, 1) <= interval;
  const nextSync = typeof health?.next_sync_at === "string" ? new Date(health.next_sync_at) : null;
  const fireTimes: Date[] = [];
  if (nextSync && !Number.isNaN(nextSync.getTime())) {
    const dayStart = new Date(nextSync);
    dayStart.setHours(0, 0, 0, 0);
    const dayEnd = new Date(dayStart);
    dayEnd.setDate(dayEnd.getDate() + 1);
    // Walk back from the known fire time to the start of its day, then forward to the end of it.
    // Anchoring on the real next run is what makes these the ACTUAL moments rather than a guess
    // from midnight.
    for (const step of [-1, 1]) {
      const walk = new Date(nextSync);
      if (step === 1) walk.setHours(walk.getHours() + interval);
      while (walk >= dayStart && walk < dayEnd) {
        fireTimes.push(new Date(walk));
        walk.setHours(walk.getHours() + step * interval);
      }
    }
    fireTimes.sort((a, b) => a.getTime() - b.getTime());
  }
  const firstFire = fireTimes.at(0);
  const lastFire = fireTimes.at(-1);

  return (
    <SectionCard
      bare
      icon={Workflow}
      title={t("settings.sync.title")}
      description={t("settings.sync.description")}
      help={
        /* BEHIND THE SENTENCE, NOT BESIDE THE STATE — her answer 124 of 17 September 2026. This
           mark used to ride the head's action slot, which puts it at the right-hand end of the
           intro band, next to the state; it now lands 8px after the sentence.

           AND IT USED TO OPEN THE WRONG ARTICLE. `page="errors"` is "When Balance shows an
           error" — a topic of its own, not this one. This surface is documented under
           `{#setting-sync}` ("Reloading and resetting") on `banks-and-consent`, which is what
           `scripts/check_help_surfaces.py --list` says, and that gate owns the mapping. The
           errors page keeps its mark: it is where `{#setting-eb}` lives, so it belongs on
           Enable Banking, where it now is. */
        <SettingsHelp topic="sync" />
      }
    >
      <div className="space-y-4">
        <SettingRows intro>
          <SettingRow
            label={t("settings.sync.history")}
            hint={t("settings.sync.historyHelp")}
            fixed={fixedBy("transaction_history_mode", "transaction_history_days")}
            control={
              <Select
                value={historyMode}
                disabled={!!fixedBy("transaction_history_mode", "transaction_history_days")}
                onValueChange={(value) =>
                  setDraft((d) => ({ ...d, transaction_history_mode: value }))
                }
              >
                <SelectTrigger
                  className="h-9 w-[280px] max-w-full bg-bg-surface text-sm"
                  aria-label={t("settings.sync.history")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {historyOptions.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            }
          >
            {historyMode === "custom" ? (
              <div className="flex items-center gap-3">
                <input
                  type="number"
                  min={30}
                  max={3650}
                  aria-label={t("settings.sync.customHistory")}
                  disabled={!!fixedBy("transaction_history_mode", "transaction_history_days")}
                  value={numVal("transaction_history_days")}
                  onChange={(e) =>
                    setDraft((d) => ({
                      ...d,
                      transaction_history_days: Number.parseInt(e.target.value || "0", 10),
                    }))
                  }
                  className="tabular w-28 rounded-input border border-border bg-bg-surface px-3 py-2 text-sm focus:border-brand focus:outline-none"
                />
                <p className="text-[11.5px] text-text-muted">
                  {t("settings.sync.customHistoryHint")}
                </p>
              </div>
            ) : null}
          </SettingRow>

          <SettingRow
            label={t("settings.sync.intervalLabel")}
            hint={t("settings.sync.intervalHelp")}
            fixed={fixedBy("sync_interval_hours")}
            control={
              /* A STEPPER, as she draws it: two chevron cells around the value. The number input
                 it replaces carried the browser's own spinners, which are a different control in
                 every engine and unreachable at this size. The value stays keyboard-editable
                 through the buttons and is announced by the label. */
              <div className="flex items-stretch overflow-hidden rounded-input border border-border bg-bg-elevated">
                <button
                  type="button"
                  aria-label={t("common.decrease")}
                  disabled={atFirstStep || !!fixedBy("sync_interval_hours")}
                  onClick={() =>
                    setDraft((d) => ({ ...d, sync_interval_hours: stepFrom(interval, -1) }))
                  }
                  className="flex w-[30px] items-center justify-center text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
                >
                  <ChevronLeft size={13} />
                </button>
                <span
                  id="sync-interval"
                  className="tabular flex min-w-[48px] items-center justify-center px-1 py-2 font-serif text-[17px] text-text-primary"
                >
                  {numVal("sync_interval_hours")}
                </span>
                <button
                  type="button"
                  aria-label={t("common.increase")}
                  disabled={atLastStep || !!fixedBy("sync_interval_hours")}
                  onClick={() =>
                    setDraft((d) => ({ ...d, sync_interval_hours: stepFrom(interval, 1) }))
                  }
                  className="flex w-[30px] items-center justify-center text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
                >
                  <ChevronRight size={13} />
                </button>
              </div>
            }
          />

          {/* THE SUMMARY NAMES WHAT IS INSIDE, and their ranges — her drawing does, and a
            disclosure that only says "Advanced" makes the reader open it to find out whether it
            is worth opening. */}
          <details className="group">
            <summary className="flex cursor-pointer select-none list-none items-center gap-2 p-5 text-sm text-text-primary [&::-webkit-details-marker]:hidden">
              <ChevronRight
                size={13}
                className="shrink-0 transition-transform group-open:rotate-90"
              />
              {t("common.advanced")}
              <span className="min-w-0 truncate text-[11.5px] text-text-muted">
                {"— "}
                {t("settings.sync.advancedSummary")}
              </span>
            </summary>
            <div className="space-y-4 px-5 pb-5">
              {advancedFields.map((f) => (
                <div
                  key={f.key}
                  className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-6"
                >
                  <div className="min-w-0">
                    <p className="text-sm text-text-primary">{f.label}</p>
                    <p className="mt-0.5 text-[11.5px] text-text-muted">{f.help}</p>
                    {fixedBy(f.key) ? (
                      <p className="mt-0.5 text-[11.5px] text-text-muted">{fixedBy(f.key)}</p>
                    ) : null}
                  </div>
                  <input
                    type="number"
                    min={f.min}
                    max={f.max}
                    aria-label={f.label}
                    disabled={!!fixedBy(f.key)}
                    value={numVal(f.key)}
                    onChange={(e) =>
                      setDraft((d) => ({
                        ...d,
                        [f.key]: Number.parseInt(e.target.value || "0", 10),
                      }))
                    }
                    className="tabular w-24 shrink-0 rounded-input border border-border bg-bg-surface px-3 py-2 text-center text-sm focus:border-brand focus:outline-none"
                  />
                </div>
              ))}
            </div>
          </details>
        </SettingRows>

        {lastAttemptFailedAt ? (
          /* A FAILED ATTEMPT IS VISIBLE BESIDE THE DATE, NOT INSTEAD OF IT (#1296). "Last" above
            keeps the last success; this block says the newest round after it did not succeed, and
            why. It disappears the moment a round succeeds again. */
          <SettingsWorking
            tone="warn"
            answer={t("settings.sync.lastAttemptFailedTitle", {
              when: formatSmartDate(lastAttemptFailedAt),
            })}
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
          >
            {syncStatus?.last_attempt_error ?? t("settings.sync.lastAttemptFailedBody")}
          </SettingsWorking>
        ) : null}
        {notWatching ? (
          /* ONE BLOCK ON THE PAGE, never a mark per account — hers: if the scheduler is gone, every
            account ages at the same moment, and that is one fact. The last sentence does the work,
            because the absence is the confusing part. */
          <SettingsWorking
            tone="warn"
            answer={t("settings.sync.notWatchingTitle")}
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
          >
            {t("settings.sync.notWatchingBody")}
          </SettingsWorking>
        ) : null}

        {/* THE UITWERKING: what the interval MEANS, as a count and as moments in the day. */}
        <SettingsWorking
          answer={perDay ? t("settings.sync.timesPerDay", { count: perDay }) : undefined}
          control={<p className="label-micro">{t("settings.workingTitle")}</p>}
          aside={
            fireTimes.length > 1 ? (
              <div className="mt-4">
                {/* ONE SEGMENT PER RUN, not dots on a timeline: her track divides the day into
                     the number of syncs it gets, which is the thing the interval decides. The
                     run still to come is drawn quieter than the ones already past. */}
                <div className="flex h-[30px] overflow-hidden rounded-input border border-border bg-bg-elevated">
                  {fireTimes.map((d, i) => (
                    <span
                      key={d.getTime()}
                      title={formatTimeOfDay(d)}
                      className={cn(
                        "flex flex-1 items-center justify-center",
                        i > 0 && "border-l border-border",
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          "h-[5px] w-[5px] rounded-full",
                          nextSync && d.getTime() >= nextSync.getTime()
                            ? "bg-text-subtle"
                            : "bg-accent",
                        )}
                      />
                    </span>
                  ))}
                </div>
                <div className="mt-2 flex items-baseline justify-between text-[11.5px] text-text-muted">
                  <span>{firstFire ? formatTimeOfDay(firstFire) : null}</span>
                  <span className="label-micro">{t("common.today")}</span>
                  <span>{lastFire ? formatTimeOfDay(lastFire) : null}</span>
                </div>
              </div>
            ) : null
          }
        >
          {nextSync ? (
            <p>{t("settings.sync.nextRunAt", { time: formatTimeOfDay(nextSync) })}</p>
          ) : (
            <p>{t("settings.sync.nextRunUnknown")}</p>
          )}
          {/* AND THE OTHER CLOCK, which her panel 3 puts in the same block: *"Volgende sync om
            20:15. Je banksessie bij ING verloopt over 23 dagen; dat raakt deze frequentie niet."*
            Two things expire on this screen and only one was named, so a reader who came here
            because syncing stopped learned when the next attempt is and not that there may be
            nothing left to attempt it with. The second clause is hers too and it is the point of
            saying it here: a consent running out is not something this setting can fix.
            `GET /sync/list-sessions` already feeds the bank cards; the soonest `valid_until` is
            the one worth naming. */}
          {soonestConsent ? (
            <p>
              {t("settings.sync.consentExpires", {
                bank: soonestConsent.bank,
                days: soonestConsent.days,
              })}
            </p>
          ) : null}
        </SettingsWorking>

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}

        <div className="flex justify-end">
          <button
            onClick={save}
            disabled={!dirty || update.isPending}
            className={cn(
              "btn-primary w-full text-sm disabled:opacity-[var(--disabled-opacity)] sm:w-auto",
              update.isPending && "is-waiting",
            )}
          >
            {/* Rule B: no diskette on a settings button. */}
            {t("settings.save")}
          </button>
        </div>
      </div>
    </SectionCard>
  );
}
