import type { Metadata } from "next";
import { Suspense } from "react";

import { CounterpartyPage } from "@/components/dashboard/counterparty-page";

export const metadata: Metadata = { title: "Counterparty — Balance" };

export default async function CounterpartyRoute({
  params,
}: {
  // Next 15: params is async.
  params: Promise<{ name: string }>;
}) {
  const { name } = await params;
  return (
    <Suspense>
      <CounterpartyPage name={decodeURIComponent(name)} />
    </Suspense>
  );
}
