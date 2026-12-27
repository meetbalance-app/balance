import type { Metadata } from "next";
import { InsightsPage } from "@/components/insights/insights-page";

export const metadata: Metadata = { title: "Balance — Insights" };

/** The three comparisons `?cmp=` may name; anything else is left to the page's default. */
const COMPARE_MODES = ["prev", "yoy", "norm"] as const;

export default async function Page({
  searchParams,
}: {
  // Next 15: searchParams is async.
  searchParams?: Promise<{ m?: string; cmp?: string }>;
}) {
  const params = await searchParams;
  const compare = COMPARE_MODES.find((mode) => mode === params?.cmp);
  return <InsightsPage initialMonth={params?.m} initialCompare={compare} />;
}
