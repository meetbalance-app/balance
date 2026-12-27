"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { PeriodPickerFlyout } from "@/components/dashboard/period-picker-flyout";

import { ReportBuilderBar } from "./report-builder-bar";
import type { PeriodMode } from "@/components/dashboard/period-picker-flyout";
import { FloatingInspector } from "./floating-inspector";
import { localizePresetText } from "./template-presets";
import { useWindowBand } from "./use-window-band";
import {
  useReportDrilldown,
  useSalaryPeriods,
  useSystemConfig,
  useTransactionsDateRange,
} from "@/hooks/use-api";
/* IMPORTED DEEP, NOT THROUGH THE BARREL, and deliberately. Six sibling tests render this pane
   through `ReportBuilderStudio` and blanket-mock `@/hooks/use-api`, replacing every export with a
   stub that returns a query-shaped OBJECT — `useCategoryName()` would then hand back an object
   where a function is expected and `catName(...)` would throw on the first drilldown row. The deep
   path is an established idiom here (transaction-detail-drawer, category-picker). */
import { useCategoryName } from "@/hooks/queries/categories";
import { formatDate, formatEur, lastWholeMonths } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { ledgerBounds } from "@/lib/ledger-bounds";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type {
  ReportDrilldownRow,
  ReportRenderResponse,
  ReportResolvedWidget,
  ReportTemplateConfig,
  ReportTemplateWidget,
} from "@/lib/types";
import { cn, formatMonthLabel, formatRangeDates, toIsoDate } from "@/lib/utils";
import { tr } from "./report-print-document";
import type { DatasetRow } from "./report-print-document";
import { ReportShareDialog } from "./report-share-dialog";
import { vlak } from "@/lib/motion";
import { installationToday } from "@/lib/dates";

function toMonthValue(value: Date): string {
  const yyyy = value.getFullYear();
  const mm = String(value.getMonth() + 1).padStart(2, "0");
  return `${yyyy}-${mm}`;
}

function shiftMonthValue(month: string, delta: number): string {
  const [yearRaw, monthRaw] = month.split("-");
  const year = Number.parseInt(yearRaw ?? "", 10);
  const monthIndex = Number.parseInt(monthRaw ?? "", 10) - 1;

  if (!Number.isFinite(year) || !Number.isFinite(monthIndex)) {
    return month;
  }

  const shifted = new Date(year, monthIndex + delta, 1);
  return toMonthValue(shifted);
}

function monthValueToRange(month: string, today: Date): { fromDate: string; toDate: string } {
  const [yearRaw, monthRaw] = month.split("-");
  const year = Number.parseInt(yearRaw ?? "", 10);
  const monthIndex = Number.parseInt(monthRaw ?? "", 10) - 1;

  if (!Number.isFinite(year) || !Number.isFinite(monthIndex)) {
    return {
      fromDate: toIsoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
      toDate: toIsoDate(today),
    };
  }

  const from = new Date(year, monthIndex, 1);
  const endOfMonth = new Date(year, monthIndex + 1, 0);
  const isCurrentMonth = year === today.getFullYear() && monthIndex === today.getMonth();

  return {
    fromDate: toIsoDate(from),
    toDate: toIsoDate(isCurrentMonth ? today : endOfMonth),
  };
}

/* FIVE PROPS LEFT WITH THE SECOND DRAWING. The name, the description, the scenario name, the
   generated-at stamp and the FX currencies were all here to feed the off-screen
   `ReportPrintDocument` and nothing else; the canvas has carried every one of them since it
   became the paper. Kept as a note rather than as five unread arguments. */
export function RenderPreviewPane({
  fromDate,
  toDate,
  onGenerate,
  period = null,
  onUpdate,
  isUpdating,
  onDownloadPdf,
  onDownloadXlsx,
  onSharePdf,
  shareSubject,
  onSaveAsNewReport,
  onSaveAsTemplate,
  onArchive,
  onRecurring,
  onDeleteReport,
  isSystemReport,
  saveState,
  filterControl,
  compare,
  isDownloadingPdf,
  isDownloadingXlsx,
  isSharingPdf,
  shareNotice,
  error,
  refreshFailed = false,
  onRetryRefresh,
  generatedConfig,
  generatedWidgets,
  drilldownRequest,
}: {
  fromDate: string;
  toDate: string;
  onGenerate: (range: { fromDate: string; toDate: string }) => void;
  /** A window handed back by a step of the undo stack; the pane adopts it as its own choice. */
  period?: { fromDate: string; toDate: string; seq: number } | null;
  /** `Bijwerken`: fetch the figures again for the window already on screen, and say so. */
  onUpdate: () => void;
  /** True while that fetch is in flight, so the button cannot be pressed a second time. */
  isUpdating: boolean;
  onDownloadPdf: () => void;
  onDownloadXlsx: () => void;
  onSharePdf: (recipientEmail: string, message: string, subject: string) => Promise<void>;
  /** Prefill for the subject line, her `titel · periode` (§14). */
  shareSubject?: string;
  /* THE FIVE REPORT-LEVEL ACTIONS behind her `···` (§10). They belong to the report, so the studio
     owns them; the bar only decides where they sit and in what order. */
  onSaveAsNewReport: () => void;
  /** Her §10's first item. The bar has always had the slot; nothing ever filled it (A5). */
  onSaveAsTemplate: () => void;
  onArchive: () => void;
  onRecurring: () => void;
  /** Null for one of Balance's own reports: §10 replaces the row with a sentence, not a disabled item. */
  onDeleteReport: (() => void) | null;
  /** One of Balance's own — the reason the menu gives for having no delete row. */
  isSystemReport: boolean;
  /** §19's save line. Null until step 9 — the bar keeps the slot either way. */
  saveState?: React.ReactNode;
  /** The report's name and description — her band 2 carries them on the SAME row as the bar. */
  /** The filter button and its panel (§23). Passed through untouched: this pane decides
   *  nothing about the filter, only that the bar gets it. */
  filterControl?: React.ReactNode;
  /** Her §9 switch, on the report; the picker only draws it. */
  compare?: { on: boolean; onToggle: () => void };
  isDownloadingPdf: boolean;
  isDownloadingXlsx: boolean;
  isSharingPdf: boolean;
  shareNotice: string | null;
  error: string | null;
  /** Her §19: a refresh that did not land leaves the figures and says so under the bar. */
  refreshFailed?: boolean;
  onRetryRefresh?: () => void;
  generatedConfig: ReportTemplateConfig | null;
  generatedWidgets: ReportResolvedWidget[];
  /* STILL HERE THOUGH THE LINE MOVED. The export source carries it into the PDF's own
     footer through the attribute the headless finisher scrapes; what left this file is
     the line a reader sees, which now stands in the canvas column. */
  /* THE CANVAS ASKS, THIS PANE ANSWERS. The drilldown machinery stays beside the document it
     was written for; what changed is who can start it. The canvas is the visible report now
     (#694), so a figure is clicked there and the studio turns that click into a request.
     A request object rather than a callback handed upward, so nothing has to hold a function
     across a render — and the ref below makes running it exactly-once per request. */
  drilldownRequest?: { widget: ReportTemplateWidget; row: DatasetRow } | null;
}) {
  const t = useT();
  /* The drilldown table and the line above it printed the DATABASE category name, English
     on every install; `categoryNames.<id>` has held the translation all along. */
  const catName = useCategoryName();
  const today = useMemo(() => installationToday(), []);
  const currentMonth = toMonthValue(today);
  const currentMonthRange = monthValueToRange(currentMonth, today);

  const [periodMode, setPeriodMode] = useState<PeriodMode>("month");
  const [selectedMonth, setSelectedMonth] = useState(currentMonth);
  const [customFrom, setCustomFrom] = useState(currentMonthRange.fromDate);
  const [customTo, setCustomTo] = useState(currentMonthRange.toDate);
  const [selectedSalaryKey, setSelectedSalaryKey] = useState<string | null>(null);
  const [isShareDialogOpen, setIsShareDialogOpen] = useState(false);

  const { data: systemConfig } = useSystemConfig();
  const salaryEnabled = systemConfig?.salary_cycle_enabled ?? false;
  const { data: salaryPeriods } = useSalaryPeriods(salaryEnabled);
  const { data: dateRange } = useTransactionsDateRange();

  /* A STEP BACK OVER THE PERIOD (her NALOOP ruling: undo covers the period too). The studio's
     stack holds the window; this pane holds the controls that choose it, so a restored window is
     adopted here as if the reader had chosen it — a whole month as that month, anything else as a
     range — and the resolve effect below asks for the figures the way it does for any change.
     ADOPTED DURING RENDER, NOT IN AN EFFECT: the sequence number is the event, and React's own
     shape for "a prop changed, adjust the state" is to compare it with the last one adopted and
     set the state right here, so the pane never paints one frame with the old controls. */
  const [adoptedSeq, setAdoptedSeq] = useState<number | null>(null);
  if (period && period.seq !== adoptedSeq) {
    setAdoptedSeq(period.seq);
    const month = period.fromDate.slice(0, 7);
    const asMonth = monthValueToRange(month, today);
    if (asMonth.fromDate === period.fromDate && asMonth.toDate === period.toDate) {
      setPeriodMode("month");
      setSelectedMonth(month);
    } else {
      setPeriodMode("range");
      setCustomFrom(period.fromDate);
      setCustomTo(period.toDate);
    }
  }

  useEffect(() => {
    if (!salaryEnabled || !salaryPeriods?.length) return;
    if (!selectedSalaryKey || !salaryPeriods.some((period) => period.key === selectedSalaryKey)) {
      // salaryPeriods?.length guarded above (early return), so index 0 exists
      setSelectedSalaryKey(salaryPeriods[0]!.key);
    }
  }, [salaryEnabled, salaryPeriods, selectedSalaryKey]);

  useEffect(() => {
    if (!salaryEnabled && periodMode === "salary") {
      setPeriodMode("month");
    }
  }, [periodMode, salaryEnabled]);

  const salaryIndex = useMemo(() => {
    if (!salaryPeriods?.length || !selectedSalaryKey) return -1;
    return salaryPeriods.findIndex((period) => period.key === selectedSalaryKey);
  }, [salaryPeriods, selectedSalaryKey]);

  const activePeriod = useMemo<{
    fromDate: string;
    toDate: string;
    label: string;
  }>(() => {
    if (periodMode === "salary" && salaryPeriods?.length) {
      const period =
        // salaryPeriods?.length is truthy in this branch, so index 0 exists
        salaryPeriods.find((item) => item.key === selectedSalaryKey) ?? salaryPeriods[0]!;
      return {
        fromDate: period.from_date,
        toDate: period.to_date,
        label: t("period.salaryMonthLabel", { month: formatMonthLabel(period.key) }),
      };
    }

    if (periodMode === "month") {
      const range = monthValueToRange(selectedMonth, today);
      return {
        fromDate: range.fromDate,
        toDate: range.toDate,
        label: formatMonthLabel(selectedMonth),
      };
    }

    const fallback = monthValueToRange(currentMonth, today);
    const rawFrom = customFrom || fallback.fromDate;
    const rawTo = customTo || fallback.toDate;
    const [safeFrom, safeTo] = rawFrom <= rawTo ? [rawFrom, rawTo] : [rawTo, rawFrom];
    const ranged = formatRangeDates(safeFrom, safeTo);

    return {
      fromDate: safeFrom,
      toDate: safeTo,
      label: t("period.rangeLabel", { from: ranged.from, to: ranged.to }),
    };
  }, [
    currentMonth,
    customFrom,
    customTo,
    periodMode,
    salaryPeriods,
    selectedMonth,
    selectedSalaryKey,
    t,
    today,
  ]);

  /* An empty ledger begins today (#765 §4) — the reading the dashboard's picker shares. */
  const { earliestMonth, earliestDate, canGoPrevMonth } = ledgerBounds(
    dateRange,
    selectedMonth,
    toIsoDate(today),
  );
  const canGoNextMonth = selectedMonth < currentMonth;

  function applyCurrentMonth() {
    setPeriodMode("month");
    setSelectedMonth(currentMonth);
  }

  function applyPreviousMonth() {
    setPeriodMode("month");
    const previous = shiftMonthValue(currentMonth, -1);
    setSelectedMonth(earliestMonth && previous < earliestMonth ? earliestMonth : previous);
  }

  function applyLastMonths(months: number) {
    setPeriodMode("range");
    setCustomFrom(lastWholeMonths(months, today));
    setCustomTo(toIsoDate(today));
  }

  function applyThisWeek() {
    const day = today.getDay();
    const diff = day === 0 ? -6 : 1 - day;
    const monday = new Date(today);
    monday.setDate(today.getDate() + diff);
    setPeriodMode("range");
    setCustomFrom(toIsoDate(monday));
    setCustomTo(toIsoDate(today));
  }

  const drilldownMutation = useReportDrilldown();
  /* WHICH BLOCK THE PANEL IS ABOUT — the anchor it floats beside. Null is the closed state, and it
     is the ONE flag that opens the panel: rows, waiting and failed are all things that happen to a
     panel that is already open, and gating on them separately is how a failed drilldown came to be
     announced in a place a reader was not looking. */
  const [drilldownAnchorId, setDrilldownAnchorId] = useState<string | null>(null);
  /* Where the reader dragged it, held here rather than in the panel: the panel unmounts every time
     it closes, and a position that lasts one drilldown is not a position. */
  const [drilldownAt, setDrilldownAt] = useState<{ x: number; y: number } | null>(null);
  const { band } = useWindowBand();
  const stackedPanels = band === "stacked";
  const [drilldownRows, setDrilldownRows] = useState<ReportDrilldownRow[]>([]);
  const [drilldownTotalRows, setDrilldownTotalRows] = useState<number>(0);
  const [drilldownWidgetTitle, setDrilldownWidgetTitle] = useState<string | null>(null);
  const [drilldownError, setDrilldownError] = useState<string | null>(null);

  /* A CALLBACK, not a plain function: the effect above depends on it, and a fresh identity
     every render would make that dependency meaningless. The deps are exactly what the
     request needs — the window and the mutation. */
  const handleDrilldown = useCallback(
    async (widget: ReportTemplateWidget, selectedRow: DatasetRow) => {
      if (Object.keys(selectedRow).length === 0) return;

      /* A NOTE HAS NOTHING BEHIND IT (§22). It reads no transactions, so there is nothing to open
         — and asking the backend anyway would be a request with no datasource key. */
      const source = widget.datasource;
      if (!source) return;

      setDrilldownError(null);
      setDrilldownAnchorId(widget.id);
      setDrilldownAt(null);
      /* THROUGH THE SAME FUNCTION THE SHEET USES. A preset's stored title is its English source
         string, so this panel said "Per category" beside a block the sheet had just drawn as "Per
         categorie" — one block, two names, in the one sentence that says which block you opened.
         Same defect the shelf and the read-only toast were both fixed for. */
      setDrilldownWidgetTitle(localizePresetText(t, String(widget.style?.title ?? widget.id)));

      try {
        const result = await drilldownMutation.mutateAsync({
          datasource_key: source.key,
          widget_id: widget.id,
          dimensions: source.dimensions,
          from_date: fromDate,
          to_date: toDate,
          runtime_filters: {},
          datasource_filters: source.filters ?? {},
          selected_row: selectedRow,
          /* THE REPORT'S OWN FILTER (#2825, RPT-8), the one the figures were drawn under: without
             it a report "without Business" opened a bar on Business's rows too. */
          report_filter: generatedConfig?.filters ?? {},
          limit: 200,
        });
        setDrilldownRows(result.rows);
        setDrilldownTotalRows(result.total_rows);
      } catch (err) {
        setDrilldownRows([]);
        setDrilldownTotalRows(0);
        /* The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.
         `err.message` here was the backend's own English string in a red box, in all 22 locales —
         the identical defect #646 was filed for, in the second of the two files that can put one
         on screen. The gate that was written for it opened only the first (#654). */
        console.error("report drilldown failed", err);
        setDrilldownError(tr(t, "reports.builderUi.drilldownFailed", "Drilldown failed"));
      }
    },
    [drilldownMutation, fromDate, toDate, t, generatedConfig],
  );

  /**
   * WHICH COLUMNS THIS SELECTION ACTUALLY VARIES IN.
   *
   * A drilldown opened on `Rent / Mortgage` returns rows whose Category column reads
   * `Rent / Mortgage` on every line — the value the reader clicked, repeated once per row. Five
   * columns did not fit the panel and the one that got cut was the AMOUNT: the pair photographed
   * on 2 September shows a header reading `Bedr` over `−€ 1.414`. An amount may never be clipped,
   * and a column that says one thing says it once, in a line, which is the same rule the rest of
   * this screen is built on.
   *
   * So a column stands only if the rows disagree about it. Everything constant moves to the line
   * under the title, where it belongs: it describes the SELECTION, not the rows.
   */
  const drilldownColumns = useMemo(() => {
    const varies = (read: (row: ReportDrilldownRow) => string | null | undefined) =>
      new Set(drilldownRows.map((row) => read(row) ?? "")).size > 1;
    return {
      account: varies((row) => row.account_name),
      /* category-name-ok: this counts DISTINCT values to decide whether the Category column
         stands or collapses. It compares identity, never presentation — resolving here would
         merge two categories whose database names differ but whose translations agree. */
      category: varies((row) => row.category_name),
    };
  }, [drilldownRows]);

  /** What every row in this selection shares — the sentence the dropped columns became. */
  const drilldownShared = useMemo(() => {
    const first = drilldownRows[0];
    if (!first) return [];
    const shared: string[] = [];
    if (!drilldownColumns.account && first.account_name) shared.push(first.account_name);
    if (!drilldownColumns.category && first.category_name)
      shared.push(catName(first.category_id ?? "", first.category_name));
    return shared;
  }, [drilldownRows, drilldownColumns, catName]);

  const handledRequest = useRef<{ widget: ReportTemplateWidget; row: DatasetRow } | null>(null);
  useEffect(() => {
    if (!drilldownRequest || drilldownRequest === handledRequest.current) return;
    handledRequest.current = drilldownRequest;
    void handleDrilldown(drilldownRequest.widget, drilldownRequest.row);
  }, [drilldownRequest, handleDrilldown]);

  /* THE WINDOW IS A CONTROL, NOT A FORM TO SUBMIT. Choosing a period used to change only the
     label; the figures beneath it stayed on the old window until the reader found the button.
     Every block's question carries its window, so a new one invalidates all of them at once —
     which is exactly the case that deserves a full re-resolve, and the only one left that does.

     IT DOES NOT FIRE UNTIL SOMETHING HAS BEEN RESOLVED. `generatedConfig` is the signal that the
     reader has asked for this report at all; without that guard this would resolve on mount and
     turn a page nobody has looked at into a request. The first window seen after that is recorded
     rather than asked, because it is the one the existing answer already used. */
  const askedWindowRef = useRef<string | null>(null);
  useEffect(() => {
    if (!generatedConfig) {
      askedWindowRef.current = null;
      return;
    }
    const window = `${activePeriod.fromDate}|${activePeriod.toDate}`;
    if (askedWindowRef.current === null) {
      askedWindowRef.current = window;
      return;
    }
    if (askedWindowRef.current === window) return;
    askedWindowRef.current = window;
    onGenerate({ fromDate: activePeriod.fromDate, toDate: activePeriod.toDate });
  }, [activePeriod.fromDate, activePeriod.toDate, generatedConfig, onGenerate]);

  /* THE BAND SAYS HOW TALL IT IS. Its controls wrap at narrow widths, so the height is not a
     number anyone can write down; the page-chip row and the library rail stick under it by
     reading `--band-2` off the document, and a band that grows a line pushes them down with it. */
  const bandRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const band = bandRef.current;
    if (!band) return;
    const publish = () =>
      document.documentElement.style.setProperty("--band-2", `${band.offsetHeight}px`);
    publish();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(publish);
    observer.observe(band);
    return () => {
      observer.disconnect();
      document.documentElement.style.removeProperty("--band-2");
    };
  }, []);

  return (
    /* NO CARD AND NO HEADING. This was "Report preview" — a titled panel above a second drawing
       of the report. There is no second drawing to introduce (#694), so what is left is a row of
       things you do to the report, and it sits on the page rather than in a box of its own. */
    /* HER BAND 2 STAYS PUT WHILE THE PAPER MOVES.
       A report is four thousand pixels of document and this row is everything you do TO it —
       filter, period, PDF, the menu, Bijwerken — so at any scroll past the first screen the reader
       had none of them. Measured: at a scroll of 1400 on a three-page report the band, the page
       chips and the zoom were all gone, and the way to change the period was to scroll back to the
       top. Band 1 (the brand bar) already stands outside the scroller; this is her second band
       doing the same, which is what "twee banden" describes rather than two bands one of which
       leaves. The ground is the page's own so the sheet passes under it rather than through it. */
    <section
      ref={bandRef}
      /* UNDER THE BRAND BAR, NOT BEHIND IT. `top-0` was right while the scroller was `main` and
         the bar stood outside it; since the ground change of 11 September the document scrolls
         and the bar is sticky at 77px in the same flow, so a band at 0 stuck behind the bar
         (z-20 under z-50) and every control on it — filter, period, PDF, Bijwerken — vanished
         on the first scroll. Measured on :3010, 13 September. The offset is the bar's own
         variable; the band publishes its height the same way for the row and the rail under it.
         AND ABOVE THE FLOATING INSPECTOR (z-30): at z-20 the band's own `···` menu opened UNDER
         the inspector of a selected block — measured by the e2e chain, 13 September: "Download
         Excel" resolved, visible, and the click landed on the inspector's title. A toolbar is
         never covered by a panel that floats over the paper; z-40, still under the brand bar. */
      className="sticky top-[var(--brand-bar)] z-40 space-y-2 bg-bg-base pb-3 pt-1"
    >
      {/* HER BALK — opdracht 8, §2. What stood here was a right-aligned row of three peer ghost
          buttons (Share · Excel · PDF) beside the period, with two more save buttons a row above
          in the header. Five report-level controls, no grouping, and the reader had to read all
          five to find the one they wanted. Her form: two groups with a hairline between them, one
          export in the bar and the rest behind the `···` in a fixed order. */}
      {/* HER BAND 2 IS ONE BAND, AND IT CARRIES NO IDENTITY. The name and description used to be
          a header of their own above this row — two chrome bands where her section 2 allows one
          — and then shared this line for a while; since her A23 (13 September) band 2 holds the
          bar alone, and the report's name and description are on the sheet (§4), where the
          reader edits them in place. */}
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2">
        <ReportBuilderBar
          saveState={saveState}
          filterControl={filterControl}
          periodControl={
            <>
              <PeriodPickerFlyout
                /* HER PERIOD BUTTON, WHICH IS THE FILTER BUTTON'S TWIN (§2, §23): both choose WHICH
                   data, so they are the same control in her band 2 —
                   `font-size:12.5px; padding:7px 12px; border:1px solid var(--c-border);
                   border-radius:9px`, 31px tall, with a 7px gap to the chevron. The picker's own
                   default is the dashboard's: 13px at weight 500 in a 40px pill on
                   `--c-bg-elevated`. Passing the class here rather than changing the picker keeps
                   the four other screens that mount it exactly as they are. */
                triggerClassName="flex items-center gap-[7px] rounded-[9px] border border-ctl-line bg-ctl-bg px-3 py-[7px] text-[12.5px] leading-[15px] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
                /* AND THE LABEL TOO, or the class above is a request the button does not grant:
                   the picker sets its own `text-sm` on the label, which is 13px on a 20px line and
                   made this the one 34px control in a row of 31s. */
                triggerLabelClassName="font-medium"
                triggerIcon={false}
                periodMode={periodMode}
                selectedMonth={selectedMonth}
                customFrom={customFrom}
                customTo={customTo}
                selectedSalaryKey={selectedSalaryKey}
                /* HER F6: "Augustus 2026", a capital in the chip — Intl writes a Dutch month in
                   lower case, which is right in a sentence and wrong on a control (L45-24). */
                activeLabel={
                  activePeriod.label.charAt(0).toLocaleUpperCase(getActiveBcp47()) +
                  activePeriod.label.slice(1)
                }
                canGoPrevMonth={canGoPrevMonth}
                canGoNextMonth={canGoNextMonth}
                earliestMonth={earliestMonth}
                currentMonth={currentMonth}
                earliestDate={earliestDate}
                today={toIsoDate(today)}
                salaryEnabled={salaryEnabled}
                salaryPeriods={salaryPeriods}
                salaryIndex={salaryIndex}
                setPeriodMode={setPeriodMode}
                setSelectedMonth={setSelectedMonth}
                setCustomFrom={setCustomFrom}
                setCustomTo={setCustomTo}
                setSelectedSalaryKey={setSelectedSalaryKey}
                applyCurrentMonth={applyCurrentMonth}
                applyPreviousMonth={applyPreviousMonth}
                applyLastMonths={applyLastMonths}
                applyThisWeek={applyThisWeek}
                formatMonthLabel={formatMonthLabel}
                shiftMonthValue={shiftMonthValue}
                compare={compare}
              />
              {/* THE RAW ISO RANGE IS GONE. It sat beside the period button and said the same thing
                twice — `augustus 2026` next to `2026-08-01 tot 2026-08-31` — in the one date format
                this app never shows a reader anywhere else. Her §9 puts van/tot inside the panel,
                where you set them; the button already carries the window for a custom range. */}
            </>
          }
          onDownloadPdf={onDownloadPdf}
          isDownloadingPdf={isDownloadingPdf}
          onDownloadXlsx={onDownloadXlsx}
          isDownloadingXlsx={isDownloadingXlsx}
          onShare={() => setIsShareDialogOpen(true)}
          onRecurring={onRecurring}
          onArchive={onArchive}
          onSaveAsNewReport={onSaveAsNewReport}
          onSaveAsTemplate={onSaveAsTemplate}
          onDeleteReport={onDeleteReport}
          isSystemReport={isSystemReport}
          /* `Bijwerken` fetches the DATA, not the composition (§19). The composition already
           re-resolves itself on every edit; what nothing could reach until now was fresh figures
           for a window that has not changed — a report left open across a bank sync. */
          onUpdate={onUpdate}
          isUpdating={isUpdating}
          exportsDisabled={!generatedConfig || generatedWidgets.length === 0 || isSharingPdf}
          className="justify-end no-print"
        />
      </div>

      {/* `role="alert"` so the failure is announced, not only drawn. An export is the one act
          here whose result leaves the building; silence is the worst outcome (#646). */}
      {error && (
        <p role="alert" className="text-caption text-danger">
          {error}
        </p>
      )}
      {/* HER §19: "eronder staat `niet bijgewerkt · opnieuw proberen`" — the same two-part shape
          the save state uses for a save that did not land, and the retry is the act itself. The
          figures above it are the old ones, on purpose. */}
      {refreshFailed ? (
        <p role="alert" data-refresh-failed className="text-caption text-danger">
          {t("reports.builderUi.bar.notUpdated")}
          {" \u00b7 "}
          <button
            type="button"
            onClick={onRetryRefresh}
            className="underline underline-offset-2 hover:text-text-primary"
          >
            {t("reports.builderUi.bar.saveStateRetry")}
          </button>
        </p>
      ) : null}
      {shareNotice && <p className="text-caption text-income">{shareNotice}</p>}

      <AnimatePresence mode="wait">
        {generatedConfig && (
          <motion.div
            className="relative"
            key="generated-report-preview"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={vlak}
          >
            {/* THE SECOND DRAWING OF THE WHOLE REPORT IS GONE, AND WITH IT THE LAST OF THE TWO
                DRAWERS.

                It stood here as THE EXPORT SOURCE: a full `ReportPrintDocument` off screen at
                left:-10000px, because the PDF and the share path used to scrape its `outerHTML`.
                Since 2 September they scrape the canvas (`data-paper-stack`, see
                `collectPdfExportPayload`), and nothing has read this subtree since — measured on
                3 September: `data-export-source` had no reader outside three tests.

                WHAT IT WAS COSTING. Every block was rendered TWICE on every edit, recharts and
                all, and the builder's DOM carried twelve `data-widget-id` articles for a report of
                six — which is how it was found: a run that walked the six blocks of a report kept
                landing on an element that was visible, enabled, stable, and outside the viewport
                forever.

                `ReportPrintDocument` itself stays: the headless template route
                (`app/render/report-template/[sessionId]`) is its own path and still draws it. */}
            {/* THE ANSWER STANDS AT THE FIGURE, NOT AT THE TOP OF THE SCREEN.

                All three of these — waiting, failed, and the rows themselves — used to render
                right here, inside `section.sticky.top-0.z-20`, which is the chrome band that is
                deliberately pinned. So opening a drilldown GREW the pinned band and pushed the
                paper down. Measured on :3010 on 2 September: the clicked cell sat at y=704 and the
                panel's top at y=112 — the reader's eye at the figure, its explanation 592 pixels
                above it, off the top of the sheet.

                The owner's ruling names both acceptable homes ("in het paneel" of "in een eigen
                venster") and this is the second: the same floating panel the inspector uses, at the
                height of the block, in the LEFT margin — because clicking a figure also selects
                its block, so the right margin is already taken.

                THE LIST EARNS ITS PLACE. Measured in the same run: clicking `Rent / Mortgage ·
                € 1.414,52` returned one row, `total_rows` 1, in EUR, adding to −1.414,52 — the
                figure, in the transaction that makes it. It reconciles, so it stays; it was
                standing in the wrong place, not saying nothing. */}
            {drilldownAnchorId ? (
              <FloatingInspector
                anchorId={drilldownAnchorId}
                stacked={stackedPanels}
                moved={drilldownAt}
                onMove={setDrilldownAt}
                width={452}
                side="left"
              >
                {drilldownMutation.isPending && (
                  <p className="text-xs text-text-secondary">
                    {tr(
                      t,
                      "reports.builderUi.loadingDrilldown",
                      "Loading drilldown transactions...",
                    )}
                  </p>
                )}

                {drilldownError && <p className="text-xs text-expense">{drilldownError}</p>}

                {drilldownRows.length > 0 && (
                  <div className="report-drilldown-panel">
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <div>
                        <p className="text-sm font-semibold text-text-primary">
                          {tr(t, "reports.builderUi.drilldownTitle", "Drilldown transactions")}
                        </p>
                        <p className="text-[11.5px] text-text-muted">
                          {drilldownWidgetTitle ??
                            tr(t, "reports.builderUi.widgetFallback", "Widget")}{" "}
                          ·{" "}
                          {tr(
                            t,
                            "reports.builderUi.drilldownShowing",
                            "showing {count} of {total}",
                            {
                              count: drilldownRows.length,
                              total: drilldownTotalRows,
                            },
                          )}
                        </p>
                        {drilldownShared.length > 0 ? (
                          <p data-drilldown-shared className="text-[11.5px] text-text-secondary">
                            {drilldownShared.join(" · ")}
                          </p>
                        ) : null}
                      </div>
                      {/* IT CLOSES THE PANEL, so it is called that. Labelled `Wissen` it promised
                          to empty something — and the owner's question was the right one: "een knop
                          'wissen' wist de inhoud — en dan?" There is no filter here to clear and no
                          emptied state to return to: the panel renders only while it holds rows, so
                          clearing them removes the panel itself. A close is what the reader gets;
                          a close is what the button now offers. */}
                      <button
                        type="button"
                        data-drilldown-close
                        className="btn-ghost px-2 py-1 text-xs"
                        onClick={() => {
                          setDrilldownRows([]);
                          setDrilldownTotalRows(0);
                          setDrilldownError(null);
                          setDrilldownAnchorId(null);
                        }}
                      >
                        {t("common.close")}
                      </button>
                    </div>

                    {/* NO SIDEWAYS SCROLL. "Het is papier": a column that has to be dragged into view
                    is a column nobody reads. The table fits because the columns that said one
                    thing were turned into the line above it. */}
                    <div className="max-h-64 overflow-y-auto rounded-input border border-border">
                      <table className="w-full table-fixed text-xs">
                        <thead className="bg-bg-tint text-text-secondary">
                          <tr>
                            <th className="px-2 py-1.5 text-left font-medium">
                              {tr(t, "reports.builderUi.tableDate", "Date")}
                            </th>
                            {drilldownColumns.account ? (
                              <th className="px-2 py-1.5 text-left font-medium">
                                {tr(t, "reports.builderUi.tableAccount", "Account")}
                              </th>
                            ) : null}
                            {drilldownColumns.category ? (
                              <th className="px-2 py-1.5 text-left font-medium">
                                {tr(t, "reports.builderUi.tableCategory", "Category")}
                              </th>
                            ) : null}
                            <th className="px-2 py-1.5 text-left font-medium">
                              {tr(t, "reports.builderUi.tableCounterparty", "Counterparty")}
                            </th>
                            <th data-numeric="true" className="px-2 py-1.5 text-right font-medium">
                              {tr(t, "reports.builderUi.tableAmount", "Amount")}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {drilldownRows.map((row) => (
                            <tr
                              key={row.id}
                              className="border-t border-border-soft text-text-secondary"
                            >
                              <td className="whitespace-nowrap px-2 py-1.5">
                                {formatDate(row.booking_date)}
                              </td>
                              {drilldownColumns.account ? (
                                <td className="whitespace-nowrap px-2 py-1.5">
                                  {row.account_name ?? "-"}
                                </td>
                              ) : null}
                              {drilldownColumns.category ? (
                                <td className="whitespace-nowrap px-2 py-1.5">
                                  {row.category_name
                                    ? catName(row.category_id ?? "", row.category_name)
                                    : "-"}
                                </td>
                              ) : null}
                              {/* THE ONE THAT YIELDS. An amount is never cut and a date is never
                              cut; a counterparty name is the only cell in the row that can lose
                              its tail without losing its meaning. */}
                              <td className="max-w-[150px] truncate px-2 py-1.5">
                                {row.counterparty_name ?? row.description ?? "-"}
                              </td>
                              <td
                                data-numeric="true"
                                className={cn(
                                  "tabular whitespace-nowrap px-2 py-1.5 text-right font-medium",
                                  row.amount < 0 ? "text-expense" : "text-income",
                                )}
                              >
                                {/* THE TRANSACTION'S OWN CURRENCY, through the app's own money.
                                What stood here printed a bare number and then the ISO code after
                                it — "1.234,56 USD" — because the document had a formatter of its
                                own that knew nothing about currency. `formatEur` takes the code
                                and draws the symbol on the side the reader's language puts it, so
                                the trailing code has nothing left to say. */}
                                {formatEur(row.amount, "exact", row.currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </FloatingInspector>
            ) : null}
          </motion.div>
        )}
      </AnimatePresence>

      <ReportShareDialog
        open={isShareDialogOpen}
        onClose={() => setIsShareDialogOpen(false)}
        onSubmit={onSharePdf}
        defaultSubject={shareSubject}
        isSubmitting={isSharingPdf}
        title={tr(t, "reports.builderUi.shareDialogTitle", "Share report")}
        description={tr(
          t,
          "reports.builderUi.shareDialogDescription",
          "Send the current report as PDF attachment.",
        )}
        submitLabel={tr(t, "reports.builderUi.shareDialogSend", "Send")}
      />
    </section>
  );
}

export function mapBackendWarnings(data: ReportRenderResponse | null): string[] {
  return data?.warnings ?? [];
}
