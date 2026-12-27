"use client";

import { memo, useMemo, useState, useRef } from "react";
import type { ReactNode } from "react";
import { BarChart3, ChevronDown } from "lucide-react";
import { useBudgetEnvelopes, useCategoryName } from "@/hooks/use-api";
import { useInViewOnce } from "@/hooks/use-in-view";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { formatDecimal, formatEur, cn, measuredInk } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { byAmountThenId } from "@/lib/rank";
import { isOverEnvelope } from "@/lib/budget-boundary";
import { monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import type { BudgetEnvelopeItem } from "@/lib/types";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardEmpty, CardSkeleton, CardStale } from "@/components/dashboard/card-states";
import { ExplainableAmount } from "@/components/dashboard/figure-explain";
import { BudgetEnvelopesCounterpart } from "@/components/dashboard/budget-envelopes-counterpart";
import { BudgetBranchDrawer } from "@/components/dashboard/budget-branch-drawer";
import { useOpenPlanFromUrl } from "@/hooks/use-open-plan-from-url";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import {
  CardDrawer,
  drawerOpenCardClass,
  useCardDrawer,
  useOpenDrawerId,
} from "@/components/ui/card-drawer";
import { BudgetSettings } from "@/components/dashboard/budget-settings";
import { useChartColors } from "@/hooks/use-chart-colors";
import { getCategoryIcon } from "@/lib/category-icons";
import { stroke16 } from "@/lib/icon-stroke";
import { baan } from "@/lib/vorm";

/*
 * THE CARD READS THE BOARD (her ruling of 20 September 2026, #1255). Every figure with an envelope
 * word on it — budgeted, spent, left — comes from the envelope rows of `GET /budgets/envelopes`,
 * never from the category breakdown filtered on budgeted categories: the card names the board as
 * its source ("this month · Envelopes"), and whoever names a source may not answer differently
 * from it. Spent is therefore NET of refunds and counts the WHOLE branch under a budgeted category,
 * exactly as the board's row does; the card's total is the board's foot. The donut, the expenses
 * KPI and the reports keep the breakdown's gross reading — category words, category figures.
 *
 * WHICH MONTH: TODAY'S, always — the month the board itself opens on (owner, 20 September 2026,
 * on the read review). The board's GET is not a pure read: it makes the month's envelope rows
 * where they are missing and commits them, and a row made for an earlier month moves that
 * category's running balance — its anchor — and with it today's Available and Ready to assign.
 * The board only ever does that for a month the reader opened on purpose. A card that followed
 * the dashboard period into the past would have done it for a glance, so the period does not
 * reach this card, and "this month · Envelopes" is true of every figure on it.
 *
 * WHAT LEFT WITH THE BREAKDOWN: the projected end-of-month figure, the three- and twelve-month
 * averages (category figures, by her rule), last month's figure (a second board month is a second
 * write), the scenario overlay (the board has none; the sandbox is off) and the sentence that
 * said this card counted only synced accounts — the board counts every account, so the sentence
 * had stopped being true.
 */

interface BudgetOverviewProps {
  /** The category and the board month the card counted it in (#2825, DRL-4). */
  onDrilldownCategory?: (categoryId: string, monthKey: string) => void;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

/** Join reading-line parts with her middle dot, keeping React nodes intact. */
function joinReading(parts: ReactNode[]): ReactNode {
  return parts.flatMap((part, i) => (i === 0 ? [part] : [" · ", part]));
}

/** A figure the server may have withheld: `null` on the wire where the trace says NaN. */
type Figure = number | null;

function isFigure(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** Σ over the rows in minor units of the base (#1850), or null the moment one is withheld. */
function sumOrNull<T>(rows: T[], pick: (row: T) => Figure): Figure {
  return sumAmounts(rows.map(pick), getBaseCurrency());
}

/**
 * The row's ceiling: what the envelope had this month — carried in plus assigned. The same figure
 * the board's meter runs to and the alert compares against (#1020, owner's decision of 12
 * September). AS THE BOARD STATES IT, sign included: taking back more than was assigned leaves a
 * negative `budgeted_amount` on the board, and the card's "of € X budgeted" has to be Σ of the
 * same terms the board's Available is built from, or the two stop reconciling. Only the BAR floors
 * it (`barCeiling`) — a meter has no width for a negative denominator.
 */
function ceilingOf(item: BudgetEnvelopeItem): Figure {
  // A withheld opening is no ceiling: `null + 100` would be 100 in JavaScript.
  return sumAmounts([item.opening_balance, item.budgeted_amount], getBaseCurrency());
}

function barCeiling(ceiling: Figure): number {
  return isFigure(ceiling) ? Math.max(0, ceiling) : 0;
}

function previousMonthName(monthKey: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 2, 1),
  );
}

// ── Hover tooltip ─────────────────────────────────────────────────────────────

/**
 * The figures a row's hover panel states. Explicit terms rather than an envelope, because a GROUP
 * row (budgeted children of an unbudgeted parent) has no envelope of its own — its terms are the
 * children's, summed — and it deserves the same panel as a leaf.
 */
interface RowFigures {
  spent: Figure;
  available: Figure;
  ceiling: Figure;
  refunded: Figure;
  opening: Figure;
  monthKey: string;
}

function figuresOf(item: BudgetEnvelopeItem): RowFigures {
  return {
    spent: isFigure(item.spent_amount) ? item.spent_amount : null,
    available: isFigure(item.available_amount) ? item.available_amount : null,
    ceiling: ceilingOf(item),
    refunded: isFigure(item.refunded_amount) ? item.refunded_amount : null,
    opening: isFigure(item.opening_balance) ? item.opening_balance : null,
    monthKey: item.month_key,
  };
}

function BudgetTooltip({ figures }: { figures: RowFigures }) {
  const t = useT();
  const ceiling = barCeiling(figures.ceiling);
  const pct =
    isFigure(figures.spent) && ceiling > 0 ? Math.max(0, (figures.spent / ceiling) * 100) : null;

  return (
    <div className="absolute right-0 top-full z-50 mt-1.5 w-52 rounded-xl border border-border bg-bg-surface shadow-lg p-3 pointer-events-none">
      <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[11.5px]">
        <span className="text-text-muted">{t("budget.spentLabel")}</span>
        {/* NET, WITH ITS SIGN in the ordinary ink: more back than out reads below zero (#1236). */}
        <span className="num tabular text-text-primary text-right">
          {formatEur(figures.spent, "row")}
        </span>

        {/* A withheld refund is the dash, as in the branch drawer, never a hidden line (#2107). */}
        {(figures.refunded === null || figures.refunded > 0.005) && (
          <>
            <span className="text-text-muted">{t("budget.drawerBack")}</span>
            <span className="num tabular text-text-primary text-right">
              {formatEur(figures.refunded === null ? null : -figures.refunded, "row")}
            </span>
          </>
        )}

        {/* REMAINING IS THE ENVELOPE'S OWN AVAILABLE — the figure her example names ("over € 100"
          against "beschikbaar € 112,50" became one number), no client subtraction. */}
        <span className="text-text-muted">{t("budget.remainingLabel")}</span>
        <span
          className={cn(
            "num text-right",
            measuredInk(
              figures.available,
              isOverEnvelope(figures.available) ? "text-expense" : "text-income",
            ),
          )}
        >
          {formatEur(figures.available, "row")}
        </span>

        {isFigure(figures.opening) && figures.opening > 0.005 && (
          <span className="text-text-muted col-span-2 text-[10.5px]">
            {t("budgets.gauge.carriedFrom", {
              amount: formatEur(figures.opening, "row"),
              month: previousMonthName(figures.monthKey),
            })}
          </span>
        )}

        <span className="col-span-2 border-t border-border mt-0.5 pt-0.5" />
        <span className="text-text-muted">
          {t("budget.pctUsed", { pct: "" })
            .replace(/\s*%\s*$/, "")
            .trim()}
        </span>
        <span className="num text-text-primary text-right">
          {pct === null ? formatEur(null, "row") : `${formatDecimal(pct, 0)}%`}
        </span>
      </div>
    </div>
  );
}

// ── Budget row ────────────────────────────────────────────────────────────────

/**
 * The bar codes STATUS, not which category it is — that is already in the label, and a
 * ladder slot carrying a semantic role changes meaning the moment the ladder moves.
 *
 * OVER IS THE BOARD'S WORD, handed in — the envelope's Available below zero — never read off the
 * bar's own percentage: an envelope with nothing assigned and one booking on it is over with a
 * ceiling of zero, where any percentage reads 0 and a bar deciding for itself drew an empty
 * green track under a red figure. Over budget the bar is TWO-PART, and the colour boundary falls
 * exactly on the budget position, so the red length is proportional to the overspend rather than
 * to the bar: 0.5% over shows a sliver of red, 220% over shows two thirds. `budget / spent` is
 * that boundary as a fraction of the whole bar; with no ceiling at all the whole bar is red.
 */
function budgetBarStatus(
  spent: Figure,
  budget: number,
  isOver: boolean,
  BUDGET: { ok: string; near: string; over: string },
) {
  if (!isFigure(spent)) {
    // A withheld figure has no width — the dash beside it says why.
    return { over: false as const, fill: BUDGET.ok, boundaryPct: 100, widthPct: 0 };
  }
  const usedPct = budget > 0 ? (spent / budget) * 100 : 0;
  if (isOver) {
    return {
      over: true as const,
      fill: BUDGET.over,
      // Guard the division: a NaN width would silently render a full red bar.
      boundaryPct: spent > 0 && budget > 0 ? Math.min(100, (budget / spent) * 100) : 0,
      widthPct: 100,
    };
  }
  return {
    over: false as const,
    fill: usedPct >= 90 ? BUDGET.near : BUDGET.ok,
    boundaryPct: 100,
    widthPct: Math.min(100, Math.max(0, usedPct)),
  };
}

function BarTrack({
  status,
  BUDGET,
  animate,
  testId,
}: {
  status: ReturnType<typeof budgetBarStatus>;
  BUDGET: { ok: string; near: string; over: string };
  animate: boolean;
  testId?: string;
}) {
  return (
    <div className="relative h-[4px] flex items-center">
      <div className="absolute inset-x-0 h-[4px] rounded-full bg-border-soft" />
      <div
        data-testid={testId}
        className="absolute left-0 flex h-[4px] overflow-hidden rounded-full transition-[width] duration-[var(--t-vorm)]"
        style={{
          width: `${animate ? status.widthPct : 0}%`,
          background: status.fill,
        }}
      >
        {status.over && (
          <>
            <i style={{ width: `${status.boundaryPct}%`, background: BUDGET.near }} />
            <i style={{ flex: 1, background: BUDGET.over }} />
          </>
        )}
      </div>
    </div>
  );
}

function BudgetRow({
  item,
  onDrilldown,
  indent = false,
  animate = true,
}: {
  item: BudgetEnvelopeItem;
  onDrilldown?: (id: string) => void;
  indent?: boolean;
  animate?: boolean;
}) {
  const { BUDGET } = useChartColors();
  const catName = useCategoryName();
  const [hovered, setHovered] = useState(false);
  const rowRef = useRef<HTMLDivElement>(null);

  const CategoryIcon = getCategoryIcon(item.category_icon);
  const figures = figuresOf(item);
  const ceiling = barCeiling(figures.ceiling);
  // THE BAR NEVER RUNS BELOW ZERO: a month with more back than out is a negative net figure, and
  // a meter has no width for that — it stands at 0, as the board's does (#1236).
  const barSpent = isFigure(figures.spent) ? Math.max(0, figures.spent) : null;
  // 100% IS SPENT, NOT OVERSPENT (#459): over is the board's own sign, available below zero.
  // An envelope spent to the cent has available 0 and keeps the ordinary ink.
  const isOver = isOverEnvelope(figures.available);
  const status = budgetBarStatus(barSpent, ceiling, isOver, BUDGET);

  return (
    // ONE element, not a wrapper around the row: her row is a 6px column 28px tall, and an
    // outer positioning div with its own padding made ours 30.5 and put the gap a level down
    // where nothing measuring the row could see it. The hover tint now covers exactly the row.
    <div
      ref={rowRef}
      className={cn(
        "relative flex select-none flex-col gap-[6px]",
        indent && "pl-3",
        onDrilldown && "row-actionable cursor-pointer",
      )}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <div
        className="contents"
        onClick={onDrilldown ? () => onDrilldown(item.category_id) : undefined}
        role={onDrilldown ? "button" : undefined}
        tabIndex={onDrilldown ? 0 : undefined}
        onKeyDown={
          onDrilldown
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onDrilldown(item.category_id);
                }
              }
            : undefined
        }
      >
        {/* 17px, not the inherited 1.5. The tallest thing on this line is the 13px serif figure,
          and at 1.5 it alone makes the line 19.5 and the row 30.5 where hers is 28. */}
        <div className="flex items-center justify-between gap-3 leading-[17px]">
          {/* Her row: a 12px glyph in ONE muted ink, the name at 13px in the primary ink, and the
            amounts on the right. Colour on this card codes STATUS (the bar); identity is the label's. */}
          <span className="flex min-w-0 items-center gap-[9px] text-[13px] text-text-primary">
            <CategoryIcon
              size={12}
              strokeWidth={stroke16(1.3)}
              className="flex-shrink-0 text-text-muted"
            />
            <span className="truncate">{catName(item.category_id, item.category_name)}</span>
          </span>
          <span className="flex flex-shrink-0 items-center gap-[5px] text-[11.5px]">
            <span>
              {/* THE SIGN IN THE ORDINARY INK: a net figure below zero keeps its minus in the
                display ink; the expense ink is the board's red, pinned to available < 0. */}
              <span
                className={cn("num text-[13px]", isOver ? "text-expense" : "text-text-primary")}
              >
                {formatEur(figures.spent, "row")}
              </span>
              {isFigure(figures.ceiling) && Math.abs(figures.ceiling) > 0.005 && (
                <>
                  {" "}
                  <span
                    data-testid={`budget-budget-value-${item.category_id}`}
                    className="tabular text-text-muted"
                  >
                    / {formatEur(figures.ceiling, "row")}
                  </span>
                  {/* THE PERCENTAGE IN FIGURES, and only in the drawer. Her sub-row writes
                    "€ 58 / € 70 · 83%"; at 4px a bar cannot tell 83% from 89%. `Math.round`
                    here is on a PERCENTAGE, never on an amount (ADR-0003 untouched). */}
                  {indent && barSpent !== null && ceiling > 0 && (
                    <span className="tabular text-text-muted">
                      {" · "}
                      {Math.round((barSpent / ceiling) * 100)}%
                    </span>
                  )}
                </>
              )}
            </span>
            {/* THE CHEVRON'S COLUMN, HELD OPEN ON A ROW THAT HAS NO CHEVRON, so a leaf's figures end
              where a group's do (owner's ruling of 7 August 2026). */}
            <span aria-hidden className="w-[8px] flex-shrink-0" />
          </span>
        </div>
        <BarTrack
          status={status}
          BUDGET={BUDGET}
          animate={animate}
          testId={`budget-bar-fill-${item.category_id}`}
        />
      </div>
      {hovered && <BudgetTooltip figures={figures} />}
    </div>
  );
}

// ── Rows that open a drawer ───────────────────────────────────────────────────

/**
 * The two shapes a drawer sits under. A GROUP is an unbudgeted parent whose children carry their
 * own envelopes — the group row adds them up, the drawer lists them with their own ceilings. A
 * BRANCH is a budgeted category with subcategories under it — ONE envelope, whose Spent already
 * folds the whole branch (the envelope is the branch, her ruling), and whose drawer says where
 * within the branch the money went.
 *
 * THE GROUP'S TERMS ARE SUMS, AND A SUM WITH A WITHHELD TERM IS WITHHELD: one child whose spend
 * the server could not convert arrives as null, and a group row that read it as 0 would print a
 * measured-looking total and a calm ink over a child that may well be over. `sumOrNull`.
 */
interface ParentGroup {
  kind: "group";
  parentId: string;
  parentName: string;
  children: BudgetEnvelopeItem[];
  figures: RowFigures;
}

interface BranchRow {
  kind: "branch";
  item: BudgetEnvelopeItem;
}

function buildGroups(
  items: BudgetEnvelopeItem[],
  monthKey: string,
): {
  groups: ParentGroup[];
  standalone: BudgetEnvelopeItem[];
} {
  const childrenByParent = new Map<string, BudgetEnvelopeItem[]>();
  const standalone: BudgetEnvelopeItem[] = [];
  for (const item of items) {
    if (item.parent_id) {
      const arr = childrenByParent.get(item.parent_id) ?? [];
      arr.push(item);
      childrenByParent.set(item.parent_id, arr);
    } else {
      standalone.push(item);
    }
  }
  const groups: ParentGroup[] = [];
  for (const [parentId, children] of childrenByParent.entries()) {
    groups.push({
      kind: "group",
      parentId,
      /* category-name-ok: this BUILDS the fallback name; it is not a render. Every place
         `parentName` reaches a reader resolves it by id first. */
      parentName: children[0]?.parent_name ?? parentId,
      children: [...children].sort(
        byAmountThenId(
          (c) => (isFigure(c.spent_amount) ? c.spent_amount : Number.NEGATIVE_INFINITY),
          (c) => c.category_id,
        ),
      ),
      figures: {
        spent: sumOrNull(children, (c) => c.spent_amount),
        available: sumOrNull(children, (c) => c.available_amount),
        ceiling: sumOrNull(children, ceilingOf),
        refunded: sumOrNull(children, (c) => c.refunded_amount),
        opening: sumOrNull(children, (c) => c.opening_balance),
        monthKey,
      },
    });
  }
  return { groups, standalone };
}

function DrawerRow({
  label,
  drawerKey,
  count,
  figures,
  icon,
  animate = true,
}: {
  label: string;
  drawerKey: string;
  count: number;
  figures: RowFigures;
  icon: string | null;
  animate?: boolean;
}) {
  const { BUDGET } = useChartColors();
  const [hovered, setHovered] = useState(false);
  // PATTERN C — her sub-drawers hang off the CARD's bottom edge, exactly like the card drawers:
  // same shell, one open at a time across the whole board. Nothing below the row moves (R10).
  const { open: expanded, toggle: toggleExpanded } = useCardDrawer(drawerKey);
  const drawerId = `budget-drawer-${drawerKey}`;
  const Icon = getCategoryIcon(icon);
  const isOver = isOverEnvelope(figures.available);
  const barSpent = isFigure(figures.spent) ? Math.max(0, figures.spent) : null;
  const status = budgetBarStatus(barSpent, barCeiling(figures.ceiling), isOver, BUDGET);

  return (
    <div
      className="relative flex flex-col gap-[7px]"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        className="row-actionable flex w-full flex-col gap-[6px]"
        onClick={toggleExpanded}
        aria-expanded={expanded}
        aria-controls={drawerId}
      >
        <div className="flex items-center justify-between gap-3 leading-[17px]">
          <span className="flex min-w-0 items-center gap-[9px] text-[13px] text-text-primary">
            <Icon size={12} strokeWidth={stroke16(1.3)} className="flex-shrink-0 text-text-muted" />
            <span className="truncate text-left">
              {label}{" "}
              {/* leading-none, or the line grows: a 10.5px inline sharing the 17px line-height
                gets a larger half-leading than the name beside it and the line box becomes 17.5. */}
              <span className="text-[10.5px] leading-none text-text-muted">({count})</span>
            </span>
          </span>
          <span className="flex flex-shrink-0 items-center gap-[5px] text-[11.5px]">
            <span>
              <span
                className={cn("num text-[13px]", isOver ? "text-expense" : "text-text-primary")}
              >
                {formatEur(figures.spent, "row")}
              </span>
              {isFigure(figures.ceiling) && Math.abs(figures.ceiling) > 0.005 && (
                <>
                  {" "}
                  <span className="tabular text-text-muted">
                    / {formatEur(figures.ceiling, "row")}
                  </span>
                </>
              )}
            </span>
            <ChevronDown
              size={8}
              strokeWidth={stroke16(1.8)}
              className={cn(
                "flex-shrink-0 text-text-muted transition-transform duration-[var(--t-kaart)]",
                expanded && "rotate-180",
              )}
            />
          </span>
        </div>
        <BarTrack status={status} BUDGET={BUDGET} animate={animate} />
      </button>
      {/* THE SAME PANEL AS A LEAF (the help promises it of every row): Remaining, what came back,
        what was carried in, the percentage. The drawer beneath says where the money went; this
        says where the envelope stands. */}
      {hovered && <BudgetTooltip figures={figures} />}
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export const BudgetOverview = memo(function BudgetOverview({
  onDrilldownCategory,
}: BudgetOverviewProps) {
  const t = useT();
  const catName = useCategoryName();
  const { ref: sectionRef, inView } = useInViewOnce<HTMLElement>();
  // TODAY'S MONTH, not the period's — see the header — on the installation's calendar. Read on
  // every render so the card turns with the calendar rather than with a remount.
  const monthKey = monthKeyOf(installationToday());
  const {
    data: board,
    isLoading,
    isFetching,
    isError,
    refetch,
    dataUpdatedAt,
  } = useBudgetEnvelopes(monthKey);
  // A row opens the list in THIS card's month (#2825, DRL-4): the month read above, so a tab left
  // open over a month end opens the month the card shows, not the page's month of mount.
  const openCategory = useMemo(
    () =>
      onDrilldownCategory
        ? (categoryId: string) => onDrilldownCategory(categoryId, monthKey)
        : undefined,
    [onDrilldownCategory, monthKey],
  );
  /* `isFetching`, NOT `isLoading`: the refresh state ("bij een VERVERS blijven de oude cijfers op
     60% opacity") is only reachable through the flag that stays true while figures exist. */
  const items = useMemo(() => board?.items ?? [], [board]);
  const { skeleton, dimmed } = useSkeletonGate(isFetching, items.length > 0);
  const { errored, showStale } = useStaleFallback(isError, items.length > 0);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // THE BOARD JUMPS HERE (#909): its reference line links to `/?plan=budgets`, and this card owns
  // the dialog that line names. The hook opens it once and takes the parameter out of the URL.
  useOpenPlanFromUrl(() => setSettingsOpen(true));

  // No early return on error: the head — icon, title, the ⋯ — is identical in every state, so the
  // layout does not jump when data arrives. With `board` undefined the derivations below all fall
  // back to empty, which is what the error branch renders over anyway.
  const { groups, standalone } = buildGroups(items, monthKey);
  // Which sub-drawer is open, if any — the card hosts several and the state is one. A GROUP's key
  // carries "group" so a parent that kept a row of its own after its budget moved down to a child
  // (the board shows both) never shares a key with the group standing under its name.
  const openDrawerId = useOpenDrawerId();
  const openGroup = groups.find((g) => openDrawerId === `budget-group-${g.parentId}`) ?? null;
  const openBranch: BranchRow | null = (() => {
    const item = standalone.find((s) => openDrawerId === `budget-${s.category_id}`);
    return item ? { kind: "branch", item } : null;
  })();
  const openDrawer = openGroup ?? openBranch;

  // THE CEILINGS, SUMMED OVER THE ROWS, AS THE BOARD STATES THEM: carried in plus assigned, sign
  // included — the same terms the board's Available is built from, so "of € X budgeted" and "left"
  // reconcile (#1020). The board's Spent total and Available total are handed over, never
  // re-summed: one figure, one trace.
  const totalBudget = sumOrNull(items, ceilingOf);
  const totalSpent = board?.total_spent ?? null;
  const remaining = board?.total_available ?? null;
  // A MAGNITUDE by construction, not an amount with its sign stripped: "how far over" is a
  // positive quantity and the word beside it carries the polarity. Withheld with Available (#1954).
  const overBy = isFigure(remaining) ? Math.max(0, -remaining) : null;
  /* What stayed INSIDE the ceilings — per row, so one category running 380% over cannot be
     netted off against three that stayed under. Σ min(spent, ceiling), both floored at zero so a
     refund-heavy row (net below zero) counts as nothing inside rather than as a negative, and a
     ceiling taken below zero holds nothing inside it. A withheld spend withholds it (#1954). */
  const withinCeilings = sumOrNull(items, (item) =>
    isFigure(item.spent_amount)
      ? Math.min(Math.max(0, item.spent_amount), barCeiling(ceilingOf(item)))
      : null,
  );
  // WHICH category, and by how much — her signal sentence, off the board's own red: the most
  // negative available. Two equally short are separated by id, never by arrival order (#514).
  const worstOver = items
    .filter((item) => isOverEnvelope(item.available_amount))
    .sort(
      byAmountThenId(
        (item) => -item.available_amount!,
        (item) => item.category_id,
      ),
    )[0];
  const budgetedCount = items.length;

  /* A TILE THAT CANNOT EXPLAIN ITSELF DOES NOT LIGHT: computed once, on the row that HAS the
     reason, and dropped in the error state where the reading line is not on the card. */
  const signalValue = worstOver
    ? {
        kind: "over" as const,
        reason: t("budget.signalReason", {
          name: catName(worstOver.category_id, worstOver.category_name),
          amount: formatEur(-worstOver.available_amount!, "sum"),
        }),
      }
    : undefined;
  const signal = errored ? undefined : signalValue;
  // The bar and the answer line need a ceiling total with a width: a withheld or zero total has
  // nothing to draw against and the block lapses, as it always did for "nothing budgeted".
  const totalBudgetBar = isFigure(totalBudget) && totalBudget > 0 ? totalBudget : null;

  return (
    <>
      <section
        ref={sectionRef}
        // Her card stacks its three zones on one gap — --cg, 17px.
        className={cn("card flex flex-col gap-[17px]", drawerOpenCardClass(!!openDrawer))}
      >
        {/* R16: one signal, and only where a line was crossed. Its sentence names WHICH category
          and by how much. */}
        <CardHeader
          icon={BarChart3}
          title={t("budget.title")}
          subtitle={
            budgetedCount > 0 ? t("budget.subtitleCount", { count: budgetedCount }) : undefined
          }
          signal={signal}
          /* Her closed table: Begrotingen -> "Budgetten vaststellen…", as the menu's own entry. */
          menuAction={() => setSettingsOpen(true)}
        />

        {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
        {errored ? (
          <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
        ) : skeleton ? (
          <CardSkeleton />
        ) : (
          // A REFRESH keeps the figures that are already there at 60% instead of replacing them
          // with a skeleton.
          <div
            className={cn("flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}
          >
            {items.length === 0 ? (
              // EMPTY: the answer block lapses entirely rather than printing a 30px € 0,00 —
              // zero is a measurement, empty is an absence. Not while the first load is still
              // under the skeleton threshold, though.
              isLoading ? null : (
                <CardEmpty
                  action={
                    <button
                      type="button"
                      onClick={() => setSettingsOpen(true)}
                      className="inline-flex items-center rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
                    >
                      {t("budget.setBudgets")}
                    </button>
                  }
                >
                  {t("budget.emptyLine")}
                </CardEmpty>
              )
            ) : (
              <>
                {totalBudgetBar !== null && (
                  <CardAnswer
                    value={
                      /* The board's own figure and the board's own trace: `budget_spent.v1`, one
                         step per envelope. Withheld with the total when a currency has no rate —
                         formatEur prints the not-measured mark for null. */
                      <ExplainableAmount
                        trace={board?.total_spent_trace}
                        figure="budget_spent.v1"
                        formatted={formatEur(totalSpent, "sum")}
                        label={t("figures.explain", { name: t("budget.title") })}
                        panelId="budget-spent-figure"
                        className="num tabular"
                      />
                    }
                    /* NO tone: "over budget" is a card STATE and a state's one signal is the tile
                       (R16). THE SIGNAL'S REASON LEADS, and `CardAnswer` puts it there. */
                    signal={signal}
                    note={joinReading([
                      <span key="of" data-testid="budget-total-budget" data-value={totalBudgetBar}>
                        {t("budget.answerOf", { budget: formatEur(totalBudgetBar, "row") })}
                      </span>,
                      // Being OVER is the one thing in this line worth marking, and her card
                      // marks it: the segment takes the expense ink while the rest stays muted.
                      isOverEnvelope(remaining) ? (
                        <span key="over" className="text-expense">
                          {t("budget.answerOver", { amount: formatEur(overBy, "row") })}
                        </span>
                      ) : (
                        t("budget.answerLeft", { amount: formatEur(remaining, "row") })
                      ),
                      // HER COUNTERPART (#909): the board says "from the monthly plan"; this
                      // line says "this month · Envelopes" and jumps to the board — the same
                      // month, because this card only ever shows today's.
                      <BudgetEnvelopesCounterpart key="envelopes" />,
                    ])}
                  />
                )}

                {/* HER TOTAL BAR — the card's one shape. Gold up to the ceiling and red past it,
                  drawn from the same figures the line above states; a withheld one has no width.
                  R17's shape class "3px · baan". */}
                {totalBudgetBar !== null && (
                  <div className="flex flex-col gap-[7px]">
                    <span
                      data-vorm="baan onder"
                      className={cn(
                        "flex overflow-hidden transition-[height,width] duration-[var(--t-vinger)]",
                        baan().className,
                      )}
                      style={baan().style}
                    >
                      {withinCeilings !== null && (
                        <i
                          style={{
                            width: `${Math.min(100, (withinCeilings / totalBudgetBar) * 100)}%`,
                            background: "rgb(var(--bud-near))",
                          }}
                        />
                      )}
                      {overBy !== null && overBy > 0 && (
                        <i
                          style={{
                            width: `${Math.min(100, (overBy / totalBudgetBar) * 100)}%`,
                            background: "rgb(var(--bud-over))",
                          }}
                        />
                      )}
                    </span>
                    <CardDetail className="flex items-baseline justify-between gap-3 text-[10.5px] text-text-muted">
                      <span>
                        {t("budget.barWithin")}{" "}
                        <b className="tabular font-semibold text-text-secondary">
                          {formatEur(withinCeilings, "sum")}
                        </b>
                      </span>
                      {overBy !== null && overBy > 0 && (
                        <span>
                          <b className="tabular font-semibold text-expense">
                            {formatEur(overBy, "sum")}
                          </b>{" "}
                          {t("budget.barOver")}
                        </span>
                      )}
                    </CardDetail>
                  </div>
                )}

                {/* Category list — R17: DETAIL. Her rows sit her card gap apart, 17px. */}
                <CardDetail className="flex flex-col gap-[17px]">
                  {/* ONE list, sorted on ceiling — groups and branches included, wherever their
                    ceiling puts them; a withheld one is unknown, not 0, so last (#2117). A budgeted
                    category with subcategories that spent is a row that opens (its drawer says
                    where within the branch); one whose subcategories spent nothing is plain. */}
                  {[
                    ...standalone.map((item) => ({
                      key: item.category_id,
                      ceiling: ceilingOf(item),
                      node:
                        item.branch_lines.length > 0 ? (
                          <DrawerRow
                            key={item.category_id}
                            label={catName(item.category_id, item.category_name)}
                            drawerKey={`budget-${item.category_id}`}
                            count={item.branch_lines.length}
                            figures={figuresOf(item)}
                            icon={item.category_icon}
                            animate={inView}
                          />
                        ) : (
                          <BudgetRow
                            key={item.category_id}
                            item={item}
                            onDrilldown={openCategory}
                            animate={inView}
                          />
                        ),
                    })),
                    ...groups.map((group) => ({
                      key: `group-${group.parentId}`,
                      ceiling: group.figures.ceiling,
                      node: (
                        <DrawerRow
                          key={`group-${group.parentId}`}
                          label={catName(group.parentId, group.parentName)}
                          drawerKey={`budget-group-${group.parentId}`}
                          count={group.children.length}
                          figures={group.figures}
                          icon={null}
                          animate={inView}
                        />
                      ),
                    })),
                  ]
                    .sort((a, b) =>
                      a.ceiling === null || b.ceiling === null
                        ? Number(a.ceiling === null) - Number(b.ceiling === null)
                        : b.ceiling - a.ceiling,
                    )
                    .map((r) => r.node)}
                </CardDetail>
              </>
            )}
          </div>
        )}
        {/* PATTERN C — one sub-drawer at a time, hanging off the card's bottom edge. */}
        <CardDrawer
          id={
            openGroup
              ? `budget-drawer-budget-group-${openGroup.parentId}`
              : openBranch
                ? `budget-drawer-budget-${openBranch.item.category_id}`
                : undefined
          }
          open={!!openDrawer}
          label={
            openGroup
              ? catName(openGroup.parentId, openGroup.parentName)
              : openBranch
                ? catName(openBranch.item.category_id, openBranch.item.category_name)
                : t("budget.title")
          }
        >
          {openGroup && (
            <>
              <span className="label-group">
                {t("budget.drawerWithin", {
                  name: catName(openGroup.parentId, openGroup.parentName),
                })}
              </span>
              <div className="flex flex-col gap-[9px]">
                {openGroup.children.map((child) => (
                  // Every child here is an envelope with its own ceiling — her rule, "otherwise an
                  // overrun of 380% reads as 100%" — so it measures against its own.
                  <BudgetRow
                    key={child.category_id}
                    item={child}
                    onDrilldown={openCategory}
                    indent
                    animate
                  />
                ))}
              </div>
            </>
          )}
          {openBranch && <BudgetBranchDrawer item={openBranch.item} />}
        </CardDrawer>
      </section>
      <BudgetSettings open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
});
