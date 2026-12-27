import type { Metadata } from "next";
import { InsightsBuilder } from "@/components/insights/insights-builder";

export const metadata: Metadata = { title: "Balance — Report builder" };

export default async function Page({
  searchParams,
}: {
  // Next 15: searchParams is async.
  searchParams?: Promise<{ view?: string; from?: string; to?: string }>;
}) {
  const params = await searchParams;
  // Insights' *Archief* opens the builder's archive (her brief §11); anything else, the builder.
  // An old /reports?tab=builder&from=…&to=… keeps its period through the redirect (the query rides).
  return (
    <InsightsBuilder
      view={params?.view === "archive" ? "archive" : "builder"}
      from={params?.from}
      to={params?.to}
    />
  );
}
