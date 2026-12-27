"use client";

/**
 * The version list her §16 draws, on a store that has held the versions all along.
 *
 * WHAT WAS ACTUALLY MISSING. `report_template_versions` has existed since the archive shipped, the
 * endpoint that lists them has existed, and `useReportTemplateVersions` has existed. There was no
 * screen. So a report kept a complete history that nobody could open — which is the same failure
 * as not keeping one, from where the reader stands.
 *
 * HER LINE, IN HER ORDER: when it closed · what happened, muted · how big the report was. And her
 * two rules about the buttons: the TOP line is the current version and carries *Bekijken*; every
 * other line carries *Terugzetten*.
 *
 * WHAT IS NOT ON IT, and both are deliberate:
 *
 *   - THE PERIOD the report stood on. Her fourth column, and it cannot be recovered: a period is
 *     chosen per render and no template config carries one. Printing today's period beside a
 *     six-week-old version would be a figure about the wrong week, which is worse than a gap.
 *   - A COMPARISON between two versions. Hers: "Een rapport is een compositie, en twee composities
 *     naast elkaar leggen is een eigen ontwerp — geen regel in een dialoog."
 *
 * 480px, which is her second size and the only one she allows for a list that grows with use
 * (`AUDIT-bouwer.md` A1). Not 420: this list is exactly the case she carved that exception for.
 */

import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { ReportTemplateVersionRecord } from "@/lib/types";
import { formatRelativeTime, utcStamp } from "@/lib/utils";

type TFn = (key: string, vars?: Record<string, string | number>) => string;

function tr(t: TFn, key: string, fallback: string, vars?: Record<string, string | number>): string {
  const value = t(key, vars);
  return value === key ? fallback : value;
}

/** Her "wanneer": relative for what just was (F7, R13 — under seven days), otherwise day · month
 *  · time in the reader's own locale and never as an ISO string (F6). Measured 13 September: every
 *  line was absolute. The column is naive UTC, so the stamp goes through `utcStamp` (#1379). */
function whenOf(iso: string, locale: string): string {
  const at = new Date(utcStamp(iso));
  if (Number.isNaN(at.getTime())) return iso;
  if (Math.abs(Date.now() - at.getTime()) < 7 * 86_400_000) {
    return formatRelativeTime(iso) ?? iso;
  }
  return new Intl.DateTimeFormat(locale, {
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
  }).format(at);
}

/** Her "wat er gebeurde", composed from a KEY the server derived — never from a stored sentence. */
function whatHappened(t: TFn, version: ReportTemplateVersionRecord): string | null {
  if (!version.change_key) return null;
  return tr(
    t,
    `reports.builderUi.versionChange.${version.change_key}`,
    version.change_key.replace(/_/g, " "),
    { count: version.change_count },
  );
}

export function ReportVersionsDialog({
  versions,
  isLoading,
  onRestore,
  onView,
  onClose,
  busyVersion,
  templateName,
}: {
  versions: ReportTemplateVersionRecord[];
  isLoading?: boolean;
  onRestore: (versionNo: number) => void;
  /** REQUIRED, and `Bekijken` calls it without a question mark: the mount that forgot it compiled
   *  while the button did nothing (measured 13 September, §16 row 74). */
  onView: (versionNo: number) => void;
  onClose: () => void;
  busyVersion?: number | null;
  /** Her head's second line: the report's name and how many versions it keeps. */
  templateName?: string | null;
}) {
  const t = useT() as TFn;
  const locale = getActiveBcp47();

  return (
    <DialogShell
      ariaLabel={tr(t, "reports.builderUi.versions.title", "Versions")}
      size="form"
      onClose={onClose}
    >
      <DialogHead>
        <h3 className="font-serif text-[17px] text-text-primary">
          {tr(t, "reports.builderUi.versions.title", "Versions")}
        </h3>
        {templateName ? (
          <p data-versions-subtitle className="mt-[3px] text-[11.5px] text-text-muted">
            {tr(t, "reports.builderUi.versions.kept", "{name} · {count} versions kept", {
              name: templateName,
              count: versions.length,
            })}
          </p>
        ) : null}
      </DialogHead>

      <DialogBody>
        {isLoading ? (
          <p className="py-6 text-center text-[12.5px] text-text-muted">
            {tr(t, "common.loading", "Loading…")}
          </p>
        ) : versions.length === 0 ? (
          <p className="py-6 text-center text-[12.5px] text-text-muted">
            {tr(
              t,
              "reports.builderUi.versions.empty",
              "No resting points yet. One closes after ninety seconds of quiet, and only after something structural changed.",
            )}
          </p>
        ) : (
          <ul data-version-list className="divide-y divide-border-soft">
            {versions.map((version, index) => {
              const isCurrent = index === 0;
              const happened = whatHappened(t, version);
              return (
                <li
                  key={version.id}
                  data-version-no={version.version_no}
                  data-version-current={isCurrent ? "true" : undefined}
                  className="flex items-start gap-2.5 py-2.5"
                >
                  {/* ONE LETTER, NOT A COLUMN OF NAMES (her §16): "in een huishouden zijn het er
                      twee of drie, en de vraag is 'was dit ik of de ander'". */}
                  <span
                    data-version-initial
                    aria-hidden
                    className="mt-[1px] flex h-[20px] w-[20px] flex-none items-center justify-center rounded-full bg-bg-elevated text-[10.5px] font-medium text-text-secondary"
                  >
                    {version.author_initial ?? "·"}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-[12.5px] leading-[1.4] text-text-primary">
                      {whenOf(version.created_at, locale)}
                      {happened ? <span className="text-text-muted"> · {happened}</span> : null}
                    </p>
                    <p className="text-[10.5px] leading-[1.4] text-text-muted">
                      {tr(t, "reports.builderUi.versions.size", "{pages} pages · {blocks} blocks", {
                        pages: version.pages,
                        blocks: version.blocks,
                      })}
                    </p>
                  </div>
                  {isCurrent ? (
                    <button
                      type="button"
                      onClick={() => onView(version.version_no)}
                      className="btn-quiet flex-none text-[11.5px]"
                    >
                      {tr(t, "reports.builderUi.versions.view", "View")}
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busyVersion === version.version_no}
                      /* ONE PRESS, NO QUESTION. This button used to relabel itself "Deze
                         terugzetten?" and act on the second press — a "weet je het zeker" in
                         all but shape, on the one action her §16 says costs nothing: "Terugzetten
                         gooit niets weg: het maakt een nieuwe versie met de inhoud van de oude."
                         R14 allows a question only where there is no way back; here the way back
                         is the row above. */
                      onClick={() => onRestore(version.version_no)}
                      className="btn-quiet flex-none text-[11.5px]"
                    >
                      {tr(t, "reports.builderUi.versions.restore", "Restore")}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {/* HER TWO LINES UNDER THE LIST. The first because a loose letter does not explain itself;
            the second because nobody looks back if looking back might cost something. A third
            line promised ninety days of retention; there is no cleanup and the owner ruled on 13
            September that there will be none before launch, so the promise went. */}
        <p className="mt-3 text-[10.5px] leading-[1.5] text-text-muted">
          {tr(
            t,
            "reports.builderUi.versions.initialNote",
            "The letter is whoever saved that version.",
          )}
        </p>
        <p className="mt-1 text-[10.5px] leading-[1.5] text-text-muted">
          {tr(
            t,
            "reports.builderUi.versions.restoreNote",
            "Restoring throws nothing away: it makes a new version holding the old one's content.",
          )}
        </p>
      </DialogBody>

      <DialogFoot>
        <button type="button" className="btn-primary" onClick={onClose}>
          {tr(t, "common.done", "Done")}
        </button>
      </DialogFoot>
    </DialogShell>
  );
}
