"use client";

import Link from "next/link";
import { useState } from "react";

import { HelpLink } from "@/components/help/help-link";
import { ReportBuilderStudio } from "@/components/reports/builder/report-builder-studio";
import { usePeriodPicker } from "@/hooks/use-period-picker";
import { useT } from "@/lib/i18n/context";
import { usePublishScreenPeriod } from "@/lib/screen-period";

/**
 * THE REPORT BUILDER ON AN ADDRESS OF ITS OWN — her brief of 25 September 2026, §11.
 *
 * It was the fifth tab of Reports. Insights replaced the other four and the builder did not
 * change, so this is that tab's body with the tab row taken away and a way back to Insights
 * standing where the row stood, in the column the Reports page laid both out on. A phone never
 * mounts it: the phone shell draws its own Reports screen for every route under `/insights`, as it
 * did under `/reports`.
 */
export function InsightsBuilder({
  view,
  from,
  to,
}: {
  view?: "builder" | "archive";
  from?: string;
  to?: string;
}) {
  const t = useT();
  /* THE PERIOD THE REPORTS PAGE PUBLISHED ON THIS TAB, still published (#1078): the accounts
     panel opens over the builder too, and its balance line reads the screen's period. That page's
     picker opened on this year so far, and with no picker left that is what stays. */
  const { filter, label } = usePeriodPicker({ from, to });
  usePublishScreenPeriod({ ...filter, label });
  // One way back at a time: the archive carries its own *← Rapportbouwer*, and back is always one
  // step up (her answer of 25 September, evening).
  const [shown, setShown] = useState(view ?? "builder");

  return (
    <div className="space-y-6 sm:space-y-7">
      {/* WHERE THE TAB ROW STOOD, AND AT ITS HEIGHT — a pill was 6 + 20 + 6 — so the sheet below
          stands where it stood. The help mark is the reports page's: her brief keeps it under the
          builder until Insights has a help page of its own (§2). */}
      <div className="flex min-h-[32px] items-center justify-end gap-1">
        {shown === "builder" && (
          <Link
            href="/insights"
            aria-label={t("insightsPage.backToInsights")}
            /* The studio's own way back from its archive, so the two read as one kind of link. */
            className="mr-auto text-[13px] text-text-secondary underline decoration-border-strong underline-offset-4 hover:text-text-primary"
          >
            ← {t("header.insights")}
          </Link>
        )}
        <HelpLink page="reports" />
      </div>
      <ReportBuilderStudio initialView={view} onViewChange={setShown} />
    </div>
  );
}
