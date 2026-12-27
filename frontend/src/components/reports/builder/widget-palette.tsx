"use client";

import type { ElementType } from "react";
import type { ReportWidgetType } from "@/lib/types";
import {
  Activity,
  BarChart3,
  ChartCandlestick,
  FileText,
  GitBranch,
  LineChart,
  ListChecks,
  PenLine,
  PieChart,
  Table2,
  Target,
} from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
): string {
  const value = t(key);
  return value === key ? fallback : value;
}

const WIDGETS: Array<{
  type: ReportWidgetType;
  label: string;
  description: string;
  icon: ElementType;
}> = [
  {
    type: "sankey",
    label: "Flow",
    description: "Visualize how money moves between categories.",
    icon: GitBranch,
  },
  {
    type: "line",
    label: "Line",
    description: "Track trends and momentum over time.",
    icon: LineChart,
  },
  {
    type: "bar",
    label: "Bar",
    description: "Compare periods or category totals side-by-side.",
    icon: BarChart3,
  },
  {
    type: "stacked_bar",
    label: "Stacked bar",
    description: "Compare composition per period in stacked columns.",
    icon: BarChart3,
  },
  {
    type: "pie",
    label: "Donut",
    description: "Show one-period composition and share.",
    icon: PieChart,
  },
  {
    type: "radar",
    label: "Radar",
    description: "Compare category profiles across multiple axes.",
    icon: ChartCandlestick,
  },
  {
    type: "table",
    label: "Table",
    description: "Display ranked rows for detailed comparisons.",
    icon: ListChecks,
  },
  {
    type: "kpi",
    label: "KPI",
    description: "Show one key number with compact context.",
    icon: Target,
  },
  {
    type: "scatter",
    label: "Scatter",
    description: "Explore correlation and outliers in points.",
    icon: LineChart,
  },
  {
    type: "sparkline",
    label: "Sparkline",
    description: "One series as a small line, with its range in words.",
    icon: Activity,
  },
  {
    type: "statement",
    label: "Statement",
    description: "A formal income statement (P&L) with period comparison.",
    icon: FileText,
  },
  /* #1668: the Insights table as a block (her answer to #1662, section 8). */
  {
    type: "years_table",
    label: "Where your money goes",
    description: "Each category per year, as on Insights, colored against its own row.",
    icon: Table2,
  },
];

/**
 * The twelfth, and it stands apart (§7, §22): "Toelichting staat apart onderaan, onder een
 * haarlijn en over de volle breedte: het is het enige blok dat geen gegevens leest."
 */
const NOTE = {
  type: "note" as const,
  label: "Note",
  description: "One paragraph in your own words, typed on the page.",
  icon: PenLine,
};

/**
 * Which of the twelve answer the rail's term. The palette draws them; the studio needs the count
 * for her §8 "nul treffers in beide" line, which one list cannot decide on its own.
 */
export function paletteMatches(
  query: string | undefined,
  t: (key: string, vars?: Record<string, string | number>) => string,
): { shown: typeof WIDGETS; noteMatches: boolean; count: number } {
  const term = (query ?? "").trim().toLowerCase();
  const shown = term
    ? WIDGETS.filter(({ type, label, description }) =>
        `${label} ${description} ${tr(t, `reports.builderUi.widgetType.${type}.label`, label)}`
          .toLowerCase()
          .includes(term),
      )
    : WIDGETS;
  const noteMatches =
    !term ||
    `${NOTE.label} ${NOTE.description} ${tr(t, "reports.builderUi.widgetType.note.label", NOTE.label)}`
      .toLowerCase()
      .includes(term);
  return { shown, noteMatches, count: shown.length + (noteMatches ? 1 : 0) };
}

export function WidgetPalette({
  onAdd,
  onPreview,
  flat,
  query,
  open = true,
  onToggle,
}: {
  onAdd: (type: ReportWidgetType) => void;
  /** HER "EN JE ZIET HET VOOR DE KLIK" (§1 of `besluiten/ANTWOORD-plek-en-filter.md`): hovering a
   *  block in the library draws the insert line on the paper. Raised here, drawn on the sheet —
   *  the palette knows a pointer is over a button and nothing about where a block would land. */
  onPreview?: (type: ReportWidgetType | null) => void;
  /** Drawn inside the one panel, so it brings no card of its own (her form answer, §4). */
  flat?: boolean;
  /** The rail's one search term (her §8) — the field lives above, in the template list. */
  query?: string;
  /** ONE LIST OPEN AT A TIME IN THE RAIL. Both headings stand with their counts whatever is open,
   *  which is what her §8 asks of them ("Nul treffers in één groep is zelf een uitkomst en blijft
   *  staan"); what folds is the rows. Thirteen blocks behind fourteen report rows meant a 4.134px
   *  scroll to reach the second heading. */
  open?: boolean;
  onToggle?: () => void;
}) {
  const t = useT();

  /* HER SECTION 8: "Zoekveld bovenaan, zoekt over sjablonen ÉN losse blokken". The field promised
     both in its placeholder and filtered only the templates, so searching "donut" emptied the list
     above and left all the blocks standing under it. A count that does not follow the term is
     a count about something else. */
  const { shown, noteMatches } = paletteMatches(query, t);

  return (
    <section className={flat ? "space-y-3" : "card space-y-3"}>
      {/* HER BUTTON IS ONE LINE: an 18x18 tile and a name, 38px tall, on a 9px radius.
          Measured against her drawing at 1440 — hers is 149.5x38, ours was 181.7x111.1, because we
          gave every button a two-line description AND its own "+ Toevoegen" row. Together they were
          52% of the button and 724px of the rail against her 263, which is most of why the palette
          crowds the template list off the screen.

          THE TOOLTIP IS GONE TOO, and that is the half this file got wrong the first time. It kept
          the sentence as `title=` and called that "not lost"; her ruling is explicit that it goes —
          "Naam-alleen. Geen uitlegzin, ook niet als tooltip of eerste-keer-melding — die vervalt."
          (`besluiten/ANTWOORD-bouwerscherm-buiten-je-brief.md` section 1, unread here until
          tonight.) The English strings stay as the search corpus below, which is the one job left
          for them.

          THE ORDER IS HERS, not ours, and it is addressable: a palette is read by position, so two
          orders are two palettes. Measured from her markup (`bouwerscherm vorm.dc.html:773-776`):
          Stroom, Lijn, Staaf, Gestapeld, Donut, Radar, Tabel, Kerncijfer, Spreiding, Sparkline,
          Meter, Overzicht. Until 12 September 2026 two of those had no type here and their slots
          were filled by the nearest thing this app draws (area, custom_kpi). Her §30 drew the
          Sparkline, and the same delivery took Meter out of the library ("Gauge vervalt op 3
          september, dus hij hoort er ook bij mij niet te staan") — so the Sparkline is real, the
          Meter slot is gone, and the two stand-ins left with their slots. Both TYPES remain: a
          report saved with an area or a custom kerncijfer draws exactly as it did. What a reader
          can no longer do is add one, and that is her count: eleven buttons and the note. */}
      {/* HER COUNT IS PART OF THE HEADING (§8): `LOSSE BLOKKEN · 12`. The note is one of the
          twelve and stands apart below; the number counts it. */}
      <header>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          data-library-section="blocks"
          className="label-micro-9 block w-full text-left"
        >
          {t("reports.builderUi.paletteTitle")} · {shown.length + (noteMatches ? 1 : 0)}
        </button>
      </header>
      {open ? (
        <>
          <div className="grid grid-cols-1 gap-[7px] sm:grid-cols-2">
            {shown.map(({ type, label, icon: Icon }) => (
              <button
                key={type}
                type="button"
                onClick={() => onAdd(type)}
                /* ADDRESSABLE BY WHAT IT IS, not by what it says. A test used to find this control by
               matching the trailing "Add" on its label — copy that her one-line button does not
               have — so a design ruling broke a test about the resolution loop, which is a
               different subject entirely. */
                data-add-widget={type}
                onMouseEnter={() => onPreview?.(type)}
                onMouseLeave={() => onPreview?.(null)}
                onFocus={() => onPreview?.(type)}
                onBlur={() => onPreview?.(null)}
                className={cn(
                  "flex items-center gap-[7px] rounded-input border border-border bg-bg-surface px-[9px] py-2 text-left transition-colors",
                  /* HER TILE HOVER: `background:var(--ctl-bg-hover);border-color:var(--c-border-strong)`.
               Ours reached for the accent at 35%, which is the near-black ink diluted — a
               different colour from the one her whole hover language uses for a raised edge. */
                  "hover:border-border-strong hover:bg-bg-tint",
                )}
              >
                <span className="inline-flex h-[18px] w-[18px] flex-none items-center justify-center rounded-[5px] bg-bg-elevated text-text-muted">
                  <Icon size={12} />
                </span>
                <span className="truncate text-caption text-text-primary">
                  {tr(t, `reports.builderUi.widgetType.${type}.label`, label)}
                </span>
              </button>
            ))}
          </div>

          {/* THE TWELFTH, APART (§7 · §22). Under a hairline, over the full width, and with no
          explanatory sentence and no "+ Toevoegen" line of its own — her §7 forbids both. What the
          separation says is the whole point: every button above fetches figures, this one does not. */}
          {/* AND IT FOLLOWS THE SEARCH TERM like the eleven above it: the heading's count did,
              and the button did not, so "spark" counted one block and showed two. */}
          {noteMatches ? (
            <div className="pt-[7px]">
              <div className="mb-[7px] h-px bg-border-soft" />
              <button
                type="button"
                onClick={() => onAdd(NOTE.type)}
                data-add-widget={NOTE.type}
                onMouseEnter={() => onPreview?.(NOTE.type)}
                onMouseLeave={() => onPreview?.(null)}
                onFocus={() => onPreview?.(NOTE.type)}
                onBlur={() => onPreview?.(null)}
                className={cn(
                  "flex w-full items-center gap-[7px] rounded-input border border-border bg-bg-surface px-[9px] py-2 text-left transition-colors",
                  /* HER TILE HOVER: `background:var(--ctl-bg-hover);border-color:var(--c-border-strong)`.
               Ours reached for the accent at 35%, which is the near-black ink diluted — a
               different colour from the one her whole hover language uses for a raised edge. */
                  "hover:border-border-strong hover:bg-bg-tint",
                )}
              >
                <span className="inline-flex h-[18px] w-[18px] flex-none items-center justify-center rounded-[5px] bg-bg-elevated text-text-muted">
                  <NOTE.icon size={12} />
                </span>
                <span className="truncate text-caption text-text-primary">
                  {tr(t, `reports.builderUi.widgetType.note.label`, NOTE.label)}
                </span>
              </button>
            </div>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
