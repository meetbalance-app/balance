"use client";

import {
  DndContext,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  horizontalListSortingStrategy,
  rectSortingStrategy,
  useSortable,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { GripVertical, Trash2 } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  XAxis,
  YAxis,
} from "recharts";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import { GeneratedWidgetVisualization } from "./report-print-document";
import type { DatasetRow } from "./report-print-document";
import { ScopeChip } from "./scope-chip";
import { carriesScopeWord, coveredAccounts } from "./cover-scope";
import { ReportNoteBlock } from "./report-note-block";
import {
  APPENDIX_CAPTION_HEIGHT,
  appendixEntriesOf,
  appendixLayoutOf,
  type AppendixEntry,
} from "./report-appendix";
import { BlockNotice, blockEmptySentence } from "./report-block-notice";
import { blockCaveats } from "./block-caveats";
import { blockPrintsNotMeasured, owesTransferFootnote, roundingGap } from "./block-footnotes";
/* `answers` and not merely `!stale`: an UNSTAMPED payload — an archived run from before the scope
   existed — has no question at all, and a chip reading "not a transaction figure" there would be a
   claim about a payload that makes none. */
import { widgetAnswerState, type ResolvedPeriod } from "./resolution-scope";
import { type HiddenContent, measureHiddenContent } from "./overflow-rows";
import { dataFromSentence, datasetSpan, spanDeviates, spanLabel } from "./block-span";
import { useReportShortcuts } from "./use-report-shortcuts";
import { chipUnderPointer, type PageTarget } from "./page-moves";

/** The block shapes that CONTINUE rather than move whole when they do not fit (her §5). */
const CONTINUABLE = new Set<string>(["table", "statement"]);
import { C, withAlpha } from "@/lib/colors";
import { cn, formatEur, formatPaperPeriod, formatPaperPeriodShort } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { BrandLockup } from "@/components/ui/brand-lockup";
import { previousPeriodOf } from "@/lib/previous-period";
import { localizePresetText } from "./template-presets";
import {
  PAPER,
  PAPER_MARGIN,
  headHeightOf,
  RUNNING_HEAD_HEIGHT,
  FOOTER_BOTTOM,
  HEAD_GAP,
  ZOOM_STEPS,
  fitZoom,
  paginateFittedToRows,
  pagesOf,
  BLOCK_FOOTNOTE_HEIGHT,
  ROW_GAP,
  ROW_HEIGHT,
  type PaperPage,
  type PaperSize,
} from "./report-paper";

const MINI_SERIES = [
  { name: "Jan", a: 1200, b: 900, c: 300 },
  { name: "Feb", a: 1400, b: 980, c: 420 },
  { name: "Mar", a: 1600, b: 1050, c: 550 },
  { name: "Apr", a: 1500, b: 1100, c: 400 },
];

const PIE_SERIES = [
  { name: "Housing", value: 42, color: C.accent },
  { name: "Food", value: 28, color: C.income },
  { name: "Transport", value: 18, color: C.transfer },
  { name: "Other", value: 12, color: C.muted },
];

function WidgetVisualPreview({ type }: { type: string }) {
  const t = useT();

  if (type === "line") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={MINI_SERIES}>
          <Line type="monotone" dataKey="c" stroke={C.accent} strokeWidth={2.5} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    );
  }

  if (type === "bar") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={MINI_SERIES}>
          <Bar dataKey="a" fill={C.accent} radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    );
  }

  if (type === "stacked_bar") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={MINI_SERIES}>
          <Bar dataKey="a" stackId="s" fill={C.accent} radius={[2, 2, 0, 0]} />
          <Bar dataKey="b" stackId="s" fill={C.transfer} radius={[2, 2, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    );
  }

  if (type === "pie") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={PIE_SERIES}
            dataKey="value"
            innerRadius={20}
            outerRadius={38}
            paddingAngle={2}
            startAngle={90}
            endAngle={-270}
          >
            {PIE_SERIES.map((item) => (
              <Cell key={item.name} fill={item.color} />
            ))}
          </Pie>
        </PieChart>
      </ResponsiveContainer>
    );
  }

  if (type === "sankey") {
    /* NOT A SANKEY — THE SHAPE THIS BLOCK ACTUALLY DRAWS.
       Three crossing ribbons between two stiles stood here: a small sankey, and the last one left
       anywhere in the app. The owner's ruling is weeks old and unambiguous — *"op papier is het
       een wirwar en de geldstroomvorm vervangt hem"* — and both real surfaces have drawn her
       money-flow bar since `surface="paper"` went in below. Only this placeholder, which is what a
       flow block looks like for the second before its figures arrive, still promised the tangle.
       So it promises the bar: one length divided into its branches, with the steles under it. */
    return (
      <div className="flex h-full w-full items-center justify-center rounded-input bg-bg-tint p-2">
        <svg
          viewBox="0 0 60 34"
          preserveAspectRatio="xMidYMid meet"
          className="h-full max-h-[72px] w-full"
          aria-hidden="true"
        >
          <rect x="3" y="9" width="30" height="7" rx="1.5" fill={C.expense} fillOpacity="0.55" />
          <rect x="34" y="9" width="14" height="7" rx="1.5" fill={C.accent} fillOpacity="0.5" />
          <rect x="49" y="9" width="8" height="7" rx="1.5" fill={C.income} fillOpacity="0.6" />
          <rect x="3" y="20" width="14" height="3" rx="1.5" fill={C.expense} fillOpacity="0.3" />
          <rect x="19" y="20" width="9" height="3" rx="1.5" fill={C.expense} fillOpacity="0.3" />
          <rect x="30" y="20" width="6" height="3" rx="1.5" fill={C.accent} fillOpacity="0.3" />
          <rect x="3" y="27" width="24" height="2" rx="1" fill={C.accent} fillOpacity="0.18" />
        </svg>
      </div>
    );
  }

  if (type === "statement") {
    return (
      <div className="flex h-full w-full flex-col justify-center gap-1.5 rounded-input border border-border-soft bg-bg-tint px-3 py-2">
        {[0.62, 0.48, 0.56].map((w, i) => (
          <div key={i} className="flex items-center justify-between gap-2">
            <div
              className="h-1.5 rounded"
              style={{ width: `${w * 100}%`, background: withAlpha(C.muted, 0.55) }}
            />
            <div className="h-1.5 w-6 rounded" style={{ background: withAlpha(C.accent, 0.6) }} />
          </div>
        ))}
        <div className="mt-0.5 flex items-center justify-between gap-2 border-t border-border-soft pt-1.5">
          <div
            className="h-1.5 w-10 rounded"
            style={{ background: withAlpha(C.borderStrong, 0.9) }}
          />
          <div className="h-1.5 w-6 rounded" style={{ background: C.income }} />
        </div>
      </div>
    );
  }

  if (type === "scatter") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke={withAlpha(C.borderStrong, 0.9)} />
          <XAxis type="number" dataKey="a" hide />
          <YAxis type="number" dataKey="c" hide />
          <Scatter data={MINI_SERIES} fill={C.accent} />
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  if (type === "radar") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <RadarChart data={MINI_SERIES}>
          <PolarGrid gridType="polygon" stroke={withAlpha(C.borderStrong, 0.9)} />
          <PolarAngleAxis dataKey="name" tick={false} />
          <Radar
            dataKey="a"
            stroke={C.accent}
            fill={withAlpha(C.accent, 0.35)}
            fillOpacity={0.45}
          />
        </RadarChart>
      </ResponsiveContainer>
    );
  }

  if (type === "sparkline") {
    /* HER §30, before the figures arrive: the shape of the block and nothing that claims a value.
       No fill, no dot on a placeholder — a dot marks the LAST POINT, and there is none yet. */
    return (
      <div className="flex h-full w-full flex-col justify-center px-1">
        <p className="num font-serif text-[23px] leading-[1.1] text-text-muted">{"— —"}</p>
        <svg
          viewBox="0 0 120 30"
          preserveAspectRatio="none"
          aria-hidden
          className="mt-[7px] block h-[30px] w-full overflow-visible"
        >
          <polyline
            points="0,24 22,21 44,25 65,16 87,13 109,9 120,4"
            fill="none"
            stroke={C.transfer}
            strokeWidth={1.6}
            strokeLinejoin="round"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
      </div>
    );
  }

  if (type === "years_table") {
    /* #1668, before the figures arrive: rows of cells under a row of year heads, and nothing that
       claims a value — no digit and no colour step, which only the planner's answer may set. */
    return (
      <div className="flex h-full w-full flex-col gap-[3px] overflow-hidden px-1 py-1">
        {Array.from({ length: 6 }, (_, row) => (
          <div key={row} className="grid grid-cols-[2fr_repeat(6,1fr)] gap-[3px]">
            <span className="h-[10px] rounded-[3px] bg-text-primary/[0.08]" />
            {Array.from({ length: 6 }, (_, col) => (
              <span
                key={col}
                className={cn("h-[10px] rounded-[3px]", row === 0 ? "" : "bg-text-primary/[0.05]")}
              />
            ))}
          </div>
        ))}
      </div>
    );
  }

  if (type === "kpi") {
    return (
      <div className="flex h-full w-full flex-col justify-center rounded-input border border-border-soft bg-bg-tint px-3 py-2">
        <p className="label-micro">{t("reports.hero.net")}</p>
        <p className="text-xl text-text-primary">{"— —"}</p>
        <p className="text-[10.5px] text-income">{`+— % ${t("kpi.vsLastPeriod")}`}</p>
      </div>
    );
  }

  if (type === "custom_kpi") {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center rounded-input border border-border-soft bg-bg-tint px-3 py-2">
        <p className="label-micro">{t("reports.builderUi.customKpiPreview")}</p>
        <p className="text-2xl text-accent">{"—"}</p>
      </div>
    );
  }

  if (type === "table") {
    return (
      <div className="h-full w-full overflow-hidden rounded-input border border-border bg-bg-surface text-[10.5px]">
        <div className="grid grid-cols-[2fr_1fr] border-b border-border bg-bg-tint px-2 py-1 font-medium text-text-secondary">
          <span>{t("reports.builderUi.tableCounterparty")}</span>
          <span className="text-right">{t("reports.builderUi.tableAmount")}</span>
        </div>
        <div className="grid grid-cols-[2fr_1fr] px-2 py-1 text-text-secondary">
          <span>{t("categoryNames.cat_groceries")}</span>
          <span className="text-right">{"—"}</span>
        </div>
        <div className="grid grid-cols-[2fr_1fr] bg-bg-tint px-2 py-1 text-text-secondary">
          <span>{t("categoryNames.cat_energy")}</span>
          <span className="text-right">{"—"}</span>
        </div>
        <div className="grid grid-cols-[2fr_1fr] px-2 py-1 text-text-secondary">
          <span>{t("categoryNames.cat_transport")}</span>
          <span className="text-right">{"—"}</span>
        </div>
      </div>
    );
  }

  if (type === "area") {
    return (
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={MINI_SERIES}>
          <Area type="monotone" dataKey="a" stroke={C.accent} fill={withAlpha(C.accent, 0.25)} />
        </AreaChart>
      </ResponsiveContainer>
    );
  }

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={MINI_SERIES}>
        <Area type="monotone" dataKey="a" stroke={C.accent} fill={withAlpha(C.accent, 0.25)} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

function SortableCanvasCard({
  widgetId,
  title,
  widgetType,
  window: rowWindow,
  continued,
  isLast,
  continuedFrom,
  continuesOn,
  widget,
  resolved,
  period,
  w,
  h,
  selected,
  isLead,
  carriesScope,
  onSelect,
  onDelete,
  onNoteChange,
  onDrilldown,
  warning,
  headMin,
  onHeadHeight,
  updating,
}: {
  widgetId: string;
  title: string;
  widgetType: string;
  /** Which rows of the dataset this sheet's window of a split table draws (her §5). */
  window?: { from: number; to: number };
  /** This window continues a table that began on an earlier sheet. */
  continued?: boolean;
  /** This window closes the table — the only one that carries its total row. */
  isLast?: boolean;
  /** The printed page the table continues from, and the one it goes on to (her b4: "vervolg van
      pagina n" in the head, "Wordt vervolgd op pagina n" at the foot). */
  continuedFrom?: number | null;
  continuesOn?: number | null;
  widget?: ReportTemplateWidget;
  resolved?: ReportResolvedWidget;
  period: { fromDate: string; toDate: string } | null;
  w: number;
  h: number;
  selected: boolean;
  /** The first block on a page is the head block (17px); the rest are support blocks (14,5px). */
  /** Whether this block introduces its scope on THIS sheet — her A8, computed by `carriesScopeWord`. */
  carriesScope?: boolean;
  isLead: boolean;
  onSelect: (additive: boolean) => void;
  onDelete: () => void;
  /** Only a note has one: it is the single block whose content is typed rather than fetched. */
  onNoteChange?: (next: string) => void;
  /** Clicking a figure opens the transactions behind it. Absent while nothing is resolved. */
  onDrilldown?: (row: DatasetRow) => void;
  /** Why this block drew nothing, when the planner said so. Takes the chart's place. */
  warning?: string;
  /* ONE HAIRLINE PER ROW. Two blocks beside each other had their heads at different heights
     whenever one title wrapped or carried its own period or the "gegevens vanaf" line, so their
     hairlines began on two different lines; hers stand on the same y. A floor rather than a fixed
     height: the tallest head in the row sets it, so nothing is ever clipped. */
  headMin?: number;
  /** `Bijwerken` in flight (§19): the body shimmers, the head and the hairline stay. */
  updating?: boolean;
  /** What this block's head needs, so the row can take the largest. */
  onHeadHeight?: (widgetId: string, px: number) => void;
}) {
  const t = useT();
  /* MEASURED, NOT DERIVED. How much fits depends on the rendered content and on a slot height the
     reader drags, so nothing in the data can answer it — it needs the box. Re-measured whenever the
     box or its content changes size, which is exactly what a resize drag does. */
  const answers = Boolean(
    resolved && widget && widgetAnswerState(widget, resolved, period) === "answers",
  );
  const isNote = widget?.type === "note";
  const noteHeadingOn = Boolean(widget?.style?.showHeading);
  /* ONLY WHEN THE BLOCK ANSWERS. A refused or stale payload's rows describe some other question,
     and a period read off them would date the block to a window it is not showing. */
  const span = answers ? datasetSpan(resolved?.dataset ?? []) : null;
  /* NOT ON A SPARKLINE. Its window deviates by design (her §30: "de periode geeft het eindpunt,
     de terugblik de lengte") and the block prints that range itself, under the line, as the first
     of its two axis lines. Beside the title it would stand twice. */
  const ownSpan = widgetType !== "sparkline" && spanDeviates(span, period) ? span : null;
  const dataFrom = dataFromSentence(resolved, t);
  // What the block could not measure (#2008), unless its rows answer some other question.
  const caveats =
    resolved && widget && widgetAnswerState(widget, resolved, period) !== "stale"
      ? blockCaveats(resolved, t)
      : [];
  const bodyRef = useRef<HTMLDivElement>(null);
  /* THE HEAD'S OWN HEIGHT, measured on the inner box rather than on the one carrying the floor —
     a `min-height` read back as a measurement is a loop that settles on the largest number it has
     ever seen. */
  const headRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = headRef.current;
    if (!box || !onHeadHeight) return;
    const read = () => onHeadHeight(widgetId, Math.round(box.getBoundingClientRect().height));
    read();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, [widgetId, onHeadHeight]);
  /* THE WINDOW IS APPLIED HERE, not in the renderer — which is why the printed document needed no
     change for any of this. A window is a resolved answer with fewer rows in it, and everything
     downstream already draws exactly the rows it is given.

     TWO FIGURES MOVE WITH IT. `total_rows` is what the DATASOURCE had before its own row limit cut
     it, and the line about that ("19 overige tegenpartijen — € 30.017,82") belongs on the window
     that closes the table, not on every one of them; so each window claims its own length and the
     last one also carries whatever the datasource withheld. And the total row is hers, on the
     continuation: "de totaalregel op het vervolg". */
  const windowResolved =
    rowWindow && resolved?.dataset
      ? {
          ...resolved,
          dataset: resolved.dataset.slice(rowWindow.from, rowWindow.to),
          /* AND THE WHOLE, so a figure column is as wide on this window as on every other one
             (her §5, `whole_dataset` in types.ts). */
          whole_dataset: resolved.dataset,
          total_rows:
            rowWindow.to -
            rowWindow.from +
            (isLast ? Math.max(0, (resolved.total_rows ?? 0) - resolved.dataset.length) : 0),
        }
      : resolved;
  const windowWidget =
    rowWindow && !isLast && widget?.style?.totalRow
      ? { ...widget, style: { ...widget.style, totalRow: false } }
      : widget;

  /* HER §26.2 FOOTNOTE, decided from the block's own answer. `windowResolved` rather than
     `resolved`, so a split table's middle window — which draws a slice and therefore cannot
     reconcile to the whole — is refused by `roundingGap`'s own second rule rather than by a
     condition written twice. */
  const footnote = roundingGap(
    windowResolved,
    (windowResolved?.dataset ?? []) as Array<Record<string, unknown>>,
    widget?.datasource?.metrics?.[0],
  );
  /* HER F13 LINE, decided from what THIS card draws: a window of a split statement without a
     hole in it carries no line, whatever the other windows print. The room for it is reserved on
     the sheet from the whole answer (`extraOf` below), so the line never lands on the footer; a
     window that turns out not to need it leaves 22px of air, which nobody can see. */
  const dashLegend = widget ? blockPrintsNotMeasured(widget, windowResolved, period) : false;
  /* HER §26.1 LINE, decided from the block's own settings and nothing else — the same call the
     mailed route makes under its statement, so the sheet stays a preview of that page. It reads
     no answer, so every window of a split statement carries it, and the reservation below
     (`extraOf`) cannot disagree with the drawing. */
  const transferNote = widget ? owesTransferFootnote(widget) : false;
  /* THE FOOT OF A BROKEN PART names the page the table goes on to (her b4) — one more line,
     which `report-paper.ts` kept room for when it cut the window. */
  const continuesLine = Boolean(rowWindow && !isLast && continuesOn);
  const footnoteHeight =
    (transferNote ? BLOCK_FOOTNOTE_HEIGHT : 0) +
    (footnote ? BLOCK_FOOTNOTE_HEIGHT : 0) +
    (dashLegend ? BLOCK_FOOTNOTE_HEIGHT : 0) +
    (continuesLine ? BLOCK_FOOTNOTE_HEIGHT : 0);

  const [hidden, setHidden] = useState<HiddenContent>({ clipped: false, rows: null });
  useEffect(() => {
    const box = bodyRef.current;
    if (!box) return;
    const read = () => setHidden(measureHiddenContent(box));
    read();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(read);
    observer.observe(box);
    const child = box.firstElementChild;
    if (child) observer.observe(child);
    return () => observer.disconnect();
  }, [resolved, w, h]);

  /* A CONTINUATION IS NOT A SECOND BLOCK. Her §5 breaks a TABLE across sheets; the reader still
     has one block, drags it once and deletes it once. Registering the same id with dnd-kit twice
     would make the second registration win, so a continuation takes an id of its own and is not
     draggable — the window on the first sheet is the handle. */
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: continued ? `${widgetId}#${rowWindow?.from ?? 0}` : widgetId,
    disabled: continued,
  });

  const style: CSSProperties = {
    transform: CSS.Transform.toString(transform),
    transition,
    gridColumn: `span ${w} / span ${w}`,
    gridRow: `span ${h} / span ${h}`,
    /* THE CHOSEN BLOCK PAINTS OVER ITS NEIGHBOUR. It had to, while its controls stood in the
       sheet's margin past the block beside it (which comes LATER in the document and won at a tie
       of z-index 1): `elementFromPoint` at their centre returned the NEXT block — in the right
       place and unpressable. The controls stand top-left on the block since 19 September 2026
       and overlap nothing of a neighbour; the raise stays, because a chosen block's controls may
       still cross a neighbour's edge by a pixel at small zoom, and the drag paints above all. */
    zIndex: isDragging ? 20 : selected ? 10 : 1,
  };

  return (
    <article
      ref={setNodeRef}
      /* The block is addressable from outside. It has to be: the properties panel owes it a visible
         thread (her 3c), and a test that asks "what did THIS block draw" had no way to say which
         block it meant. */
      data-widget-id={widgetId}
      /* HER TREE (§25, T5): "`article` per blok, gelabeld met titel EN type". The element was
         already an article and carried no name at all, so a screen reader walking the sheet heard
         "article" six times over. The type is the half a title cannot supply: two blocks may
         legitimately share a name and never share a shape. */
      aria-label={`${localizePresetText(t, title)} \u00b7 ${t(`reports.builderUi.widgetType.${widgetType}.label` as never)}`}
      /* HER T3, WHICH WAS NOT TRUE: "elk blok is focusbaar en de focusring is de selectiering."
         Measured on the running builder — not one block on the sheet had a tab stop, so `Tab`
         walked past the entire report. The selection ring is already drawn from the same state, so
         a focus ring is not a second thing to design: `focus-visible` shows the ring selection
         shows, which is what her sentence says. */
      tabIndex={0}
      onFocus={() => onSelect(false)}
      style={style}
      /* THE MODIFIER TRAVELS WITH THE CLICK. A selection that reads the keyboard separately is a
         selection that can disagree with the gesture that made it. */
      onClick={(event) => onSelect(event.shiftKey || event.metaKey || event.ctrlKey)}
      className={cn(
        /* HER BLOCK HAS NO FRAME (§5): "Een blok is: titel (Newsreader), haarlijn, inhoud.
           Witruimte scheidt." What stood here was a rounded card with a border and a shadow on a
           page ground — three pieces of furniture on the one surface that is supposed to BE the
           printed page. On paper none of them exist, so on the sheet none of them may.

           THE FRAME COMES FROM THE INTERACTION, not from the styling: hover lays a tint over the
           block, selection a 2px ring. That is the whole of it. */
        /* HER NUMBERS, from the markup: `padding:12px; margin:0 -12px; border-radius:var(--r2)`,
           hover `background:var(--c-bg-tint)`, selected `box-shadow:0 0 0 2px var(--focus-ring)`.
           Three of the four were off here — radius 3, a 70% tint, and the ring in `--c-accent`,
           which is the near-black ink: a selected block read as a printed black frame on the
           sheet. And without the padding the tint hugged the text, so hovering a block looked like
           hovering a paragraph rather than picking up a thing. The radius is her --r2, 9: the
           drawing said 8 while it carried its own ladder, which her audit withdrew (A2). */
        "group relative -mx-[12px] rounded-[9px] p-[12px] transition-colors",
        selected ? SELECTED_ACCENT : "hover:bg-bg-tint",
      )}
    >
      {/* HER CONTROLS ARE NOT PRINTED (§5): "op het vel staat dus alleen wat er gedrukt wordt". */}
      {/* Bordered squares (her markup: 25x25 on --c-bg-surface inside a 1px --c-border at radius
          6), so they read as controls on the paper, not marks in it. */}
      <div
        data-paper-chrome
        /* ONE FIXED PLACE, TOP-LEFT ON THE BLOCK, on every window — her answer (stuk 2.1, option b)
           when the inspector covered the top-right grip at 1320px: *"linksboven op het blok staat de
           blokkop binnen de inhoud, en de twee knoppen zweven op de rand, zoals ze nu rechtsboven
           doen"*. Unconditional, because a rule that depends on the window's width *"is een regel
           die niemand onthoudt"*. The keys (`Delete`, the arrows) are the second way. */
        style={{ left: 6 }}
        className={cn(
          "absolute top-[12px] inline-flex flex-row gap-1.5 transition-opacity",
          /* AND IT IS THERE WHEN THE BLOCK IS CHOSEN, not only on hover: the owner's rule for this
             surface is "het is papier, geen hover, alles bereikbaar zonder muis". */
          selected
            ? "opacity-100"
            : "opacity-0 group-focus-within:opacity-100 group-hover:opacity-100",
        )}
      >
        <button
          type="button"
          /* HER HOVER, and it is the QUIETER of the two on purpose: `border-color:
             var(--c-border-strong)` and nothing else. Moving a block is reversible; the button
             beside it is not, and a pair that lights up identically tells the hand nothing. */
          className="inline-flex h-[26px] w-[26px] items-center justify-center rounded-[6px] border border-border bg-bg-surface text-text-muted transition-colors hover:border-border-strong"
          {...attributes}
          {...listeners}
          onClick={(event) => event.stopPropagation()}
          aria-label={t("common.widgetDragAria")}
          title={t("common.widgetDragAria")}
        >
          <GripVertical size={13} />
        </button>
        <button
          type="button"
          /* HER HOVER: "background:var(--c-warn-soft);color:var(--c-danger-text);border-color:
             var(--c-danger-text)". All three, because the point of it is that the destructive
             control announces itself under the hand — ours lit up exactly like the drag handle
             beside it, so the only thing separating "move this" from "delete this" was a 13px
             icon. Measured on 84 elements of the running builder: the two were the same colour. */
          className="inline-flex h-[26px] w-[26px] items-center justify-center rounded-[6px] border border-border bg-bg-surface text-text-muted transition-colors hover:border-danger hover:bg-warn-soft hover:text-danger"
          onClick={(event) => {
            event.stopPropagation();
            onDelete();
          }}
          aria-label={t("common.widgetDeleteAria")}
          title={t("common.widgetDeleteAria")}
        >
          <Trash2 size={13} />
        </button>
      </div>

      {/* TITLE, HAIRLINE, CONTENT — and the title is the serif, because on the sheet it is a
          heading in a document and not a label on a card. Head block 17px, support block 14,5px
          (§5); which one this is depends on where it sits, so the page decides and passes it in. */}
      {isNote && !noteHeadingOn ? (
        /* A NOTE WITH ITS HEADING OFF IS A CAPTION to the block above (§22) — no title, no
           hairline, nothing but the sentence. The chip stays: it is the one thing that says the
           sentence was written rather than counted, and a caption needs that more than a titled
           block does. */
        <div className="mb-[6px] flex items-center">
          <ScopeChip written />
        </div>
      ) : (
        <>
          <div style={headMin ? { minHeight: headMin } : undefined}>
            <div ref={headRef}>
              <header className="flex items-baseline justify-between gap-2">
                {/* IT WRAPS. Three items — title, own period, scope — do not fit on one line of a
                half-width block, and without this the title is the one that gives: measured, it
                collapsed to a single letter per line while the two beside it kept their width. */}
                <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
                  {/* IT WRAPS, IT DOES NOT CLIP (§26.5): "op papier wordt nooit afgekapt … afkappen
                  mag alleen waar dezelfde tekst elders voluit staat". A block title stands nowhere
                  else. The running head and the footer keep their ellipsis; page 1 carries those
                  titles complete. */}
                  {/* AND IT BREAKS A WORD RATHER THAN OVERLAPPING THE CHIP. Measured on :3010 right
                  after the ellipsis came off: "Uitgavensamenstelling" is one unbreakable word, so
                  the paragraph's min-content width stayed the width of that word and it painted
                  straight over the KASSTROOM beside it. `min-w-0` alone cannot shrink a box whose
                  content will not wrap. */}
                  <p
                    className={cn(
                      "min-w-0 break-words font-serif leading-tight text-text-primary",
                      isLead ? "text-[17px]" : "text-[14.5px]",
                    )}
                  >
                    {localizePresetText(t, title)}
                  </p>
                  {/* THE BLOCK'S OWN PERIOD, when it is not the report's (her
                  `ANTWOORD-blok-eigen-periode.md`): "Wijkt de periode af, dan staat die naast de
                  blokkop, gedempt, op dezelfde regel als de titel: `Vermogensverloop  K4 2024 – K3
                  2026`. Niet in het bijschrift onder de grafiek, want daar komt de lezer pas ná het
                  lezen van de vorm."

                  MEASURED, NOT DECLARED. There is no per-block period to read yet, so this reads
                  the span out of the rows the block was handed — which is how her net-worth line
                  deviates today without anyone having chosen anything: eight quarters under a head
                  promising one month. */}
                  {/* A SHEET HAS TO SAY WHAT IT IS. Her §5 asks for repeated column heads on a
                  continuation and stops there — and with only those, page 2 of `Tegenpartijen`
                  opened with a title, three column heads and `Netflix € 17,99`, which reads as a
                  complete little table whose largest counterparty is Netflix. On paper a page is
                  read on its own; that one said something false about a number. One muted word in
                  the slot the block's own period uses, so nothing new is invented on the sheet. */}
                  {continued ? (
                    <span
                      data-block-continued
                      className="flex-none whitespace-nowrap text-[10.5px] text-text-muted"
                    >
                      {continuedFrom
                        ? t("reports.builderUi.blockContinuedFrom", { page: continuedFrom })
                        : t("reports.builderUi.blockContinued")}
                    </span>
                  ) : null}
                  {ownSpan ? (
                    <span
                      data-block-span
                      className="flex-none whitespace-nowrap text-[10.5px] text-text-muted"
                    >
                      {spanLabel(ownSpan, t)}
                    </span>
                  ) : null}
                  {/* WHAT THIS BLOCK COUNTED, beside the title and readable without hovering (her 1f).
                  For a note it is what it was WRITTEN from, which is the same question. It may move
                  to its own line and wrap there, never widen the block (her answer of 24 September). */}
                  <span className="min-w-0 max-w-full">
                    {/* HER A8, READING (a), 4 September: the word stands once per scope PER SHEET,
                        and the sheet decides — so the carrier is computed where the sheets are
                        (`carriesScopeWord`) and handed down. A note is outside the rule: it reads
                        nothing, so it has no scope to inherit or to pass on, and carries
                        `Geschreven` on every sheet it appears on. */}
                    {isNote ? (
                      <ScopeChip written />
                    ) : answers && carriesScope ? (
                      <ScopeChip
                        scope={resolved?.question?.scope}
                        leftOut={resolved?.question?.left_out}
                      />
                    ) : null}
                  </span>
                </div>
              </header>
              {/* HER THIRD STATE (§26.3), UNDER the head — and under it means after the header, not
              beside its title. Measured on :3010 the first time it was drawn: inside the header it
              became the row's second flex item, so a half-width block squeezed "Vermogensverloop"
              to one letter per line and painted the sentence over the scope chip. A line that says
              a chart is honest must not be the thing that breaks it. */}
              {dataFrom ? (
                <p data-data-from className="mt-[3px] text-[10.5px] leading-[1.4] text-text-muted">
                  {dataFrom}
                </p>
              ) : null}
              {caveats.map((sentence) => (
                <p
                  key={sentence}
                  data-block-caveat
                  className="mt-[3px] text-[10.5px] leading-[1.4] text-text-muted"
                >
                  {sentence}
                </p>
              ))}
            </div>
          </div>
          <div className="mt-[7px] h-px bg-border-soft" />
        </>
      )}

      <div
        ref={bodyRef}
        className={cn(
          /* THE CONTAINER THE HALF-SHEET RULE MEASURES AGAINST. Her rule is that a drawing is never
             wider than half the page, and what decides is the width the block actually got — known
             to this box, not to the renderer, which draws the same widget here, in the PDF and in a
             74px shelf tile. See the container query in globals.css. */
          "report-block-body",
          "relative min-h-[80px] overflow-hidden",
          isNote && !noteHeadingOn ? "" : "mt-[10px]",
        )}
        /* THE FOOTNOTE UNDER IT TAKES ITS ROOM FROM HERE, not from the sheet. `h-[calc(100%-36px)]`
           was a class; it is a style now because the second term is a number this block computes.
           Without it a note drawn below the body would push the block over its own edge — the
           block is `overflow: hidden`, so nobody would see it happen. */
        style={
          isNote && !noteHeadingOn
            ? undefined
            : { height: `calc(100% - 36px - ${footnoteHeight}px)` }
        }
      >
        {/* HER §19, DURING `BIJWERKEN`: "de schittering over de bloklichamen, titels en assen
            blijven staan, het papier verspringt niet". The system's one waiting shimmer, laid over
            the body the block already has — the old figures stay underneath at their size, which is
            what keeps the paper still, and the head and hairline above are not covered. A note
            reads nothing and so has nothing to wait for. */}
        {updating && !isNote ? (
          <span
            aria-hidden="true"
            data-block-shimmer
            className="skeleton pointer-events-none absolute inset-0 opacity-60"
          />
        ) : null}
        {isNote ? (
          <ReportNoteBlock
            text={String(widget?.style?.text ?? "")}
            showHeading={noteHeadingOn}
            heading={title}
            onChange={onNoteChange}
          />
        ) : warning ? (
          /* THE REASON TAKES THE CHART'S PLACE (her ruling of 28 August): "er is niets anders in
             het blok om bij te zetten" — and it takes it in HER FRAME.

             WHAT THIS USED TO BE: the amber warning ink with a 5px amber dot beside it. Her §5
             rules that out in as many words — "Nooit een rood vlak of een waarschuwingsdriehoek:
             een niet-gekoppelde rekening is geen storing, het is een ontbrekende verbinding" —
             and it went unmeasured for a month because it only appears in a state nobody rendered.
             `BlockNotice` is her measured shell: the block's own two axis lines, one 11,5px
             sentence in the muted ink, centred.

             THE SENTENCE ITSELF IS STILL THE PLANNER'S, in English, and that is logged rather
             than invented here: her §5 gives the vocabulary for a source that cannot be reached,
             not for a datasource that is not implemented. */
          <div data-canvas-warning={widgetId} className="h-full">
            <BlockNotice sentence={warning} reason="settings" />
          </div>
        ) : resolved?.empty_reason && widgetType !== "table" ? (
          /* A BLOCK THAT DREW NOTHING, ANSWERED BEFORE THE RENDERER IS ASKED (§5, §23).
             `empty_reason` is only ever set on a block whose dataset came back empty, so nothing is
             short-circuited that would otherwise have drawn a figure — and the sentence is chosen
             from the reason the PLANNER gave rather than guessed from an empty array. An empty
             period is an answer; an unreachable source and an exclusion by the filter are refusals,
             and telling a reader the first when it was the second sends them to change the window.

             THE PRINTED DOCUMENT ANSWERS THE SAME QUESTION in `EmptyDatasetState`, which is in the
             money-guarded renderer and therefore arrives by its own route. Until it does, the sheet
             on screen carries her sentence and the PDF carries the older one — a stated gap, not a
             silent one.

             NOT A TABLE. Her §1 keeps a table's column heads standing "zodat te zien is wat er
             gestaan zou hebben", and the heads come from the question the renderer holds — so an
             empty table falls through to `GeneratedWidgetVisualization`, which draws them over
             the same sentence. */
          <BlockNotice
            reason={resolved.empty_reason}
            sentence={blockEmptySentence(resolved.empty_reason, t)}
          />
        ) : resolved && widget ? (
          <GeneratedWidgetVisualization
            widget={windowWidget ?? widget}
            resolved={windowResolved}
            period={period}
            /* THE CANVAS IS THE SHEET, so it asks for the sheet's shape (her
               `ANTWOORD-canvas-is-papier.md`, and her §13's promise that "wat je op het canvas
               ziet, is wat er in het bestand komt").

               MEASURED ON :3010 BEFORE THIS LINE EXISTED: the canvas drew the SCREEN sankey — a
               ribbon between two legend columns — while the PDF drew her money-flow bar with the
               own-accounts branch in the transfer tone. Two shapes for one block, and the promise
               the whole screen rests on was false for the one block she redrew by name. It also
               rounded a key figure to whole euros on the canvas and printed the cents, so a
               headline disagreed with the table under it depending on which one you looked at. */
            surface="paper"
            onDrilldown={onDrilldown}
          />
        ) : (
          <>
            <WidgetVisualPreview type={widgetType} />
            <p data-canvas-unresolved className="mt-1 text-[10.5px] text-text-muted">
              {t("reports.builderUi.canvasNotResolved")}
            </p>
          </>
        )}
      </div>
      {/* HER §26.1, ON THE SHEET. "In Overzicht staat een overboeking tussen eigen rekeningen er
          helemaal niet, met een voetnoot op het vel die dat zegt." The mailed route has said it
          under a statement since the sentence was written; the canvas — the export and the file
          since 2 September — said nothing, so a reader of the PDF saw a total that does not match
          what left the account and no line saying why. The flow says it beside the branch it
          draws (`data-flow-transfer-note`, inside the drawer); a statement has no branch to point
          at, so it stands here, under the block, before the two lines that read the answer. */}
      {transferNote ? (
        <p
          data-transfer-note
          style={{ height: BLOCK_FOOTNOTE_HEIGHT }}
          className="pt-[6px] text-[10.5px] leading-[1.45] text-text-muted"
        >
          {t("reports.builderUi.paper.transferFootnote")}
        </p>
      ) : null}
      {/* HER §26.2, ON THE PAPER: the footnote that says a total is not the sum of the figures above
          it (`roundingGap`) — three parts of 333,333… drawn as € 999,99 under € 1.000,00.

          IT ONLY EVER APPEARS WHEN IT IS TRUE. `roundingGap` returns null unless the block draws
          every row it has and the gap is the size a rounding gap can be — the same sentence under
          a table whose rows were CUT would reassure a reader about the one difference they should
          distrust. */}
      {footnote ? (
        <p
          data-rounding-note
          style={{ height: BLOCK_FOOTNOTE_HEIGHT }}
          className="pt-[6px] text-[10.5px] leading-[1.45] text-text-muted"
        >
          {t("reports.builderUi.paper.roundingNote", {
            shown: formatEur(footnote.shown, "exact"),
            difference: formatEur(footnote.difference, "exact"),
          })}
        </p>
      ) : null}
      {/* HER F13 (`rang1/formatters.md`): "Staat er op een oppervlak ten minste één kastlijntje,
          dan staat onderaan dat oppervlak één regel". The mark itself stays as quiet as it is —
          her rule forbids making it louder — and this line is what keeps a reader from taking it
          for a nought. ONCE PER BLOCK, never per cell, and gone the moment the block prints no
          mark: `blockPrintsNotMeasured` reads the same answer the drawer reads. The zero is
          formatted, not typed, because "€ 0,00" is spelled differently in twenty-two languages. */}
      {dashLegend ? (
        <p
          data-dash-legend
          style={{ height: BLOCK_FOOTNOTE_HEIGHT }}
          className="pt-[6px] text-[10.5px] leading-[1.45] text-text-muted"
        >
          {t("reports.builderUi.paper.dashLegend", { zero: formatEur(0, "exact") })}
        </p>
      ) : null}
      {/* HER b4 (`het vel op de pers`): "onderaan het afgebroken deel rechts: Wordt vervolgd op
          pagina 3". A page read on its own must say that its table is not whole here. */}
      {continuesLine ? (
        <p
          data-block-continues-on
          style={{ height: BLOCK_FOOTNOTE_HEIGHT }}
          className="pt-[6px] text-right text-[10.5px] leading-[1.45] text-text-muted"
        >
          {t("reports.builderUi.blockContinuesOn", { page: continuesOn ?? 0 })}
        </p>
      ) : null}
      {/* TWO OMISSIONS, TWO SENTENCES, NEVER ONE. "+N more" counts rows the DATASOURCE withheld;
          this counts rows that do not fit the block's footprint. They never share a line.

          THE REMEDY CLAUSE IS GONE, and that is a repair rather than a loss: it read "maak dit blok
          hoger" over a resize handle her §5 abolishes ("Formaat is geen bediening"). A sentence
          naming an action the reader can no longer take is worse than one that only states the
          fact. What replaces it is her §5 continuation — a table breaks between rows onto the next
          sheet — and until that is built the honest sentence is the fact alone. */}
      {/* ONLY ON A BLOCK THAT CAN CONTINUE, and her §5 is what decides which: "Een tabel breekt
          tussen rijen. Een donut, een lijn of een spreiding heeft geen rijen, en een halve grafiek
          is geen grafiek" — a chart that does not fit moves whole to the next sheet.

          MEASURED ON :3010 the moment the canvas started drawing the SHEET's shape: the printed
          money flow has a scrolling descendant, so `measureHiddenContent` reported it clipped and
          the block said "Niet alles past op dit blok" under a picture that was complete. A sentence
          about rows, on a shape that has none, about a thing that had not happened. */}
      {/* AND ONLY ON A BLOCK THAT HAS BEEN MEASURED: before the report is resolved the body holds a
          skeleton that overflows the provisional footprint, and a table with no rows would say
          "Niet alles past op dit blok". */}
      {hidden.clipped && resolved && CONTINUABLE.has(widget?.type ?? "") ? (
        <p
          data-canvas-clipped={hidden.rows ?? "unknown"}
          className="mt-1 truncate text-[10.5px] text-warn"
        >
          {hidden.rows == null
            ? t("reports.builderUi.canvasClipped")
            : t("reports.builderUi.canvasClippedRows", { count: hidden.rows })}
        </p>
      ) : null}
    </article>
  );
}

/**
 * THE SELECTION RING, defined once and used once.
 *
 * Not also on the panel: a 2px ring inside a panel with its own 1px border, one pixel apart, and her
 * drawing marks the thread by NAMING the block at the top of the panel instead. The value is hers:
 * `box-shadow: 0 0 0 2px var(--focus-ring)`, never the near-black ink of a printed frame.
 * @internal Test seam (#1560): the test pins its one use on the canvas and none in the panel.
 */
export const SELECTED_ACCENT = "ring-2 ring-focus-ring";

/**
 * WHERE THE BLOCK WOULD GO, drawn before the click (§1 of `besluiten/ANTWOORD-plek-en-filter.md`):
 * "En je ziet het vóór de klik. Zweven over een blok in de bibliotheek tekent de invoeglijn op het
 * papier, met 'Hier komt het blok'. Dezelfde lijn als bij slepen — één vormtaal voor 'hier komt
 * iets'."
 *
 * Measured from her markup (`bouwerscherm vorm.dc.html:552-557`): a 2px rule that takes the
 * remaining width, a 10.5px uppercase label at .06em in the muted ink at weight 600, and a second
 * 22px stub after it. It bleeds 12px into the margin on both sides, which is what makes it read as
 * a place on the sheet rather than a block on it.
 */
function InsertLine({ dropping = false, pages }: { dropping?: boolean; pages?: number }) {
  /* ONE SHAPE, TWO SENTENCES — hers. The add preview says "Hier komt het blok"; the same rule with
     the same 2px focus-ring line says "Hier neerzetten" while a block is being dragged. Two
     components would be two chances for them to drift apart. */
  const t = useT();
  return (
    <div
      data-insert-line
      data-paper-chrome
      aria-hidden
      className="col-span-12 -mx-3 flex items-center gap-[9px] self-center"
    >
      <span className="h-[2px] flex-1 rounded-[2px] bg-focus-ring" />
      {/* R28 CARRIES THE SIZE AND THE WEIGHT; her tracking overrides it, the way the printed
          kicker does. Hers is .06em against the system's .09em — three hundredths on a
          three-word label, and the class is what keeps it one label rather than a copy. */}
      <span className="label-micro whitespace-nowrap tracking-[0.06em] text-text-muted">
        {pages
          ? t("reports.builderUi.paper.pagesComeHere", { count: pages })
          : t(dropping ? "reports.builderUi.paper.dropHere" : "reports.builderUi.paper.insertHere")}
      </span>
      <span className="h-[2px] w-[22px] rounded-[2px] bg-focus-ring" />
    </div>
  );
}

/** The report head on page 1 (§4): kicker, title, description, and the line that dates it. */
function ReportHead({
  templateName,
  templateDescription,
  period,
  generatedAt,
  source,
  filterLine,
  comparedWith,
  accounts,
  onRename,
}: {
  templateName: string;
  templateDescription: string;
  /* THE REPORT IS NAMED WHERE ITS NAME IS PRINTED. Band 2 carried a 23px serif title and a full
     description, and the sheet printed both again a hand's width below — two headings of nearly
     the same size, so the screen had no single subject. The one on the paper stays, because that
     is the one that leaves the house; this makes it the editable one, which is also her §29's
     "ter plekke te hernoemen". Absent on the printed and archived copies, where nothing is
     editable. */
  onRename?: (field: "name" | "description", value: string) => void;
  period?: { fromDate: string; toDate: string } | null;
  generatedAt?: string | null;
  source?: string | null;
  /** `zonder Zakelijke rekening · zonder Vakantie` — composed where the names live (§23). */
  filterLine?: string | null;
  /** `juli 2026` — the window every comparing block was measured against (her §9), or null when
   *  the report's compare switch is off. Composed by the canvas from the report period. */
  comparedWith?: string | null;
  /**
   * WHICH ACCOUNTS EVERY FIGURE IN THIS REPORT WAS COUNTED OVER — her §23's place for it, and the
   * owner's decision of 2 September.
   *
   * It stood at the foot of the COVER, which her own ruling had already emptied of exactly this
   * species: "bron, omvang en valuta horen niet op het voorblad … een omslag die de inhoud
   * napraat, voegt niets toe". The claim itself has to stay — it is the only sentence saying what
   * the numbers cover — so it moves to where the report's other conditions are read, one line
   * under the period, above the rule.
   */
  accounts?: string[] | null;
}) {
  const t = useT();
  /* THE DESCRIPTION IS AS TALL AS ITS OWN TEXT, on the canvas as on the paper. A textarea cannot
     size itself, and the printed copy renders a `<p>` that can — so the two surfaces disagreed by
     a line whenever the description was short, which is the parity §13 exists to hold. */
  const descriptionRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const field = descriptionRef.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${field.scrollHeight}px`;
  }, [templateDescription]);
  return (
    /* AS TALL AS ITS CONTENT (the owner's third rule, and the reason the three bands are shared
       constants at all): a head with no slack draws its filter line below the space pagination
       reserved. `headHeightOf` is the one number, read here and reserved in `paginate`. */
    <header
      style={{
        height: headHeightOf({ filterLine: Boolean(filterLine), accounts: Boolean(accounts) }),
      }}
      className="flex flex-col justify-start"
    >
      {/* HER KICKER IS THE 10.5px RUNG AT .14em, not the 9px one. Measured against her sheet on
          31 August: `font-size:10.5px; letter-spacing:.14em`, which is wider tracking than any
          label on a screen carries — a printed eyebrow is allowed to be. */}
      <p className="label-micro tracking-[0.14em] text-text-muted">
        {t("reports.builderUi.paper.kicker")}
      </p>
      {onRename ? (
        /* A FIELD THAT LOOKS LIKE THE PRINTED LINE until you touch it: no border, no ground, the
           serif at its printed size. What is on the paper is what will be on the paper. */
        <input
          aria-label={t("reports.builderUi.templateNameLabel")}
          value={templateName}
          onChange={(event) => onRename("name", event.target.value)}
          /* THE FIELD'S GROUND IS WIDER THAN THE TEXT, AND THE TEXT STAYS ON THE RAIL. `px-1`
             gives the hover tint something to be, and without the matching negative margin it
             also moved the printed title 4px right of the kicker above it and the period line
             below it: four lines of one head on three different left edges, on the sheet whose
             whole promise is that it is the paper. */
          className="-mx-1 mt-[10px] w-[calc(100%+0.5rem)] rounded-[6px] border border-transparent bg-transparent px-1 font-serif text-[27px] leading-[1.15] text-text-primary transition-colors hover:bg-bg-tint focus:border-border focus:bg-bg-tint focus:outline-none"
        />
      ) : (
        <h1 className="mt-[10px] font-serif text-[27px] leading-[1.15] text-text-primary">
          {templateName}
        </h1>
      )}
      {/* IT WRAPS AT 460px, AND THAT IS WHY IT IS NOT AN `<input>`. Her paper sets the description
          `max-width:460px` and it runs to two lines under a 27px title. Ours was a full-width
          single-line field, so the canvas drew one long line where the print wraps — a parity
          break on the one surface whose whole promise is that it IS the paper. A textarea wraps
          exactly as the paragraph beside it does, at the same measure and the same leading. */}
      {onRename ? (
        <textarea
          ref={descriptionRef}
          aria-label={t("reports.builderUi.templateDescriptionLabel")}
          /* AS TALL AS WHAT IS IN IT, MEASURED (see `descriptionRef`). `rows={2}` was her paper's
             two lines written down as a constant, and a one-line description then left a 19px hole
             between the description and the period line — the same hole the note above this head
             says was closed, reopened by the one field that could not shrink. */
          rows={1}
          value={templateDescription}
          onChange={(event) => onRename("description", event.target.value)}
          className="-mx-1 mt-[6px] w-[calc(100%+0.5rem)] max-w-[calc(460px+0.5rem)] resize-none overflow-hidden rounded-[6px] border border-transparent bg-transparent px-1 text-[12.5px] leading-[1.5] text-text-secondary transition-colors hover:bg-bg-tint focus:border-border focus:bg-bg-tint focus:outline-none"
        />
      ) : templateDescription ? (
        <p className="mt-[6px] max-w-[460px] text-[12.5px] leading-[1.5] text-text-secondary">
          {templateDescription}
        </p>
      ) : null}
      {/* HER LINE, WHOLE: `Periode 1 – 29 augustus 2026 · vergeleken met juli 2026 · Bron: lokaal,
          bijgewerkt 27 aug 14:12`. The source belongs here rather than in the chrome: her section 2
          lists what the chrome carries and a source chip is not on it. */}
      {/* 8px UNDER THE DESCRIPTION, NOT `mt-auto`. The head is a fixed box, so pushing this line to
          its floor put every spare pixel in ONE gap in the middle of the head — measured against
          her sheet, a 22px hole between the description and the period line where she has 8. The
          slack belongs at the bottom, above the rule, where it reads as the head's own margin;
          that is what the `mt-auto` on the rule below does. */}
      <p
        className={cn(
          "mt-[8px] text-[11.5px] text-text-muted",
          /* The pair moves as one: without a filter the period line is the last thing above the
             rule and keeps its 16px; with one, that air belongs under the filter line instead. */
          filterLine ? "pb-[4px]" : "pb-[16px]",
        )}
      >
        {period
          ? `${t("reports.builderUi.paper.period")} ${formatPaperPeriod(period.fromDate, period.toDate)}`
          : null}
        {comparedWith
          ? ` · ${t("reports.builderUi.paper.comparedWith", { period: comparedWith })}`
          : null}
        {source ? ` · ${t("reports.builderUi.templateSourcePrefix")}: ${source}` : null}
        {generatedAt ? `, ${t("reports.builderUi.paper.updatedAt", { at: generatedAt })}` : null}
      </p>
      {/* HER FILTER LINE (§23): its OWN line under the period line, above the rule — and DARKER
          than the line above it. Measured off her drawing: the period line is muted and this one is
          the primary ink, with `Filter:` at weight 600. That is not decoration; the owner's ruling
          of 30 August is that the chosen filters stand as a line in the report head, ON PAPER, and
          a reader has to be able to find it without knowing it might be there.

          THE FULL LINE STANDS ONCE, on page 1. Every other page carries the word `gefilterd` in its
          footer — her "de volle regel één keer, het signaal overal". */}
      {filterLine ? (
        <p data-paper-filter-line className="pb-[16px] text-[11.5px] text-text-primary">
          <span className="font-semibold">{t("reports.builderUi.filter.paperLine")}</span>{" "}
          {filterLine}
        </p>
      ) : null}
      {/* THE ACCOUNTS EVERY FIGURE WAS COUNTED OVER (her §23) — moved off the cover on
          2 September. Same 10,5px label the sheet's other labels carry, the names on the line
          under it, and the whole thing above the rule with the report's other conditions rather
          than alone at the foot of a page nobody reads twice. */}
      {accounts ? (
        <div data-paper-accounts={accounts.length} className="pb-[16px]">
          <p className="label-micro text-text-muted">
            {t("reports.builderUi.paper.coverAccounts")}
          </p>
          <p className="mt-[6px] max-w-[460px] text-[11.5px] leading-[1.6] text-text-primary">
            {accounts.join(" · ")}
          </p>
        </div>
      ) : null}
      <div className="mt-auto h-px bg-border" />
    </header>
  );
}

/** From page 2 on (§4): title left, period right, hairline under. Page 1 carries the full head. */
function RunningHead({
  templateName,
  period,
}: {
  templateName: string;
  period?: { fromDate: string; toDate: string } | null;
}) {
  return (
    <header style={{ height: RUNNING_HEAD_HEIGHT }} className="flex flex-col justify-end">
      <div className="flex items-baseline justify-between gap-3 pb-[7px]">
        {/* THE ONE PLACE AN ELLIPSIS IS ALLOWED (§26.5): the same title stands complete on page 1. */}
        {/* MUTED, LIKE THE FOOTER. Measured against her sheet on 31 August: both her running-head
            spans are `--c-text-muted` and ours were `--c-text-secondary` — the running head read
            one step darker than the footer that answers the same question. */}
        <span className="min-w-0 truncate text-[10.5px] text-text-muted">{templateName}</span>
        <span className="flex-none text-[10.5px] text-text-muted">
          {period ? formatPaperPeriod(period.fromDate, period.toDate) : ""}
        </span>
      </div>
      {/* ONE STEP LIGHTER THAN THE REPORT HEAD'S. Measured on her sheet: the head's rule is
          --c-border and the running head's and the footer's are --c-border-soft. Ours drew all
          three at the head's weight, so a rule that only separates read as one that opens. */}
      <div className="h-px bg-border-soft" />
    </header>
  );
}

/** Every page (§4): `Balance · titel · periode` left, `n / totaal` right, hairline above. */
function PaperFooter({
  templateName,
  period,
  pageNumber,
  pageCount,
  filtered,
}: {
  templateName: string;
  period?: { fromDate: string; toDate: string } | null;
  pageNumber: number;
  pageCount: number;
  filtered?: boolean;
}) {
  const t = useT();
  return (
    /* HER FOOTER, TO HER OWN DECLARATION: `position:absolute; left:76px; right:76px; bottom:44px`
       with a 9px top padding over a hairline. It stands in the bottom MARGIN on all eighteen sheets
       she drew, which is why `contentHeightOf` no longer spends 34px of the content band on it —
       and why this box no longer carries a height of its own: hers is as tall as its one line. */
    <footer
      style={{ left: PAPER_MARGIN, right: PAPER_MARGIN, bottom: FOOTER_BOTTOM }}
      className="absolute flex flex-col justify-end"
    >
      <div className="h-px bg-border-soft" />
      <div className="flex items-baseline justify-between gap-3 pt-[9px]">
        <span className="min-w-0 truncate text-[10.5px] text-text-muted">
          {t("common.brandName")} · {templateName}
          {period ? ` · ${formatPaperPeriodShort(period.fromDate, period.toDate)}` : ""}
          {/* §23: the full filter line stands once, on page 1; the SIGNAL stands everywhere — and
              the signal is SET APART. Measured off her `rapportfilter` sheet: the footer runs at
              weight 400 in the muted ink and the word `gefilterd` alone takes weight 600 in the
              secondary one. Ours concatenated it into the same span, where a reader scanning a
              printed page for "did this count everything?" has nothing to catch. */}
          {filtered ? (
            <>
              {" · "}
              <span className="font-semibold text-text-secondary">
                {t("reports.builderUi.paper.filtered")}
              </span>
            </>
          ) : null}
        </span>
        <span className="flex-none tabular text-[10.5px] text-text-muted">
          {pageNumber} / {pageCount}
        </span>
      </div>
    </footer>
  );
}

/** The report's one rate footnote (her §1): the currencies without a rate, then those whose rate
 *  is out of date (#2008), each a line of its own. */
function PaperRateNotes({ estimate, stale }: { estimate: string[]; stale: string[] }) {
  const t = useT();
  return (
    <>
      {estimate.length > 0 ? (
        <p
          data-paper-fx-note={estimate.join(",")}
          className="pb-[10px] text-[10.5px] leading-[1.5] text-text-secondary"
        >
          {estimate.join(", ")} · {t("currency.fallbackRate")}
        </p>
      ) : null}
      {stale.length > 0 ? (
        <p
          data-paper-fx-stale={stale.join(",")}
          className="pb-[10px] text-[10.5px] leading-[1.5] text-text-secondary"
        >
          {stale.join(", ")} · {t("currency.staleRate")}
        </p>
      ) : null}
    </>
  );
}

/**
 * ONE APPENDIX ENTRY — the block's head over the block's own rows.
 *
 * IT IS NOT A SortableCanvasCard AND MUST NOT BE. An appendix entry cannot be dragged, selected,
 * resized or deleted: it is a reading of a block, not a block. What it borrows is the SHAPE — the
 * 14,5px serif title, the scope chip beside it, the hairline under the head, her `blockContinued`
 * word on a split — so an appendix sheet is the same paper as the sheets before it.
 */
function AppendixCard({
  entry,
  window: rowWindow,
  continued,
  continuedFrom,
  continuesOn,
  period,
  carriesScope,
}: {
  entry: AppendixEntry;
  window?: { from: number; to: number };
  continued?: boolean;
  /** Her b4 on these sheets too: the printed page this window comes from / goes on to. */
  continuedFrom?: number | null;
  continuesOn?: number | null;
  period: ResolvedPeriod | null;
  /** Whether this entry introduces its scope on THIS appendix sheet — her A8. */
  carriesScope?: boolean;
}) {
  const t = useT();
  const resolved = rowWindow
    ? {
        ...entry.resolved,
        dataset: (entry.resolved.dataset ?? []).slice(rowWindow.from, rowWindow.to),
        whole_dataset: entry.resolved.dataset ?? [],
        /* WHAT THE DATASOURCE HELD, CARRIED ONLY BY THE LAST WINDOW. The renderer turns the
           difference into its own line, and a middle window claiming it would print the same
           remainder on every sheet the entry runs to. */
        total_rows: rowWindow.to - rowWindow.from,
      }
    : entry.resolved;
  return (
    <article
      data-appendix-entry={entry.sourceWidgetId}
      /* `py` ONLY, AND THAT IS THE WHOLE POINT. `BLOCK_PADDING` is 24 — twelve above and twelve
         below — and a content block has no horizontal padding at all: its title, its column heads
         and the report head all start on the sheet's 76px margin. Measured on :3010 the first time
         these sheets were drawn: the three content sheets each had ONE left edge and every appendix
         sheet had two, 76 and 88, because this box had `p-[12px]`. One rail per sheet or the eye
         has nothing to read a column of digits against. */
      className="report-block-body flex h-full flex-col rounded-card py-[12px]"
    >
      <header className="flex min-w-0 flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
        {/* NOT `localizePresetText` HERE. An entry that stands for several blocks carries their
            titles joined, and a joined string matches no preset key — measured on :3010: two
            Dutch block titles came out of the merge as "Income vs expense per month · Total
            income". The parts are translated where they are read, one at a time, below. */}
        <p className="min-w-0 break-words font-serif text-[14.5px] leading-tight text-text-primary">
          {String(entry.widget.style?.title ?? "")}
        </p>
        {continued ? (
          <span
            data-block-continued
            className="flex-none whitespace-nowrap text-[10.5px] text-text-muted"
          >
            {continuedFrom
              ? t("reports.builderUi.blockContinuedFrom", { page: continuedFrom })
              : t("reports.builderUi.blockContinued")}
          </span>
        ) : null}
        <span className="min-w-0 max-w-full">
          {/* HER A8 ON THIS SHEET TOO — decided by `carriesScopeWord` where the appendix sheets
              are, not here. It used to be unconditional, which is the second clause of her rule
              broken on every appendix sheet with two entries of one scope. */}
          {carriesScope ? (
            <ScopeChip
              scope={entry.resolved.question?.scope}
              leftOut={entry.resolved.question?.left_out}
            />
          ) : null}
        </span>
      </header>
      <div className="mt-[7px] h-px bg-border-soft" />
      <div className="mt-[10px] min-h-0 flex-1 overflow-hidden">
        <GeneratedWidgetVisualization
          widget={entry.widget}
          resolved={resolved}
          period={period}
          surface="paper"
        />
      </div>
      {/* HER b4 ON AN APPENDIX SHEET: the same paginator cut this window and kept the same line
          of room for it (`report-paper.ts`), and an appendix sheet is read on its own like any
          other. It said only "(vervolg)" until 14 September. */}
      {rowWindow && continuesOn ? (
        <p
          data-block-continues-on
          style={{ height: BLOCK_FOOTNOTE_HEIGHT }}
          className="pt-[6px] text-right text-[10.5px] leading-[1.45] text-text-muted"
        >
          {t("reports.builderUi.blockContinuesOn", { page: continuesOn })}
        </p>
      ) : null}
    </article>
  );
}

/**
 * The cover (§4, and `ANTWOORD-rapport-op-papier.md` §2): title, period, and nothing else.
 *
 * Automatic from three pages on, and — since 2 September — turned on or off from the chip row,
 * which is where the reader can already see how many pages there are.
 *
 * THE ACCOUNTS LINE USED TO STAND AT ITS FOOT and now stands in the page-1 head, one line under
 * the period. Her own ruling emptied this sheet of exactly that species ("een omslag die de
 * inhoud napraat, voegt niets toe"); §23 gives the claim its place among the report's other
 * conditions, where a reader looking for what the numbers cover is already reading.
 */
function CoverSheet({
  templateName,
  templateDescription,
  period,
  paper,
  accounts,
}: {
  templateName: string;
  templateDescription: string;
  period?: { fromDate: string; toDate: string } | null;
  paper: PaperSize;
  /** The accounts every figure was counted over — only when the whole report shares one scope. */
  accounts?: string[] | null;
}) {
  const t = useT();
  return (
    <section
      data-paper-cover
      className="report-paper relative"
      style={{
        width: PAPER[paper].width,
        height: PAPER[paper].height,
        padding: PAPER_MARGIN,
      }}
    >
      {/* HER COVER, AS `SPEC/ANTWOORD-voorblad.md` (section "the design") DRAWS IT — a different object
          from the page-1 head, on purpose. What stood here was that head verbatim on an empty
          sheet: kicker, title, description, period, all in the top eighth, with 800px of blank
          paper under it. A cover that repeats page 1 is the "two ways of saying the same thing"
          rule at its plainest, and it only became visible on 2 September, when a report first
          reached the three pages that bring her cover out.

          HER FOUR ELEMENTS: "Merk linksboven, klein: het woordmerk met het dubbelcirkelteken, 16px
          Lora 600 (merkoverdracht v3.2; tot 3 september stond hier Newsreader, dat was achterhaald).
          Het merk staat buiten de typeladder. Niet groot — dit is een rapport, geen brochure." · "Titelblok in het onderste
          derde deel, niet gecentreerd. Titel 47px Newsreader met text-wrap:pretty, daaronder de
          beschrijving op 14px over maximaal 390px." · "Een streepje van 46px, en daaronder één
          regel: de periode. Verder niets." */}
      <div className="flex items-center">
        {/* ONE SIZE, same as the chrome row and the phone. It used to ask for `flushLeft` because
          this one sits on the sheet's own left margin; since 11 September the mark's box is its
          ink on both axes, so every lockup is flush and there is nothing to ask for. */}
        <BrandLockup size={16} />
      </div>
      {/* THE BOTTOM THIRD, and it is measured rather than eyeballed: the block's top edge sits at
          two thirds of the sheet's own height, inside the margin. `mt-auto` would push it to the
          floor, which is a different place and reads as an afterthought. */}
      <div
        className="absolute left-0 right-0"
        style={{
          top: Math.round((PAPER[paper].height * 2) / 3),
          paddingLeft: PAPER_MARGIN,
          paddingRight: PAPER_MARGIN,
        }}
      >
        <h1 className="font-serif text-[47px] leading-[1.1] text-text-primary [text-wrap:pretty]">
          {templateName}
        </h1>
        {/* 14,5 AND NOT 14. Her cover ruling writes 14px; her type ladder (TOETS M6c, and the later
            of the two documents) lists 14 among the sizes that may appear nowhere. The ladder is
            the general rule and this was the only place on a sheet that broke it. */}
        {templateDescription ? (
          <p className="mt-[12px] max-w-[390px] text-[14.5px] leading-[1.6] text-text-secondary">
            {templateDescription}
          </p>
        ) : null}
        {/* HER STREEPJE. 46px, and it is the only rule on the sheet — it separates what the report
            is from when it is about, which is the whole of the cover's job. */}
        <div className="mt-[24px] h-px w-[46px] bg-border-strong" />
        <p className="mt-[14px] text-[12.5px] text-text-secondary">
          {period ? formatPaperPeriod(period.fromDate, period.toDate) : null}
        </p>
        {/* AND THE ACCOUNTS, UNDER THE PERIOD — back on the cover since her ruling of 4 September,
            and only when there is a cover: "Met voorblad: op het voorblad. Zonder voorblad: in de
            rapportkop van pagina 1. Nooit nergens, en nooit op beide." The refusal is the head's
            own, computed once in `coveredAccounts`: it names the accounts only when every block
            shares one scope, and otherwise says nothing and lets the blocks carry their own word.
            390px, the measure the description above it uses — the head's 460px is a wider column
            on a busier sheet. */}
        {accounts && accounts.length > 0 ? (
          <div data-paper-accounts={accounts.length} className="mt-[24px]">
            <p className="label-micro text-text-muted">
              {t("reports.builderUi.paper.coverAccounts")}
            </p>
            <p className="mt-[6px] max-w-[390px] text-[11.5px] leading-[1.6] text-text-primary">
              {accounts.join(" · ")}
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
}

export function LayoutGridCanvas({
  config,
  resolvedWidgets,
  period,
  ledgerStart,
  selectedWidgetId,
  selectedWidgetIds,
  onSelect,
  onReorder,
  onDelete,
  onNoteChange,
  onDrilldown,
  warningsByWidgetId,
  onInsertPageAfter,
  onDuplicatePage,
  onDeletePage,
  onMovePage,
  onDropOnPage,
  updating,
  starters,
  onStartFrom,
  onStartBlank,
  noLinkedAccount,
  onRenameTemplate,
  templateName = "",
  templateDescription = "",
  generatedAt,
  source,
  paper = "a4",
  filtered,
  filterLine,
  insertPreview,
  onActivePageChange,
  cover,
  onToggleCover,
  appendix,
  onToggleAppendix,
  fxEstimateCurrencies,
  fxStaleCurrencies,
}: {
  config: ReportTemplateConfig;
  /* What the planner returned for the config CURRENTLY on the canvas. Empty while nothing has
     resolved yet, and empty is honest: a block with no dataset says it has none. */
  resolvedWidgets?: ReportResolvedWidget[];
  period?: { fromDate: string; toDate: string } | null;
  /** The ledger's first booking (`/transactions/date-range`): null when there is none, undefined
   *  while nobody has answered. The head names no compared window that starts before it (#1538). */
  ledgerStart?: string | null;
  selectedWidgetId: string | null;
  /** Every chosen block, when more than one is. Defaults to the single id above. */
  selectedWidgetIds?: string[];
  /** `additive` is shift- or cmd-click (§2 of `ANTWOORD-leeg-blok-selectie-ongedaan.md`): add the
   *  block to the selection, or take it out again. */
  onSelect: (widgetId: string, additive?: boolean) => void;
  /** The new order, and which block landed on which — an explicit page assignment follows it. */
  onReorder: (widgetIds: string[], landed?: { activeId: string; overId: string }) => void;
  onDelete: (widgetId: string) => void;
  /** The note is typed on the paper, so the paper owns the keystroke and hands it up (§22). */
  onNoteChange?: (widgetId: string, next: string) => void;
  /* WHY THE CANVAS CARRIES THIS. A figure you can see and cannot open is a figure nobody can
     check, which is the whole of the auditable-numbers line — so the click lives where the figures
     are, and the figures are here. */
  onDrilldown?: (widget: ReportTemplateWidget, row: DatasetRow) => void;
  /** Per block, why it drew nothing — the planner answers per widget and says so per widget. */
  warningsByWidgetId?: Map<string, string>;
  /** The three she puts on an empty sheet — the same three the empty archive shows (§16, §29). */
  /** Her three chip actions (§21). Absent means the chip carries no menu. */
  onInsertPageAfter?: (at: number) => void;
  onDuplicatePage?: (at: number) => void;
  onDeletePage?: (at: number) => void;
  onMovePage?: (from: number, to: number) => void;
  /** A dragged block let go over a page chip (§6): it moves to that sheet, or to a new one. */
  onDropOnPage?: (widgetId: string, page: PageTarget) => void;
  /** `Bijwerken` in flight (§19): every data block's body shimmers while the figures are fetched. */
  updating?: boolean;
  starters?: Array<{ id: string; name: string; why: string; size: string }>;
  onStartFrom?: (id: string) => void;
  onStartBlank?: () => void;
  /** Her §29's one block above the cards when no account is linked (R3.11): the reason the
      blocks are empty, the promise, and the door. `href` is where an account gets connected, and
      `action` names the door where it is not a bank link (#1832). */
  noLinkedAccount?: { href: string; action?: string } | null;
  /** Renaming the report, in the place its name is printed. Absent where nothing is editable. */
  onRenameTemplate?: (field: "name" | "description", value: string) => void;
  templateName?: string;
  templateDescription?: string;
  generatedAt?: string | null;
  /** Where this report came from — printed in the head's line, never in the chrome (her §2). */
  source?: string | null;
  paper?: PaperSize;
  /**
   * WHETHER THE REPORT CARRIES A COVER — the reader's answer, or `undefined` for her rule.
   *
   * Her `ANTWOORD-voorblad.md` turns the cover on from three pages, and that is still what happens
   * when nobody says otherwise. What was missing is the SAYING: the PDF dialog has had this switch
   * since §13 and the screen has not, so the one place you could change it was a dialog you open
   * to leave. The owner, 2 September: *"Het voorblad moet in de preview aan en uit. Bij de
   * PDF-dialoog kan het al — dezelfde schakelaar hoort op het scherm."*
   */
  cover?: boolean;
  onToggleCover?: () => void;
  /** THE DATA APPENDIX (`report-appendix.ts`), on or off. `undefined` is not "off": it is "nobody
   *  has answered", and the answer to that is that it is ON — the owner's ruling of 3 September
   *  makes it the backbone of the report rather than a preference. */
  appendix?: boolean;
  onToggleAppendix?: () => void;
  /** §23 — a filter is running, so every footer carries the word. */
  filtered?: boolean;
  /** The composed `zonder X · zonder Y` line for page 1 (§23). Composed by the studio, where
   *  the account and category NAMES live; the sheet only prints it. */
  filterLine?: string | null;
  /** Set while a pointer rests on a library block (§1 of `ANTWOORD-plek-en-filter.md`). `after` is
   *  the block the new one would follow; `null` means the end of the last sheet. */
  insertPreview?: { after: string | null; pages?: number } | null;
  /** Which sheet the reader is on, so an export scoped to "this page" means the same one. */
  onActivePageChange?: (page: number) => void;
  /**
   * HELD CURRENCIES NO RATE CONVERTS, whose figures are withheld, never estimated 1:1 — a fact
   * about the whole report, so it stands once, as a footnote on the LAST sheet
   * (`ANTWOORD-canvas-is-papier.md` §1).
   *
   * Not per block: the planner measures it over the ledger and nothing it returns per block says
   * which currencies are in that block, so putting it under one chart would be inventing the
   * answer (her ruling of 28 August, kept).
   */
  fxEstimateCurrencies?: string[];
  /** Held currencies whose rate is out of date (#2008): the same footnote, its second line. */
  fxStaleCurrencies?: string[];
}) {
  const t = useT();
  /* Joined on widget_id, which is the only key both sides share. A block whose id is absent draws
     the placeholder — never another block's dataset. */
  const resolvedMap = new Map((resolvedWidgets ?? []).map((item) => [item.widget_id, item]));
  /**
   * A page chip that can be dragged to reorder the pages (§21).
   *
   * "Verslepen ordent, met dezelfde invoeglijn als bij blokken, verticaal. Bij loslaten hernummert
   * alles in één keer: voettekst, lopende kop en de regel rechts."
   *
   * KEYBOARD FIRST, AND IT ALREADY WORKED. `cmd-←/→` on a focused chip has moved the page since the
   * chip row was built, which is her own "wie geen muis gebruikt hoeft niet te slepen". This adds the
   * mouse route, not the capability — so a chip stays a button that takes focus and answers keys, and
   * the drag lives on the same element with a 6px activation distance, which is what keeps a click a
   * click.
   *
   * THE ROW ITSELF DOES NOT MOVE, per her motion rules (`beweging.md`, builder rule 3): the chip
   * lifts and the row stays put, because the row is also a drop target for BLOCKS and a row that
   * slides under a dragged block is a target that moves while you aim at it.
   */
  function SortablePageChip({ pageNumber, children }: { pageNumber: number; children: ReactNode }) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
      id: `page-${pageNumber}`,
    });
    return (
      <span
        ref={setNodeRef}
        {...attributes}
        {...listeners}
        data-page-chip-sortable={pageNumber}
        style={{
          transform: CSS.Transform.toString(transform),
          transition,
          opacity: isDragging ? 0.55 : 1,
          zIndex: isDragging ? 20 : 1,
        }}
        className="group/chip relative flex flex-none items-center"
      >
        {children}
      </span>
    );
  }

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  /* EVERY RING, not only the first one: "elk geselecteerd blok krijgt zijn eigen ring". The single
     id stays the one the inspector reads, so nothing else in this file had to learn about sets. */
  const chosen = new Set(selectedWidgetIds ?? (selectedWidgetId ? [selectedWidgetId] : []));
  const widgetIds = config.layout.map((slot) => slot.widgetId);
  /* THE SHEET IS LAID OUT FROM THE ROWS, NOT FROM THE STORED HEIGHT (her
     `besluiten/ANTWOORD-blokgrootte.md`: "een blok is zo hoog als zijn inhoud, en niet hoger").
     Every household report on 2 September withheld rows — `+18 rijen staan hier niet` printed over
     530px of blank paper on the same sheet — because a table's footprint was decided before its
     data existed. It is decided here instead, where the dataset is. Nothing is written back: the
     height follows the period, and a stored one would outlive the numbers that produced it. */
  /* THE HEAD THIS REPORT WILL ACTUALLY DRAW, reserved before anything is laid out under it. Both
     lines are read rather than assumed, so a report answered under one scope reserves the accounts
     line it gets and a report with no single scope reserves nothing. */
  /* THE ACCOUNTS LINE STANDS IN ONE PLACE (her 4 September ruling): on the cover when there is
     one, in the page-1 head when there is not, "nooit nergens, en nooit op beide". The composition
     is read here rather than below, because the head's own height depends on the answer. */
  const coverIsDrawn = cover ?? pagesOf(config, paper).length >= 3;
  const headHeight = headHeightOf({
    filterLine: Boolean(filterLine),
    accounts: !coverIsDrawn && Boolean(coveredAccounts(resolvedWidgets ?? [])),
  });
  const { pages } = paginateFittedToRows(
    config.layout as never,
    (id) => config.widgets.find((widget) => widget.id === id)?.type,
    (id) => resolvedMap.get(id)?.dataset?.length,
    paper,
    config.pages,
    headHeight,
    /* WHAT THE BLOCK DRAWS UNDER ITS FIGURE — her §26.1 line, her §26.2 footnote and her F13
       line. Reserved from the WHOLE answer rather than from a window: the reservation is about
       the block, and a window cannot reconcile to a total it holds a slice of (which
       `roundingGap` refuses on its own). For F13 the whole is the safe side — a block with a hole
       anywhere reserves the line on every window, and the windows without one leave that room
       empty. §26.1 reads the block's settings alone, so every window reserves it and draws it. */
    (id) => {
      const answer = resolvedMap.get(id);
      const widget = config.widgets.find((item) => item.id === id);
      const gap = roundingGap(
        answer,
        (answer?.dataset ?? []) as Array<Record<string, unknown>>,
        widget?.datasource?.metrics?.[0],
      );
      const dash = widget ? blockPrintsNotMeasured(widget, answer, period ?? null) : false;
      const transfer = widget ? owesTransferFootnote(widget) : false;
      return (
        (transfer ? BLOCK_FOOTNOTE_HEIGHT : 0) +
        (gap ? BLOCK_FOOTNOTE_HEIGHT : 0) +
        (dash ? BLOCK_FOOTNOTE_HEIGHT : 0)
      );
    },
  );
  /* HER RULE UNLESS THE READER HAS SPOKEN. `undefined` is not "off": it is "nobody has answered",
     and the answer to that is the rule her `ANTWOORD-voorblad.md` gives. */
  /* COMPOSED, NOT PRINTED (her §A5, 3 September): the threshold counts the sheets the reader
     set down, so a table that grew a continuation sheet in August does not summon a cover that
     July's report did not have. `pages` above is the printed stack; `pagesOf` is the composition. */
  const composedPages = useMemo(() => pagesOf(config, paper), [config, paper]);
  /* THE WINDOW THE FIGURES WERE COMPARED AGAINST (her §9; the planner's `_comparison_window` for
     `previous_period`, mirrored by `previousPeriodOf`): the period shifted back by the fewest whole
     months that clear it. A whole month prints as the month before (#2752); any other window as
     its range beside the period's own (#2766). Null when the report's switch is off. Measured
     absent 13 September (drawings row 257). */
  const comparedWith = useMemo(() => {
    if (!period || config.compare === false) return null;
    const previous = previousPeriodOf(period.fromDate, period.toDate);
    if (!previous) return null;
    /* NOT PAST THE LEDGER'S FIRST BOOKING (#1538), the planner's `data_from` rule: a window that
       starts before it holds nothing to compare with, and without a ledger nothing does. A question
       nobody has answered yet (undefined) takes nothing away. */
    if (ledgerStart === null || (ledgerStart !== undefined && previous.fromDate < ledgerStart)) {
      return null;
    }
    return formatPaperPeriodShort(previous.fromDate, previous.toDate);
  }, [period, config.compare, ledgerStart]);
  const showCover = coverIsDrawn;
  const accounts = coveredAccounts(resolvedWidgets ?? []);

  /* THE APPENDIX, THROUGH THE SAME PAGINATOR THE CONTENT PAGES GO THROUGH.
     Every rule about where a table may break — one window per sheet, at least three rows after the
     break, column heads repeated, her `blockContinued` word — is `paginateFittedToRows`'s, and
     writing a second paginator for these sheets would be writing a second set of them. The head it
     reserves on the appendix's own first page is the running head plus the caption that says what
     these sheets are; every page after it reserves the running head alone, which is what
     `contentHeightOf` already does for page 2 and up. */
  const showAppendix = appendix ?? true;
  const appendixEntries = showAppendix
    ? appendixEntriesOf(
        config,
        (id) => resolvedMap.get(id),
        /* TRANSLATED HERE, ONE TITLE AT A TIME, because an entry standing for several blocks joins
           them and the join is no longer a preset key. */
        (widget) =>
          localizePresetText(t, String(widget.style?.title ?? "").trim()) ||
          t(`reports.builderUi.widgetType.${widget.type}.label` as never),
      )
    : [];
  const appendixById = new Map(appendixEntries.map((entry) => [entry.id, entry]));
  const appendixPages = appendixEntries.length
    ? paginateFittedToRows(
        appendixLayoutOf(appendixEntries),
        (id) => appendixById.get(id)?.widget.type,
        (id) => appendixById.get(id)?.resolved.dataset?.length,
        paper,
        undefined,
        RUNNING_HEAD_HEIGHT + APPENDIX_CAPTION_HEIGHT,
      ).pages
    : [];
  /* WHAT THE FOOTER COUNTS. The cover is not numbered (her `ANTWOORD-voorblad.md`); the appendix
     is — it is paper that leaves the house with the report, and a reader holding sheet 5 of a
     five-sheet document must not read `4 / 4` on it. */
  /* AN EMPTY SHEET IS NOT A PRINTED SHEET (§21): it stands on the canvas and the studio strips
     it from the file (`[data-empty-page]`), so numbering through it printed `1 / 3` and `3 / 3`
     on a two-sheet file — measured 13 September (status readers, §21 row 53). The footer says what
     prints, so it counts what prints; the same predicate as the marker below. */
  const hasCards = config.layout.some((slot) =>
    config.widgets.some((widget) => widget.id === slot.widgetId),
  );
  const printsSheet = (page: PaperPage) => !(page.rows.length === 0 && hasCards);
  const printedNumberOf = new Map<number, number>();
  let printedPages = 0;
  for (const page of pages) {
    if (printsSheet(page)) printedPages += 1;
    printedNumberOf.set(page.number, printedPages);
  }
  const lastPrintedPage = [...pages].reverse().find(printsSheet)?.number ?? null;
  const sheetCount = printedPages + appendixPages.length;
  /* WHERE EACH WINDOW OF A SPLIT TABLE PRINTS — the printed numbers, in order, per block — so a
     window can name the page it continues from and the page it goes on to (her b4). */
  const windowPagesOf = new Map<string, number[]>();
  for (const page of pages) {
    for (const row of page.rows) {
      for (const slot of row.slots) {
        if (!slot.rows) continue;
        const list = windowPagesOf.get(slot.widgetId) ?? [];
        list.push(printedNumberOf.get(page.number) ?? page.number);
        windowPagesOf.set(slot.widgetId, list);
      }
    }
  }
  const neighbourPages = (widgetId: string, page: PaperPage) => {
    const list = windowPagesOf.get(widgetId) ?? [];
    const here = printedNumberOf.get(page.number) ?? page.number;
    const index = list.indexOf(here);
    return {
      continuedFrom: index > 0 ? list[index - 1] : null,
      continuesOn: index >= 0 && index < list.length - 1 ? list[index + 1] : null,
    };
  };
  /* AND THE SAME FOR THE APPENDIX SHEETS, whose printed numbers continue past the content
     sheets (`printedPages + page.number`, as their footer says). */
  const appendixWindowPagesOf = new Map<string, number[]>();
  for (const page of appendixPages) {
    for (const row of page.rows) {
      for (const slot of row.slots) {
        if (!slot.rows) continue;
        const list = appendixWindowPagesOf.get(slot.widgetId) ?? [];
        list.push(printedPages + page.number);
        appendixWindowPagesOf.set(slot.widgetId, list);
      }
    }
  }
  const appendixNeighbourPages = (widgetId: string, page: PaperPage) => {
    const list = appendixWindowPagesOf.get(widgetId) ?? [];
    const index = list.indexOf(printedPages + page.number);
    return {
      continuedFrom: index > 0 ? list[index - 1] : null,
      continuesOn: index >= 0 && index < list.length - 1 ? list[index + 1] : null,
    };
  };

  /* ZOOM — her §28. *Passend* by default, never above 100% on its own, and it does not touch the
     document: at 150% nothing gets sharper on paper, at 50% nothing leaves the file. The lane is
     measured rather than assumed, because the whole defect this fixes was a sheet 794px wide in a
     column of 712 that "solved" itself by sticking out on both sides. */
  const laneRef = useRef<HTMLDivElement>(null);
  const [lane, setLane] = useState(0);
  const [zoom, setZoom] = useState<number | null>(null); // null = passend
  useLayoutEffect(() => {
    const box = laneRef.current;
    if (!box) return;
    const read = () => setLane(box.clientWidth);
    read();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(read);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  const fit = fitZoom(lane, paper);
  const scale = zoom ?? fit;
  /* HER §3 IN ONE WORD: "Midden het papier, gecentreerd, op ware grootte." The sheet was left
     aligned in the lane, so above 1400px — where *passend* stops scaling because it never goes
     over 100% — every pixel the lane had to spare piled up on one side. Measured at a window of
     1800: our sheet stood at 328…1122 and hers at 497…1291, 169px apart, with 646px of empty
     ground to its right. Centring it in the lane lands it on 497…1291 exactly, her own numbers,
     because the reserved inspector lane is already part of the lane's arithmetic.
     The chip row takes the same inset: it is as wide as the sheet and reads as its top edge. */
  const sheetInset = Math.max(0, Math.round((lane - PAPER[paper].width * scale) / 2));
  /* HER `cmd-0` (§28), registered where the zoom lives. The hook is a plain key listener, so a
     second registration for one handler costs nothing and keeps the "not while typing" rule in
     the one function that already states it. */
  useReportShortcuts({ onZoomFit: () => setZoom(null) });

  const [activePage, setActivePageState] = useState(1);
  /* WHICH SHEET THE READER IS LOOKING AT, raised because the export dialog's "alleen deze pagina"
     has to mean the same sheet the canvas is calling active — two readings of "this page" would be
     a file that does not match what was on screen when it was asked for. */
  const setActivePage = useCallback(
    (page: number) => {
      setActivePageState(page);
      onActivePageChange?.(page);
    },
    [onActivePageChange],
  );
  /* WHAT THE READOUT BESIDE THE ZOOM COUNTS: the composed page the active sheet belongs to, of the
     composed count — her chip-row number, not the footer's. A continuation sheet belongs to the
     page its table starts on; an appendix sheet, paper after the last page, reads as the last one.
     The caption under each sheet keeps the physical count, because that is the question a reader
     arranging sheets has. */
  const composedOfActive = useMemo(() => {
    const total = composedPages.length;
    const sheet = pages[activePage - 1];
    if (!sheet) return { page: total, total };
    const firstId = sheet.rows[0]?.slots[0]?.widgetId;
    const at = firstId ? composedPages.findIndex((ids) => ids.includes(firstId)) : -1;
    return { page: at >= 0 ? at + 1 : Math.min(activePage, total), total };
  }, [composedPages, pages, activePage]);
  const [pageMenu, setPageMenu] = useState<number | null>(null);
  const sheetRefs = useRef(new Map<number, HTMLElement>());
  const chipRefs = useRef(new Map<number, HTMLElement>());

  /* HER §25: "`Escape`: selectie los; menu, paneel en dialoog dicht." The page menu was the one
     menu on this screen with no way out but choosing something or clicking elsewhere — and it
     opens over the chip row, so "elsewhere" is a page you did not mean to go to. */
  useEffect(() => {
    if (pageMenu === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      /* IT TAKES THE ESCAPE. Without this the same keystroke also drops the block selection
         behind the menu — one press, two things undone, and the reader only asked for one. */
      event.stopPropagation();
      setPageMenu(null);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [pageMenu]);

  /* HER §4: "De huidige pagina schuift altijd in beeld in de chiprij." Measured as missing —
     `goToPage` scrolls the SHEET into view and nothing moved the row, so on a report of ten pages
     the chip for the sheet you are reading could sit outside the visible strip. `nearest` so a
     chip already in view does not cause the row to jump. */
  useEffect(() => {
    chipRefs.current
      .get(activePage)
      ?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "nearest" });
  }, [activePage]);

  /**
   * WHICH SHEET IS ACTIVE IS DECIDED BY WHAT IS ON THE SCREEN.
   *
   * It used to be decided by `onMouseEnter` on the sheet — so the row said "Pagina 1 van 3" for
   * anyone who scrolled with a wheel, a keyboard or a touchpad without passing the pointer over
   * the paper, and for every reader who has no pointer at all. That was survivable while the row
   * scrolled away at the first screen. It stopped being survivable the moment the row was made to
   * stay: measured at a scroll of 3000, the row read "Pagina 1 van 3" over a sheet whose own
   * footer read "2 / 3" and whose caption read "Pagina 2 van 3" — one screen, two answers.
   *
   * The sheet with the most of itself in the window wins, which is the same answer a reader would
   * give. `root: null` is the window, and the app's scroller lives inside it.
   */
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const seen = new Map<number, number>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          /* EITHER KIND OF SHEET. An appendix sheet carries `data-paper-appendix` — see the
             sheets themselves for why it is not `data-paper-page` — and reading only the one
             attribute left the readout stuck at the last content page for the whole appendix. */
          const element = entry.target as HTMLElement;
          const page = Number(
            element.dataset.paperPage ??
              (element.dataset.paperAppendix
                ? String(pages.length + Number(element.dataset.paperAppendix))
                : 0),
          );
          if (page) seen.set(page, entry.intersectionRatio);
        }
        let best = 0;
        let bestRatio = 0;
        for (const [page, ratio] of seen) {
          if (ratio > bestRatio || (ratio === bestRatio && best && page < best)) {
            bestRatio = ratio;
            best = page;
          }
        }
        if (best && bestRatio > 0) setActivePage(best);
      },
      { threshold: [0, 0.1, 0.25, 0.5, 0.75, 1] },
    );
    for (const node of sheetRefs.current.values()) observer.observe(node);
    return () => observer.disconnect();
    /* `sheetCount` IS IN HERE because the appendix's sheets arrive after the first resolve: without
       it the observer keeps watching the set it was built with and never sees them. */
  }, [pages.length, sheetCount, setActivePage]);
  const goToPage = useCallback(
    (page: number) => {
      setActivePage(page);
      sheetRefs.current.get(page)?.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    [setActivePage],
  );

  /* WHERE THE BLOCK WOULD LAND, while it is still in the air (her `dragging` state). dnd-kit
     shifts the cards for you and says nothing about the gap; her drawing draws the line and names
     it, which is the difference between "something is moving" and "it lands here". */
  const [dropAfter, setDropAfter] = useState<string | null | undefined>(undefined);

  /* THE CHIP UNDER THE POINTER while a block is in the air — her §6: "tijdens het slepen worden de
     paginachips zelf een doel". dnd-kit cannot say so, because the chips are sortables of their own
     context above the paper, so the canvas follows the pointer itself for the length of the drag and
     asks `chipUnderPointer` on every move. `newChipRef` is the `+`, which is her `Nieuw`. */
  const [dropOnPage, setDropOnPage] = useState<PageTarget | null>(null);
  const newChipRef = useRef<HTMLButtonElement | null>(null);
  const dropOnPageRef = useRef<PageTarget | null>(null);
  const trackPointer = useCallback(
    (event: PointerEvent) => {
      const chips: Array<readonly [PageTarget, DOMRect]> = [];
      for (const [number, node] of chipRefs.current)
        chips.push([number, node.getBoundingClientRect()]);
      if (newChipRef.current) chips.push(["new", newChipRef.current.getBoundingClientRect()]);
      const hit = onDropOnPage ? chipUnderPointer(chips, event.clientX, event.clientY) : null;
      if (hit !== dropOnPageRef.current) {
        dropOnPageRef.current = hit;
        setDropOnPage(hit);
      }
    },
    [onDropOnPage],
  );
  const stopTrackingPointer = useCallback(() => {
    window.removeEventListener("pointermove", trackPointer);
    dropOnPageRef.current = null;
    setDropOnPage(null);
  }, [trackPointer]);
  useEffect(() => stopTrackingPointer, [stopTrackingPointer]);

  /* WHAT EACH BLOCK'S HEAD NEEDS, so a row can give all of its blocks the largest of them — see
     the note on `headMin`. Kept here rather than in the row because the row is re-derived on every
     render and a measurement that dies with its component measures nothing. */
  const [headHeights, setHeadHeights] = useState<ReadonlyMap<string, number>>(new Map());
  const reportHeadHeight = useCallback((id: string, px: number) => {
    setHeadHeights((prev) => {
      if (prev.get(id) === px) return prev;
      const next = new Map(prev);
      next.set(id, px);
      return next;
    });
  }, []);

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    setDropAfter(undefined);
    const chip = dropOnPageRef.current;
    stopTrackingPointer();
    if (chip !== null && onDropOnPage) {
      onDropOnPage(String(active.id), chip);
      return;
    }
    if (!over || active.id === over.id) return;
    const oldIndex = widgetIds.indexOf(String(active.id));
    const newIndex = widgetIds.indexOf(String(over.id));
    if (oldIndex < 0 || newIndex < 0) return;
    onReorder(arrayMove(widgetIds, oldIndex, newIndex), {
      activeId: String(active.id),
      overId: String(over.id),
    });
  }

  return (
    <section className="space-y-3" data-paper-canvas>
      {/* HER CHIP ROW (§4): as wide as the sheet, scrolling horizontally rather than collapsing —
          "in een bouwer telt de volgorde, en je sleept blokken op die chips; een verborgen pagina
          kan geen doel zijn". Right of it: `Pagina n van m` and the zoom. */}
      {/* AND IT STAYS PUT, under her band 2 (§25 calls it a `toolbar`). Her own reason is what
          makes it necessary rather than pleasant: "je sleept blokken op die chips; een verborgen
          pagina kan geen doel zijn" — and a row that scrolls away at the first screen is hidden
          for the whole of a three-page report. The negative margin and the padding put the page's
          own ground under the full width of the row, so a sheet passes beneath it. */}
      <div
        data-paper-chips
        /* UNDER BAND 2, WHICH STANDS UNDER THE BRAND BAR: both offsets are read off the document
           (`--brand-bar` from globals, `--band-2` published by the band itself), because the 52
           this carried was her bar's height and not ours, and after the ground change of
           11 September the row stuck 25px behind the bar. The reveal on open reads the same
           edge, so a sheet lands exactly under this row. */
        className="sticky z-10 -mx-2 flex items-center gap-3 bg-bg-base px-2 py-2"
        style={{
          top: "calc(var(--brand-bar) + var(--band-2, 55px))",
          maxWidth: PAPER[paper].width * scale + 16,
          marginLeft: sheetInset - 8,
        }}
      >
        <div
          role="toolbar"
          aria-label={t("reports.builderUi.paper.pages")}
          className="flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto pb-1"
        >
          {/* THE COVER IS A PAGE, SO ITS SWITCH IS A CHIP — in the row that is about pages, in the
              same shape and at the same height as the page chips beside it. It stood here as a
              `<span>`: the one page in the report you could see and not act on.

              IT IS ALWAYS ON THE ROW, on or off, because a switch that disappears when you turn it
              off cannot be turned back on. Off, it reads as the chips do when they are not the
              current page; on, it carries the same `aria-pressed` any chip of ours would. */}
          {onToggleCover ? (
            <button
              type="button"
              data-cover-chip
              aria-pressed={showCover}
              onClick={onToggleCover}
              className={[
                "flex h-[26px] flex-none items-center rounded-[6px] px-[9px] text-[11.5px] transition-colors",
                showCover
                  ? "bg-selected font-medium text-selected-text"
                  : "text-text-muted hover:bg-bg-tint hover:text-text-primary",
              ].join(" ")}
            >
              {t("reports.builderUi.paper.cover")}
            </button>
          ) : showCover ? (
            <span className="flex h-[26px] flex-none items-center rounded-[6px] px-[9px] text-[11.5px] text-text-muted">
              {t("reports.builderUi.paper.cover")}
            </span>
          ) : null}
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragEnd={(event) => {
              const from = Number(String(event.active.id).replace("page-", ""));
              const to = Number(String(event.over?.id ?? "").replace("page-", ""));
              if (!from || !to || from === to) return;
              /* `movePage` takes indices; the chips carry human page numbers, which is what the
                 keyboard route above hands it too. One conversion, in both places, or a page moves
                 one further than it was dropped. */
              onMovePage?.(from - 1, to - 1);
            }}
          >
            <SortableContext
              items={pages.map((page) => `page-${page.number}`)}
              strategy={horizontalListSortingStrategy}
            >
              {pages.map((page) => (
                <SortablePageChip key={page.number} pageNumber={page.number}>
                  <button
                    type="button"
                    data-page-chip={page.number}
                    ref={(node) => {
                      if (node) chipRefs.current.set(page.number, node);
                      else chipRefs.current.delete(page.number);
                    }}
                    aria-current={activePage === page.number ? "true" : undefined}
                    onClick={() => goToPage(page.number)}
                    onKeyDown={(event) => {
                      /* `cmd-←/→` ON A CHIP MOVES THE PAGE (§21), and on a block it moves the block —
                     same keys, different subject, decided by what has focus.

                     `Delete` ON A CHIP TAKES NO MODIFIER: her §21 reads "Delete verwijdert hem,
                     met dezelfde pil". Measured on 3 September 2026 with the chip focused: plain
                     Delete did nothing, because this handler asked for cmd/ctrl first.

                     AND A HANDLED KEY STOPS HERE. The window-level shortcut hook treats a button
                     as "not typing", so without `stopPropagation` one cmd-→ moved the page AND
                     the selected block, and one Delete on a chip would take the page and the
                     block with it. Same key, one subject — the one that has focus. */
                      const meta = event.metaKey || event.ctrlKey;
                      if (event.key === "Delete" || event.key === "Backspace") {
                        event.preventDefault();
                        event.stopPropagation();
                        onDeletePage?.(page.number - 1);
                        return;
                      }
                      if (!meta) return;
                      if (event.key === "ArrowLeft") {
                        event.preventDefault();
                        event.stopPropagation();
                        onMovePage?.(page.number - 1, page.number - 2);
                      }
                      if (event.key === "ArrowRight") {
                        event.preventDefault();
                        event.stopPropagation();
                        onMovePage?.(page.number - 1, page.number);
                      }
                    }}
                    /* HER CHIP: 26px tall, 11.5px, radius 6 — the active one FILLED WITH
                   --c-bg-elevated in the primary ink at weight 600, the rest bare and muted with a
                   tint on hover. Ours drew the active one in the near-black pill and gave every
                   other chip a border, so a row of page numbers read as a row of outlined buttons
                   with one inverted. */
                    data-drop-target={dropOnPage === page.number ? "true" : undefined}
                    className={cn(
                      "tabular flex h-[26px] min-w-[26px] flex-none items-center justify-center rounded-[6px] pl-2 text-[11.5px] transition-colors",
                      onInsertPageAfter ? "pr-[20px]" : "pr-2",
                      activePage === page.number
                        ? "bg-bg-elevated font-medium text-text-primary"
                        : "text-text-muted hover:bg-bg-tint hover:text-text-primary",
                      /* THE TARGET, in the same dashed focus ink as the hint beside the row. */
                      dropOnPage === page.number &&
                        "outline outline-[1.5px] outline-dashed outline-offset-[1px] outline-focus-ring",
                    )}
                  >
                    {page.number}
                  </button>
                  {onInsertPageAfter ? (
                    <>
                      {/* IN THE CHIP, not beside it (§21): "de rij mag niet van breedte veranderen —
                      je sleept er blokken naartoe". So the room is always reserved and only the
                      mark appears.

                      IT WAS 7x11 PIXELS. Measured on the running builder on 2 September, while
                      doing the errand: `px-[2px]` around a 10,5px `···` gives a button of 7 by 11,
                      and this is the ONLY way a pointer reaches insert-page, duplicate-page and
                      delete-page. Her reserved room is still reserved; what changed is that the
                      button now FILLS it — the chip's full height and 18px wide, which is 18x26
                      instead of 7x11.

                      IT IS STILL UNDER THE 24x24 A POINTER TARGET USUALLY WANTS, and that is a
                      deliberate stop rather than an oversight: the chip is 26px tall because she
                      measured it at 26, and growing the chip to fit its own menu would change the
                      row her §21 says may not change width. 18x26 is the largest target the chip
                      can hold.

                      AND IT REVEALED ITSELF ONLY TO A MOUSE. `opacity-0` with nothing but
                      `group-hover` meant a keyboard could TAB to it — it is a button, it takes
                      focus — and see nothing at all: focus resting on an invisible control, which
                      is worse than no control. `focus-visible` now shows it, the way the shelf's
                      own row action already did. */}
                      <button
                        type="button"
                        aria-label={t("reports.builderUi.paper.pageMenu", { page: page.number })}
                        onClick={() => setPageMenu(pageMenu === page.number ? null : page.number)}
                        className={cn(
                          "absolute inset-y-0 right-0 flex w-[18px] items-center justify-center rounded-[3px] text-[10.5px] leading-none opacity-0 transition-opacity focus-visible:opacity-100 group-hover/chip:opacity-100",
                          pageMenu === page.number && "opacity-100",
                          activePage === page.number ? "text-text-primary" : "text-text-muted",
                        )}
                      >
                        ···
                      </button>
                      {pageMenu === page.number ? (
                        <div
                          role="menu"
                          data-page-menu={page.number}
                          className="op-overlay absolute left-0 top-7 z-30 flex w-[196px] flex-col rounded-pill border border-border bg-bg-overlay p-[5px] shadow-overlay"
                        >
                          {(
                            [
                              ["insert", () => onInsertPageAfter(page.number - 1)],
                              ["duplicate", () => onDuplicatePage?.(page.number - 1)],
                              ["delete", () => onDeletePage?.(page.number - 1)],
                            ] as const
                          ).map(([key, run]) => (
                            <button
                              key={key}
                              type="button"
                              role="menuitem"
                              data-page-action={key}
                              onClick={() => {
                                setPageMenu(null);
                                run();
                              }}
                              className="rounded-[6px] px-2.5 py-2 text-left text-[12.5px] text-text-primary transition-colors hover:bg-bg-tint"
                            >
                              {t(
                                `reports.builderUi.paper.page${key[0]!.toUpperCase()}${key.slice(1)}`,
                              )}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </>
                  ) : null}
                </SortablePageChip>
              ))}
            </SortableContext>
          </DndContext>
          {/* THE LAST CHIP IN HER ROW, and the only way to add a page without first opening the
              menu of an existing one. It was missing entirely: her `Voorblad · 1 · 2 · 3 · +`
              ended at the 3. */}
          {onInsertPageAfter ? (
            <button
              type="button"
              ref={newChipRef}
              aria-label={t("reports.builderUi.paper.pageAdd")}
              data-drop-target={dropOnPage === "new" ? "true" : undefined}
              onClick={() => onInsertPageAfter(pages.length - 1)}
              className={cn(
                "flex h-[26px] w-[26px] flex-none items-center justify-center rounded-[6px] text-[13px] text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary",
                dropOnPage === "new" &&
                  "outline outline-[1.5px] outline-dashed outline-offset-[1px] outline-focus-ring",
              )}
            >
              +
            </button>
          ) : null}
          {/* THE APPENDIX IS PAPER, SO ITS SWITCH IS A CHIP TOO — at the END of the row, where
              those sheets are, exactly as the cover's stands at the start where its sheet is.
              Always on the row, on or off, for the cover's reason: a switch that disappears when
              you turn it off cannot be turned back on. */}
          {onToggleAppendix && appendixPages.length + (showAppendix ? 0 : 1) > 0 ? (
            <button
              type="button"
              data-appendix-chip
              aria-pressed={showAppendix}
              onClick={onToggleAppendix}
              className={[
                "flex h-[26px] flex-none items-center rounded-[6px] px-[9px] text-[11.5px] transition-colors",
                showAppendix
                  ? "bg-selected font-medium text-selected-text"
                  : "text-text-muted hover:bg-bg-tint hover:text-text-primary",
              ].join(" ")}
            >
              {t("reports.builderUi.paper.appendix")}
            </button>
          ) : null}
          {/* HER `dragging` STATE, beside the chips: a dashed pill in the focus ring that says what
              the chip row is FOR while something is in the air — "Laat hier los om naar een andere
              pagina te verhuizen". Without it the chips are eight small numbers a dragged block has
              no reason to visit. */}
          {dropAfter !== undefined ? (
            <span
              data-drop-hint
              className="ml-2 whitespace-nowrap rounded-full border-[1.5px] border-dashed border-focus-ring px-2.5 py-1 text-[10.5px] text-text-secondary"
            >
              {t("reports.builderUi.paper.dropOnPage")}
            </span>
          ) : null}
        </div>
        <span className="tabular flex-none text-[10.5px] text-text-muted">
          {t("reports.builderUi.paper.pageOf", composedOfActive)}
        </span>
        {/* `− passend +`, with the steps of §28. The value says what it became. */}
        <div className="flex flex-none items-center gap-1 border-l border-border pl-2.5">
          <button
            type="button"
            aria-label={t("reports.builderUi.paper.zoomOut")}
            onClick={() =>
              setZoom(
                [...ZOOM_STEPS].reverse().find((step) => step < scale - 0.001) ?? ZOOM_STEPS[0],
              )
            }
            className="h-[22px] w-[22px] rounded-[6px] text-[13px] text-text-muted hover:bg-bg-tint hover:text-text-primary"
          >
            −
          </button>
          <button
            type="button"
            onClick={() => setZoom(null)}
            /* HER GEOMETRY EXACTLY: `min-width:52px; text-align:center; font-size:10.5px;
               color:var(--c-text-primary)` and nothing else — no padding and no radius, which is
               what made ours read as a third button between the two steppers. The tint stays on
               hover only, so the resting row is hers and the control still says it is one. */
            className="tabular min-w-[52px] rounded-[6px] text-center text-[10.5px] text-text-primary hover:bg-bg-tint"
            /* THE VALUE SAYS WHAT IT BECAME — her section 28, in her own words: "de waarde in de
               chiprij zegt wat het geworden is (`89%` op een venster van 1380)". It read
               "Passend 97%", which puts the name of the CONTROL inside its reading; her markup
               draws `100%` and nothing else. *Passend* is what the button does, so it lives in the
               title where the other two zoom controls keep their names. */
            title={t("reports.builderUi.paper.zoomFit")}
          >
            {`${Math.round(scale * 100)}%`}
          </button>
          <button
            type="button"
            aria-label={t("reports.builderUi.paper.zoomIn")}
            onClick={() => setZoom(ZOOM_STEPS.find((step) => step > scale + 0.001) ?? 1.5)}
            className="h-[22px] w-[22px] rounded-[6px] text-[13px] text-text-muted hover:bg-bg-tint hover:text-text-primary"
          >
            +
          </button>
        </div>
      </div>

      <div ref={laneRef} className="w-full">
        {/* THE ROOT THE EXPORT TAKES. Everything under here is a sheet or something on a sheet;
            everything above it in this component — the chip row, the zoom, the drop hint — is the
            reader's hand and never the page. Marked rather than described, because the export has
            to be able to ASK. */}
        <div
          data-paper-stack
          style={{
            width: PAPER[paper].width,
            marginLeft: sheetInset,
            transform: `scale(${scale})`,
            transformOrigin: "top left",
            /* The scaled stack still has to take its real room in the page flow. */
            height: scale === 1 ? undefined : undefined,
          }}
          className="flex flex-col gap-[18px]"
        >
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragStart={() => window.addEventListener("pointermove", trackPointer)}
            onDragEnd={handleDragEnd}
            onDragCancel={() => {
              setDropAfter(undefined);
              stopTrackingPointer();
            }}
            onDragOver={(event) => setDropAfter(event.over ? String(event.over.id) : null)}
          >
            <SortableContext items={widgetIds} strategy={rectSortingStrategy}>
              {showCover ? (
                <div className="flex flex-col">
                  <CoverSheet
                    templateName={templateName}
                    templateDescription={templateDescription}
                    period={period}
                    paper={paper}
                    accounts={accounts}
                  />
                  <p
                    data-paper-chrome
                    className="mt-[18px] text-center text-[10.5px] text-text-muted"
                  >
                    {t("reports.builderUi.paper.coverNotNumbered")}
                  </p>
                </div>
              ) : null}

              {pages.map((page) => {
                /* HER A8, READING (a): the word stands once per scope on EACH SHEET, so the
                   carriers are decided here, where a sheet is a thing, in the order a reader goes
                   down it — rows top to bottom, slots left to right. A continuation of a table
                   is a block on this sheet like any other, which is her "een vervolgvel herhaalt
                   de kop mét woord". Notes are left out: they read nothing, so they neither
                   inherit nor pass on, and carry `Geschreven` on every sheet. */
                const sheetCarriers = carriesScopeWord(
                  page.rows.flatMap((row) =>
                    row.slots.flatMap((slot) => {
                      const widget = config.widgets.find((item) => item.id === slot.widgetId);
                      if (!widget || widget.type === "note") return [];
                      const answered = resolvedMap.get(slot.widgetId);
                      return [{ id: slot.widgetId, scope: answered?.question?.scope }];
                    }),
                  ),
                );
                return (
                  <div key={page.number} className="flex flex-col">
                    <section
                      data-paper-page={page.number}
                      ref={(node) => {
                        if (node) sheetRefs.current.set(page.number, node);
                      }}
                      aria-label={t("reports.builderUi.paper.pageOf", {
                        page: page.number,
                        total: pages.length,
                      })}
                      className="report-paper relative flex flex-col"
                      style={{
                        width: PAPER[paper].width,
                        height: PAPER[paper].height,
                        padding: PAPER_MARGIN,
                      }}
                    >
                      {page.number === 1 ? (
                        <ReportHead
                          templateName={templateName}
                          templateDescription={templateDescription}
                          onRename={onRenameTemplate}
                          period={period}
                          generatedAt={generatedAt}
                          source={source}
                          comparedWith={comparedWith}
                          filterLine={filterLine}
                          /* ONE PLACE, NEVER TWO: with a cover the line stands there, so the head
                           says nothing — and `headHeight` above reserved nothing for it either. */
                          accounts={showCover ? null : accounts}
                        />
                      ) : (
                        <RunningHead templateName={templateName} period={period} />
                      )}

                      <div
                        /* HER 22px, AND THE SAME 22 `contentHeightOf` RESERVES. It was 14 here and
                         nothing at all there, so every sheet promised the blocks 14px it had
                         already spent on this gap. */
                        className="min-h-0 flex-1"
                        style={{
                          paddingTop: HEAD_GAP,
                          ...(page.scale < 1
                            ? { transform: `scale(${page.scale})`, transformOrigin: "top left" }
                            : {}),
                        }}
                      >
                        {!hasCards && page.number === 1 ? (
                          /* HER §29, AND IT SITS ON THE VEL — inside the paper margin, under the
                         ordinary report head. "Het lege vel is de enige plek waar uitleg vanzelf op
                         zijn plaats staat, want daar is toch nog niets te zien."

                         WHAT IT IS NOT: a tour. No steps, no balloons, no "got it", no progress
                         meter, no badge. And leeg beginnen is a TEXT LINK, not a fourth card —
                         "wie het niet weet, hoort niet in een gelijkwaardige keuze tussen iets en
                         niets geduwd te worden". */
                          <div
                            data-canvas-empty
                            data-first-time
                            data-paper-chrome
                            className="max-w-[520px]"
                          >
                            <h2 className="font-serif text-[19px] leading-tight text-text-primary">
                              {t("reports.builderUi.firstTime.title")}
                            </h2>
                            <p className="mt-[8px] text-[11.5px] leading-[1.6] text-text-secondary">
                              {t("reports.builderUi.firstTime.body")}
                            </p>
                            {noLinkedAccount ? (
                              /* HER §29, R3.11: "Zonder gekoppelde rekening staat er één blok boven
                                 de kaarten … Zonder die regel leest een nieuwe gebruiker zes lege
                                 blokken als een kapot product. Geen waarschuwingskleur: het is geen
                                 storing." So: the reason, the promise, the door — in the sheet's own
                                 ink, framed like a starter card, never a warning. */
                              <div
                                data-no-account-notice
                                className="mt-[14px] rounded-[6px] border border-border bg-bg-tint px-[14px] py-[11px]"
                              >
                                <p className="text-[13px] text-text-primary">
                                  {t("reports.builderUi.firstTime.noAccountTitle")}
                                </p>
                                <p className="mt-[3px] text-[11.5px] leading-[1.5] text-text-secondary">
                                  {t("reports.builderUi.firstTime.noAccountBody")}
                                </p>
                                <a
                                  href={noLinkedAccount.href}
                                  className="mt-[9px] inline-block rounded-[6px] border border-border-strong bg-bg-surface px-[11px] py-[5px] text-[11.5px] font-semibold text-text-primary transition-colors hover:bg-ctl-bg-hover"
                                >
                                  {noLinkedAccount.action ??
                                    t("reports.builderUi.firstTime.noAccountAction")}
                                </a>
                              </div>
                            ) : null}
                            <div className="mt-[18px] flex flex-col gap-[9px]">
                              {(starters ?? []).slice(0, 3).map((starter) => (
                                <button
                                  key={starter.id}
                                  type="button"
                                  data-starter={starter.id}
                                  onClick={() => onStartFrom?.(starter.id)}
                                  className="rounded-[6px] border border-border px-[14px] py-[11px] text-left transition-colors hover:bg-bg-tint"
                                >
                                  <span className="block text-[13px] text-text-primary">
                                    {starter.name}
                                  </span>
                                  <span className="mt-[3px] block text-[10.5px] leading-[1.5] text-text-secondary">
                                    {starter.why}
                                  </span>
                                  <span className="mt-[5px] block text-[10.5px] text-text-muted">
                                    {starter.size}
                                  </span>
                                </button>
                              ))}
                            </div>
                            {onStartBlank ? (
                              <button
                                type="button"
                                data-start-blank
                                onClick={onStartBlank}
                                className="mt-[14px] text-[11.5px] text-text-secondary underline decoration-border-strong underline-offset-4 hover:text-text-primary"
                              >
                                {t("reports.builderUi.firstTime.blank")}
                              </button>
                            ) : null}
                          </div>
                        ) : null}
                        {page.rows.length === 0 && hasCards ? (
                          /* A SHEET WITH NOTHING ON IT (§21). It exists on the canvas, with a dashed
                         edge and the sentence — and it does not go in the file, because "een blanco
                         vel in een bestand ziet eruit als een fout". */
                          <div
                            data-empty-page={page.number}
                            className="flex h-full flex-col items-center justify-center rounded-[6px] border border-dashed border-border-strong text-center"
                          >
                            {/* Her drawing (`pagina's beheren`): a heading over one sentence,
                                and one word for the thing — "het is een vel" (AUDIT A8). */}
                            <p data-empty-page-title className="text-[12.5px] text-text-secondary">
                              {t("reports.builderUi.paper.emptyPageTitle")}
                            </p>
                            <p className="mt-[5px] max-w-[300px] text-[11.5px] leading-[1.55] text-text-muted">
                              {t("reports.builderUi.paper.emptyPage")}
                            </p>
                          </div>
                        ) : null}
                        <div className="grid grid-cols-12 auto-rows-[58px] gap-4">
                          {page.rows.flatMap((row, rowIndex) => {
                            /* ONLY WHERE THERE IS A ROW TO ALIGN. A block standing alone on its row
                             takes whatever height its own head is; a floor there would be a number
                             with nothing to agree with. */
                            const headMin =
                              row.slots.length > 1
                                ? Math.max(
                                    0,
                                    ...row.slots.map((slot) => headHeights.get(slot.widgetId) ?? 0),
                                  )
                                : undefined;
                            return row.slots.flatMap((slot, slotIndex) => {
                              const widget = config.widgets.find(
                                (item) => item.id === slot.widgetId,
                              );
                              if (!widget) return [];
                              const line =
                                dropOnPage === null && dropAfter === widget.id
                                  ? [<InsertLine key={`drop-${widget.id}`} dropping />]
                                  : insertPreview && insertPreview.after === widget.id
                                    ? [<InsertLine key={`insert-${widget.id}`} />]
                                    : [];
                              return [
                                <SortableCanvasCard
                                  key={slot.rows ? `${widget.id}#${slot.rows.from}` : widget.id}
                                  widgetId={widget.id}
                                  updating={updating}
                                  /* THE TYPE'S OWN NAME, not the internal id (§20). An untitled block
                                 printed `w1` on the sheet — a key from the config, on paper. */
                                  title={
                                    String(widget.style?.title ?? "").trim() ||
                                    t(`reports.builderUi.widgetType.${widget.type}.label` as never)
                                  }
                                  widgetType={widget.type}
                                  window={slot.rows}
                                  continued={slot.continued}
                                  isLast={slot.last}
                                  {...neighbourPages(widget.id, page)}
                                  widget={widget}
                                  resolved={resolvedMap.get(widget.id)}
                                  period={period ?? null}
                                  w={slot.w}
                                  h={slot.h}
                                  selected={chosen.has(widget.id)}
                                  carriesScope={sheetCarriers.has(widget.id)}
                                  isLead={rowIndex === 0 && slotIndex === 0}
                                  onSelect={(additive) => onSelect(widget.id, additive)}
                                  onDelete={() => onDelete(widget.id)}
                                  onNoteChange={
                                    widget.type === "note" && onNoteChange
                                      ? (next) => onNoteChange(widget.id, next)
                                      : undefined
                                  }
                                  /* THE DATASET SAYS WHETHER ITS FIGURES CAN BE OPENED, and the
                                   canvas asks it the same question the printed document already
                                   asked. This handed the handler to every block, so a figure that
                                   reads no transactions at all was clickable — and the click went
                                   to an endpoint that answers `Datasource '…' does not support
                                   transaction drilldown` with a 422, which the pane turned into
                                   "Drilldown is mislukt" across the top of the screen.

                                   MEASURED BY THE OWNER, 2 September: *"Klik ik 'Vermogensverloop
                                   (geen transactiecijfer)', dan zegt hij bovenin 'Drilldown is
                                   mislukt'. Een blok dat geen transacties leest heeft geen
                                   onderliggende transacties — dan hoort de klik niets te doen,
                                   niet te falen."* An unstamped payload — an archived run — is
                                   simply not clickable, which is the honest answer for a frozen
                                   document.

                                   THE GATE IS WRITTEN TWICE AND THAT IS DELIBERATE: the shared
                                   renderer is `report-print-document.tsx`, a STOP path, so the one
                                   place both surfaces could ask from cannot be edited here. The
                                   two now read the same field; folding them into one is a job for
                                   whoever next has approval for that file. */
                                  onDrilldown={
                                    onDrilldown && resolvedMap.get(widget.id)?.drilldown_supported
                                      ? (row_) => onDrilldown(widget, row_)
                                      : undefined
                                  }
                                  warning={warningsByWidgetId?.get(widget.id)}
                                  headMin={headMin || undefined}
                                  onHeadHeight={reportHeadHeight}
                                />,
                                ...line,
                              ];
                            });
                          })}
                          {/* A REPORT WITH NO BLOCKS HAS NOTHING TO FOLLOW, so the line stands on
                            page 1 by itself. Every other case follows a block, including "nothing
                            selected" — which her second clause puts after the last one. */}
                          {insertPreview &&
                          insertPreview.after === null &&
                          (insertPreview.pages
                            ? page.number === pages.length
                            : page.number === 1) ? (
                            /* A WHOLE TEMPLATE ANNOUNCES ITSELF AFTER THE LAST SHEET (§25), with
                             how many sheets it brings — "Hier komen 3 pagina's". A single block
                             announces itself where it will land, which on an empty report is
                             page 1. Same line, two promises, and the count is what separates
                             them. */
                            <InsertLine key="insert-end" pages={insertPreview.pages} />
                          ) : null}
                        </div>
                      </div>

                      {/* ONE FOOTNOTE, ON THE LAST SHEET, ABOVE THE FOOTER. Her §1 gives it
                        both halves: the last page, and once. The footer beneath it belongs to
                        every page and says what the sheet is; this belongs to the report and says
                        what it could not convert. */}
                      {page.number === lastPrintedPage && appendixPages.length === 0 ? (
                        <PaperRateNotes
                          estimate={fxEstimateCurrencies ?? []}
                          stale={fxStaleCurrencies ?? []}
                        />
                      ) : null}
                      {printsSheet(page) ? (
                        <PaperFooter
                          templateName={templateName}
                          period={period}
                          pageNumber={printedNumberOf.get(page.number) ?? page.number}
                          pageCount={sheetCount}
                          filtered={filtered}
                        />
                      ) : null}
                    </section>
                    {/* WHAT THE SHEET IS, under the sheet — on the screen only, never on the file.
                    The footer inside the margin says `n / m` because that prints; this says which
                    physical sheet you are looking at, which is the question a reader has while
                    arranging pages and never afterwards. */}
                    <p
                      data-sheet-caption={page.number}
                      data-paper-chrome
                      className="mt-[18px] text-center text-[10.5px] text-text-muted"
                    >
                      {t("reports.builderUi.paper.pageOf", {
                        page: page.number,
                        total: sheetCount,
                      })}{" "}
                      · {t(`reports.builderUi.paper.sheet.${paper}` as never)}
                    </p>
                  </div>
                );
              })}
            </SortableContext>
          </DndContext>

          {/* THE APPENDIX SHEETS — the same paper, after the last content sheet.
              They carry `data-paper-appendix` rather than `data-paper-page` for one reason: every
              page action in this file (the chips, the menu, insert, duplicate, empty, the drop
              target) works on the pages a reader ARRANGES, and an appendix page is derived from the
              blocks rather than arranged. It is numbered, though — see `sheetCount` — because it
              prints. */}
          {appendixPages.map((page, index) => {
            /* THE SAME RULE ON AN APPENDIX SHEET (her A8, reading (a)): it is a sheet, so it says
               for itself what it counted. Order down the sheet is rows then slots, as above. */
            const sheetCarriers = carriesScopeWord(
              page.rows.flatMap((row) =>
                row.slots.flatMap((slot) => {
                  const entry = appendixById.get(slot.widgetId);
                  return entry
                    ? [{ id: slot.widgetId, scope: entry.resolved.question?.scope }]
                    : [];
                }),
              ),
            );
            return (
              <div key={`appendix-${page.number}`} className="flex flex-col">
                <section
                  data-paper-appendix={page.number}
                  ref={(node) => {
                    /* THE READOUT SAID `Pagina 3 van 3` WHILE THE FOOTER UNDER IT PRINTED `4 / 7`.
                     An appendix sheet is a sheet you scroll to, so it has to be able to become the
                     active one — otherwise the row beside the zoom stops counting where the chips
                     do and the paper keeps going. */
                    if (node) sheetRefs.current.set(pages.length + page.number, node);
                  }}
                  aria-label={t("reports.builderUi.paper.appendix")}
                  className="report-paper relative flex flex-col"
                  style={{
                    width: PAPER[paper].width,
                    height: PAPER[paper].height,
                    padding: PAPER_MARGIN,
                  }}
                >
                  <RunningHead templateName={templateName} period={period} />
                  {index === 0 ? (
                    /* WHAT THESE SHEETS ARE, once, on the first of them — and reserved in the same
                     breath, from `APPENDIX_CAPTION_HEIGHT`. */
                    <div
                      style={{ height: APPENDIX_CAPTION_HEIGHT }}
                      className="flex flex-col justify-end"
                    >
                      <p className="font-serif text-[17px] leading-tight text-text-primary">
                        {t("reports.builderUi.paper.appendix")}
                      </p>
                      <p className="mt-[4px] text-[10.5px] leading-[1.5] text-text-muted">
                        {t("reports.builderUi.paper.appendixLead")}
                      </p>
                    </div>
                  ) : null}
                  <div className="min-h-0 flex-1" style={{ paddingTop: HEAD_GAP }}>
                    <div className="flex flex-col" style={{ gap: ROW_GAP }}>
                      {page.rows.map((row) =>
                        row.slots.map((slot) => {
                          const entry = appendixById.get(slot.widgetId);
                          if (!entry) return null;
                          return (
                            <div
                              key={slot.rows ? `${slot.widgetId}#${slot.rows.from}` : slot.widgetId}
                              style={{ height: slot.h * ROW_HEIGHT + (slot.h - 1) * ROW_GAP }}
                            >
                              <AppendixCard
                                entry={entry}
                                window={slot.rows}
                                continued={slot.continued}
                                {...appendixNeighbourPages(slot.widgetId, page)}
                                period={period ?? null}
                                carriesScope={sheetCarriers.has(slot.widgetId)}
                              />
                            </div>
                          );
                        }),
                      )}
                    </div>
                  </div>
                  {page.number === appendixPages.length ? (
                    <PaperRateNotes
                      estimate={fxEstimateCurrencies ?? []}
                      stale={fxStaleCurrencies ?? []}
                    />
                  ) : null}
                  <PaperFooter
                    templateName={templateName}
                    period={period}
                    pageNumber={printedPages + page.number}
                    pageCount={sheetCount}
                    filtered={filtered}
                  />
                </section>
                <p
                  data-sheet-caption={pages.length + page.number}
                  data-paper-chrome
                  className="mt-[18px] text-center text-[10.5px] text-text-muted"
                >
                  {t("reports.builderUi.paper.pageOf", {
                    page: pages.length + page.number,
                    total: sheetCount,
                  })}{" "}
                  · {t(`reports.builderUi.paper.sheet.${paper}` as never)}
                </p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
