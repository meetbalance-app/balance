import { CardSkeleton } from "@/components/dashboard/card-states";
import { AFTER_PAGE_HEAD } from "@/components/ui/page-head";
import { cn } from "@/lib/utils";

/**
 * Envelopes while its route loads (#2197): the screen's own shape, the head, the top row of the
 * answer beside the gauges, and the board, so the step from the dashboard lands on a page at once.
 */
const CARD =
  "rounded-[14px] border border-border bg-[color:rgb(var(--c-card-bg))] px-[22px] py-[20px]";

export default function BudgetsLoading() {
  return (
    <div className="space-y-6 sm:space-y-7" data-testid="budgets-loading" aria-busy="true">
      <div>
        <div className="flex flex-col gap-[10px]" aria-hidden>
          <div className="skeleton h-[11px] w-[120px]" />
          <div className="skeleton h-[30px] w-[220px]" />
        </div>
        <div className={cn(AFTER_PAGE_HEAD, "grid gap-[14px] lg:grid-cols-[1.35fr_1fr]")}>
          <div className={CARD}>
            <CardSkeleton />
          </div>
          <div className={CARD}>
            <CardSkeleton />
          </div>
        </div>
      </div>
      <div className={CARD}>
        <CardSkeleton avatars />
      </div>
    </div>
  );
}
