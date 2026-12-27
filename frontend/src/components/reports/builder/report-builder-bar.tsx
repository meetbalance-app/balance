"use client";

import { useRef, useState } from "react";

import { useT } from "@/lib/i18n/context";
import { useDismissable } from "@/lib/use-dismissable";
import { cn } from "@/lib/utils";

/**
 * The report bar — her opdracht 8, `BOUWERSCHERM.md` §2 and §10.
 *
 * **Five things in two groups**, and the grouping is the whole point: `Filter · Periode` choose
 * WHICH data the report is about; `PDF · ··· · Bijwerken` do something with it. A 1px hairline
 * separates them. The save state (§19) sits left of the first group and never disappears.
 *
 * WHAT MOVED HERE, and why that is the change rather than a new control: Share, Download Excel and
 * two save buttons were four peer-level controls spread over two rows of chrome — a header row with
 * "Save as new report" and "Update", and a second row above the page with Share, Excel and PDF.
 * Her ruling puts one export in the bar (the one you actually do) and the other five report-level
 * actions behind the `···`, in a fixed order that never changes between reports.
 *
 * THE FILTER BUTTON IS DRAWN (§23, step 16). It arrives as `filterControl` for the same reason the
 * period does: the bar decides where the five controls stand and nothing about what they do. Its
 * two shapes — the quiet `Filter` and the filled `2 filters` — live with the panel that produces
 * them, in `report-filter-flyout.tsx`.
 *
 * A SYSTEM REPORT HAS NO DELETE ROW — not a disabled one. §10: "Geen uitgeschakelde knop; op die
 * plek staat waarom, en de weg vooruit." So the menu carries her sentence instead.
 */

/** One row in the `···`. `run` is absent only for the sentence a system report gets instead. */
interface MenuItem {
  key: string;
  label: string;
  run: () => void;
  disabled?: boolean;
  danger?: boolean;
}

export function ReportBuilderBar({
  saveState,
  filterControl,
  periodControl,
  onDownloadPdf,
  isDownloadingPdf,
  onDownloadXlsx,
  isDownloadingXlsx,
  onShare,
  onRecurring,
  onArchive,
  onSaveAsTemplate,
  onSaveAsNewReport,
  onDeleteReport,
  isSystemReport,
  onUpdate,
  isUpdating,
  exportsDisabled,
  className,
}: {
  /** §19's four-state line. Null until step 9 lands — the slot holds its place either way. */
  saveState?: React.ReactNode;
  /** The filter button and its panel (§23), passed in like the period one: the bar owns where the
   *  five controls stand and nothing about what they do. */
  filterControl?: React.ReactNode;
  /** The period button and its flyout, passed in so the bar owns placement and not behaviour. */
  periodControl: React.ReactNode;
  onDownloadPdf: () => void;
  isDownloadingPdf: boolean;
  onDownloadXlsx: () => void;
  isDownloadingXlsx: boolean;
  onShare: () => void;
  onRecurring: () => void;
  onArchive: () => void;
  /* OPTIONAL, AND MISSING ON PURPOSE (§10 lists six items; this build ships five).
     "Opslaan als sjabloon" and "Opslaan als nieuw rapport" are two different acts in her design —
     a template keeps the composition WITHOUT the period, a report keeps it WITH. Our `config_json`
     holds neither a period nor a paper format, so today the two calls are byte-identical: two menu
     rows doing one thing under two names. The row arrives when the config carries the period, which
     is what her version list needs anyway (§16: "de periode waar het rapport toen op stond"). */
  onSaveAsTemplate?: () => void;
  onSaveAsNewReport: () => void;
  /** Null when there is no saved row to delete. The sentence beneath the rule prints only for
   *  one of Balance's own; an unsaved draft is yours and simply has nothing to delete yet. */
  onDeleteReport: (() => void) | null;
  /** One of Balance's own (a preset on the shelf, or a system row): the reason for no delete. */
  isSystemReport: boolean;
  onUpdate: () => void;
  isUpdating: boolean;
  /** Nothing has been resolved yet, so there is no document to export or send. */
  exportsDisabled: boolean;
  className?: string;
}) {
  const t = useT();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useDismissable({ open: menuOpen, onClose: () => setMenuOpen(false), inside: [menuRef] });

  /* HER ORDER, and it is not alphabetical or grouped by cost: the two saves first, then the four
     things you do with the finished report, then — after a rule — the one irreversible act. */
  const groups: MenuItem[][] = [
    [
      ...(onSaveAsTemplate
        ? [
            {
              key: "saveAsTemplate",
              label: t("reports.builderUi.bar.saveAsTemplate"),
              run: onSaveAsTemplate,
            },
          ]
        : []),
      {
        key: "saveAsNewReport",
        label: t("reports.builderUi.bar.saveAsNewReport"),
        run: onSaveAsNewReport,
      },
    ],
    [
      {
        key: "downloadExcel",
        label: t("reports.builderUi.downloadExcel"),
        run: onDownloadXlsx,
        disabled: exportsDisabled || isDownloadingXlsx,
      },
      {
        key: "share",
        label: t("reports.builderUi.share"),
        run: onShare,
        disabled: exportsDisabled,
      },
      { key: "recurring", label: t("reports.builderUi.bar.recurring"), run: onRecurring },
      { key: "archive", label: t("reports.builderUi.bar.toArchive"), run: onArchive },
    ],
    onDeleteReport
      ? [
          {
            key: "deleteReport",
            label: t("reports.builderUi.bar.deleteReport"),
            run: onDeleteReport,
            danger: true,
          },
        ]
      : [],
  ];

  return (
    <div className={cn("flex w-full flex-wrap items-center gap-2", className)} data-report-bar>
      {/* THE SAVE STATE AT THE BAR'S LEFT END (§19, TOETS A1) — first, always, and now with the
          slack after it rather than before it.

          WHAT USED TO STAND THERE. A 10,5px muted line reading "Standaardrapport van Balance", one
          line under the wordmark and on the same left edge, which is the position a tagline takes.
          It said something true and said it twice over: the shelf marks the active report and the
          `···` menu carries the sentence that has a consequence ("this is one of Balance's own, so
          it cannot be deleted"). A third telling, in the one place it reads as a slogan, is the one
          too many. The save state is what belongs at this end: it is the only fact on this bar that
          is about the screen rather than about the paper, and §19 says it never disappears. */}
      <div data-report-bar-savestate className="mr-auto flex min-w-0 items-center">
        {saveState}
      </div>

      {/* GROUP ONE — which data. The filter stands LEFT of the period (§23), and the order is her
          argument rather than a layout: the two of them choose WHICH figures, the three on the
          other side of the rule do something with them. */}
      <div data-report-bar-group="data" className="flex items-center gap-2">
        {filterControl}
        {periodControl}
      </div>

      {/* HER SEPARATION: 1px × 20px in --c-border. Narrow, because the two groups are one bar. */}
      <span aria-hidden="true" data-report-bar-divider className="h-5 w-px flex-none bg-border" />

      {/* GROUP TWO — what you do with it. */}
      <div data-report-bar-group="actions" className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={onDownloadPdf}
          disabled={exportsDisabled || isDownloadingPdf}
          /* HER MEASUREMENTS, not the app-wide ghost button's (§2, measured 31 August): the three
             secondary controls in this bar are `font-size:12.5px; padding:7px 11px` and land on
             31px. `.btn-ghost` is `px-3.5 py-2` over a 13px line, which renders 36.8 — and beside
             a 40.8px Bijwerken and a 40px period button it made her one row of controls four
             different heights. The class stays for its colours and its timing; the metrics are
             overridden here, where the bar is, rather than in `globals.css`, where every other
             screen would inherit them. */
          className="btn-ghost flex items-center gap-[7px] border-0 bg-transparent px-[11px] py-[7px] text-[12.5px] font-normal leading-[15px]"
        >
          {/* HER GLYPH, AND ONLY HERS. Her bar draws a sheet-of-paper mark before `PDF` and nothing
              before the period button; ours had it exactly the other way round — a calendar on the
              period and bare text here. The one control in the row that produces a FILE is the one
              she marks, and a 12px outline at the same 7px gap as her chevron. */}
          <svg width="12" height="14" viewBox="0 0 12 14" aria-hidden="true" className="flex-none">
            <path
              d="M1.6 1.1h5.1L10.4 4.6v8.3H1.6z"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.1"
              strokeLinejoin="round"
            />
            <path d="M6.7 1.1v3.5h3.7" fill="none" stroke="currentColor" strokeWidth="1.1" />
          </svg>
          {isDownloadingPdf ? t("reports.builderUi.preparingPdf") : t("reports.builderUi.bar.pdf")}
        </button>

        <div ref={menuRef} className="relative flex">
          <button
            type="button"
            aria-label={t("reports.builderUi.bar.more")}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
            className="flex h-[30px] w-[30px] flex-none items-center justify-center rounded-pill text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary"
          >
            {/* HORIZONTAL, unlike the card menu's vertical dots: a bar is wide and a card head is
                narrow, and she draws each accordingly. */}
            <svg width="14" height="4" viewBox="0 0 14 4" aria-hidden="true">
              <circle cx="2" cy="2" r="1.5" fill="currentColor" />
              <circle cx="7" cy="2" r="1.5" fill="currentColor" />
              <circle cx="12" cy="2" r="1.5" fill="currentColor" />
            </svg>
          </button>

          {menuOpen && (
            <div
              role="menu"
              data-report-bar-menu
              className="op-overlay absolute right-0 top-9 z-20 flex w-[214px] flex-col rounded-pill border border-border bg-bg-overlay p-[5px] shadow-overlay"
            >
              {groups.map((items, index) =>
                items.length === 0 ? null : (
                  <div key={index} className="contents">
                    {index > 0 && (
                      <span aria-hidden="true" className="mx-1.5 my-[5px] h-px bg-border-soft" />
                    )}
                    {items.map((item) => (
                      <button
                        key={item.key}
                        type="button"
                        role="menuitem"
                        data-menu-item={item.key}
                        disabled={item.disabled}
                        onClick={() => {
                          setMenuOpen(false);
                          item.run();
                        }}
                        className={cn(
                          /* HER ROW IS 31px, like everything else in this bar: `padding:8px 10px` over a 15px line.
                               Ours inherited an 18.8px line and rendered 34.8, so six rows ran
                               22px longer than her panel. */
                          "rounded-[6px] px-2.5 py-2 text-left text-[12.5px] leading-[15px] transition-colors hover:bg-bg-tint disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]",
                          item.danger ? "text-expense" : "text-text-primary",
                        )}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                ),
              )}
              {!onDeleteReport && isSystemReport && (
                <>
                  <span aria-hidden="true" className="mx-1.5 my-[5px] h-px bg-border-soft" />
                  <p
                    data-menu-system-notice
                    className="px-2.5 pb-1.5 pt-[7px] text-[11.5px] leading-[1.45] text-text-muted"
                  >
                    {t("reports.builderUi.bar.systemReportNotice")}
                  </p>
                </>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onUpdate}
          disabled={isUpdating}
          /* Her `padding:8px 16px` over the same 12.5px line — 31px, the height the other three
             now take. `.btn-primary` is `px-4 py-2.5` at 13px, which rendered 40.8. */
          className="btn-primary border-0 px-4 py-2 text-[12.5px] leading-[15px]"
        >
          {t("reports.builderUi.bar.update")}
        </button>
      </div>
    </div>
  );
}
