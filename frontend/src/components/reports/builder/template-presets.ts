import type {
  ReportTemplateConfig,
  ReportTemplateDatasource,
  ReportTemplateLayoutItem,
  ReportTemplateWidget,
  ReportWidgetType,
} from "@/lib/types";
import { footprintOf } from "./report-paper";

/** The types her ruling sizes itself — "een kerncijfer of donut krijgt een deel van een rij". */
const FIXED_FOOTPRINT = new Set(["pie", "radar", "kpi", "custom_kpi", "sparkline"]);

interface WidgetPreset {
  type: ReportWidgetType;
  title: string;
  datasource: ReportTemplateDatasource;
  w?: number;
  h?: number;
  style?: Record<string, unknown>;
}

export interface ReportTemplatePreset {
  id: string;
  name: string;
  description: string;
  config: ReportTemplateConfig;
}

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

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function datasource(
  key: string,
  dimensions: string[],
  metrics: string[],
  filters: Record<string, unknown> = {},
): ReportTemplateDatasource {
  const defaults: Record<string, unknown> = {};
  if (DATASOURCES_WITH_INTERNAL_FILTER.has(key)) {
    defaults.exclude_internal = true;
  }
  if (key === "investment_value_history") {
    defaults.include_inactive = false;
  }

  return {
    key,
    dimensions,
    metrics,
    filters: {
      ...defaults,
      ...filters,
    },
  };
}

function widget(
  type: ReportWidgetType,
  title: string,
  datasourceConfig: ReportTemplateDatasource,
  size: { w?: number; h?: number } = {},
  style?: Record<string, unknown>,
): WidgetPreset {
  return {
    type,
    title,
    datasource: datasourceConfig,
    w: size.w,
    h: size.h,
    style,
  };
}

function buildConfig(widgetPresets: WidgetPreset[]): ReportTemplateConfig {
  const widgets: ReportTemplateWidget[] = widgetPresets.map((preset, index) => ({
    id: `w${index + 1}`,
    type: preset.type,
    datasource: preset.datasource,
    style: { title: preset.title, ...(preset.style ?? {}) },
  }));

  let cursorX = 0;
  let cursorY = 0;
  let rowHeight = 0;

  const layout = widgetPresets.map((preset, index) => {
    /* HER FULL-ROW RULE, ENFORCED RATHER THAN REPEATED. `footprintOf` already holds it for a block
       the reader adds — a flow map, a statement and a table take the whole row — and the shipped
       templates were written by hand beside it, so `annual_masterpiece` shipped its flow atlas at
       six twelfths and its merchant table at six. That is the exact defect `household_cashflow`
       was repaired for one block at a time; enforcing the rule here repairs the class. Widths the
       rule says nothing about are left exactly as the template's author set them. */
    const stated = footprintOf(preset.type);
    /* HEIGHT TOO, FOR THE BLOCKS THAT CANNOT USE IT — "een blok is zo hoog als zijn inhoud, en
       niet hoger" (same ruling). `spending_pattern` shipped its donut at five rows; measured on
       :3010 that is a 116px ring and six named shares in a 630px box, with 250px of empty paper
       under them. A ring does not grow usefully, so every row a template author gives it past its
       own footprint is ground.

       WIDTH IS NOT PART OF THIS, and her `spec/sjablonen-14.md` is why: template 4 reads "donut
       (volle rij) · tabel per categorie · staaf per maand". Her general sentence gives a donut
       part of a row; her per-template column gives THIS donut the whole row, and the specific
       statement wins. The void was never the width — it was five rows holding three rows of ink. */
    const fixed = FIXED_FOOTPRINT.has(preset.type);
    const w = stated.w === 12 ? 12 : clamp(preset.w ?? 6, 3, 12);
    const h = fixed ? stated.h : clamp(preset.h ?? 4, 2, 7);

    if (cursorX + w > 12) {
      cursorX = 0;
      cursorY += rowHeight;
      rowHeight = 0;
    }

    const positioned = {
      widgetId: `w${index + 1}`,
      x: cursorX,
      y: cursorY,
      w,
      h,
    };

    cursorX += w;
    rowHeight = Math.max(rowHeight, h);

    return positioned;
  });

  /* NO ROW LEFT SHORT — "het systeem legt de indeling zelf optimaal" (`ANTWOORD-blokgrootte.md`).
     The packer above only ever wrapped; it never filled, so a row whose blocks came to eight
     twelfths printed with a third of the page blank beside them. Measured on :3010 on 1 September:
     TEN such rows across NINE of the shipped templates, including the flagship — where her own
     drawing puts "Inkomsten vs uitgaven" and "Uitgaven per categorie" at x=574 and x=907, each of
     them half the text column, while ours drew them at four twelfths with 210px of nothing to
     their right. Four of the ten left three quarters of a row empty.

     AN EVEN DIVISION, and only for a row that does not already fill. A row whose author split it
     8/4 meant that split and keeps it; a row that adds up to less than twelve was never a decision
     — it is what the packer happened to leave. Every count that can occur divides twelve exactly
     (a block is at least three columns wide, so a row holds at most four), which is why this needs
     no remainder rule. */
  const byRow = new Map<number, typeof layout>();
  for (const item of layout) {
    const row = byRow.get(item.y);
    if (row) row.push(item);
    else byRow.set(item.y, [item]);
  }
  for (const row of byRow.values()) {
    if (row.reduce((sum, item) => sum + item.w, 0) === 12) continue;
    const share = Math.floor(12 / row.length);
    let x = 0;
    for (const item of row) {
      item.w = share;
      item.x = x;
      x += share;
    }
  }

  return { widgets, layout };
}

function preset(
  id: string,
  name: string,
  description: string,
  widgetPresets: WidgetPreset[],
): ReportTemplatePreset {
  return {
    id,
    name,
    description,
    config: buildConfig(widgetPresets),
  };
}

/** i18n key for a preset's English source text (name/description/widget title/KPI
 *  label/subtitle). Slug-derived so repeated titles share one key. */
export function presetTextKey(text: string): string {
  const slug = text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);
  return `reports.builderUi.presetText.${slug}`;
}

type Translate = (key: string, vars?: Record<string, string | number>) => string;

/** Localise a single piece of built-in preset text (template name, description,
 *  widget title, KPI label/subtitle) to the active locale. Resolved at DISPLAY
 *  time (not at state init) so it survives the en-first i18n provider and updates
 *  on locale switch. User-authored text has no key, so it passes through unchanged
 *  — which correctly leaves custom titles alone. */
export function localizePresetText(t: Translate, text: string | undefined | null): string {
  const raw = String(text ?? "");
  if (!raw) return raw;
  const key = presetTextKey(raw);
  const value = t(key);
  return value === key ? raw : value;
}

/**
 * HER FOURTEEN (`spec/sjablonen-14.md`), and what could honestly be built of them.
 *
 * TWELVE OF THE FOURTEEN ARE HERS SINCE 1 SEPTEMBER. Ten always mapped onto a datasource the
 * planner had. Two more — `Vaste lasten` and `Abonnementen` — were not missing data at all: the
 * recurring detector holds both answers and simply took no scope, so a block reading it on a
 * filtered report would have been the one block on the page ignoring the filter. Giving the
 * detector a scope was the whole of that gap, and the two templates followed.
 *
 * TWO REMAIN, and they are named rather than approximated. `Spaardoelen` needs a series per goal
 * and the app stores ONE savings goal per account, so "een lijn per doel" has nothing to draw per
 * goal. `Belastingoverzicht` needs a deductibility classification that exists nowhere in this
 * product, and inventing one would be a tax claim it must not make. Building either out of the
 * nearest series and keeping her name would be a report about something it is not.
 *
 * The two of ours that left to make room were `Financial ratios` and `Liquidity & operations` —
 * the only two on the shelf with no counterpart anywhere in her package. Her four report
 * documents (cashflow, P&L, jaarmeesterwerk, bestuurspakket) are still here.
 *
 * THE FOOTPRINTS ARE HERS: "een geldstroom, een overzicht en een tabel krijgen altijd de volle rij"
 * (`besluiten/ANTWOORD-blokgrootte.md`), and every leading block takes the row her layout column
 * gives it.
 */
export const REPORT_TEMPLATE_PRESETS: ReportTemplatePreset[] = [
  preset(
    "household_cashflow",
    "Household cash flow",
    "A complete household story: money flow, trend, merchant concentration and balance trajectory.",
    [
      widget(
        "sankey",
        "Household flow map",
        /* THE FULL ROW, because that is what her drawing is. Her money-flow section runs
           `repeat(8, 1fr)` across a 6.5in page — about 69px per column — and this block sat at
           eight twelfths of a row beside another, which gives it 38px. At that width the labels
           already truncated to "Groce…" and "Other …" before any amount was printed, and with the
           cents her fourth point asks for the figures touch each other. This is the one flow block
           her drawing actually depicts; the four `cashflow_by_category` flows are a different
           shape she never drew, and their width is a question for her rather than a guess here. */
        datasource("money_flow", ["source", "target"], ["amount"]),
        { w: 12, h: 5 },
      ),
      widget(
        /* TWO BARS, NOT ONE STACK. Her drawing puts income and expense side by side and closes them
           with `Netto` underneath. Stacked, the two are drawn as parts of a whole — and the whole
           they add up to is income PLUS expense, a figure that means nothing and that the axis then
           prints: measured at 8.000 over a month whose income was 4.520. A picture that draws a
           number nobody would write down is worse than no picture. */
        "bar",
        "Income vs expense momentum",
        datasource("income_vs_expense_trend", ["month"], ["income", "expense", "net"]),
        /* FOUR ROWS, NOT FIVE. Measured off her own block: a 26px head, a 126px drawing, a 66px
           ledger and her 12px block padding come to about 256, which is what four rows hold (280).
           At five the drawing was stretched to fill 354 and the page it sits on ran to a second
           sheet where hers ends on the first.
           HALF, SAID SO: her drawing puts the bar and the donut half/half. The file said 4 and 4
           and the row-fill rule made 6/6 of it on the sheet — the same picture, from a number that
           was not true. The number is now the one the sheet draws (L9-01, 20 September 2026). */
        { w: 6, h: 4 },
      ),
      widget(
        "pie",
        "Spending composition",
        datasource("top_categories_by_spend", ["category"], ["expense", "transaction_count"]),
        /* THREE ROWS. Her donut block is a head, a 96px ring beside five named shares, and the line
           saying what they are shares of — about 186px, which is three rows (206). Half wide, as
           her drawing has it and as the sheet always drew it. */
        { w: 6, h: 3 },
        /* SHARES, NOT AMOUNTS — hers, and for a reason this page makes plain: the amounts are
           already printed six lines above, in the flow block's BESTEMMING column. A second column
           of the same euros is the page saying one thing twice; the share is what the picture
           adds. Her §20 makes this the block's own setting, so it is set here rather than changed
           for every donut in the product. */
        { legendValue: "percent" },
      ),
      widget(
        "table",
        "Merchant concentration",
        /* HER RULE, ON THE ONE PRESET THAT WAS KEPT UNCHANGED: "een geldstroom, een overzicht en
           een tabel krijgen altijd de volle rij". This sat at eight twelfths, which is the same
           defect the flow map above it had — and it survived because nothing measured the SHIPPED
           configs against the rule, only the function that makes new blocks. */
        datasource("top_merchants_by_volume", ["merchant"], ["amount", "transaction_count"]),
        { w: 12, h: 4 },
      ),
      widget(
        /* A LINE, NOT AN AREA — her `spec/sjablonen-14.md` row 1: "geldstroom (volle rij) · staaf
           + donut · tabel met vervolg · LIJN + spreiding". And the area was the reason the block
           read as unfinished: `net_worth` matches "worth", so it takes the accent, which is the
           near-black reading ink; filled at 25% over the whole plot that is a grey slab with a
           black edge, carrying no texture (a fill can hold one, a stroke cannot, so the area was
           the one series on the sheet with only one channel). A line is her shape and has neither
           problem. */
        "line",
        "Net worth trajectory",
        datasource("net_worth_history", ["month"], ["net_worth"]),
        { w: 6, h: 4 },
      ),
      widget(
        "scatter",
        "Payment volume map",
        /* PER COUNTERPARTY, WHICH IS WHAT HER SIXTH BLOCK IS CALLED: `Betaalvolume per
           tegenpartij` (her `bouwerscherm vorm` drawing names all six). Grouped by MONTH it plots
           one point for a one-month report — measured on :3010: a single dot in an empty grid,
           beside a legend row that already carries both of its figures. A spreiding of one point
           is not a distribution, and the reader's period is what decides how many there are, so
           the dimension had to be the one that does not depend on it.
           COUNT ACROSS, AMOUNT UP — the first metric is the x axis, the second the value axis
           that goes logarithmic; her b6 names them "Aantal transacties →" and "Bedrag in € ·
           logaritmisch". They stood the other way round, so the sheet printed the log scale on
           the count (L8-17 / L8-58, 20 September 2026). */
        datasource("top_merchants_by_volume", ["merchant"], ["transaction_count", "amount"]),
        { w: 6, h: 4 },
      ),
    ],
  ),
  preset(
    "net_worth_year",
    "Net worth year in review",
    "The wealth line per quarter, with the allocation behind it and the largest movements.",
    [
      widget(
        "line",
        "Net worth trajectory",
        datasource("net_worth_history", ["month"], ["net_worth"]),
        { w: 12, h: 5 },
      ),
      widget(
        "pie",
        "Allocation by kind",
        datasource("investment_value_history", ["investment_kind"], ["value_eur"]),
        { w: 6, h: 4 },
      ),
      widget(
        "table",
        "Assets and liabilities",
        datasource("balance_statement", ["line"], ["amount"]),
        { w: 6, h: 4 },
      ),
      widget("kpi", "Net worth now", datasource("net_worth_history", ["month"], ["net_worth"]), {
        w: 3,
        h: 2,
      }),
      widget(
        "kpi",
        "Invested value",
        datasource("investment_value_history", ["month"], ["value_eur"]),
        { w: 3, h: 2 },
      ),
    ],
  ),
  preset(
    "income_statement",
    "Profit & loss",
    /* Her library card promised "gesplitst naar vaste en variabele posten"; the planner has no
       fixed/variable classification, so the sentence says what the statement draws. The split is
       post-launch (owner, 13 September). */
    "Income against expense per category, with the previous period beside every line.",
    [
      widget(
        "statement",
        "Profit & loss",
        datasource("profit_loss", ["line"], ["amount", "previous", "delta_pct"], {
          compare_to: "previous_period",
        }),
        { w: 12, h: 7 },
      ),
      widget(
        "bar",
        "Income vs expense per month",
        datasource("income_vs_expense_trend", ["month"], ["income", "expense"]),
        { w: 6, h: 4 },
      ),
      widget("kpi", "Net result", datasource("income_vs_expense_trend", ["month"], ["net"]), {
        w: 3,
        h: 2,
      }),
      widget("kpi", "Total income", datasource("income_vs_expense_trend", ["month"], ["income"]), {
        w: 3,
        h: 2,
      }),
    ],
  ),
  preset(
    "spending_pattern",
    "Spending pattern",
    "The composition per category, and the counterparties behind it.",
    [
      widget(
        "pie",
        "Spending composition",
        datasource("top_categories_by_spend", ["category"], ["expense"]),
        { w: 12, h: 5 },
      ),
      widget(
        "table",
        "Per category",
        datasource("top_categories_by_spend", ["category"], ["expense", "transaction_count"]),
        { w: 12, h: 4 },
      ),
      widget("bar", "Per month", datasource("top_categories_by_spend", ["month"], ["expense"]), {
        w: 6,
        h: 4,
      }),
      widget(
        "custom_kpi",
        "Counterparties behind it",
        /* HER SJABLONEN-14, sjabloon 4 (4 September): four blocks on ONE sheet, and the fourth is
           a kerncijfer — "312 tegenpartijen · de grootste twintig dekken 61%" — not the full-row
           table the build had. `limit: 500` because `_dataset_top_merchants` cuts at 25 BEFORE
           `total_rows` is measured; the count must be of every counterparty, not of the drawn
           ones (a household past 500 reads 500 — the planner's own cap). It stands beside the
           bar on the last row rather than beside `Per categorie`: a table takes the full row
           (`report-paper.ts`), which is her own rule and her drawn sheet's shape. */
        datasource("top_merchants_by_volume", ["merchant"], ["amount"], { limit: 500 }),
        { w: 3, h: 2 },
        { aggregation: "count", format: "number", color_mode: "neutral", coverage_top: 20 },
      ),
    ],
  ),
  preset(
    "counterparties",
    "Counterparties",
    "Every counterparty ranked on amount, with the number of transactions.",
    [
      widget(
        "table",
        "Counterparties",
        datasource("top_merchants_by_volume", ["merchant"], ["amount", "transaction_count"]),
        { w: 12, h: 7 },
      ),
      widget(
        "scatter",
        "Amount against frequency",
        // Count across, amount up the log axis — the order the sheet reads (see household cashflow).
        datasource("top_merchants_by_volume", ["merchant"], ["transaction_count", "amount"]),
        { w: 6, h: 4 },
      ),
      widget(
        "kpi",
        "Largest counterparty",
        datasource("top_merchants_by_volume", ["merchant"], ["amount"]),
        { w: 3, h: 2 },
      ),
    ],
  ),
  preset(
    "month_comparison",
    "Month comparison",
    "Twelve months side by side, with the difference against the same month last year.",
    [
      widget(
        "bar",
        "Twelve months",
        datasource("income_vs_expense_trend", ["month"], ["income", "expense", "net"]),
        { w: 12, h: 5 },
      ),
      widget(
        "statement",
        "Against the previous period",
        datasource("profit_loss", ["line"], ["amount", "previous", "delta_pct"], {
          // "The difference against the same month last year" — the description above promised
          // it and the config compared against the previous period (L9-11, 20 September 2026).
          compare_to: "previous_year",
        }),
        { w: 12, h: 5 },
      ),
      // A FULL ROW, her drawing ("Lijn · vol"); at 6 the line shared its row with the two KPIs
      // and was half. The KPIs now stand alone on their row and the row-fill rule makes 6/6 of
      // them, which is her sheet (L9-10 / VB-07, 20 September 2026).
      widget("line", "Net per month", datasource("income_vs_expense_trend", ["month"], ["net"]), {
        w: 12,
        h: 4,
      }),
      widget("kpi", "Net this period", datasource("income_vs_expense_trend", ["month"], ["net"]), {
        w: 3,
        h: 2,
      }),
      widget(
        "kpi",
        "Transactions",
        datasource("transaction_volume_trend", ["month"], ["transaction_count"]),
        { w: 3, h: 2 },
      ),
    ],
  ),
  preset(
    "budget_vs_actual",
    "Budget vs actual",
    "The budgeted amount per category against the real one, with the shortfall or surplus per line.",
    [
      widget(
        "table",
        "Budget against actual",
        datasource("budget_vs_actual_envelope", ["category"], ["budget", "actual", "variance"]),
        { w: 12, h: 5 },
      ),
      widget(
        "bar",
        "The difference",
        datasource("budget_vs_actual_envelope", ["category"], ["variance"]),
        { w: 6, h: 4 },
      ),
      widget(
        "pie",
        "Where it went",
        datasource("top_categories_by_spend", ["category"], ["expense"]),
        { w: 6, h: 4 },
      ),
      widget("kpi", "Budgeted", datasource("budget_vs_actual_envelope", ["category"], ["budget"]), {
        w: 3,
        h: 2,
      }),
      widget("kpi", "Actual", datasource("budget_vs_actual_envelope", ["category"], ["actual"]), {
        w: 3,
        h: 2,
      }),
      widget(
        "kpi",
        "Difference",
        datasource("budget_vs_actual_envelope", ["category"], ["variance"]),
        { w: 3, h: 2 },
      ),
    ],
  ),
  preset(
    "fixed_costs",
    "Fixed costs",
    "What the household is committed to every month: the split, every item, and the trend.",
    [
      widget(
        "pie",
        "Fixed costs by category",
        /* HER FOOTPRINT for this template: the donut takes the full row (`sjablonen-14.md` §8),
           which is the one place a donut does — everywhere else it is a half. */
        datasource("fixed_costs", ["category"], ["monthly_equivalent"]),
        { w: 12, h: 5 },
      ),
      widget(
        "table",
        "Every fixed charge",
        datasource("fixed_costs", ["item"], ["monthly_equivalent", "annual_cost", "occurrences"]),
        { w: 12, h: 4 },
        { totalRow: true },
      ),
      widget(
        "line",
        "Paid per month",
        /* THE PAYMENTS, NOT THE MONTHLY EQUIVALENT. An equivalent is a rate: drawn as a series it
           would put the same figure on every month and show a household with a flat line whatever
           it actually paid. */
        datasource("fixed_costs", ["month"], ["amount"]),
        { w: 6, h: 4 },
      ),
      widget(
        "kpi",
        "Committed each month",
        datasource("fixed_costs", ["item"], ["monthly_equivalent"]),
        { w: 6, h: 4 },
        { subtitle: "across every detected fixed charge" },
      ),
    ],
  ),
  preset(
    "quarterly_report",
    "Quarterly report",
    "Three months in one story: money flow, result, wealth and the largest items.",
    [
      widget(
        "sankey",
        "Where the money went",
        datasource("money_flow", ["source", "target"], ["amount"]),
        { w: 12, h: 5 },
      ),
      widget(
        "statement",
        "Profit & loss",
        datasource("profit_loss", ["line"], ["amount", "previous", "delta_pct"], {
          compare_to: "previous_period",
        }),
        { w: 12, h: 5 },
      ),
      widget("bar", "Net per month", datasource("income_vs_expense_trend", ["month"], ["net"]), {
        w: 6,
        h: 4,
      }),
      widget(
        "pie",
        "Spending composition",
        datasource("top_categories_by_spend", ["category"], ["expense"]),
        { w: 6, h: 4 },
      ),
      widget(
        "line",
        "Net worth trajectory",
        datasource("net_worth_history", ["month"], ["net_worth"]),
        { w: 6, h: 4 },
      ),
      widget("kpi", "Net result", datasource("income_vs_expense_trend", ["month"], ["net"]), {
        w: 3,
        h: 2,
      }),
      widget(
        "table",
        "Counterparties",
        datasource("top_merchants_by_volume", ["merchant"], ["amount", "transaction_count"]),
        { w: 12, h: 4 },
      ),
    ],
  ),
  preset(
    "investment_allocation",
    "Investment allocation",
    "The split across accounts and kinds, with the share per holding.",
    [
      widget(
        "pie",
        "Allocation by kind",
        datasource("investment_value_history", ["investment_kind"], ["value_eur"]),
        { w: 12, h: 5 },
      ),
      widget(
        "table",
        "Per holding",
        datasource("investment_value_history", ["investment"], ["value_eur", "position_count"]),
        // A table is always a full row (her r.34; `footprintOf` forces 12): the number says so now.
        { w: 12, h: 4 },
      ),
      widget(
        "line",
        "Value over time",
        datasource("investment_value_history", ["month"], ["value_eur"]),
        { w: 6, h: 4 },
      ),
      widget(
        "kpi",
        "Invested value",
        datasource("investment_value_history", ["month"], ["value_eur"]),
        { w: 3, h: 2 },
      ),
    ],
  ),
  preset(
    "subscriptions",
    "Subscriptions",
    "Every recurring subscription, what it costs a year, and how the rhythms divide.",
    [
      widget(
        "table",
        "Every subscription",
        datasource("subscriptions", ["item"], ["monthly_equivalent", "annual_cost", "occurrences"]),
        { w: 12, h: 5 },
        { totalRow: true },
      ),
      widget(
        "pie",
        "By rhythm",
        /* HER "donut per soort". The soort of a subscription IS its cadence — monthly, quarterly,
           yearly — which the detector already establishes from the intervals between bookings. A
           second classification would be a second opinion about the same fact. */
        datasource("subscriptions", ["cadence"], ["annual_cost"]),
        { w: 6, h: 4 },
      ),
      widget(
        "kpi",
        "Annual total",
        datasource("subscriptions", ["item"], ["annual_cost"]),
        { w: 6, h: 4 },
        { subtitle: "across every detected subscription" },
      ),
    ],
  ),
  preset(
    "wealth_by_year",
    "Wealth by year",
    "The multi-year trajectory, with what it is made of.",
    [
      widget(
        "line",
        "Net worth over the years",
        datasource("net_worth_history", ["month"], ["net_worth"]),
        { w: 12, h: 5 },
      ),
      /* HER BLOCK HERE IS A STACKED BAR OF CONTRIBUTIONS AGAINST RETURN, and this app has no
         contribution figure at all — nothing records what was PUT IN as opposed to what it became.
         A stacked bar of two series we do have would carry her label over someone else's numbers,
         so the row is the series itself and the composition beside it, and the missing split is
         logged rather than approximated. */
      // A table is always a full row (her r.34; `footprintOf` forces 12): the number says so now.
      widget("table", "Per period", datasource("net_worth_history", ["month"], ["net_worth"]), {
        w: 12,
        h: 4,
      }),
      widget("pie", "What it is made of", datasource("balance_statement", ["line"], ["amount"]), {
        w: 6,
        h: 4,
      }),
      widget("kpi", "Net worth now", datasource("net_worth_history", ["month"], ["net_worth"]), {
        w: 3,
        h: 2,
      }),
    ],
  ),
];

/* ─────────────────────────────────────────────────────────────────────────────────────────────
   THE GALLERY PROBE (#688, her `3f`)

   Her card carries the reader's OWN figures instead of dashes. Measured, the number she drew on it
   does not exist: four of the fourteen presets lead with a `kpi` and carry one figure; the other
   ten lead with a sankey, statement, line, radar, table, area or scatter, which carry a series. To
   put a single amount on those ten, someone would have to decide which figure "represents" a
   template — fourteen unwritten definitions, which is exactly where the €20,000 came from (#642).

   So the row shows the template's LEADING BLOCK, small, drawn from real data by the same renderer
   the canvas and the page use. No new figure, no new definition.

   ONE REQUEST FOR ALL OF THEM. Resolving every block of every template would be 82 datasource
   queries on opening; resolving the leading block of each is fourteen, and those fourteen fit in a
   single config the planner answers in one pass. The ids are prefixed so the answers can be handed
   back to the right rows and can never be mistaken for a widget the reader put on a canvas.
   ───────────────────────────────────────────────────────────────────────────────────────────── */

/**
 * HER FOUR CHIPS NEED A FOURTH FIELD, and it is derived rather than declared (§2 of
 * `besluiten/ANTWOORD-plek-en-filter.md`, unread here until tonight): "Boven de lijst staan nu vier
 * chips: Alles · Kasstroom · Vermogen · Uitgaven — dezelfde vier bereiken die de sjablonen zelf al
 * dragen in hun label, dus er komt geen nieuwe indeling bij."
 *
 * DERIVED, because a hand-written table would have to be kept in step with fourteen presets AND
 * would say nothing about a report the reader saved. This counts the datasources a template reads
 * and takes the family that owns most of them; a tie falls to cashflow, which is what a mixed
 * report mostly is. So a saved template answers the chips on the same evidence a shipped one does.
 *
 * WHAT IT MEASURES ABOUT OUR SET, and it is worth saying rather than tuning away: her fourteen
 * split 5 cashflow / 4 wealth / 5 spending. Ours split 9 / 2 / 3, because nine of our fourteen open
 * on a cashflow trend. That is not a flaw in the derivation — it is the template set differing from
 * hers, which `spec/sjablonen-14.md` is the fix for.
 */
export type TemplateScope = "cashflow" | "wealth" | "spending";

const WEALTH_SOURCES = new Set<string>([
  "net_worth_history",
  "balance_statement",
  "investment_value_history",
]);

const SPENDING_SOURCES = new Set<string>([
  "top_categories_by_spend",
  "top_merchants_by_volume",
  "budget_vs_actual_envelope",
  /* Both were counted as cashflow, which put her `Vaste lasten` and `Abonnementen` — two templates
     she files under Uitgaven — on the wrong chip the moment the scope stopped being a vote. */
  "fixed_costs",
  "subscriptions",
]);

/**
 * WHAT A REPORT IS ABOUT — the LEADING BLOCK, not a vote of its datasources.
 *
 * This counted every block and took the majority, and her own table refutes that on her own
 * flagship: `Huishoudelijke cashflow` is filed under **Kasstroom**, and of its six blocks three read
 * a spending source (the category donut, the counterparty table, the payment-volume map), two read
 * cashflow and one reads net worth. A vote makes her cashflow report a spending report.
 *
 * It went unseen because the tally happened to land on `cashflow` while one block was grouped by
 * month; changing that block's dimension flipped the chip on the shelf, which is how a definition
 * that was wrong all along made itself visible.
 *
 * The lead block is what the report opens on and what her layout column names first — "geldstroom
 * (volle rij)", "lijn (volle rij)", "donut (volle rij)". It reproduces all twelve of her labels,
 * which `template-shelf.test.ts` asserts against her `spec/sjablonen-14.md` column rather than
 * against this function's own opinion.
 */
export function scopeOfConfig(config: ReportTemplateConfig): TemplateScope {
  const lead = leadWidgetOf(config);
  const key = lead?.datasource?.key ?? "";
  if (WEALTH_SOURCES.has(key)) return "wealth";
  if (SPENDING_SOURCES.has(key)) return "spending";
  return "cashflow";
}

/** @internal Test seam (#1560): the gallery tests build ids with it rather than retype it. */
export const GALLERY_WIDGET_PREFIX = "gallery__";

/** Bounded on purpose: a reader with fifty saved templates must not turn one request into fifty.
 *  @internal Test seam (#1560): the gallery tests import the cap rather than retype it. */
export const GALLERY_PROBE_LIMIT = 20;

/** The leading block of a template — the LAYOUT decides, because that is the order the reader sees
 *  and the widget array agrees with it only by convention. */
export function leadWidgetOf(config: ReportTemplateConfig): ReportTemplateWidget | undefined {
  const first = config.layout[0];
  return first ? config.widgets.find((item) => item.id === first.widgetId) : undefined;
}

/**
 * The probe, keyed on the QUESTION and not on the template.
 *
 * Keying it on the template id was wrong twice over, and both showed up as cost. Editing a builtin
 * FORKS it into a draft with a new id, so every first edit re-asked the whole gallery; and the
 * fourteen presets ask far fewer than fourteen distinct questions — four of them lead with the same
 * `income_vs_expense_trend`. Keyed on what the answer actually answers, a fork inherits its answer
 * for free and identical leading blocks are resolved once between them.
 */
export function galleryProbeConfig(
  entries: { id: string; config: ReportTemplateConfig }[],
  keyOf: (widget: ReportTemplateWidget) => string,
): ReportTemplateConfig {
  const widgets: ReportTemplateWidget[] = [];
  const layout: ReportTemplateLayoutItem[] = [];
  const seen = new Set<string>();
  for (const entry of entries.slice(0, GALLERY_PROBE_LIMIT)) {
    const widget = leadWidgetOf(entry.config);
    if (!widget) continue;
    const key = keyOf(widget);
    if (seen.has(key)) continue;
    seen.add(key);
    const id = `${GALLERY_WIDGET_PREFIX}${widgets.length}`;
    widgets.push({ ...widget, id });
    layout.push({ widgetId: id, x: 0, y: layout.length, w: 12, h: 3 });
  }
  return { layout, widgets };
}

/** True for an id this module minted, so a probe answer can never be taken for a canvas widget. */
export function isGalleryWidgetId(widgetId: string): boolean {
  return widgetId.startsWith(GALLERY_WIDGET_PREFIX);
}

/** What a gallery request IS: a window and a set of leading blocks.
 *
 * Extracted so the claim can be asserted. An answer is stamped with the window it was asked for and
 * the renderer refuses one stamped with another, so the probe has to re-ask when the window moves —
 * and a slower answer for a window the reader has left may not overwrite a newer one. Both of those
 * are this string being compared to itself.
 */
export function galleryAskId(
  fromDate: string,
  toDate: string,
  config: ReportTemplateConfig,
  keyOf: (widget: ReportTemplateWidget) => string,
): string {
  /* The QUESTIONS, not the widget ids: the ids are minted per request and would make every ask
     look new, which is the re-ask this keying exists to prevent. */
  return `${fromDate}|${toDate}|${config.widgets.map(keyOf).join("~")}`;
}
