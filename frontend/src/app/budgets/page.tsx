import type { Metadata } from "next";
import { BudgetsScreen } from "@/components/budgets/budgets-screen";

export const metadata: Metadata = { title: "Budgets — Balance" };

export default function BudgetsRoute() {
  return <BudgetsScreen />;
}
