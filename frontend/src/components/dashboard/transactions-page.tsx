"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { PeriodPickerFlyout } from "@/components/dashboard/period-picker-flyout";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import { usePeriodPicker } from "@/hooks/use-period-picker";
import { usePublishScreenPeriod } from "@/lib/screen-period";
import { useT } from "@/lib/i18n/context";
import { TransactionTable } from "./transaction-table";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/**
 * The transactions screen: the app's head with the reports' period picker in it, and the table
 * under it (#1072, the owner's decision of 20 September 2026: now, with the picker the reports
 * already carry; her block 13 redraws the filter row later and keeps the picker).
 *
 * The table on the dashboard has always followed the head's period; this screen mounted the same
 * table with no period at all, so a reader could not limit the list to a week or a month here.
 * `usePeriodPicker` is the reports' brain and `PeriodPickerFlyout` its control — one period
 * component in the app, not a second one for this screen. The table's own Period / All-time switch
 * appears the moment a period is present, as it does on the dashboard.
 *
 * THE URL CARRIES THE PERIOD, the way /reports does: `?from=…&to=…`, absolute dates, silent until
 * the first change so a bare /transactions stays a bare URL. The table writes its own `txn_*`
 * keys beside these; both writers start from the URL as it is, so neither wipes the other's.
 */
function TransactionsScreen() {
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const seededFrom = searchParams.get("from");
  const seededTo = searchParams.get("to");
  const seeded = Boolean(
    seededFrom && ISO_DATE.test(seededFrom) && seededTo && ISO_DATE.test(seededTo),
  );
  const { filter, label, pickerProps } = usePeriodPicker({
    from: seeded ? seededFrom! : undefined,
    to: seeded ? seededTo! : undefined,
  });

  /* A LIST BEGINS ON ALL (her answer of 21 September 2026): "een lijst is een archief, een bord en
     een rapport zijn een periode" — a reader looking for last year's dentist may not first have to
     switch off a filter they never switched on. So until the URL carries a period or the reader
     picks one, the table is asked for everything and the control says so; the picker's own
     default (this year to date) is what the first pick starts from, not what the list opens on. */
  const [chosen, setChosen] = useState(false);
  const periodOn = seeded || chosen;
  // The accounts panel opens over this list too: its balance line reads the list's period, and All
  // time while the list is on all (#1078, F6).
  usePublishScreenPeriod(periodOn ? { ...filter, label } : { label: t("period.allTime") });

  const wroteOnce = useRef(false);
  const searchParamsRef = useRef(searchParams);
  useEffect(() => {
    searchParamsRef.current = searchParams;
  }, [searchParams]);
  useEffect(() => {
    if (!wroteOnce.current) {
      wroteOnce.current = true;
      return;
    }
    setChosen(true);
    const params = new URLSearchParams(searchParamsRef.current.toString());
    if (filter.from_date) params.set("from", filter.from_date);
    else params.delete("from");
    if (filter.to_date) params.set("to", filter.to_date);
    else params.delete("to");
    const qs = params.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [filter.from_date, filter.to_date, pathname, router]);

  /* THE OLD DEEP-LINK TO THE WORKBENCH (/transactions?cleanup=1) goes to the question screen that
     replaced it (#1313): a bookmark or an old notification still lands somewhere that asks. It is
     answered HERE, before the table mounts, because the table writes its own filters back into the
     URL 400 ms after it appears — and on a slow first load that write won the race and put the
     reader back on /transactions (measured in CI on #1327). */
  const leaving = searchParams.get("cleanup") === "1";
  useEffect(() => {
    if (leaving) router.replace("/questions");
  }, [leaving, router]);
  if (leaving) return null;

  return (
    <div>
      <PageHead
        /* THE WORD THE CHROME USES for this screen, in all 22 locales — one screen, one word. */
        title={t("transactions.title")}
        action={
          <PeriodPickerFlyout
            {...pickerProps}
            activeLabel={periodOn ? pickerProps.activeLabel : t("period.allTime")}
            /* The reports' trigger to the pixel: `.head-control` height, 13px semibold — the
               owner's ruling of 12 September 2026 that the head's controls share one type. */
            triggerClassName="head-control flex items-center gap-2 rounded-pill border border-ctl-line bg-ctl-bg px-3 text-[13px] font-semibold text-text-primary hover:border-border-strong"
            triggerLabelClassName="text-[13px] font-semibold"
          />
        }
      />
      <div className={AFTER_PAGE_HEAD}>
        <TransactionTable period={periodOn ? filter : undefined} />
      </div>
    </div>
  );
}

export function TransactionsPage() {
  return (
    <Suspense>
      <TransactionsScreen />
    </Suspense>
  );
}
