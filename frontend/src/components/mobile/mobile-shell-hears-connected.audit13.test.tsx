/**
 * audit13 MOB: the phone app does not hear a finished bank link.
 *
 * public/connected.html (the bank's return page) posts `{type: "connected"}` on the BroadcastChannel
 * "balance-connect" and sets `balance_connect_done`, and tells the reader "open Balance from your home
 * screen - the app will automatically detect the new connection". The listeners are in DashboardPage
 * (dashboard-page.tsx:659-737: invalidate sync-status, accounts, sync-sessions and show "Account
 * connected") and in the open connect dialog. Under the phone shell "/" renders MobileDashboard and
 * throws DashboardPage away (mobile-shell.tsx:108-140), no phone screen listens (grep BroadcastChannel
 * components/mobile: none), and focus refetch is off app-wide (providers.tsx:32).
 */
import { describe, it, expect, vi } from "vitest";
import { renderWithI18n, screen } from "@/test/render";

const pathnameRef = { current: "/" };
const searchRef = { current: new URLSearchParams() };
const replace = vi.fn();

vi.mock("next/navigation", () => ({
  usePathname: () => pathnameRef.current,
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => searchRef.current,
}));
// The shell imports through the `@/` alias, so the mocks must use the same specifier — a relative
// path intercepts nothing and every screen arrives as `undefined`.
vi.mock("@/components/mobile/mobile-header", () => ({ MobileHeader: () => <header /> }));
vi.mock("@/components/mobile/screens/mobile-dashboard", () => ({
  MobileDashboard: () => <div data-testid="dashboard" />,
}));
vi.mock("@/components/mobile/screens/mobile-transactions", () => ({
  MobileTransactions: () => <div data-testid="txns" />,
}));
vi.mock("@/components/mobile/screens/mobile-reports", () => ({
  MobileReports: () => <div data-testid="phone-reports" />,
}));
vi.mock("@/components/mobile/screens/mobile-settings", () => ({
  MobileSettings: () => <div data-testid="settings" />,
}));
vi.mock("@/components/mobile/screens/mobile-budgets", () => ({
  MobileBudgets: () => <div data-testid="phone-budgets" />,
}));
vi.mock("@/components/auth/app-lock-invitation", () => ({ AppLockInvitation: () => null }));
vi.mock("@/hooks/use-api", () => ({
  useAccounts: () => ({ data: [{ id: "acc_1", is_active: true }] }),
  useRefreshOnSyncComplete: () => {},
  // The dashboard and transactions tabs carry the receipt button, which the reports tab does not.
  useUploadReceipt: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

/* jsdom has no `Element.prototype.scrollTo`. Real browsers do, and the shell uses it both for the
   status-bar tap and for returning to the top on a route change, so the polyfill belongs here
   rather than an optional call in the component. */
if (!Element.prototype.scrollTo) {
  Element.prototype.scrollTo = function scrollTo() {};
}

import { MobileAppShell } from "./mobile-shell";
import { QueryClient, useQueryClient } from "@tanstack/react-query";
import { waitFor } from "@testing-library/react";
import { useEffect } from "react";
import en from "@/lib/i18n/messages/en.json";

/** The desktop dashboard's listener, reduced to its first line (dashboard-page.tsx:664-679). */
function DesktopListener() {
  const qc = useQueryClient();
  useEffect(() => {
    const bc = new BroadcastChannel("balance-connect");
    bc.onmessage = (e: MessageEvent<{ type: string }>) => {
      if (e.data.type === "connected") void qc.invalidateQueries({ queryKey: ["accounts"] });
    };
    return () => bc.close();
  }, [qc]);
  return null;
}

describe("audit13 MOB: the phone app hears a finished bank link", () => {
  it("control: the harness sees a listener that does what the desktop dashboard does", async () => {
    const invalidated = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    renderWithI18n(<DesktopListener />);
    const page = new BroadcastChannel("balance-connect");
    page.postMessage({ type: "connected", batch: false, remaining: null });
    page.close();
    await waitFor(() =>
      expect(
        invalidated.mock.calls.map((c) =>
          JSON.stringify((c[0] as { queryKey?: unknown })?.queryKey),
        ),
      ).toContain(JSON.stringify(["accounts"])),
    );
    invalidated.mockRestore();
  });

  it("refreshes the accounts and the bank links when the return page says connected", async () => {
    const invalidated = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    pathnameRef.current = "/";
    renderWithI18n(
      <MobileAppShell>
        <div data-testid="desktop-fallthrough" />
      </MobileAppShell>,
    );
    expect(screen.queryByTestId("desktop-fallthrough")).toBeNull();
    // What public/connected.html posts when the bank sends the reader back.
    const page = new BroadcastChannel("balance-connect");
    page.postMessage({ type: "connected", batch: false, remaining: null });
    page.close();
    await new Promise((r) => setTimeout(r, 100));
    const keys = invalidated.mock.calls.map((c) =>
      JSON.stringify((c[0] as { queryKey?: unknown })?.queryKey),
    );
    await waitFor(() =>
      expect(
        keys,
        `the return page said "connected"; on the phone nothing refreshed (invalidated: [${keys.join(", ")}]) and no ` +
          `"Account connected" - the desktop dashboard invalidates sync-status, accounts and sync-sessions here`,
      ).toContain(JSON.stringify(["accounts"])),
    );
    // And it says so, in the desktop's words.
    expect(await screen.findByRole("status")).toHaveTextContent(en.dashboard.accountConnected);
    invalidated.mockRestore();
  });
});
