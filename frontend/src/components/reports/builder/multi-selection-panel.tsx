"use client";

import { useT } from "@/lib/i18n/context";

/**
 * WHAT THE INSPECTOR SAYS WHEN MORE THAN ONE BLOCK IS CHOSEN (§2 of
 * `besluiten/ANTWOORD-leeg-blok-selectie-ongedaan.md`, unread here until tonight):
 *
 *   "Bij meer dan één selectie verandert het instellingenpaneel: het toont het AANTAL, en alleen
 *    wat voor alle blokken tegelijk geldt — naar pagina (1, 2, 3, nieuw) en verwijderen. Titel, bron
 *    en segmentatie blijven per blok, want die zijn per blok verschillend; het paneel zegt dat ook."
 *
 * MEASURED FROM HER DRAWING in the `multiSelection` branch, which took a shift-click that carries
 * the modifier ON THE EVENT to reach — the panel is 284 wide on a 16px pad; the heading is 14.5px;
 * the page chips are 11.5px on 5px/11px; the delete row is 12.5px in the danger ink over the full
 * width; and the closing sentence sits under a hairline at 10.5px muted.
 *
 * THE LAST LINE IS THE POINT. A panel that simply hid title, source and segmentation would look
 * broken; one that says why they are not there is telling the reader something true about blocks.
 */
export function MultiSelectionPanel({
  count,
  pageCount,
  onMoveToPage,
  onDelete,
  onClose,
  flat,
}: {
  count: number;
  /** How many sheets there are, so the chips offer the pages that exist plus one new one. */
  pageCount: number;
  onMoveToPage: (page: number | "new") => void;
  onDelete: () => void;
  /** Her §4: the panel closes from its own top-right corner, as the single-block panel does;
   *  Escape was the only way out (L8-20). Closing releases the selection. */
  onClose?: () => void;
  flat?: boolean;
}) {
  const t = useT();
  const pages = Array.from({ length: pageCount }, (_, index) => index + 1);

  return (
    <section data-multi-selection={count} className={flat ? "space-y-3" : "card space-y-3"}>
      <header className="flex items-baseline justify-between gap-2">
        <p className="text-[14.5px] text-text-primary">
          {t("reports.builderUi.multi.count", { count })}
        </p>
        {onClose ? (
          <button
            type="button"
            data-multi-close
            onClick={onClose}
            className="flex-none px-1.5 py-px text-[11.5px] text-text-muted hover:text-text-secondary"
          >
            {t("common.close")}
          </button>
        ) : null}
      </header>

      <div>
        <p className="mb-1.5 text-[10.5px] text-text-muted">
          {t("reports.builderUi.multi.toPage")}
        </p>
        <div className="flex flex-wrap gap-[6px]">
          {pages.map((page) => (
            <button
              key={page}
              type="button"
              data-multi-page={page}
              onClick={() => onMoveToPage(page)}
              className="rounded-input border border-border px-[11px] py-[5px] text-[11.5px] leading-[1.2] text-text-secondary transition-colors hover:bg-bg-tint"
            >
              {page}
            </button>
          ))}
          <button
            type="button"
            data-multi-page="new"
            onClick={() => onMoveToPage("new")}
            className="rounded-input border border-border px-[11px] py-[5px] text-[11.5px] leading-[1.2] text-text-secondary transition-colors hover:bg-bg-tint"
          >
            {t("reports.builderUi.multi.newPage")}
          </button>
        </div>
      </div>

      {/* HER ONE DESTRUCTIVE ROW, and it is not a confirm: her §3 gives deleting a pill with a way
          back instead of a question in front of it. */}
      <button
        type="button"
        data-multi-delete
        onClick={onDelete}
        className="w-full rounded-input px-[9px] py-[9px] text-left text-[12.5px] text-danger transition-colors hover:bg-warn-soft"
      >
        {t("reports.builderUi.multi.delete")}
      </button>

      <p className="border-t border-border-soft pt-3 text-[10.5px] leading-[1.5] text-text-muted">
        {t("reports.builderUi.multi.perBlock")}
      </p>
    </section>
  );
}
