"use client";

import { TriangleAlert, RefreshCw } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { cn, formatDateTime, formatTimeOfDay } from "@/lib/utils";
import { instantIsoDate, todayIso } from "@/lib/dates";
import { stroke16 } from "@/lib/icon-stroke";

export interface ErrorStateProps {
  /** When the card last held good figures — the query's own `dataUpdatedAt`. */
  lastSuccessAt?: number | null;
  onRetry?: () => void;
  className?: string;
}

/**
 * A card that could not be read and has nothing to show yet — v3.8 `kaarttoestanden.md`. A card
 * that still holds figures keeps them, with `CardStale`'s line instead (#2087).
 *
 * What this replaced broke three of her four rules at once: a danger-coloured plane with a
 * danger border and a 32px warning triangle, centred in a 180px box.
 *
 * - **Warn, not danger.** A refresh that failed is not the user's fault and nothing is broken.
 *   `--c-danger` is for data that is wrong or expired — figures you must not decide on — and
 *   spending it here leaves nothing louder for the case that deserves it.
 * - **No coloured card border, no red plane.** The card stays a card; only its contents change.
 *   A card that turns red is shouting at you about its own network problem.
 * - **The second line is the important one.** "Last worked at 09:14" tells the reader how long
 *   the card has gone without an answer. It comes from the query's own `dataUpdatedAt` — TanStack
 *   has kept it all along, so nothing needed storing.
 * - **No error codes.** Those belong behind the retry, not on a dashboard.
 */
export function ErrorState({ lastSuccessAt, onRetry, className }: ErrorStateProps) {
  const t = useT();
  return (
    <div role="alert" aria-live="polite" className={cn("flex flex-col gap-[6px]", className)}>
      <p className="flex items-start gap-[8px] text-[13px] leading-[1.45] text-text-primary">
        <TriangleAlert
          size={14}
          strokeWidth={stroke16(1.3)}
          className="mt-[2px] flex-none text-warn"
          aria-hidden
        />
        {t("common.loadError")}
      </p>
      {lastSuccessAt ? (
        <p className="pl-[22px] text-[11.5px] leading-[1.5] text-text-muted">
          {/* A CLOCK TIME ONLY WHEN THE CLOCK IS ENOUGH. "last worked at 09:14" says this morning,
            and it says exactly the same thing when the last success was nine days ago — which is
            the case this line exists for. The stamp is `dataUpdatedAt`, and a query that has
            never refetched since the tab was opened keeps a stamp of any age. Today it stays a
            time; any other day carries its date. */}
          {t("common.lastSucceededAt", {
            time:
              instantIsoDate(new Date(lastSuccessAt)) === todayIso()
                ? formatTimeOfDay(lastSuccessAt)
                : formatDateTime(lastSuccessAt),
          })}
        </p>
      ) : null}
      <div className="flex gap-[6px] pl-[22px] pt-[2px]">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
          >
            <RefreshCw size={11} strokeWidth={stroke16(1.3)} aria-hidden />
            {t("common.retry")}
          </button>
        )}
      </div>
    </div>
  );
}
