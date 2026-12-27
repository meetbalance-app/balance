"use client";

import { useEffect, useState } from "react";
import { BellRing, Check, Minus, Smartphone } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { CardTile } from "@/components/ui/card-header";
import { SectionCard, SettingsIntroBand } from "../section-card";
import { SettingsWorking } from "../settings-working";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingRow, SettingRows } from "../settings-row";
import { cn } from "@/lib/utils";
import { Toggle } from "@/components/ui/toggle";
import { api } from "@/lib/api";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useWebPush } from "@/hooks/use-web-push";

import { MoneyInput } from "@/components/ui/money-input";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { REFUSED_RING } from "@/components/ui/field-refusal";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { useSystemConfig, useUpdateSystemConfig } from "@/hooks/queries/system";
import { useRecurringExpenses } from "@/hooks/queries/dashboard";
import { useBudgetEnvelopes } from "@/hooks/queries/budgets";
import { formatMonthLabel } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { TRIGGER_ROWS } from "./notification-triggers";
import type { TriggerKey } from "./notification-triggers";
import { SettingsHelp } from "../settings-help";
import { useFixedSetting } from "../fixed-setting";

/** How many months the forecast looks ahead. Twelve, the same window the rule tester draws. */
const FORECAST_MONTHS = 12;

/** The fallback threshold's refusal, which its field points at (#1576). */
const FALLBACK_REFUSAL_ID = "low-balance-fallback-refused";

/**
 * WHAT IS COMING, NOT WHAT HAPPENED — her panel 14, corrected by her own note: `services/alerts.py`
 * keeps no history, so there is nothing to count backwards. The block therefore forecasts, and the
 * copy says so.
 *
 * It counts only what is SCHEDULED and only for events that are switched on:
 *   - a recurring bill produces one message per occurrence, stepped forward from the date the
 *     engine already predicts (`next_expected_date`) at the cadence it already knows;
 *   - a budget that is over its envelope today produces one message, in this month — NOT in every
 *     month, because a projection of overspending twelve months out is a guess wearing a figure's
 *     clothes, and this block is the one place that must not do that.
 *
 * NOT IN IT: bank-session expiry, which her note names. The date exists on the backend, and no
 * query this screen makes carries it — so it is absent rather than estimated. Asked.
 * @internal Test seam (#1560): notification-forecast.test.ts reads the months without the screen.
 */
export function forecastMessagesByMonth(
  bills: { cadence: string; next_expected_date: string | null; is_active: boolean }[],
  overspentNow: number,
  today: Date,
): number[] {
  const months = new Array<number>(FORECAST_MONTHS).fill(0);
  const windowStart = new Date(today.getFullYear(), today.getMonth(), 1);
  const slotOf = (date: Date): number =>
    (date.getFullYear() - windowStart.getFullYear()) * 12 +
    (date.getMonth() - windowStart.getMonth());

  for (const bill of bills) {
    if (!bill.is_active || !bill.next_expected_date) continue;
    const step = { weekly: 7, monthly: 0, quarterly: 0, yearly: 0 }[bill.cadence];
    if (step === undefined) continue;
    const monthStep = { weekly: 0, monthly: 1, quarterly: 3, yearly: 12 }[bill.cadence] ?? 0;
    const at = new Date(`${bill.next_expected_date}T00:00:00`);
    // Bounded by the window, and by a hard cap so a bad cadence cannot spin: 53 weekly charges
    // is already more than a year of them.
    for (let i = 0; i < 64; i += 1) {
      const slot = slotOf(at);
      if (slot >= FORECAST_MONTHS) break;
      if (slot >= 0) months[slot] = (months[slot] ?? 0) + 1;
      if (monthStep > 0) at.setMonth(at.getMonth() + monthStep);
      else at.setDate(at.getDate() + step);
    }
  }
  months[0] = (months[0] ?? 0) + overspentNow;
  return months;
}

/**
 * DAYS LEFT IN THE SAME TWELVE-MONTH WINDOW, counted from today.
 *
 * Her answer 53 wants the second sentence to say what the figure WOULD be with a switched-off
 * event on, and the daily digest is the one that moves it most: it is scheduled once a morning,
 * so its count is a count of days. Whether a given morning has anything to report is not knowable
 * from here, which is why this is the event's cadence and never a claim about its content.
 *
 * ROUNDED, NOT FLOORED: the window crosses a clock change, so one of these days is 23 or 25 hours.
 */
function daysLeftInForecastWindow(today: Date): number {
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  // Day 0 of the month after the window is the window's own last day.
  const windowEnd = new Date(today.getFullYear(), today.getMonth() + FORECAST_MONTHS, 0);
  return Math.round((windowEnd.getTime() - startOfToday.getTime()) / 86_400_000) + 1;
}

function usePushSubscriptions() {
  return useQuery({
    queryKey: ["notifications", "subscriptions"],
    queryFn: () => api.notifications.listSubscriptions(),
    staleTime: 10_000,
  });
}

function usePatchSubscription() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, triggers }: { id: number; triggers: string }) =>
      api.notifications.updateTriggers(id, triggers),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications", "subscriptions"] }),
  });
}

function Switch({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  label: string;
}) {
  return <Toggle checked={checked} onChange={onChange} label={label} disabled={disabled} />;
}

export function NotificationMatrixSection() {
  const t = useT();

  /* THE FALLBACK LOW-BALANCE THRESHOLD (#921). The raw string is what the reader typed — the same
     rule `MoneyInput` exists for, so a comma survives and a half-typed "12," does not become NaN.
     It is read once when the config arrives and not on every render, or a reader's keystrokes
     would be overwritten by the server's value on the next refetch. */
  const { data: systemConfig } = useSystemConfig();
  const updateConfig = useUpdateSystemConfig();
  const fixedBy = useFixedSetting();
  const [typedFallback, setTypedFallback] = useState<string | null>(null);
  const [fallbackMsg, setFallbackMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null,
  );
  /* REFUSED OUT LOUD, her answer B1 of 24 September 2026 (#1576): the Save was only switched off,
     so a figure it could not read was refused without a word. The sentence takes the hint's place
     (R10), as a span, because the row sets its hint in a paragraph of its own. */
  const [fallbackRefused, setFallbackRefused] = useState(false);
  /* DERIVED, NOT SEEDED BY AN EFFECT. Writing the server's value into state from a `useEffect` is
     the shape `react-hooks/set-state-in-effect` parks, and that list only ever shrinks — adding to
     it to make a run pass is exactly what its own message forbids. `null` means "the reader has
     not typed", so the field shows whatever the config currently holds and switches to their own
     text the moment they touch it. It also removes the bug the effect version had to guard
     against: a refetch landing mid-edit and overwriting what was being typed. */
  const fallbackInput =
    typedFallback ??
    (systemConfig?.low_balance_threshold === undefined
      ? ""
      : formatNumberInput(systemConfig.low_balance_threshold));
  const setFallbackInput = setTypedFallback;
  const fallbackParsed = parseMoney(fallbackInput, getActiveBcp47());
  /* HER SWITCH'S STATE. `low_balance_auto` is now read and written over /system/config the way
     `forecast_income_auto` already was; before this the key existed only in the .env. */
  /* UNDEFINED IS NOT "ON". The backend's own default is true, but `undefined` here means the
     SERVER does not know this field — an older backend against a newer dashboard — and reading
     that as "on" hides the amount field and its Save, so the screen offers no way to set the
     threshold and no way to say why. Falling back to the manual path degrades to exactly the
     behaviour this topic had before the switch existed, which is the failure that loses nothing.
     Measured: the review instance ran a backend from before the field and did precisely this —
     the switch read ON and every attempt to turn it off came back as a failed update. */
  const lowBalanceAuto = systemConfig?.low_balance_auto ?? false;
  const saveAuto = (next: boolean) => {
    setFallbackMsg(null);
    updateConfig.mutate(
      { low_balance_auto: next },
      {
        onSuccess: () => setFallbackMsg({ kind: "ok", text: t("settings.notifMatrix.saved") }),
        onError: () => setFallbackMsg({ kind: "error", text: t("common.actionFailed") }),
      },
    );
  };
  const saveFallback = () => {
    if (fallbackParsed === null) {
      setFallbackRefused(true);
      return;
    }
    setFallbackMsg(null);
    updateConfig.mutate(
      { low_balance_threshold: fallbackParsed },
      {
        onSuccess: () => setFallbackMsg({ kind: "ok", text: t("settings.notifMatrix.saved") }),
        onError: () => setFallbackMsg({ kind: "error", text: t("common.actionFailed") }),
      },
    );
  };

  const { data: subscriptions } = usePushSubscriptions();
  const patchSub = usePatchSubscription();

  // Web push subscribe/unsubscribe
  const webPush = useWebPush();
  const qc = useQueryClient();
  const [pushBusy, setPushBusy] = useState(false);
  const [testPushMsg, setTestPushMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null,
  );

  async function handleTestPush() {
    setPushBusy(true);
    setTestPushMsg(null);
    try {
      const result = await api.notifications.testPush();
      const text =
        result.sent > 0
          ? t("settings.notifMatrix.testPushSent", { count: result.sent })
          : result.total > 0
            ? t("settings.notifMatrix.testPushDeliveryFailed")
            : t("settings.notifMatrix.testPushNoSubs");
      setTestPushMsg({
        kind: result.sent > 0 ? "ok" : "error",
        text,
      });
    } catch {
      setTestPushMsg({ kind: "error", text: t("settings.notifMatrix.testPushError") });
    } finally {
      setPushBusy(false);
    }
  }

  async function handlePushToggle() {
    setPushBusy(true);
    try {
      if (webPush.state.subscribed) {
        await webPush.unsubscribe();
      } else {
        await webPush.subscribe("budget,sync_error,token_expiry,large_debit,daily_alerts");
      }
    } finally {
      setPushBusy(false);
      void qc.invalidateQueries({ queryKey: ["notifications", "subscriptions"] });
    }
  }

  // This browser's own row (#2065): the list holds every device, not only this one.
  const deviceSub =
    webPush.state.subscriptionId != null
      ? subscriptions?.find((s) => s.is_active && s.id === webPush.state.subscriptionId)
      : undefined;
  const [pushTriggers, setPushTriggers] = useState<Set<TriggerKey>>(new Set());
  /* A REFUSED SAVE IS UNDONE AND SAID (#1628). The switch used to stay where the reader put it,
     with no word, and since the re-sync below keys on a value a failed PATCH never changes, every
     later switch sent the refused set again: the grid stopped saving until a reload. */
  const [pushSaveFailed, setPushSaveFailed] = useState(false);

  useEffect(() => {
    if (deviceSub?.triggers) {
      const parts = deviceSub.triggers
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean) as TriggerKey[];
      setPushTriggers(new Set(parts));
    }
  }, [deviceSub?.triggers]);

  const pushSupported = webPush.state.supported && webPush.state.enabled && webPush.state.vapidKey;
  const hasPushSub = Boolean(pushSupported) && !!deviceSub;

  /* THE TWO COLUMNS, COUNTED — her panel 30. An event is "on" when it reaches the reader at
     all: in-app is always on for five of the eight and cannot be switched, push is whatever this
     browser's subscription carries, and nothing when it has none or push is unavailable.

     READ FROM `deviceSub` AND NOT FROM `pushTriggers`, which an effect fills one commit later —
     the figure would visibly flick from 5 to 6 as the subscription lands, and for the same reason
     it waits for the push hook as well as the list. The denominator is the row list's own length. */
  const eventsOn = TRIGGER_ROWS.filter(
    (row) =>
      row.inAppAlwaysOn ||
      (hasPushSub &&
        (deviceSub?.triggers ?? "")
          .split(",")
          .map((part) => part.trim())
          .includes(row.key)),
  ).length;
  useSettingsTopicState(
    subscriptions === undefined || webPush.state.loading
      ? null
      : {
          line: t("settings.notifMatrix.stateEventsOn", {
            count: eventsOn,
            total: TRIGGER_ROWS.length,
          }),
        },
  );

  /* THE FORECAST'S INPUTS. Both queries are already cached app-wide — the dashboard mounts them
     — so this screen adds no request of its own. */
  const { data: recurring } = useRecurringExpenses();
  const { data: envelopes } = useBudgetEnvelopes();
  const isOn = (key: TriggerKey): boolean =>
    TRIGGER_ROWS.some(
      (row) =>
        row.key === key &&
        (row.inAppAlwaysOn ||
          (hasPushSub &&
            (deviceSub?.triggers ?? "")
              .split(",")
              .map((part) => part.trim())
              .includes(key))),
    );
  const overspentNow = isOn("budget")
    ? (envelopes?.items ?? []).filter(
        (item) =>
          item.budgeted_amount > 0 &&
          item.spent_amount !== null &&
          item.spent_amount > item.budgeted_amount,
      ).length
    : 0;
  // The installation's month, not the browser's (#2118): the window the forecast counts and names.
  const forecastStart = installationToday();
  const forecastMonths = forecastMessagesByMonth(
    isOn("upcoming_bill") ? (recurring ?? []) : [],
    overspentNow,
    forecastStart,
  );
  const forecastTotal = forecastMonths.reduce((sum, count) => sum + count, 0);
  const forecastPeak = Math.max(...forecastMonths, 1);
  const forecastEnd = new Date(
    forecastStart.getFullYear(),
    forecastStart.getMonth() + FORECAST_MONTHS - 1,
    1,
  );
  const monthKeyOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  const forecastFrom = formatMonthLabel(monthKeyOf(forecastStart), "short");
  const forecastTo = formatMonthLabel(monthKeyOf(forecastEnd), "short");

  /* HER SECOND SENTENCE — answer 53. It names no event in advance: hers named the daily digest
     ("then it becomes 278"), which stops being true the moment that event is already on. So the
     sentence takes whichever SWITCHED-OFF event would add the most to the figure above, and when
     there is nothing left to switch on there is no second sentence at all.

     TWO CANDIDATES, not eight. Five of the rows reach the reader in the app whatever the
     subscription carries, so they can never be off; and the weekly copilot digest is not a push
     trigger at all (ALLOWED_PUSH_TRIGGERS in services/push_notifications.py), so this screen
     cannot switch it on and must not offer to. */
  const forecastAdds = (key: TriggerKey): number => {
    if (key !== "upcoming_bill") return daysLeftInForecastWindow(forecastStart);
    const withBills = forecastMessagesByMonth(recurring ?? [], 0, forecastStart);
    return withBills.reduce((sum, count) => sum + count, 0);
  };
  let forecastBiggestOff: { labelKey: string; adds: number } | null = null;
  for (const row of TRIGGER_ROWS) {
    if (row.key !== "upcoming_bill" && row.key !== "daily_alerts") continue;
    if (isOn(row.key)) continue;
    const adds = forecastAdds(row.key);
    if (adds > 0 && (forecastBiggestOff === null || adds > forecastBiggestOff.adds)) {
      forecastBiggestOff = { labelKey: row.labelKey, adds };
    }
  }
  const forecastSecondSentence = forecastBiggestOff
    ? t("settings.notifMatrix.forecastIfOn", {
        event: t(forecastBiggestOff.labelKey),
        total: forecastTotal + forecastBiggestOff.adds,
      })
    : null;

  function togglePush(key: TriggerKey) {
    if (!hasPushSub || !deviceSub) return;
    const previous = pushTriggers;
    const next = new Set(pushTriggers);
    if (next.has(key)) {
      next.delete(key);
    } else {
      next.add(key);
    }
    setPushTriggers(next);
    setPushSaveFailed(false);
    patchSub.mutate(
      { id: deviceSub.id, triggers: [...next].join(",") },
      {
        onError: () => {
          setPushTriggers(previous);
          setPushSaveFailed(true);
        },
      },
    );
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="notifications" />}
      bare
      icon={BellRing}
      title={t("settings.notifMatrix.title")}
      description={t("settings.notifMatrix.desc")}
    >
      {/* HER PANEL 14: the device bar, the matrix and the threshold are three things, and one card
        around all of them made the browser's push state read as the first row of the table. */}
      <div className="space-y-5">
        {/* Push notifications on this device — surfaced first so the toggle is easy to find. */}
        {pushSupported && (
          <section className="flex items-center justify-between gap-6 rounded-card border border-border bg-bg-tint px-5 py-4">
            <div className="flex items-center gap-2.5 min-w-0">
              {/* HER TILE IS THE APP'S TILE, and neutral: a bell that changed colour with the state
              said the same thing as the sentence beside it, in a colour the rest of the surface
              does not use for state. */}
              <CardTile icon={Smartphone} />
              <div className="min-w-0">
                <p className="text-xs font-medium text-text-primary leading-tight">
                  {t("settings.notifMatrix.pushDeviceTitle")}
                </p>
                <p
                  className={cn(
                    "hidden text-[11.5px] sm:block",
                    webPush.state.subscribed ? "text-income" : "text-text-muted",
                  )}
                >
                  {webPush.state.subscribed
                    ? t("settings.notifMatrix.pushDeviceActive")
                    : t("settings.notifMatrix.pushDeviceInactive")}
                </p>
              </div>
            </div>
            <button
              onClick={() => void handlePushToggle()}
              disabled={pushBusy || webPush.state.loading || webPush.state.permission === "denied"}
              className={cn(
                // Her house rules B and C of 17 September: no bell on a settings button, and a
                // text button takes the app's 9px radius.
                "flex-shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-pill text-xs font-medium transition-colors disabled:opacity-[var(--disabled-opacity)]",
                webPush.state.subscribed
                  ? "bg-bg-elevated text-text-secondary hover:bg-bg-tint"
                  : "bg-brand text-white hover:bg-brand/90",
                pushBusy && "is-waiting",
              )}
            >
              {webPush.state.subscribed ? t("push.disable") : t("push.enable")}
            </button>
            {/* HER TEST BUTTON LIVES IN THE DEVICE BAR, beside the switch it tests. At the foot of
              the section it was the last thing on a long page, three blocks away from the state it
              reports on. */}
            {webPush.state.subscribed && (
              <button
                onClick={() => void handleTestPush()}
                disabled={pushBusy}
                className={cn(
                  // Her house rules B and C of 17 September: words, not a glyph, and a text button
                  // is 9px — the full round belongs to a stand or a badge, never to a button.
                  "inline-flex flex-shrink-0 items-center gap-1.5 rounded-pill bg-bg-elevated px-[15px] py-[9px] text-[13px] font-medium text-text-secondary transition-colors hover:bg-bg-tint disabled:opacity-[var(--disabled-opacity)]",
                  pushBusy && "is-waiting",
                )}
              >
                {t("settings.notifMatrix.testPush")}
              </button>
            )}
          </section>
        )}
        {testPushMsg && (
          <p
            className={cn(
              "text-[11.5px]",
              testPushMsg.kind === "ok" ? "text-success" : "text-danger",
            )}
          >
            {testPushMsg.text}
          </p>
        )}
        {pushSupported && webPush.state.permission === "denied" && (
          <p className="mb-3 text-[11.5px] text-danger">{t("push.permissionDenied")}</p>
        )}
        {!pushSupported && (
          <p className="mb-4 rounded-input border border-border px-3.5 py-2.5 text-[11.5px] text-text-muted">
            {t("settings.notifMatrix.pushHint")}
          </p>
        )}
        <section className="card overflow-hidden p-0">
          {/* THE BAND RIDES THE MATRIX, not the device bar above it. The bar is a bar — tinted,
            no card edge — and panel 27 puts this sentence at the top of the first CARD. Without it
            rendered anywhere the band disappears silently on a `bare` section, and so does the
            action the head hands up: measured on the running build, this was the one topic of
            seventeen with no band at all. */}
          <SettingsIntroBand divided />
          {/* HER HEADER STRIP: inside the card and on the tint, so the three words name the three
          columns under them. Loose above an outlined box they were a caption for nothing, and two
          of them carried a 10px glyph that repeated the word beside it. */}
          <div className="border-b border-border bg-bg-elevated px-[22px] pb-[10px] pt-[9px]">
            <div className="grid grid-cols-[minmax(0,1fr)_92px_92px] items-center gap-4">
              <span className="label-micro-9">{t("settings.notifMatrix.colEvent")}</span>
              <span className="label-micro-9 text-center">
                <span className="hidden sm:inline">{t("settings.notifMatrix.colInApp")}</span>
                <span className="sm:hidden">{t("settings.notifMatrix.colInAppShort")}</span>
              </span>
              <span className="label-micro-9 text-center">
                <span className="hidden sm:inline">{t("settings.notifMatrix.colPush")}</span>
                <span className="sm:hidden">{t("settings.notifMatrix.colPushShort")}</span>
              </span>
            </div>
            {/* HER SENTENCE. The two columns are the whole question this screen answers, and nothing
            on the screen said what either one means. */}
            <p className="mt-[5px] text-[11.5px] leading-[1.45] text-text-muted">
              {t("settings.notifMatrix.columnsHint")}
            </p>
          </div>

          <div className="divide-y divide-border/60">
            {TRIGGER_ROWS.map((row) => {
              const pushOn = pushTriggers.has(row.key);
              return (
                <div
                  key={row.key}
                  className="grid grid-cols-[minmax(0,1fr)_92px_92px] items-center gap-4 px-[22px] py-[13px]"
                >
                  <div className="min-w-0">
                    <p className="text-[13px] leading-tight text-text-primary">{t(row.labelKey)}</p>
                    <p className="mt-0.5 text-[11.5px] leading-snug text-text-muted hidden sm:block">
                      {t(row.descKey)}
                    </p>
                  </div>
                  {/* In-App column */}
                  {/* A CHECK, NOT A PILL. Five of the eight rows are always on in the app, and a
                filled pill on five rows of eight reads as a control you could press. */}
                  <div className="flex justify-center">
                    {row.inAppAlwaysOn ? (
                      <span
                        title={t("settings.notifMatrix.inAppAlways")}
                        className="grid place-items-center text-income"
                      >
                        <Check size={13} strokeWidth={1.95} aria-hidden />
                      </span>
                    ) : (
                      <Minus
                        size={13}
                        strokeWidth={1.95}
                        className="text-text-subtle"
                        aria-hidden
                      />
                    )}
                  </div>
                  {/* Push column: a switch only where something sends the event (#1628). */}
                  <div className="flex justify-center">
                    {hasPushSub && row.pushDelivers ? (
                      <Switch
                        checked={pushOn}
                        onChange={() => togglePush(row.key)}
                        label={`${t(row.labelKey)} push`}
                        disabled={patchSub.isPending}
                      />
                    ) : (
                      <Minus size={12} className="text-text-muted/50" aria-hidden />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          {pushSaveFailed && (
            <p
              role="alert"
              className="border-t border-border px-[22px] py-[10px] text-[11.5px] text-danger"
            >
              {t("common.actionFailed")}
            </p>
          )}
        </section>

        {/* THE FALLBACK EVERY ACCOUNT FALLS BACK TO, and until now only an API client could set it
        (#921). `LOW_BALANCE_THRESHOLD` is what the low-balance alert uses for an account that
        carries no threshold of its own; `PATCH /system/config` could write it and so could the
        copilot, and no screen could. The five strings that used to front it were rendered by
        nothing and were deleted in the sweep that found this.

        IT BELONGS HERE rather than on its own card: the row it backs is in the grid directly
        above, so the number stands under the trigger it is about instead of in a second place a
        reader has to find. The per-account field on the account card stays the one most people
        will use — this is only what happens when that is empty.

        ZERO MEANS OFF, which is the backend's own rule (`services/alerts.py`), so the hint says so
        rather than leaving a reader to discover it from silence. */}
        <SettingRows>
          <SettingRow
            htmlFor="low-balance-fallback"
            label={t("settings.notifMatrix.lowBalanceFallback")}
            fixed={fixedBy("low_balance_auto", "low_balance_threshold")}
            hint={
              fallbackRefused ? (
                <span id={FALLBACK_REFUSAL_ID} role="alert" className="text-danger">
                  {t("common.amountUnreadable")}
                </span>
              ) : (
                t("settings.notifMatrix.lowBalanceFallbackHint")
              )
            }
            control={
              <>
                {/* HER SWITCH, and it gives a key a control it never had. `LOW_BALANCE_AUTO` has
                been in the backend all along — with it on, the alert works its own threshold out
                per account — but only the .env could reach it, so this screen offered an amount
                and no way to say "work it out yourself". With it on, the field and Save go away,
                because there is nothing left to type. */}
                <span className="text-[11.5px] text-text-muted">
                  {t("settings.notifMatrix.lowBalanceAuto")}
                </span>
                <Switch
                  checked={lowBalanceAuto}
                  onChange={() => void saveAuto(!lowBalanceAuto)}
                  label={t("settings.notifMatrix.lowBalanceAuto")}
                  disabled={updateConfig.isPending || !!fixedBy("low_balance_auto")}
                />
                {!lowBalanceAuto && (
                  <>
                    <MoneyInput
                      id="low-balance-fallback"
                      value={fallbackInput}
                      onValueChange={(raw) => {
                        setFallbackInput(raw);
                        setFallbackRefused(false);
                      }}
                      aria-label={t("settings.notifMatrix.lowBalanceFallback")}
                      disabled={!!fixedBy("low_balance_threshold")}
                      aria-invalid={fallbackRefused || undefined}
                      aria-describedby={fallbackRefused ? FALLBACK_REFUSAL_ID : undefined}
                      className={cn(
                        "input-base w-[130px] text-right",
                        fallbackRefused && REFUSED_RING,
                      )}
                    />
                    <button
                      type="button"
                      onClick={saveFallback}
                      disabled={
                        updateConfig.isPending ||
                        fallbackInput.trim() === "" ||
                        !!fixedBy("low_balance_threshold")
                      }
                      className={cn(
                        // Her house rule C of 17 September: a text button takes the app's 9px
                        // radius, not the input's 10px.
                        "inline-flex items-center gap-1.5 rounded-pill bg-bg-elevated px-3 py-1.5 text-xs font-medium text-text-secondary transition-colors hover:bg-bg-tint disabled:opacity-[var(--disabled-opacity)]",
                        updateConfig.isPending && "is-waiting",
                      )}
                    >
                      {updateConfig.isPending ? t("common.saving") : t("common.save")}
                    </button>
                  </>
                )}
                {fallbackMsg && (
                  <span
                    className={cn(
                      "text-[11.5px]",
                      fallbackMsg.kind === "ok" ? "text-success" : "text-danger",
                    )}
                  >
                    {fallbackMsg.text}
                  </span>
                )}
              </>
            }
          />
        </SettingRows>

        {forecastTotal > 0 ? (
          <SettingsWorking
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
            answer={
              <span className="tabular">
                {t("settings.notifMatrix.forecastAnswer", { count: forecastTotal })}
              </span>
            }
            aside={
              <div>
                <div className="flex h-[30px] items-end gap-[3px]" aria-hidden="true">
                  {forecastMonths.map((count, i) => (
                    <span
                      key={i}
                      className={cn(
                        "flex-1 rounded-[2px]",
                        count === forecastPeak
                          ? "bg-[color:rgb(var(--c-text-muted)/0.75)]"
                          : "bg-border-strong",
                      )}
                      style={{ height: `${Math.max(3, (count / forecastPeak) * 100)}%` }}
                    />
                  ))}
                </div>
                <span className="label-micro-9 mt-2 block">
                  {t("settings.notifMatrix.forecastCaption", {
                    from: forecastFrom,
                    to: forecastTo,
                  })}
                </span>
              </div>
            }
          >
            {/* ON THE SAME READING LINE AS THE FIRST, because her panel 14 runs the two sentences
              together in one line rather than stacking them. The leading space lives inside the
              expression: JSX drops whitespace that only carries a newline. */}
            <p>
              {t("settings.notifMatrix.forecastHint")}
              {forecastSecondSentence ? ` ${forecastSecondSentence}` : null}
            </p>
          </SettingsWorking>
        ) : null}
      </div>
    </SectionCard>
  );
}
