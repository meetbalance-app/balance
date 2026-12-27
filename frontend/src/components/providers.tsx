"use client";

import { QueryClient, keepPreviousData } from "@tanstack/react-query";
import type { Query } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { createSyncStoragePersister } from "@tanstack/query-sync-storage-persister";
import { useState } from "react";
import { ThemeProvider } from "next-themes";
import { I18nProvider } from "@/lib/i18n/context";
import { AuthProvider } from "@/lib/auth/context";
import { retryRead } from "@/lib/read-deadline";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ReaderPreferenceSync } from "@/components/reader-preference-sync";
import { InstallationRegionSync } from "@/components/installation-region-sync";
import { UndoToastProvider } from "@/components/ui/undo-toast";
import { ThemeColorMeta } from "@/components/pwa/theme-color-meta";

const ONE_DAY = 24 * 60 * 60 * 1000;

export function Providers({ children, nonce }: { children: React.ReactNode; nonce?: string }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60_000,
            // Once more after any failure, a read that ran out its deadline included (#2087).
            retry: retryRead,
            // Per-hook staleTime + the explicit refetchIntervals on alerts/insights/version already
            // keep data fresh; the v5 default (true) otherwise refetches every query in a burst on
            // each tab refocus.
            refetchOnWindowFocus: false,
            // Keep the previous data on screen while a new query (e.g. a month/period switch)
            // loads, instead of flashing every widget back to skeletons.
            placeholderData: keepPreviousData,
            // Retain inactive query data long enough for the localStorage persister to snapshot it
            // (default gcTime is 5 min, which would evict before the cache is persisted).
            gcTime: ONE_DAY,
          },
        },
      }),
  );

  // Persist the query cache to localStorage so a cold start (full reload) paints the dashboard
  // INSTANTLY from the last-known data, then revalidates in the background — instead of showing
  // skeletons while the first fetch round-trips. The SW already caches the API responses, so this
  // adds no new class of on-device exposure; a new build (NEXT_BUILD_ID buster) clears it.
  const [persister] = useState(() =>
    createSyncStoragePersister({
      storage: typeof window !== "undefined" ? window.localStorage : undefined,
      key: "balance-rq-cache",
    }),
  );

  return (
    <PersistQueryClientProvider
      client={queryClient}
      persistOptions={{
        persister,
        maxAge: ONE_DAY,
        buster: process.env.NEXT_BUILD_ID,
        dehydrateOptions: {
          // No mutation is persisted, a paused one included (the default keeps those): an entry made
          // offline holds its amount and description, and clearing the mutation cache on sign-out
          // announces each removal before it empties the list, so the snapshot taken then still
          // held the entry and was saved a second after the stored copy was removed. Nothing here
          // resumes a stored mutation either: no `setMutationDefaults` gives it a function to run.
          shouldDehydrateMutation: () => false,
          shouldDehydrateQuery: (query: Query) => {
            if (query.state.status !== "success") return false;
            const [k0, k1] = query.queryKey as [string?, string?];
            // Don't persist the huge full-transaction-history cache (up to ~12k rows) or volatile
            // operator data (system health/logs/version) — keep localStorage small + fresh.
            if (k0 === "transactions" && k1 === "all") return false;
            if (k0 === "system") return false;
            return true;
          },
        },
      }}
    >
      <ThemeProvider
        attribute="class"
        defaultTheme="system"
        enableSystem
        storageKey="balance-theme"
        nonce={nonce}
      >
        <ThemeColorMeta />
        <I18nProvider>
          <AuthProvider>
            <ReaderPreferenceSync />
            <InstallationRegionSync />
            <ConfirmProvider>
              <UndoToastProvider>{children}</UndoToastProvider>
            </ConfirmProvider>
          </AuthProvider>
        </I18nProvider>
      </ThemeProvider>
    </PersistQueryClientProvider>
  );
}
