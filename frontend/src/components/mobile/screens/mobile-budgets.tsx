"use client";

import { BudgetsOpenMonthLine } from "@/components/budgets/budgets-open-month-line";
import { Envelopes } from "@/components/mobile/screens/mobile-settings";
import { useT } from "@/lib/i18n/context";

/**
 * `/budgets` on a phone.
 *
 * THE ROUTE HAD TO LAND SOMEWHERE, and the fall-through was the bug #481 already recorded on
 * `/reports/builder`: a route the phone shell does not name renders the DESKTOP page inside the
 * phone chrome, at a width its layout was never drawn for. A bookmark, a pasted link or a tap on
 * the palette entry would all have arrived there.
 *
 * It reports rather than works, exactly as the same view does inside phone Settings today —
 * three totals over a table. Allocating, moving and closing a month are large-screen acts, and
 * the help says so.
 */
export function MobileBudgets() {
  const t = useT();
  return (
    <>
      {/* The phone's screen heading: 23px display, the measure `MobileReports` sets. */}
      <h1 className="font-display text-[23px] leading-none mb-3">
        {t("settingsEnvelopes.navTitle")}
      </h1>
      {/* The oldest past month still open, as on the large screen (#2186); nothing when none is. */}
      <div className="mb-3 empty:hidden">
        <BudgetsOpenMonthLine />
      </div>
      <Envelopes />
    </>
  );
}
