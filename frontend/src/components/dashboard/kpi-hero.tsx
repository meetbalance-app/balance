"use client";

import { memo, useState, useRef, useEffect, useCallback, useMemo } from "react";
import { createPortal } from "react-dom";
import {
  ArrowUpRight,
  ArrowDownRight,
  ArrowLeftRight,
  Wallet,
  TrendingUp,
  TrendingDown,
  EyeOff,
  ChevronDown,
  Settings,
  Heart,
  Info,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  useAccounts,
  useCashflow,
  useCategories,
  useCategoryName,
  useDashboardSummary,
  useDashboardSummaryYoy,
  useNetWorthEntries,
  useNetWorthHistory,
  useManualAssets,
  useFirstWholeMonth,
} from "@/hooks/use-api";
import { isWholeMonth } from "@/lib/ledger-bounds";
import { useFinancialHealth } from "@/hooks/use-financial-health";
import { useRestMode } from "@/hooks/use-rest-mode";
import { CardDetail } from "@/components/ui/card-detail";
import { CardDrawer, drawerOpenCardClass, useCardDrawer } from "@/components/ui/card-drawer";
import { ExplainableAmount, ExplainableUnit } from "./figure-explain";
import { NetWorthTrend } from "@/components/dashboard/net-worth-trend";
import {
  cn,
  formatDate,
  formatDateRange,
  formatDecimal,
  formatEur,
  formatPercent,
  measuredExtent,
  measuredInk,
  parseIsoDate,
  seriesGapMs,
  toIsoDate,
} from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { categoryMarkColor } from "@/lib/category-family";
import { useT } from "@/lib/i18n/context";
import { bankLinkHref, useBankRoute } from "@/lib/bank-route";
import { countsToday } from "@/lib/account-counts";
import type { DashboardPeriodFilter, FigureTrace } from "@/lib/types";
import Link from "next/link";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardDashLegend, CardEmpty } from "@/components/dashboard/card-states";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { figureTone, type KpiTone } from "@/components/dashboard/kpi-figure-tone";
import { CardStale } from "@/components/dashboard/card-states";
import { useDismissable } from "@/lib/use-dismissable";
import { stroke16 } from "@/lib/icon-stroke";
import {
  deltaBaselineIsOlder,
  monthPaceFromHistory,
  netWorthLegsFromTrace,
  volatileShareOfOwned,
} from "@/components/dashboard/net-worth-breakdown";
import { installationToday, todayIso } from "@/lib/dates";

// ─── Stat card ────────────────────────────────────────────────────────────────

interface StatCardProps {
  label: string;
  /** `null` prints the em-dash — a figure the server withheld, never € 0. */
  value: number | null;
  icon: LucideIcon;
  tone: KpiTone;
  loading?: boolean;
  /**
   * The comparison, ALREADY FORMATTED — a percentage for income and expenses, an amount for
   * cashflow. Her three cells do not agree on the unit and that is deliberate: a percentage
   * change on a figure that crosses zero says nothing, so cashflow compares in euros.
   */
  delta?: {
    value: number | null;
    good: boolean;
    label: string;
    yoy?: boolean;
    /** The comparison the pill made, in a sentence — when it is neither last period nor last year. */
    window?: string;
  } | null;
  onClick?: () => void;
  className?: string;
  footnote?: React.ReactNode;
  /** The whole band is empty (her rule): the label stays, the figure gives way to a spacer. */
  emptyBand?: boolean;
  /**
   * The figure's own derivation, when this tile has one. Optional, and only ONE of the three
   * cells passes it today — see the call sites for why the other two do not.
   */
  explain?: {
    trace: FigureTrace | null | undefined;
    figure: string;
    panelId: string;
    /** -1 where this tile renders the figure with the trace's sign flipped — see ExplainableAmount. */
    polarity?: 1 | -1;
    /** The comparison the pill made, in full — her provenance popover carries the whole sentence. */
    comparison?: string;
  };
}

/* Her 11px label icons are stroked with the cell's own tone. Cashflow's ICON inherits the label
   colour (`currentColor` in her markup); its figure tracks the sign since the owner's ruling of
   13 September 2026 — see `figureTone`. */
const TONE = {
  income: { iconClass: "text-income" },
  expense: { iconClass: "text-expense" },
  savings: { iconClass: "text-text-muted" },
} as const;

/** Where a cell's divider ends while the band is empty (#2588): above the figure's row (15px
 *  padding and the 23px spacer), so the band's one sentence, bottom-anchored on that row and two
 *  lines at most, never runs through it. */
const EMPTY_BAND_DIVIDER_END = "before:bottom-[40px]";

function StatCard({
  label,
  value,
  icon: Icon,
  tone,
  loading,
  delta: deltaInput,
  onClick,
  className,
  footnote,
  emptyBand,
  explain,
}: StatCardProps) {
  const t = useT();
  const palette = TONE[tone];
  /* Her comparison badge: a 9px/600 pill on the soft ground of its own polarity, with an 8px
     arrow. Ours was bare text pushed to the cell's right edge, which read as a second figure
     rather than as a qualifier of the one beside it. */
  const DeltaArrow = (deltaInput?.value ?? 0) >= 0 ? ArrowUpRight : ArrowDownRight;
  /* THE PILL HAS TO NAME THE COMPARISON IT ACTUALLY MADE: the YoY switch on the cashflow tile
     re-points all three deltas at last year, and the title must say so on all four. */
  const deltaWindow =
    deltaInput?.window ?? t(deltaInput?.yoy ? "kpi.vsLastYear" : "kpi.vsLastPeriod");
  const delta = deltaInput ? (
    <span
      className={cn(
        "inline-flex max-w-full items-center gap-[2px] rounded-full px-[6px] py-[2px] text-[9px] font-semibold tabular whitespace-nowrap",
        deltaInput.good ? "bg-income-soft text-income" : "bg-expense-soft text-expense",
      )}
      title={deltaWindow}
      aria-label={`${deltaInput.label} ${deltaWindow}`}
    >
      <DeltaArrow size={8} strokeWidth={1.8} className="flex-none" />
      {/* The digit-width guarantee sits on the figure itself, not four lines up on the pill:
        this badge carries a percentage in two cells and an amount in the third, and only the
        element that actually holds digits can promise they line up. */}
      <span className="tabular truncate">{deltaInput.label}</span>
    </span>
  ) : null;
  // Negative figures carry the expense tone in both themes (owner, 2026-07-27); income is always
  // green and cashflow follows its sign (owner, 2026-09-13). The rule is one function so it can
  // be read and tested in one place.
  const finalValueClass = figureTone(tone, value);

  return (
    <div
      className={cn(
        "relative flex flex-col gap-[7px] min-w-0 px-[18px] py-[15px]",
        // Divider belongs to the cell, drawn inset so it never reaches the card edge.
        "before:absolute before:left-0 before:top-[14px] before:w-px",
        // With the band empty the divider stops above the figure's row, where the one sentence
        // runs across the card (#2588): it no longer cuts through the words.
        emptyBand ? EMPTY_BAND_DIVIDER_END : "before:bottom-[14px]",
        "before:bg-border-soft first:before:hidden min-[860px]:[&:nth-child(4n+1)]:before:hidden",
        onClick && "cursor-pointer",
        className,
      )}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
    >
      {/* No icon tile here: her stat cells carry an inline 11px icon in the label, and the
        label row keeps a fixed height even when a cell has no right-hand affordance so all
        four value baselines line up. */}
      <div className="flex h-[15px] items-center justify-between gap-2">
        <span className="flex items-center gap-[6px] whitespace-nowrap label-micro">
          <Icon
            size={11}
            strokeWidth={stroke16(1.3)}
            className={cn("flex-shrink-0", palette.iconClass)}
          />
          {label}
        </span>
        {/* R17: DETAIL. The two things this slot ever carries are the excluded-categories eye
          button and the YoY toggle — one opens a popover, the other switches a mode, and rest
          removes exactly what both are for. Marked on the SLOT, not around it: the label row
          keeps its fixed 15px either way, so the four value baselines stay in line.
          The stopPropagation span it replaces is not missed — both controls already stop their
          own click before it reaches the cell. */}
        {footnote && <CardDetail className="flex items-center">{footnote}</CardDetail>}
      </div>

      {/* HER VALUE ROW. The comparison badge sits BESIDE the figure at gap 8, not pushed to the
        far edge of the cell — the two belong to each other, and separated by 200px of white they
        read as two facts rather than one. This is also why the band needs no reserved second
        line: switching the comparison on adds a badge inside a row that already has the height
        for it, so nothing moves. ONLY WHERE THE CELL IS TOO NARROW FOR BOTH does the badge go under
        the figure: "€ 196 more than to 28 Dec" ran over the next cell's amount on a tablet. */}
      <div className="flex min-w-0 flex-wrap items-center gap-x-[8px] gap-y-[5px]">
        {emptyBand ? (
          /* The figure's box, kept and emptied. Her rule is that the bar does not change height
             when the first transaction arrives, and 23px is what the figure occupies
             (text-[23px] leading-none). The sentence itself is one element on the card, not four
             fragments in four cells. */
          <div className="h-[23px]" aria-hidden />
        ) : loading ? (
          <div className="skeleton h-5 w-3/4" />
        ) : (
          <>
            {/* 500 ON THE STRIP'S FOUR FIGURES — the owner, 14 September 2026: "de waardes net wat
              dikker gedrukt … Income, expenses, cashflow en well-being". `.num-medium`, a rule
              declared after `.num` in globals.css — a Tailwind `font-medium` here measured 400,
              because `.num` re-asserts its token over the generated utilities. A deliberate step
              off her K3 (no amount at 500), on this one card, by his ruling — design-system.md. */}
            {explain ? (
              <ExplainableAmount
                trace={explain.trace}
                figure={explain.figure}
                polarity={explain.polarity}
                comparison={explain.comparison}
                formatted={formatEur(value, "sum")}
                label={t("figures.explain", { name: label })}
                panelId={explain.panelId}
                className={cn(
                  "text-[23px] num num-medium whitespace-nowrap leading-none",
                  finalValueClass,
                )}
              />
            ) : (
              <p
                className={cn(
                  "text-[23px] num num-medium whitespace-nowrap leading-none",
                  finalValueClass,
                )}
              >
                {formatEur(value, "sum")}
              </p>
            )}
            {delta}
          </>
        )}
      </div>
    </div>
  );
}

// ─── Excluded categories badge ────────────────────────────────────────────────

function ExcludedCategoriesBadge({ leftOut = 0 }: { leftOut?: number }) {
  const t = useT();
  const catName = useCategoryName();
  const { data: cats } = useCategories();
  const [open, setOpen] = useState(false);
  const [dropdownPos, setDropdownPos] = useState<{ top: number; left: number } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);

  /* ONLY WHAT WAS LEFT OUT OF INCOME (#1338, her answer B7 of 24 September 2026). The eye explains
     the figure beside it, so it counts excluded categories of the income kind; an eye that counts
     more than its figure contradicts it. What spending leaves out belongs to the Expenses figure. */
  const excluded = (cats ?? []).filter((c) => c.is_excluded_from_cashflow && c.kind === "income");
  const count = excluded.length;
  /* TWO LINES, EACH ONLY WHEN ITS COUNT IS ABOVE ZERO (her answer of 24 September): a booking left
     out on its own is said wherever an excluded category is said, and the eye appears for it alone
     too. Two sentences rather than one joined with "and", so each translates on its own. */
  const lines = [
    count > 0 ? t("kpi.excludedNote", { count }) : null,
    leftOut > 0 ? t(count > 0 ? "kpi.leftOutEither" : "kpi.leftOutOnly", { count: leftOut }) : null,
  ].filter((line): line is string => line !== null);

  const openDropdown = useCallback((e: React.MouseEvent) => {
    e.stopPropagation();
    if (!btnRef.current) return;
    const rect = btnRef.current.getBoundingClientRect();
    const minWidth = 244; // min-w-[220px] + 24px safety margin
    const left = Math.min(Math.max(rect.left, 8), window.innerWidth - minWidth - 8);
    setDropdownPos({ top: rect.bottom + 4, left });
    setOpen((v) => !v);
  }, []);

  useDismissable({ open, onClose: () => setOpen(false), inside: [btnRef, dropdownRef] });

  if (count === 0 && leftOut === 0) return null;

  return (
    <>
      <button
        ref={btnRef}
        onClick={openDropdown}
        /* `aria-expanded`, like every expand trigger on the board: a screen reader must hear that
           pressing it opens something, and the expand pass reads `[aria-expanded]`. */
        aria-expanded={open}
        aria-controls="dropdown-excluded-categories"
        className="-my-[5px] -mr-[5px] flex items-center gap-[4px] rounded-[7px] p-[5px] text-[10.5px] text-text-muted hover:text-text-secondary transition-colors rounded"
        /* Same again: `_plural` is chosen from `count`, so naming both keys here is one decision
           written twice — and the two Dutch forms had drifted into two different sentences. */
        title={lines.join(". ")}
      >
        <EyeOff size={11} strokeWidth={1.2} />
        <span className="tabular">{count + leftOut}</span>
        {/* Her mock has no chevron here — it is a static image. Ours opens a dropdown, so the
          affordance stays, sized down to sit inside her 10px row. */}
        <ChevronDown
          size={9}
          strokeWidth={1.5}
          className={cn("transition-transform duration-[var(--t-kaart)]", open && "rotate-180")}
        />
      </button>

      {open &&
        dropdownPos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={dropdownRef}
            id="dropdown-excluded-categories"
            style={{
              position: "fixed",
              top: dropdownPos.top,
              left: dropdownPos.left,
              zIndex: 9999,
            }}
            /* R26 — a floating surface stands on the overlay ground, not on the card ground.
               This is her third of five, and the one that carried a generic `shadow-lg` as well:
               the shadow is the test she states ("--sh-over on it means overlay under it"), so
               ground and shadow come out of the same set here. `op-overlay` re-points the tokens
               that are defined one step up from a card, which in dark point down from here. */
            className="op-overlay bg-bg-overlay border border-border rounded-lg shadow-overlay p-3 min-w-[220px] max-w-[280px]"
          >
            <div className="mb-2.5 space-y-0.5" data-excluded-lines>
              {lines.map((line) => (
                <p key={line} className="text-[13px] leading-snug text-text-primary">
                  {line}
                </p>
              ))}
            </div>
            {count > 0 ? <p className="label-micro mb-2">{t("kpi.excludedTitle")}</p> : null}
            <ul className="space-y-1.5">
              {excluded.map((cat) => (
                <li key={cat.id} className="flex items-center gap-2">
                  <span
                    className="w-2.5 h-2.5 rounded-full flex-shrink-0"
                    style={{
                      /* The family's colour beside the name (her zending of 14 September 2026),
                         not the ladder tone: a dot next to a category name is exactly the
                         place her ten tokens are for. */
                      background: categoryMarkColor(cat),
                      boxShadow: CATEGORY_MARK_HAIRLINE,
                    }}
                  />
                  <span className="text-[11.5px] text-text-secondary">
                    {catName(cat.id, cat.name)}
                  </span>
                </li>
              ))}
            </ul>
            <div className="border-t border-border mt-2.5 pt-2">
              <p className="text-[10.5px] text-text-muted leading-snug">
                {t("kpi.excludedExplain")}
              </p>
              <Link
                href="/settings"
                className="inline-flex items-center gap-1 text-[10.5px] text-accent hover:text-accent/80 mt-1.5"
              >
                <Settings size={10} strokeWidth={2} />
                {t("kpi.excludedSettings")}
              </Link>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}

// ─── Health tile ──────────────────────────────────────────────────────────────

function HealthTile({ period, emptyBand }: { period: DashboardPeriodFilter; emptyBand?: boolean }) {
  const t = useT();
  const health = useFinancialHealth(period);
  const { rest } = useRestMode();
  const { open, toggle, close } = useCardDrawer("health");
  /* `components: []` is NOT this state — the hook collapses "no response yet", "request failed"
     and "no data" into the same empty array, so an empty list means the answer has not arrived.
     A response that arrives with all four parts unavailable is the real thing. */
  const unmeasurable =
    !health.loading &&
    // A FAILED FETCH IS ALSO "NOT MEASURED": `total === null` is the only value that cannot be
    // mistaken for a score, where a grade "F" would be manufactured by a dropped connection.
    (health.total === null ||
      (health.components.length > 0 && health.components.every((c) => !c.available)));

  const ref = useRef<HTMLDivElement>(null);

  /**
   * The trigger only. The PANEL is not here any more: her Welzijn drawer runs the full width of
   * the pulse bar, so it belongs to the bar's card and not to the cell that opens it — see
   * `HealthDrawer` below, rendered as the bar's last child.
   *
   * R17: at rest the tile is the figure and nothing else, and a control that opens exactly what
   * rest removed is noise. So it does not open, and any open drawer is closed on the way in.
   */
  const onToggle = useCallback(() => {
    if (rest) return;
    /* A DRAWER OPENS WITH ITS DATA OR IT DOES NOT OPEN. Her cell for `lade · laden` is
       {bestaat: false} — there is no loading state for a drawer, because one that opens onto
       four grey bars has answered a question with a placeholder and then moves everything under
       it a second time when the real rows arrive. The trigger simply does not answer yet. */
    if (health.loading) return;
    toggle();
  }, [rest, health.loading, toggle]);

  useEffect(() => {
    if (rest) close();
  }, [rest, close]);

  return (
    <div ref={ref} className="relative">
      <button
        onClick={onToggle}
        aria-expanded={rest ? undefined : open}
        aria-controls={rest ? undefined : "drawer-health"}
        aria-haspopup={rest ? undefined : "true"}
        className={cn(
          "relative flex w-full flex-col gap-[7px] min-w-0 text-left px-[18px] py-[15px]",
          "before:absolute before:left-0 before:top-[14px] before:w-px",
          emptyBand ? EMPTY_BAND_DIVIDER_END : "before:bottom-[14px]",
          "before:bg-border-soft",
        )}
      >
        {/* Same shape as StatCard: inline 11px icon, fixed-height label row, chevron right. */}
        <div className="flex h-[15px] items-center justify-between gap-2">
          <span className="flex items-center gap-[6px] whitespace-nowrap label-micro">
            <Heart size={11} strokeWidth={stroke16(1.3)} className="flex-shrink-0 text-income" />
            {t("insights.healthScore")}
          </span>
          {/* R17: DETAIL — a chevron says "there is more behind this", and at rest there is not.
            The 9px glyph is a leaf, so the marker sits directly around it with `flex-none`: the
            label row is 15px tall and justify-between, so its removal moves nothing. */}
          <CardDetail className="flex flex-none items-center">
            <ChevronDown
              size={9}
              strokeWidth={1.6}
              className={cn(
                "text-text-muted flex-shrink-0 transition-transform",
                open && "rotate-180",
              )}
            />
          </CardDetail>
        </div>

        {emptyBand ? (
          <div className="h-[23px]" aria-hidden />
        ) : health.loading ? (
          <div className="skeleton h-5 w-3/4" />
        ) : unmeasurable ? (
          /* HER KASTLIJNTJE. "Eén afwezige meting in een gevulde balk is geen lege kaart, het is
             een gat. Een kastlijntje is de enige vorm die zegt: hier hoort een getal dat er nog
             niet is, zonder een getal te zijn — nul zou liegen, en leeglaten laat de kolom
             zweven."
             The score needs a full month, and the backend says so per component: `available` is
             false when the inputs for that part are missing. All four unavailable means the whole
             score is unmeasurable — and the 0 it currently returns for that case is
             indistinguishable from a measured 0, which is exactly what this replaces. The grade
             caption goes with it: there is no grade for a score that was not computed. */
          <span className="flex items-baseline gap-[8px] min-w-0">
            <span
              className="text-[23px] num leading-none text-text-muted"
              aria-label={t("healthScore.notYetMeasurable")}
            >
              &mdash;
            </span>
          </span>
        ) : (
          <span className="flex items-baseline gap-[8px] min-w-0">
            {/* THE SCORE, AND ONLY THE SCORE: a number and a school grade on one measurement leave
              a reader unsure which counts. The grade lives in the drawer, beside its four parts. */}
            {/* `72/100` — her rule of 20 September 2026 (#893): a bare 72 says not out of what,
              and a figure without a unit is given one; the `/100` is then the grip that opens the
              score's own panel, like the euro sign on the money figures. Same size, same ink. */}
            <ExplainableUnit
              trace={health.trace}
              figure="financial_health.v2"
              value={String(health.total)}
              unit="/100"
              label={t("figures.explain", { name: t("insights.healthScore") })}
              panelId="figure-panel-financial-health"
              className="text-[23px] num num-medium leading-none text-text-primary"
            />
          </span>
        )}
      </button>
    </div>
  );
}

/**
 * THE WELZIJN DRAWER — her measure is "a drawer over the full bar width", so it hangs off the
 * BAR's card and not off the cell that opens it. That is why it lives here rather than inside
 * HealthTile: a drawer anchored to one of four grid cells can only ever be a quarter wide.
 */
function HealthDrawer({ period }: { period: DashboardPeriodFilter }) {
  const t = useT();
  const health = useFinancialHealth(period);
  const { open } = useCardDrawer("health");
  // The weakest of the four parts, by the share of its own maximum it reached — the one thing
  // in the drawer that is worth a colour. AMONG THE PARTS THAT WERE ACTUALLY MEASURED: an
  // unavailable part reports a ratio of 0, which would win every time, leave no bar in warn and
  // silence the lever sentence exactly when the reader needs it.
  const measuredRatios = health.components.filter((c) => c.available).map((c) => c.ratio);
  const weakestRatio = measuredRatios.length ? Math.min(...measuredRatios) : -1;
  const COMPONENT_LABELS: Record<string, string> = {
    goals: t("healthScore.compGoals"),
    budget: t("healthScore.compBudget"),
    networth: t("healthScore.compNetworth"),
    fixed_costs: t("healthScore.compFixedCosts"),
  };

  if (health.errored) {
    /**
     * HER `lade.fout`, and the cell spells out what it must never be: "een score van 0/100, een
     * lege meter of € 0 — dat zijn metingen, en er is niet gemeten." The drawer still OPENS —
     * that is the difference with `lade.laden`, which does not — and carries one line saying it
     * could not be fetched, with the way to try again beside it.
     */
    return (
      <CardDrawer id="drawer-health" open={open} label={t("healthScore.title")}>
        <ErrorState onRetry={() => health.refetch()} />
      </CardDrawer>
    );
  }

  return (
    <CardDrawer id="drawer-health" open={open} label={t("healthScore.title")}>
      {/* Her drawer bars are MONOTONE ink, with the weakest part alone in warn.
              A traffic light over all four made every part a verdict, which is the opposite
              of what the drawer is for: it breaks one score into its four sources, and the
              only thing worth colouring is the one dragging the score down. */}
      {/* WHAT THE FOUR ARE, before the four. Her drawer opens on "vier delen van 25": without it
        the first thing a reader meets is "Spaardoelen 25/25" and nothing says what 25 is. */}
      <span className="label-group">{t("healthScore.drawerParts")}</span>
      {/* TWO COLUMNS, measured off her drawer: `grid-template-columns: 592px 592px` in a 1210px
        drawer with `gap: 11px 26px`. Ours stacked all four in one column and stood 186px high
        against her 63 — the drawer hangs under a BAND that runs the full width of the board, so
        a single column leaves half of it empty and pushes the sentence below the fold. The DOM
        order fills her reading order by itself: savings beside budget, growth beside fixed
        costs. */}
      <div className="grid grid-cols-2 gap-x-[26px] gap-y-[11px]">
        {health.components.map((c) => {
          const barColor =
            c.ratio === weakestRatio
              ? "bg-warn"
              : // A METER, so it takes the meter token and not a text colour — her
                // generalisation of B6, and this bar was exactly the defect she describes.
                "bg-[color:rgb(var(--c-meter-neutral))]";
          return (
            <div key={c.key}>
              <div className="flex items-center justify-between mb-1">
                {/* 13px: her part label is the size of a row figure, not of a caption. Ours read
                11.5 and made the four parts look like footnotes under their own bars. */}
                <span className="text-[13px] leading-[normal] text-text-secondary">
                  {COMPONENT_LABELS[c.key] ?? c.key}
                </span>
                <span
                  className={cn(
                    "text-[11.5px] leading-[normal] num tabular",
                    c.available ? "text-text-primary" : "text-text-muted",
                  )}
                >
                  {c.available ? `${Math.round(c.score)}/${c.max}` : "\u2014"}
                </span>
              </div>
              {/* rounded-[3px], her --r3: at 6px high a pill is a lozenge and the ends round away
                the first and last pixels of the reading. Same corner as the week bars in the
                spending-pattern drawer. */}
              <div className="h-1.5 rounded-[3px] bg-bg-elevated overflow-hidden">
                {/* Stands at its width — no grow-from-zero on load (`beweging.md`). */}
                <div
                  className={cn("h-full rounded-[3px]", c.available ? barColor : "bg-border")}
                  style={{ width: `${(c.available ? c.ratio : 0) * 100}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
      {/* THE SENTENCE THAT MAKES THIS A DRAWER YOU CAN ACT ON.

        Her closing line names the weakest part, what it measures TODAY, and the value at which it
        would score full marks — "Vaste kosten zijn 71% van je inkomen. Onder 30% levert dit deel
        volle punten op — dat is de enige knop die hier iets doet." Four parts of 25 with a bar
        each says something is wrong; this says where the lever is.

        The three numbers now come from the response: `measured`, `full_at` and `better_is`, all
        of which `financial_health.py` already computed and kept only in its trace. It is written
        only for the WEAKEST part, because naming four levers names none. */}
      {(() => {
        const weakest = health.components.find(
          (c) => c.available && c.ratio === weakestRatio && c.measured != null && c.full_at != null,
        );
        if (!weakest || weakest.score >= weakest.max) return null;
        /* THREE KINDS, AND ONLY ONE OF THEM WAS A COUNT. `measured_kind` is "ratio", "count" or
          "delta_pct", and everything that was not a ratio fell into the same branch: a
          `delta_pct` is ALREADY a percentage, so the savings-trend lever printed "Above 5" for a
          target of five percent — a percentage with its sign missing. The bare template also
          spelled its own decimal, which is an English point beside a card written with commas,
          and an ASCII hyphen where the app writes a minus. Both percentages go through
          `formatPercent`; the count keeps a decimal and goes through `formatDecimal`. */
        const fmt = (v: number) =>
          weakest.measured_kind === "ratio"
            ? formatPercent(v * 100)
            : weakest.measured_kind === "delta_pct"
              ? formatPercent(v)
              : formatDecimal(v);
        const vars = {
          part: COMPONENT_LABELS[weakest.key] ?? weakest.key,
          measured: fmt(weakest.measured!),
          direction: t(weakest.better_is === "lower" ? "healthScore.under" : "healthScore.over"),
          target: fmt(weakest.full_at!),
        };
        return (
          /* Her closing block, measured off the drawer: a hairline above it, an 12px info mark in
            accent2 with 7px beside it and 2px of optical drop, and the FIRST sentence in ink at
            600 with the rest in the softer ink. The lead is what was measured and the tail is
            what to do about it, so the split is the sentence's own -- which is why the string is
            two keys and not one with a `<b>` guessed at a full stop. */
          <div className="flex items-start gap-[7px] border-t border-border-soft pt-[11px]">
            <Info
              size={12}
              strokeWidth={stroke16(1.3)}
              aria-hidden
              className="mt-[2px] flex-none text-[color:rgb(var(--accent2))]"
            />
            <span className="text-[11.5px] leading-[1.5] text-pretty text-text-secondary">
              <b className="font-semibold text-text-primary">
                {t("healthScore.weakestLeverLead", vars)}
              </b>{" "}
              {t("healthScore.weakestLeverTail", vars)}
            </span>
          </div>
        );
      })()}

      {/* THE TOTAL IS NOT REPEATED HERE. It stands in the cell this drawer hangs from, a
        centimetre above, and her uitklapmenus study strikes this footer out by name: a drawer
        that breaks one score into four parts and then restates the score has spent its last line
        saying what its first line already answered.

        HOW ITS SENTENCE CAME BACK, because this block once said it could not be built: the API
        sends `measured`, `measured_kind`, `full_at` and `better_is` on every component and the
        health hook was dropping all four on the way through, so the line matched nothing and
        rendered nowhere. It was written, translated, reviewed and invisible. The hook carries
        them now; nothing here was guessed. */}
    </CardDrawer>
  );
}

// ─── Main component ───────────────────────────────────────────────────────────

interface KpiHeroProps {
  period: DashboardPeriodFilter;
  periodLabel: string;
  onDrilldownType?: (type: "credit" | "debit") => void;
  /**
   * Which half of the KPI zone to draw (handoff v3.2). The zone is two rows now — the
   * net-worth card shares row 1 with Veilig-om-uit-te-geven, and the four stats form one
   * card below — but it stays a SINGLE `kpi` visibility id on purpose: minting a second
   * CardId would leave anyone with `hidden: ["kpi"]` suddenly seeing the zone again after
   * updating, since neither new id would match their saved config (issue #268, case 2).
   *
   * Both slots call the same hooks; TanStack dedupes the query, so this costs no fetch.
   */
  slot?: "networth" | "stats";
}

export const KpiHero = memo(function KpiHero({ period, onDrilldownType, slot }: KpiHeroProps) {
  const t = useT();
  const { rest } = useRestMode();
  const [yoyMode, setYoyMode] = useState(false);
  // The bar owns the Welzijn drawer, so it needs to know when it is open (its corners change).
  const { open: healthDrawerOpen } = useCardDrawer("health");
  const { open: networthDrawerOpen, toggle: toggleNetworthDrawer } = useCardDrawer("networth");
  /* A DEBT THAT DOES NOT GO DOWN ON ITS OWN (#550, instance 1), and it moved here with the
     limitation it gates. No column links a transaction to a `ManualAsset`, so a repayment moves the
     bank balance by the full amount and leaves the debt where it was: net worth falls by the whole
     payment when only the interest was spent. `loan` is in with `mortgage` because the limitation
     is provably identical, and the clause ASKS rather than asserts — an interest-only mortgage is a
     case where the liability exists and the limitation does not apply. */
  const { data: manualAssets } = useManualAssets();
  const hasRepayableDebt = (manualAssets ?? []).some(
    (asset) => asset.is_active && (asset.kind === "mortgage" || asset.kind === "loan"),
  );

  // The YoY toggle is detail (see the cashflow cell below), but the MODE it owns changes the
  // three deltas in the band, which stay. Hiding the toggle alone would strand the reader in a
  // comparison they can neither see named nor switch off, so rest resets it to month-on-month.
  useEffect(() => {
    if (rest) setYoyMode(false);
  }, [rest]);

  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } =
    useDashboardSummary(period);
  /* F18 — HER ANSWER OF 21 SEPTEMBER 2026 (#1080). In month mode the Expenses pill compared a
     month in progress with a whole one: "−38 %" on the 20th, every month, and the reader learned to
     ignore it. Like against like instead: the 1st to today against the 1st to the same day last
     month. Her drawing put a shadow stripe on the meters; the meters have no bar, so she withdrew
     it — the figure lands in the pill the band already has, and only while the period IS the
     month to date (every other period keeps the pill it has). The window is measured by the
     server through the same summary the band reads; when the mode is off the query below is the
     period's own and costs nothing, which is what keeps the hook unconditional. */
  const monthToDate = useMemo(() => {
    const now = installationToday();
    const today = toIsoDate(now);
    const first = `${today.slice(0, 7)}-01`;
    if (yoyMode || period.from_date !== first || period.to_date !== today) return null;
    const prevFirst = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    const prevLast = new Date(now.getFullYear(), now.getMonth(), 0).getDate();
    const prevTo = new Date(
      prevFirst.getFullYear(),
      prevFirst.getMonth(),
      Math.min(now.getDate(), prevLast),
    );
    return {
      current: { from_date: first, to_date: today },
      previous: { from_date: toIsoDate(prevFirst), to_date: toIsoDate(prevTo) },
    };
  }, [period.from_date, period.to_date, yoyMode]);
  const { data: previousToDate } = useDashboardSummary(monthToDate ? monthToDate.previous : period);
  /* A WINDOW BEFORE THE LEDGER IS NOT A MONTH OF ZERO (#1538): the previous window counts only
     when the ledger already existed on its first day — the rule the server applies to an observed
     month (#1744); before that its sum is withheld, and the pill and its sentence stay away. */
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  const previousExpenses =
    monthToDate && isWholeMonth(firstWhole, monthToDate.previous.from_date)
      ? previousToDate?.total_expenses_month
      : null;
  /* THE REFRESH STATE, from her states table: "bij een VERVERS blijven de oude cijfers op 60%
     opacity". The bar only knew the FIRST fill, so stepping the period replaced four figures the
     reader was comparing with a skeleton — to say "hold on" about numbers that were still true
     enough to read. Applied to the BAR as a unit, because her rule for this surface is one state
     for the whole thing and not four. */
  const { dimmed: bandDimmed } = useSkeletonGate(isFetching, Boolean(data));
  const { errored, showStale } = useStaleFallback(isError, Boolean(data));
  /* HER EMPTY STATE for this card, and the one signal that tells it apart from a zero: no
     accounts. "Geen € 0,00 in 30px. Nul is een meting, leeg is een afwezigheid" — with nothing
     connected the 40px figure was a measured € 0, which is a claim about your money rather than
     an absence of one. Measured on the hollow instance (harness/design/hollow-proxy.mjs). */
  const { data: accountList, isLoading: accountsLoading } = useAccounts();
  /* Thirteen months back from the shown month: twelve monthly changes need thirteen closes. Same
     source the twelve-month drawer draws its line from, so the yardstick under the figure and the
     line behind it cannot disagree. */
  const paceFrom = useMemo(() => {
    const from = period.from_date;
    if (!from) return undefined;
    const d = new Date(from);
    if (Number.isNaN(d.getTime())) return undefined;
    // Thirteen months, because twelve deltas need a thirteenth point — a lookback and not a
    // span, so it keeps its own arithmetic. The UTC read is the part that was wrong.
    d.setMonth(d.getMonth() - 13);
    return toIsoDate(d);
  }, [period.from_date]);
  const { data: paceHistory } = useNetWorthHistory(
    paceFrom ? { from_date: paceFrom, to_date: period.to_date } : {},
  );
  // The same thirteen months' entries, so an arrival does not count as an average month (#1559).
  const { data: paceEntries } = useNetWorthEntries(
    { from_date: paceFrom ?? "", to_date: period.to_date ?? undefined },
    Boolean(paceFrom),
  );
  /**
   * HER TWO ROWS FOR A CLOSED MONTH (R20, v4.1) — "de uitsplitsing valt niet weg, hij wisselt van
   * meting".
   *
   * D2 said a card that can say less gets smaller, and this one cannot: it shares a grid row with
   * Veilig om uit te geven on `align-items: stretch`, so the neighbour sets the height and the
   * right half stood empty. R20 replaces that: the block shows a DIFFERENT measurement, one that
   * does exist for the period — where the month started, and what it did.
   *
   * Nothing new is fetched. The summary already answers for the period end (`_net_worth_at_traced`
   * takes `period_to`) and already carries the change WITHIN the period, so the opening balance is
   * the headline minus the change — and the two rows sum to the figure above them by construction,
   * which is the grammar she keeps: the rows are the terms, the big number is the sum.
   */
  const periodMonthLabel = useMemo(() => {
    const from = period.from_date;
    if (!from) return null;
    const d = new Date(from);
    if (Number.isNaN(d.getTime())) return null;
    return d.toLocaleDateString(getActiveBcp47(), { month: "long" });
  }, [period.from_date]);

  const VOLATILE_SLOT = "\u0000";
  /* One sentence per locale with the figure as a variable, split on a sentinel so the bold can be
     lifted out without composing the line from fragments — her R8: in Finnish and Hungarian the
     word order falls differently. */
  const paceParts = (above: boolean) =>
    t(above ? "kpi.paceAbove" : "kpi.paceBelow", { amount: VOLATILE_SLOT }).split(VOLATILE_SLOT);
  const firstStandParts = t("kpi.paceFirst", {
    amount: VOLATILE_SLOT,
    date: VOLATILE_SLOT,
  }).split(VOLATILE_SLOT);
  const volatileParts = t("kpi.volatileShare", { pct: VOLATILE_SLOT }).split(VOLATILE_SLOT);
  // A closed or left-out account is listed and counts in no figure today (#1078, #2172).
  const noAccounts =
    !accountsLoading && !(Array.isArray(accountList) && accountList.some(countsToday));
  // The empty card's way in is the installation's bank route, not Enable Banking's alone (#1832).
  const { route: bankRoute } = useBankRoute();
  // Asked only once the reader switches the comparison to a year earlier: nothing else reads it.
  const { data: yoyData } = useDashboardSummaryYoy(period, yoyMode);
  /* THE PILLS FOLLOW THE CHOSEN MONTH (#1540). The band asked the cashflow with no dates, which the
     server answers with the running month alone: one point where a comparison needs two, so the
     month-on-month pills never appeared — and asking for six months would have set them against
     today rather than against the month on screen. A calendar month that has ended now asks for
     the month before it, ALONE: a month asked beside the one on screen is a share of the two months'
     total (V8, #2826 APP-2), a cent off its own Expenses with a foreign currency. Any other period
     asks nothing: a series by calendar month holds no previous window for a salary cycle or a custom
     range, and the running month, its last day included, compares its Expenses to the same day
     instead (F18, above). */
  const previousMonth = useMemo(() => {
    const [year, month, day] = (period.from_date ?? "").split("-").map(Number);
    if (!year || !month || day !== 1) return null;
    const last = toIsoDate(new Date(year, month, 0));
    if (period.to_date !== last || last >= todayIso()) return null;
    const first = toIsoDate(new Date(year, month - 2, 1));
    return {
      month: first.slice(0, 7),
      from_date: first,
      to_date: toIsoDate(new Date(year, month - 1, 0)),
    };
  }, [period.from_date, period.to_date]);
  const cashflowQuery = useCashflow(
    previousMonth ? { from_date: previousMonth.from_date, to_date: previousMonth.to_date } : {},
    previousMonth != null,
  );

  // The card's three sub-lines, derived from the SAME net-worth trace that feeds the
  // headline — never recomputed from raw accounts/investments, so the two cannot diverge.
  // Every one of the trace's five components lands in exactly one leg, so the legs sum to
  // the headline. The previous Assets/Liabilities pair showed two of the five and dropped
  // the rest, which is why the sub-lines did not add up to the number above them.
  /** The resting spark: the same series the drawer draws, placed on TIME and broken where nothing
   *  was measured.
   *
   *  It placed each point at `index / (n - 1)`, which is the hand-built form of a category axis:
   *  a five-day hole took zero width, so a line over seventy-six days with a gap was drawn
   *  exactly as wide as one over seventy-one consecutive ones — and every distance between two
   *  readings came out equal, on a shape whose whole subject is how fast something moved.
   *
   *  `M` starts a new sub-path, so a day with no snapshot simply begins the next segment: the
   *  spark breaks at the gap rather than drawing a slope nobody recorded. */
  const spark = useMemo(() => {
    const rows = paceHistory ?? [];
    if (rows.length < 2) return null;
    /* A GAP IS NOT A TROUGH. `Math.min` over a series holding a withheld balance returns 0 —
       JavaScript coerces the null — so one unconvertible day dropped the floor of this 66px box
       to zero and pressed the whole line flat against its top. `measuredExtent` reads the scale
       from what was actually measured; the unmeasured days already break the line via the `M`
       command below, and the break must not also move the axis. */
    const extent = measuredExtent(rows.map((point) => point.balance));
    if (!extent) return null;
    const { min: lo, max: hi } = extent;
    const span = hi - lo || 1;
    const first = parseIsoDate(rows[0]!.date).getTime();
    const last = parseIsoDate(rows[rows.length - 1]!.date).getTime();
    const width = last - first || 1;
    /* A BREAK IS A GAP THE SERIES ITSELF DOES NOT KEEP — not a fixed number of days. This stood
       at a flat two days, on the reasoning that "one day is the series' own cadence"; the drawer
       beside it assumed the same thing through a day grid, and both drew a year of monthly
       history as a stub against the right edge. The rule is `seriesGapMs`, in one place, because
       two screens disagreeing about one series is a question for the layer below them. */
    const GAP_MS = seriesGapMs(rows.map((point) => point.date));
    let previous: number | null = null;
    // A step from a calculated month end is the server's own sampling, not a hole (#1559).
    let previousCalculated = false;
    const points = rows.map((point) => {
      const ts = parseIsoDate(point.date).getTime();
      const x = ((ts - first) / width) * 120;
      /* 4px of air top and bottom so the line never touches the box it lives in — mapped into
           R17's 66px line box, not the 56 this used to draw. Rescaling matters rather than being
           tidy: leaving 4..52 inside a 0..66 viewBox would park the whole line in the top five
           sixths and leave 10px of nothing under it, which is exactly the "floating shape" the
           bottom alignment exists to end. */
      /* A DAY THAT WAS MEASURED AND WITHHELD BREAKS THE LINE, exactly like a day that was never
         written. `(null - lo) / span` is a number in JavaScript, so without this the point was
         plotted at the bottom of the box and the line dived to the floor and back — a movement
         the reader would have every reason to believe. */
      const measured = typeof point.balance === "number" && Number.isFinite(point.balance);
      const y = measured ? 62 - ((point.balance! - lo) / span) * 58 : null;
      const command =
        previous === null || (ts - previous > GAP_MS && !previousCalculated) ? "M" : "L";
      previous = measured ? ts : null;
      previousCalculated = point.computed === true;
      return { command, x, y, computed: point.computed === true };
    });

    /* THE FILL UNDER THE LINE, and it is what makes the shape a LEVEL instead of a ruler.
       A bare hairline over a flat stretch reads as a measuring edge; the same line with tone
       beneath it reads as a standing height, and on step data that is the difference between a
       cliff and a tread. One tone from the line's own family, never a second colour.
       Built per SEGMENT rather than over the whole series: the line breaks where a day was never
       recorded, and an area closed across that gap would paint a level nobody measured. */
    type Pt = { command: string; x: number; y: number; computed: boolean };
    const segments: Pt[][] = [];
    for (const p of points) {
      /* A withheld point closes the current segment and starts no new one — it contributes the
         BREAK and nothing else. This is the fill-per-segment rule doing its second job: an area
         closed across the gap would paint a level nobody measured. */
      if (p.y === null) {
        if (segments.length && segments[segments.length - 1]!.length) segments.push([]);
        continue;
      }
      if (p.command === "M" || segments.length === 0) segments.push([]);
      segments[segments.length - 1]!.push({
        command: p.command,
        x: p.x,
        y: p.y,
        computed: p.computed,
      });
    }
    const FLOOR = 66;
    const area = segments
      .filter((seg) => seg.length > 1)
      .map((seg) => {
        const top = seg
          .map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
          .join(" ");
        const last = seg[seg.length - 1]!;
        const firstPoint = seg[0]!;
        return `${top} L ${last.x.toFixed(1)} ${FLOOR} L ${firstPoint.x.toFixed(1)} ${FLOOR} Z`;
      })
      .join(" ");

    /* THE CALCULATED STRETCH IS DOTTED (#1559, her answer 1b of 26 September 2026): the same
       colour and width, the fill under it unchanged, and solid from the first measured point on.
       A step that starts at a calculated point goes to the dotted path and every other step to the
       solid one, so the two meet on the first stored snapshot. A measured series has no dotted
       path at all. */
    const strokes: { line: string[]; dotted: string[] } = { line: [], dotted: [] };
    const pathOf = (run: Pt[]) =>
      run.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
    for (const seg of segments) {
      let run: Pt[] = [];
      for (const p of seg) {
        run.push(p);
        // The first point sets the kind; one of the other kind closes the run and opens the next.
        if (run.length > 1 && p.computed !== run[0]!.computed) {
          (run[0]!.computed ? strokes.dotted : strokes.line).push(pathOf(run));
          run = [p];
        }
      }
      if (run.length > 1) (run[0]!.computed ? strokes.dotted : strokes.line).push(pathOf(run));
    }

    return {
      /* FROM THE SEGMENTS, not from `points` — one source for the line and the fill under it.
         Built separately they could disagree about where the shape breaks, and the fill is the
         half a reader takes for the level. Each segment opens with its own `M`, so a withheld
         day breaks the stroke exactly where it interrupts the fill. */
      line: strokes.line.join(" "),
      dotted: strokes.dotted.join(" "),
      area,
    };
  }, [paceHistory]);

  const nwLegs = useMemo(
    () => netWorthLegsFromTrace(data?.net_worth_trace),
    [data?.net_worth_trace],
  );
  // Of what is owned, not of net worth: a debt made it "300%" (INV-5).
  const volatileShare = volatileShareOfOwned(nwLegs);

  if (errored) {
    /* `lastSuccessAt` is her SECOND line, and the one that matters: it says how long the card
       has gone without an answer. Without it the card says only that something failed — on the
       loudest surface of the board. With figures in hand there is no error state (#2087). */
    return <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />;
  }

  // Canonical net worth is the server's full figure (accounts + investments + crypto + manual
  // assets − liabilities), the same definition behind the delta/% shown beneath it (net_worth.v1).
  // No client-side breakdown is recomputed here (retires the R1 headline-vs-delta and
  // headline-vs-sub-breakdown disagreements).
  /* WITHHELD IS NOT ZERO, and this is the loudest card on the board. `?? 0` would print "€ 0"
     for a net worth the server refused to compute — and zero is a valid balance, so nothing on
     screen would say anything was missing. `formatEur` prints `null` as the em-dash, which is
     rule 39 and predates all of this; the arithmetic below is what needs proving. */
  const netWorth = data?.net_worth ?? null;
  const delta = data?.net_worth_delta_month ?? null;
  /* A PERCENTAGE ONLY WHEN IT MEANS GROWTH. When a net-worth leg is recorded for the first time
     inside this period, net worth gains the value of a house on the day the house was typed in:
     the arithmetic is right and "+1.230%" says the reader got twelve times richer when what
     happened is that the app was told about something they already owned. The AMOUNT survives —
     the total really did move by that much — and the sentence says why.

     ANY of the five legs, which it did not used to be: the flag read manual-asset valuations
     alone, so linking a bank late — the commonest of the four entry routes — printed the
     fabricated percentage with nothing to stop it. */
  const entryNotGrowth = data?.entry_in_period === true;
  const deltaPct = entryNotGrowth ? null : data?.net_worth_delta_pct;
  const income = data?.total_income_month ?? null;
  const expenses = data?.total_expenses_month ?? null;
  const cashflow = data?.cashflow_month ?? null;

  /**
   * HER EMPTY BAND — "geen transacties in de gekozen periode. Dat is de enige schakelaar."
   *
   * There is no transaction count on the dashboard summary, and `income === 0 && expenses === 0`
   * is the one test her own rules forbid ("nul is een meting, leeg is een afwezigheid"). The
   * traces carry the real count: `cashflow_trace` holds one step per side whose `count` is the
   * number of contributing rows, and those rows ARE the three money cells. Without a trace there
   * is no count at all — so the trace has to exist before its zero counts for anything.
   */
  /* Named once, compared once. The legs are built as a literal array of tuples, so the row
     that carries the door has to be recognised by its label — and a second string literal in
     the comparison is a rename waiting to break it silently. */
  const ownedMinusOwedLabel = t("kpi.legOwnedMinusOwed");
  const bandRowCount = data?.cashflow_trace?.steps?.reduce((n, step) => n + (step.count ?? 0), 0);
  const bandEmpty = !isLoading && bandRowCount === 0;

  // `null >= 0` is TRUE, which would draw the rising arrow and the income ink about a
  // figure that was never computed. A withheld delta has no direction — and no ink of its own:
  // its dash takes F13's muted ink through `measuredInk` on the line below the figure (#1458).
  const isPositive = delta != null && delta >= 0;
  const DeltaIcon = isPositive ? ArrowUpRight : ArrowDownRight;

  /* A CALCULATED FIGURE SAYS SO (#1559). Before the first stored snapshot the server works net
     worth out from bookings and dated valuations, each part counted from the first day its value
     is known, and names the parts it could not count yet. The caption stands where the "as of"
     caption stood, above the change line, and it is a caption and nothing more (her answer 1a
     of 26 September 2026): no mark at the amount, a middle dot before the parts not known yet,
     and nothing from the dot on when every part was known. The change line, its percentage and
     the month's rows stay as they are for any other past period. The "as of" stand-in is gone
     with the fallback that produced it — a past day is no longer answered with a later snapshot.
     A withheld figure prints a dash, and a dash has nothing to caption. */
  const deltaSince = data?.net_worth_delta_since ?? null;
  const unknownLegs = data?.net_worth_unknown_legs ?? [];
  const computedCaption =
    data?.net_worth_computed !== true || netWorth == null
      ? null
      : unknownLegs.length === 0
        ? t("kpi.netWorthComputed")
        : t("kpi.netWorthComputedWithout", {
            legs: new Intl.ListFormat(getActiveBcp47(), { type: "conjunction" }).format(
              unknownLegs.map((leg) => t(`kpi.netWorthLeg.${leg}`)),
            ),
          });
  /* AND THE PANEL SAYS WHICH PAST FIGURE IT IS (#1559, her answer 1c). A past day has no trace,
     so the panel speaks in a sentence: the caption above on a calculated day; on a stored day
     that a later entry completed, the figure for that date plus what was entered later; on one
     an account hidden since was taken off, that too (#1743); and on any other stored day its own
     recorded sentence, which is then true. */
  const lateEntry = data?.net_worth_late_entry === true;
  const lateEntryLine =
    data?.net_worth_less_hidden === true
      ? t(lateEntry ? "figures.recordedWithLateEntryLessHidden" : "figures.recordedLessHidden")
      : lateEntry
        ? t("figures.recordedWithLateEntry")
        : null;

  /** Her yardstick under a closed month: was this a normal month? */
  const monthPace = monthPaceFromHistory(paceHistory, period.from_date, delta, paceEntries);

  /** Her two rows, or null when the three legs are the right answer (the running month). */
  const monthLegs =
    nwLegs || !periodMonthLabel || !period.from_date
      ? null
      : /* The fourth element was a `signed` flag that had drifted into deciding the FORMAT as
           well as the sign, which put "€ 109.285" and "€ 12,4K" in one two-line column. The
           glyph in the first position already says which way each leg runs, so the flag had
           nothing left to do. */
        ([
          [
            "\u21b3",
            /* THE DATE IT WAS MEASURED, not the date the period starts. Both lines carried the
               same amount under two dates — "Stand op 1 jun" here and "gemeten op 31 mei" below —
               because the opening balance of a month IS the measurement taken at the end of the
               one before it. Naming the period boundary claims a reading on a day nobody read
               anything. Falls back to the boundary only when there is no measurement to name. */
            t("kpi.legOpeningBalance", {
              date: formatDate(monthPace?.kind === "first" ? monthPace.date : period.from_date),
            }),
            netWorth == null || delta == null ? null : netWorth - delta,
          ],
          ["+", t("kpi.legChangeIn", { month: periodMonthLabel }), delta],
        ] as const);

  /* HER F13 LINE (her answer B3 of 24 September 2026), read off the values that print the dash:
     the headline stays at rest; the delta line, the three legs and the closed month's two rows
     are detail and leave with it. */
  const nwAnswerDash = !noAccounts && !isLoading && netWorth == null;
  const nwDetailDash =
    !noAccounts &&
    !isLoading &&
    (delta == null ||
      (nwLegs != null &&
        [nwLegs.accounts, nwLegs.investments, nwLegs.ownedMinusOwed].some((v) => v == null)) ||
      (monthLegs?.some((leg) => leg[2] == null) ?? false));

  /* THE MONTH BEFORE THE ONE ON SCREEN, found by its label (#1540). It counts only when the ledger
     already existed on its first day: before that the server sums a part of it, and a whole month
     set against a part reads as growth (#1538). A month that could not be converted is not a month
     of zero — its null withholds the pill, as a withheld figure on screen does. */
  const previousPoint =
    previousMonth && isWholeMonth(firstWhole, previousMonth.month)
      ? cashflowQuery.data?.find((p) => p.month === previousMonth.month)
      : undefined;

  const momDelta = (current: number | null, prev: number | null | undefined): number | null => {
    if (current == null || prev == null || !Number.isFinite(prev) || prev === 0) return null;
    return ((current - prev) / Math.abs(prev)) * 100;
  };
  const yoyDelta = (current: number | null, prev: number | null | undefined): number | null => {
    if (current == null || prev == null || !Number.isFinite(prev) || prev === 0) return null;
    return ((current - prev) / Math.abs(prev)) * 100;
  };

  // A comparison needs both ends; a withheld side simply has no month-over-month to state. The
  // month's own figure is one of them: `?? 0` read a withheld month as a fall of 100% (#1581).
  const incomeMom = yoyMode
    ? yoyDelta(income, yoyData?.yoy_income)
    : momDelta(income, previousPoint?.income);
  const expenseMom = yoyMode
    ? yoyDelta(expenses, yoyData?.yoy_expenses)
    : momDelta(expenses, previousPoint?.expenses);
  /**
   * The three comparison badges, and the third one is not like the other two.
   *
   * Income and expenses compare as a PERCENTAGE; cashflow compares as an AMOUNT, which is her
   * markup and not an oversight — a percentage change on a figure that crosses zero is
   * arithmetic noise ("+340% worse" on a month that went from +50 to −120), and the one number
   * a reader can act on there is how many euros the swing was.
   */
  const pctDelta = (v: number | null, good: (n: number) => boolean) =>
    v == null
      ? null
      : { value: v, good: good(v), label: `${formatDecimal(Math.abs(v), 0)}%`, yoy: yoyMode };
  const incomeDelta = pctDelta(incomeMom, (n) => n >= 0);
  /* THE EXPENSES PILL IN MONTH MODE: an amount with its direction, no cents, the day in the
     short month (the band is tight: the pill's own words stay on one line) — "€ 214 more than to 20 Sep". The
     difference is the one subtraction this band already makes for cashflow; the two sums are the
     server's. Withheld when either side is. */
  const toDateSentence =
    monthToDate && expenses != null && previousExpenses != null
      ? t("kpi.toDateSentence", {
          current: formatDateRange(monthToDate.current.from_date, monthToDate.current.to_date),
          previous: formatDateRange(monthToDate.previous.from_date, monthToDate.previous.to_date),
        })
      : undefined;
  const expenseDelta = (() => {
    if (!monthToDate) return pctDelta(expenseMom, (n) => n < 0);
    const prev = previousExpenses;
    if (expenses == null || prev == null || !Number.isFinite(prev)) return null;
    const diff = expenses - prev;
    return {
      value: diff,
      good: diff <= 0,
      label: t(diff >= 0 ? "kpi.moreThanToDate" : "kpi.lessThanToDate", {
        amount: formatEur(Math.abs(diff), "sum"),
        day: formatDate(monthToDate.current.to_date),
      }),
      window: toDateSentence,
    };
  })();
  const cashflowPrev = yoyMode ? (yoyData?.yoy_cashflow ?? null) : (previousPoint?.net ?? null);
  // A withheld cashflow has no change either (#1581): its pill set the dash in the expense ink.
  const cashflowDelta =
    cashflow == null || cashflowPrev == null || !Number.isFinite(cashflowPrev)
      ? null
      : {
          value: cashflow == null ? null : cashflow - cashflowPrev,
          good: cashflow != null && cashflow - cashflowPrev >= 0,
          label: formatEur(cashflow == null ? null : Math.abs(cashflow - cashflowPrev), "row"),
          // The switch re-points this one too, so the pill's window claim has to travel with it.
          yoy: yoyMode,
        };

  return (
    <>
      {/* Figures a failed refresh kept, and when they were last true (#2087) — above both rows,
        because both are drawn from the one response that failed to refresh. */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {/* ── Row 1 · net worth (shares the hero row with Veilig-om-uit-te-geven) ── */}
      {slot !== "stats" && (
        <div
          className={cn(
            /* `card-stone`: the one dark card on the board — the owner's choice of 13 September
               2026 for Vermogen alone. The class re-reads the card's tokens (globals.css); nothing
               below names a colour for it. */
            "card card-stone min-h-[92px] px-[20px] py-[18px] flex flex-col gap-[10px]",
            drawerOpenCardClass(networthDrawerOpen),
          )}
        >
          <div className="sm:hidden flex h-full w-full flex-col gap-3">
            <div className="flex items-start gap-3 min-w-0">
              <div className="w-[25px] h-[25px] rounded-[9px] bg-bg-elevated flex items-center justify-center flex-shrink-0">
                <Wallet size={13} strokeWidth={stroke16(1.3)} className="text-text-muted" />
              </div>

              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <p className="label-micro">{t("kpi.netWorth")}</p>
                </div>
                <div className="mt-[13px] flex flex-wrap items-center gap-[10px]">
                  {isLoading ? (
                    <div className="skeleton h-7 w-36" />
                  ) : (
                    <div className="flex min-w-0 items-center gap-2">
                      <ExplainableAmount
                        trace={data?.net_worth_trace}
                        figure="net_worth.v1"
                        formatted={formatEur(netWorth, "sum")}
                        label={t("figures.explain", { name: t("kpi.netWorth") })}
                        panelId="net-worth-figure-narrow"
                        untraced={computedCaption ?? lateEntryLine}
                        caveat={hasRepayableDebt ? "loanPaymentIsWholeAmount" : undefined}
                        className="whitespace-nowrap text-[40px] num text-text-primary leading-none"
                      />
                    </div>
                  )}

                  {!isLoading && deltaPct !== undefined && deltaPct !== null && (
                    <span
                      className={cn(
                        "inline-flex items-center gap-[3px] rounded-full px-[7px] py-[3px] text-[10.5px] font-semibold leading-none",
                        isPositive ? "bg-income-soft text-income" : "bg-expense-soft text-expense",
                      )}
                    >
                      <DeltaIcon size={11} strokeWidth={2.2} />
                      {formatPercent(Math.abs(deltaPct))}
                    </span>
                  )}
                </div>

                {!noAccounts && !isLoading && computedCaption && (
                  <p className="mt-[6px] text-[11.5px] leading-[normal] text-text-muted">
                    {computedCaption}
                  </p>
                )}

                {!noAccounts && !isLoading && delta !== 0 && (
                  <p
                    className={cn(
                      "mt-[6px] text-[11.5px] leading-[normal] tabular",
                      measuredInk(delta, isPositive ? "text-income" : "text-expense"),
                    )}
                  >
                    {isPositive ? "+" : ""}
                    {formatEur(delta, "row")}
                    {/* "vs. last month" is a CLAIM about the span, and it is only true when the
                      baseline really is the day before the period. When the first snapshot lands
                      mid-period the same delta covers an unstated stretch — five weeks reported as
                      a month. The date REPLACES the phrase rather than joining it: two dates in
                      one headline is one more thing to hold apart, and the phrase already carries
                      the meaning whenever it is true. */}
                    <span className="ml-1 text-text-muted">
                      {deltaBaselineIsOlder(deltaSince, period.from_date)
                        ? t("kpi.deltaSince", { date: formatDate(deltaSince) })
                        : t("kpi.vsLastMonth")}
                    </span>
                  </p>
                )}
              </div>
            </div>

            {/* R17: DETAIL. The three legs are the headline taken apart \u2014 you read out "my net
              worth is \u20ac 82.400, up \u20ac 1.230 this month", not the accounts/investments/owned split
              behind it. The marker REPLACES the legs' own element in each branch rather than
              wrapping it, so the phone card keeps its gap-3 stack. */}
            {nwLegs ? (
              <CardDetail className="flex flex-col gap-1.5">
                {(
                  [
                    ["\u21b3", t("kpi.legAccounts"), nwLegs.accounts, false],
                    // Her middle leg is quiet whatever it holds: the accounts and the owned
                    // minus owed are money you can move, and investments are money that moves
                    // by itself. The ink says which of the three the reader can act on.
                    ["+", t("kpi.legInvestments"), nwLegs.investments, true],
                    ["\u00b1", t("kpi.legOwnedMinusOwed"), nwLegs.ownedMinusOwed, false],
                  ] as const
                ).map(([glyph, label, value, alwaysQuiet]) => (
                  <div key={label} className="flex items-baseline justify-between gap-3">
                    <span className="truncate text-[11.5px] text-text-secondary">
                      <span className="text-text-muted">{glyph}</span> {label}
                    </span>
                    {/* THE CONTROL BELONGS TO THE STATE — the designer's rule of 18 August,
                      applied forwards rather than after the fact. "Assets − liabilities: € 0" is
                      what a reader who owns a house and a mortgage sees before they have told the
                      app about either, and the app has no other place that ever mentions it: the
                      manual-asset hooks have exactly one consumer, a tab inside Settings →
                      Holdings, and nothing on the dashboard, in onboarding or on this card points
                      at it. "Nothing recorded" is a state, so the way to answer it hangs here.

                      On the COUNT and not on the zero, because assets that exactly cancel debts
                      is a measurement and this is an absence. The trace counts its own rows, so
                      the two are already distinguishable without a second request. */}
                    {label === ownedMinusOwedLabel && nwLegs.ownedMinusOwedRecorded === 0 ? (
                      <Link
                        href="/settings/assets"
                        className="text-[13px] text-text-muted underline decoration-border-soft underline-offset-2 hover:text-text-primary"
                      >
                        {t("kpi.legRecordThem")}
                      </Link>
                    ) : (
                      <span
                        className={cn(
                          "num tabular text-[13px]",
                          alwaysQuiet || value === 0 ? "text-text-muted" : "text-text-primary",
                        )}
                      >
                        {formatEur(value, "sum")}
                      </span>
                    )}
                  </div>
                ))}
              </CardDetail>
            ) : null}
          </div>

          <div
            className={cn(
              /* The 20px gap is plain: `CardDetail` cancels its own share of it while it collapses.
                 Never animate it here too (#621's old workaround): two fixes overshoot by 40px. */
              "hidden sm:flex w-full gap-[20px]",
              /* CENTRED IN REST, and the card falls back to its own content height with it.
                 Stretched, the 66px line box was pulled to whatever the row was tall and the card
                 with it — Vermogen stood at roughly twice the height it needs, which is the
                 opposite of what rest is for. Centred, the line box sits on the text: its bottom
                 near the reading line's baseline and its top near the figure, which is where her
                 drawing puts it. The full state keeps `h-full`/`items-stretch`: there the right
                 column carries rows that must fill the card. */
              rest ? "items-center" : "h-full items-stretch",
            )}
          >
            {/* Her left column is a COLUMN with the tile inside the label row, not a row with
              the tile beside everything. That difference is visible: with the tile outside,
              the 40px figure sits indented past it instead of on the card's left edge. */}
            {/* HER ZEN CSS relaxes this column to `flex:0 1 auto` — with the split gone it has
              no second column to hold 1.15 of, and the figure sat indented in a share of a row
              it now has to itself. */}
            <div
              className={cn("flex flex-col gap-[8px] min-w-0", rest ? "flex-none" : "flex-[1.15]")}
            >
              <div className="flex items-center gap-[9px]">
                <div className="w-[25px] h-[25px] rounded-[9px] bg-bg-elevated text-text-muted flex items-center justify-center flex-shrink-0">
                  <Wallet size={13} strokeWidth={stroke16(1.3)} />
                </div>
                <p className="label-micro">{t("kpi.netWorth")}</p>
                <span className="flex-1" />
                {/* R17: DETAIL — a chevron that opens what rest just took away is noise on a
                  resting card. */}
                {/* NO MENU IN THE TOP BAND — her correction of 16 August. Vermogen, Veilig om
                  uit te geven and Peilingen stand above Transacties, carry the board's answer,
                  and are turned on and off in the cards modal alone. The chevron is the whole
                  right-hand side here, as it was before this round.
                  "Mijlpalen bewerken…" is out of her closed table with it, and for the table's
                  own reason: two routes to one handling is what it exists to prevent, and with
                  the drawer's button already there a menu entry would have been the second.
                  The dialog keeps the route it had (`net-worth-trend.tsx`). */}
                <CardDetail className="flex flex-none items-center">
                  <button
                    type="button"
                    onClick={toggleNetworthDrawer}
                    aria-expanded={networthDrawerOpen}
                    aria-controls="drawer-networth"
                    aria-label={t("netWorthTrend.title")}
                    className="grid h-[24px] w-[24px] -my-[3px] -mr-[6px] place-items-center rounded-full text-text-muted transition-colors hover:text-text-primary"
                  >
                    <ChevronDown
                      size={9}
                      strokeWidth={1.6}
                      className={cn("transition-transform", networthDrawerOpen && "rotate-180")}
                    />
                  </button>
                </CardDetail>
              </div>

              {noAccounts ? (
                /* Her sentence, verbatim from Balance - lege kaarten.dc.html, and her one
                   button. "doe" — the reader can hurry this along, so it gets an action. */
                <CardEmpty
                  action={
                    <Link
                      href={bankLinkHref(bankRoute)}
                      className="rounded-full px-[14px] py-[7px] text-[11.5px] font-semibold"
                      style={{ background: "rgb(var(--pill-bg))", color: "rgb(var(--pill-ink))" }}
                    >
                      {bankRoute === "import"
                        ? t("connectBank.routeImportAction")
                        : t("kpi.emptyAction")}
                    </Link>
                  }
                >
                  {t("kpi.emptyLine")}
                </CardEmpty>
              ) : (
                <div className="flex items-baseline gap-[11px]">
                  {isLoading ? (
                    <div className="skeleton h-6 w-28" />
                  ) : (
                    <div className="flex items-baseline gap-2 min-w-0">
                      {/* No font-weight or tracking utility here on purpose: --num-weight and
                      --num-tracking now reach the figure from globals.css. */}
                      <ExplainableAmount
                        trace={data?.net_worth_trace}
                        figure="net_worth.v1"
                        formatted={formatEur(netWorth, "sum")}
                        label={t("figures.explain", { name: t("kpi.netWorth") })}
                        panelId="net-worth-figure"
                        untraced={computedCaption ?? lateEntryLine}
                        caveat={hasRepayableDebt ? "loanPaymentIsWholeAmount" : undefined}
                        className="text-[40px] num text-text-primary leading-none whitespace-nowrap"
                      />
                    </div>
                  )}
                  {!isLoading && deltaPct !== undefined && deltaPct !== null && (
                    <span
                      className={cn(
                        "inline-flex items-center gap-[3px] px-[7px] py-[3px] rounded-full text-[10.5px] font-semibold leading-none",
                        isPositive ? "text-income bg-income-soft" : "text-expense bg-expense-soft",
                      )}
                    >
                      <DeltaIcon size={9} strokeWidth={1.8} />
                      {formatPercent(Math.abs(deltaPct))}
                    </span>
                  )}
                </div>
              )}

              {/* The calculated caption above the delta line (#1559): provenance, in the slot the
                as-of caption of the old stand-in had. */}
              {/* AND THE WHOLE SLOT IS DETAIL SINCE 10 SEPTEMBER 2026 — the owner's ruling, and it
                reverses R18 for this line. R18 kept a reading line in Zen because it is what you
                would say out loud; his reading is that a resting board holds the ANSWER and
                nothing that explains it. Measured on his own screen, four cards still spoke in
                Zen and they were exactly the four carrying a reading line — this one, Veilig,
                Geldstroom and Uitgavenpatroon — so the exception was the rule.
                Both lines, not just the delta: the calculated caption is provenance, which the
                CardDetail head already lists as detail. Leaving it would make the resting card
                speak only on the periods the figure happens to be calculated, which is the least
                predictable version of the rule. */}
              {!noAccounts && !isLoading && computedCaption && (
                <CardDetail>
                  <p className="text-[11.5px] leading-[normal] text-text-muted">
                    {computedCaption}
                  </p>
                </CardDetail>
              )}

              {!noAccounts && !isLoading && delta !== 0 && (
                <CardDetail>
                  <p
                    className={cn(
                      "text-[11.5px] leading-[normal] tabular",
                      measuredInk(delta, isPositive ? "text-income" : "text-expense"),
                    )}
                  >
                    {isPositive ? "+" : ""}
                    {formatEur(delta, "row")}
                    <span className="text-text-muted ml-1">
                      {entryNotGrowth ? t("kpi.afterEntry") : t("kpi.vsLastMonth")}
                    </span>
                  </p>
                </CardDetail>
              )}
            </div>

            {/* A 1px element with a vertical inset, not a border on the column: her rule
              stops 5px short of the card's padding box at both ends. The divider and the
              column stay even when the legs do not — the trace is computed for the LIVE
              headline only, so on every month but the current one the card would otherwise
              drop its right half and leave a 40px figure alone in a 1.18fr box. */}
            {/* R17: DETAIL, and the rule goes WITH the column it separates — a divider with
              nothing on its right is a hairline hanging off the figure. Two markers rather than
              one around both: they are two items of the same flex row, and a single wrapper
              would take one slot and re-divide the row's width. */}
            {/* R20 (v4.1) REPLACES D2 HERE — "een kaart die minder kan zeggen, krimpt óf zegt
              iets anders, nooit een gat". D2 was written for a card free to shrink; this one is
              pinned by its neighbour on a stretch grid, so shrinking is not on offer and the
              column used to stand empty for every month but the running one. Now it switches
              measurement instead: where the month started, and what it did. The rule and the
              column stay in both cases. */}
            {!noAccounts && (nwLegs || monthLegs) && (
              <CardDetail axis="row" className="flex">
                <span className="w-px flex-none self-stretch bg-border-soft my-[5px]" />
              </CardDetail>
            )}
            {/* HER RESTING SHAPE, and this card had none. Her zen row reads "antwoord + vonk
              56px; de driedeling valt weg": the three legs go, and a 56px spark takes the space
              they leave. Ours dropped the legs, the rule and the foot correctly and then put
              nothing there, so the resting card was a figure alone in a column still sized for
              two. Same exception her Spaardoelen makes — a shape that exists ONLY at rest,
              because in the full state the drawer already draws this line. */}
            {/* R17's shape class "66px · lijn" with placement `naast` — the one card that has it.
              THIS IS NOT THE `onder` MECHANIC, and the difference is what a wide band card IS:
              two columns, not a stack. Her rule for this card, since the Zen round: "Vermogen
              krijgt in rust zijn twaalfmaandslijn. Zonder de rijlijst ernaast bleef de
              RECHTERHELFT van die brede kaart leeg … de tekstkolom zakt terug naar zijn eigen
              breedte in plaats van 1,15fr, zodat alle ruimte die de cijfers niet nodig hebben
              naar de grafiek gaat."
              It was briefly placed at the bottom on `onder`, which is the masonry mechanic, and
              on a full-width card that reads as a second card edge — a hairline across the whole
              width with a gap above it, so the card looks cracked. The placement was the fault,
              not the drawing.
              So: no 66px clamp (that belongs to `onder`) and no space-between — it fills the
              row's inner height, and the text column beside it is already `flex-none` in rest. */}
            {rest && !noAccounts && spark && (
              <div className="flex flex-1 items-center min-w-0" aria-hidden data-vorm="lijn naast">
                <svg
                  viewBox="0 0 120 66"
                  fill="none"
                  preserveAspectRatio="none"
                  /* 88 DRAWN, 66 OCCUPIED — the owner's ruling of 12 September 2026: *"de
                     vermogen grafiek in Zen mode moet verder naar beneden strekken tot de
                     onderkant van de lijn van de kaart Vrij te besteden."*

                     Measured in Zen at 1800x1042: this spark ended at y=288 and that card's meter
                     ends at y=310. The twenty-two pixels between them are this negative margin.

                     WHY NOT SIMPLY `h-[88px]`. The height of the row is set by the text column
                     beside it, and a taller child would push the row — and with it the card —
                     down by the same amount. `-mb-[22px]` takes those pixels back out of the
                     MARGIN box, so the row still measures 66 and the card keeps its height while
                     the drawing reaches into the space below it. The card's own bottom padding is
                     what it grows into; it stops well short of the edge.

                     AND THIS IS NOT THE FILL-THE-ROW MECHANIC THAT WAS REJECTED. That build let
                     the svg take the whole inner height, which stretched the same twelve months
                     nearly four times — a deposit became a cliff and the card doubled. This is a
                     fixed 1.33x of a fixed 66, so the shape is the same shape, a third taller.
                     `onder` and `naast` remain placements rather than heights. */
                  className="block h-[88px] -mb-[22px] w-full"
                >
                  <path d={spark.area} fill="rgb(var(--c-border-soft))" />
                  {/* Her 1b: solid from the first measured point, and the calculated stretch
                    before it dotted in the line's own ink and width. A window that is all one
                    kind draws only that path. */}
                  {spark.line !== "" && (
                    <path
                      d={spark.line}
                      stroke="rgb(var(--c-text-muted))"
                      strokeWidth="1.6"
                      vectorEffect="non-scaling-stroke"
                    />
                  )}
                  {spark.dotted !== "" && (
                    <path
                      d={spark.dotted}
                      stroke="rgb(var(--c-text-muted))"
                      strokeWidth="1.6"
                      strokeDasharray="2 3"
                      vectorEffect="non-scaling-stroke"
                    />
                  )}
                </svg>
              </div>
            )}

            {/* NO ACCOUNT, NO TERMS (#1538). With nothing connected the headline gives way to her
              empty sentence, and this column went on printing the three terms of a figure that was
              no longer there: "Accounts € 0 + Investments & crypto € 0 \u00b1 Assets − liabilities € 0"
              beside "Connect an account", measured on a fresh instance. The rule and the spark
              already wait on `noAccounts`; the column waits with them. */}
            {!noAccounts && (
              <CardDetail
                /* THIS ONE COLLAPSES SIDEWAYS. It is a column in a horizontal row, so a height
                   collapse frees no width for the line beside it — measured, the line held 172px
                   for ~700ms and then jumped to 385 in one frame when this hit `display:none`.
                   Collapsing `grid-template-columns` instead lets the line grow over the same
                   `--t-vorm` the rest of the board is moving on. */
                axis="row"
                className={cn(
                  "flex flex-1 flex-col gap-[8px] min-w-0",
                  /* Her closed-month column lines up at the TOP with the answer, not centred:
                     two rows centred in a box sized for three sit visibly lower than the figure
                     they belong to. */
                  nwLegs ? "justify-center" : "justify-start",
                )}
              >
                {monthLegs
                  ? /* HER TWO ROWS. Same grammar as the three: the rows are the terms, the figure
                     above is the sum — and here that holds by construction, because the opening
                     balance IS the answer minus the change. */
                    monthLegs.map(([glyph, label, value]) => (
                      <div key={label} className="flex items-baseline justify-between gap-[12px]">
                        <span className="truncate whitespace-nowrap text-[11.5px] text-text-secondary">
                          <span className="text-text-muted">{glyph}</span> {label}
                        </span>
                        <span
                          className={cn(
                            "num tabular text-[13px]",
                            value === 0 ? "text-text-muted" : "text-text-primary",
                          )}
                        >
                          {/* Both legs as a SUM. The `signed` flag was doubling as a format
                            choice, so the two lines of one column took two notations: the opening
                            balance spelled out as "€ 109.285" and the month's change abbreviated
                            as "€ 12,4K" directly under it. R12 forbids exactly that — "nooit twee
                            notaties in één rij" — and `signed` is about the SIGN, which the leg
                            already renders beside this. */}
                          {formatEur(value, "sum")}
                        </span>
                      </div>
                    ))
                  : nwLegs
                    ? /* Three legs, not an assets/liabilities pair. The pair showed two of the
                    trace's five components and silently dropped the other three, so the card's
                    sub-lines did not add up to its own headline. These do —
                    `netWorthLegsFromTrace` puts every component in exactly one row. */
                      (
                        [
                          ["\u21b3", t("kpi.legAccounts"), nwLegs.accounts],
                          ["+", t("kpi.legInvestments"), nwLegs.investments],
                          ["\u00b1", t("kpi.legOwnedMinusOwed"), nwLegs.ownedMinusOwed],
                        ] as const
                      ).map(([glyph, label, value]) => (
                        <div key={label} className="flex items-baseline justify-between gap-[12px]">
                          <span className="truncate whitespace-nowrap text-[11.5px] text-text-secondary">
                            <span className="text-text-muted">{glyph}</span> {label}
                          </span>
                          {/* NOTHING RECORDED IS A STATE HERE TOO (#1687), the narrow card's door on
                            the same count. Measured on a fresh instance at 1440: this column read
                            "Assets − liabilities € 0" beside one linked account, where the narrow
                            card says "Record them". A zero is assets that cancel debts; this was an
                            absence. */}
                          {label === ownedMinusOwedLabel && nwLegs.ownedMinusOwedRecorded === 0 ? (
                            <Link
                              href="/settings/assets"
                              className="text-[13px] text-text-muted underline decoration-border-soft underline-offset-2 hover:text-text-primary"
                            >
                              {t("kpi.legRecordThem")}
                            </Link>
                          ) : (
                            <span
                              className={cn(
                                "num tabular text-[13px]",
                                value === 0 ? "text-text-muted" : "text-text-primary",
                              )}
                            >
                              {formatEur(value, "sum")}
                            </span>
                          )}
                        </div>
                      ))
                    : null}
              </CardDetail>
            )}
          </div>

          {/* HER VOETZIN, rewritten by her on 2026-07-31 and now buildable.
            "80% zit in beleggingen en crypto — het deel dat dagelijks beweegt."
            Her first version ended "— daar komt de daling van deze maand ook vandaan", which is a
            claim about how each component MOVED, and the trace holds one snapshot of now with no
            previous-month value per component. Her replacement says what those components ARE,
            and that is true without a single historical figure.
            The share comes from the SAME trace that feeds the headline (investments + crypto over
            the total), so the sentence and the number above it cannot drift apart — her own mock
            arithmetic is the same division: 97.283 / 121.685 = 80%.
            R17 DETAIL, because it summarises the legs, which are detail; if it stayed at rest it
            would explain a breakdown that is no longer on the card. */}
          {/* A CLOSED MONTH GETS A DIFFERENT SENTENCE, not none. Dropping it left 74px of empty
            card across the full width — measured, and sent to her, because the footer is what
            closes the card's bottom edge. Her ruling: the sentence stays and only its content
            changes. "80% zit in beleggingen en crypto" describes the composition of TODAY, so
            under a figure from April it would put a number from now beneath a number from then;
            what a finished month still needs is a yardstick — was this a normal one. The month's
            own amount is never repeated here: that is row 2's job. */}
          {!noAccounts && monthLegs && monthPace && (
            <CardDetail className="mt-auto border-t border-border-soft pt-[9px] text-[11.5px] leading-[1.45] text-pretty text-text-muted">
              {monthPace.kind === "average" ? (
                <>
                  {paceParts(monthPace.above)[0]}
                  <b className="tabular font-semibold text-text-secondary">
                    {formatEur(monthPace.average, "row")}
                  </b>
                  {paceParts(monthPace.above)[1]}
                </>
              ) : (
                <>
                  {firstStandParts[0]}
                  <b className="tabular font-semibold text-text-secondary">
                    {formatEur(monthPace.balance, "sum")}
                  </b>
                  {firstStandParts[1]}
                  {formatDate(monthPace.date)}
                  {firstStandParts[2] ?? ""}
                </>
              )}
            </CardDetail>
          )}

          {!noAccounts && volatileShare != null && (
            <CardDetail className="mt-auto border-t border-border-soft pt-[9px] text-[11.5px] leading-[1.45] text-pretty text-text-muted">
              {volatileParts[0]}
              <b className="font-semibold text-text-secondary">{formatPercent(volatileShare)}</b>
              {volatileParts[1]}
            </CardDetail>
          )}

          {/* HER F13 LINE, once at the card's foot while it prints a dash. Outside both branches,
            so the narrow and the wide card each carry it exactly once. */}
          <CardDashLegend answer={nwAnswerDash} detail={nwDetailDash} />

          {/* HER DRAWER for this card: the twelve-month development. It used to be a card of its
            own in the masonry, which put the same figure on the board twice — once as the
            headline here and once as the last point of that line. As a drawer it is what it
            always was: the working behind the answer. */}
          <CardDrawer
            id="drawer-networth"
            open={networthDrawerOpen}
            label={t("netWorthTrend.title")}
          >
            <NetWorthTrend />
          </CardDrawer>
        </div>
      )}

      {/* ── Row 2 · one card, four cells with INSET dividers (never edge-to-edge) ── */}
      {slot !== "networth" && (
        /* The bar carries the Welzijn drawer, so it takes `relative` and gives up its bottom
          corners while the drawer is open. `overflow-hidden` had to go with it: it existed to
          clip the four cells to the card's radius, and it would have clipped the drawer too. */
        <div
          data-board-row="stats"
          className={cn(
            "card grid grid-cols-2 !p-0 min-[860px]:grid-cols-4",
            bandDimmed && "opacity-60 transition-opacity",
            drawerOpenCardClass(healthDrawerOpen),
          )}
        >
          {/* INCOME AND EXPENSES EXPLAIN THEMSELVES NOW, and what unblocked it was not this file.
              All three tiles used to ship `cashflow.v1`; `figureDefinition` keys on the spec
              version, so the only entry any of them could open was titled Cashflow and began
              "Income minus expenses over the period you chose" — a difference, over an income
              tile. They were left plain in #877 and #880 for that reason. Each quantity now
              carries its own version and its own glossary entry (#892).
              EXPENSES TAKES ITS SIGN FROM THE TILE. `expense_trace.result` is POSITIVE
              (`services/cashflow.py`, absolute=True) so that cashflow stays a subtraction; the
              tile renders money leaving, with a minus. `polarity={-1}` makes the panel say the
              same thing as the figure directly above it, which is the whole point of opening it. */}
          <StatCard
            emptyBand={bandEmpty}
            label={t("kpi.income")}
            value={income}
            icon={TrendingUp}
            tone="income"
            loading={isLoading}
            delta={incomeDelta}
            onClick={onDrilldownType ? () => onDrilldownType("credit") : undefined}
            explain={{
              trace: data?.income_trace,
              figure: "income.v1",
              panelId: "kpi-income-figure",
            }}
            /* R17: DETAIL via the slot (see StatCard). No state to reset here — the eye button
              and the portalled list it opens are ONE component, so its open state leaves with
              it; only a control that survives rest needs resetting. */
            footnote={<ExcludedCategoriesBadge leftOut={data?.left_out_bookings ?? 0} />}
          />
          <StatCard
            emptyBand={bandEmpty}
            label={t("kpi.expenses")}
            value={expenses == null ? null : -expenses}
            icon={TrendingDown}
            tone="expense"
            loading={isLoading}
            delta={expenseDelta}
            onClick={onDrilldownType ? () => onDrilldownType("debit") : undefined}
            explain={{
              trace: data?.expense_trace,
              figure: "expenses.v1",
              panelId: "kpi-expenses-figure",
              polarity: -1,
              comparison: toDateSentence,
            }}
          />
          <StatCard
            emptyBand={bandEmpty}
            label={t("kpi.cashflow")}
            value={cashflow}
            icon={ArrowLeftRight}
            tone="savings"
            loading={isLoading}
            delta={cashflowDelta}
            /* THE ONE TILE OF THE THREE WHERE EVERYTHING LINES UP: the glossary's `cashflow.v1`
               entry is titled Cashflow and its sentence is this tile's own, the sign matches
               (the trace's steps already negate the expense leg), and this component reads
               `cashflow_trace` anyway for the empty-band row count — so nothing new comes over
               the wire. It is also the only one of the three with no `onClick`, so the symbol
               button is not a control inside a control. */
            explain={{
              trace: data?.cashflow_trace,
              figure: "cashflow.v1",
              panelId: "kpi-cashflow-figure",
            }}
            footnote={
              /* YoY IS A SWITCH, and it has to look like one. Her note is blunt about it —
                "YoY was a dead label and is now a switch" — and ours was still the dead label:
                bare text with no border, no ground and no pressed state, which says nothing can
                be done to it. Her pressed state fills with --pill-bg; the resting state is an
                outlined pill, so the affordance exists before you hover.
                R17: DETAIL — the slot carries the marker (see StatCard), and because the toggle
                owns a mode the visible deltas read from, rest RESETS it (effect above). */
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  setYoyMode((v) => !v);
                }}
                aria-pressed={yoyMode}
                title={yoyMode ? t("kpi.switchToMom") : t("kpi.switchToYoy")}
                className={cn(
                  "-my-[5px] -mr-[6px] hidden items-center rounded-full border px-[8px] py-[3px] text-[10.5px] leading-none tracking-[0.04em] transition-colors sm:inline-flex",
                  yoyMode
                    ? "border-transparent bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))]"
                    : "border-[color:var(--ctl-line)] text-text-muted hover:text-text-primary",
                )}
              >
                {yoyMode ? t("kpi.yoyActive") : t("kpi.yoyToggle")}
              </button>
            }
          />

          {/* ── Row 2 ──────────────────────────────────────────────────────────
          Top counterparty and biggest category used to be two 92px tiles here, then one slim
          line in the insights bar. Both are gone: the biggest category is the Geldstroom card's
          own answer, and the top counterparty was one transaction wearing a label — the owner's
          decision A of 6 August, after her header v2 took the row out of the head. */}
          <HealthTile period={period} emptyBand={bandEmpty} />
          <HealthDrawer period={period} />

          {/* HER ONE LINE, on the baseline where the four amounts would be. Absolute against the
            card so it runs the full width rather than sitting inside one of four cells, and
            bottom-anchored to the cells' own 15px padding — which is exactly where the figures
            sit, because the value row is the last thing in every cell. The cells keep a 23px
            spacer where their figure was, so the bar does NOT change height: her rule, and the
            reason for it is that this bar is the top edge of the board — if it grew when the
            first transaction landed, everything under it would move. */}
          {bandEmpty && (
            <p className="pointer-events-none absolute bottom-[15px] left-[18px] right-[18px] text-[11.5px] leading-none text-text-muted">
              {t("kpi.bandEmptyLine")}
            </p>
          )}
        </div>
      )}
    </>
  );
});
