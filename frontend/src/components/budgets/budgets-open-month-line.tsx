"use client";

import { CalendarClock } from "lucide-react";

import { useUnclosedMonths } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { stroke16 } from "@/lib/icon-stroke";

/**
 * One line at the top of Budgets, only while a past month still holds open envelope rows (#409).
 *
 * HER RULING OF 20 SEPTEMBER 2026: a line, not a card — *"Hij is er alleen als er een oude maand
 * openstaat, en dat is meestal niet zo. Een kaart die er meestal niet is, is geen kaart maar een
 * toestand."* And the owner's on the same day: without her *Bekijken* — the close preview left the
 * screen with B3 (#965) and does not come back. So the line says which month is open and nothing
 * else; the months come from `unclosed_past_months`, and the line computes nothing from them.
 *
 * ONLY THE OLDEST, NEVER A PICKER: closing out of order loses money quietly (#273). Where more than
 * one month is open the line counts the rest, as she drew it.
 *
 * WITH ITS YEAR AND WHY (#2186): a backlog from October 2024 read "October is still open", which
 * looks like the running month. Balance closes the month itself after a start; the clause says so,
 * or why it cannot. Still no button: the owner's ruling of 20 September stands.
 */
export function BudgetsOpenMonthLine() {
  const t = useT();
  const months = useUnclosedMonths();
  const oldest = months.data?.[0];
  if (!oldest) return null;

  /* THE MONTH READS IN THE READER'S OWN LANGUAGE AND ITS OWN CASE, the way the head above it does —
     and capitalised as the first word of a sentence, which Dutch would otherwise not do. */
  const monthName = new Intl.DateTimeFormat(getActiveBcp47(), {
    month: "long",
    year: "numeric",
  }).format(
    new Date(Number(oldest.month_key.slice(0, 4)), Number(oldest.month_key.slice(5, 7)) - 1, 1),
  );
  const month = monthName.charAt(0).toLocaleUpperCase(getActiveBcp47()) + monthName.slice(1);

  const why =
    oldest.reason === "no_rate"
      ? t("budgets.openMonth.noRate", { currencies: (oldest.currencies ?? []).join(", ") })
      : oldest.reason === "no_backup"
        ? t("budgets.openMonth.noBackup")
        : oldest.reason === "left_open"
          ? t("budgets.openMonth.leftOpen")
          : t("budgets.openMonth.closesItself");
  const clauses = [
    t("budgets.openMonth.stillOpen", { month }),
    why,
    (months.data?.length ?? 0) > 1 &&
      t("budgets.openMonth.more", { count: (months.data?.length ?? 1) - 1 }),
  ].filter((clause): clause is string => typeof clause === "string");

  return (
    <p
      data-open-month-line={oldest.month_key}
      data-open-month-reason={oldest.reason ?? "none"}
      className="flex items-center gap-[8px] text-[13px] leading-[1.4] text-text-secondary"
    >
      <CalendarClock
        size={14}
        strokeWidth={stroke16(1.3)}
        aria-hidden="true"
        className="flex-none text-warn"
      />
      <span>{clauses.join(" · ")}</span>
    </p>
  );
}
