import { Suspense } from "react";

import { HelpScreen } from "@/components/help/help-screen";

export const metadata = { title: "Help — Balance" };

export default function HelpRoute() {
  // `HelpScreen` reads `?p=` through `useSearchParams`, which opts the tree into client
  // rendering — the same boundary the transactions route uses for the same reason.
  return (
    <Suspense>
      <HelpScreen />
    </Suspense>
  );
}
