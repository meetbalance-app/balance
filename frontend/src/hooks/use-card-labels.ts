"use client";

import { useMemo } from "react";
import { useT } from "@/lib/i18n/context";
import type { CardId } from "@/hooks/use-dashboard-config";

/**
 * The display name of every dashboard card, in one place.
 *
 * It lived inside the customise modal, which was the only surface that needed it — until R6b
 * asked the drag handle to say WHICH card it is moving. Two copies of this map is two chances
 * for a card to be renamed in one list and not the other, and the one that drifts is the one
 * nobody looks at (a screen-reader label).
 */
export function useCardLabels(): Record<CardId, string> {
  const t = useT();
  return useMemo(
    () => ({
      /* Each of these four names ONE card now, and three of them already had a name: the card's
         own title. `cardKpi` ("KPI overview") and `cardCashflow` ("Cash flow & spending") were
         labels for a pair, and a label for a pair is what a switch over a pair needs. Both are
         gone. */
      net_worth: t("kpi.netWorth"),
      kpi_bar: t("dashboard.customize.cardKpiBar"),
      safe_to_spend: t("safeToSpend.title"),
      cashflow: t("moneyFlow.title"),
      spend_pulse: t("spendPulse.title"),
      budget: t("dashboard.customize.cardBudget"),
      income_sources: t("dashboard.customize.cardIncomeSources"),
      forecast: t("dashboard.customize.cardForecast"),
      goals: t("dashboard.customize.cardGoals"),
      currency: t("dashboard.customize.cardCurrency"),
      income_trend: t("dashboard.customize.cardIncomeTrend"),
      subscriptions: t("dashboard.customize.cardSubscriptions"),
      category_trend: t("dashboard.customize.cardCategoryTrend"),
      investments: t("dashboard.customize.cardInvestments"),
      transactions: t("dashboard.customize.cardTransactions"),
    }),
    [t],
  );
}
