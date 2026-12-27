"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { saveBlobAsFile } from "@/lib/download-blob";
import { api } from "@/lib/api";
import {
  useCreateReportTemplate,
  useDeleteReportTemplate,
  usePreviewReportTemplate,
  useReportTemplateVersions,
  useRestoreReportVersion,
  useReportSubscriptions,
  useReportTemplates,
  useShareReportPdf,
  useTransactionsDateRange,
  useUpdateReportTemplate,
} from "@/hooks/use-api";
import { useAccounts } from "@/hooks/queries/accounts";
import { bankLinkHref, useBankRoute } from "@/lib/bank-route";
import { useCategories } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import type {
  ReportPdfExportRequest,
  ReportResolvedWidget,
  ReportTemplateConfig,
  ReportTemplateDatasource,
  ReportTemplateRecord,
  ReportTemplateWidget,
  ReportWidgetType,
} from "@/lib/types";
import { FloatingInspector } from "./floating-inspector";
import { LayoutGridCanvas } from "./layout-grid-canvas";
import { mergeResolved, planResolution, widgetQuestion } from "./resolution-scope";
import { RenderPreviewPane, mapBackendWarnings } from "./render-preview-pane";
import { workbookLabels } from "./workbook-labels";
import { useUndoToast } from "@/components/ui/undo-toast";
import { ErrorState } from "@/components/dashboard/error-state";
import { readList } from "@/components/mobile/answer-shape";
import { unattributedWarnings, warningsByWidget } from "./widget-warnings";
import { ReportCaveats } from "./report-caveats";
import type { DatasetRow } from "./report-print-document";
import {
  galleryAskId,
  galleryProbeConfig,
  isGalleryWidgetId,
  leadWidgetOf,
  scopeOfConfig,
  REPORT_TEMPLATE_PRESETS,
  localizePresetText,
} from "./template-presets";
import { ReportSaveAsDialog, type SaveAsKind } from "./report-save-as-dialog";
import { TemplateLibrary, type LibraryTemplateItem } from "./template-library";
import { ReportExportDialog, type ReportExportOptions } from "./report-export-dialog";
import { ReportExcelDialog, type ReportExcelOptions } from "./report-excel-dialog";
import { deleteReportDialogCopy } from "./delete-report-dialog";
import { ReportVersionsDialog } from "./report-versions-dialog";
import { pagesAfterMove, pagesAfterReorder, type PageTarget } from "./page-moves";
import { compositionOf } from "./template-composition";
import { destinationOf } from "./move-announcement";
import { MultiSelectionPanel } from "./multi-selection-panel";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { WidgetPalette, paletteMatches } from "./widget-palette";
import { WidgetPropertiesPanel } from "./widget-properties-panel";
import { ownWindowOf } from "./block-span";
import {
  ReportFilterFlyout,
  reportFilterCount,
  type ReportFilterValue,
} from "./report-filter-flyout";
import { ReportArchiveVault } from "./report-archive-vault";
import { saveSignature, structuralSignature } from "./report-autosave";
import { ReportSaveStateLine } from "./report-save-state";
import { useReportAutosave } from "./use-report-autosave";
import {
  PANEL_LANE,
  footprintOf,
  headHeightOf,
  paginateFittedToRows,
  insertPageAfter,
  insertionIndexOf,
  movePage,
  pagesOf,
  sheetsFittedToRows,
  removePage,
  pagesWithBlock,
  sizeOf,
  type PaperSize,
} from "./report-paper";
import { coveredAccounts } from "./cover-scope";
import { useWindowBand } from "./use-window-band";
import { useReportHistory, useReportShortcuts } from "./use-report-shortcuts";
import { useReportLease } from "./use-report-lease";
import { ReportScheduleDialog } from "./report-schedule-dialog";
import {
  cn,
  formatDateTime,
  formatPaperPeriod,
  formatPaperPeriodShort,
  lastWholeMonths,
} from "@/lib/utils";
import { todayIso } from "@/lib/dates";
import { printFailureKey } from "@/lib/report-print-failure";

interface LocalTemplate {
  id: string;
  name: string;
  description: string;
  config: ReportTemplateConfig;
  persistedId: string | null;
  source: "local" | "saved" | "system";
  updatedAt: string | null;
  isBuiltin: boolean;
  /**
   * THE THIRD CONCEPT the shelf needed (her §10's `Opslaan als sjabloon`).
   *
   * The rail held two ideas — Balance's fourteen and the reports you saved — and her menu offers
   * three acts. An own template is neither: it is yours, so it is not one of the fourteen, and it
   * is a TEMPLATE, so choosing it adds rather than opens. It rides on the record's existing
   * `category` column; there is no schema change behind it.
   */
  ownTemplate?: boolean;
  /**
   * WHICH ROW THIS DRAFT WAS FORKED FROM, when it is the editable copy of one of Balance's own.
   *
   * The fork gives the draft a NEW local id, and the resolve guard compares the id an answer was
   * asked for against the id on screen, so without this the first edit dropped the resolve in flight.
   *
   * The fork is not the reader moving to another report; it is the same report becoming editable.
   * This field is what lets the guard tell those two apart.
   */
  forkedFrom?: string;
}

/** The `category` an own template is filed under — the one value that makes a saved row a template. */
const OWN_TEMPLATE_CATEGORY = "user_template";

/* THREE DESTINATIONS, because her `···` names three (§10): "Naar archief" and "Terugkerend
   versturen" must not lead to the same screen. */
type StudioView = "builder" | "archive";

/** What stands between the top of the window and the paper when nothing else is known: the
 *  brand bar, her band 2 and the chip row. The reveal reads the chip row's own stuck edge instead
 *  (`chromeAbovePaper`); this is the fallback for a canvas with no row yet: 77 + 55 + 46. */
const CHROME_ABOVE_PAPER = 178;

/** The edge a revealed sheet lands under: the page-chip row's stuck bottom, plus a breath. */
function chromeAbovePaper(): number {
  const chips = document.querySelector<HTMLElement>("[data-paper-chips]");
  if (!chips) return CHROME_ABOVE_PAPER;
  const top = parseFloat(getComputedStyle(chips).top);
  return (Number.isFinite(top) ? top : 0) + chips.getBoundingClientRect().height + 12;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/**
 * A config with some blocks taken out of it — widgets, layout AND page assignment, and nothing else
 * touched.
 *
 * ONE FUNCTION, because the single delete rebuilt the config from `{widgets, layout}` and dropped
 * `pages` (§21) and `filters` (§23): a filtered report widened to everything when a block was removed.
 * @internal Test seam (#1560): the delete is tested on the config alone.
 */
export function withoutWidgets(
  config: ReportTemplateConfig,
  doomed: Set<string>,
): ReportTemplateConfig {
  return {
    ...config,
    widgets: config.widgets.filter((widget) => !doomed.has(widget.id)),
    layout: normalizeLayout(config.layout.filter((slot) => !doomed.has(slot.widgetId))),
    ...(config.pages
      ? {
          pages: config.pages
            .map((sheet) => sheet.filter((id) => !doomed.has(id)))
            .filter((sheet) => sheet.length > 0),
        }
      : {}),
  };
}

/**
 * The config after a drag put the blocks in `orderedWidgetIds`. Everything the drag did not touch
 * stays — the report filter (§23), the comparison switch, the page assignment (§21) — so a narrowed
 * report never widens on a drag. With an explicit assignment the dragged block also takes the place
 * it was dropped on.
 * @internal Test seam (#1560): the drag is tested on the config alone.
 */
export function reorderedConfig(
  config: ReportTemplateConfig,
  orderedWidgetIds: string[],
  landed?: { activeId: string; overId: string },
): ReportTemplateConfig {
  const widgetMap = new Map(config.widgets.map((widget) => [widget.id, widget]));
  const layoutMap = new Map(config.layout.map((item) => [item.widgetId, item]));
  const widgets = orderedWidgetIds
    .map((widgetId) => widgetMap.get(widgetId))
    .filter((widget): widget is ReportTemplateWidget => Boolean(widget));
  const layout = orderedWidgetIds
    .map((widgetId) => layoutMap.get(widgetId))
    .filter((item): item is ReportTemplateConfig["layout"][number] => Boolean(item))
    .map((item) => ({ ...item }));
  return {
    ...config,
    widgets,
    layout: normalizeLayout(layout),
    ...(config.pages && landed
      ? { pages: pagesAfterReorder(config.pages, landed.activeId, landed.overId, orderedWidgetIds) }
      : {}),
  };
}

function normalizeLayout(layout: ReportTemplateConfig["layout"]): ReportTemplateConfig["layout"] {
  let cursorX = 0;
  let cursorY = 0;
  let rowHeight = 0;

  return layout.map((item) => {
    const w = clamp(item.w, 3, 12);
    const h = clamp(item.h, 2, 7);

    if (cursorX + w > 12) {
      cursorX = 0;
      cursorY += rowHeight;
      rowHeight = 0;
    }

    const positioned = {
      widgetId: item.widgetId,
      x: cursorX,
      y: cursorY,
      w,
      h,
    };

    cursorX += w;
    rowHeight = Math.max(rowHeight, h);
    return positioned;
  });
}

function cloneConfig(config: ReportTemplateConfig): ReportTemplateConfig {
  return JSON.parse(JSON.stringify(config)) as ReportTemplateConfig;
}

function initialTemplates(): LocalTemplate[] {
  return REPORT_TEMPLATE_PRESETS.map((preset) => ({
    id: preset.id,
    name: preset.name,
    description: preset.description,
    config: cloneConfig(preset.config),
    persistedId: null,
    source: "local",
    updatedAt: null,
    isBuiltin: true,
  }));
}

/**
 * `Rapport · augustus 2026`, WHICH IS HER NAME FOR IT (§29).
 *
 * Her ruling: "wie leeg begint krijgt `Rapport · augustus 2026`, ter plekke te hernoemen. **Nooit
 * *Naamloos*** — dat is een lege plek met een woord erin." A numbered placeholder is no better.
 *
 * THE WORD COMES FROM A KEY ALREADY TRANSLATED in all twenty-two locales: the one the archive and the
 * printed head use for a report with no name of its own.
 */
function buildBlankTemplate(
  t: (key: string, vars?: Record<string, string | number>) => string,
  period: string,
): LocalTemplate {
  return {
    id: `blank_${Date.now()}`,
    name: `${t("reports.builderUi.archiveReportName")} · ${period}`,
    description: t("reports.builderUi.blankTemplateDesc"),
    persistedId: null,
    source: "local",
    updatedAt: null,
    isBuiltin: false,
    config: {
      layout: [],
      widgets: [],
    },
  };
}

/** One step of the undo stack: the composition and the window its figures were for. */
type HistoryEntry = {
  config: ReportTemplateConfig;
  period: { fromDate: string; toDate: string };
};

function mapTemplateRecordToLocal(template: ReportTemplateRecord): LocalTemplate {
  return {
    id: template.id,
    persistedId: template.id,
    name: template.name,
    description: template.description ?? "",
    config: cloneConfig(template.config_json),
    source: template.is_system ? "system" : "saved",
    updatedAt: template.updated_at,
    isBuiltin: template.is_system,
    ownTemplate: !template.is_system && template.category === OWN_TEMPLATE_CATEGORY,
  };
}

function buildEditableDraftFromTemplate(template: LocalTemplate): LocalTemplate {
  const draftSuffix = Math.random().toString(36).slice(2, 8);
  return {
    id: `draft_${Date.now()}_${draftSuffix}`,
    name: template.name,
    description: template.description,
    config: cloneConfig(template.config),
    persistedId: null,
    source: "local",
    updatedAt: null,
    isBuiltin: false,
    forkedFrom: template.id,
  };
}

function nextWidgetId(widgets: ReportTemplateWidget[]): string {
  const max = widgets
    .map((widget) => Number.parseInt(widget.id.replace(/^w/, ""), 10))
    .filter((value) => Number.isFinite(value))
    .reduce((acc, value) => Math.max(acc, value), 0);
  return `w${max + 1}`;
}

/**
 * The default datasource per widget type.
 *
 * A TABLE rather than an if-chain, with `satisfies Record<ReportWidgetType, …>`: a missing type is a
 * COMPILE error, where the if-chain let `custom_kpi`, `sankey` and `statement` fall through to
 * `cashflow_by_category` and render blank (DEFECT 4).
 */
/* EVERY TYPE THAT READS DATA, and `note` is deliberately not among them: it is the one block with
   no datasource at all (§22), so `Exclude` here is the type-level form of that fact rather than a
   gap somebody forgot to fill. */
const WIDGET_DEFAULTS = {
  scatter: {
    key: "transaction_volume_trend",
    dimensions: ["month"],
    metrics: ["volume", "transaction_count"],
    filters: { exclude_internal: true },
  },
  radar: {
    key: "budget_vs_actual_envelope",
    dimensions: ["category"],
    metrics: ["actual", "budget", "utilization_pct"],
    filters: { exclude_internal: true },
  },
  stacked_bar: {
    key: "income_vs_expense_trend",
    dimensions: ["month"],
    metrics: ["income", "expense", "net"],
    filters: { exclude_internal: true },
  },
  line: {
    key: "income_vs_expense_trend",
    dimensions: ["month"],
    metrics: ["income", "expense", "net"],
    filters: { exclude_internal: true },
  },
  /* ONE VALUE, BECAUSE A RING DRAWS ONE: two metrics drew one answer while the legend and the
     "Aandeel van" line read different columns. */
  pie: {
    key: "top_categories_by_spend",
    dimensions: ["category"],
    metrics: ["expense"],
    filters: { exclude_internal: true },
  },
  kpi: {
    key: "income_vs_expense_trend",
    dimensions: ["month"],
    metrics: ["net"],
    filters: { exclude_internal: true },
  },
  // Was unreachable. This is the value the dead branch intended.
  custom_kpi: {
    key: "income_vs_expense_trend",
    dimensions: ["month"],
    metrics: ["net"],
    filters: { exclude_internal: true },
  },
  table: {
    key: "top_merchants_by_volume",
    dimensions: ["merchant"],
    metrics: ["amount", "transaction_count"],
    filters: { exclude_internal: true },
  },
  area: {
    key: "net_worth_history",
    dimensions: ["month"],
    metrics: ["net_worth"],
    filters: { exclude_internal: true },
  },
  /* HER §30: the drawing's own block, `Saldoverloop` over twelve months. One series, one
     dimension, and the lookback on the FILTERS rather than the style, because it moves the window
     the planner reads and `widgetQuestion` compares filters, not style. */
  sparkline: {
    key: "net_worth_history",
    dimensions: ["month"],
    metrics: ["net_worth"],
    filters: { exclude_internal: true, lookback: 12 },
  },
  bar: {
    key: "cashflow_by_category",
    dimensions: ["month", "category"],
    metrics: ["income", "expense", "net"],
    filters: { exclude_internal: true },
  },
  // Had no branch at all: a money-flow diagram needs a source and a target dimension,
  // and the old fallback gave it one of each plus a single metric, so it rendered blank.
  sankey: {
    key: "cashflow_by_category",
    dimensions: ["month", "category"],
    metrics: ["income", "expense", "net"],
    filters: { exclude_internal: true },
  },
  /* A STATEMENT IS DRAWN AS A STATEMENT. The renderer's statement branch reads `kind`, `group`,
     `amount`, `previous` and `delta_pct` off its rows and, with `Regels` on `Hoofdregels`, keeps
     the rows whose kind is `total`; the income-versus-expense trend has no kind on any row and drew
     two column heads and nothing under them. */
  statement: {
    key: "profit_loss",
    dimensions: ["line"],
    metrics: ["amount", "previous", "delta_pct"],
    filters: { exclude_internal: true, compare_to: "previous_period" },
  },
  /* #1668: the Insights table, answered by the page's own service. It has no dimensions or
     metrics to choose; the lens is its one question, on the filters because it changes what the
     planner reads. */
  years_table: {
    key: "insights_years",
    dimensions: [],
    metrics: [],
    filters: { lens: "year" },
  },
} satisfies Record<Exclude<ReportWidgetType, "note">, ReportTemplateDatasource>;

/**
 * THE STATE HER OWN INSPECTOR IS DRAWN IN, for a block that is new.
 *
 * Her §20 draws `Regels` with `Hoofdregels` selected. A statement saved before that chip existed
 * carries no opinion, and the renderer reads a missing value as `all` — which is exactly what such
 * a report already prints. Putting her default HERE rather than in the renderer is the difference
 * between "a new block starts the way she drew it" and "every saved report silently lost its
 * detail lines the day a control appeared".
 */
const DEFAULT_STYLE: Partial<Record<ReportWidgetType, Record<string, unknown>>> = {
  statement: { statementRows: "main" },
};

function defaultDatasourceFor(type: Exclude<ReportWidgetType, "note">): ReportTemplateDatasource {
  return WIDGET_DEFAULTS[type];
}

/* THE INSTALLATION'S DAY (`lib/dates.todayIso`, #1799), not the UTC one: `toISOString()` returns
   YESTERDAY between midnight and 02:00 in Amsterdam, and the range would start a month early. */

function firstOfCurrentMonthIso(): string {
  // The first of the current month IS a one-month window, and the board has one definition of
  // those since her ruling of 13 August.
  return lastWholeMonths(1);
}

export function ReportBuilderStudio({
  initialTemplateId,
  initialView = "builder",
  onViewChange,
}: {
  initialTemplateId?: string;
  /** Where the studio opens. Insights' *Archief* asks for the archive (her brief of 25 September
   *  2026, §11); the studio's own buttons move between the two from there. */
  initialView?: StudioView;
  /** Told which of the two is on screen, so the page around it shows one way back, not two. */
  onViewChange?: (view: StudioView) => void;
}) {
  const t = useT();
  /* CONTROLLED FROM HERE so the inspector's *Filter openen* (§23) can open the same panel the
     bar button opens. Two ways in, one surface. */
  const [filterOpen, setFilterOpen] = useState(false);
  const { data: accounts } = useAccounts();
  /* THE WAY TO A FIRST ACCOUNT IS THE INSTALLATION'S (#1832): Enable Banking's settings, SimpleFIN
     Bridge's, or the statement import where no bank link reaches. Both doors below read it. */
  const { route: bankRoute } = useBankRoute();
  const bankLink = {
    href: bankLinkHref(bankRoute),
    action: bankRoute === "import" ? t("connectBank.routeImportAction") : undefined,
  };
  const { data: categories } = useCategories();
  /* WHERE THE LEDGER BEGINS, for the compared window in the sheet's head (#1538). The period
     picker reads the same query, so this is a second reader of one cache entry, not a request. */
  const { data: dateRange } = useTransactionsDateRange();
  /* THE SEVEN THINGS THAT HAPPEN AFTER A SAVE go through the app's own bar (her ruling: "geen nieuw
     patroon voor dit scherm") — including the fork of a system template into a copy of your own,
     whose weight is in the sentence, not in the channel. */
  const showToast = useUndoToast();
  const confirm = useConfirm();
  const [templates, setTemplates] = useState<LocalTemplate[]>(() => initialTemplates());
  const [activeTemplateLocalId, setActiveTemplateLocalId] = useState<string>(
    initialTemplateId || "household_cashflow",
  );
  /* A REF, NOT THE STATE, because the check that uses it happens inside a closure created before
     the reader clicked: `activeTemplateLocalId` in there is the value at call time and would always
     match itself. Kept in step on every render. */
  const activeTemplateLocalIdRef = useRef(activeTemplateLocalId);
  activeTemplateLocalIdRef.current = activeTemplateLocalId;
  /* NOTHING IS SELECTED AT REST: "de inspecteur bestaat alleen als er iets geselecteerd is". An
     open inspector would stand over the period chip, the PDF button and Bijwerken at 1440. */
  /* THE SELECTION IS A LIST (§2 of `besluiten/ANTWOORD-leeg-blok-selectie-ongedaan.md`): "shift-klik
     of cmd-klik voegt een blok aan de selectie toe, en haalt het er weer af".

     THE SINGLE ID STAYS THE ONE EVERYTHING ELSE READS, derived from the head of the list. Thirteen
     call sites set a selection and every one of them means "this one, alone"; widening all of them
     to sets would have been thirteen chances to get the same thing wrong. */
  const [selectedWidgetIds, setSelectedWidgetIds] = useState<string[]>([]);
  const selectedWidgetId = selectedWidgetIds[0] ?? null;
  const setSelectedWidgetId = useCallback(
    (id: string | null) => setSelectedWidgetIds(id ? [id] : []),
    [],
  );

  /** Shift- or cmd-click: in if it is out, out if it is in. */
  const toggleSelected = useCallback((id: string) => {
    setSelectedWidgetIds((current) =>
      current.includes(id) ? current.filter((other) => other !== id) : [...current, id],
    );
  }, []);
  /* ONE SEARCH TERM FOR THE WHOLE RAIL (her §8). The field is drawn by the template list, and the
     block palette below it answers the same term. */
  const [libraryQuery, setLibraryQuery] = useState("");
  /* WHICH OF THE RAIL'S TWO LISTS IS OPEN. Her §8 gives the rail two headings with their counts,
     not two open lists: fourteen report rows are 2.520px of column, and a new block would sit
     four screens down the rail.

     SEARCHING OPENS BOTH, because that is the one moment her sentence about the counts is about:
     "Nul treffers in één groep is zelf een uitkomst en blijft staan (SJABLONEN · 0) — zo zie je dat
     er wel een blok maar geen sjabloon voor is." You cannot see that with one list folded. */
  const [railSection, setRailSection] = useState<"templates" | "blocks">("templates");
  /* THE BLOCK YOU JUST ADDED, UNTIL THE SCREEN HAS SHOWN IT. A new block lands after the selection
     or at the end of the last page, which on a report of three pages is off the screen; without
     this a sighted reader would see the paper not change. */
  const [reveal, setReveal] = useState<{ id: string; place: "block" | "page" } | null>(null);
  /* WHERE THE READER PUT THE INSPECTOR. Held here rather than in the panel because the panel is
     unmounted whenever nothing is selected — so a position kept inside it lasted exactly one
     block. `null` means "wherever the selected block is", which is where it opens. */
  const [inspectorAt, setInspectorAt] = useState<{ x: number; y: number } | null>(null);

  /**
   * WHETHER THE REPORT CARRIES A COVER, held here because two surfaces ask it.
   *
   * `null` is her rule (`ANTWOORD-voorblad.md`: automatic from three pages), not "off" — so a
   * report that grows to three pages still gets one without anybody pressing anything, and a
   * reader who has answered keeps their answer while the page count moves under it.
   *
   * The screen and the PDF dialog read the SAME value, so the two cannot disagree about whether the
   * file opens on a cover (§13: "wat je op het canvas ziet, is wat er in het bestand komt").
   */
  /* THE DATA APPENDIX (`report-appendix.ts`), the owner's ruling of 3 September: it comes back,
     drawn by the canvas, because "een cijfer dat je niet kunt natrekken is precies wat we overal
     hebben opgeruimd". `null` is "nobody has answered", and the answer to that is ON — the same
     shape `coverChoice` uses, and for the same reason: a reader's choice must be able to differ
     from the default in both directions. */
  const [appendixChoice, setAppendixChoice] = useState<boolean | null>(null);
  /** An export the dialog has answered, waiting for the canvas to be drawn on those answers. */
  const [pendingExport, setPendingExport] = useState<ReportExportOptions | null>(null);
  const railSearching = libraryQuery.trim().length > 0;
  const [fromDate, setFromDate] = useState<string>(() => firstOfCurrentMonthIso());
  const [toDate, setToDate] = useState<string>(() => todayIso());
  const [error, setError] = useState<string | null>(null);
  /* HER §19 ON A REFRESH THAT FAILS: "de oude cijfers en de oude tijd blijven staan; onder de
     balk staat `niet bijgewerkt · opnieuw proberen`. Nooit lege blokken." This is that flag. */
  const [refreshFailed, setRefreshFailed] = useState(false);
  const [generatedConfig, setGeneratedConfig] = useState<ReportTemplateConfig | null>(null);
  const [generatedWidgets, setGeneratedWidgets] = useState<ReportResolvedWidget[]>([]);
  /* The FX caveat belongs to the whole render, not to a widget, so it lives beside the widgets
     rather than inside them: the export scrapes the preview's DOM, so whatever the preview
     stamps is what the downloaded PDF and the emailed one both carry. */
  const [fxEstimateCurrencies, setFxEstimateCurrencies] = useState<string[]>([]);
  const [fxStaleCurrencies, setFxStaleCurrencies] = useState<string[]>([]);
  const [generationWarnings, setGenerationWarnings] = useState<string[]>([]);
  const [generatedAt, setGeneratedAt] = useState<string | null>(null);
  /* WHICH TEMPLATE ROW THE POINTER IS OVER — her §25 draws the insert line after the last page
     while you hover, with the page count on it, so the promise is made before the click. */
  const [templateHover, setTemplateHover] = useState<string | null>(null);
  /**
   * THE ORDER OF THE RESOLVES, PER BLOCK.
   *
   * A template can be ADDED to the report on the canvas (§25) without changing its id, so two
   * resolves for one report are routinely in flight, and `mutateAsync` cannot be cancelled. PER
   * BLOCK, not per response: the two answers are about different blocks (the ones a template
   * brought, the ones that were there), and dropping the older wholesale left the first set empty.
   *
   * So an answer is accepted for every block no NEWER answer has been applied to, and refused for
   * the rest.
   */
  const resolveSeqRef = useRef(0);
  const appliedSeqByWidget = useRef(new Map<string, number>());
  const acceptFresh = useCallback((seq: number, fresh: ReportResolvedWidget[]) => {
    const applied = appliedSeqByWidget.current;
    const kept = fresh.filter((widget) => seq >= (applied.get(widget.widget_id) ?? 0));
    for (const widget of kept) applied.set(widget.widget_id, seq);
    return kept;
  }, []);
  /* WHICH SAVE THE READER ASKED FOR, or null. One dialog serves both of her §10 items. */
  const [saveAsKind, setSaveAsKind] = useState<SaveAsKind | null>(null);
  /* HER §24 DIALOG, per report: one schedule hangs on the saved report on the sheet. */
  const [scheduleOpen, setScheduleOpen] = useState(false);
  /** `Bijwerken` in flight — the canvas shimmers its block bodies for exactly this long (§19). */
  const [updatingFigures, setUpdatingFigures] = useState(false);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [isExportingXlsx, setIsExportingXlsx] = useState(false);
  const [studioView, setStudioView] = useState<StudioView>(initialView);
  useEffect(() => onViewChange?.(studioView), [studioView, onViewChange]);
  /* TWO WIDTHS. Above her floor the lane stands beside the sheet; below it, under the sheet. */
  const { band } = useWindowBand();
  const stacked = band === "stacked";
  /* WHAT A STEP BACK RESTORES — her NALOOP ruling: "Ongedaan maken geldt overal: toevoegen,
     verplaatsen, elke instelling in de inspecteur, de periode, het filter en alle pagina-acties."
     The period is not in the config (the pane owns it), so the snapshot carries it beside. */
  const history = useReportHistory<HistoryEntry>();
  /* THE PERIOD A STEP BACK HANDS THE PANE, with a sequence so the same window can be handed
     twice. Null until the first undo that moves the period. */
  const [periodRestore, setPeriodRestore] = useState<{
    fromDate: string;
    toDate: string;
    seq: number;
  } | null>(null);
  const restoringPeriodRef = useRef<string | null>(null);
  /* ONE SNAPSHOT PER TEXT RUN: the title and the note text reach `updateWidget` on every
     character, and a snapshot each would fill a fifty-deep stack with one word. */
  const textRunRef = useRef<string | null>(null);

  /* WHICH HALF OF THE ONE PANEL IS SHOWING. Selecting a block moves it to "settings" — with
     the two behind tabs, a thread pointing at a panel hidden behind the other tab is a thread
     pointing at nothing. */
  /* A FIGURE CLICKED ON THE CANVAS. The canvas is the visible report since the printed one
     moved off screen (#694), so this is where a reader opens the transactions behind a
     number. The request travels down to the pane, which already holds the machinery. */
  const [drilldownRequest, setDrilldownRequest] = useState<{
    widget: ReportTemplateWidget;
    row: DatasetRow;
  } | null>(null);
  const [shareNotice, setShareNotice] = useState<string | null>(null);

  const templatesQuery = useReportTemplates();
  /* A TEMPLATES ANSWER THAT IS NOT A LIST IS NO SAVED REPORTS (#1792), under the error sentence
     a failed read gets: `.map` on it threw and took the builder down. */
  const { rows: savedTemplates, failed: templatesFailed } = readList(templatesQuery);
  const previewMutation = usePreviewReportTemplate();
  /* THE GALLERY PROBE (#688, her `3f`) — its OWN mutation instance on purpose. It shares nothing
     with the canvas resolve: a gallery that cannot be drawn is a gallery without pictures, never a
     page-level error, and its pending state must not make the export buttons look busy. */
  const galleryMutation = usePreviewReportTemplate();
  const [leadAnswers, setLeadAnswers] = useState<Map<string, ReportResolvedWidget>>(new Map());
  const createTemplateMutation = useCreateReportTemplate();
  const updateTemplateMutation = useUpdateReportTemplate();
  const deleteTemplateMutation = useDeleteReportTemplate();
  const shareReportMutation = useShareReportPdf();

  /* The schedules, read here for one sentence: the delete dialog names a send that stops. */
  const subscriptionsQuery = useReportSubscriptions();

  const activeTemplate = useMemo(
    () => templates.find((item) => item.id === activeTemplateLocalId) ?? templates[0],
    [templates, activeTemplateLocalId],
  );

  const activePersistedTemplateId = activeTemplate?.persistedId ?? null;
  const versionsQuery = useReportTemplateVersions(activePersistedTemplateId);
  /* THE SOFT LOCK (§19). One edits, the rest watch and can take over with one button. */
  const lease = useReportLease(activePersistedTemplateId);

  /* THE REPORT AS IT IS RIGHT NOW, for the callbacks that run on a timer. An autosave fires 800 ms
     after a keystroke and a version ninety seconds after the last one; a closure capturing
     `activeTemplate` would save the report as it stood when the timer was armed. */
  const activeTemplateRef = useRef(activeTemplate);
  activeTemplateRef.current = activeTemplate;

  /** The state as it stands, for the stack: the config and the window the figures are for. */
  function remember(config: ReportTemplateConfig) {
    history.remember({ config: cloneConfig(config), period: { fromDate, toDate } });
  }

  /* A REPORT THAT SAVES ITSELF (her BOUWERSCHERM.md section 19) — ONCE IT IS A REPORT.
     The owner overrides her §19's first step: *"Er mag NOOIT automatisch een sjabloon bijkomen,
     want dan staan er over een maand duizenden. Bewaren is een keuze — vraag het, of doe het pas
     als ik het zeg."* Her §19 promises that work is never lost, not that every touch of a shipped
     template mints a new report under the same name.

     So the two halves come apart. Autosave keeps a report that EXISTS up to date — no keystroke is
     ever lost, which is her rule intact. Bringing a report INTO existence is now one act by the
     reader: `saveTemplateAsNew`, reachable from the save line itself, which is where the state
     that says "not saved" already stood saying nothing about it. */
  const autosaveEnabled = Boolean(activeTemplate?.persistedId);
  const autosaveSignature = activeTemplate
    ? saveSignature({
        name: activeTemplate.name,
        description: activeTemplate.description,
        config: activeTemplate.config,
      })
    : "";
  const autosaveStructural = activeTemplate ? structuralSignature(activeTemplate.config) : "";

  /**
   * AUTOSAVE UPDATES; IT DOES NOT CREATE.
   *
   * Creating is `saveTemplateAsNew`, and nothing calls it on a timer: creating on a builtin's first
   * keystroke put a new row on the shelf under the same name, every session.
   */
  const persistActiveTemplate = useCallback(async () => {
    const template = activeTemplateRef.current;
    if (!template?.persistedId || template.source === "system") return;
    /* A REPORT WITH NO BLOCKS IS NOT A REPORT YET, and the backend says so (`config_json.widgets
       must be a non-empty list`, a 422 nothing on the screen would mention). The name is not lost:
       it stays in the draft and goes up with the first block. */
    if (template.config.widgets.length === 0) return;

    const updated = await updateTemplateMutation.mutateAsync({
      templateId: template.persistedId,
      body: {
        name: template.name,
        description: template.description || null,
        config_json: template.config,
      },
    });
    const next = mapTemplateRecordToLocal(updated);
    /* THE ANSWER IS THE REPORT AS IT WAS SENT (#2537). A change made while this was in flight
       stays: replacing it with the answer dropped the change, and the autosave, which records what
       it sent as saved, then saw nothing left to send. */
    const sent = saveSignature(template);
    setTemplates((prev) =>
      prev.map((item) => (item.id === template.id && saveSignature(item) === sent ? next : item)),
    );
    setActiveTemplateLocalId(next.id);
  }, [updateTemplateMutation]);

  /* BOUND TO THE ID AT RENDER, NOT READ FROM THE REF AT CALL: by the time the hook calls this the
     report is LEFT, and the ref holds the one that was opened. */
  const closeActiveVersion = useMemo(() => {
    const persistedId = activePersistedTemplateId;
    if (!persistedId) return null;
    return async () => {
      await api.reports.closeTemplateVersion(persistedId);
    };
  }, [activePersistedTemplateId]);

  const {
    status: saveStatus,
    retry: retrySave,
    isUnsaved,
  } = useReportAutosave({
    reportKey: activeTemplateLocalId ?? "none",
    signature: autosaveSignature,
    structural: autosaveStructural,
    enabled: autosaveEnabled,
    initialSavedAt: activeTemplate?.updatedAt ? Date.parse(activeTemplate.updatedAt) : null,
    save: persistActiveTemplate,
    closeVersion: closeActiveVersion,
    lost: lease.isWatching,
  });

  /**
   * BRING THE BLOCK THAT WAS JUST ADDED ONTO THE SCREEN.
   *
   * `[data-paper-page]` scopes this to the canvas on purpose: the export source is a second copy
   * of the same document, off screen and carrying the same `data-widget-id`, and it is the first
   * match in the DOM. Scrolling to that one moves nothing and reports success.
   *
   * The node does not exist yet when the state is set, so this waits for frames rather than
   * assuming one — and gives up after twenty of them rather than looping on a block that never
   * arrives (a note added while the canvas is between resolves).
   */
  /* THE SAME THING ON ARRIVAL, ONCE. The builder opens on whichever report was last active, and
     that report's cover is what the top of the canvas holds. A ref rather than a state flag: this
     must happen on the first canvas that has blocks and never again, and a dependency list cannot
     say "once". */
  const shownFirstPageRef = useRef(false);
  useEffect(() => {
    if (shownFirstPageRef.current) return;
    const first = activeTemplate?.config.widgets[0]?.id;
    if (!first) return;
    shownFirstPageRef.current = true;
    setReveal({ id: first, place: "page" });
  }, [activeTemplate]);

  useEffect(() => {
    if (!reveal) return;
    let frames = 0;
    let raf = 0;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const look = () => {
      const block = document.querySelector(`[data-paper-page] [data-widget-id="${reveal.id}"]`);
      if (block) {
        /* THE ONE THING THAT SCROLLS, BY HAND, rather than `scrollIntoView`, which moves every
           scrollable ancestor and slid the brand bar off the window. The window is the scroller
           (her ground change gives the scrolling to the document), so this scrolls it. */
        {
          /* TWO DESTINATIONS, AND THE DIFFERENCE IS WHAT THE READER ASKED FOR. A block that was
             just added is centred, because the question is "where did it go". Opening a report is
             not about one block: it lands on the TOP of the sheet that block is on, so the report
             head — kicker, title, period — is the first thing read rather than the first thing
             scrolled past. Centring the lead block cut the head in half. */
          const anchor =
            reveal.place === "page" ? (block.closest("[data-paper-page]") ?? block) : block;
          const room =
            reveal.place === "page"
              ? chromeAbovePaper()
              : Math.max(0, (window.innerHeight - anchor.getBoundingClientRect().height) / 2);
          const delta = anchor.getBoundingClientRect().top - room;
          window.scrollTo({
            top: window.scrollY + delta,
            behavior: reduced ? "auto" : "smooth",
          });
        }
        setReveal(null);
        return;
      }
      if (frames++ < 20) raf = requestAnimationFrame(look);
      else setReveal(null);
    };
    raf = requestAnimationFrame(look);
    return () => cancelAnimationFrame(raf);
  }, [reveal]);

  useEffect(() => {
    if (!templatesQuery.data) return;

    const remoteTemplates = savedTemplates.map(mapTemplateRecordToLocal);
    setTemplates((prev) => {
      const localTemplates = prev.filter((item) => item.persistedId === null);
      /* THE OPEN REPORT KEEPS A CHANGE THE SERVER HAS NOT STORED YET (#2537). Every autosave PATCH
         refetches this list, so a change made while the PATCH or this GET was in flight met an
         older copy here; taking it dropped the change unsaved. The next autosave sends it. Every
         other report, and the open one with nothing unsaved, takes the server's copy. */
      const open = prev.find((item) => item.id === activeTemplateLocalIdRef.current);
      const kept = open && isUnsaved(open.id, saveSignature(open)) ? open : null;
      return [
        ...remoteTemplates.map((item) => (kept && item.id === kept.id ? kept : item)),
        ...localTemplates,
      ];
    });
  }, [templatesQuery.data, savedTemplates, isUnsaved]);

  // DEFECT 1 — the selection stomp. Validate against `templates`, the merged state, not
  // `templatesQuery.data`: a LOCAL template (persistedId === null, from "Start blank" or a preset)
  // is not in the remote list, and the selection would snap back to the first saved one.
  useEffect(() => {
    if (templates.length === 0) return;
    if (activeTemplateLocalId && templates.some((item) => item.id === activeTemplateLocalId)) {
      return;
    }
    setActiveTemplateLocalId(templates[0]?.id ?? "");
  }, [templates, activeTemplateLocalId]);

  // The backstop for DEFECT 2: selection is a WIDGET id held OUTSIDE the template object,
  // so it survives a template swap by design. It only needs clearing when the widget it
  // names genuinely stops existing — after a delete, or after switching to a template that
  // has no such widget. Doing it here rather than at every call site means no mutator has
  // to remember, and none of them can get it wrong in a different way.
  /* OVER THE WHOLE LIST since the selection became one (§2). A multi-selection is exactly where a
     stale id hides: delete two of three blocks and the panel would go on counting three. */
  useEffect(() => {
    if (!activeTemplate || selectedWidgetIds.length === 0) return;
    const live = new Set(activeTemplate.config.widgets.map((widget) => widget.id));
    const kept = selectedWidgetIds.filter((id) => live.has(id));
    if (kept.length === selectedWidgetIds.length) return;
    setSelectedWidgetIds(
      kept.length > 0 ? kept : [activeTemplate.config.widgets[0]?.id].filter(Boolean as never),
    );
  }, [activeTemplate, selectedWidgetIds]);

  const selectedWidget = useMemo(() => {
    if (!activeTemplate || !selectedWidgetId) return null;
    return activeTemplate.config.widgets.find((widget) => widget.id === selectedWidgetId) ?? null;
  }, [activeTemplate, selectedWidgetId]);

  const latestActiveVersion = versionsQuery.data?.[0]?.version_no;
  /* HER PREVIEW, and it holds a TYPE rather than a boolean on purpose: the line's position does not
     depend on which block is coming, but a later reading of her drawing might draw its outline, and
     a boolean would have to be widened again. Cleared on leave and on blur, so a keyboard walk
     through the palette shows the same line a pointer does. */
  const [previewAdd, setPreviewAdd] = useState<ReportWidgetType | null>(null);

  /* PAPER IS A PROPERTY OF THE REPORT, not of a block (her `besluiten/ANTWOORD-canvas-is-papier.md` §1),
     so the sheet on screen changes with it: "wat je op het canvas ziet, is wat er in het bestand
     komt". READ OFF THE CONFIG, like the filter, so it is saved, kept by *Opslaan als nieuw* and
     honoured by a scheduled send. */
  const paper: PaperSize = activeTemplate?.config.paper ?? "a4";
  /* The cover's answer, off the same config (the note on it stands above `appendixChoice`):
     `null` is "nobody has answered", and the canvas and the §13 dialog read the same value. */
  const coverChoice: boolean | null = activeTemplate?.config.cover ?? null;

  /* HER §13'S TWO ANSWERS, written on the report. Absent is the default in both — A4, and a cover
     from three pages — so a default answer removes the key and an untouched report stays
     byte-identical, the way `toggleCompare` keeps ON as the absence of its key. */
  function choosePaper(next: { paper?: PaperSize; cover?: boolean | null }) {
    if (!activeTemplate) return;
    remember(activeTemplate.config);
    const rest: ReportTemplateConfig = { ...activeTemplate.config };
    if (next.paper !== undefined) {
      delete rest.paper;
      if (next.paper !== "a4") rest.paper = next.paper;
    }
    if (next.cover !== undefined) {
      delete rest.cover;
      if (next.cover !== null) rest.cover = next.cover;
    }
    updateActiveTemplate((template) => ({ ...template, config: rest }));
  }
  const [exportOpen, setExportOpen] = useState(false);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [pendingVersion, setPendingVersion] = useState<number | null>(null);
  const restoreVersion = useRestoreReportVersion();
  const [exportError, setExportError] = useState<string | null>(null);
  /* HER THIRD DIALOG (§19): Excel gets a dialog too, and its failure line lives inside it (§25). */
  const [excelOpen, setExcelOpen] = useState(false);
  const [excelError, setExcelError] = useState<string | null>(null);
  const [activePage, setActivePage] = useState(1);
  /* HER §25, T4: every move says its DESTINATION out loud. Held as state and rendered into a
     polite live region rather than pushed through the toast, because a toast is a thing a sighted
     reader sees and this sentence is for the one who cannot see the block land. */
  const [spokenMove, setSpokenMove] = useState("");
  /* THE SAME COUNT THE CANVAS DREW, and it has to be: this number decides whether the PDF gets
     her cover (three pages, `ANTWOORD-voorblad.md`) and it is printed under the sheet as
     `Pagina n van m`. `pagesOf` reads the height the template stored, and since a table is now as
     tall as its rows the two answers came apart — the canvas showed three sheets and a cover while
     this said two, so the shelf said "2 pagina's" about a report the reader could count three of,
     and the export would have dropped the cover the screen had already drawn. */
  const rowCountOf = useCallback(
    (id: string) => generatedWidgets.find((entry) => entry.widget_id === id)?.dataset?.length,
    [generatedWidgets],
  );
  /* MOVED UP FROM BESIDE THE FILTER PANEL, because the page count now depends on it: a filter
     line is a line in the page-1 head, the head is as tall as what it holds, and how tall the
     head is decides how many blocks fit on sheet one. Reading it after the pagination would
     have put the page CONTROLS on a different report than the canvas draws — the same defect
     `sheetsOf` was written to close. */
  const reportFilter: ReportFilterValue = {
    exclude_account_ids: activeTemplate?.config.filters?.exclude_account_ids ?? [],
    exclude_category_ids: activeTemplate?.config.filters?.exclude_category_ids ?? [],
  };

  /* THE LINE THE SHEET PRINTS (§23), composed HERE because this is where the names live.
     `zonder Zakelijke rekening · zonder Vakantie` — her form exactly, one clause per exclusion.

     AN ID THAT NO LONGER RESOLVES IS DROPPED FROM THE LINE, not printed raw. A deleted account
     leaves its id in a saved config, and `zonder acc_9f2b1c` on a printed page is worse than
     silence: the count in the panel still says how many are out, and the planner still excludes it.
     What the page must never do is show a reader a word they cannot recognise as an account. */
  const filterLine = useMemo(() => {
    const names = [
      ...reportFilter.exclude_account_ids.map(
        (id) => (accounts ?? []).find((a) => a.id === id)?.name,
      ),
      ...reportFilter.exclude_category_ids.map(
        (id) => (categories ?? []).find((c) => c.id === id)?.name,
      ),
    ].filter((name): name is string => Boolean(name));
    if (names.length === 0) return null;
    return names.map((name) => t("reports.builderUi.filter.without", { name })).join(" · ");
  }, [
    reportFilter.exclude_account_ids,
    reportFilter.exclude_category_ids,
    accounts,
    categories,
    t,
  ]);

  /* THE COVER RULE COUNTS WHAT WAS COMPOSED, NOT WHAT PRINTS. Her ruling of 3 September
     (`ANTWOORD-eigen-pakket-3-september.md` §A5): the page count is two numbers — "gecomponeerd"
     (the sheets you set down: the cover threshold and the chip row) and "gedrukt" (those sheets
     plus the continuation sheets a table produces: the footer and the PDF). So a cover does not
     appear by itself because August had more rows than July; `pagesOf` is the composed count, the
     same reading the library rows give a report nobody has resolved. */
  const composedPageCount = useMemo(
    () => (activeTemplate ? pagesOf(activeTemplate.config, paper).length : 1),
    [activeTemplate, paper],
  );
  /* THE ACCOUNTS LINE STANDS IN ONE PLACE, AND WHICH PLACE DECIDES THIS NUMBER. Her ruling of
     4 September: with a cover the line is on the cover, without one it is in the page-1 head —
     "nooit nergens, en nooit op beide". So the head reserves its 39px only when there is no cover
     to carry it, and the count above has to be known before the height, not after. */
  const showCover = coverChoice ?? composedPageCount >= 3;
  /* THE HEAD THIS REPORT DRAWS, read once and handed to every reading of the paper. The canvas
     computes the same number from the same function; what makes them agree is that both are told
     what the head HOLDS rather than each deciding for itself. */
  const headHeight = headHeightOf({
    filterLine: Boolean(filterLine),
    accounts: !showCover && Boolean(coveredAccounts(generatedWidgets)),
  });

  const activePageCount = useMemo(() => {
    if (!activeTemplate) return 1;
    return paginateFittedToRows(
      activeTemplate.config.layout as never,
      (id) => activeTemplate.config.widgets.find((widget) => widget.id === id)?.type,
      rowCountOf,
      paper,
      activeTemplate.config.pages,
      headHeight,
    ).pages.length;
  }, [activeTemplate, rowCountOf, paper, headHeight]);
  const pageCount = activePageCount;
  /* THE PAGE CONTROLS READ THE SHEETS THE CANVAS DREW. They read `pagesOf` — the layout alone —
     so every one of them worked on a different report than the one on the screen: adding a page
     turned a three-sheet flow into a two-sheet assignment plus an empty sheet, which is three
     again, and the reader saw nothing happen. */
  const sheetsOf = useCallback(
    (config: ReportTemplateConfig, size: PaperSize = paper) =>
      sheetsFittedToRows(
        config,
        (id) => config.widgets.find((widget) => widget.id === id)?.type,
        rowCountOf,
        size,
        headHeight,
      ),
    [rowCountOf, paper, headHeight],
  );

  const libraryItems: LibraryTemplateItem[] = useMemo(
    () =>
      templates.map((item) => ({
        id: item.id,
        name: localizePresetText(t, item.name),
        description: localizePresetText(t, item.description),
        source: item.source,
        builtin: item.isBuiltin,
        /* WHICH ACT THE ROW PERFORMS, decided here so the shelf and the click read one field.
           A template is added, a report is opened (§25). */
        kind: item.isBuiltin || item.ownTemplate ? ("template" as const) : ("report" as const),
        own: item.ownTemplate === true,
        blocks: item.config.widgets.length,
        /* THE SECOND HALF OF HER `n blokken · m pagina's`. Through the same pagination the canvas
           uses, and through `pagesOf` rather than `sizeOf` so an explicit page assignment counts
           as what it is: a report the reader has split by hand has the pages they gave it. */
        /* The report ON the paper is counted from the paper; the other thirteen have no dataset
           yet, so their layout is the only answer anyone has — and it is an estimate about a
           report nobody has resolved rather than a claim about a sheet on screen. */
        pages: item.id === activeTemplate?.id ? activePageCount : pagesOf(item.config).length,
        /* THROUGH THE SAME FUNCTION THE PROBE USES. Written out here as well, it was the same
           definition in two places — and the probe asks for exactly the block this names, so a
           drift between them would show a row the answer to a different question. */
        leadWidget: leadWidgetOf(item.config),
        /* HER FOURTH FIELD, and it is derived from what the template reads rather than typed on
           it — so a report the reader saved answers her chips on the same evidence a shipped
           preset does. */
        scope: scopeOfConfig(item.config),
        versionNo:
          item.persistedId && item.persistedId === activePersistedTemplateId
            ? latestActiveVersion
            : undefined,
      })),
    [
      templates,
      activePersistedTemplateId,
      latestActiveVersion,
      activeTemplate?.id,
      activePageCount,
      t,
    ],
  );

  // DEFECT 3 — the resize fork storm. The resize handle binds its mousemove listener
  // imperatively (layout-grid-canvas.tsx), so the closure it captures never refreshes
  // during a drag. On a builtin template every single mousemove therefore saw
  // `activeTemplate.isBuiltin === true` and forked ANOTHER draft: one drag produced a
  // template per frame, and the library — `max-h-60 overflow-auto` — filled with copies.
  //
  // A ref rather than state on purpose: state would not help, because the stale closure
  // cannot see a state update either. The ref is read at call time, so the second call in a
  // gesture sees what the first one did no matter which render it came from. Cleared when
  // the active template changes, so a later builtin still forks once.
  const forkedDraftIdRef = useRef<string | null>(null);
  useEffect(() => {
    forkedDraftIdRef.current = null;
  }, [activeTemplateLocalId]);

  /* HOW MANY SHEETS THE HOVERED ROW WOULD BRING (§25). Null unless the row is one of Balance's
     fourteen AND there is already something to come in behind — the two conditions the click
     itself branches on, read from the same place so the line cannot promise an act the click will
     not perform. */
  const hoveredTemplatePages = useMemo(() => {
    if (!templateHover || templateHover === activeTemplateLocalId) return null;
    if ((activeTemplate?.config.widgets.length ?? 0) === 0) return null;
    const row = templates.find((item) => item.id === templateHover);
    if (!(row?.isBuiltin || row?.ownTemplate) || row.config.widgets.length === 0) return null;
    return sheetsOf(row.config).length;
  }, [templateHover, templates, activeTemplate, activeTemplateLocalId, sheetsOf]);

  function updateActiveTemplate(mutator: (template: LocalTemplate) => LocalTemplate) {
    if (!activeTemplate) return;
    let templateIdToEdit = activeTemplate.id;
    let forkedDraft: LocalTemplate | null = null;

    if (activeTemplate.isBuiltin && forkedDraftIdRef.current) {
      // Already forked in this gesture. Edit the draft, NOT the builtin — without this the
      // mutator would keep writing to the read-only original.
      templateIdToEdit = forkedDraftIdRef.current;
    } else if (activeTemplate.isBuiltin) {
      const draft = buildEditableDraftFromTemplate(activeTemplate);
      forkedDraftIdRef.current = draft.id;
      templateIdToEdit = draft.id;
      // The draft is not in `templates` yet — `setTemplates` below has not landed — so the
      // mutator would otherwise run against a template that cannot be found.
      forkedDraft = draft;
      setTemplates((prev) => [draft, ...prev]);
      setActiveTemplateLocalId(draft.id);
      // DEFECT 2 — no reset: `selectedWidgetId` is a WIDGET id and the draft is a copy with the same
      // widget ids, so the selection stays valid after the fork. The effect near the selection
      // state is the backstop for when it genuinely is not.
      /* THROUGH THE SAME FUNCTION THE SHEET AND THE SHELF USE: a preset's stored name is its English
         source string, and the sentence must name the report the way the shelf does. */
      showToast({
        message: t("reports.builderUi.readOnlyCopy", {
          name: localizePresetText(t, activeTemplate.name),
        }),
      });
    }

    /* THE MUTATOR RUNS ONCE, HERE, so the next config is a value this function can reason about
       rather than something that only exists inside a setState updater. Every mutator below is
       pure — each returns a fresh template and touches nothing else — which is what makes it safe
       to read the result instead of running it a second time inside `setTemplates`. */
    const templateToEdit =
      templates.find((item) => item.id === templateIdToEdit) ?? forkedDraft ?? activeTemplate;
    const nextTemplate = mutator(templateToEdit);

    setTemplates((prev) =>
      prev.map((item) => (item.id === templateIdToEdit ? nextTemplate : item)),
    );
    carryOrDropResolution(templateToEdit.config, nextTemplate.config);
  }

  /* ONE PLACE ASKS WHETHER THE EDIT COULD HAVE MOVED A NUMBER: `planResolution` compares the
     question each widget put to the backend, and only a genuinely new question costs a re-resolve.
     Everything else — delete, reorder, resize, retitle, restyle, a chart type — just changes. */
  function carryOrDropResolution(
    prevConfig: ReportTemplateConfig,
    nextConfig: ReportTemplateConfig,
  ) {
    if (!generatedConfig) {
      /* NOTHING HAS BEEN RESOLVED YET — so there is nothing to CARRY. There is still something to
         ASK, and this used to return here instead.

         MEASURED ON THE BLANK PATH: "begin leeg", add a table, and the block stands on the sheet
         reading "Nog niet gemeten — dit blok staat er met plaatshouders tot het rapport draait",
         for good, until the reader finds Bijwerken. That is the preview button this whole loop
         exists to remove, surviving on the one route a first-time reader takes.

         ONLY THE BLOCKS THAT ARE NEW, and only when there are any: this function also runs on
         every keystroke in the report's name, and a full resolve per character is how a loop
         becomes a stutter. */
      const known = new Set(prevConfig.widgets.map((widget) => widget.id));
      const fresh = nextConfig.widgets
        .filter((widget) => !known.has(widget.id))
        .map((widget) => widget.id);
      if (fresh.length === 0) return;
      setGeneratedConfig(nextConfig);
      void resolveWidgets(nextConfig, fresh);
      return;
    }

    const plan = planResolution({ config: generatedConfig, widgets: generatedWidgets }, nextConfig);

    /* The page keeps its shape either way. Widgets whose question is unchanged keep their
       figures; a widget that must be asked again keeps its stale answer in place and draws the
       refusal from `widgetAnswerState` until the new one lands — quiet, and honest about why,
       rather than collapsing the layout under the reader's cursor. */
    setGeneratedConfig(nextConfig);
    setGeneratedWidgets(plan.carried);

    if (plan.needsResolve.length > 0) {
      void resolveWidgets(nextConfig, plan.needsResolve);
    }
  }

  /* ONE WIDGET AT A TIME: changing one metric must not throw away thirteen answers. The planner
     loops over `config_json["widgets"]`, so asking it about a subset is no new capability. */
  async function resolveWidgets(config: ReportTemplateConfig, widgetIds: string[]) {
    const seq = ++resolveSeqRef.current;
    const wanted = new Set(widgetIds);
    const subset: ReportTemplateConfig = {
      widgets: config.widgets.filter((widget) => wanted.has(widget.id)),
      layout: config.layout.filter((slot) => wanted.has(slot.widgetId)),
      /* THE REPORT FILTER TRAVELS WITH THE SUBSET (§23). This object is built from scratch, so a
         key it does not name is dropped — and a partial re-resolve that dropped the filter would
         hand back the UNFILTERED figures for exactly the blocks the reader just edited, beside
         filtered ones it did not. Two blocks on one page counting different households, with
         nothing on the page saying so. */
      ...(config.filters ? { filters: config.filters } : {}),
    };
    if (subset.widgets.length === 0) return;

    try {
      const result = await previewMutation.mutateAsync({
        from_date: fromDate,
        to_date: toDate,
        locale: getActiveLanguageTag().slice(0, 2),
        runtime_filters: {},
        config_json: subset,
      });
      /* Merged against the CONFIG, not appended: a second edit can land while this request is in
         flight, and the answer must take its place in whatever the page holds now rather than at
         the end of a list. A widget deleted meanwhile simply has no slot to take. */
      setGeneratedWidgets((prev) =>
        mergeResolved(
          prev,
          acceptFresh(seq, result.resolved_widgets),
          activeTemplateRef.current?.config ?? config,
        ),
      );
      setFxEstimateCurrencies(result.fx_estimate_currencies ?? []);
      setFxStaleCurrencies(result.fx_stale_currencies ?? []);
      setGenerationWarnings(mapBackendWarnings(result));
      return true;
    } catch (err) {
      // The rest of the report is still true; only the block that was asked again has no answer,
      // and it is already drawing its refusal. The reader gets the translated sentence; the
      // diagnostic stays for whoever has to fix it (#646).
      console.error("report widget resolve failed", err);
      setError(t("reports.builderUi.renderError"));
    }
  }

  function createWidget(type: ReportWidgetType): ReportTemplateWidget {
    const id = nextWidgetId(activeTemplate?.config.widgets ?? []);
    if (type === "note") {
      /* NO DATASOURCE, NOT AN EMPTY ONE (§22). The backend refuses a note that carries one, and
         that refusal is the point: a note with a source would be answered by the planner and
         stamped with a scope, and would then print beside figures as though it had been computed.

         NO TITLE EITHER. Her §22 starts the block with its heading OFF, in which case it behaves
         as a caption to the block above it — so a default title would be a heading she switched
         off appearing anyway. */
      return { id, type, style: { text: "", showHeading: false } };
    }
    const datasource = defaultDatasourceFor(type);
    /* THE BLOCK IS CALLED WHAT IT ANSWERS. This read `${type.toUpperCase()} widget`, so a reader
       who clicked "Donut" on a Dutch report got a block headed `PIE widget` — an English developer
       string printed on the paper, and the one place in this app where a name comes out of the code
       instead of out of `lib/i18n/messages`. The datasource's own name is what the inspector
       already shows one line under the title, in the reader's language, and it says what the block
       is about rather than what shape it is. The type name stands in when a source has no label of
       its own; a block still always has a title, which is her §5. */
    const named = t(`reports.builderUi.datasource.${datasource.key}.label`);
    const typed = t(`reports.builderUi.widgetType.${type}.label`);
    const title = !named.startsWith("reports.")
      ? named
      : !typed.startsWith("reports.")
        ? typed
        : type;
    return {
      id,
      type,
      datasource,
      style: { title, ...(DEFAULT_STYLE[type] ?? {}) },
    };
  }

  /**
   * WHERE A NEW BLOCK LANDS (§1 of `besluiten/ANTWOORD-plek-en-filter.md`):
   *
   *   "Is er een blok geselecteerd, dan landt het nieuwe blok er direct achter. Zo bepaalt de lezer
   *    de plek door eerst te selecteren — er is geen aparte 'voeg hier toe'-modus nodig. Is er
   *    niets geselecteerd, dan landt het aan het eind van de laatste pagina."
   *
   * THE INDEX IS THE POSITION. `normalizeLayout` row-packs from array order, so inserting into both
   * arrays at the same place is the whole move — and her third clause ("past het daar niet meer,
   * dan begint er een pagina") is `paginate`, which already does it.
   */
  function addWidget(type: ReportWidgetType) {
    if (!activeTemplate) return;
    const widget = createWidget(type);
    const footprint = footprintOf(type);
    // Her NALOOP ruling: "toevoegen" is on the stack.
    remember(activeTemplate.config);
    updateActiveTemplate((template) => {
      const at = insertionIndexOf(
        template.config.widgets.map((widget) => widget.id),
        selectedWidgetId,
      );
      const widgets = [...template.config.widgets];
      widgets.splice(at, 0, widget);
      /* THE LAYOUT SLOT GOES TO THE SAME PLACE, found by the widget it follows rather than by the
         same number: the two arrays are not guaranteed to be in step, and a slot inserted at a
         stale index is a block somewhere else entirely. */
      const layout = [...template.config.layout];
      const afterId = at > 0 ? widgets[at - 1]?.id : undefined;
      const slotAt = afterId
        ? layout.findIndex((slot) => slot.widgetId === afterId) + 1
        : layout.length;
      layout.splice(slotAt > 0 ? slotAt : layout.length, 0, {
        widgetId: widget.id,
        x: 0,
        y: 0,
        ...footprint,
      });
      /* ONTO A SHEET, when the reader has arranged sheets: behind the selected block, or at the
         end of the last page (§25). The flow places it otherwise, as it always did. */
      const pages = pagesWithBlock(template.config.pages, widget.id, selectedWidgetId);
      return {
        ...template,
        config: {
          ...template.config,
          widgets,
          layout: normalizeLayout(layout),
          ...(pages ? { pages } : {}),
        },
      };
    });
    setSelectedWidgetId(widget.id);
    /* HER §25, T4, AND IT IS THE SAME RULE AS THE MOVE: name the destination, not the action.
       "Tabel toegevoegd" tells a reader who cannot see the sheet that something happened and
       nothing about where — which is exactly the position they now have to go and find. The
       sentence is composed after the state settles, so it reads the page the block landed on
       rather than the one the insertion rule aimed at. */
    queueMicrotask(() => announcePlacement(widget.id, "addedTo"));
    setReveal({ id: widget.id, place: "block" });
  }

  /**
   * ONE BLOCK, DELETED, THE SAME WAY AS SEVERAL: the config is remembered for the undo pill and
   * spread rather than rebuilt, so `pages` (§21) and `filters` (§23) survive and a hand-paginated,
   * filtered report neither re-flows nor widens.
   */
  function deleteWidget(widgetId: string) {
    const current = activeTemplateRef.current;
    if (current) remember(current.config);
    updateActiveTemplate((template) => ({
      ...template,
      config: withoutWidgets(template.config, new Set([widgetId])),
    }));
    // Her sentence names the way back, because the pill that carries it is visual only.
    setSpokenMove(
      t("reports.builderUi.blocksDeletedSaid", {
        blocks: t("reports.builderUi.multi.count", { count: 1 }),
      }),
    );
    /* TWO OF THE SAME MERGE (R14 v4.11): two deletes in a row share one bar, so the second does not
       take the first one's Undo with it. Same key as `deleteSelection`. */
    showToast({
      message: t("reports.builderUi.blockDeleted"),
      onUndo: () => stepHistory("undo"),
      undoLabel: t("common.undo"),
      mergeKey: "block-deleted",
      mergedMessage: (count) => t("reports.builderUi.blocksDeleted", { count }),
      place: "center",
    });

    if (selectedWidgetId === widgetId) {
      const fallback =
        activeTemplate?.config.widgets.find((widget) => widget.id !== widgetId) ?? null;
      setSelectedWidgetId(fallback?.id ?? null);
    }
  }

  function updateWidget(nextWidget: ReportTemplateWidget) {
    /* Her NALOOP ruling: undo covers "elke instelling in de inspecteur". A switch, a select or a
       metric change gets its own snapshot; a typed run of one text field gets one for the run,
       so cmd-Z takes back the word and not the letter. */
    const current = activeTemplateRef.current;
    if (current) {
      const before = current.config.widgets.find((widget) => widget.id === nextWidget.id);
      const was = (before?.style ?? {}) as Record<string, unknown>;
      const now = (nextWidget.style ?? {}) as Record<string, unknown>;
      const changed = Object.keys({ ...was, ...now }).filter((key) => was[key] !== now[key]);
      const run =
        changed.length === 1 && typeof now[changed[0]!] === "string"
          ? `${nextWidget.id}:${changed[0]}`
          : null;
      if (run === null || run !== textRunRef.current) remember(current.config);
      textRunRef.current = run;
    }
    updateActiveTemplate((template) => ({
      ...template,
      config: {
        ...template.config,
        widgets: template.config.widgets.map((widget) =>
          widget.id === nextWidget.id ? nextWidget : widget,
        ),
      },
    }));
  }

  /** The note's width (§22) — the one slot whose `w` is the reader's, not the type's (§5). */
  function setWidgetSpan(widgetId: string, w: 6 | 12) {
    const template = activeTemplateRef.current;
    if (!template) return;
    remember(template.config);
    updateActiveTemplate((current) => ({
      ...current,
      config: {
        ...current.config,
        layout: current.config.layout.map((slot) =>
          slot.widgetId === widgetId ? { ...slot, w } : slot,
        ),
      },
    }));
  }

  function reorderWidgets(
    orderedWidgetIds: string[],
    landed?: { activeId: string; overId: string },
  ) {
    /* A DRAG IS A STEP BACK TOO (her §6: cmd-Z on every act). Remembered from the ref before the
       update, as `setWidgetSpan` does — the mutator may run against a freshly forked draft. */
    const current = activeTemplateRef.current;
    if (!current) return;
    remember(current.config);
    updateActiveTemplate((template) => ({
      ...template,
      config: reorderedConfig(template.config, orderedWidgetIds, landed),
    }));
  }

  /* RESIZING IS GONE — her §5: "Formaat is geen bediening. Geen hoekgreep, geen klein/medium/groot.
     Het bloktype bepaalt de voetafdruk, het systeem legt de indeling." Her TOETS lists the corner
     grip among the things that must not exist at all. The handler went with the handle. */

  function updateTemplateMeta(field: "name" | "description", value: string) {
    updateActiveTemplate((template) => ({
      ...template,
      [field]: value,
    }));
  }

  /**
   * THE ONE PLACE A REPORT COMES INTO EXISTENCE: the `···` menu, and the save line, where a reader
   * told "Nog niet bewaard" is already looking.
   */
  async function saveTemplateAsNew(named?: { name: string; description: string }) {
    if (!activeTemplate) return;

    /* THE BACKEND REFUSES AN EMPTY REPORT and it is right to. Asked by a timer this was silent
       (the 422 landed on nothing); asked by a reader who just pressed Bewaren, silence would be
       worse — they pressed a button and nothing happened. */
    if (activeTemplate.config.widgets.length === 0) {
      showToast({ message: t("reports.builderUi.saveNeedsABlock") });
      return;
    }

    try {
      const created = await createTemplateMutation.mutateAsync({
        name: named?.name || activeTemplate.name,
        description: (named ? named.description : activeTemplate.description) || null,
        category: "builder",
        config_json: activeTemplate.config,
      });

      const persisted = mapTemplateRecordToLocal(created);
      setTemplates((prev) => {
        const base =
          activeTemplate.persistedId || activeTemplate.isBuiltin
            ? prev
            : prev.filter((item) => item.id !== activeTemplate.id);
        return [persisted, ...base];
      });
      setActiveTemplateLocalId(persisted.id);
      /* WHERE IT WENT, not just that it went: a name with no place is half a sentence. The action
         opens the shelf on the group it landed in. */
      showToast({
        message: t("reports.builderUi.saveAs.savedReport", { name: persisted.name }),
        onUndo: () => {
          setRailSection("templates");
          setStudioView("builder");
        },
        undoLabel: t("reports.builderUi.saveAs.showMe"),
      });
    } catch (err) {
      console.error("report template saveTemplateError", err);
      showToast({ message: t("reports.builderUi.saveTemplateError") });
    }
  }

  /**
   * HER §10'S FIRST MENU ITEM, which existed everywhere except in the menu: the bar's
   * `onSaveAsTemplate` slot and its label were there, but nothing passed the handler.
   *
   * What it saves is a TEMPLATE: the same config under `category = "user_template"`, which is what
   * makes the shelf file it with Balance's fourteen and makes choosing it ADD rather than open.
   */
  async function saveAsOwnTemplate(named: { name: string; description: string }) {
    if (!activeTemplate) return;
    if (activeTemplate.config.widgets.length === 0) {
      showToast({ message: t("reports.builderUi.saveNeedsABlock") });
      return;
    }
    try {
      const created = await createTemplateMutation.mutateAsync({
        name: named.name,
        description: named.description || null,
        category: OWN_TEMPLATE_CATEGORY,
        /* THE COMPOSITION, NOT THE SENTENCE (§22): a note's text belongs to this report and stays
           behind; the empty place travels. */
        config_json: compositionOf(activeTemplate.config),
      });
      /* THE CANVAS DOES NOT MOVE. Saving a template is not opening one — the report you were
         working on is still the report you are working on, and switching to the copy would be the
         same silent replacement §25 forbids. */
      setTemplates((prev) => [mapTemplateRecordToLocal(created), ...prev]);
      showToast({
        message: t("reports.builderUi.saveAs.savedTemplate", { name: created.name }),
        onUndo: () => {
          setRailSection("templates");
          setStudioView("builder");
        },
        undoLabel: t("reports.builderUi.saveAs.showMe"),
      });
    } catch (err) {
      console.error("report template saveTemplateError", err);
      showToast({ message: t("reports.builderUi.saveTemplateError") });
    }
  }

  async function deleteSavedTemplate(templateLocalId: string) {
    const templateToDelete = templates.find((item) => item.id === templateLocalId);
    if (!templateToDelete?.persistedId || templateToDelete.source !== "saved") return;

    // R14: a dialog, not an undo — and it stays one. Deleting a saved template CASCADES its
    // version snapshots on the backend, while the create endpoint takes only the current config,
    // so a rollback would hand back a template with its history erased. The version count is only
    // known for the template whose versions are loaded, which is the active one; for any other
    // library row the plain message is the honest one.
    const versionCount =
      templateToDelete.persistedId === activePersistedTemplateId
        ? (versionsQuery.data?.length ?? 0)
        : 0;
    /* HER DIALOG, IN HER WORDS — title with the name, the red line with the count, the muted line,
       and the count on the button. See `delete-report-dialog.ts` for what is left out and why. */
    const confirmed = await confirm({
      ...deleteReportDialogCopy(t, {
        name: localizePresetText(t, templateToDelete.name),
        versionCount,
        hasSchedule: (subscriptionsQuery.data ?? []).some(
          (row) => row.template_id === templateToDelete.persistedId && row.is_active,
        ),
      }),
      tone: "danger",
    });
    if (!confirmed) return;

    try {
      await deleteTemplateMutation.mutateAsync(templateToDelete.persistedId);

      const remaining = templates.filter((item) => item.id !== templateToDelete.id);
      if (remaining.length === 0) {
        const blank = buildBlankTemplate(t, formatPaperPeriodShort(fromDate, toDate));
        setTemplates([blank]);
        setActiveTemplateLocalId(blank.id);
        setSelectedWidgetId(null);
      } else {
        setTemplates(remaining);
        if (activeTemplateLocalId === templateToDelete.id) {
          // Safe: this branch is the `else` of `remaining.length === 0`, so remaining is non-empty.
          const nextActive = remaining[0]!;
          /* Same fact, second door: deleting the report you were on puts another one on the
             canvas, and it needs resolving for exactly the reason a chosen one does. */
          pickedRef.current = true;
          setActiveTemplateLocalId(nextActive.id);
          setSelectedWidgetId(nextActive.config.widgets[0]?.id ?? null);

          setError(null);
          setGenerationWarnings([]);
          setGeneratedConfig(null);
          setGeneratedWidgets([]);
          setFxEstimateCurrencies([]);
          setFxStaleCurrencies([]);
          setGeneratedAt(null);
        }
      }
      /* NO RECEIPT AFTER THE DIALOG. She draws none (`bouwer bewaren.dc.html:165-171`): the row
         leaves the shelf and the canvas moves to the next report, and that is the whole answer. A
         bar under a dialog that just said "niet ongedaan te maken" would offer nothing to press. */
    } catch (err) {
      console.error("report template deleteTemplateError", err);
      showToast({ message: t("reports.builderUi.deleteTemplateError") });
    }
  }

  /**
   * SEVERAL AT ONCE — the owner's item 6, and the only tool that is any use against a shelf that
   * has filled up. One dialog for the whole set rather than one per row: forty-four confirmations
   * is not a safeguard, it is a reason to stop reading them.
   *
   * IT DELETES ONE AT A TIME AND COUNTS WHAT LANDED. The endpoint takes a single id, and a set
   * where the third of five fails must not report five gone. What survives a failure stays on the
   * shelf, which is the state the server is actually in.
   */
  async function deleteSavedTemplates(templateLocalIds: string[]) {
    const doomed = templates.filter(
      (item) => templateLocalIds.includes(item.id) && item.persistedId && item.source === "saved",
    );
    if (doomed.length === 0) return;

    const confirmed = await confirm({
      title: t("common.delete"),
      message: t("reports.builderUi.deleteTemplatesConfirm", { count: doomed.length }),
      tone: "danger",
      // R14: the count on the button, not only in the sentence above it.
      confirmLabel: t("reports.builderUi.deleteReports.confirm", { count: doomed.length }),
    });
    if (!confirmed) return;

    const gone = new Set<string>();
    for (const template of doomed) {
      try {
        await deleteTemplateMutation.mutateAsync(template.persistedId!);
        gone.add(template.id);
      } catch (err) {
        console.error("report template deleteTemplateError", err);
      }
    }

    if (gone.size === 0) {
      showToast({ message: t("reports.builderUi.deleteTemplateError") });
      return;
    }

    const remaining = templates.filter((item) => !gone.has(item.id));
    if (remaining.length === 0) {
      const blank = buildBlankTemplate(t, formatPaperPeriodShort(fromDate, toDate));
      setTemplates([blank]);
      setActiveTemplateLocalId(blank.id);
      setSelectedWidgetId(null);
    } else {
      setTemplates(remaining);
      if (activeTemplateLocalId && gone.has(activeTemplateLocalId)) {
        // Safe: this branch is the `else` of `remaining.length === 0`.
        const nextActive = remaining[0]!;
        pickedRef.current = true;
        setActiveTemplateLocalId(nextActive.id);
        setSelectedWidgetId(nextActive.config.widgets[0]?.id ?? null);
        setError(null);
        setGenerationWarnings([]);
        setGeneratedConfig(null);
        setGeneratedWidgets([]);
        setFxEstimateCurrencies([]);
        setFxStaleCurrencies([]);
        setGeneratedAt(null);
      }
    }

    showToast({ message: t("reports.builderUi.deletedTemplates", { count: gone.size }) });
  }

  /* RESOLVED ON OPENING, not on a button (#688): the first thing the screen shows a reader must be
     their own figures, not placeholders waiting for "Update preview".

     Once, on mount, for the config that is already on the canvas. Every later resolve keeps its
     existing trigger; this only removes the empty first impression. */
  const galleryAskedRef = useRef<string | null>(null);
  const openedRef = useRef(false);
  /* THE READER PICKED A DIFFERENT REPORT, not merely a different template OBJECT: picking another
     template clears the document, and the loop must resolve it at opening, at every edit, at every
     period change and at a template switch.

     A FLAG AND NOT THE ID ALONE: the first edit of a SYSTEM template forks it into a copy with a new
     id and the same blocks, and keyed on the id that fork would ask for the whole page again on top
     of the per-widget resolve the edit already started.

     Race-guarded already: `generateReport` compares the id it asked for against the one on the
     canvas when the answer lands, which is what stopped one template's blocks arriving under
     another's name. */
  const pickedRef = useRef(false);
  useEffect(() => {
    if (!openedRef.current) {
      openedRef.current = true;
    } else if (!pickedRef.current) {
      return;
    }
    pickedRef.current = false;
    if (!activeTemplate || activeTemplate.config.widgets.length === 0) return;
    void generateReport({ fromDate, toDate });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the identity of the config, and only that
  }, [activeTemplate?.id]);

  /* The gallery's own figures. Fourteen leading blocks in ONE request — resolving every block of
     every template would be 82 datasource queries on opening.

     KEYED ON THE WINDOW AND ON THE LIST rather than fired once on mount, and both halves were
     defects found in review:
       · the period picker moves the window with nothing pressed, and an answer stamped with the
         old window is REFUSED by the renderer — so every row lost its picture at the first period
         change and showed "these settings have not been run yet", on a row that has no settings
         and no run;
       · the reader's own saved templates arrive after mount, so a mount-only probe covered exactly
         the templates they did not make — including the row carrying the recommendation.

     `askedFor` is the request's own identity: a slower answer for a window the reader has already
     left may not overwrite a newer one. */
  useEffect(() => {
    const probe = galleryProbeConfig(
      templates.map((item) => ({ id: item.id, config: item.config })),
      widgetQuestion,
    );
    if (probe.widgets.length === 0) return;
    const askedFor = galleryAskId(fromDate, toDate, probe, widgetQuestion);
    if (galleryAskedRef.current === askedFor) return;
    galleryAskedRef.current = askedFor;
    void (async () => {
      try {
        const result = await galleryMutation.mutateAsync({
          from_date: fromDate,
          to_date: toDate,
          locale: getActiveLanguageTag().slice(0, 2),
          runtime_filters: {},
          config_json: probe,
        });
        if (galleryAskedRef.current !== askedFor) return;
        /* KEYED ON THE QUESTION, so a row finds its answer by what it asks rather than by which
           template it belongs to — which is what lets a forked draft inherit one. */
        const next = new Map<string, ReportResolvedWidget>();
        for (const widget of result.resolved_widgets) {
          if (!isGalleryWidgetId(widget.widget_id)) continue;
          const asked = probe.widgets.find((item) => item.id === widget.widget_id);
          if (asked) next.set(widgetQuestion(asked), widget);
        }
        setLeadAnswers(next);
      } catch (err) {
        /* SWALLOWED ON PURPOSE, and the console keeps the diagnosis. The reader loses pictures on
           the template rows and nothing else; turning that into the page's error banner would put
           a failure about a sidebar over the report they are working on. */
        console.error("gallery probe failed", err);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the window and the list; the mutation is stable
  }, [fromDate, toDate, templates]);

  /* THE REPORT FILTER (§23), and where it lives is the decision.
     It goes on `config.filters` rather than in a piece of screen state, because it has to travel:
     into the saved report, into its version snapshots, into the PDF, the workbook and a scheduled
     send. `runtime_filters` could carry none of those — `report_subscriptions` passes `{}` and
     always would.

     AND IT RE-RESOLVES EVERYTHING. `planResolution` compares each block's own question, and the
     filter is not part of one; carried figures would be the unfiltered ones under a filtered
     report. It is the same shape as changing the period, so it takes the same path. */

  function setReportFilter(next: ReportFilterValue) {
    if (!activeTemplate) return;
    remember(activeTemplate.config);
    /* The key is REMOVED, not emptied — see the branch below. `delete` on a fresh shallow copy
       rather than a destructure with an unused binding: the same result without a lint to
       silence. */
    const rest: ReportTemplateConfig = { ...activeTemplate.config };
    delete rest.filters;
    const nextConfig: ReportTemplateConfig = reportFilterCount(next)
      ? {
          ...rest,
          filters: {
            exclude_account_ids: next.exclude_account_ids,
            exclude_category_ids: next.exclude_category_ids,
          },
        }
      : /* NOTHING EXCLUDED IS NOT AN EMPTY FILTER — it is no filter. Her neutral state IS the whole
           report, so a stored pair of empty lists would make every unfiltered report look like one
           somebody had opened the panel on. The key goes rather than being emptied. */
        rest;
    updateActiveTemplate((template) => ({ ...template, config: nextConfig }));
    void generateReport({ fromDate, toDate }, nextConfig);
  }

  /* HER §9 SWITCH takes the filter's path, for the filter's reason: it lives on the config so it
     travels into the PDF, the workbook and a scheduled send, and it re-resolves every block because
     the comparison window is part of the planner's answer, not of the drawing. ON is the absence of
     the key — see the field's note in `types.ts` — so turning it back on removes the key rather
     than writing `true`, and a report that never touched the switch stays byte-identical. */
  function toggleCompare() {
    if (!activeTemplate) return;
    remember(activeTemplate.config);
    const rest: ReportTemplateConfig = { ...activeTemplate.config };
    delete rest.compare;
    const nextConfig: ReportTemplateConfig =
      activeTemplate.config.compare === false ? rest : { ...rest, compare: false };
    updateActiveTemplate((template) => ({ ...template, config: nextConfig }));
    void generateReport({ fromDate, toDate }, nextConfig);
  }

  async function generateReport(
    range: { fromDate: string; toDate: string },
    /* THE CONFIG TO ASK ABOUT, when the caller already holds a newer one than state does. A
       report-level change — the filter — has to re-resolve every block in the same gesture that
       records it, and `activeTemplate` inside this call is still the config from before the
       gesture. Passing it explicitly is the difference between re-resolving the new report and
       re-resolving the old one under the new report's name. */
    configOverride?: ReportTemplateConfig,
  ): Promise<boolean> {
    if (!activeTemplate) return false;
    const askConfig = configOverride ?? activeTemplate.config;

    if (askConfig.widgets.length === 0) {
      setError(t("reports.previewNoWidgets"));
      setGeneratedConfig(null);
      setGeneratedWidgets([]);
      setFxEstimateCurrencies([]);
      setFxStaleCurrencies([]);
      return false;
    }

    setError(null);
    setGenerationWarnings([]);
    setShareNotice(null);

    const effectiveFrom = range.fromDate;
    const effectiveTo = range.toDate;

    /* WHICH REPORT THIS ANSWER IS FOR, captured before the await (#688).

       `mutateAsync` cannot be cancelled — `previewMutation.reset()` removes the observer and the
       request settles anyway — so a resolve that is in flight when the reader picks another
       template used to come back and fill the document with the PREVIOUS template's blocks, under
       the new template's name. The export path scrapes that same document and names the file after
       the new template, so the mismatch reached a PDF. Opening the builder starts such a resolve on
       its own, which is what made a click during it likely rather than exotic. */
    const askedFor = activeTemplate.id;
    /* AND WHICH ASK THIS IS. The id alone stopped being enough the moment a template could be
       ADDED to the report on the canvas (§25): appending does not change the report's id, so two
       resolves for the same id can now be in flight, and `mutateAsync` cannot be cancelled. If the
       older answer settles last it replaces the whole `generatedWidgets` list — the five blocks
       that just arrived would draw nothing until the next edit.

       A counter rather than a comparison of configs: it is the ORDER that decides, and the order
       is exactly what a config comparison cannot see. */
    const seq = ++resolveSeqRef.current;

    try {
      const result = await previewMutation.mutateAsync({
        from_date: effectiveFrom,
        to_date: effectiveTo,
        locale: getActiveLanguageTag().slice(0, 2),
        runtime_filters: {},
        config_json: askConfig,
      });

      /* THE FORK IS NOT A MOVE. Editing one of Balance's fourteen replaces it with an editable
         draft under a new local id — same report, same blocks, same questions — so an answer asked
         for the original is an answer for what is on screen. */
      const onScreen = activeTemplateRef.current;
      if (askedFor !== activeTemplateLocalIdRef.current && askedFor !== onScreen?.forkedFrom) {
        /* The reader moved on. Dropping the answer is the whole point: the alternative is a
           document that belongs to a report nobody is looking at. */
        return false;
      }

      /* THE DATES MOVE WHEN THE FIGURES DO, not before. These two writes used to sit above the
         await, so for the whole duration of every regenerate the reader saw last period's numbers
         under this period's dates — a window with no error, no spinner over the figures and
         nothing to distinguish it from a finished report. */
      setFromDate(effectiveFrom);
      setToDate(effectiveTo);
      setGeneratedConfig(cloneConfig(askConfig));
      /* MERGED, NOT REPLACED, and for the same reason the sequence is per block: this answer
         covers the blocks IT was asked about. On a report a template was added to while this was
         in flight, replacing the list would throw away the answers for everything the template
         brought — measured as five of eleven blocks standing empty. An answer names its blocks;
         it says nothing about the others. */
      /* AGAINST THE CONFIG ON THE CANVAS, NOT THE ONE THAT WAS ASKED ABOUT. `mergeResolved` keeps
         only the answers its third argument names — that is what makes a deleted block's answer
         disappear with it — so merging against `askConfig` would drop every answer for a block
         that arrived while this request was in flight. Exactly the blocks a template just added. */
      setGeneratedWidgets((prev) =>
        mergeResolved(
          prev,
          acceptFresh(seq, result.resolved_widgets),
          activeTemplateRef.current?.config ?? askConfig,
        ),
      );
      setFxEstimateCurrencies(result.fx_estimate_currencies ?? []);
      setFxStaleCurrencies(result.fx_stale_currencies ?? []);
      setGeneratedAt(formatDateTime(result.generated_at));
      setGenerationWarnings(mapBackendWarnings(result));
      setRefreshFailed(false);
      /* AND IT SAYS SO. `Bijwerken` is the one caller that needs to know the figures actually
         landed — a receipt for a refresh that failed would be a second untruth on top of the
         first. Every other caller ignores it. */
      return true;
    } catch (err) {
      /* THE OLD FIGURES AND THE OLD TIME STAY (her §19). What stood here emptied the config, the
         blocks, the caveat and the time, and put "Genereren mislukt" under the bar — a report a
         reader had been looking at for an hour became a page of refusals because one refresh did
         not land. Nothing on the canvas is touched now: the answer it holds is still the answer
         to the question it was asked (a block whose question changed says so itself, through
         `widgetAnswerState`), and the line under the bar names the act that did not happen, with
         the way to try it again. The diagnostic stays for whoever has to fix it (#646); the
         reader never sees the raw message. */
      console.error("report generate failed", err);
      setRefreshFailed(true);
      return false;
    }
  }

  function startBlankTemplate() {
    const blank = buildBlankTemplate(t, formatPaperPeriodShort(fromDate, toDate));
    setTemplates((prev) => [blank, ...prev]);
    setActiveTemplateLocalId(blank.id);
    setSelectedWidgetId(null);
    setError(null);
    setGenerationWarnings([]);
    setGeneratedConfig(null);
    setGeneratedWidgets([]);
    setFxEstimateCurrencies([]);
    setFxStaleCurrencies([]);
    setGeneratedAt(null);
    setShareNotice(null);
    previewMutation.reset();
  }

  /**
   * THE NAME OF ONE EXPORT, in one place.
   *
   * It was computed four times in this file and two of the four disagreed: the two anchors carried
   * the period, the two request payloads did not. So the same export left as
   * `Balance — Household cashflow — 2026-08-01–2026-08-28.pdf` on disk, arrived at the server as
   * `household-cashflow`, and was filed in the vault as `Balance_Report_2026-08-28.pdf` under a row
   * labelled only "Household cashflow". Seven exports of one template on one day were seven
   * identical rows.
   *
   * The server slugs this for the `Content-Disposition` header and stores it VERBATIM as the
   * archive's title, so one string decides the name on disk, the name in the header and the label
   * in the vault. The period is what tells two runs of one report apart, so it is part of the name
   * rather than something a reader has to reconstruct from a timestamp.
   */
  function exportBaseName(): string {
    const clean =
      localizePresetText(t, activeTemplate?.name ?? "")
        /* U+0022 AS AN ESCAPE, AND THAT IS NOT STYLE. `check_i18n_key_usage.py` finds keys by
           pairing string literals with a regex over the whole file, so a lone quote glyph in a
           character class flips the parity of every quote after it. Fourteen keys in this file
           read as rendered-by-nothing the moment the number of these blocks went from three to
           one — same class as the gate that measured `.tabular` where the rule said `.num`
           (#660): the instrument is wider than the rule. Filed separately; the trap is removed
           here rather than worked around. */
        .replace(/[\\/:*?\u0022<>|]+/g, " ")
        .replace(/\s+/g, " ")
        .trim() || t("reports.builderUi.untitledWidget");
    const period = fromDate && toDate ? ` \u2014 ${fromDate}\u2013${toDate}` : "";
    return `Balance \u2014 ${clean}${period}`;
  }

  /* THE EXPORT WAITS FOR THE PAPER TO BE DRAWN ON THE ANSWERS IT WAS GIVEN.
     A commit stands between the dialog's `onSave` and the sheets it changed, and the export now
     reads those sheets. Running in the handler read the previous ones. `downloadAsPdf` is not in
     the deps on purpose: it is redefined on every render, and depending on it would run the export
     again on the next one. */
  useEffect(() => {
    if (!pendingExport) return;
    const options = pendingExport;
    setPendingExport(null);
    void downloadAsPdf(options);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingExport]);

  async function downloadAsPdf(options?: ReportExportOptions) {
    if (!generatedConfig || generatedWidgets.length === 0 || isExportingPdf) return;

    setIsExportingPdf(true);
    setError(null);
    /* HER RULE: the line goes on the NEXT ATTEMPT, not on a timer — so it is cleared here, where
       the next attempt begins, and nowhere else. */
    setExportError(null);
    setShareNotice(null);

    try {
      const payload = collectPdfExportPayload(options);
      const blob = await api.reports.exportPdf(payload);
      /* THROUGH THE ONE FUNCTION THAT HANDS A BLOB TO THE BROWSER. Three copies of it stood in
         this tree — here, the spreadsheet below, and the archive vault — each with its own
         lifetime for the object URL. */
      saveBlobAsFile(blob, `${payload.file_name}.pdf`);
      /* THE DIALOG CLOSES ON SUCCESS AND ONLY ON SUCCESS (§25). It used to close before the request
         was made, which put the failure sentence on a screen the reader had already left. */
      setExportOpen(false);
    } catch (err) {
      // The reader gets the translated sentence; the renderer's own words go to the console.
      // `err.message` here is the backend's diagnostic — "PDF renderer returned 500:
      // page.waitForFunction: Timeout 12000ms exceeded." — raw, English, and in front of a Dutch
      // reader on all 22 locales. Same family as #445: the technical fallback exists so the
      // internal string does not have to be the sentence (#646).
      console.error("[reports] PDF export failed", err);
      /* HER SENTENCE SAYS WHAT DID NOT HAPPEN, and adds the half a reader actually needs: the
         report is untouched. `pdfExportError` said only that the export failed, which leaves open
         whether the thing being exported survived it. */
      setExportError(t(printFailureKey(err, "reports.builderUi.exportDialog.failed")));
    } finally {
      setIsExportingPdf(false);
    }
  }

  async function downloadAsXlsx(options: ReportExcelOptions) {
    if (!generatedConfig || generatedWidgets.length === 0 || isExportingXlsx) return;

    setIsExportingXlsx(true);
    setShareNotice(null);
    /* HER RULE (§25): the failure line goes on the NEXT ATTEMPT, not on a timer — cleared here,
       where the next attempt begins, and nowhere else. */
    setExcelError(null);

    /* "Alleen de tabellen" keeps the table blocks and drops the rest from the workbook; the Report
       sheet and every label travel unchanged. */
    const chosen =
      options.scope === "tables"
        ? {
            ...generatedConfig,
            widgets: generatedConfig.widgets.filter((widget) => widget.type === "table"),
            layout: generatedConfig.layout.filter((slot) =>
              generatedConfig.widgets.some(
                (widget) => widget.id === slot.widgetId && widget.type === "table",
              ),
            ),
          }
        : generatedConfig;

    try {
      const blob = await api.reports.exportXlsx({
        from_date: fromDate,
        to_date: toDate,
        locale: getActiveLanguageTag().slice(0, 2),
        runtime_filters: {},
        /* THE SHEET NAMES ARE THE BLOCK NAMES THE READER SEES.
           The backend names each tab from `style.title`, and a preset's title is an ENGLISH SOURCE
           STRING that only this side resolves — so a Dutch report came back as a workbook of
           `Household flow map`, `Income vs expense momentum`, `Spending composition`. Measured on
           the running builder: six tabs, six English names, against six Dutch headings on the
           sheet the reader had just looked at. The config that travels carries the words that were
           on screen. */
        config_json: {
          ...chosen,
          widgets: chosen.widgets.map((widget) => ({
            ...widget,
            style: {
              ...widget.style,
              title: localizePresetText(t, String(widget.style?.title ?? "")),
            },
          })),
        },
        file_name: options.fileName,
        /* The TITLE inside the workbook is the report's own name — the period is already a column
           of every sheet, and a heading that repeats it reads as a second, competing statement.
           Only the FILE name carries it, because that is where two runs have to be told apart. */
        report_title:
          localizePresetText(t, activeTemplate?.name ?? "").trim() ||
          t("reports.builderUi.untitledWidget"),
        /* THE WORKBOOK'S OWN WORDS, IN THE READER'S LANGUAGE (`workbook-labels.ts`, which says why
           they travel), and the three only this screen knows: the period, the source and the
           moment of updating. */
        labels: {
          ...workbookLabels(generatedWidgets, t),
          period: formatPaperPeriod(fromDate, toDate),
          /* THE TWO LINES THE DIALOG PROMISES ("titel, periode, bron en het moment van bijwerken")
             and the sheet's head already prints — the same words, so the tab says what the page
             said. Sent only when there is something to say. */
          ...(activeTemplate
            ? {
                source: `${t("reports.builderUi.templateSourcePrefix")}: ${t(
                  `reports.builderUi.source.${activeTemplate.source}` as never,
                )}`,
              }
            : {}),
          ...(generatedAt
            ? { updated: t("reports.builderUi.paper.updatedAt", { at: generatedAt }) }
            : {}),
        },
        /* HER §22: "mee in Excel op het tabblad Rapport met paginanummer". The planner never
           sees a note, and the page it stands on is decided here, by the sheet's own pagination
           — so the client says which page. Empty notes do not print (§22) and do not travel. */
        notes: chosen.widgets.flatMap((widget) => {
          if (widget.type !== "note") return [];
          const text = String(widget.style?.text ?? "").trim();
          if (!text) return [];
          return [
            {
              page: destinationOf(chosen, widget.id, paper)?.page ?? 1,
              heading: widget.style?.showHeading
                ? localizePresetText(t, String(widget.style?.title ?? "")).trim() || null
                : null,
              text,
            },
          ];
        }),
      });
      saveBlobAsFile(blob, `${options.fileName}.xlsx`);
      /* THE DIALOG CLOSES ON SUCCESS AND ONLY ON SUCCESS (§25), like the PDF one. */
      setExcelOpen(false);
    } catch (err) {
      console.error("[reports] XLSX export failed", err);
      /* HER SENTENCE, INSIDE THE DIALOG: "Het bestand is niet gemaakt. Probeer het opnieuw." A line
         under the bar was what stood here — behind the menu the reader had just used. */
      setExcelError(t("reports.builderUi.excelDialog.failed"));
    } finally {
      setIsExportingXlsx(false);
    }
  }

  /**
   * HER FOUR CHOICES, EACH REACHING SOMETHING (her section 13 dialog).
   *
   * They are applied to a CLONE of the print target and never to the document on screen: the
   * export must be able to leave a block out without the reader's canvas flickering, and a DOM the
   * export mutated in place would be the next thing to drift from what was looked at.
   */
  function collectPdfExportPayload(options?: ReportExportOptions): ReportPdfExportRequest {
    const reportRoot = document.querySelector<HTMLElement>("[data-paper-stack]");
    if (!reportRoot) {
      throw new Error(t("reports.previewNotAvailable"));
    }

    const stylesheet_hrefs = Array.from(
      document.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'),
    )
      .map((link) => link.href)
      .filter((href) => href.length > 0);

    const inline_style_blocks = Array.from(document.querySelectorAll<HTMLStyleElement>("style"))
      .map((styleTag) => styleTag.textContent ?? "")
      .filter((content) => content.trim().length > 0);

    const chosenPaper = options?.paper ?? paper;

    const clone = reportRoot.cloneNode(true) as HTMLElement;
    /* THE ID THE PIPELINE CONTRACTS ON. The render route refuses a payload without it and the
       finisher waits for it; both are about "is there a report in here", which is still true.
       Handing it to the clone keeps that contract while the thing behind it changes. */
    clone.id = "report-builder-print-target";
    /* AND THE ONE NEW FACT: this payload is ALREADY paper — sheets, heads, footers and all — so
       the finisher must not build a cover or a contents page of its own on top of it. */
    clone.setAttribute("data-paper-export", "canvas");
    /* THE PAPER TRAVELS AS AN ATTRIBUTE, NOT AS A `@page` BLOCK OF OUR OWN, and the first pass had
       it the other way round. The finisher writes its own `@page` — the sheet size and a zero
       margin — after the client's inline styles, so a rule sent from here is overridden by the one
       that follows it. One page rule, in the one place that owns it. */
    clone.setAttribute("data-report-paper", chosenPaper);
    /* HER COVER RULE, AS THE CANVAS IS ALREADY DRAWING IT. The dialog's answer went into the
       canvas's own state before this ran, so the sheet stack in hand either has a cover or does
       not; this attribute only tells the finisher which, for the running-head reset. */
    clone.setAttribute("data-report-cover", showCover ? "on" : "off");
    /* THE READER'S ZOOM IS NOT THE FILE'S SCALE. The stack is drawn at whatever the chip row says
       — 89% on a narrow window — and it is inset to sit under the paper column. A file has neither
       a window nor a column. */
    clone.style.transform = "";
    clone.style.marginLeft = "0px";
    /* WHAT EXISTS FOR THE HAND AND NOT FOR THE PAGE (§5: "op het vel staat dus alleen wat er
       gedrukt wordt"): the two controls in the margin, the insert line, the sheet captions, the
       first-time card. Marked at the source rather than guessed at here, so a control added later
       is either marked or visibly wrong on the first export. */
    for (const node of Array.from(clone.querySelectorAll<HTMLElement>("[data-paper-chrome]"))) {
      node.remove();
    }
    /* AND WHAT THE DRAG LIBRARY LEAVES BEHIND. dnd-kit appends two 1x1 live regions to the stack
       for screen-reader announcements ("To pick up a draggable item, press the space bar"). They
       are invisible, so they cost nothing to look at — and they are the stack's LAST children, so
       a rule about the last sheet was reading an aria announcement instead. They are also, plainly,
       instructions for using a mouse inside a printed document. */
    for (const node of Array.from(
      clone.querySelectorAll<HTMLElement>('[id^="DndLiveRegion"], [id^="DndDescribedBy"]'),
    )) {
      node.remove();
    }
    /* A BLANK SHEET LOOKS LIKE A FAULT IN A FILE — her §21, in her own words: "een blanco vel in
       een bestand ziet eruit als een fout". It exists on the canvas, with its dashed edge and its
       sentence, because there it is a place to put something. */
    for (const sheet of Array.from(clone.querySelectorAll<HTMLElement>("[data-paper-page]"))) {
      if (sheet.querySelector("[data-empty-page]")) (sheet.parentElement ?? sheet).remove();
    }
    if (options?.scope === "page") {
      /* "ALLEEN DEZE PAGINA" MEANS THE SHEET THE CANVAS CALLS ACTIVE — the same number the page
         chips mark — so the file matches what was on screen when it was asked for. The cover goes
         with it: a single inside page is not a report that needs a cover. */
      clone.querySelector("[data-paper-cover]")?.parentElement?.remove();
      /* THE APPENDIX SHEETS ARE SHEETS TOO, AND THEY ARE NUMBERED AFTER THE CONTENT ONES. Their
         own attribute counts from 1 inside the appendix, so it is translated here rather than in
         the canvas — the canvas numbers them for the footer, and this is the only place the two
         numbering schemes have to be the same one. Without this, asking for "only this page" while
         looking at an appendix sheet matched no content sheet and produced an empty file. */
      for (const sheet of Array.from(
        clone.querySelectorAll<HTMLElement>("[data-paper-page], [data-paper-appendix]"),
      )) {
        const own = sheet.getAttribute("data-paper-page");
        const number = own
          ? Number(own)
          : pageCount + Number(sheet.getAttribute("data-paper-appendix"));
        if (number !== activePage) (sheet.parentElement ?? sheet).remove();
      }
    }

    return {
      report_html: clone.outerHTML,
      stylesheet_hrefs,
      inline_style_blocks,
      file_name: options?.fileName?.trim() || exportBaseName(),
      export_profile: "comfortable",
      /* THE ARCHIVE ROW'S COLUMNS (her §16): the window this print covers, and the saved report
         it came from — a preset that was never saved has no id, and the server drops one it
         does not know rather than failing after the render. */
      period_from: fromDate,
      period_to: toDate,
      template_id: activeTemplate?.persistedId ?? null,
      report_title: activeTemplate ? localizePresetText(t, activeTemplate.name) : null,
    };
  }

  /* THE SUBJECT THE SERVER WOULD HAVE WRITTEN (her §14: "voorgevuld als `titel · periode`"), so an
     untouched field sends exactly what a recurring delivery sends. `report_mailer._build_email_subject`
     builds the same string from the same two parts; this one is only the prefill a reader can edit. */
  const defaultShareSubject = activeTemplate
    ? `${localizePresetText(t, activeTemplate.name)} \u00b7 ${formatPaperPeriod(fromDate, toDate)}`
    : undefined;

  async function shareAsPdf(recipientEmail: string, message: string, subject: string) {
    if (!generatedConfig || generatedWidgets.length === 0 || shareReportMutation.isPending) return;

    setError(null);
    setShareNotice(null);

    try {
      const payload = collectPdfExportPayload();
      const result = await shareReportMutation.mutateAsync({
        ...payload,
        recipient_email: recipientEmail,
        message: message.trim().length > 0 ? message : null,
        // Blank means "whatever the server would have written" — the same `title · period`.
        subject: subject.trim().length > 0 ? subject : null,
      });

      const deliveryMeta = result.mocked_delivery ? "mock outbox" : result.provider;
      setShareNotice(
        t("reports.builderUi.sharedNotice", {
          email: result.recipient_email,
          delivery: deliveryMeta,
        }),
      );
    } catch (err) {
      /* ONE LINE, IN THE DIALOG (§25). The share dialog renders its own failure sentence from the
         rethrown error; a second red line under the bar — measured on 3 September 2026 — said the
         same thing behind the dialog the reader was looking at. */
      console.error("report share failed", err);
      throw err;
    }
  }

  /* THE SHORTCUT LAYER (§25) and the way back (§6). Both hang off the one place a composition
     changes, so a gesture and a keystroke cannot disagree about what "the last change" was.

     WHAT IS DELIBERATELY ABSENT: `Tab` and the click modifiers. Tab already walks the blocks —
     every one is an `<article>` with a tab stop and the focus ring IS the selection ring — and
     multi-select is a second design (her §6 gives it its own inspector shape) rather than a
     keystroke. Both are named in the register instead of half-built here. */
  function withHistory(next: (template: LocalTemplate) => LocalTemplate) {
    const current = activeTemplateRef.current;
    if (current) remember(current.config);
    updateActiveTemplate(next);
  }

  /**
   * A TEMPLATE COMES IN BEHIND WHAT IS ALREADY THERE — her §25, and the owner's ruling.
   *
   * "Een sjabloon kiezen terwijl er al inhoud staat: hij komt erachter, nooit in de plaats.
   * Vervangen zou de enige actie in dit scherm zijn die werk weggooit dat je niet zag verdwijnen."
   *
   * Measured before this existed: picking a template on a report of six blocks left three. Every
   * workflow run in this project chose a template at some point, and each one recorded the
   * replacement as ordinary behaviour — the loss is invisible precisely because the new report
   * looks correct.
   *
   * The shelf holds two kinds of row and they are not the same act: one of Balance's fourteen is a
   * TEMPLATE and is added; a report you saved is a REPORT and is opened. That distinction is what
   * makes "add" safe to make the default — nothing you wrote is ever the thing being appended.
   */
  function appendTemplateToCanvas(sourceLocalId: string) {
    const template = activeTemplateRef.current;
    const source = templates.find((item) => item.id === sourceLocalId);
    if (!template || !source || source.config.widgets.length === 0) return;

    /* FRESH IDS, or the two halves collide: every one of Balance's fourteen numbers its blocks
       from w1, so appending any of them to any other would give two blocks the same name — and
       the resolved answers are joined to the config BY that name. */
    const taken = [...template.config.widgets];
    const renamed = new Map<string, string>();
    const incoming = source.config.widgets.map((widget) => {
      const copy = JSON.parse(JSON.stringify(widget)) as ReportTemplateWidget;
      copy.id = nextWidgetId(taken);
      taken.push(copy);
      renamed.set(widget.id, copy.id);
      return copy;
    });
    const incomingLayout = source.config.layout
      .filter((slot) => renamed.has(slot.widgetId))
      .map((slot) => ({ ...slot, widgetId: renamed.get(slot.widgetId)! }));
    /* THE PAGES COME WITH IT. Appending the blocks alone would let the flow reflow the seam — the
       first incoming block would finish the sheet the old report ended on, and "3 pagina's erbij"
       would be a promise the canvas did not keep. */
    const incomingPages = sheetsOf(source.config)
      .map((page) => page.map((id) => renamed.get(id)).filter((id): id is string => Boolean(id)))
      .filter((page) => page.length > 0);

    remember(template.config);
    const before = sheetsOf(template.config);
    updateActiveTemplate((current) => ({
      ...current,
      config: {
        ...current.config,
        widgets: [...current.config.widgets, ...incoming],
        layout: normalizeLayout([...current.config.layout, ...incomingLayout]),
        pages: [...before, ...incomingPages],
      },
    }));

    /* Her §25 on what follows the add: "na het toevoegen springt het canvas naar de eerste
       nieuwe pagina". */
    const lead = incoming[0]?.id ?? null;
    setSelectedWidgetId(null);
    setReveal(lead ? { id: lead, place: "page" } : null);
    /* HER PILL, WORD FOR WORD: "Sjabloon toegevoegd · 3 pagina's · Ongedaan maken" (§25, and
       drawn in `bouwer toetsenbord en fouten.dc.html:137`). It said the template's NAME here —
       "Profit & loss toegevoegd", in English, on a Dutch screen — where she writes the word. The
       spoken sentence keeps the name, localized the way the shelf shows it. */
    showToast({
      message: t("reports.builderUi.templateAddedPages", { count: incomingPages.length }),
      onUndo: () => stepHistory("undo"),
      undoLabel: t("common.undo"),
    });
    setSpokenMove(
      t("reports.builderUi.templateAddedSpoken", {
        name: localizePresetText(t, source.name),
        count: incoming.length,
        page: before.length + 1,
      }),
    );
  }

  function duplicateSelected() {
    const template = activeTemplateRef.current;
    const widget = template?.config.widgets.find((item) => item.id === selectedWidgetId);
    if (!template || !widget) return;
    const copy = {
      ...(JSON.parse(JSON.stringify(widget)) as ReportTemplateWidget),
      id: nextWidgetId(template.config.widgets),
    };
    const at = template.config.layout.findIndex((slot) => slot.widgetId === widget.id);
    const slot = template.config.layout[at];
    const pages = pagesWithBlock(template.config.pages, copy.id, widget.id);
    withHistory((current) => ({
      ...current,
      config: {
        ...current.config,
        widgets: [...current.config.widgets, copy],
        ...(pages ? { pages } : {}),
        /* DIRECTLY BEHIND IT (§25: "dupliceren, direct erachter"). At the end of the list it would
           be a different act: you would have to go and find it. */
        layout: normalizeLayout([
          ...current.config.layout.slice(0, at + 1),
          { ...(slot ?? { x: 0, y: 0, w: 6, h: 4 }), widgetId: copy.id },
          ...current.config.layout.slice(at + 1),
        ]),
      },
    }));
    setSelectedWidgetId(copy.id);
  }

  function moveSelected(by: number) {
    const template = activeTemplateRef.current;
    if (!template || !selectedWidgetId) return;
    const ids = template.config.layout.map((slot) => slot.widgetId);
    const at = ids.indexOf(selectedWidgetId);
    const to = at + by;
    if (at < 0 || to < 0 || to >= ids.length) return;
    const reordered = [...ids];
    const [moved] = reordered.splice(at, 1);
    reordered.splice(to, 0, moved!);
    withHistory((current) => ({
      ...current,
      config: {
        ...current.config,
        layout: normalizeLayout(
          reordered
            .map((id) => current.config.layout.find((slot) => slot.widgetId === id))
            .filter((slot): slot is NonNullable<typeof slot> => Boolean(slot)),
        ),
      },
    }));
    announceMove(selectedWidgetId);
  }

  /** HER SENTENCE, composed from where the block ENDED UP (§25): "Geldstroom verplaatst naar pagina
   *  2, positie 1 van 3". Read off the layout rather than from the key that was pressed — `cmd-down`
   *  on the last block of a sheet lands on the next one, and a sentence built from the keystroke
   *  would call that "down". */
  /* `config` IS THE CONFIG AFTER THE GESTURE. `activeTemplateRef` catches up on the next render,
     so a caller that announces straight after `updateActiveTemplate` and reads the ref names the
     place the block LEFT — measured 12 September 2026 on a drop onto page 2: "verplaatst naar
     pagina 1, positie 1 van 3". Hand the next config in, or the sentence is about the past. */
  function announcePlacement(
    widgetId: string,
    key: "movedTo" | "addedTo",
    config: ReportTemplateConfig | undefined = activeTemplateRef.current?.config,
  ) {
    if (!config) return;
    const widget = config.widgets.find((item) => item.id === widgetId);
    const where = destinationOf(config, widgetId, paper);
    if (!widget || !where) return;
    const title =
      localizePresetText(t, String(widget.style?.title ?? "")).trim() ||
      t(`reports.builderUi.widgetType.${widget.type}.label` as never);
    setSpokenMove(
      t(`reports.builderUi.${key}` as never, {
        name: title,
        page: where.page,
        position: where.position,
        total: where.onPage,
      }),
    );
  }

  function announceMove(widgetId: string, config?: ReportTemplateConfig) {
    announcePlacement(widgetId, "movedTo", config);
  }

  function stepHistory(direction: "undo" | "redo") {
    const template = activeTemplateRef.current;
    if (!template) return;
    const here: HistoryEntry = {
      config: cloneConfig(template.config),
      period: { fromDate, toDate },
    };
    const next = direction === "undo" ? history.undo(here) : history.redo(here);
    if (!next) return;
    textRunRef.current = null;
    updateActiveTemplate((current) => ({ ...current, config: next.config }));
    /* THE PERIOD GOES BACK THROUGH THE PANE, which owns it: it adopts the window and asks for
       the figures the way a reader's own change does. The report filter (§23) and the compare
       switch (§9) are in no block's question, so `carryOrDropResolution` cannot see them move;
       they take the path they took on the way in. */
    if (next.period.fromDate !== fromDate || next.period.toDate !== toDate) {
      restoringPeriodRef.current = `${next.period.fromDate}|${next.period.toDate}`;
      setPeriodRestore((prev) => ({ ...next.period, seq: (prev?.seq ?? 0) + 1 }));
      return;
    }
    const before = template.config;
    if (
      JSON.stringify(before.filters ?? null) !== JSON.stringify(next.config.filters ?? null) ||
      (before.compare ?? true) !== (next.config.compare ?? true)
    ) {
      void generateReport({ fromDate, toDate }, next.config);
    }
  }

  /* HER THREE CHIP ACTIONS (§21). Every one of them works on the page ASSIGNMENT rather than on
     the flow, and the first of them is what turns a flowed report into an assigned one — which is
     why `pagesOf` derives before it edits.

     DELETING TAKES THE BLOCKS WITH IT, and that is her ruling rather than the easy one: "niet naar
     de vorige pagina, want dan verplaatst een verwijderactie stilletjes werk naar een plek die je
     niet ziet". The pill says how many went, and one click puts them all back. */
  /**
   * `cmd-left` / `cmd-right` — her §25, and until tonight the two shortcuts of the twelve that were
   * declared and never wired: the hook offered the handlers and this file passed none, so pressing
   * them did nothing at all. A shortcut table that lists a key which does nothing is worse than one
   * that omits it, because the reader stops trusting the whole table.
   *
   * A move OFF the last sheet makes a new one, which is her own layout rule ("past het daar niet
   * meer, dan begint er een pagina"); a move before the first is simply not a place.
   */
  /** Every chosen block onto one sheet — her only two multi-block actions, with delete (§2). */
  function moveSelectionToPage(page: PageTarget) {
    moveWidgetsToPage(selectedWidgetIds, page);
  }

  /** The one move behind both gestures (§6): the inspector's chips and a drop on a page chip.
   *  Returns the config after the move, which is what an announcement has to read. */
  function moveWidgetsToPage(
    ids: readonly string[],
    page: PageTarget,
  ): ReportTemplateConfig | null {
    const template = activeTemplateRef.current;
    if (!template || ids.length === 0) return null;
    const pages = pagesAfterMove(sheetsOf(template.config), ids, page);
    remember(template.config);
    updateActiveTemplate((current) => ({ ...current, config: { ...current.config, pages } }));
    return { ...template.config, pages };
  }

  /* A DRAGGED BLOCK LET GO OVER A CHIP (§6: "tijdens het slepen worden de paginachips zelf een
     doel"). The drop carries one block; when that block is part of the selection the selection
     goes with it, which is what the same gesture does everywhere else on a desktop — and what
     "naar pagina" in the inspector would have done for the same blocks. Announced like every other
     move (§25), because a block that leaves the sheet under the pointer is the move a screen reader
     most needs named. */
  function dropWidgetOnPage(widgetId: string, page: PageTarget) {
    const ids = selectedWidgetIds.includes(widgetId) ? selectedWidgetIds : [widgetId];
    const next = moveWidgetsToPage(ids, page);
    if (next) announceMove(widgetId, next);
  }

  /** HER PILL, NOT A QUESTION (§3): "geen dialoog vóór de daad, wel een weg terug erna". */
  function deleteSelection() {
    const template = activeTemplateRef.current;
    if (!template || selectedWidgetIds.length === 0) return;
    const doomed = new Set(selectedWidgetIds);
    remember(template.config);
    updateActiveTemplate((current) => ({
      ...current,
      config: withoutWidgets(current.config, doomed),
    }));
    setSelectedWidgetIds([]);
    /* R14: "wat er gebeurde, met het getal". Her single-block pill deliberately carries no number
       (§6); for two or more, the number is the whole difference between this bar and that one.
       Measured on 3 September 2026: two blocks went and the bar read "Verwijderd". Said aloud too
       — her §25 example is "3 blokken verwijderd. Ongedaan maken met cmd-Z", and this path spoke
       nothing. */
    const blocks = t("reports.builderUi.multi.count", { count: doomed.size });
    setSpokenMove(t("reports.builderUi.blocksDeletedSaid", { blocks }));
    /* AND IT MERGES WITH `deleteWidget`, weighted (her §7, 4 September: "twee verwijderingen kort
       na elkaar smelten samen tot één pil"). The weight is what makes the merged sentence true:
       the provider counts BARS, so three-then-one would have said "2 blokken verwijderd" with four
       blocks gone. `mergeCount` makes it say four. */
    showToast({
      message:
        doomed.size === 1
          ? t("reports.builderUi.blockDeleted")
          : t("reports.builderUi.blocksDeleted", { count: doomed.size }),
      onUndo: () => stepHistory("undo"),
      undoLabel: t("common.undo"),
      mergeKey: "block-deleted",
      mergedMessage: (count) => t("reports.builderUi.blocksDeleted", { count }),
      mergeCount: doomed.size,
      place: "center",
    });
  }

  function moveSelectedToPage(by: number) {
    const template = activeTemplateRef.current;
    if (!template || !selectedWidgetId) return;
    const pages = sheetsOf(template.config).map((page) => [...page]);
    const from = pages.findIndex((page) => page.includes(selectedWidgetId));
    if (from < 0) return;
    const to = from + by;
    if (to < 0) return;
    pages[from] = pages[from]!.filter((id) => id !== selectedWidgetId);
    if (to >= pages.length) pages.push([selectedWidgetId]);
    else pages[to] = [...pages[to]!, selectedWidgetId];
    const next = pages.filter((page) => page.length > 0);
    remember(template.config);
    updateActiveTemplate((current) => ({ ...current, config: { ...current.config, pages: next } }));
    announceMove(selectedWidgetId, { ...template.config, pages: next });
  }

  function withPages(next: (pages: string[][]) => string[][]) {
    const template = activeTemplateRef.current;
    if (!template) return;
    remember(template.config);
    const pages = next(sheetsOf(template.config));
    updateActiveTemplate((current) => ({
      ...current,
      config: { ...current.config, pages },
    }));
  }

  function deletePage(at: number) {
    const template = activeTemplateRef.current;
    if (!template) return;
    const pages = sheetsOf(template.config);
    const doomed = new Set(pages[at] ?? []);
    remember(template.config);
    updateActiveTemplate((current) => ({
      ...current,
      config: {
        ...current.config,
        widgets: current.config.widgets.filter((widget) => !doomed.has(widget.id)),
        layout: normalizeLayout(current.config.layout.filter((slot) => !doomed.has(slot.widgetId))),
        pages: removePage(pages, at),
      },
    }));
    /* THE PILL, NOT A DIALOG (§6, §21): "Verwijderen kent geen bevestigingsvraag, maar wel een weg
       terug." It names what went — the page AND how many blocks — because a page number alone does
       not tell you what you are getting back. */
    showToast({
      message: t("reports.builderUi.paper.pageRemoved", { page: at + 1, count: doomed.size }),
      onUndo: () => stepHistory("undo"),
      undoLabel: t("common.undo"),
      // Two pages in a row merge into one bar with one Undo for both (R14 v4.11).
      mergeKey: "page-deleted",
      mergedMessage: (count) => t("reports.builderUi.pagesRemoved", { count }),
      place: "center",
    });
    /* AND SAID ALOUD, with the count her §25 puts in it: "Pagina 2 verwijderd met 3 blokken. Nu 2
       pagina's." The pill says the first half on screen; a reader who cannot see it is otherwise
       told nothing at all about the largest single deletion this screen offers. The two counts
       each take their own plural — "Nu 1 pagina's" was measured on 3 September 2026. */
    setSpokenMove(
      t("reports.builderUi.pageDeletedSaid", {
        page: at + 1,
        blocks: t("reports.builderUi.multi.count", { count: doomed.size }),
        pages: t("reports.builderUi.templatePages", { count: Math.max(0, pages.length - 1) }),
      }),
    );
  }

  function duplicatePage(at: number) {
    const template = activeTemplateRef.current;
    if (!template) return;
    const pages = sheetsOf(template.config);
    const source = pages[at] ?? [];
    const copies = new Map<string, string>();
    let taken = [...template.config.widgets];
    for (const id of source) {
      const widget = template.config.widgets.find((item) => item.id === id);
      if (!widget) continue;
      const copy = {
        ...(JSON.parse(JSON.stringify(widget)) as ReportTemplateWidget),
        id: nextWidgetId(taken),
      };
      taken = [...taken, copy];
      copies.set(id, copy.id);
    }
    remember(template.config);
    updateActiveTemplate((current) => ({
      ...current,
      config: {
        ...current.config,
        widgets: taken,
        layout: normalizeLayout([
          ...current.config.layout,
          ...source
            .map((id) => current.config.layout.find((slot) => slot.widgetId === id))
            .filter((slot): slot is NonNullable<typeof slot> => Boolean(slot))
            .map((slot) => ({ ...slot, widgetId: copies.get(slot.widgetId) ?? slot.widgetId })),
        ]),
        pages: [
          ...pages.slice(0, at + 1),
          source.map((id) => copies.get(id) ?? id),
          ...pages.slice(at + 1),
        ],
      },
    }));
  }

  useReportShortcuts({
    onDelete: () => {
      if (!selectedWidgetId) return;
      /* ONE KEY, ONE PILL, ONE SNAPSHOT. `deleteWidget` remembers the config and raises the pill
         itself (`Verwijderd · Ongedaan maken`, her §6 — no name, no count, by her ruling in
         `besluiten/ANTWOORD-leeg-blok-selectie-ongedaan.md` section 3). This handler used to do
         both AGAIN: two identical bars for one keystroke, and two identical history entries, so
         the second cmd-Z after a keyboard delete restored the state it was already in. With the
         bars now merging on `mergeKey`, the duplicate would have read "2 blokken verwijderd" for
         one block. A SET goes the way the panel's button goes — `deleteSelection`, the counted
         pill — where the key used to take the first block only and re-select the next. */
      if (selectedWidgetIds.length > 1) {
        deleteSelection();
        return;
      }
      deleteWidget(selectedWidgetId);
    },
    onDuplicate: duplicateSelected,
    onUndo: () => stepHistory("undo"),
    onRedo: () => stepHistory("redo"),
    onEscape: () => setSelectedWidgetId(null),
    onMoveUp: () => moveSelected(-1),
    onMoveDown: () => moveSelected(1),
    onPreviousPage: () => moveSelectedToPage(-1),
    onNextPage: () => moveSelectedToPage(1),
    onPrint: () => {
      setExportOpen(true);
    },
    onFindInLibrary: () => {
      /* THE FIELD IS ALWAYS ON THE PAGE NOW, so this focuses it rather than opening a door first. */
      document.querySelector<HTMLInputElement>("[data-library-search]")?.focus();
    },
  });

  if (studioView === "archive") {
    return (
      <div className="space-y-5">
        <button
          type="button"
          onClick={() => setStudioView("builder")}
          className="text-[13px] text-text-secondary underline decoration-border-strong underline-offset-4 transition-colors hover:text-text-primary"
        >
          ← {t("reports.builderUi.builderTab")}
        </button>
        <ReportArchiveVault
          /* Her `Openen` on a Balance row and her three starter cards: the preset opens on the
             sheet, by the same route the builder's own empty sheet uses. */
          onOpenTemplate={(presetId) => {
            if (!libraryItems.some((entry) => entry.id === presetId)) return;
            pickedRef.current = true;
            setActiveTemplateLocalId(presetId);
            const chosen = templates.find((entry) => entry.id === presetId);
            setSelectedWidgetId(chosen?.config.widgets[0]?.id ?? null);
            setStudioView("builder");
          }}
          onNewReport={() => {
            startBlankTemplate();
            setStudioView("builder");
          }}
        />
      </div>
    );
  }

  if (!activeTemplate) {
    return (
      <div className="space-y-5">
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => setStudioView("archive")}
            className="text-[13px] text-text-secondary underline decoration-border-strong underline-offset-4 transition-colors hover:text-text-primary"
          >
            {t("reports.builderUi.archiveTab")} →
          </button>
        </div>
        <div className="card">
          <p className="text-sm text-text-secondary">{t("reports.builderUi.noTemplateSelected")}</p>
        </div>
      </div>
    );
  }

  /* THE INSPECTOR, AS A PANEL IN THE LANE. Her §3 floats it so that selecting a block does not
     move the paper; a lane that is always present and always 272 wide keeps that promise
     without a floating element — and without the reserved margin that made the sheet shrink at
     every width below 1706. Held in a variable because the lane is declared above the point
     this used to sit at. */
  const inspectorPanel = (
    <>
      {/* THE INSPECTOR (§3, §20, §28). It FLOATS — her choice over docking it, "want zwevende
          panelen worden vervelend tegen paginaranden" is what she said about the LIBRARY; the
          inspector floats over the margin the lane above keeps free. 284px in a 308px lane.

          Below 1180 it is a strip at the foot of the window, at most 40vh, with its fields in two
          columns because the strip is wide and one column would only make it tall (§28). */}
      {/* IT EXISTS ONLY WHEN SOMETHING IS SELECTED — her section 3, in her words: "de inspecteur
          zweeft, bestaat alleen als er iets geselecteerd is, en verschuift het papier niet bij
          openen of sluiten". Measured on the running builder at 1440 on 31 August: with nothing
          selected the rail still stood, holding an empty "Widgetinstellingen — selecteer een
          widget" card, and it covered the period chip, the PDF button and Bijwerken. The lane
          stays reserved either way (the sheet column keeps its 308px), so nothing moves when this
          appears; only the panel itself comes and goes. */}
      {/* MORE THAN ONE BLOCK, AND THE PANEL CHANGES (§2). Her rule is not "hide most of it": the
          count, the two things that are true of every block at once, and a line saying why the rest
          is per block. */}
      {selectedWidgetIds.length > 1 ? (
        <FloatingInspector
          anchorId={selectedWidgetIds[0] ?? null}
          stacked={stacked}
          moved={inspectorAt}
          onMove={setInspectorAt}
        >
          <MultiSelectionPanel
            flat
            count={selectedWidgetIds.length}
            pageCount={pageCount}
            onMoveToPage={(page) => moveSelectionToPage(page)}
            onDelete={() => deleteSelection()}
            onClose={() => setSelectedWidgetIds([])}
          />
        </FloatingInspector>
      ) : selectedWidget ? (
        <FloatingInspector
          anchorId={selectedWidget.id}
          stacked={stacked}
          moved={inspectorAt}
          onMove={setInspectorAt}
        >
          <aside
            /* "complementary de inspecteur" — the element was right and the name was missing, and
               an unnamed landmark in a list of landmarks is a door with no sign on it. The card,
               the padding and the raised ground now belong to the shell around it, which is what
               is actually hanging over the paper. */
            aria-label={t("reports.builderUi.widgetSettingsTitle")}
          >
            <WidgetPropertiesPanel
              widget={selectedWidget}
              onChange={updateWidget}
              categories={categories ?? []}
              onClose={() => setSelectedWidgetId(null)}
              onDelete={selectedWidget ? () => deleteWidget(selectedWidget.id) : undefined}
              /* THE OTHER HALF OF HER §5 SPLIT: the sheet carries the fact, the panel carries the
               way forward. The reason comes off the resolved payload rather than being guessed
               from an empty dataset, because "er was niets" and "we konden het niet vragen" are
               two different sentences and an empty array is the same array in both. */
              emptyReason={
                generatedWidgets.find((entry) => entry.widget_id === selectedWidget?.id)
                  ?.empty_reason ?? null
              }
              /* WHICH WINDOW THIS BLOCK READ, straight off the stamp. Declared, not measured: the
               panel is about the setting, and a level whose snapshots start halfway through would
               otherwise report a shorter window than the one it was resolved over. */
              ownWindow={ownWindowOf(
                generatedWidgets.find((entry) => entry.widget_id === selectedWidget?.id),
              )}
              appliedLimit={
                generatedWidgets.find((entry) => entry.widget_id === selectedWidget?.id)?.question
                  ?.applied_limit ?? null
              }
              /* THE SAME DESTINATION THE DASHBOARD USES for the same sentence
               (`savings-goals-card.tsx`): one anchor, so a reader who follows this button lands
               where a reader who follows that one lands. */
              /* THE SAME ANCHOR THE DASHBOARD USES for the same sentence, and a link rather than a
               push: one destination, one spelling, and no router hook in a component that five
               test files mount outside one. */
              connectAccountHref={bankLink.href}
              connectAccountAction={bankLink.action}
              /* §23: "de inspecteur zegt het met een knop *Filter openen*". The same panel the bar
               opens — a second one would be a second answer to one question. */
              onOpenFilter={() => setFilterOpen(true)}
              span={
                selectedWidget?.type === "note"
                  ? {
                      w:
                        activeTemplate.config.layout.find(
                          (slot) => slot.widgetId === selectedWidget.id,
                        )?.w ?? 6,
                      onPick: (w) => setWidgetSpan(selectedWidget.id, w),
                    }
                  : undefined
              }
              flat
            />
          </aside>
        </FloatingInspector>
      ) : null}
    </>
  );

  return (
    /* 28px OF AIR ABOVE THE FIRST INK, which is what every other screen in this app has and this
       one did not. Measured on the running page: the header ends at 69 on both, and on the four
       data tabs the page head's own `pt-[28px]` puts their first ink at 97 — while the builder's
       bar started at 69, against the chrome. Dropping the page head was right (a 34px serif
       "Rapporten" over a screen whose tabs already say where you are is weight for nothing); its
       top margin was not part of what was wrong. */
    <div className="space-y-5 pt-[28px]">
      {/* THE REPORT NAMES ITSELF ON THE BAR'S OWN ROW — her section 2, "Chroom: twee banden, niet
        meer". The name and description were a header of their own above the bar, and under them a
        row of three chips: source, latest version and updated-at. Her band 2 is enumerated and
        closes with "Meer niet"; version numbers are named among what the chrome does NOT hold.
        The source now prints in the report head on page 1 where she puts it, the date is what the
        save line already says, and "Archief" is a `···` item (section 10) and already one. */}
      {/* ABOVE THE PAGE, NOT UNDER IT (her form answer, §1). The period and the three
          exports are what you do TO the report, so they sit with its name and not at the
          bottom of a strip a reader had to scroll 5.000px to find. What stayed in this
          component is what belongs to the act: the re-resolve, the planner's warnings, the
          FX caveat, the failure line — and the export source itself, which is fixed and off
          screen, so where it sits in the markup no longer decides anything. */}
      <RenderPreviewPane
        filterControl={
          <ReportFilterFlyout
            value={reportFilter}
            onChange={setReportFilter}
            accounts={accounts ?? []}
            categories={categories ?? []}
            open={filterOpen}
            onOpenChange={setFilterOpen}
            /* HER A3: the hand-kept accounts a block on this report cannot read, counted off the
               scopes the blocks were answered under (#642) — an account that no restricting scope
               names falls outside the figure that scope produced. */
            manualOutside={
              (accounts ?? []).filter(
                (account) =>
                  account.is_manual &&
                  account.is_active &&
                  generatedWidgets.some(
                    (widget) =>
                      widget.question?.scope?.restricts_accounts &&
                      !(widget.question.scope.account_ids ?? []).includes(account.id),
                  ),
              ).length
            }
          />
        }
        compare={{ on: activeTemplate.config.compare !== false, onToggle: toggleCompare }}
        fromDate={fromDate}
        toDate={toDate}
        period={periodRestore}
        onGenerate={(range) => {
          /* A PERIOD CHANGE IS A STEP BACK TOO (her NALOOP ruling) — remembered with the window
             the figures are for now, unless the pane is handing back the window a step restored. */
          const window = `${range.fromDate}|${range.toDate}`;
          const restoring = restoringPeriodRef.current === window;
          restoringPeriodRef.current = null;
          if (!restoring && activeTemplate && window !== `${fromDate}|${toDate}`) {
            remember(activeTemplate.config);
          }
          void generateReport(range);
        }}
        /* `BIJWERKEN` NOW SAYS WHAT IT DID. It fetches fresh figures for the window that is
           already on screen, so on a report nothing has changed under, the only visible effect
           was one word in the report head's `bijgewerkt {tijd}` — and only if the minute had
           turned. The owner's words: "staat prominent in beeld en doet niets zichtbaars. Geen
           uitleg, geen terugkoppeling."

           Three repairs in one: the button reports that it is working (`isUpdating` was the
           literal `false`, so it never did and could be pressed again mid-flight), it confirms
           when it lands, and it says nothing when it did not — a receipt for a failed refresh
           would be worse than silence, and the error line beneath the bar already speaks. */
        onUpdate={async () => {
          /* THE SHIMMER IS `BIJWERKEN`'S, not every resolve's (§19): an edit re-resolves one
             block and the composition around it stays legible; this is the one gesture that
             fetches new figures for a report nothing changed under. */
          setUpdatingFigures(true);
          try {
            const landed = await generateReport({ fromDate, toDate });
            if (landed) showToast({ message: t("reports.builderUi.bar.updateDone") });
          } finally {
            setUpdatingFigures(false);
          }
        }}
        isUpdating={previewMutation.isPending}
        onDownloadPdf={() => setExportOpen(true)}
        onDownloadXlsx={() => setExcelOpen(true)}
        onSharePdf={shareAsPdf}
        shareSubject={defaultShareSubject}
        onSaveAsNewReport={() => setSaveAsKind("report")}
        onSaveAsTemplate={() => setSaveAsKind("template")}
        onArchive={() => setStudioView("archive")}
        onRecurring={() => setScheduleOpen(true)}
        onDeleteReport={
          activeTemplate.source === "saved"
            ? () => void deleteSavedTemplate(activeTemplate.id)
            : null
        }
        /* THE REASON AND THE ACT ARE TWO FIELDS. `isBuiltin` says it is one of Balance's own;
           `source` says whether there is a row to delete. Read from one, the `···` menu told a
           reader on their own unsaved draft that it was "a Balance standard report" and to save
           it as a new report to edit it — which is what they were doing (measured 13 September). */
        isSystemReport={activeTemplate.isBuiltin}
        saveState={
          <ReportSaveStateLine
            status={saveStatus}
            onRetry={retrySave}
            onSave={() => void saveTemplateAsNew()}
          />
        }
        isDownloadingPdf={isExportingPdf}
        isDownloadingXlsx={isExportingXlsx}
        isSharingPdf={shareReportMutation.isPending}
        shareNotice={shareNotice}
        error={error}
        refreshFailed={refreshFailed}
        onRetryRefresh={() => {
          void generateReport({ fromDate, toDate });
        }}
        generatedConfig={generatedConfig}
        generatedWidgets={generatedWidgets}
        drilldownRequest={drilldownRequest}
      />

      {/* HER WERKRUIMTE (§3), and her window (§28): bibliotheek · papier · inspecteur.

          WHAT THIS REPLACES. One twelve-column grid with a single panel on the left carrying BOTH
          the library and the block settings behind two tabs, and the canvas beside it. Her screen
          has three columns and no tabs: the library is a column, the sheet is the middle, and the
          inspector floats in the right margin over a lane that is RESERVED whether or not anything
          is selected — "zo blijft de belofte staan dat het papier niet verspringt bij het
          aanklikken van een blok".

          THE RESERVATION IS THE POINT AND IT IS ARITHMETIC. The right edge of the sheet sits at
          545 + V/2 and the left edge of the inspector at V − 308, so below 1706px the inspector lay
          OVER the sheet: 133px at 1440, 213px at 1280 — of which 137px over the text column,
          exactly where a table right-aligns its amounts. */}
      <div
        data-builder-shell={band}
        /* THE APP'S COLUMN, AND ONE LANE IN IT. What stood here measured the window, subtracted two
           lanes and a gap, and pulled itself out of the page container with a translate.

           IT FILLS THE COLUMN AND THE SHEET CENTRES IN WHAT IS LEFT. Capped at 1090 and centred,
           the whole assembly sat 79px right of the app's left line — the line the mark, the eyebrow
           and the first card of every other screen stand on, and a step off it is exactly what
           "unordered" looked like the last time. So the lane takes that line, the sheet lane takes
           the rest, and the paper centres inside it: white on both sides of a sheet reads as the
           desk it lies on, which is the one place slack belongs on this screen. */
        /* NO GUTTER CONSTANT. The sheet already centres in the room it is given, so a fixed 24px
           gap simply moved the paper right by 24 and made the white on its left wider than the
           white on its right — two unequal bands where the eye expects a desk. With no gap the
           centring produces both margins itself: 91px on each side at the column's width, and the
           number follows the column rather than being written down anywhere. Stacked, the lane sits
           under the sheet and then a real gap is what separates them. */
        className={cn("flex w-full", stacked && "flex-col gap-6")}
      >
        {/* THE INSPECTOR IS NOT IN A LANE. It is fixed to the window, so where it stands in this
            tree decides nothing about the layout — only where a reader walking the landmarks meets
            it, which is before the library and after the paper's own head. */}
        {inspectorPanel}
        {/* HER TREE (section 25): "complementary de bibliotheek". It was a bare div, so a reader
            walking the landmarks of this screen found the sheet and nothing to put on it. */}
        <aside
          aria-label={t("reports.builderUi.libraryLandmark")}
          data-builder-lane={stacked ? "under" : "side"}
          className={cn(
            "flex flex-col gap-4",
            /* UNDER THE BAND, not behind it: band 2 stands under the brand bar, so a rail that
               sticks at a number of its own slides its first row under the period button. The
               two offsets are the document's (`--brand-bar`, `--band-2`), plus the row gap. */
            stacked ? "w-full" : "sticky h-fit flex-none self-start",
          )}
          style={
            stacked
              ? undefined
              : { width: PANEL_LANE, top: "calc(var(--brand-bar) + var(--band-2, 55px) + 8px)" }
          }
        >
          {/* A HEIGHT, NOT A LENGTH. `h-[calc(100vh-7rem)]` pinned this card open whatever it held,
              so the settings tab — which is 646px of controls — sat in a 1288px card with 583px of
              blank ground under the last field, and its bottom edge 188px below the fold. Hers is
              content-sized and stops 16px under her last control. `max-h` keeps the long tab (the
              fourteen templates) inside the viewport without lending its length to the short one. */}
          <div className="card flex min-h-0 flex-col overflow-hidden p-0 xl:max-h-[calc(100vh-9rem)]">
            {/* 14, NOT 16. Her library card pads its two sections by 14 (measured off her drawing:
                the header box is `14/14/10/14` and the body `0/14/16/14`), which stands her rail's
                content on x=47 at a window of 1800. Ours stood on 49 — and a row inside it added
                4px more, so the rail had two left edges where she has one. */}
            <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-[14px]">
              <>
                {templatesFailed ? (
                  <ErrorState onRetry={() => void templatesQuery.refetch()} />
                ) : null}
                <TemplateLibrary
                  open={railSearching || railSection === "templates"}
                  onToggle={() => setRailSection("templates")}
                  /* THE ROW OPENS AND THEN THE LIST OPENS, in that order and deliberately: the
                     version query follows the ACTIVE report, so opening the dialog on a row that is
                     not on the canvas would show one report's history under another report's name.
                     A wrong list is worse than one more click. */
                  onVersions={() => setVersionsOpen(true)}
                  flat
                  items={libraryItems}
                  activeId={activeTemplate.id}
                  onDeleteMany={(ids) => void deleteSavedTemplates(ids)}
                  leadAnswers={leadAnswers}
                  leadKeyOf={widgetQuestion}
                  onStartBlank={() => {
                    startBlankTemplate();
                    setRailSection("blocks");
                  }}
                  onQueryChange={setLibraryQuery}
                  blockMatches={paletteMatches(libraryQuery, t).count}
                  onHoverTemplate={setTemplateHover}
                  onSelect={(id: string) => {
                    /* HER §25, AND THE OWNER'S RULING: a template is ADDED, a saved report is
                       OPENED. `builtin` is the field that says which — the same field the shelf
                       already splits its two lists on, so the row a reader clicked and the act
                       they get cannot disagree. A report with nothing on it has nothing to lose,
                       so there the two acts are the same and opening is the plainer of them. */
                    const picked = templates.find((item) => item.id === id);
                    if (
                      (picked?.isBuiltin || picked?.ownTemplate) &&
                      id !== activeTemplateLocalId &&
                      (activeTemplate?.config.widgets.length ?? 0) > 0
                    ) {
                      appendTemplateToCanvas(id);
                      setRailSection("blocks");
                      setTemplateHover(null);
                      return;
                    }
                    setTemplateHover(null);
                    /* THE REPORT ALREADY ON THE CANVAS: nothing to switch to, and — measured on
                       :3010, 12 September 2026 — everything below wiped the answers without asking
                       for them again, so clicking the top row left six blocks reading "nog niet
                       gemeten" and both exports disabled until the reader changed something. Fold
                       the chooser and stop. */
                    if (id === activeTemplateLocalId) {
                      setRailSection("blocks");
                      return;
                    }
                    /* THE READER CHOSE ANOTHER REPORT — raise the flag the resolve effect reads.
                         Without this line the effect returns early on every switch, so the canvas
                         cleared and nothing asked for the new config: thirteen of the fourteen
                         reports could be selected and none of them could be exported.

                         ONLY WHEN THE ID ACTUALLY MOVES, and the suite proved why: the top row IS
                         the report on the canvas, so clicking it changes nothing and the effect
                         never runs — the flag would just stay up until the next id change, which
                         is the fork the first edit of a builtin makes. Three tests went red on
                         exactly that: one edit, two requests, the per-block loop undone. */
                    if (id !== activeTemplateLocalId) pickedRef.current = true;
                    setActiveTemplateLocalId(id);
                    /* CHOOSING CLOSES THE CHOOSER. Fourteen report rows are 2.520px, so with the
                       list open the second heading — the blocks — is two and a half screens below
                       the first and cannot be clicked without going to look for it. Folding here
                       is what makes the two headings adjacent in the state a reader is in almost
                       all of the time: a report on the paper, and blocks to add to it. */
                    setRailSection("blocks");
                    const selected = templates.find((item) => item.id === id);
                    setSelectedWidgetId(selected?.config.widgets[0]?.id ?? null);
                    /* AND SHOW IT. A report of three pages or more carries a cover, and the cover
                       is the top of the canvas — so choosing a report put the reader in front of
                       1123px of blank paper with the first block 1300px below the fold. Measured
                       on arrival: six blocks on the sheet, none of them in the window. */
                    const lead = selected?.config.widgets[0]?.id;
                    setReveal(lead ? { id: lead, place: "page" } : null);
                    setError(null);
                    setGenerationWarnings([]);
                    setGeneratedConfig(null);
                    setGeneratedWidgets([]);
                    setFxEstimateCurrencies([]);
                    setFxStaleCurrencies([]);
                    setGeneratedAt(null);
                    setShareNotice(null);
                    previewMutation.reset();
                  }}
                />
                <WidgetPalette
                  open={railSearching || railSection === "blocks"}
                  onToggle={() => setRailSection("blocks")}
                  onAdd={addWidget}
                  onPreview={(type) => setPreviewAdd(type)}
                  flat
                  query={libraryQuery}
                />
              </>
            </div>
          </div>
        </aside>

        {/* THE WATCH BAR (§19), and it sits ABOVE THE PAPER rather than in the chrome — her words.
            With one person it does not exist at all: `isWatching` is false whenever this window
            holds the lease, which is every ordinary session on a single-user install. */}
        {/* THE SHEET LANE. 308px stays free on the right at every width down to 1180 — reserved
            whether or not a block is selected, which is the whole reason the inspector may float:
            the paper never moves when you click something. Below 1180 there is no right margin to
            float in, so the reservation is dropped and the inspector becomes a strip at the foot
            of the window (§28.1). */}
        {/* HER TREE (§25, T5) OPENS ON `main`: "de boom: `main` de bouwer, `complementary` de
            bibliotheek". Both rails were already `aside` and so already complementary; the work
            column between them was a bare div, which left the page with two side regions and no
            middle for a screen reader to skip to.

            A REGION AND NOT A SECOND `main`, and that correction came from measuring the running
            page rather than from reading this file: `auth-gate.tsx` already wraps every screen in
            one, so a `main` here made two — which is invalid, and leaves a reader's "skip to main"
            landing somewhere neither of them meant. Her tree assumes the builder owns the page; in
            this app the shell does. The middle is still named and still skippable. */}
        <section
          aria-label={t("reports.builderUi.builderTab")}
          /* NOTHING IS RESERVED ANY MORE. This kept 308px free on the right so a floating panel
             had somewhere to land without covering the paper; the panel is in the lane now, so the
             sheet gets the whole of what is left. */
          className="min-w-0 flex-1 space-y-4"
        >
          {/* HER §25 TREE puts `status` on the undo pill; this is the other half of the same
              promise — what a move says, said politely so it does not interrupt. `sr-only`
              because the sentence is FOR the reader who cannot see the block land; a sighted one
              is already looking at it.

              LAST, NOT FIRST, AND THAT IS A LAYOUT FIX. `sr-only` takes no height, but `space-y-4`
              puts a margin on every sibling after the first — so an invisible paragraph in slot one
              pushed the sheet 16px below the lane beside it, and the two columns of one screen
              started on two different lines. A live region is announced when it changes, wherever
              it sits. */}
          {lease.isWatching ? (
            <div
              data-watch-bar
              role="status"
              className="flex items-center justify-between gap-3 rounded-card border border-border bg-bg-tint px-3 py-2"
            >
              <span className="text-[11.5px] text-text-secondary">
                {t("reports.builderUi.lease.elsewhere")} · {t("reports.builderUi.lease.watching")}
              </span>
              <button type="button" onClick={lease.takeOver} className="btn-ghost text-[12.5px]">
                {t("reports.builderUi.lease.takeOver")}
              </button>
            </div>
          ) : null}

          {/* WHAT THE PLANNER COULD NOT ANSWER, above the paper it is about. The rate
              caveat is NOT here any more: her §1 puts it on the last sheet, as a footnote, and
              a sentence that is on the paper cannot also be beside it. The warnings stay,
              because they are about the RUN and not about the report. */}
          <ReportCaveats
            warnings={unattributedWarnings(generationWarnings)}
            fxEstimateCurrencies={[]}
          />
          <LayoutGridCanvas
            onRenameTemplate={(field, value) => updateTemplateMeta(field, value)}
            config={activeTemplate.config}
            /* The canvas draws what the planner returned, not a picture of it (#688). Safe to hand
               over even when the config has moved since: `GeneratedWidgetVisualization` asks
               `widgetAnswerState` first and refuses a dataset that answers a different question,
               which is the machinery #671 built for the document below. */
            resolvedWidgets={generatedWidgets}
            period={fromDate && toDate ? { fromDate, toDate } : null}
            ledgerStart={dateRange?.earliest}
            selectedWidgetId={selectedWidgetId}
            /* THE SAME FUNCTION THE CLICK WILL RUN, so the line cannot promise one place and the
               click deliver another. `after` is the block the new one would follow — the last one
               when nothing is selected, and `null` only on a report with no blocks at all. */
            paper={paper}
            onActivePageChange={setActivePage}
            cover={coverChoice ?? undefined}
            onToggleCover={() => choosePaper({ cover: !(coverChoice ?? composedPageCount >= 3) })}
            appendix={appendixChoice ?? undefined}
            onToggleAppendix={() => setAppendixChoice((current) => !(current ?? true))}
            insertPreview={
              /* A HOVERED TEMPLATE ROW OUTRANKS A HOVERED BLOCK TYPE, because it is the larger
                 promise: "Hier komen 3 pagina's" after the last sheet (§25). */
              hoveredTemplatePages !== null
                ? { after: null, pages: hoveredTemplatePages }
                : previewAdd
                  ? {
                      after:
                        activeTemplate.config.widgets[
                          insertionIndexOf(
                            activeTemplate.config.widgets.map((widget) => widget.id),
                            selectedWidgetId,
                          ) - 1
                        ]?.id ?? null,
                    }
                  : null
            }
            selectedWidgetIds={selectedWidgetIds}
            onSelect={(id, additive) => {
              if (additive) toggleSelected(id);
              else setSelectedWidgetId(id);
            }}
            onReorder={reorderWidgets}
            onDelete={deleteWidget}
            onInsertPageAfter={(at) => withPages((pages) => insertPageAfter(pages, at))}
            onDuplicatePage={duplicatePage}
            onDeletePage={deletePage}
            onMovePage={(from, to) => withPages((pages) => movePage(pages, from, to))}
            onDropOnPage={dropWidgetOnPage}
            updating={updatingFigures}
            onNoteChange={(widgetId, text) => {
              const widget = activeTemplate.config.widgets.find((item) => item.id === widgetId);
              if (!widget) return;
              updateWidget({ ...widget, style: { ...widget.style, text } });
            }}
            onDrilldown={(widget, row) => setDrilldownRequest({ widget, row })}
            warningsByWidgetId={warningsByWidget(generationWarnings)}
            /* THE TWO TRACES A FILTERED REPORT LEAVES ON PAPER (§23): the whole line once, in the
               report head on page 1, and the word `gefilterd` in the footer of EVERY page. Her
               reason for the split is the reader's: "de volle regel één keer, het signaal overal". */
            filtered={reportFilterCount(reportFilter) > 0}
            filterLine={filterLine}
            /* THE FOOTNOTE TRAVELS WITH THE PAPER (her §1). It used to stand above the canvas,
               where the export could not reach it, and the exported file grew its own copy in the
               running footer of every page. One sentence, one place, and the place is the sheet. */
            fxEstimateCurrencies={fxEstimateCurrencies}
            fxStaleCurrencies={fxStaleCurrencies}
            /* THE SHEET NAMES ITSELF (§4). The report head, the running head and the footer print
               the report's own name and window, so the canvas needs both — until now they lived
               only in the document 2.400px below it. */
            /* HER THREE CARDS (§29) — the same three the empty archive shows (§16), "zodat
               beide schermen hetzelfde beginpunt aanwijzen". The size comes from the same sum the
               library row uses, so a card cannot promise something the row beside it does not. */
            starters={REPORT_TEMPLATE_PRESETS.slice(0, 3).map((preset) => {
              const size = sizeOf(preset.config);
              return {
                id: preset.id,
                name: localizePresetText(t, preset.name),
                why: localizePresetText(t, preset.description),
                /* THE SAME TWO PLURAL-AWARE KEYS AS THE LIBRARY ROW — one sentence with two
                   counts can only get one of them right (see `template-library.tsx`), and this
                   card promises the same size the row beside it does. */
                size:
                  t("reports.builderUi.templateBlocks", { count: size.blocks }) +
                  ` · ${t("reports.builderUi.templatePages", { count: size.pages })}`,
              };
            })}
            onStartFrom={(presetId) => {
              const item = libraryItems.find((entry) => entry.id === presetId);
              if (!item) return;
              pickedRef.current = true;
              setActiveTemplateLocalId(presetId);
              const chosen = templates.find((entry) => entry.id === presetId);
              setSelectedWidgetId(chosen?.config.widgets[0]?.id ?? null);
            }}
            onStartBlank={startBlankTemplate}
            /* HER §29, R3.11: the one block above the cards while no account is linked. A
               hand-kept account is not a linked one — the blocks on this sheet read bank
               accounts (#642) — and an unanswered query says nothing yet. */
            noLinkedAccount={
              accounts !== undefined && !accounts.some((account) => !account.is_manual)
                ? bankLink
                : null
            }
            templateName={localizePresetText(t, activeTemplate.name)}
            templateDescription={localizePresetText(t, activeTemplate.description)}
            generatedAt={generatedAt}
            /* WHERE THE FIGURES CAME FROM, on the sheet rather than in the chrome. Her section 4
               puts `Bron: lokaal` inside the report head's own line on page 1, and her section 2
               keeps it out of band 2 — it used to be a bordered chip under the title and appear
               nowhere on the paper at all, which is the wrong way round: the claim is read by
               whoever holds the printed report, not by whoever is editing it. */
            source={t(`reports.builderUi.source.${activeTemplate.source}` as never)}
          />
          <p role="status" aria-live="polite" data-move-announcer className="sr-only">
            {spokenMove}
          </p>
        </section>
      </div>

      {/* HER SECTION 13 DIALOG. It is the one place `paperSize` and the cover can be set, which is
          why "de PDF-dialoog bestaat niet" was the most expensive line in the first comparison
          report: two settings had nowhere to be chosen because the drawing that offers them was
          never opened past its resting state. */}
      {/* HER §10'S TWO SAVES, both through one dialog, because the reader's question is the same
          for both: what do I call it. What differs is where it lands, and the dialog says so
          above the field rather than leaving it to be discovered afterwards. */}
      {/* HER §24: the schedule is a dialog on THIS report — "Eén schema per rapport" — and it
          opens from the same menu as `Verstuur als PDF`, because both bring the report to someone
          else. A sheet that is not a saved report yet is told so, with the way forward. */}
      <ReportScheduleDialog
        open={scheduleOpen}
        onClose={() => setScheduleOpen(false)}
        templateId={activePersistedTemplateId}
        templateName={localizePresetText(t, activeTemplate.name)}
        onSaveFirst={() => {
          setScheduleOpen(false);
          setSaveAsKind("report");
        }}
      />
      <ReportSaveAsDialog
        open={saveAsKind !== null}
        kind={saveAsKind ?? "report"}
        /* A COPY IS NOT THE ORIGINAL, and the suggested name says which one you are looking at.
           Saving silently under the same name is what made two indistinguishable rows. */
        defaultName={
          saveAsKind === "template"
            ? activeTemplate.name
            : t("reports.builderUi.saveAs.copyOf", { name: activeTemplate.name })
        }
        defaultDescription={activeTemplate.description}
        taken={templates.map((item) => item.name)}
        isSubmitting={createTemplateMutation.isPending}
        onClose={() => setSaveAsKind(null)}
        onSubmit={(name, description) => {
          const kind = saveAsKind;
          setSaveAsKind(null);
          if (kind === "template") void saveAsOwnTemplate({ name, description });
          else void saveTemplateAsNew({ name, description });
        }}
      />

      {versionsOpen ? (
        /* HER §16 LIST, on a store that has held the versions all along — the endpoint, the model
           and the query hook all existed and there was no screen, so a report kept a complete
           history nobody could open. */
        <ReportVersionsDialog
          versions={versionsQuery.data ?? []}
          isLoading={versionsQuery.isLoading}
          busyVersion={restoreVersion.isPending ? pendingVersion : null}
          onRestore={(versionNo) => {
            if (!activeTemplate) return;
            setPendingVersion(versionNo);
            restoreVersion.mutate(
              { templateId: activeTemplate.id, versionNo },
              {
                onSettled: () => setPendingVersion(null),
                onSuccess: () => {
                  showToast({ message: t("reports.builderUi.versions.restored") });
                  setVersionsOpen(false);
                },
              },
            );
          }}
          templateName={activeTemplate ? localizePresetText(t, activeTemplate.name) : null}
          /* THE TOP ROW IS THE REPORT ON THE CANVAS — the dialog opens for the ACTIVE saved row
             only — so viewing it is dismissing the dialog over it. A per-version preview needs a
             read-only canvas the server does not serve yet (a question for her, template-library.tsx). */
          onView={() => setVersionsOpen(false)}
          onClose={() => setVersionsOpen(false)}
        />
      ) : null}

      {exportOpen ? (
        <ReportExportDialog
          pageCount={pageCount}
          isSaving={isExportingPdf}
          defaults={{
            fileName: exportBaseName(),
            paper,
            /* HER DEFAULT IS THE PAGE COUNT (`besluiten/ANTWOORD-voorblad.md`): "het voorblad komt er automatisch
             bij vanaf drie pagina's, en is daaronder aan of uit te zetten." — and if the reader has
             already answered on the canvas, the dialog opens on THEIR answer rather than asking
             the same question twice and letting the two disagree. */
            cover: showCover,
            scope: "all",
          }}
          error={exportError}
          onCancel={() => {
            setExportOpen(false);
            setExportError(null);
          }}
          /* HER FOUR CHOICES LAND ON THE PAPER FIRST, AND THE FILE IS TAKEN FROM THE PAPER.
             Paper and cover used to be applied to the OUTGOING PAYLOAD while the canvas still
             showed the old ones — harmless while the export scraped a document of its own, and a
             straight contradiction of §13 now that it scrapes the sheets: choose Letter and the
             file would have carried A4 sheets on Letter pages. `pendingExport` hands the run to an
             effect, which React does not reach until the canvas has re-rendered on the answers. */
          onSave={(options) => {
            choosePaper({ paper: options.paper, cover: options.cover });
            setPendingExport(options);
          }}
        />
      ) : null}

      {excelOpen ? (
        <ReportExcelDialog
          isSaving={isExportingXlsx}
          defaults={{ fileName: exportBaseName(), scope: "all" }}
          error={excelError}
          onCancel={() => {
            setExcelOpen(false);
            setExcelError(null);
          }}
          onSave={(options) => void downloadAsXlsx(options)}
        />
      ) : null}
    </div>
  );
}

/** Test-only surface. `defaultDatasourceFor` is module-private on purpose — this exposes it
 *  so the exhaustiveness invariant can be asserted without making the function part of the
 *  component's public API.
 *  @internal Test seam (#1560): the exhaustiveness tests reach the function through it. */
export const __testing = { defaultDatasourceFor };
