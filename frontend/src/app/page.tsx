import { Suspense } from "react";
import { DashboardPageLazy } from "@/components/dashboard/dashboard-page-lazy";

export default function Home() {
  return (
    <Suspense>
      <DashboardPageLazy />
    </Suspense>
  );
}
