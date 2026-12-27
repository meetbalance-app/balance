"use client";

import { Children, isValidElement, useState, type ReactNode } from "react";

import type { CategoryRead, ReportTemplateWidget } from "@/lib/types";
import { useT } from "@/lib/i18n/context";
import { spanLabel } from "./block-span";
import { ChipRow, SwitchRow } from "./inspector-controls";
import { BlockSolutionBox } from "./block-solution-box";
import { SparklineInspector } from "./sparkline-inspector";
import { YearsTableInspector } from "./years-table-inspector";
import type { BlockEmptyReason } from "./report-block-notice";
import { cn } from "@/lib/utils";
import { CategorySwatch } from "@/components/charts/category-texture";
import { metricColor, metricTexture } from "./series-identity";
import { localizePresetText, presetTextKey } from "./template-presets";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

/**
 * HER SEVEN VARIANTS (§20), and what each one calls the fields it shares with the others.
 *
 * "Het frame is constant: titel bovenaan, periode als laatste veld, verwijderen onderaan.
 * Daartussen zit het type." Until now there was one panel for eleven types: a table was offered a
 * value axis and a KPI a row limit, and neither of them draws one.
 *
 * A NAME PER GROUP RATHER THAN ONE FOR ALL. The same two pill rows are `Reeksen` and `Groeperen
 * per` on a bar chart, `Segmentatie` on a donut and `Het cijfer` on a KPI — her words, and they
 * are not decoration: "Statistieken" beside a donut asks the reader to translate before they can
 * answer.
 *
 * ALL SEVEN VARIANTS ARE HERE SINCE 1 SEPTEMBER. This comment used to list what was still owed —
 * a table's Sorteren op, the whole Stroom set, the statement's Vergelijkkolom — with the reason
 * that the renderer read no such setting. Two of those turned out to be measurable rather than
 * arguable: the flow's caps were constants IN the renderer, so all three of its settings change
 * the drawing and nothing else; and Sorteren op belongs to the planner, one statement above the
 * row limit, because sorting after the cut reorders somebody else's slice.
 *
 * The rule that decides what may be in this panel has not moved: `Alles hier verandert het
 * papier`. A control that changes nothing is the one thing it may not contain, which is why
 * `report-field-sets.test.tsx` asserts the printed document differs with each field off and on
 * rather than asserting that the field exists.
 */
type PanelField =
  | "datasource"
  | "series"
  | "groupBy"
  | "rows"
  | "compareTo"
  | "kpiStyle"
  /* HER SECTION 20, the fields the drawer can honour. Each one changes the paper, which is her own
     rule for this panel — "Alles in de inspecteur verandert het papier". */
  | "totalRow"
  | "segments"
  | "axisZero"
  | "barValues"
  | "otherBucket"
  | "legendValue"
  | "caption"
  /* HER LAST THREE SETS (§20 variants 1, 5 and 6). Two of them were owed rather than drawn
     because the renderer read no such setting; the third — `Sorteren op` — was owed because
     sorting in the renderer would have re-ordered a slice the PLANNER had already cut, which
     is a different list from the one the reader asked for. It goes to the planner instead. */
  | "columns"
  | "sortBy"
  | "flowDetail"
  | "flowMerge"
  | "flowValues"
  | "statementRows"
  | "compareColumn"
  | "percentOfIncome";

const GROUPS: Record<string, { fields: PanelField[]; series?: string; groupBy?: string }> = {
  /**
   * HER VARIANT 1, WITH ONE LIST INSTEAD OF TWO.
   *
   * A table carried `Kolommen` (its dimensions) and `Reeksen` (its metrics) as separate lists, and
   * on paper both are columns: `Categorie | Bedrag | Aantal` is one header row and the reader
   * cannot see which half of the inspector any of it came from. Two controls for one question is
   * the owner's second rule broken in the one panel that is supposed to answer it.
   *
   * A READ LAYER, NOT A MIGRATION (his ruling, 2 September: "goedkoper en omkeerbaar"). What is
   * STORED is unchanged — `datasource.dimensions` and `datasource.metrics`, exactly as every saved
   * report and every preset already holds them, and exactly what the planner reads. What is SHOWN
   * is one list; a tick is routed back into whichever of the two arrays the field belongs to. Undo
   * it by putting `groupBy` and `series` back in this line, and nothing on disk has to move.
   */
  table: {
    fields: ["datasource", "columns", "sortBy", "rows", "totalRow"],
    groupBy: "fieldColumns",
  },
  /* HER VARIANT 6. `Regels` replaces the row box (a statement has main lines and detail lines,
     not a count), `Vergelijkkolom` is a switch that turns the period picker's comparison off for
     this one block, and `% van inkomsten` is hers and off by default. No segmentation field:
     "de indeling van een resultaatstaat ligt vast, anders is het geen resultaatstaat meer". */
  statement: {
    fields: ["datasource", "statementRows", "compareColumn", "percentOfIncome"],
  },
  bar: {
    fields: ["datasource", "series", "groupBy", "axisZero", "barValues"],
    series: "fieldSeries",
    groupBy: "fieldGroupBy",
  },
  line: {
    fields: ["datasource", "series", "groupBy", "axisZero", "barValues"],
    series: "fieldSeries",
    groupBy: "fieldGroupBy",
  },
  area: {
    fields: ["datasource", "series", "groupBy", "axisZero", "barValues"],
    series: "fieldSeries",
    groupBy: "fieldGroupBy",
  },
  stacked_bar: {
    fields: ["datasource", "series", "groupBy", "axisZero", "barValues"],
    series: "fieldSeries",
    groupBy: "fieldGroupBy",
  },
  pie: {
    fields: ["datasource", "groupBy", "series", "segments", "otherBucket", "legendValue"],
    groupBy: "fieldSegmentation",
  },
  radar: {
    fields: ["datasource", "groupBy", "series", "segments", "otherBucket", "legendValue"],
    groupBy: "fieldSegmentation",
  },
  scatter: {
    fields: ["datasource", "groupBy", "series", "segments", "otherBucket", "legendValue"],
    groupBy: "fieldSegmentation",
  },
  /* HER VARIANT 5, the flow. All three settings land on the paper shape, which is where the caps
     that used to be constants lived: how many branches a side draws, when a small branch is folded
     into the rest, and whether the amounts stand beside them. */
  sankey: {
    /* NO `Segmentatie` AND NO `Reeksen`: the planner always sends source/target/amount for a flow,
       so both lists offered a choice that changed nothing on the paper (L3-22, her §20: "Detail ·
       Kleinste takken samenvoegen · Bedragen bij de takken — en niets anders"). */
    fields: ["datasource", "flowDetail", "flowMerge", "flowValues"],
  },
  kpi: { fields: ["datasource", "series", "compareTo", "caption"], series: "fieldTheFigure" },
  custom_kpi: {
    fields: ["datasource", "series", "kpiStyle", "compareTo"],
    series: "fieldTheFigure",
  },
};

/**
 * HOW MANY NAMES A SHAPE CAN CARRY, which is her §20 read as arithmetic.
 *
 * A donut has one ring, so it groups by one thing and draws one value. A radar and a scatter and a
 * flow each name one thing per point, ring or branch, and may draw several values. Everything not
 * named here carries as many as the reader ticks — a table's columns, a line's series.
 *
 * MEASURED, AND IT IS WHY THIS EXISTS. Change a donut's source to `Cashflow` and the block took
 * every dimension the new source offers — month AND category — and its first two metrics. The
 * sheet then printed a ring of four slices whose legend read `2026-08` four times, over
 * `Aandeel van € 1.105,06` while the four visible slices came to € 6.294,91. Her own sentence for
 * this case: "wisselt de bron waardoor een segmentatie ongeldig wordt, dan valt hij terug op de
 * eerste geldige (…) — stil terugvallen is hoe een rapport iets anders gaat zeggen dan je denkt."
 * The FIRST valid one is singular, and this is the number that makes it so.
 */
const SHAPE_CARRIES: Partial<Record<string, { dimensions?: number; metrics?: number }>> = {
  pie: { dimensions: 1, metrics: 1 },
  radar: { dimensions: 1 },
  scatter: { dimensions: 1 },
  sankey: { dimensions: 1 },
};

/**
 * PICK SEVERAL FROM A LIST — one shape, and both questions that ask it use it.
 *
 * Her §20 asks two of these on a chart: `Reeksen` (with a colour-and-texture swatch per row) and
 * `Groeperen per`. Ours drew the first as a check list and the second as a row of pills, so one
 * 272px column offered two different ways to answer the same kind of question — and a reader had to
 * learn both before they could tell which of them was multiple choice.
 *
 * Her check row, measured off her own inspector: `[14px vinkje] [10px monster] naam` at 12,5px with
 * an 8px gap, the chosen rows in the reading ink and the rest muted.
 */
/**
 * A FIELD, NAMED — and a band that renders its fields in the order the type declares them.
 *
 * `GROUPS[type].fields` has always been an ordered list and was only ever read as a membership
 * test (`shows`), so the panel drew its own fixed order and the two disagreed. Measured on
 * 2 September: a bar, a line, an area and a stacked bar declare `series` before `groupBy` and drew
 * `Segmentatie` above `Reeksen`; a KPI declares `compareTo` before `caption` and drew them the
 * other way round. Five of the twelve types.
 *
 * WHY IT SORTS INSTEAD OF THE MARKUP MOVING. The panel has two bands with different rhythm — the
 * QUESTION at 16px apart, the DRAWING settings at 8 — and that grouping is her §20's, not an
 * accident. Sorting inside each band keeps it; hoisting every field into one list would have
 * flattened the two into one and lost the distinction to make a list ordered.
 *
 * A field the order does not name keeps its place at the end, in the order it was written. The
 * sort is stable, so a band whose declaration is already in order is not touched at all.
 */
function Field({ name, children }: { name: string; children: ReactNode }) {
  return <div data-panel-field={name}>{children}</div>;
}

function OrderedFields({
  order,
  className,
  children,
}: {
  order: readonly string[];
  className?: string;
  children: ReactNode;
}) {
  const kids = Children.toArray(children).filter(Boolean);
  const rank = (node: ReactNode) => {
    if (!isValidElement(node)) return Number.MAX_SAFE_INTEGER;
    const props = node.props as { name?: string };
    const at = props.name ? order.indexOf(props.name) : -1;
    return at === -1 ? Number.MAX_SAFE_INTEGER : at;
  };
  return (
    <div className={className}>
      {kids
        .map((node, index) => ({ node, index, at: rank(node) }))
        .sort((a, b) => a.at - b.at || a.index - b.index)
        .map(({ node }) => node)}
    </div>
  );
}

function CheckList({
  label,
  options,
  selected,
  onToggle,
  markOf,
  fixed,
}: {
  label: string;
  options: Array<{ value: string; label: string }>;
  selected: readonly string[];
  onToggle: (value: string) => void;
  /** A swatch for rows that stand for something drawn. Omitted where nothing is drawn. */
  markOf?: (value: string, chosen: boolean) => React.ReactNode;
  /**
   * Rows that are always on and cannot be taken off — her row 31: *"Bedrag staat vast, rechts"*.
   * Drawn ticked and dimmed with the caption she wrote beside it; the paper does the right-aligning
   * (`report-column-kinds`), so only the fact that it cannot leave is the panel's to say.
   */
  fixed?: Record<string, string>;
}) {
  return (
    <div className="space-y-1.5">
      <span className="panel-field-label">{label}</span>
      <div className="flex flex-col gap-2">
        {options.map((option) => {
          const pinned = fixed?.[option.value];
          const chosen = pinned !== undefined || selected.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              /* THE CONTROLS THAT CHANGE THE QUESTION, named so a test can point at them. Every
                 other pressed-state control in this panel changes the DRAWING, and a locator that
                 says "any button with aria-pressed" has caught the wrong one four times. */
              data-question-pill=""
              data-fixed-column={pinned !== undefined ? "" : undefined}
              aria-pressed={chosen}
              aria-disabled={pinned !== undefined || undefined}
              onClick={() => {
                if (pinned === undefined) onToggle(option.value);
              }}
              className={cn(
                "flex items-center gap-2 text-left text-[12.5px] leading-[16px] transition-colors",
                chosen ? "text-text-primary" : "text-text-muted hover:text-text-secondary",
                pinned !== undefined && "cursor-default",
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "grid h-[14px] w-[14px] flex-none place-items-center rounded-[3px] text-[9px] leading-none",
                  chosen
                    ? "bg-text-primary text-bg-surface"
                    : "border border-border-strong text-transparent",
                  pinned !== undefined && "opacity-[var(--disabled-opacity)]",
                )}
              >
                {"\u2713"}
              </span>
              {markOf?.(option.value, chosen)}
              <span className="min-w-0">{option.label}</span>
              {pinned !== undefined && (
                <span className="ml-auto flex-none text-[10.5px] text-text-muted">{pinned}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** The group for a type, and a full one for a type this table has not met yet. */
/**
 * WHAT THIS TYPE'S PANEL ASKS, IN ORDER. Test-only surface over `GROUPS`, so the order assertion
 * reads the same list the panel renders from rather than a copy that could drift from it — which
 * is the exact species of defect that assertion exists to catch.
 * @internal Test seam (#1560): the order test reads `GROUPS` through it.
 */
export function panelFieldsFor(type: string): readonly PanelField[] {
  return groupFor(type).fields;
}

function groupFor(type: string) {
  return (
    GROUPS[type] ?? {
      fields: ["datasource", "series", "groupBy", "rows", "compareTo"] as PanelField[],
    }
  );
}

/** "All", as a number the row limit can carry — the panel's own ceiling. */
const ROWS_ALL = 5000;

const DATASOURCE_OPTIONS = [
  {
    value: "cashflow_by_category",
    label: "Cashflow",
    hint: "Income, expenses and net flow by category.",
    dimensions: ["month", "week", "category"],
    metrics: ["amount", "income", "expense", "net"],
  },
  {
    value: "cashflow_by_account",
    label: "Cash flow by account",
    hint: "Income and spending grouped by account.",
    /* No `account_id` here: the id rides beside the name on every row the planner groups by account
       (#1135), and the paper skips the column — a tickable id was a column nobody could print. */
    dimensions: ["month", "week", "account"],
    metrics: ["income", "expense", "net", "amount", "transaction_count"],
  },
  {
    value: "net_worth_history",
    label: "Net worth history",
    hint: "Historical net worth trend over time.",
    dimensions: ["month", "week", "date"],
    /* `assets` and `liabilities` were withdrawn from the planner (#643) — one was a byte-identical
       copy of net_worth, the other a literal zero — and this list kept offering them. A reader
       could pick a metric the backend now drops, and the block would come back with nothing while
       the panel still showed it as chosen. A metric that is not computed is not offered. */
    metrics: ["net_worth", "snapshot_count"],
  },
  {
    value: "top_merchants_by_volume",
    label: "Top merchants",
    hint: "Ranking of counterparties by spending volume.",
    dimensions: ["merchant"],
    metrics: ["amount", "transaction_count"],
  },
  {
    value: "top_categories_by_spend",
    label: "Top categories by spend",
    hint: "Ranking of categories by spending amount.",
    dimensions: ["category", "month"],
    metrics: ["expense", "transaction_count", "income", "amount"],
  },
  {
    value: "budget_vs_actual_envelope",
    label: "Budget vs actual",
    hint: "Compares budgets against realized spending.",
    dimensions: ["month", "category"],
    metrics: ["budget", "actual", "variance"],
  },
  {
    value: "income_vs_expense_trend",
    label: "Income vs expense trend",
    hint: "Tracks income, expense and net trend by period.",
    // `week` is a grain the planner has known on this source all along; her group-by field lists
    // it among its four in her drawing, and the panel never offered it (L3-18).
    dimensions: ["month", "week", "date", "category"],
    metrics: ["income", "expense", "net", "amount", "volume", "transaction_count"],
  },
  {
    value: "transaction_volume_trend",
    label: "Transaction volume trend",
    hint: "Shows volume and transaction counts over time.",
    dimensions: ["month", "date"],
    metrics: ["transaction_count", "volume", "income", "expense", "net"],
  },
  {
    value: "age_of_money",
    label: "Age of money",
    hint: "How old the money leaving the household is, month by month.",
    /* ONE DIMENSION AND ONE METRIC, and both lists are short on purpose. There is no useful split
       of this figure: an age per category would be a queue per category, and money is fungible —
       the euro that paid the rent is not the rent's euro. A dimension whose answer is a different
       statistic is the one thing this panel may not offer. */
    dimensions: ["month"],
    metrics: ["age_days"],
  },
  {
    value: "investment_value_history",
    label: "Investment value history",
    hint: "Tracks investment snapshot values over time.",
    dimensions: ["month", "date", "investment", "investment_kind"],
    metrics: ["value_eur", "position_count"],
  },
  {
    value: "money_flow",
    label: "Money flow",
    hint: "Income sources flowing through to expense categories (Sankey).",
    dimensions: ["source", "target"],
    metrics: ["amount"],
  },
  {
    value: "profit_loss",
    label: "Income statement (P&L)",
    hint: "Income, expenses and net result with period comparison.",
    dimensions: ["line"],
    metrics: ["amount", "previous", "delta_pct"],
  },
  {
    value: "cashflow_statement",
    label: "Cash flow statement",
    hint: "Operating, investing and financing cash flows with net change.",
    dimensions: ["line"],
    metrics: ["amount", "previous", "delta_pct"],
  },
  {
    value: "balance_statement",
    label: "Net worth statement",
    hint: "Assets and liabilities with net worth on the period's last day, or as of now while the period runs.",
    dimensions: ["line"],
    metrics: ["amount"],
  },
  /* HER TEMPLATES 8 AND 12. Both read the recurring detector, which now answers inside the
     report's scope — that scope was the whole reason these two were not offered. `item` is the
     charge, `cadence` is her "soort" on the subscriptions donut, and `month` draws what was
     actually paid rather than the monthly equivalent, which is a rate and would be flat. */
  {
    value: "fixed_costs",
    label: "Fixed costs",
    hint: "Recurring charges the household is committed to, detected from the ledger.",
    dimensions: ["item", "category", "cadence", "month"],
    metrics: ["monthly_equivalent", "annual_cost", "amount", "occurrences"],
  },
  {
    value: "subscriptions",
    label: "Subscriptions",
    hint: "Recurring subscriptions, with what each costs per month and per year.",
    dimensions: ["item", "category", "cadence", "month"],
    metrics: ["monthly_equivalent", "annual_cost", "amount", "occurrences"],
  },
  {
    value: "formula",
    label: "Custom formula",
    hint: "A derived metric from your own formula (use a KPI widget to show it).",
    dimensions: ["line"],
    metrics: ["value"],
  },
] as const;

/* The English a field is named by when no locale holds its key — English, like the map it stands
   in for (#1782: four of its words were Dutch). Exported for its test. */
const LABELS: Record<string, string> = {
  month: "Month",
  date: "Date",
  category: "Category",
  category_id: "Category ID",
  account: "Account",
  account_id: "Account ID",
  merchant: "Merchant",
  investment: "Investment",
  investment_kind: "Investment kind",
  amount: "Amount",
  volume: "Volume",
  income: "Income",
  expense: "Expense",
  net: "Net",
  net_worth: "Net worth",
  assets: "Assets",
  liabilities: "Liabilities",
  snapshot_count: "Snapshots",
  age_days: "Age of money (days)",
  transaction_count: "Transaction count",
  budget: "Budget",
  actual: "Actual",
  variance: "Variance",
  utilization_pct: "Utilization",
  value_eur: "Value (base currency)",
  position_count: "Positions",
  source: "Source",
  target: "Target",
  line: "Line",
  item: "Charge",
  cadence: "Rhythm",
  monthly_equivalent: "Per month",
  annual_cost: "Per year",
  occurrences: "Payments",
  previous: "Previous",
  delta: "Change",
  delta_pct: "Change %",
};

const DATASOURCES_WITH_INTERNAL_FILTER = new Set<string>([
  "cashflow_by_category",
  "cashflow_by_account",
  "top_merchants_by_volume",
  "top_categories_by_spend",
  "budget_vs_actual_envelope",
  "income_vs_expense_trend",
  "transaction_volume_trend",
  "money_flow",
  "profit_loss",
  "cashflow_statement",
]);

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const value = t(key, vars);
  return value === key ? fallback : value;
}

function datasourceLabel(
  t: (key: string, vars?: Record<string, string | number>) => string,
  option: (typeof DATASOURCE_OPTIONS)[number],
): string {
  return tr(t, `reports.builderUi.datasource.${option.value}.label`, option.label);
}

function fieldLabel(
  t: (key: string, vars?: Record<string, string | number>) => string,
  value: string,
): string {
  return tr(t, `reports.builderUi.fieldLabel.${value}`, LABELS[value] ?? value);
}

function toInt(value: unknown, fallback: number): number {
  const parsed = Number.parseInt(String(value ?? ""), 10);
  if (!Number.isFinite(parsed)) return fallback;
  return parsed;
}

function toggleItem(items: string[], candidate: string): string[] {
  if (items.includes(candidate)) {
    const next = items.filter((item) => item !== candidate);
    return next.length > 0 ? next : items;
  }
  return [...items, candidate];
}

/* AND IT ASKS FOUR QUESTIONS, NOT EIGHT — her §20, read at last: "Het frame is constant: titel
   bovenaan, periode als laatste veld, verwijderen onderaan. Daartussen zit het type." Her per-type
   table lists what may stand in between, type by type, and CHART TYPE IS IN NONE OF THE SEVEN
   ROWS. Ours opened with eleven of them over four rows, directly under the title field — the
   loudest thing in a column 284px wide, answering a question she does not ask.

   WHAT GOES WITH IT, stated rather than discovered later: a block's picture can no longer be
   changed after it is added. That is her shape — the library adds a block BY type, and
   `ANTWOORD-blokgrootte.md` has the type decide its own footprint — but it is a capability this
   panel had and no longer has.

   ONE PARAGRAPH OF PROSE, NOT THREE. Hers explains the choice the reader just made and sits under
   it; ours had a description under the source, a three-line instruction ABOVE the metric pills — a
   wall of text where a control row belongs — and her own sentence under the period. The middle one
   said the first selected metric is the primary one, which the pill already says on itself. */
/* THE PANEL HAS ONE PILL AND ONE FIELD, and it had five shapes between them.
   Measured on :3010 on 1 September with a block selected, against her `inspecteur per bloktype`
   drawing: hers draws THIRTY-EIGHT pills and every one of them is `padding: 5px 10px` on 11.5px,
   landing on 26px; her fields are `8px 10px` on 12.5px, landing on 33. Ours drew pills at 4/12
   (27px, fifteen of them) beside pills at 4/10 (24px, two of them) — the same control, two heights,
   in one column 284px wide — and its three text boxes ran 7/10 on 13px (36px) while two more, on
   the custom KPI, were pills with a `text-xs` label inside them. Six control heights in one panel
   is what "niet strak" is made of. */
export function WidgetPropertiesPanel({
  widget,
  onChange,
  flat,
  onClose,
  onDelete,
  emptyReason,
  connectAccountHref,
  connectAccountAction,
  onOpenFilter,
  ownWindow,
  appliedLimit,
  span,
  categories,
}: {
  widget: ReportTemplateWidget | null;
  onChange: (next: ReportTemplateWidget) => void;
  /** Drawn inside the one panel, so it brings no card of its own (her form answer, §4). */
  flat?: boolean;
  /** Why this block drew nothing, when it drew nothing (§5, §23). The PAPER carries the fact and
   *  no instruction, because the reader of a print cannot connect an account; the panel carries
   *  the way forward, because the reader who can act is sitting in front of it. That division is
   *  hers, in as many words, and it is why this prop exists at all. */
  emptyReason?: BlockEmptyReason | null;
  /** Where her connect-account button goes. A HREF rather than a callback: a destination in the app
   *  is a link, and the one thing a router hook bought here was a `useRouter` in a component five
   *  test files mount without one. */
  connectAccountHref?: string;
  /** The button's words where the way in is not a bank link (#1832); her words otherwise. */
  connectAccountAction?: string;
  /** Her button for a block the report filter emptied (§23). */
  onOpenFilter?: () => void;
  /** The window this block was resolved over, when it is not the report's (§20's last field,
   *  and her `ANTWOORD-blok-eigen-periode.md`: two states, with the period written out under the
   *  chosen one). Null while the block follows the report, which is every flow. */
  ownWindow?: { fromDate: string; toDate: string } | null;
  /** The row limit the block was drawn with, off its stamp (#1269 rule 47). The chips light what
   *  applied, not what was asked: a flow asked for all draws 24 a side, and a block with no limit
   *  of its own draws its datasource's default — neither of which a written value can say. */
  appliedLimit?: number | null;
  /** Her header carries a "sluiten" on the right; without a way to dismiss it the panel is a
   *  surface you can only leave by selecting something else. */
  onClose?: () => void;
  /** The note's footprint (§22: "volle rij of half") — the one block whose width is a choice. */
  span?: { w: number; onPick: (w: 6 | 12) => void };
  /** Her column ends with "Widget verwijderen" — the block's own destructive action, in the place
   *  she put it. Ours had it only as an icon on the canvas card. */
  onDelete?: () => void;
  /** For the sparkline's fifth series (§30, "Één categorie"): names to choose from. */
  categories?: CategoryRead[];
}) {
  const t = useT();

  /* WHAT THE SOURCE SWITCH TOOK WITH IT (section 20). Her rule: a source change that makes a
     grouping invalid falls back to the first valid one AND the inspector says so in one line,
     because a silent fallback is how a report starts saying something other than you think. Ours
     fell back silently and wholesale — picking another source replaced every dimension and metric,
     and the panel said nothing. The note is keyed on the block's own id, so selecting another
     block does not inherit a sentence about a switch made somewhere else.

     AT THE TOP OF THE BODY, above every early return: a hook behind a branch is called in a
     different order on the render where that branch is taken. */
  const [reset, setReset] = useState<{ id: string; from: string; to: string } | null>(null);
  /* `widget?.id` — this now sits above the null check, which is the price of a hook that may
     not be called conditionally. An absent widget has no note either way. */
  const resetNote = reset && reset.id === widget?.id ? reset : null;

  if (!widget) {
    return (
      <section className={flat ? "" : "card"}>
        <h2 className="text-sm font-semibold text-text-primary">
          {t("reports.builderUi.widgetSettingsTitle")}
        </h2>
        <p className="mt-2 text-caption text-text-muted">
          {t("reports.builderUi.widgetSettingsEmpty")}
        </p>
      </section>
    );
  }

  const titleValue = String(widget.style?.title ?? "");
  /* A PRESET TITLE IS A KEY, NOT A SENTENCE, AND THE FIELD MUST NOT SHOW THE KEY. The paper prints
     `Vermogensverloop` while this field read `Net worth trajectory` — the English source string the
     localiser hashes on — so the one control whose whole promise is "what is in here is what is on
     the paper" showed something the paper never says, in a language the report is not in.

     HER §20 ALREADY HAS THE ANSWER: "Een leeg titelveld is geen fout: de standaardnaam van het type
     verschijnt als placeholder en staat ook zo op papier." Her drawing shows exactly that — an
     empty Titel field on a block that prints a name. So an untouched preset title leaves the field
     empty with the printed name as its placeholder, and the first character typed is the whole of
     the new title rather than an edit to a string the reader never chose. */
  const titleKey = titleValue ? presetTextKey(titleValue) : "";
  const titleIsPreset = Boolean(titleKey) && t(titleKey as never) !== titleKey;

  /* THE NOTE'S OWN INSPECTOR (§22), and what it does NOT have is the decision: "De inspecteur heeft
     hier geen periode, geen bron en geen segmentatie — er valt niets op te halen, en een keuze die
     niets doet is erger dan een ontbrekende." What is left is exactly her three: show the heading,
     the width, and delete. */
  if (widget.type === "note") {
    return (
      <section className={cn(flat ? "space-y-4" : "card space-y-4")} data-editing={widget.id}>
        <header className="flex items-baseline justify-between gap-2">
          <p className="min-w-0 truncate text-sm font-semibold text-text-primary">
            {t("reports.builderUi.widgetType.note.label")}
          </p>
          {onClose ? (
            <button
              type="button"
              onClick={onClose}
              className="flex-none px-1.5 py-px text-[11.5px] text-text-muted hover:text-text-secondary"
            >
              {t("common.close")}
            </button>
          ) : null}
        </header>

        {/* HER SWITCH, NOT A TICK (12 September 2026, §20): "een los aan/uit is een schakelaar,
            dezelfde als Vergelijk met vorige periode in de periodekiezer, op een rij met het label
            links". A tick exists only inside a list of members. */}
        <SwitchRow
          label={t("reports.builderUi.note.showHeading")}
          checked={Boolean(widget.style?.showHeading)}
          onToggle={(next) =>
            onChange({ ...widget, style: { ...widget.style, showHeading: next } })
          }
        />

        {widget.style?.showHeading ? (
          <label className="block space-y-1">
            <span className="panel-field-label">{t("reports.builderUi.fieldTitle")}</span>
            <input
              className="block w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary focus:outline-none focus:ring-2 focus:ring-focus-ring"
              value={titleValue}
              onChange={(event) =>
                onChange({ ...widget, style: { ...widget.style, title: event.target.value } })
              }
            />
          </label>
        ) : null}

        {/* HER §22: "Wat er wél staat: kop tonen, breedte, verwijderen." The width is the one
            footprint that is a choice — "volle rij of half. Half naast een grafiek van half is de
            enige stand waarin een toelichting náást iets staat in plaats van eronder." Every other
            block's footprint is its type's (§5), which is why no other inspector offers this. */}
        {span ? (
          <ChipRow
            label={t("reports.builderUi.note.width")}
            value={span.w >= 12 ? "full" : "half"}
            options={[
              { value: "full", label: t("reports.builderUi.note.widthFull") },
              { value: "half", label: t("reports.builderUi.note.widthHalf") },
            ]}
            onPick={(next) => span.onPick(next === "full" ? 12 : 6)}
          />
        ) : null}

        {/* Her line under the fields, and it is the reason the fields above are all there are. */}
        <p className="text-[10.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.note.readsNothing")}
        </p>

        {onDelete ? (
          <button
            type="button"
            onClick={onDelete}
            className="mt-[18px] block w-full rounded-[9px] px-2 py-2 text-center text-[11.5px] leading-[15px] text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary"
          >
            {/* THE SAME WORD AS ON EVERY OTHER BLOCK. This read `reports.builderUi.deleteWidget`
                on screen — a key no locale carries — for as long as the note block existed,
                because nothing rendered the note inspector in a test. */}
            {t("common.widgetDeleteAria")}
          </button>
        ) : null}
      </section>
    );
  }

  /* HER §30: four fields, the shortest of the twelve, in a panel of its own — the generic band
     below asks about sources, series lists and groupings a sparkline does not have. */
  if (widget.type === "sparkline") {
    return (
      <SparklineInspector
        widget={widget}
        onChange={onChange}
        onClose={onClose}
        onDelete={onDelete}
        emptyReason={emptyReason}
        ownWindow={ownWindow}
        categories={categories}
        flat={flat}
      />
    );
  }

  /* #1668: the years table asks one thing, its lens; the generic band below asks about sources,
     series and groupings it does not have. */
  if (widget.type === "years_table") {
    return (
      <YearsTableInspector
        widget={widget}
        onChange={onChange}
        onClose={onClose}
        onDelete={onDelete}
        flat={flat}
      />
    );
  }

  /* EVERY OTHER BLOCK READS DATA, and the type now says so: the only widget without a datasource is
     the note, and it returned above. */
  const source = widget.datasource;
  if (!source) return null;

  const selectedDatasource =
    DATASOURCE_OPTIONS.find((item) => item.value === source.key) ?? DATASOURCE_OPTIONS[0];
  const dimensionOptions = selectedDatasource.dimensions.map((value) => ({
    value,
    label: fieldLabel(t, value),
  }));
  const metricOptions = selectedDatasource.metrics.map((value) => ({
    value,
    label: fieldLabel(t, value),
  }));
  /* WHAT APPLIED, WHEN THE STAMP SAYS (#1269 rule 47); the block's own setting until the first
     answer arrives. Written 200 here once, a number none of her four chips carries, so a fresh
     block lit nothing and drew the server's 500. */
  const limitValue = appliedLimit ?? toInt(source.filters.limit, 500);
  const showExcludeInternal = DATASOURCES_WITH_INTERNAL_FILTER.has(selectedDatasource.value);
  const showIncludeInactive = selectedDatasource.value === "investment_value_history";

  const group = groupFor(widget.type);
  const shows = (field: PanelField) => group.fields.includes(field);
  const showCompareTo =
    shows("compareTo") &&
    (selectedDatasource.value === "profit_loss" ||
      selectedDatasource.value === "cashflow_statement");
  const showFormula = selectedDatasource.value === "formula";

  /* HER THREE CAUSES THAT HAVE A WAY FORWARD, and only those three.
     `no_rows` gets nothing here on purpose: an empty period is an answer, not a problem, and a box
     offering to fix it would be the panel inventing a fault. `source_deleted` (§26.6) is her third
     pair — "kies een andere bron of verwijder het blok": the other source is the category field
     of this same panel, so the box names it and carries the one button the panel can honour, the
     block's own delete. It was left out while the planner never produced the reason (14 Sep). */
  const solution =
    emptyReason === "source_unavailable"
      ? {
          title: t("reports.builderUi.inspector.sourceUnavailableTitle"),
          body: t("reports.builderUi.inspector.sourceUnavailableBody"),
          action: connectAccountAction ?? t("reports.builderUi.inspector.connectAccount"),
          href: connectAccountHref,
          run: undefined,
        }
      : emptyReason === "filtered_out"
        ? {
            title: t("reports.builderUi.inspector.filteredOutTitle"),
            body: t("reports.builderUi.inspector.filteredOutBody"),
            action: t("reports.builderUi.inspector.openFilter"),
            href: undefined,
            run: onOpenFilter,
          }
        : emptyReason === "source_deleted" && onDelete
          ? {
              title: t("reports.builderUi.inspector.sourceDeletedTitle"),
              body: t("reports.builderUi.inspector.sourceDeletedBody"),
              action: t("reports.builderUi.deleteWidget"),
              href: undefined,
              run: onDelete,
            }
          : null;

  return (
    /* THE THREAD (#688, her `3c`). The panel keeps its place at the fixed edge — she chose that over
       a floating one, "want zwevende panelen worden vervelend tegen paginaranden" — so what ties it
       to the block is not a drawn line but the same accent the selected card carries, and the
       block's own title in the header. Before this the panel named `w1`, which is the one label the
       block does not show. */
    <section className={cn(flat ? "space-y-4" : "card space-y-4")} data-editing={widget.id}>
      {/* HER HEADER IS THE BLOCK'S NAME, AND NOTHING ELSE — one 13px/600 line, 16px tall.
          Ours took three: a standing "Widgetinstellingen" heading at the top, the block's own title
          demoted under it at 11.5px, and then "Widget-ID: w1" — an internal key printed to a reader,
          which appears nowhere in her drawing. Measured: 50px of header against her 16.

          THROUGH THE SAME LOCALISER THE CANVAS USES. A preset's title is a key, not a sentence: the
          canvas renders "Geldstroomkaart huishouden" and the panel was rendering "Household flow
          map" for the same block, which is not a thread but two names. */}
      <header className="flex items-baseline justify-between gap-2">
        {/* NEWSREADER AT 14.5, from her markup: `font-family:var(--font-display);font-size:14.5px`
            at weight 400. Ours was 13px semibold Instrument Sans, which is the app's card-title
            voice — and this is not a card title, it is the block's own name repeated. */}
        <p className="min-w-0 truncate font-serif text-[14.5px] leading-tight text-text-primary">
          {/* THE TYPE'S NAME WHEN THE BLOCK HAS NONE — the canvas's word for it, never the id:
              "`Widget ID: w1` weg, geen vervanging" (her ruling); an id is a key, not a name. */}
          {localizePresetText(t, String(widget.style?.title ?? "").trim()) ||
            t(`reports.builderUi.widgetType.${widget.type}.label` as never)}
        </p>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            className="flex-none px-1.5 py-px text-[11.5px] text-text-muted hover:text-text-secondary"
          >
            {t("common.close")}
          </button>
        ) : null}
      </header>

      <label className="block space-y-1">
        <span className="panel-field-label">{t("reports.builderUi.fieldTitle")}</span>
        <input
          /* HER FIELD IS 33px, GROWN BY ITS PADDING. `.input-base` pins `h-10`, so matching her
             padding alone still left it 7px too tall — the height class has to go, not be tuned. */
          className="block w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary focus:outline-none focus:ring-2 focus:ring-focus-ring"
          /* AN EMPTY TITLE IS NOT AN ERROR (§20): "de standaardnaam van het type verschijnt als
             placeholder en staat ook zo op papier". It used to leave the field blank and print the
             widget's internal id on the sheet — `w1`, the one label the block itself never shows. */
          placeholder={
            titleIsPreset
              ? localizePresetText(t, titleValue)
              : tr(
                  t as (key: string, vars?: Record<string, string | number>) => string,
                  `reports.builderUi.widgetType.${widget.type}.label`,
                  widget.type,
                )
          }
          value={titleIsPreset ? "" : titleValue}
          onChange={(event) =>
            onChange({
              ...widget,
              style: {
                ...(widget.style ?? {}),
                title: event.target.value,
              },
            })
          }
        />
      </label>

      {widget.type === "custom_kpi" && (
        <>
          <label className="block space-y-1">
            <span className="panel-field-label">
              {tr(t, "reports.builderUi.fieldSubtitle", "Subtitle")}
            </span>
            <input
              className="input-base w-full"
              placeholder={tr(
                t,
                "reports.builderUi.fieldSubtitlePlaceholder",
                "Optional context line",
              )}
              value={String(widget.style?.subtitle ?? "")}
              onChange={(event) =>
                onChange({
                  ...widget,
                  style: { ...(widget.style ?? {}), subtitle: event.target.value },
                })
              }
            />
          </label>

          <div className="grid grid-cols-3 gap-2">
            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.fieldAggregation", "Aggregation")}
              </span>
              <Select
                value={String(widget.style?.aggregation ?? "sum")}
                onValueChange={(value) =>
                  onChange({ ...widget, style: { ...(widget.style ?? {}), aggregation: value } })
                }
              >
                <SelectTrigger
                  className="h-[33px] bg-bg-surface text-[12.5px]"
                  aria-label={tr(t, "reports.builderUi.fieldAggregation", "Aggregation")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="sum">
                    {tr(t, "reports.builderUi.aggregation.sum", "Sum")}
                  </SelectItem>
                  <SelectItem value="average">
                    {tr(t, "reports.builderUi.aggregation.average", "Average")}
                  </SelectItem>
                  <SelectItem value="latest">
                    {tr(t, "reports.builderUi.aggregation.latest", "Latest")}
                  </SelectItem>
                  <SelectItem value="count">
                    {tr(t, "reports.builderUi.aggregation.count", "Count")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </label>

            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.fieldFormat", "Number kind")}
              </span>
              <Select
                value={String(widget.style?.format ?? "currency")}
                onValueChange={(value) =>
                  onChange({ ...widget, style: { ...(widget.style ?? {}), format: value } })
                }
              >
                <SelectTrigger
                  className="h-[33px] bg-bg-surface text-[12.5px]"
                  aria-label={tr(t, "reports.builderUi.fieldFormat", "Number kind")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="currency">
                    {tr(t, "reports.builderUi.format.currency", "Currency")}
                  </SelectItem>
                  <SelectItem value="number">
                    {tr(t, "reports.builderUi.format.number", "Number")}
                  </SelectItem>
                  <SelectItem value="percent">
                    {tr(t, "reports.builderUi.format.percent", "Percent")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </label>

            {/* NO COLOUR CHOICE. Her §20 keeps "kleur per reeks" out on purpose, and on a figure the
                ink is the amount-sign rule's to decide (her papier-teken §1) — a select that
                painted a loss green was the panel overruling the sheet. `color_mode` stays readable
                on a saved block; nothing writes it any more (14 September). */}
          </div>
        </>
      )}

      <label className="block space-y-1">
        <span className="panel-field-label">{t("reports.builderUi.fieldDatasource")}</span>
        <Select
          value={source.key}
          onValueChange={(value) =>
            onChange(
              (() => {
                const next = DATASOURCE_OPTIONS.find((item) => item.value === value);
                if (!next) return widget;
                /* `as string[]` — the option table's arrays are literal tuples, so `includes`
                   narrows its parameter to the union and refuses a plain string. */
                const keep: readonly string[] = next.dimensions;
                const lost = source.dimensions.filter((d) => !keep.includes(d));
                setReset(
                  lost.length
                    ? {
                        id: widget.id,
                        from: fieldLabel(t, lost[0] ?? ""),
                        to: fieldLabel(t, next.dimensions[0] ?? ""),
                      }
                    : null,
                );
                const carries = SHAPE_CARRIES[widget.type];
                return {
                  ...widget,
                  datasource: {
                    ...source,
                    key: next.value,
                    dimensions: [...next.dimensions].slice(0, carries?.dimensions ?? undefined),
                    metrics: [...next.metrics.slice(0, carries?.metrics ?? 2)],
                    /* NO LIMIT WRITTEN: a new source draws its own default until the reader picks
                       a chip, and the stamp says which that was (#1269 rule 47). */
                    filters: (() => {
                      const rest = { ...source.filters };
                      delete rest.limit;
                      return {
                        ...rest,
                        exclude_internal: DATASOURCES_WITH_INTERNAL_FILTER.has(next.value),
                      };
                    })(),
                  },
                };
              })(),
            )
          }
        >
          <SelectTrigger
            className="h-[33px] w-full bg-bg-surface text-[12.5px]"
            aria-label={t("reports.builderUi.fieldDatasource")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {DATASOURCE_OPTIONS.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {datasourceLabel(t, option)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {resetNote ? (
          <p data-segmentation-reset className="text-[11.5px] leading-[1.45] text-warn">
            {tr(
              t,
              "reports.builderUi.segmentationReset",
              "{source} does not carry the old grouping; it is back on {fallback}.",
              { source: datasourceLabel(t, selectedDatasource), fallback: resetNote.to },
            )}
          </p>
        ) : null}
      </label>

      {/* THE QUESTION BAND, IN THE ORDER THE TYPE DECLARES IT. A bar declares `series` before
          `groupBy` and drew them the other way round; a donut declares `groupBy` first and
          drew that. One list, one order, both true. The 16px rhythm is the section's own and
          survives because this band is one child of it, spaced the same inside. */}
      <OrderedFields order={group.fields} className="space-y-4">
        {/* ONE LIST, TWO STORES — the table's `Kolommen`. Its options are the datasource's
            dimensions AND its metrics, in that order, because that is the order they print in; a
            tick goes back into whichever array the field came from. Nothing about the stored config
            changes, which is what makes this reversible (see the note on `GROUPS.table`).

            A FIELD THAT IS BOTH IS IMPOSSIBLE HERE: `dimensions` and `metrics` come from the
            datasource's own two lists and a key in both would be a datasource declaring one field as
            both a grouping and a figure. The routing tests `dimensions` first and says so. */}
        {shows("columns") && (
          <Field name="columns">
            <CheckList
              label={tr(t, `reports.builderUi.${group.groupBy ?? "fieldColumns"}`, "Columns")}
              options={[...dimensionOptions, ...metricOptions]}
              selected={[...source.dimensions, ...source.metrics]}
              /* HER ROW 31: the amount column is fixed and right-aligned; the panel says so and
                 will not let it leave. Only where the source has one. */
              fixed={
                metricOptions.some((option) => option.value === "amount")
                  ? { amount: tr(t, "reports.builderUi.fixedRight", "fixed, right") }
                  : undefined
              }
              onToggle={(value) =>
                onChange({
                  ...widget,
                  datasource: dimensionOptions.some((option) => option.value === value)
                    ? { ...source, dimensions: toggleItem(source.dimensions, value) }
                    : { ...source, metrics: toggleItem(source.metrics, value) },
                })
              }
            />
          </Field>
        )}

        {shows("groupBy") && (
          /* HER NAME FOR IT, PER TYPE (§20): `Groeperen per` on a bar chart, `Segmentatie` on a
             donut, `Kolommen` on a table. One label for all eleven asked the reader to translate
             before they could answer. */
          <Field name="groupBy">
            <CheckList
              label={tr(t, `reports.builderUi.${group.groupBy ?? "fieldDimensions"}`, "Dimensions")}
              options={dimensionOptions}
              selected={source.dimensions}
              /* A RING HAS ONE GROUPING, so ticking a second one is not a state the paper can draw —
               it is a legend in which every entry has the same name. Where the shape carries one,
               a click REPLACES; everywhere else it toggles, which is her `Kolommen` and `Reeksen`. */
              onToggle={(value) =>
                onChange({
                  ...widget,
                  datasource: {
                    ...source,
                    dimensions:
                      SHAPE_CARRIES[widget.type]?.dimensions === 1
                        ? [value]
                        : toggleItem(source.dimensions, value),
                  },
                })
              }
            />
          </Field>
        )}

        {/* HER `REEKSEN`, WHICH IS A CHECK LIST WITH SWATCHES AND NOT A ROW OF PILLS (§20:
            "Reeksen met kleur- en textuurmonster"). Read off her own inspector markup: a column of
            rows, each `[14px vinkje] [10px monster] naam` at 12,5px, gap 8 — the selected rows in
            the reading ink, the unselected ones muted.

            WHAT THIS REPLACES. Ours drew pills, and the primary one was `bg-accent text-bg-surface`:
            a filled near-black lozenge carrying two type styles, the loudest object in the panel and
            the only black thing on the screen besides the one button that submits. Beside it the
            panel's other pressed states used a third colour again, so one column showed three
            different ways of saying "on".

            THE SWATCH IS THE POINT, not decoration: it is the only thing in the inspector that says
            WHICH bar a name refers to, and it comes from the same `metricColor`/`metricTexture` the
            chart draws with, so the two cannot disagree. */}
        {shows("series") && (
          <Field name="series">
            <CheckList
              label={tr(t, `reports.builderUi.${group.series ?? "fieldMetrics"}`, "Metrics")}
              options={metricOptions}
              selected={source.metrics}
              onToggle={(value) =>
                onChange({
                  ...widget,
                  datasource: {
                    ...source,
                    metrics:
                      SHAPE_CARRIES[widget.type]?.metrics === 1
                        ? [value]
                        : toggleItem(source.metrics, value),
                  },
                })
              }
              /* THE SWATCH IS THE POINT, not decoration: it is the only thing in the inspector that
               says WHICH mark a name refers to, and it comes from the same `metricColor` /
               `metricTexture` the chart draws with, so the two cannot disagree. An unchosen series
               previews the identity it would get. */
              markOf={(value, chosen) => (
                <CategorySwatch
                  idPrefix={`series-${widget.id}`}
                  id={value}
                  color={metricColor(value, chosen ? source.metrics : [...source.metrics, value])}
                  texture={metricTexture(
                    value,
                    chosen ? source.metrics : [...source.metrics, value],
                  )}
                  size={10}
                  radius={2}
                  className="flex-none"
                />
              )}
            />
          </Field>
        )}
      </OrderedFields>

      <OrderedFields order={group.fields} className="space-y-2">
        {shows("sortBy") && (
          /* HER "SORTEREN OP", AND IT GOES TO THE PLANNER. A table is cut to its row limit
             server-side, so ordering the rows here would order the SLICE — the twenty-five
             largest amounts sorted by date is not "the twenty-five newest". The choice travels in
             the datasource filters, so the cut happens after it and the block re-resolves. */
          <Field name="sortBy">
            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.fieldSortBy", "Sort by")}
              </span>
              <Select
                value={String(source.filters.sort ?? "amount_desc")}
                onValueChange={(value) =>
                  onChange({
                    ...widget,
                    datasource: { ...source, filters: { ...source.filters, sort: value } },
                  })
                }
              >
                <SelectTrigger
                  className="h-[33px] bg-bg-surface text-[12.5px]"
                  aria-label={tr(t, "reports.builderUi.fieldSortBy", "Sort by")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="amount_desc">
                    {tr(t, "reports.builderUi.sortAmountDesc", "Amount, highest first")}
                  </SelectItem>
                  <SelectItem value="amount_asc">
                    {tr(t, "reports.builderUi.sortAmountAsc", "Amount, lowest first")}
                  </SelectItem>
                  <SelectItem value="date_desc">
                    {tr(t, "reports.builderUi.sortDateDesc", "Date, newest first")}
                  </SelectItem>
                  <SelectItem value="label_asc">
                    {tr(t, "reports.builderUi.sortLabelAsc", "Counterparty, A–Z")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </label>
          </Field>
        )}

        {shows("rows") && (
          /* HER FOUR (section 20): "Rijen (10 · 25 · 50 · alles)". What stood here was a number
             field from 1 to 5000 — five thousand answers to a question that has four, and a way to
             ask for 37 rows of a table holding 25. */
          <Field name="rows">
            <ChipRow
              label={tr(t, "reports.builderUi.rowsLimit", "Rows")}
              value={limitValue}
              options={[
                { value: 10, label: "10" },
                { value: 25, label: "25" },
                { value: 50, label: "50" },
                { value: ROWS_ALL, label: tr(t, "reports.builderUi.rowsAll", "All") },
              ]}
              onPick={(next) =>
                onChange({
                  ...widget,
                  datasource: { ...source, filters: { ...source.filters, limit: Number(next) } },
                })
              }
            />
          </Field>
        )}

        {shows("segments") && (
          /* HER THREE (section 20): "Segmenten (top 5 · 8 · alles)". A DRAWING decision, not a
             fetch one — the dataset keeps everything it was given, so the "Other" wedge below is
             genuinely the rest and not the rest of a slice somebody else already cut. */
          <Field name="segments">
            <ChipRow
              label={tr(t, "reports.builderUi.fieldSegments", "Segments")}
              value={String(widget.style?.segments ?? "")}
              options={[
                { value: "5", label: tr(t, "reports.builderUi.segmentsTop", "Top {n}", { n: 5 }) },
                { value: "8", label: tr(t, "reports.builderUi.segmentsTop", "Top {n}", { n: 8 }) },
                { value: "0", label: tr(t, "reports.builderUi.rowsAll", "All") },
              ]}
              onPick={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), segments: Number(next) } })
              }
            />
          </Field>
        )}

        {shows("otherBucket") && (
          <Field name="otherBucket">
            <SwitchRow
              label={tr(t, "reports.builderUi.fieldOtherBucket", "Rest as Other")}
              checked={widget.style?.otherBucket !== false}
              onToggle={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), otherBucket: next } })
              }
            />
          </Field>
        )}

        {shows("legendValue") && (
          /* HER "IN DE LEGENDA: bedrag · percentage · allebei" — three, and no fourth. A
             name-only choice stood here until 12 September 2026 with a reason of its own; her §20
             drew all thirteen inspectors out and this one has three chips, and her §25 is why: a
             chart gets no alternative text BECAUSE "de legenda draagt op papier al elke reeks met
             zijn waarde" — a legend without the value would leave a chart that says nothing. A
             report saved with the old fourth keeps drawing as it did; the sheet still reads it. */
          <Field name="legendValue">
            <ChipRow
              label={tr(t, "reports.builderUi.fieldLegend", "In the legend")}
              value={String(widget.style?.legendValue ?? "amount")}
              options={[
                { value: "amount", label: tr(t, "reports.builderUi.legendAmount", "Amount") },
                { value: "percent", label: tr(t, "reports.builderUi.legendPercent", "Percentage") },
                { value: "both", label: tr(t, "reports.builderUi.legendBoth", "Both") },
              ]}
              onPick={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), legendValue: next } })
              }
            />
          </Field>
        )}

        {shows("axisZero") && (
          <Field name="axisZero">
            <ChipRow
              label={tr(t, "reports.builderUi.fieldValueAxis", "Value axis")}
              value={String(widget.style?.axisZero ?? "zero")}
              options={[
                { value: "zero", label: tr(t, "reports.builderUi.axisFromZero", "From zero") },
                { value: "auto", label: tr(t, "reports.builderUi.axisAuto", "Automatic") },
              ]}
              onPick={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), axisZero: next } })
              }
            />
          </Field>
        )}

        {shows("barValues") && (
          <Field name="barValues">
            <SwitchRow
              label={tr(t, "reports.builderUi.fieldBarValues", "Values on the bars")}
              checked={Boolean(widget.style?.barValues)}
              onToggle={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), barValues: next } })
              }
            />
          </Field>
        )}

        {shows("totalRow") && (
          <Field name="totalRow">
            <SwitchRow
              label={tr(t, "reports.builderUi.fieldTotalRow", "Total")}
              checked={Boolean(widget.style?.totalRow)}
              onToggle={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), totalRow: next } })
              }
            />
          </Field>
        )}

        {shows("caption") && (
          <Field name="caption">
            <label className="block space-y-1">
              {/* HER "BIJSCHRIFT". Same key as the custom kerncijfer's subtitle, so switching a block
                between the two types keeps the sentence rather than dropping it silently. */}
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.fieldCaption", "Caption")}
              </span>
              <input
                type="text"
                value={String(widget.style?.subtitle ?? "")}
                onChange={(event) =>
                  onChange({
                    ...widget,
                    style: { ...(widget.style ?? {}), subtitle: event.target.value },
                  })
                }
                className="mt-1 block w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary transition-colors focus:outline-none focus:ring-2 focus:ring-focus-ring"
              />
            </label>
          </Field>
        )}

        {shows("flowDetail") && (
          /* HER VARIANT 5. The paper flow drew a fixed number of source branches and a fixed
             five-item legend per side; both were constants in the renderer, which is to say the
             reader could not ask for the other picture. */
          <Field name="flowDetail">
            <ChipRow
              label={tr(t, "reports.builderUi.fieldFlowDetail", "Detail")}
              value={String(widget.style?.flowDetail ?? "main")}
              options={[
                { value: "main", label: tr(t, "reports.builderUi.flowMain", "Main categories") },
                { value: "all", label: tr(t, "reports.builderUi.rowsAll", "All") },
              ]}
              onPick={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), flowDetail: next } })
              }
            />
          </Field>
        )}

        {shows("flowMerge") && (
          <Field name="flowMerge">
            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.fieldFlowMerge", "Smallest branches")}
              </span>
              <Select
                value={String(widget.style?.flowMerge ?? 2)}
                onValueChange={(value) =>
                  onChange({
                    ...widget,
                    style: { ...(widget.style ?? {}), flowMerge: Number(value) },
                  })
                }
              >
                <SelectTrigger
                  className="h-[33px] bg-bg-surface text-[12.5px]"
                  aria-label={tr(t, "reports.builderUi.fieldFlowMerge", "Smallest branches")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="2">
                    {tr(t, "reports.builderUi.flowMergeUnder", "Merge below {n}%", { n: 2 })}
                  </SelectItem>
                  <SelectItem value="5">
                    {tr(t, "reports.builderUi.flowMergeUnder", "Merge below {n}%", { n: 5 })}
                  </SelectItem>
                  <SelectItem value="0">
                    {tr(t, "reports.builderUi.flowMergeNone", "Show every branch")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </label>
          </Field>
        )}

        {shows("flowValues") && (
          <Field name="flowValues">
            <SwitchRow
              label={tr(t, "reports.builderUi.fieldFlowValues", "Amounts beside the branches")}
              checked={widget.style?.flowValues !== false}
              onToggle={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), flowValues: next } })
              }
            />
          </Field>
        )}

        {shows("statementRows") && (
          /* HER "REGELS", not a row count. A statement has main lines and detail lines under
             them; asking a reader for a number would be asking about the wrong thing. */
          <Field name="statementRows">
            <ChipRow
              label={tr(t, "reports.builderUi.fieldStatementRows", "Lines")}
              value={String(widget.style?.statementRows ?? "main")}
              options={[
                {
                  value: "main",
                  label: tr(t, "reports.builderUi.statementMain", "Main lines"),
                },
                { value: "all", label: tr(t, "reports.builderUi.statementAll", "All lines") },
              ]}
              onPick={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), statementRows: next } })
              }
            />
          </Field>
        )}

        {shows("compareColumn") && (
          <Field name="compareColumn">
            <div className="space-y-1">
              <SwitchRow
                label={tr(t, "reports.builderUi.fieldCompareColumn", "Comparison column")}
                checked={widget.style?.compareColumn !== false}
                onToggle={(next) =>
                  onChange({ ...widget, style: { ...(widget.style ?? {}), compareColumn: next } })
                }
              />
              {/* HER OWN LINE UNDER THAT SWITCH, and it is the whole point of the field: the
                comparison is a report-wide choice, and this turns it off for one block. */}
              <p className="text-[10.5px] leading-[1.45] text-text-muted">
                {tr(
                  t,
                  "reports.builderUi.compareColumnNote",
                  "Follows the switch in the period picker. Here you turn it off for this one block.",
                )}
              </p>
            </div>
          </Field>
        )}

        {shows("percentOfIncome") && (
          <Field name="percentOfIncome">
            <SwitchRow
              label={tr(t, "reports.builderUi.fieldPercentOfIncome", "% of income")}
              checked={Boolean(widget.style?.percentOfIncome)}
              onToggle={(next) =>
                onChange({ ...widget, style: { ...(widget.style ?? {}), percentOfIncome: next } })
              }
            />
          </Field>
        )}

        {showCompareTo && (
          <Field name="compareTo">
            <label className="block space-y-1 pt-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.compareTo", "Compare to")}
              </span>
              <Select
                value={String(source.filters.compare_to ?? "previous_period")}
                onValueChange={(value) =>
                  onChange({
                    ...widget,
                    datasource: {
                      ...source,
                      filters: { ...source.filters, compare_to: value },
                    },
                  })
                }
              >
                <SelectTrigger
                  className="h-[33px] bg-bg-surface text-[12.5px]"
                  aria-label={tr(t, "reports.builderUi.compareTo", "Compare to")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="previous_period">
                    {tr(t, "reports.builderUi.comparePrevPeriod", "Previous period")}
                  </SelectItem>
                  <SelectItem value="previous_year">
                    {tr(t, "reports.builderUi.comparePrevYear", "Previous year")}
                  </SelectItem>
                  <SelectItem value="none">
                    {tr(t, "reports.builderUi.compareNone", "No comparison")}
                  </SelectItem>
                </SelectContent>
              </Select>
            </label>
          </Field>
        )}

        {showFormula && (
          <div className="space-y-2 pt-1">
            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.formula", "Formula")}
              </span>
              <input
                type="text"
                value={String(source.filters.formula ?? "")}
                onChange={(event) =>
                  onChange({
                    ...widget,
                    datasource: {
                      ...source,
                      filters: { ...source.filters, formula: event.target.value },
                    },
                  })
                }
                placeholder="(income - expense) / income * 100"
                className="w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary transition-colors focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
              />
            </label>
            <p className="text-[10.5px] leading-relaxed text-text-muted">
              {tr(
                t,
                "reports.builderUi.formulaVars",
                "Variables: income, expense, net, savings, transactions, assets, liabilities, net_worth. Operators + − * / and abs/min/max/round.",
              )}
            </p>
            <label className="block space-y-1">
              <span className="panel-field-label">
                {tr(t, "reports.builderUi.formulaLabel", "Label")}
              </span>
              <input
                type="text"
                value={String(source.filters.label ?? "")}
                onChange={(event) =>
                  onChange({
                    ...widget,
                    datasource: {
                      ...source,
                      filters: { ...source.filters, label: event.target.value },
                    },
                  })
                }
                placeholder={tr(t, "reports.builderUi.formulaLabelPlaceholder", "Savings rate")}
                className="w-full rounded-[9px] border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary transition-colors focus:border-accent/50 focus:outline-none focus:ring-2 focus:ring-accent/10"
              />
            </label>
          </div>
        )}

        {/* THE LAST TWO TICKS IN THE PANEL BECAME SWITCHES with the rest (her ruling of 12
            September 2026, §20, "zet ze in één keer om"): each is one loose on/off, not a member
            of a list. They change the QUESTION rather than the drawing, which is why they sit on
            the datasource and cost a re-resolve — the control's shape says nothing about that. */}
        {(showExcludeInternal || showIncludeInactive) && (
          <div className="space-y-2 pt-2">
            {showExcludeInternal && (
              <SwitchRow
                label={t("reports.builderUi.excludeInternal")}
                checked={Boolean(source.filters.exclude_internal)}
                onToggle={(next) =>
                  onChange({
                    ...widget,
                    datasource: {
                      ...source,
                      filters: { ...source.filters, exclude_internal: next },
                    },
                  })
                }
              />
            )}

            {showIncludeInactive && (
              <SwitchRow
                label={t("reports.builderUi.includeInactive")}
                checked={Boolean(source.filters.include_inactive)}
                onToggle={(next) =>
                  onChange({
                    ...widget,
                    datasource: {
                      ...source,
                      filters: { ...source.filters, include_inactive: next },
                    },
                  })
                }
              />
            )}
          </div>
        )}
      </OrderedFields>

      {/* THE FRAME'S LAST FIELD (§20) — the period comes last, after the type's own fields.

          HER TWO STATES, with the window written out under the one that holds: "Volgt het rapport"
          / "Eigen periode", "met de gekozen periode als tekst eronder". What is NOT here is a
          chooser, and the distinction is the honest one — the second state is REACHED rather than
          picked. A level over one month is one dot, so the resolver reads two years for it and
          says so (`_stock_window`); a flow is complete over its own window and never deviates.
          Drawing two chips a reader can press would promise a choice the config has no field for
          and the planner no parameter for. */}
      {/* THE FACT FIRST, THE REASON UNDER IT — her beat everywhere else in this panel: a label, one
          row that answers it, then at most one quiet sentence. Ours had the sentence in the answer's
          place and the window below it, so the last group in the column was the only one that
          opened with prose, and the group read as a label with nothing under it. */}
      <div className="space-y-1">
        <span className="panel-field-label">{t("reports.builderUi.fieldPeriod")}</span>
        {ownWindow ? (
          <p data-block-period-window className="text-[12.5px] leading-[16px] text-text-primary">
            {spanLabel(
              {
                from: ownWindow.fromDate.slice(0, 7),
                to: ownWindow.toDate.slice(0, 7),
                dimension: "month",
              },
              t,
            )}
          </p>
        ) : null}
        <p
          data-block-period={ownWindow ? "own" : "follows"}
          className="text-[10.5px] leading-[1.5] text-text-muted"
        >
          {ownWindow
            ? t("reports.builderUi.periodOwnWindow")
            : t("reports.builderUi.periodFollowsReport")}
        </p>
      </div>

      {/* THE OTHER HALF OF §5, and the half a printed page cannot carry.
          Measured off her `blockError` state: a 250 × 130 box on `--c-bg-tint` with a 1px
          `--c-border`, radius 9, padding 11 × 12, holding a 11,5px/600 cause in the primary ink,
          her sentence under it at 11,5px muted with a 1.5 line, and one button — 11,5px/600 on
          `--c-bg-surface`, 1px `--c-border-strong`, radius 9, padding 6 × 11.

          NO WARNING COLOUR ANYWHERE IN IT. Every ink she draws in this state is the primary or
          the muted one; her §5: "een niet-gekoppelde rekening is geen storing, het is een
          ontbrekende verbinding".

          §23 gives the same box its second reason and its second button, and says so itself:
          "de inspecteur zegt het met een knop *Filter openen*. Dezelfde verdeling als bij een
          niet-gekoppelde rekening (§5)." One box, two causes. */}
      {solution && emptyReason ? (
        <BlockSolutionBox
          reason={emptyReason}
          title={solution.title}
          body={solution.body}
          action={solution.action}
          href={solution.href}
          run={solution.run}
        />
      ) : null}

      {/* HER LAST CONTROL: the block's own destructive action, at the foot of its own panel — a
          full-width text button in the danger ink with no border and no fill, 18px of air above it.
          Ours had delete only as a red-ringed icon on the canvas card, which is both the loudest
          object on her quiet screen and the easiest thing to hit while reaching for the drag
          handle beside it. */}
      {onDelete ? (
        <button
          type="button"
          onClick={onDelete}
          className="mt-[18px] block w-full rounded-[9px] px-2 py-2 text-center text-[11.5px] leading-[15px] text-danger transition-colors hover:bg-bg-tint"
        >
          {t("common.widgetDeleteAria")}
        </button>
      ) : null}
      {/* WHY THERE IS NO SIZE CONTROL, said once, where a reader looks for one. Her panel ends on
          exactly this sentence, and section 5 is the rule behind it: "Formaat is geen bediening.
          Geen hoekgreep, geen klein/medium/groot." We removed the resize handle and left nothing
          in its place, so the absence read as something missing rather than as a decision. */}
      <p className="mt-[18px] border-t border-border-soft pt-3 text-[10.5px] leading-[1.5] text-text-muted">
        {t("reports.builderUi.fieldSizeNote")}
      </p>
    </section>
  );
}
