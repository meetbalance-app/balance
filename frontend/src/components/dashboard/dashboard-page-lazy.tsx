"use client";

import dynamic from "next/dynamic";
import { preloadWhenSignedIn } from "@/lib/signed-in-chunks";

/* THE DASHBOARD IS FETCHED ONLY WHEN IT IS SHOWN. `page.tsx` is a server component, and a client
   component it imports statically is named in the page's payload, so the browser downloads and
   runs its JavaScript on every visit to `/` — the signed-out ones too, where the auth gate shows
   the sign-in form and never renders the page. Behind this client boundary the dashboard's chunk
   is requested only when the gate starts the signed-in preloads (`lib/signed-in-chunks.ts`). */
const loadDashboardPage = () =>
  import("@/components/dashboard/dashboard-page").then((m) => m.DashboardPage);
export const DashboardPageLazy = dynamic(loadDashboardPage);
preloadWhenSignedIn(loadDashboardPage);
