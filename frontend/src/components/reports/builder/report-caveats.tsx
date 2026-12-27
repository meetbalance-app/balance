"use client";

import { useT } from "@/lib/i18n/context";

/**
 * What the report as a whole does not cover, above the blocks it is about.
 *
 * TWO KINDS OF SENTENCE, ONE FORM. A planner warning that names no block, and the rate caveat —
 * both say what a figure does not include, so both get the designer's shape for exactly that: one
 * warn dot and a line, the same weight as the overflow line on a block. No new colour, no icon.
 *
 * WHY IT IS NOT ON A BLOCK, and this is her ruling of 28 August rather than our convenience:
 * `currencies_valued_without_a_rate` is a measurement over the whole ledger — which held
 * currencies have no rate loaded — and nothing the planner returns per block says which
 * currencies are in it. Putting the line under one chart would be inventing the answer, and
 * repeating it under every chart that draws money is the repetition this whole round removes.
 * Her words: "de valutalijst is een feit over het rapport als geheel — niet over een cijfer".
 *
 * IN THE CANVAS COLUMN, not above both columns: it is about the report, not about the panel that
 * edits it.
 */
export function ReportCaveats({
  warnings,
  fxEstimateCurrencies,
}: {
  /** Planner warnings that name no widget. The ones that do are drawn on their own block. */
  warnings: string[];
  /** Held currencies no exact figure converts — a fact about the ledger, not about a block. */
  fxEstimateCurrencies: string[];
}) {
  const t = useT();
  if (warnings.length === 0 && fxEstimateCurrencies.length === 0) return null;

  return (
    <div className="space-y-1">
      {warnings.map((warning) => (
        <p key={warning} className="flex items-start gap-1.5 text-[11.5px] text-warn">
          <span aria-hidden className="mt-[6px] h-[5px] w-[5px] flex-none rounded-full bg-warn" />
          <span>{warning}</span>
        </p>
      ))}
      {fxEstimateCurrencies.length > 0 && (
        <p
          data-fx-estimate-note={fxEstimateCurrencies.join(",")}
          className="flex items-start gap-1.5 text-[11.5px] text-warn"
        >
          <span aria-hidden className="mt-[6px] h-[5px] w-[5px] flex-none rounded-full bg-warn" />
          <span>
            {fxEstimateCurrencies.join(", ")} · {t("currency.fallbackRate")}
          </span>
        </p>
      )}
    </div>
  );
}
