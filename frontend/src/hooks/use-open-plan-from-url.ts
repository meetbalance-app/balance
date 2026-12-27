"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";

/** The query the board's reference line sends a reader here with (#909): `/?plan=budgets`. */
const PLAN_PARAM = "plan";
const PLAN_BUDGETS = "budgets";

/**
 * Opens the Budgets dialog once when the URL asks for it, then takes the parameter out of the URL
 * so a reload does not reopen it. The dialog is owned by the Budgets card; this hook is the card's
 * one line, kept outside it so the behaviour has its own test and the money card gains no logic.
 */
export function useOpenPlanFromUrl(open: () => void): void {
  const searchParams = useSearchParams();
  const router = useRouter();
  useEffect(() => {
    if (searchParams.get(PLAN_PARAM) !== PLAN_BUDGETS) return;
    open();
    const next = new URLSearchParams(searchParams.toString());
    next.delete(PLAN_PARAM);
    const rest = next.toString();
    router.replace(rest ? `/?${rest}` : "/", { scroll: false });
    // `open` is a state setter or a stable callback; re-running on its identity would reopen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, router]);
}
