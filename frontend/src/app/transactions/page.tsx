import { Suspense } from "react";
import { TransactionsPage } from "@/components/dashboard/transactions-page";

export const metadata = { title: "Transactions — Balance" };

export default function TransactionsRoute() {
  return (
    <Suspense>
      <TransactionsPage />
    </Suspense>
  );
}
