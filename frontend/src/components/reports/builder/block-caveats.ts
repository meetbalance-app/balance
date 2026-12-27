/**
 * WHAT A BLOCK COULD NOT MEASURE, said under its head (#2008), on the canvas and on the mailed
 * route alike, read off the rows the planner marks and never guessed from a figure:
 *
 *   - a money flow's leg the planner could not convert stands as a row without a figure; the
 *     drawing leaves it off, and this names it;
 *   - a calculated net-worth day carries the legs not known yet (`computed`, `unknown_legs`), in
 *     the dashboard's words (#1559);
 *   - a statement line carries its flags: a wallet that never synced stays in at 0 and says so,
 *     in the sentence the dashboard's panel uses (#1346).
 */

import { getActiveBcp47 } from "@/lib/i18n/runtime";

import { periodKeyLabel } from "./block-span";
import { dimensionCellLabel } from "./dimension-cell-label";

type TFn = (key: string, vars?: Record<string, string | number>) => string;

/** A statement line's flag, and the dashboard's sentence for it. */
const LINE_FLAGS: Record<string, string> = {
  crypto_never_valued: "figures.flag.cryptoNeverValued",
};

const PERIOD_KEYS = ["month", "week", "date"] as const;

function listOf(items: string[]): string {
  return new Intl.ListFormat(getActiveBcp47(), { type: "conjunction" }).format(items);
}

export function blockCaveats(
  resolved:
    | { datasource_key?: string; dataset?: ReadonlyArray<Record<string, unknown>> }
    | null
    | undefined,
  t: TFn,
): string[] {
  const rows = resolved?.dataset ?? [];
  const sentences: string[] = [];

  if (resolved?.datasource_key === "money_flow") {
    const names = rows.flatMap((row) => {
      if (row.amount !== null) return [];
      if (row.source_category_id) return [dimensionCellLabel(row, "source", t)];
      if (row.target_category_id) return [dimensionCellLabel(row, "target", t)];
      return [];
    });
    if (names.length > 0) {
      sentences.push(t("reports.builderUi.flowLeftOut", { names: listOf([...new Set(names)]) }));
    }
  }

  const calculated = rows.filter(
    (row) =>
      row.computed === true && Array.isArray(row.unknown_legs) && row.unknown_legs.length > 0,
  );
  const last = calculated[calculated.length - 1];
  if (last) {
    const legs = listOf(
      [...new Set(calculated.flatMap((row) => row.unknown_legs as string[]))].map((leg) =>
        t(`kpi.netWorthLeg.${leg}`),
      ),
    );
    const key = PERIOD_KEYS.map((name) => last[name]).find(
      (value): value is string => typeof value === "string" && value.length > 0,
    );
    sentences.push(
      key
        ? t("reports.builderUi.netWorthCalculated", { date: periodKeyLabel(key, t), legs })
        : t("kpi.netWorthComputedWithout", { legs }),
    );
  }

  for (const row of rows) {
    for (const flag of Array.isArray(row.flags) ? row.flags : []) {
      const key = LINE_FLAGS[String(flag)];
      if (key && !sentences.includes(t(key))) sentences.push(t(key));
    }
  }
  return sentences;
}
