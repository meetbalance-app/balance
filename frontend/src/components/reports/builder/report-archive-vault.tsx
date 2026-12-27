"use client";

import { useMemo, useState } from "react";
import { useDeleteReportArchive, useDownloadArchivePdf, useReportArchives } from "@/hooks/use-api";
import { api } from "@/lib/api";
import { saveBlobAsFile } from "@/lib/download-blob";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import type { ReportArchive as ReportArchiveItem } from "@/lib/types";
import { cn, formatDateTime, formatPaperPeriod, formatRelativeTime } from "@/lib/utils";
import { BulkSelectBar, BulkTick, useBulkSelection } from "./bulk-select";
import { sizeOf } from "./report-paper";
import {
  REPORT_TEMPLATE_PRESETS,
  localizePresetText,
  scopeOfConfig,
  type TemplateScope,
} from "./template-presets";
import {
  type RegisterOrigin,
  type RegisterRow,
  type RegisterSort,
  matchesSearch,
  sortRegister,
} from "./archive-register";

/**
 * HER ARCHIEF (§16) — ONE LIST FOR TWO KINDS.
 *
 * "Je eigen rapporten bovenaan op bijwerkdatum, daaronder de veertien sjablonen van Balance. Geen
 * twee gescheiden pagina's, want de vraag van de lezer is 'waar was dat rapport', niet 'van wie is
 * het'." An own row is a PRINT — "een archiefrij is een afdruk, een feit met een datum" (her B4 of
 * 3 September) — and a Balance row is one of the fourteen presets, which have no date and no
 * period of their own and say so with a dash and "volgt de keuze".
 *
 * THE ORDER IS MADE HERE, not on the server, because the two kinds live in two places: the prints
 * come from the archive endpoint (up to 500 in one answer — a household archives tens) and the
 * presets are this bundle's. Four sortable headings, a dash sinks (§16: "een streepje is geen
 * waarde die tussen waarden hoort te vallen"), the name breaks a tie, and twenty-five rows at a
 * time with `Nog 25 laden` — "een archief is een rij, geen boek".
 *
 * Measured from her drawing (`Balance - archief.dc.html`, true size): the grid is
 * `1fr 116px 116px 116px 136px` on a 12px gap; the heading row is 9px uppercase on `.09em`; a row
 * is 13px/600 for the name beside a 9px scope word, 11.5px muted for the line under it, 12.5px for
 * the three figures, and its two actions are 11.5px on 5px/9px in a 6px-radius border, revealed
 * on hover and on focus; the search is 12.5px on 9px/11px in a pill (R27); the count line 11.5px muted; the button
 * 12.5px on 8px/14px.
 */

interface ReportArchiveVaultProps {
  /** Her `Openen` on a Balance row: the preset opens in the builder. */
  onOpenTemplate: (presetId: string) => void;
  /** Her `Nieuw rapport`, top right. */
  onNewReport: () => void;
}

/** Her page: twenty-five rows per load. */
const PAGE = 25;
/** More than any household prints; the order needs every print and the fourteen presets in one place. */
const ALL_PRINTS = 500;

/* R28: the one micro-label class, where her drawing writes 9px on .09em — the house ladder
   keeps its small caps at 10.5, and a gate holds that. */
const HEAD = "label-micro text-text-muted";
const GRID = "grid grid-cols-[1fr_116px_116px_116px_136px] items-center gap-3";
const ACTION =
  "whitespace-nowrap rounded-[6px] border border-border bg-bg-surface px-[9px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary";
const CHIP = "rounded-full border px-[11px] py-[5px] text-[11.5px] leading-[1.2] transition-colors";

const SCHEDULE_KEY: Record<NonNullable<ReportArchiveItem["schedule"]>, string> = {
  previous_month: "reports.builderUi.register.monthly",
  previous_quarter: "reports.builderUi.register.quarterly",
  previous_year: "reports.builderUi.register.yearly",
};

/** Derive a readable report name from the archived filename, which is
 *  "<kebab-name>-YYYYMMDD-HHMMSS-<hex8>.pdf" — the fallback for a row that predates the stored
 *  title (a slug loses every script but Latin, so this is never the answer, only the last resort). */
function reportNameFromFilename(filename: string): string {
  const base = filename
    .replace(/\.pdf$/i, "")
    .replace(/-\d{8}-\d{6}-[0-9a-f]{8}$/i, "")
    .replace(/[-_]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!base) return "-";
  return base.replace(/\b\w/g, (c) => c.toUpperCase());
}

function archiveLabel(item: ReportArchiveItem): string {
  return item.title?.trim() || item.template_name?.trim() || reportNameFromFilename(item.filename);
}

export function ReportArchiveVault({ onOpenTemplate, onNewReport }: ReportArchiveVaultProps) {
  const t = useT();
  const confirm = useConfirm();
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [origin, setOrigin] = useState<RegisterOrigin>("all");
  const [sort, setSort] = useState<RegisterSort>("updated");
  const [descending, setDescending] = useState(true);
  const [shown, setShown] = useState(PAGE);

  const archivesQuery = useReportArchives(1, ALL_PRINTS);
  const downloadMutation = useDownloadArchivePdf();
  const deleteMutation = useDeleteReportArchive();

  const prints = useMemo(() => archivesQuery.data?.items ?? [], [archivesQuery.data]);
  const ownTotal = archivesQuery.data?.total ?? 0;

  /* THE FOURTEEN, as rows: no date, no period of their own, their size from the same sum the
     library row and the starter card use, their scope from their lead block. */
  const presetRows = useMemo<RegisterRow[]>(
    () =>
      REPORT_TEMPLATE_PRESETS.map((preset) => ({
        kind: "template",
        id: preset.id,
        name: localizePresetText(t, preset.name),
        note: localizePresetText(t, preset.description),
        scope: scopeOfConfig(preset.config),
        periodFrom: null,
        periodTo: null,
        pages: sizeOf(preset.config).pages,
        updatedAt: null,
        schedule: null,
      })),
    [t],
  );

  const printRows = useMemo<RegisterRow[]>(
    () =>
      prints.map((item) => ({
        kind: "print",
        id: item.id,
        name: archiveLabel(item),
        note: item.description ?? "",
        scope: null,
        periodFrom: item.period_from,
        periodTo: item.period_to,
        pages: item.pages,
        updatedAt: item.created_at,
        schedule: item.schedule,
      })),
    [prints],
  );

  const all = useMemo(() => [...printRows, ...presetRows], [printRows, presetRows]);
  const filtered = useMemo(() => {
    const byOrigin = all.filter((row) =>
      origin === "all" ? true : origin === "own" ? row.kind === "print" : row.kind === "template",
    );
    const needle = query.trim();
    const bySearch = needle ? byOrigin.filter((row) => matchesSearch(row, needle)) : byOrigin;
    return sortRegister(bySearch, sort, descending);
  }, [all, origin, query, sort, descending]);
  const visible = filtered.slice(0, shown);
  const hasMore = filtered.length > shown;

  const fresh = !archivesQuery.isLoading && !archivesQuery.isError && ownTotal === 0;

  /* SELECTING SEVERAL PRINTS AND DELETING THEM — the owner's item 7. Prints only: a Balance row
     has no delete (§10), so it has no tick either. */
  const printIds = useMemo(
    () => visible.filter((row) => row.kind === "print").map((row) => row.id),
    [visible],
  );
  const bulk = useBulkSelection(printIds);

  const isBusy = archivesQuery.isLoading || downloadMutation.isPending || deleteMutation.isPending;

  function pickSort(next: RegisterSort) {
    if (next === sort) setDescending((value) => !value);
    else {
      setSort(next);
      /* Newest, largest and latest first; names A to Z — what a first click means on each. */
      setDescending(next !== "report");
    }
  }

  /* HER `OPENEN` ON A PRINT opens the PDF in a new tab. A link, opened on the click itself, so a
     popup blocker sees a gesture; the server serves the file inline and the browser shows it.
     Measured 12 September 2026: a tab opened first and pointed at a blob afterwards stayed blank.
     A browser that refuses the tab gets the file saved instead. */
  async function handleOpen(item: ReportArchiveItem) {
    setError(null);
    setNotice(null);
    const tab = window.open(api.reports.archiveOpenUrl(item.id), "_blank", "noopener");
    if (tab) return;
    try {
      const result = await downloadMutation.mutateAsync(item.id);
      saveBlobAsFile(result.blob, result.file_name || item.filename);
    } catch (err) {
      console.error("report archiveDownloadFailed", err);
      setError(t("reports.builderUi.archiveDownloadFailed"));
    }
  }

  async function handleDelete(item: ReportArchiveItem) {
    // R14: a dialog, not an undo — and it stays one. Deleting an archive row also deletes the
    // stored PDF from the server, and nothing in the API can put a file back.
    const confirmed = await confirm({
      title: t("common.delete"),
      tone: "danger",
      confirmLabel: t("common.delete"),
      message: t("reports.builderUi.archiveDeleteConfirmNamed", {
        name: archiveLabel(item),
        date: formatDateTime(item.created_at),
      }),
    });
    if (!confirmed) return;
    setError(null);
    setNotice(null);
    try {
      await deleteMutation.mutateAsync(item.id);
      setNotice(t("reports.builderUi.archiveDeleted"));
    } catch (err) {
      console.error("report archiveDeleteFailed", err);
      setError(t("reports.builderUi.archiveDeleteFailed"));
    }
  }

  async function handleDeleteSelected() {
    const doomed = prints.filter((item) => bulk.selected.has(item.id));
    if (doomed.length === 0) return;
    const confirmed = await confirm({
      title: t("common.delete"),
      tone: "danger",
      confirmLabel: t("reports.builderUi.archiveDeleteManyLabel", { count: doomed.length }),
      message: t("reports.builderUi.archiveDeleteManyConfirm", { count: doomed.length }),
    });
    if (!confirmed) return;
    setError(null);
    setNotice(null);
    let deleted = 0;
    for (const item of doomed) {
      try {
        await deleteMutation.mutateAsync(item.id);
        deleted += 1;
      } catch (err) {
        console.error("report archiveDeleteFailed", err);
      }
    }
    bulk.stop();
    if (deleted === 0) {
      setError(t("reports.builderUi.archiveDeleteFailed"));
      return;
    }
    if (deleted < doomed.length) setError(t("reports.builderUi.archiveDeleteFailed"));
    setNotice(t("reports.builderUi.archiveDeletedMany", { count: deleted }));
  }

  const printById = useMemo(() => new Map(prints.map((item) => [item.id, item])), [prints]);
  const scopeWord = (scope: TemplateScope | null) =>
    scope ? t(`reports.builderUi.libraryScope.${scope}` as never) : null;

  const heading = (key: RegisterSort, label: string) => {
    const on = sort === key;
    return (
      <button
        type="button"
        data-register-sort={key}
        data-sort-direction={on ? (descending ? "descending" : "ascending") : undefined}
        aria-pressed={on}
        onClick={() => pickSort(key)}
        className={cn(HEAD, "text-left", on && "text-text-primary")}
      >
        {label}
        {on ? (descending ? " ↓" : " ↑") : ""}
      </button>
    );
  };

  return (
    <section className="space-y-0" data-archive-register>
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div>
          <h3 className="font-serif text-[27px] text-text-primary">
            {t("reports.builderUi.archiveTitle")}
          </h3>
          <p className="mt-[5px] text-[12.5px] text-text-muted">
            {t("reports.builderUi.register.lead")}
          </p>
        </div>
        <button type="button" onClick={onNewReport} className="btn-primary flex-none">
          {t("reports.builderUi.register.newReport")}
        </button>
      </div>

      {notice && <p className="mt-3 text-caption text-income">{notice}</p>}
      {error && <p className="mt-3 text-caption text-danger">{error}</p>}
      {archivesQuery.isError && (
        <div className="mt-4 rounded-card border border-danger/25 bg-danger-soft/40 px-4 py-3 text-sm text-danger">
          {t("reports.builderUi.archiveLoadError")}
        </div>
      )}

      {/* HER EMPTY ARCHIVE (§16): one block above the list — the sentence, the promise that
          counts, and the same three cards as the builder's empty sheet — and the fourteen still
          below it, under a heading that says what they are. */}
      {fresh ? (
        <>
          <div
            data-register-fresh
            className="mt-[30px] rounded-card border border-border bg-bg-surface px-6 py-[26px]"
          >
            <p className="font-serif text-[19px] text-text-primary">
              {t("reports.builderUi.register.freshTitle")}
            </p>
            <p className="mt-2 max-w-[440px] text-[13px] leading-[1.6] text-text-secondary">
              {t("reports.builderUi.register.freshBody")}
            </p>
            <div className="mt-[22px] grid max-w-[620px] grid-cols-3 gap-3">
              {REPORT_TEMPLATE_PRESETS.slice(0, 3).map((preset) => {
                const size = sizeOf(preset.config);
                return (
                  <button
                    key={preset.id}
                    type="button"
                    data-register-starter={preset.id}
                    onClick={() => onOpenTemplate(preset.id)}
                    className="flex flex-col gap-[5px] rounded-[9px] border border-border bg-bg-tint p-[13px] text-left transition-colors hover:border-border-strong hover:bg-bg-elevated"
                  >
                    <span className="text-[13px] font-medium text-text-primary">
                      {localizePresetText(t, preset.name)}
                    </span>
                    <span className="label-micro text-text-muted">
                      {scopeWord(scopeOfConfig(preset.config))}
                    </span>
                    <span className="mt-[2px] text-[11.5px] text-text-muted">
                      {t("reports.builderUi.templatePages", { count: size.pages })}
                      {" · "}
                      {t("reports.builderUi.templateBlocks", { count: size.blocks })}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
          {/* THE COUNT IS READ, NOT WRITTEN. This said "Alle veertien" for a shelf that holds her
              twelve since B3 (13 September) — a number in a sentence outlives the list it counts.
              The caption carries the count the way the library's own does: `· n`. */}
          <p className={cn(HEAD, "mt-[26px]")}>
            {`${t("reports.builderUi.register.allTemplates")} \u00b7 ${REPORT_TEMPLATE_PRESETS.length}`}
          </p>
        </>
      ) : null}

      {/* SEARCH BESIDE THE CHIPS, and the search works within the chip (§16). */}
      <div className="mt-[26px] flex flex-wrap items-center gap-3">
        <input
          type="search"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setShown(PAGE);
          }}
          placeholder={t("reports.builderUi.register.search")}
          aria-label={t("reports.builderUi.register.search")}
          className="min-w-[220px] flex-1 rounded-full border border-border bg-ctl-bg px-[11px] py-[9px] text-[12.5px] text-text-primary focus:outline-none focus:ring-2 focus:ring-focus-ring"
        />
        <div className="flex gap-[6px]" role="group">
          {(
            [
              ["all", "reports.builderUi.register.all"],
              ["own", "reports.builderUi.register.mine"],
              ["balance", "reports.builderUi.register.fromBalance"],
            ] as const
          ).map(([value, key]) => {
            const on = origin === value;
            return (
              <button
                key={value}
                type="button"
                data-register-origin={value}
                aria-pressed={on}
                onClick={() => {
                  setOrigin(value);
                  setShown(PAGE);
                }}
                className={cn(
                  CHIP,
                  on
                    ? "border-selected bg-selected font-medium text-selected-text"
                    : "border-border text-text-secondary hover:border-border-strong",
                )}
              >
                {t(key)}
              </button>
            );
          })}
        </div>
      </div>

      {/* THE FOUR HEADINGS SORT; the active one stands in the primary ink with an arrow. */}
      <div className={cn(GRID, "border-b border-border pb-2 pt-[22px]")}>
        {heading("report", t("reports.builderUi.archiveReportName"))}
        {heading("period", t("reports.builderUi.register.period"))}
        {heading("size", t("reports.builderUi.register.size"))}
        {heading("updated", t("reports.builderUi.register.updated"))}
        <span />
      </div>

      {archivesQuery.isLoading ? (
        <p className="py-8 text-center text-sm text-text-muted">
          {t("reports.builderUi.archiveLoading")}
        </p>
      ) : null}

      {visible.map((row) => {
        const print = row.kind === "print" ? printById.get(row.id) : undefined;
        return (
          <div
            key={`${row.kind}-${row.id}`}
            data-register-row={row.kind}
            className={cn(
              GRID,
              "group border-b border-border-soft py-[13px] transition-colors hover:bg-bg-tint",
            )}
          >
            <div className="flex min-w-0 items-center gap-3">
              {bulk.active && print ? (
                <BulkTick
                  on={bulk.selected.has(print.id)}
                  onToggle={() => bulk.toggle(print.id)}
                  label={row.name}
                />
              ) : null}
              <div className="min-w-0">
                <div className="flex min-w-0 items-baseline gap-[9px]">
                  <span className="truncate text-[13px] font-medium text-text-primary">
                    {row.name}
                  </span>
                  {row.kind === "template" ? (
                    <span className="label-micro flex-none whitespace-nowrap text-text-muted">
                      {scopeWord(row.scope)}
                    </span>
                  ) : null}
                  {/* ONE MUTED WORD, NO COLUMN (§16): the only property of a report that does
                      something without being opened. */}
                  {row.schedule ? (
                    <span
                      data-register-schedule={row.schedule}
                      className="flex-none whitespace-nowrap text-[11.5px] text-text-muted"
                    >
                      {t(SCHEDULE_KEY[row.schedule])}
                    </span>
                  ) : null}
                </div>
                {row.note ? (
                  <div className="mt-[3px] truncate text-[11.5px] text-text-muted">{row.note}</div>
                ) : null}
              </div>
            </div>
            <span className="text-[12.5px] text-text-secondary">
              {row.kind === "template"
                ? t("reports.builderUi.register.followsChoice")
                : row.periodFrom && row.periodTo
                  ? formatPaperPeriod(row.periodFrom, row.periodTo)
                  : "—"}
            </span>
            <span className="text-[12.5px] text-text-secondary">
              {row.pages == null ? "—" : t("reports.builderUi.templatePages", { count: row.pages })}
            </span>
            <span className="tabular text-[12.5px] text-text-secondary">
              {/* Her F7/R13: relative for what just was, absolute past seven days — which is
                  what `formatRelativeTime` falls back to on its own. */}
              {row.updatedAt ? formatRelativeTime(row.updatedAt) : "—"}
            </span>
            {/* Revealed on hover AND on focus-within: hover is the only way on a mouse, and
                without the focus half the row's delete becomes mouse-only (§25). */}
            <span className="flex justify-end gap-[6px] opacity-0 transition-opacity duration-[var(--t-vinger)] group-focus-within:opacity-100 group-hover:opacity-100">
              {print ? (
                <button
                  type="button"
                  data-register-delete
                  onClick={() => void handleDelete(print)}
                  disabled={isBusy}
                  className={ACTION}
                >
                  {t("reports.builderUi.archiveDelete")}
                </button>
              ) : null}
              <button
                type="button"
                data-register-open
                onClick={() => (print ? void handleOpen(print) : onOpenTemplate(row.id))}
                disabled={isBusy}
                className={ACTION}
              >
                {t("reports.builderUi.register.open")}
              </button>
            </span>
          </div>
        );
      })}

      {/* THE COUNT, so you see whether the filter hides something — and `Nog 25 laden` beside it
          only when there is more. The owner's select-several stands here too. */}
      <div className="mt-[18px] flex flex-wrap items-center justify-between gap-4">
        <span data-register-count className="text-[11.5px] text-text-muted">
          {fresh
            ? t("reports.builderUi.register.countFresh", {
                templates: t("reports.builderUi.register.templatesCount", {
                  count: presetRows.length,
                }),
              })
            : t("reports.builderUi.register.count", {
                shown: filtered.length,
                total: all.length,
                own: t("reports.builderUi.register.ownCount", { count: ownTotal }),
                templates: t("reports.builderUi.register.templatesCount", {
                  count: presetRows.length,
                }),
              })}
        </span>
        <div className="flex items-center gap-3">
          {ownTotal > 0 ? (
            <BulkSelectBar
              active={bulk.active}
              count={bulk.selected.size}
              total={printIds.length}
              onStart={() => bulk.setActive(true)}
              onStop={bulk.stop}
              onAll={bulk.all}
              onDelete={() => void handleDeleteSelected()}
              busy={deleteMutation.isPending}
            />
          ) : null}
          {hasMore ? (
            <button
              type="button"
              data-register-more
              onClick={() => setShown((value) => value + PAGE)}
              className="rounded-[9px] border border-border bg-bg-surface px-[14px] py-2 text-[12.5px] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
            >
              {t("reports.builderUi.register.loadMore")}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
