"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  ArrowLeftRight,
  Calendar,
  CalendarPlus,
  ChevronDown,
  RefreshCw,
  FilePenLine,
  Pin,
  RotateCcw,
} from "lucide-react";
import {
  useForecast,
  useRecurringExpenses,
  useSetRecurringOverride,
  useDeleteRecurringOverride,
} from "@/hooks/queries/dashboard";
import { useCategoryName } from "@/hooks/queries/categories";
import {
  cn,
  daysUntil,
  formatDate,
  formatEur,
  formatMonthLabel,
  formatMoney,
  formatPercent,
  toIsoDate,
} from "@/lib/utils";
import { installationToday, todayIso } from "@/lib/dates";
import { useChartColors } from "@/hooks/use-chart-colors";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardEmpty, CardSkeleton, CardStale } from "@/components/dashboard/card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import { MerchantLogo } from "@/components/ui/merchant-logo";
import { CardDrawer, drawerOpenCardClass, useCardDrawer } from "@/components/ui/card-drawer";
import { stroke16 } from "@/lib/icon-stroke";
import { useRestMode } from "@/hooks/use-rest-mode";
import type { RecurringExpense } from "@/lib/types";
import { recurringTab } from "@/lib/recurring-tab";
import { SubscriptionProfileDrawer } from "./subscription-profile-drawer";
import { vlak } from "@/lib/motion";
import { baan } from "@/lib/vorm";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";

type TabId = "subscriptions" | "fixed";

function itemKey(r: RecurringExpense): string {
  return `${r.key_kind}:${r.key_value}`;
}

/**
 * The calendar length of one cadence period, in days — what the WORD means, not a detection
 * threshold. It exists only to work out how many charges a rhythm accounts for over the span a
 * row already states.
 */
const CADENCE_DAYS: Record<RecurringExpense["cadence"], number> = {
  weekly: 7,
  monthly: 365 / 12,
  quarterly: 365 / 4,
  yearly: 365,
  // No band fits it (#2164): no rhythm to count by, so no count reason is given.
  unknown: Number.NaN,
};

/**
 * WHY THIS READING IS UNCERTAIN, in words — the point of her uncertain drawer. A "?" with no
 * reason is a shrug: it says something is off and leaves the reader nothing to weigh it with and
 * nothing to do about it.
 *
 * Every sentence here is DERIVED from the row and names the figure it rests on. Detection's
 * confidence is the average of three scores — how many charges were seen, how far the amounts
 * spread, how regular the intervals are — but only the average reaches the client, so the cause
 * is reconstructed from the fields that do arrive. The last rung says it cannot name one rather
 * than picking whichever sounds likely.
 */
/** Negate an amount for display, keeping an absence an absence: `-null` is `-0`, a real number,
 *  and formatMoney would print it as a confident € 0,00 rather than the dash. */
const neg = (value: number | null): number | null => (value === null ? null : -value);

/** Sum a column of amounts, or nothing at all when one of them could not be converted. A total
 *  that skipped the row it could not price would be lower than the truth and look ordinary. */
const sumOrNull = (values: (number | null)[]): number | null =>
  sumAmounts(values, getBaseCurrency());

function uncertaintyReason(r: RecurringExpense, t: ReturnType<typeof useT>): string | null {
  const period = CADENCE_DAYS[r.cadence];
  const first = new Date(`${r.first_date}T12:00:00`).getTime();
  const spanDays = (new Date(`${r.last_date}T12:00:00`).getTime() - first) / 86_400_000;
  // How many charges this rhythm accounts for over the span actually observed, both ends
  // counted. Rounding a COUNT of periods, not money.
  const expected = Math.round(spanDays / period) + 1;
  const since = formatDate(r.first_date);

  /* MORE CHARGES THAN THE RHYTHM ACCOUNTS FOR — her "twee afschrijvingen in dezelfde maand".
     Two inside one period is what a double reading looks like from out here. `expected` is at
     least 1, so this fires from two charges up and the plural in the sentence always holds. */
  if (r.occurrences > expected) {
    return t("subscriptions.reasonDouble", {
      count: r.occurrences,
      expected,
      date: since,
    });
  }

  /* THE AMOUNT ITSELF MOVES — as close to her "laatste twee verschilden € 3,40" as the response
     allows: it carries the last charge and the amount detection settled on, never the one before
     last. Compared with a half-cent tolerance, below which the two are the same amount at the
     precision they are printed in, and never with `==` on money. */
  // No amounts, no amount reason: the row's cadence reason still stands on its dates.
  if (r.last_amount === null || r.average_amount === null) return null;
  const gap = Math.abs(r.last_amount - r.average_amount);
  if (gap >= 0.005) {
    return t(
      r.last_amount > r.average_amount
        ? "subscriptions.reasonAmountHigher"
        : "subscriptions.reasonAmountLower",
      {
        diff: formatEur(gap, "exact"),
        usual: formatEur(r.average_amount, "exact"),
      },
    );
  }

  /* THE LEVEL STEPPED. `amount_trend` compares the first three charges with the last three, so a
     row whose last amount matches its median can still be a series that moved under it. Rounding
     a PERCENTAGE, which the money rule allows, at the 1% floor the trend badge above already
     uses. */
  if (r.amount_trend !== null && Math.abs(r.amount_trend) >= 1) {
    return t("subscriptions.reasonLevelMoved", {
      pct: Math.round(Math.abs(r.amount_trend)),
    });
  }

  // Fewer charges than the rhythm accounts for: periods went by without one.
  if (r.occurrences < expected) {
    return t("subscriptions.reasonSkipped", {
      count: r.occurrences,
      expected,
      date: since,
    });
  }

  /* Nothing we are sent points at a cause, so the sentence hands over the evidence rather than
     naming one. Which of the three scores pulled the confidence down is not in the response. */
  return t("subscriptions.reasonThin", { date: since });
}

function TrendBadge({ trend }: { trend: number | null }) {
  if (trend === null || Math.abs(trend) < 1) return null;
  const up = trend > 0;
  return (
    <span
      className={cn(
        // Her badge is a PILL at 600, and the sign is a real minus (U+2212) rather than a
        // hyphen — a hyphen is a word-joiner that happens to look like one, and beside a
        // tabular figure the two are visibly different widths.
        "flex-none rounded-full px-[7px] py-[2px] text-[10.5px] font-semibold tabular",
        up ? "bg-expense-soft text-expense" : "bg-income-soft text-income",
      )}
    >
      {up ? "+" : "\u2212"}
      {formatPercent(Math.abs(trend))}
    </span>
  );
}

function ItemRow({
  r,
  tab,
  isOverridden,
  onDrilldownSearch,
  onMove,
  onReset,
  onEdit,
}: {
  r: RecurringExpense;
  tab: TabId;
  isOverridden: boolean;
  onDrilldownSearch?: (s: string) => void;
  onMove: (key: string, to: TabId) => void;
  onReset: (key: string) => void;
  onEdit: (item: RecurringExpense) => void;
}) {
  const t = useT();
  const { getCategoryColor } = useChartColors();
  /* THE NAME IS LOOKED UP BY ID. `category_name` is the DATABASE name — English on every install
     — so a Dutch reader met "Groceries" on this row's meta line. */
  const catName = useCategoryName();
  const key = itemKey(r);
  const targetTab: TabId = tab === "subscriptions" ? "fixed" : "subscriptions";
  // R13: never a future date as the LAST charge. `last_date` comes from detection, and a
  // mis-parsed booking can put it ahead of today; calling that "last" states something the
  // data does not support, so the row falls back to carrying no date rather than a wrong one.
  const lastDate = r.last_date && r.last_date <= todayIso() ? r.last_date : null;
  /**
   * The date, WITH THE WORD IN FRONT OF IT. Her row says "volgt 1 aug" or "laatst 10 jul": a
   * bare date leaves the reader to work out whether they are looking at the last charge or the
   * next one, and those are opposite facts about the same amount.
   */
  const isNext = Boolean(r.next_expected_date && r.is_active);
  const metaDate = isNext
    ? formatDate(r.next_expected_date!)
    : lastDate
      ? formatDate(lastDate)
      : null;
  const showTrend = r.amount_trend !== null && Math.abs(r.amount_trend) >= 1;
  /* A subscription missing its contract end AND its notice period: the cancel-in-time reminder
     needs both, so it cannot fire for it. Her B12 of 5 October 2026: on one missing field the
     marker was noise on four rows of five. Only on the subscriptions side — a fixed cost has no
     renewal to miss. */
  const needsRenewalDate =
    tab === "subscriptions" && r.contract_end_date == null && r.notice_period_days == null;
  // One missing field is named in the row instead, as a link to the same editor (her B12).
  const missingField =
    tab !== "subscriptions" || needsRenewalDate
      ? null
      : r.contract_end_date == null
        ? "subscriptions.addEndDate"
        : r.notice_period_days == null
          ? "subscriptions.addNoticePeriod"
          : null;
  // Cancel-by deadline = contract end minus the notice period; surfaced when it
  // is approaching (within ~45 days and not yet passed), and only for an active
  // subscription, as the dashboard alert does (#2060).
  const cancelBy = (() => {
    if ((r.subscription_status ?? "active") !== "active") return null;
    if (!r.contract_end_date || r.notice_period_days == null) return null;
    const d = new Date(`${r.contract_end_date}T12:00:00`);
    d.setDate(d.getDate() - r.notice_period_days);
    const days = daysUntil(d);
    if (days < 0 || days > 45) return null;
    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    return { iso, days };
  })();

  return (
    /* `row-actionable` rather than three hand-rolled classes: her row lights up in
      `--c-bg-tint` with an 8px bleed over 140ms, and this was `--c-bg-elevated` (a full
      step darker) at 10px over 150ms. Two cards on the same board answered the pointer
      with two different greys at two different widths. */
    <li className="group row-actionable py-[7px]">
      <div className="flex items-start gap-2.5">
        <button
          className="relative mt-0.5 flex-shrink-0"
          onClick={onDrilldownSearch ? () => onDrilldownSearch(r.label) : undefined}
          tabIndex={onDrilldownSearch ? 0 : -1}
          title={r.label}
        >
          {/* HER `?`-MARKING — ijkpunt :883. An uncertain reading now stays in the list and
            in the total, so the row has to say which one it is: a 15px round mark on the
            merchant tile, with the reason in words rather than in the colour alone. */}
          {r.confidence < 0.5 && (
            <span
              className="absolute -right-[3px] -top-[3px] grid h-[15px] w-[15px] place-items-center rounded-full bg-bg-surface text-[9px] font-semibold text-text-muted shadow-soft"
              title={t("subscriptions.uncertainReading")}
            >
              ?<span className="sr-only">{t("subscriptions.uncertainReading")}</span>
            </span>
          )}
          {/* HER RING, and it is a SECOND channel rather than a replacement. Her own rule —
            "zaai het icoon, niet de tint" — is why the category word stays on the meta line
            below: --c1 to --c9 are not all separable under colour blindness and this card
            carries no legend, so the ring is the fast recognition and the word is what it
            says. 1.5px inset, her measure, so the mark keeps its full 26. */}
          <span
            className="grid place-items-center rounded-full"
            style={
              r.category_id
                ? {
                    boxShadow: `inset 0 0 0 1.5px ${getCategoryColor(r.category_id)}`,
                    borderRadius: "9999px",
                  }
                : undefined
            }
          >
            <MerchantLogo name={r.label} size={26} muted />
          </span>
        </button>

        <div className="min-w-0 flex-1 grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3">
          <div
            className={cn("min-w-0", onDrilldownSearch && "cursor-pointer")}
            onClick={onDrilldownSearch ? () => onDrilldownSearch(r.label) : undefined}
            role={onDrilldownSearch ? "button" : undefined}
            tabIndex={onDrilldownSearch ? 0 : undefined}
            onKeyDown={
              onDrilldownSearch
                ? (e) => {
                    // A key on a control inside the block (the marker, a hover action) is its own.
                    if (e.target !== e.currentTarget) return;
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onDrilldownSearch(r.label);
                    }
                  }
                : undefined
            }
          >
            <div className="flex items-start gap-1.5 min-w-0">
              <p className="min-w-0 flex-1 text-[13px] font-semibold text-text-primary leading-tight whitespace-normal break-words">
                {r.label}
              </p>
              {showTrend && <TrendBadge trend={r.amount_trend} />}
              {/* THE MARKER, not a sentence. Her round-7 ruling moved the renewal nudge off the
                card and onto the row of the item that is missing the date: the riser note there
                is an INSIGHT — it says something the reader did not know — and a nudge is a
                TASK, asking them to fill something in. Sharing one place, the insight loses. And
                "set a renewal date" is not a statement about your money, it is record-keeping,
                so it belongs where you edit the item.

                Silent, therefore: the badge slot the deadline already uses, in muted ink, with
                no number and no words. What it says lives in its label; clicking it opens the
                editor. R19's shape — severity inside the row, not in the zone around it. */}
              {needsRenewalDate && (
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onEdit(r);
                  }}
                  aria-label={t("subscriptions.renewalNudge")}
                  title={t("subscriptions.renewalNudge")}
                  className="inline-flex flex-shrink-0 items-center rounded-pill border border-border-soft px-1.5 py-0 text-text-muted transition-colors hover:border-border hover:text-text-secondary"
                >
                  <CalendarPlus size={9} />
                </button>
              )}
              {/* ON THE NAME LINE, where the marker stands: the meta line below gives way to the
                hover actions, so a link there could not be clicked. */}
              {missingField && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onEdit(r);
                  }}
                  className="flex-shrink-0 whitespace-nowrap text-[11.5px] leading-tight text-text-secondary underline-offset-2 hover:underline"
                >
                  {t(missingField)}
                </button>
              )}
              {cancelBy && (
                <span
                  className={cn(
                    "inline-flex items-center gap-0.5 flex-shrink-0 rounded-pill border px-1.5 py-0 text-[9px] font-semibold",
                    cancelBy.days <= 7
                      ? "border-danger/30 bg-danger-soft text-danger"
                      : "border-warn/30 bg-warn-soft text-warn",
                  )}
                  title={t("subscriptions.cancelBy", {
                    date: formatDate(cancelBy.iso),
                  })}
                >
                  <Calendar size={9} />
                  {`${cancelBy.days}d`}
                </span>
              )}
            </div>

            <div className="relative mt-0.5 min-h-4">
              <div className="absolute inset-0 flex items-center gap-2 whitespace-nowrap text-[10.5px] text-text-muted overflow-hidden transition-opacity duration-[var(--t-vinger)] group-hover:opacity-0">
                {/* STOPPED, SAID ON THE ROW (#2924): its amount stays the last charge while the tab's
                   total leaves it out, so the row names the status the reader chose. */}
                {r.stopped_by_reader && (
                  <span className="flex-shrink-0 font-semibold text-text-secondary">
                    {r.subscription_status === "canceled"
                      ? t("txnDetail.subscriptionStatusCanceled")
                      : t("txnDetail.subscriptionStatusPaused")}
                  </span>
                )}
                {metaDate ? (
                  <span className="inline-flex items-center gap-1 flex-shrink-0">
                    <Calendar size={9} />
                    {isNext ? t("subscriptions.dateNext") : t("subscriptions.dateLast")} {metaDate}
                  </span>
                ) : (
                  <span className="flex-shrink-0">
                    {t("subscriptions.occurrences", { count: r.occurrences })}
                  </span>
                )}
                {/* category-name-ok: a presence guard, not a render — the name it gates is
                    resolved four lines down. `r.category_id` joins it so TypeScript narrows both
                    fields here, which is why the render below needs no fallback: an empty string
                    must never be handed to a glossary lookup as though it were an id. */}
                {r.category_id && r.category_name && (
                  <>
                    <span aria-hidden className="flex-shrink-0">
                      ·
                    </span>
                    <span className="truncate min-w-0">
                      {catName(r.category_id, r.category_name)}
                    </span>
                  </>
                )}
                {isOverridden && (
                  /* A MARK, AND NOT A PENCIL. This said "you moved this one yourself" with a pen
                     glyph — the sign for "you can change something here" — three pixels from where
                     the real edit button appears on hover. Her own diagnosis, and it is the second
                     half of the pair the gates keep catching: a control that looks like a mark,
                     and a mark that looks like a control. A pin says pinned, which is what a tab
                     override is, and it cannot be mistaken for the thing beside it. The tooltip
                     stays what it should be: the explanation, not the only place the meaning
                     lives. */
                  <span
                    className="inline-flex flex-shrink-0 items-center text-text-muted"
                    title={t("subscriptions.manuallyManaged")}
                  >
                    <Pin size={10} />
                  </span>
                )}
              </div>

              <div className="absolute inset-0 flex items-center gap-1 opacity-0 pointer-events-none transition-opacity duration-[var(--t-vinger)] group-hover:opacity-100 group-hover:pointer-events-auto">
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onEdit(r);
                  }}
                  title={t("subscriptions.editMetadata")}
                  className="w-5 h-5 flex items-center justify-center rounded text-text-muted hover:text-accent hover:bg-accent/10 transition-colors"
                >
                  <FilePenLine size={10} />
                </button>
                {isOverridden && (
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      onReset(key);
                    }}
                    title={t("subscriptions.resetOverride")}
                    className="w-5 h-5 flex items-center justify-center rounded text-text-muted hover:text-text-primary hover:bg-bg-elevated transition-colors"
                  >
                    <RotateCcw size={10} />
                  </button>
                )}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onMove(key, targetTab);
                  }}
                  title={
                    tab === "subscriptions"
                      ? t("subscriptions.moveToFixed")
                      : t("subscriptions.moveToSubscriptions")
                  }
                  className="w-5 h-5 flex items-center justify-center rounded text-text-muted hover:text-accent hover:bg-accent/10 transition-colors"
                >
                  <ArrowLeftRight size={10} />
                </button>
              </div>
            </div>
          </div>

          <div className="flex min-w-[128px] flex-col items-end text-right">
            <p
              className="text-[13px] num tabular text-expense leading-tight min-w-[64px] text-right"
              title={`${t("subscriptions.medianAmount")}: ${formatMoney(neg(r.average_amount))}`}
            >
              {formatMoney(neg(r.last_amount))}
            </p>
            {/* R0 — her prose keeps a yearly amount per row and her markup removes it, and her
              own note says why: "the column is now the DATE". The year is the card's ANSWER; a
              second copy of it on every row turns the one figure that should shock into a column
              you skim past. */}
          </div>
        </div>
      </div>
    </li>
  );
}

function currentIsoMonth(): string {
  const now = installationToday();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

/**
 * ONE DAY IN THE STILL-TO-COME DRAWER, and its own way of giving ground.
 *
 * HER ORDER, and it is the reading-line argument again: what goes must be the least load-bearing
 * thing. First the full line — day, every name with its group, the day's total. Too long, and the
 * GROUPS go, all of them on that row at once. Only if it is still too long does the truncation
 * reach the names.
 *
 * "Vattenfall Vaste koste…" was the shape that made the rule: it lost both halves in one cut — a
 * qualification cut in half, and a name damaged. The name is what the reader recognises the charge
 * by; the group only says which kind it is, and that is derivable. So the group is what goes.
 *
 * ALL OF THEM AT ONCE on a row: a day with four names of which two still carry a group reads as a
 * fault rather than as a shortening.
 *
 * AND ONLY ON A ROW THAT WOULD OTHERWISE CUT. This is not a second form of the drawer — it is the
 * same shortening the tooltips do: it appears where it is needed and nowhere else.
 *
 * The measurement runs the FULL form first every time, so a column that grows back gets its groups
 * back. `dropGroups` only ever goes false -> true within one render pass, which is what keeps the
 * effect from measuring itself in a loop.
 */
function UpcomingDayRow({
  day,
}: {
  day: { date: string; total: number | null; items: { label: string; group: string | null }[] };
}) {
  const namesRef = useRef<HTMLSpanElement>(null);
  const [dropGroups, setDropGroups] = useState(false);

  /* The deps are the three things that can change what fits: the flag itself, so the pass that
     removed the groups gets re-measured, and the day's own content. Leaving the array off does
     the same work and trips the exhaustive-deps rule for a real reason — a layout effect that
     sets state on every render is one wrong condition away from a loop. The early return on
     `dropGroups` is that condition, and naming the deps makes it checkable rather than trusted. */
  useLayoutEffect(() => {
    const el = namesRef.current;
    if (!el || dropGroups) return;
    if (el.scrollWidth > el.clientWidth + 1) setDropGroups(true);
  }, [dropGroups, day.date, day.items.length]);

  useEffect(() => {
    const el = namesRef.current;
    if (!el) return;
    // Feature-detected: jsdom has no ResizeObserver, and constructing it unguarded takes the
    // render down with it (accounts-bar.tsx:179 learned that once for the whole app).
    const ro =
      typeof ResizeObserver === "function" ? new ResizeObserver(() => setDropGroups(false)) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  return (
    <div className="flex items-baseline gap-[10px]">
      <span className="w-[44px] flex-none text-[11.5px] text-text-muted">
        {formatDate(day.date)}
      </span>
      <span
        ref={namesRef}
        className="min-w-0 flex-1 truncate text-[13px] text-text-primary"
        title={day.items.map((item) => item.label).join(" · ")}
      >
        {day.items.map((item, i) => (
          <span key={`${item.label}-${i}`}>
            {i > 0 && <span className="text-text-muted"> · </span>}
            {item.label}
            {item.group && !dropGroups && (
              <span className="text-[10.5px] text-text-muted"> {item.group}</span>
            )}
          </span>
        ))}
      </span>
      {/* Cents, like her own E2 here: this drawer is the working behind the "still to come"
          figure above it, and a total the reader cannot add up from the rows under it is not
          working. */}
      <span className="num tabular flex-none text-[13px]">
        {formatEur(neg(day.total), "exact")}
      </span>
    </div>
  );
}

export function SubscriptionsCard({
  onDrilldownSearch,
}: {
  onDrilldownSearch?: (search: string) => void;
} = {}) {
  const t = useT();
  const confirm = useConfirm();
  const catName = useCategoryName();
  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useRecurringExpenses();
  const { data: forecast } = useForecast();
  // Stable for the render: outside the memo it would be a new `Date` every pass.
  const today = useMemo(() => installationToday(), []);
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, (data?.length ?? 0) > 0);
  const { errored, showStale } = useStaleFallback(isError, (data?.length ?? 0) > 0);
  const setOverrideMutation = useSetRecurringOverride();
  const deleteOverrideMutation = useDeleteRecurringOverride();
  /* What the READER picked, `null` while they have not. The card's own answer to "which tab"
     is the one with the largest total (see `biggestTab`), and a state seeded with a side would
     silently outrank that. */
  const [userPickedTab, setUserPickedTab] = useState<TabId | null>(null);
  const [showUncertain, setShowUncertain] = useState(false);
  /* The trigger has to NAME what it opens: `aria-expanded` alone tells a screen-reader user
     THAT something opened and never WHAT, so the announcement stops at "expanded" and the
     panel it refers to cannot be reached from there. A literal id, not `useId()` — the
     drawer key is already unique per card and there is exactly one of each on the board. */
  const uncertainId = "subscriptions-uncertain";
  const upcomingId = "subscriptions-upcoming";
  const [showAllRows, setShowAllRows] = useState(false);
  const [showAllDays, setShowAllDays] = useState(false);
  const [editorItem, setEditorItem] = useState<RecurringExpense | null>(null);
  const { rest } = useRestMode();
  const { open: upcomingOpen, toggle: toggleUpcoming } = useCardDrawer("subscriptions-upcoming");

  // R17: the tabs and the uncertain disclosure leave with the list they belong to, so the STATE
  // they own has to leave too. Hiding it alone strands the reader: they come back to a tab they
  // never saw switch, or to an uncertain list they did not open, with no control left to undo it.
  useEffect(() => {
    if (!rest) return;
    setUserPickedTab(null);
    setShowUncertain(false);
    setShowAllRows(false);
    setShowAllDays(false);
  }, [rest]);

  const overrides = useMemo(() => {
    const map: Record<string, TabId> = {};
    for (const r of data ?? []) {
      if (r.tab_override === "subscriptions" || r.tab_override === "fixed") {
        map[itemKey(r)] = r.tab_override as TabId;
      }
    }
    return map;
  }, [data]);

  const move = useCallback(
    (key: string, to: TabId) => {
      const r = (data ?? []).find((item) => itemKey(item) === key);
      if (!r) return;
      setOverrideMutation.mutate({
        keyKind: r.key_kind,
        keyValue: r.key_value,
        tab: to,
      });
    },
    [setOverrideMutation, data],
  );

  // R14 — a DIALOG, and deliberately not an undo. This deletes the counterparty's override row,
  // and the only write-back is a plain tab pin: it cannot say whether the entry was forced into
  // the list, nor under which label. An undo would put back a weaker override wearing the same
  // name, so the guard stays in front of the delete instead.
  const reset = useCallback(
    async (key: string) => {
      const r = (data ?? []).find((item) => itemKey(item) === key);
      if (!r) return;
      const ok = await confirm({
        title: t("subscriptions.resetOverrideTitle"),
        message: t("subscriptions.resetOverrideConfirm", { label: r.label }),
        confirmLabel: t("subscriptions.resetOverride"),
        tone: "danger",
      });
      if (!ok) return;
      deleteOverrideMutation.mutate({
        keyKind: r.key_kind,
        keyValue: r.key_value,
      });
    },
    [confirm, deleteOverrideMutation, data, t],
  );

  const items = useMemo(() => data ?? [], [data]);
  /**
   * HER E5, and she calls it one defect rather than two: uncertain items were filtered OUT of
   * the list and counted IN the total, so the count never matched what was on screen.
   *
   * "Onzeker" means we do not know the amount precisely — not that it will not happen. So an
   * uncertain item belongs in the list, marked in its own row, and in the total, with the
   * drawer foot saying so. TERMINATED is the opposite case: no future payment, so putting it in
   * a monthly total states a cost that is not coming. Her fixture has no terminated items, which
   * is why her mock had no counterpart — a gap in the fixture, not a decision.
   */
  const activeItems = items.filter((r) => r.is_active);
  const uncertain = items.filter((r) => r.is_active && r.confidence < 0.5);

  function effectiveTab(r: RecurringExpense): TabId {
    // 1. Explicit user choice always wins. 2. Otherwise trust the backend's
    // signal-scoring classification (the single source of truth, which weighs
    // category names + provider labels far better than a hardcoded id list).
    // One rule for the phone, the report and the copilot too (#1338).
    return recurringTab(r, overrides[itemKey(r)]);
  }

  const subscriptions = activeItems.filter((r) => effectiveTab(r) === "subscriptions");
  const fixedCosts = activeItems.filter((r) => effectiveTab(r) === "fixed");

  /**
   * WHICH GROUP a still-to-come charge belongs to — her drawer's third column.
   *
   * The forecast's upcoming entries carry no group of their own, so it is looked up on the
   * recurring item of the same name: both lists come out of ONE detection pass through the
   * same display-name map, so the labels are the same strings. Two items that clean up to the
   * same name and sit in different tabs cannot be told apart from here, and then the row
   * carries no group rather than a guessed one.
   */
  const groupByLabel = new Map<string, TabId | null>();
  for (const r of activeItems) {
    const tab = effectiveTab(r);
    const seen = groupByLabel.get(r.label);
    groupByLabel.set(r.label, seen === undefined || seen === tab ? tab : null);
  }
  /** Her group column's words are the tabs' own, so a drawer row names the list it sits in. */
  const upcomingGroup = (label: string): string | null => {
    const tab = groupByLabel.get(label);
    if (!tab) return null;
    return tab === "subscriptions"
      ? t("subscriptions.sectionSubscriptions")
      : t("subscriptions.sectionFixedCosts");
  };

  /* NOT A BILL THE READER STOPPED (#2825, TIME-3): "still to come" below leaves it out, as the
     forecast does, so a total that kept it put its month in "charged", money that never left. One
     that was charged this month before it was stopped stays: that money did leave. */
  const thisMonth = todayIso().slice(0, 7);
  const monthlyTotal = sumOrNull(
    activeItems
      .filter((r) => !r.stopped_by_reader || (r.last_date ?? "").startsWith(thisMonth))
      .map((r) => r.monthly_equivalent),
  );
  /* WHAT KEEPS COMING (#2904). The month's bar above keeps a bill stopped after this month's
     charge, because that money did leave. A figure of what the recurring set costs from now on -- a
     month, a year, a year against the one before, a tab's total, the count -- drops it at once: it
     costs nothing more. It was there until the month ended. */
  const running = activeItems.filter((r) => !r.stopped_by_reader);
  const runningMonthly = sumOrNull(running.map((r) => r.monthly_equivalent));
  // The one that rose most, and only if it rose enough to be worth a signal. R16 allows ONE per
  // card, so this picks the loudest rather than counting how many moved.
  const RISE_SIGNAL_PCT = 10;
  /**
   * ...AND a floor in euros. Her addition, and the reason is that percentages are rudderless at
   * small amounts: without it a subscription going from € 4,00 to € 4,50 earns a signal on the
   * card. A rise has to be both proportionally and absolutely worth looking at.
   */
  const RISE_SIGNAL_EUR = 25;
  /**
   * THE ITEM'S OWN YEAR (#1818, the owner's decision of 1 October 2026). Its sentence names the
   * item's own two amounts — "€ 140 a month instead of € 100" — so the percentage, the before and
   * the after have to be one fact: the year pair the trend line below, the Insights pill and the
   * copilot read (#1453). It was `amount_trend`, the first three charges against the last three,
   * under a sentence that said "than last year" and beside a pill that named the same bill's rise
   * from the year pair. An item with no charge a year back has no last year to name, so it does
   * not light the tile.
   */
  const biggestRise = running.reduce<{
    item: (typeof running)[number];
    pct: number;
    before: number;
    after: number;
  } | null>((best, r) => {
    // A rise of an unknown amount is not a rise this signal can name — it has a euro floor.
    const after = r.monthly_equivalent;
    const before = r.monthly_equivalent_year_ago;
    if (after === null || before == null || before <= 0) return best;
    const grew = after - before;
    const pct = (grew / before) * 100;
    if (pct < RISE_SIGNAL_PCT || grew < RISE_SIGNAL_EUR) return best;
    return best && best.pct >= pct ? best : { item: r, pct, before, after };
  }, null);
  const yearlyTotal = runningMonthly === null ? null : runningMonthly * 12;

  /**
   * HER TREND CLAUSE — "€ 1.164 meer dan vorig jaar, want je lasten stegen van € 417 naar € 514
   * per maand" — and the reason she wants it is that it is the only figure on this card a reader
   * cannot work out from the rest of it.
   *
   * SAME BASKET ON BOTH SIDES. Only items with a payment from about a year back carry
   * `monthly_equivalent_year_ago`, and the ones without are left out of the "now" side too. Adding
   * a subscription that started in March to the "now" total and nothing to the "then" total would
   * report its whole price as a price RISE, which is the same defect class as counting an
   * uncertain reading in a total it is filtered out of.
   *
   * When the basket is not everything, the sentence says so rather than implying the card's own
   * monthly figure — the reading line above states € X a month, and "van A naar B" with a B that
   * is neither would be two different totals under one heading.
   */
  const yearOverYear = (() => {
    const known = running.filter((r) => r.monthly_equivalent_year_ago != null);
    /* UNDER TWO KNOWN ITEMS THERE IS NO SENTENCE — her ruling of 11 August, and it is the same
       rule as round 9's "no item known for a year means no clause, not zero items", carried one
       step further. A trend across ONE item is not a trend; it is a single amount that changed,
       and the sentence would read "on the 1 we have known for a year".

       That is also how the wrong singular disappears without being rewritten: with `count` never
       below two the plural is the only form that can fire, so the singular is not corrected but
       made UNREACHABLE. Her preferred shape for this kind of defect. */
    if (known.length < 2) return null;
    const base = getBaseCurrency();
    const before =
      sumAmounts(
        known.map((r) => r.monthly_equivalent_year_ago),
        base,
      ) ?? 0;
    const after =
      sumAmounts(
        known.map((r) => r.monthly_equivalent),
        base,
      ) ?? Number.NaN;
    const delta = (sumAmounts([after, -before], base) ?? Number.NaN) * 12;
    // A move of less than a euro a month over a whole year is noise dressed as news.
    if (Math.abs(delta) < 12) return null;
    return {
      before,
      after,
      delta: Math.abs(delta),
      up: delta > 0,
      count: known.length,
      partial: known.length < running.length,
    };
  })();

  const tabs: { id: TabId; label: string; count: number }[] = [
    {
      id: "subscriptions",
      label: t("subscriptions.sectionSubscriptions"),
      // What keeps coming, as the subtitle counts it (#2924): a stopped row is listed, not counted.
      count: subscriptions.filter((r) => !r.stopped_by_reader).length,
    },
    {
      id: "fixed",
      label: t("subscriptions.sectionFixedCosts"),
      count: fixedCosts.filter((r) => !r.stopped_by_reader).length,
    },
  ];

  /**
   * WHICH TAB OPENS: the one with the largest total. Her ruling, round 7.
   *
   * Not Subscriptions and not Fixed costs — the bigger of the two, recomputed every render from
   * the data of the moment. No memory, no remembered preference. It is the same rule that governs
   * colour on this board: categories are RANKS BY SIZE, not names (R2), and a card that opens on
   * a fixed side answers with whichever list happens to be first rather than with where the money
   * is. Her file opens on Fixed costs because that is the larger one in HER data; for a reader
   * with many subscriptions and a low rent it is the other.
   *
   * `null` until the data arrives, so the first paint does not pick a side and then jump.
   */
  const biggestTab: TabId | null =
    !data || (!subscriptions.length && !fixedCosts.length)
      ? null
      : // An empty list never opens, also when the other's bills are all stopped and cost nothing.
        !subscriptions.length
        ? "fixed"
        : !fixedCosts.length
          ? "subscriptions"
          : // Which tab opens first is a choice, not a figure on screen, so it is decided on the
            // rows that could be priced rather than refusing to open at all.
            // A stopped bill costs nothing from now on (#2904), so it does not pull the card open on
            // a tab whose total is nothing.
            (sumAmounts(
                subscriptions.map((r) => (r.stopped_by_reader ? 0 : (r.monthly_equivalent ?? 0))),
                getBaseCurrency(),
              ) ?? 0) >=
              (sumAmounts(
                fixedCosts.map((r) => (r.stopped_by_reader ? 0 : (r.monthly_equivalent ?? 0))),
                getBaseCurrency(),
              ) ?? 0)
            ? "subscriptions"
            : "fixed";
  const shownTab = userPickedTab ?? biggestTab ?? "subscriptions";

  const activeList = shownTab === "subscriptions" ? subscriptions : fixedCosts;
  const groupMonthly = sumOrNull(
    activeList.filter((r) => !r.stopped_by_reader).map((r) => r.monthly_equivalent),
  );
  // Five rows is the base and the card does not scroll — her line, and the same rule the trends
  // ribbon follows. The rest is offered, not hidden.
  const VISIBLE_ROWS = 5;
  const shownList = showAllRows ? activeList : activeList.slice(0, VISIBLE_ROWS);
  const restRows = activeList.length - shownList.length;

  /**
   * HOW FAR THIS MONTH'S RECURRING CHARGES HAVE RUN — her "afgeschreven / te gaan" bar.
   *
   * This is what the separate *Upcoming payments* card was for, and it belongs here: what is
   * still to come is a property of the recurring set, not a card of its own. The forecast lists
   * the charges it still expects before the month is out; everything else in the monthly total
   * has already gone. So the bar answers a question the year figure cannot — you owe € 514 a
   * month, and € 168 of it has not left yet.
   */
  const upcoming = useMemo(() => {
    const endOfMonth = new Date(today.getFullYear(), today.getMonth() + 1, 0);
    const last = toIsoDate(endOfMonth);
    /* NO LOWER BOUND (#1639). The forecast keeps a bill whose day has passed until the bank books
       it (#1608), so an entry dated before today is a charge still owed. Taken from today on only,
       it fell out of this list and into "charged" while its money was still in the account. */
    return (forecast?.upcoming_recurring ?? [])
      .filter((p) => p.expected_date <= last)
      .sort((a, b) => a.expected_date.localeCompare(b.expected_date));
  }, [forecast?.upcoming_recurring, today]);
  const stillToCome = useMemo(
    () => sumOrNull(upcoming.map((p) => (p.amount === null ? null : Math.abs(p.amount)))),
    [upcoming],
  );
  // Both operands are figures on this card; if either is withheld so is what they make.
  const charged =
    monthlyTotal === null || stillToCome === null ? null : Math.max(0, monthlyTotal - stillToCome);

  /**
   * WHAT IS STILL COMING, BY DAY — her ruling of 10 August, and the reason is what the reader
   * does: "je plant per dag, niet per incasso". A list of one row per direct debit gets longer
   * with every subscription and never says anything the day above it did not; measured here, 11
   * payments over 6 days, and both numbers only grow.
   *
   * ONE FORM, ALWAYS. No threshold above which it switches to days — a drawer that looks
   * different at five payments than at six is a shape nobody can predict, which is the same
   * objection that took the changing confirm button out.
   *
   * The GROUP does not go. It never belonged to the day; it belongs to the name, so it sits
   * behind each name — one name on a quiet day, several on a busy one — and you can still see
   * whether a charge is a subscription or a fixed cost.
   */
  const upcomingDays = (() => {
    const byDay = new Map<
      string,
      { total: number | null; items: { label: string; group: string | null }[] }
    >();
    for (const u of upcoming) {
      const day = byDay.get(u.expected_date) ?? { total: 0 as number | null, items: [] };
      // One unpriceable charge on a day makes that day's total unanswerable — the charge is still
      // listed by name, because it is still coming.
      day.total = sumAmounts(
        [day.total, u.amount === null ? null : Math.abs(u.amount)],
        getBaseCurrency(),
      );
      day.items.push({ label: u.label, group: upcomingGroup(u.label) });
      byDay.set(u.expected_date, day);
    }
    return [...byDay.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([date, day]) => ({ date, ...day }));
  })();
  /** Four days, hers. The button counts the PAYMENTS, because that is what the reader was told
   *  the drawer holds — the row above it says how many are still coming. */
  const UPCOMING_DAYS_SHOWN = 4;
  const shownDays = showAllDays ? upcomingDays : upcomingDays.slice(0, UPCOMING_DAYS_SHOWN);

  const chargedPct =
    monthlyTotal !== null && monthlyTotal > 0 && charged !== null
      ? Math.min(100, (charged / monthlyTotal) * 100)
      : 0;
  const resolvedEditorItem = useMemo(() => {
    if (!editorItem) {
      return null;
    }
    return items.find((candidate) => itemKey(candidate) === itemKey(editorItem)) ?? editorItem;
  }, [editorItem, items]);

  // A refresh keeps the figures, at 60% — it does not swap them for a skeleton. The class goes on
  // the answer and on the detail block themselves rather than on a wrapper around both: the card
  // is a flex column with a 17px gap, and a wrapper would collapse the two into one item of it.
  const dimClass = dimmed ? "opacity-60 transition-opacity" : undefined;

  /* ONE VALUE for the tile and for the reading line. Her rule: a lit tile has a reason, the
     reason is a clause, and that clause leads — clauses are shed from the back, so a reason at
     the back is the first thing a narrow column throws away. */
  /* A TILE THAT CANNOT EXPLAIN ITSELF DOES NOT LIGHT. The head renders in every state so the card
     keeps its height; the reading line lives inside the non-error branch. So in the error state
     the tile stayed filled — the signal is computed from CACHED data, which is exactly what
     survives a failed refetch — with its reason nowhere on the card. And nowhere for a screen
     reader either: the tile's spoken copy was removed on the reasoning that the reading line now
     always carries the sentence, and that reasoning did not survive this state. My defect, from
     11 August. One token, on the value both siblings already share. */
  const signalValue = biggestRise
    ? {
        kind: "attention" as const,
        // Rounding a PERCENTAGE, which the money rule allows; the two amounts are the item's own.
        reason: t("subscriptions.signalReason", {
          name: biggestRise.item.label,
          pct: Math.round(biggestRise.pct),
          after: formatEur(biggestRise.after, "row"),
          before: formatEur(biggestRise.before, "row"),
        }),
      }
    : undefined;
  const signal = errored ? undefined : signalValue;

  return (
    <section className={cn("card flex flex-col gap-[17px]", drawerOpenCardClass(upcomingOpen))}>
      <CardHeader
        icon={RefreshCw}
        title={t("subscriptions.titleRecurring")}
        // R16: bronze, and only when something actually went up. The reason is the item that
        // rose most — a signal that says "something changed" without saying what is a colour
        // the reader has to open the card to understand.
        signal={signal}
        // R17: the subtitle is DETAIL. "Monthly subscriptions and regular fixed costs" describes
        // the card, it does not answer it — and it is not an R18 anchor either, because the
        // reading line below already carries one ("as of today"). Passed as undefined rather than
        // marked with a CardDetail: CardHeader owns that element, and a marker inside it would
        // leave the subtitle's own 2px offset standing under the title.
        /* Her subtitle is the COUNT and the MONTH — "12 posten · juli 2026". Ours named the two
           kinds, which is the enumeration the name *Terugkerend* exists to replace: "abonnementen
           en vaste lasten" says twice, in the subtitle, what the title stopped saying. The month
           is this card's own anchor (kaarten.json: `volgtPeriode: false`, "ankert op vandaag"), so
           it says which month the bar and the still-to-come row are about rather than repeating
           the period in the page header. */
        subtitle={
          rest
            ? undefined
            : t("subscriptions.subtitleMonth", {
                count: running.length,
                month: formatMonthLabel(currentIsoMonth()),
              })
        }
      />

      {/* The card's ANSWER is the MONTHLY figure — that is the number you decide on — and the
        reading line carries what it is made of and what it comes to over a year. It was the
        other way round, with the yearly total as the answer; her card puts the one you act on
        first and the annual consequence in the line under it. */}
      {/* Gated on the FIGURES, not on `isLoading` — a refresh that still has last run's items
        keeps showing them (dimmed) instead of blanking the answer it already knew. A FAILED
        refresh is the other case: the error takes the answer's place as well as the body's, so
        the card never prints a figure above a line saying it could not be refreshed. */}
      {!errored && items.length > 0 && (
        /* THE ANSWER IS THE YEARLY FIGURE, and her reason is the whole point of the card: a
           subscription's monthly amount is not news, the annual total is. € 514 a month reads as
           small; € 6.168 a year is the number that makes you open the list. The monthly figure
           moves into the line under it, where it belongs — it is what the year is made of.

           ONE FACT PER SENTENCE (#1818, the owner's decision of 1 October 2026). The reading line
           ran the lit item's reason, the month, "fixed for the year" and the total of every item
           known for a year together, and a shorter sentence would have hung those totals on the
           one item, where they are not true. So the reason carries the item's own two amounts,
           the total stands on its own line under the amount, the month stays the first clause
           (her R18) and only "fixed for the year" is detail. The wrapper keeps the total in the
           answer's 5px stack rather than the card's 17px one, and carries the dimming for both. */
        <div className={cn("flex flex-col gap-[5px]", dimClass)}>
          <CardAnswer
            tone="expense"
            value={formatEur(neg(yearlyTotal), "sum")}
            /* Two lines of budget, because the lit reason is a sentence and not a qualifier: it
               carries the item's own two amounts now, and the month behind it must not be shed
               for it (R18). The element already clamps at three. */
            noteLines={2}
            signal={signal}
            note={[
              /* R18 — anchor: /dashboard/recurring detects with reference=today and takes no
                period, so this is what runs TODAY, not what ran in the period the header shows.
                Her wording for a YEAR figure: what it says about today is that this much is
                committed.

                AND THE MONTH IS IN IT, in the FIRST clause. That is the repair
                Income-vs-expenses already had — its own note reads "the reading line now carries
                'over 12 months' in its FIRST clause, where R18b can never drop it". This card
                never got it: its window lived only in the subtitle, and a subtitle leaves in Zen.
                Measured on the review instance: at rest the card read "−€ 24.913 fixed for the
                year" with no window at all, while the contract (kaarten.json, volgtPeriode:false)
                is precisely what demands a card name its own period when it does not follow the
                picker. fitReadingLine sheds from the BACK, so the front is where the month
                survives longest. */
              formatMonthLabel(currentIsoMonth()),
              // Detail (R17), like the subtitle: gone at rest, and the first clause shed when narrow.
              rest ? null : t("subscriptions.answerFixedForYear"),
            ]}
          />
          {/* THE TOTAL, ON ITS OWN LINE. Her year-over-year move — "the only figure on the card
            you cannot work out yourself" — falls back to the monthly total when there is no year
            of history to read it from. Not a clause of the reading line, so never shed. */}
          {/* ONE ternary per `t(` and a literal key in each, which is the shape the
             tabular-amount gate reads: it discharges a formatted amount as PROSE when it can
             see it is an argument to a translation call, and it allows a single condition
             before the key. Folding direction AND basket into one nested pick hid the literal
             from it, and three amounts inside her sentence were reported as unprotected
             figures — correctly, on what the gate could see. */}
          <p className="text-pretty text-[11.5px] leading-[1.45] text-text-muted">
            {yearOverYear
              ? yearOverYear.up
                ? t(
                    yearOverYear.partial
                      ? "subscriptions.answerTrendUpPart"
                      : "subscriptions.answerTrendUp",
                    {
                      delta: formatEur(yearOverYear.delta, "sum"),
                      before: formatEur(yearOverYear.before, "sum"),
                      after: formatEur(yearOverYear.after, "sum"),
                      count: yearOverYear.count,
                    },
                  )
                : t(
                    yearOverYear.partial
                      ? "subscriptions.answerTrendDownPart"
                      : "subscriptions.answerTrendDown",
                    {
                      delta: formatEur(yearOverYear.delta, "sum"),
                      before: formatEur(yearOverYear.before, "sum"),
                      after: formatEur(yearOverYear.after, "sum"),
                      count: yearOverYear.count,
                    },
                  )
              : t("subscriptions.answerMonthly", {
                  amount: formatEur(runningMonthly, "row"),
                })}
          </p>
        </div>
      )}

      {/* HER MONTH BAR: how far this month's recurring charges have run. This is the shape that
        survives rest, because it is the one picture the year figure cannot give — you owe € 514 a
        month, and this says how much of it has actually left. It is also what the separate
        *Upcoming payments* card was for: what is still to come is a property of the recurring
        set, not a card of its own. The labels under it are detail; the bar itself is not. */}
      {!errored && items.length > 0 && monthlyTotal !== null && monthlyTotal > 0 && (
        <div className={cn("flex flex-col gap-[6px]", dimClass)}>
          {/* HER ZEN SHAPE, and the number in "afschrijvingsbalk 40px" is the WIDTH, not the
            height: her stylesheet thins every `baan` to 3px on --line-soft in zen and narrows a
            `kort` one to 40%. Ours kept its full 8px and full width, so the resting card carried
            the same weight of colour as the working one. */}
          {/* R17's shape class "3px · baan" with `kort` — "dezelfde streep op 40% breedte: een
            maat, geen meetlat". The thinning and the 40% were already drawn correctly; what this
            adds is the name, and the shared class so the radius and ground stop drifting from
            Veilig's (radius 4 against 999, elevated ground against the soft line). */}
          <span
            data-vorm="baan onder kort"
            className={cn(
              "flex overflow-hidden transition-[height,width] duration-[var(--t-vinger)]",
              baan().className,
              /* C · THE WIDTH TRAVELS WITH THE THICKNESS. `kort` was a class toggle, and it was
                 the single largest movement on the whole board: 235px in one frame at 104ms,
                 before anything else had begun. Width and height are one geometric change on one
                 element — on a 3px bar that reads as a single sweep, not as two movements, so
                 rule 3 is not in play. */
              "transition-[width] duration-[var(--t-vorm)] ease-vorm",
              rest ? "w-[40%]" : "w-full",
            )}
            style={baan().style}
          >
            <i style={{ width: `${chargedPct}%`, background: "rgb(var(--h5))" }} />
            <i
              style={{
                width: `${100 - chargedPct}%`,
                background: "rgb(var(--h2))",
                boxShadow: "inset 0 0 0 1px rgb(var(--h4))",
              }}
            />
          </span>
          <CardDetail className="flex items-baseline justify-between text-[10.5px] text-text-muted">
            <span>
              {t("subscriptions.charged")}{" "}
              <b className="tabular font-semibold text-text-secondary">
                {formatEur(charged, "row")}
              </b>
            </span>
            <span>
              <b className="tabular font-semibold text-text-secondary">
                {formatEur(stillToCome, "row")}
              </b>{" "}
              {t("subscriptions.stillToCome")}
            </span>
          </CardDetail>
        </div>
      )}

      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        /* Only with no rows to show: a failed refresh keeps the rows it has (#2087). */
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        /* `avatars`, because every row here arrives with a 26px merchant mark. Without
          it the skeleton is three flat bars and stops describing the shape that is
          coming, which is the whole reason she chose a skeleton over a spinner. */
        <CardSkeleton avatars />
      ) : items.length === 0 ? (
        // Empty only once the query has settled. Under the skeleton's 200ms threshold the card
        // holds what it had, and on a first load that is nothing — an empty line that appears and
        // leaves inside a blink states an absence about data that was already on its way.
        isLoading ? null : (
          <CardEmpty>{t("subscriptions.emptyMechanism")}</CardEmpty>
        )
      ) : (
        // R17: DETAIL, the whole block — the two tabs, the renewal nudge, the row list and the
        // uncertain disclosure. "€ 212 per month, as of today, over 14 items" is what you would
        // read out; which item sits in which tab, what each one costs and which ones detection is
        // unsure about is not. The marker REPLACES the container that held them and takes its
        // class — an emptied container left in the card's flex column still eats two 17px gaps.
        <CardDetail className={cn("flex flex-col gap-2", dimClass)}>
          {/* Her tab row: two PILLS that take only the room their own label needs, a rule above
            them, and the ACTIVE GROUP'S monthly total pushed to the right. Two half-width
            segments read as a segmented control — a switch between two views of one thing —
            where these are two named groups you step between, and the figure on the right is
            what the group you are looking at costs. */}
          <div className="flex items-center gap-[8px] border-t border-border-soft pt-[12px]">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                onClick={() => setUserPickedTab(tab.id)}
                aria-pressed={shownTab === tab.id}
                className={cn(
                  "inline-flex flex-none items-center gap-1.5 rounded-full px-[12px] py-[6px] text-[11.5px] font-semibold transition-colors",
                  /* BOTH pills carry a ground; only the ground differs. Hers is
                     `pil(aan) = aan ? {--pill-bg, --pill-ink} : {--card2, --ink3}`, and ours left
                     the inactive one as bare text — which reads as a label beside a button rather
                     than as the other half of a switch. */
                  shownTab === tab.id
                    ? "bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))]"
                    : "bg-bg-elevated text-text-muted hover:text-text-secondary",
                )}
              >
                {tab.label}
                {/* Her count inside the pill is the BODY face at 400 on 65% opacity, not the
                    serif: measured, Instrument 400 against our Newsreader 500. A figure this
                    small inside a control is a quantity, not an amount. */}
                <span className={cn("opacity-65 font-normal", shownTab !== tab.id && "opacity-70")}>
                  {tab.count}
                </span>
              </button>
            ))}
            <span className="flex-1" />
            <span className="num tabular flex-none text-[13px] text-text-secondary">
              {formatEur(neg(groupMonthly), "row")}
            </span>
          </div>

          {/* R19's insight zone, the SAME shape as the rise footer below — a 5px --accent2 dot,
            an 11.5px sentence, one filled pill. It used to be a tinted accent panel with a chip
            button, which put two different treatments for "a sentence with one action" on one
            card: measured against her board, the tint, the radius and the button ink were all
            different from the zone eleven rows further down. The sentence and the action are
            ours; the shape is hers. */}
          <AnimatePresence mode="wait">
            <motion.div
              key={shownTab}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={vlak}
            >
              {activeList.length === 0 ? (
                // A tab with no rows while the CARD has data: same 11.5px muted line as the
                // card-level empty, so the two do not read as different kinds of nothing. The
                // existing copy stays — this is the one empty the reader can act on themselves,
                // by moving an item across from the other tab.
                <CardEmpty section className="py-2">
                  {shownTab === "subscriptions"
                    ? t("subscriptions.noSubscriptions")
                    : t("subscriptions.noFixedCosts")}
                </CardEmpty>
              ) : (
                <ul className="flex flex-col gap-[2px]">
                  {shownList.map((r) => (
                    <ItemRow
                      key={itemKey(r)}
                      r={r}
                      tab={shownTab}
                      isOverridden={!!overrides[itemKey(r)]}
                      onDrilldownSearch={onDrilldownSearch}
                      onMove={move}
                      onReset={reset}
                      onEdit={setEditorItem}
                    />
                  ))}
                </ul>
              )}
            </motion.div>
          </AnimatePresence>

          {/* HER REST BUTTON: on its own line and CENTRED under the list, because that is what it
            is about — the list it continues. It shared a row with the uncertain counter, and two
            controls of different kinds on one line read as a pair; the counter is not about the
            list length but about how well we read it, which is why her card puts it at the very
            bottom next to the drawer. */}
          {restRows > 0 && (
            <button
              type="button"
              onClick={() => setShowAllRows((v) => !v)}
              className="-mt-[4px] flex items-center justify-center gap-[7px] pt-[7px] text-[11.5px] text-text-primary"
            >
              {showAllRows
                ? t("subscriptions.showLess")
                : t("subscriptions.restRows", { count: restRows })}
              <ChevronDown
                size={10}
                className={cn(
                  "transition-transform duration-[var(--t-kaart)]",
                  showAllRows && "rotate-180",
                )}
              />
            </button>
          )}

          {/* HER RISE FOOTER — the card points at a problem, so it offers a way at it. "A card
            that points at a problem and offers nothing is a notice." */}
          {biggestRise && (
            <div className="mt-[9px] flex items-start gap-[9px] border-t border-border-soft pt-[12px]">
              <span
                className="mt-[6px] h-[5px] w-[5px] flex-none rounded-full"
                style={{ background: "rgb(var(--accent2))" }}
              />
              {/* THE SENTENCE MOVED UP, not away — it is the first clause of the reading line
                now, where a signal's reason belongs and where nothing can shed it. What stays
                here is the way AT the problem: "a card that points at a problem and offers
                nothing is a notice", and the offer is the button. Two copies of one sentence on
                one card is what this repository keeps taking out. */}
              <div className="flex flex-1 flex-col gap-[7px]">
                <button
                  type="button"
                  onClick={() => setEditorItem(biggestRise.item)}
                  className="self-start rounded-full px-[14px] py-[7px] text-[11.5px] font-semibold"
                  style={{
                    background: "rgb(var(--pill-bg))",
                    color: "rgb(var(--pill-ink))",
                  }}
                >
                  {t("subscriptions.riseAction", { name: biggestRise.item.label })}
                </button>
              </div>
            </div>
          )}

          {/* WHAT IS STILL COMING THIS MONTH — the card's last row in her markup, and the one
            thing the *Upcoming payments* card carried that the month bar does not: the bar says
            HOW MUCH is still to leave, and this says WHICH. Her row is a sentence, a count on
            --c-bg-elevated, and a chevron; the list itself is a pattern-C drawer, because it is
            the working behind a figure the card already states. */}
          {/* HER LAST ROW, and it carries two different things on purpose: on the left what is
            still coming this month, on the right how many readings we are unsure of. The counter
            used to sit up beside the rest button, where it read as a second control of the list;
            down here it is what it is — a note about the whole card, opposite the one thing that
            opens. The row survives either half going missing. */}
          {(upcoming.length > 0 || uncertain.length > 0) && (
            <div className="mt-[9px] flex items-center justify-between gap-[10px]">
              {upcoming.length > 0 ? (
                <button
                  type="button"
                  onClick={toggleUpcoming}
                  aria-expanded={upcomingOpen}
                  aria-controls={upcomingId}
                  /* mt-[9px]: in her markup this row is a DIRECT child of the card and takes the
                   card's own 17px gap. Here it sits inside the detail block, which stacks on 8 —
                   so the row makes up the difference itself rather than the block changing its
                   rhythm for one child. Measured: 8 + 9 = her 17. */
                  className="flex items-center gap-[8px] text-[11.5px] text-text-primary"
                >
                  {t("subscriptions.upcomingTrigger")}
                  <span className="rounded-full bg-bg-elevated px-[7px] py-[1px] text-[10.5px] text-text-secondary">
                    {upcoming.length}
                  </span>
                  <ChevronDown
                    size={11}
                    strokeWidth={stroke16(1.5)}
                    className={cn(
                      "transition-transform duration-[var(--t-kaart)]",
                      upcomingOpen && "rotate-180",
                    )}
                  />
                </button>
              ) : (
                <span />
              )}
              {uncertain.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowUncertain((v) => !v)}
                  aria-expanded={showUncertain}
                  aria-controls={uncertainId}
                  className="flex flex-none items-center gap-[5px] text-[10.5px] text-text-muted"
                >
                  {t("subscriptions.uncertainCount", {
                    count: uncertain.length,
                  })}
                  <ChevronDown
                    size={9}
                    className={cn(
                      "transition-transform duration-[var(--t-kaart)]",
                      showUncertain && "rotate-180",
                    )}
                  />
                </button>
              )}
            </div>
          )}

          {upcoming.length > 0 && (
            <CardDrawer
              id={upcomingId}
              open={upcomingOpen}
              label={t("subscriptions.upcomingTrigger")}
            >
              {shownDays.map((day) => (
                <UpcomingDayRow key={day.date} day={day} />
              ))}
              {upcomingDays.length > UPCOMING_DAYS_SHOWN && !showAllDays && (
                <button
                  type="button"
                  onClick={() => setShowAllDays(true)}
                  className="flex items-center justify-center gap-[8px] pt-[2px] text-[11.5px] text-text-primary"
                >
                  {t("subscriptions.upcomingAllPayments", { count: upcoming.length })}
                  <ChevronDown size={10} strokeWidth={stroke16(1.7)} />
                </button>
              )}
              {/* HER CLOSING ROW. A list of charges with no total of its own makes the reader
                  add up eight figures to reach a number the card already knows — the same figure
                  the month bar states, here to the cent, under the items it is made of. */}
              <div className="flex items-baseline justify-between gap-[10px] border-t border-border-soft pt-[9px] text-[11.5px] text-text-muted">
                <span>{t("subscriptions.upcomingTotal")}</span>
                <span className="num tabular flex-none text-[13px] text-text-primary">
                  {formatEur(stillToCome, "exact")}
                </span>
              </div>
            </CardDrawer>
          )}

          {/* The uncertain readings themselves. The trigger moved into the footer row above — her
            10.5px line on the right — so this block is now just the list it opens. */}
          {showUncertain && uncertain.length > 0 && (
            <div id={uncertainId} className="border-t border-border-soft pt-[12px]">
              <>
                <ul className="mt-1.5">
                  {uncertain.map((r) => {
                    const isOverridden = !!overrides[itemKey(r)];
                    const metaDate = r.next_expected_date
                      ? formatDate(r.next_expected_date)
                      : r.last_date
                        ? formatDate(r.last_date)
                        : null;
                    const reason = uncertaintyReason(r, t);
                    /* NO 40% WASH ANY MORE: a reason set at 10.5px behind a 40% veil is a
                       sentence nobody can read, and this card's own rule is that an uncertain
                       reading is marked "with the reason in words rather than in the colour
                       alone". The muted inks below still hold the row a step back. */
                    return (
                      <li key={itemKey(r)} className="border-t border-border px-1 py-2.5">
                        <div className="flex items-start gap-2.5">
                          <MerchantLogo name={r.label} size={26} muted />
                          <div className="min-w-0 flex-1 grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3">
                            <div className="min-w-0">
                              <p className="text-[13px] font-semibold text-text-muted leading-tight whitespace-normal break-words">
                                {r.label}
                              </p>
                              <div className="mt-0.5 flex items-center gap-2 text-[11.5px] text-text-muted whitespace-nowrap overflow-hidden">
                                {metaDate ? (
                                  <span className="inline-flex items-center gap-1 flex-shrink-0">
                                    <Calendar size={10} />
                                    {metaDate}
                                  </span>
                                ) : (
                                  <span className="flex-shrink-0">
                                    {t("subscriptions.occurrences", {
                                      count: r.occurrences,
                                    })}
                                  </span>
                                )}
                                {/* category-name-ok: a presence guard, not a render — same as
                                    the row above, and narrowing for the same reason. */}
                                {r.category_id && r.category_name && (
                                  <>
                                    <span aria-hidden className="flex-shrink-0">
                                      ·
                                    </span>
                                    <span className="truncate min-w-0">
                                      {catName(r.category_id, r.category_name)}
                                    </span>
                                  </>
                                )}
                                {isOverridden && (
                                  <span
                                    className="inline-flex flex-shrink-0 items-center text-text-muted"
                                    title={t("subscriptions.manuallyManaged")}
                                  >
                                    {/* The same mark as in the list above, for the same reason:
                                      a pin says pinned, a pen says "change me" beside the button
                                      that does. Two places, one sign. */}
                                    <Pin size={10} />
                                  </span>
                                )}
                              </div>
                            </div>

                            <div className="flex min-w-[128px] flex-col items-end text-right">
                              <p
                                className="text-[13px] num tabular text-text-muted leading-tight min-w-[64px] text-right"
                                title={`${t("subscriptions.medianAmount")}: ${formatMoney(neg(r.average_amount))}`}
                              >
                                {formatMoney(neg(r.last_amount))}
                              </p>
                              <p className="mt-0.5 text-[11.5px] text-text-muted num tabular">
                                {formatMoney(neg(r.annual_cost))}
                                {t("subscriptions.perYear")}
                              </p>
                            </div>
                          </div>
                        </div>
                        {/* HER REASON, per item — the point of this drawer. The tile is 26px and
                          the row's gap is 10px, so the sentence starts under the name and not
                          under the mark. */}
                        <p className="mt-[3px] pl-[36px] text-[10.5px] leading-[1.45] text-text-muted">
                          {reason}
                        </p>
                      </li>
                    );
                  })}
                </ul>
                {/* WHAT TO DO ABOUT IT — her closing line, and the reason this is not merely a
                  list of doubts: an uncertain reading still counts in the totals above, and the
                  place to correct it is the item itself. */}
                <p className="mt-[10px] border-t border-border-soft pt-[9px] text-[10.5px] leading-[1.5] text-text-muted">
                  {t("subscriptions.uncertainNote")}
                </p>
              </>
            </div>
          )}
        </CardDetail>
      )}

      <SubscriptionProfileDrawer
        open={!!resolvedEditorItem}
        item={resolvedEditorItem}
        onClose={() => setEditorItem(null)}
      />
    </section>
  );
}
