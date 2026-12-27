"use client";

import { useT } from "@/lib/i18n/context";
import type { BankImportDateReading, DateOrder } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

/* THE QUESTION ITSELF (#1831). Two answers, each with the file's own example read that way, so the
   reader picks the one that is right rather than a rule. Chosen by the country, the country's
   answer stands checked; where nothing decided, neither does, and Import waits. The keys screen of
   the duplicates page asks it the same way before it matches an old statement's lines (#1866). */
const DATE_ORDER_SAYS: Record<Exclude<BankImportDateReading["decided_by"], "file">, string> = {
  country: "import.dateOrderByCountry",
  reader: "import.dateOrderByReader",
  none: "import.dateOrderUnanswered",
};

export function DateOrderQuestion({
  reading,
  onChoose,
  unansweredKey = DATE_ORDER_SAYS.none,
}: {
  reading: BankImportDateReading;
  onChoose: (order: DateOrder) => void;
  /** What waits for the answer where nothing decided: the import (the default), or another step. */
  unansweredKey?: string;
}) {
  const t = useT();
  // The file's own dates decided: nothing to ask.
  if (reading.decided_by === "file") return null;
  const options: { order: DateOrder; label: string; example: string | null }[] = [
    { order: "dmy", label: t("import.dateOrderDayFirst"), example: reading.example_day_first },
    { order: "mdy", label: t("import.dateOrderMonthFirst"), example: reading.example_month_first },
  ];
  return (
    <div
      className="rounded-input border border-warn/40 bg-warn-soft p-3 space-y-2 text-xs"
      data-testid="import-date-order"
    >
      <div className="font-semibold text-text-primary">{t("import.dateOrderQuestion")}</div>
      <p className="text-text-secondary">
        {t(reading.decided_by === "none" ? unansweredKey : DATE_ORDER_SAYS[reading.decided_by])}
      </p>
      <div
        role="radiogroup"
        aria-label={t("import.dateOrderQuestion")}
        className="flex flex-wrap gap-1.5"
      >
        {options.map(({ order, label, example }) => {
          const chosen = reading.decided_by !== "none" && reading.order === order;
          return (
            <button
              key={order}
              type="button"
              role="radio"
              aria-checked={chosen}
              onClick={() => {
                if (!chosen) onChoose(order);
              }}
              className={cn(
                "rounded-full px-2.5 py-0.5 text-[11.5px] font-medium border transition-colors",
                chosen
                  ? "bg-accent text-white border-accent"
                  : "border-border text-text-secondary hover:border-accent/60",
              )}
            >
              {label}
              {reading.example && example
                ? `: ${t("import.dateOrderExample", {
                    example: reading.example,
                    date: formatDate(example, "heading"),
                  })}`
                : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}
