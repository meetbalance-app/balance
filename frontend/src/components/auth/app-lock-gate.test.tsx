/**
 * The app lock's "sign out and use password" takes the previous owner's figures off the device
 * too (#1379).
 *
 * It signs out by calling `authApi.logout()` itself and reloading — deliberately, see the comment
 * in the component — so the purge the auth context's `logout()` runs never ran on this path: the
 * service worker's API cache and the persisted query cache outlived a sign-out whose reason is that
 * the person at the screen could not unlock it.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useLayoutEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/lib/i18n/context";

const logout = vi.fn(() => Promise.resolve());
const abortPendingReads = vi.fn();

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockedByServer: () => false,
  isAppLockSessionUnlocked: () => false,
  isAppLockSupported: () => true,
  markAppLockedByServer: vi.fn(),
  readAppLockState: () => ({ enabled: true, credentialId: "cred-1" }),
  requestAppLockNow: vi.fn(),
  setAppLockSessionUnlocked: vi.fn(),
  subscribeAppLockEvents: () => () => {},
  unlockWithAppLock: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    abortPendingReads: () => abortPendingReads(),
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      logout: () => logout(),
      lockApp: () => Promise.resolve(),
    },
  };
});

import { AppLockGate } from "./app-lock-gate";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the app lock's password fallback", () => {
  it("clears the worker's API cache and the query cache before it reloads", async () => {
    const stores = new Set(["balance-api-b1", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => stores.delete(name),
    });
    const client = new QueryClient();
    client.setQueryData(["accounts"], [{ id: "acc-1" }]);
    window.localStorage.setItem("balance-rq-cache", "{}");

    render(
      <QueryClientProvider client={client}>
        <I18nProvider>
          <AppLockGate>
            <p>{"dashboard"}</p>
          </AppLockGate>
        </I18nProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Lost access to your passkey?" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out and use password" }));

    await waitFor(() => expect(stores.has("balance-api-b1")).toBe(false));
    expect(logout).toHaveBeenCalledTimes(1);
    // Aborted before the sign-out, as in the auth context: a late answer refilled the cache (#1379).
    const [aborted] = abortPendingReads.mock.invocationCallOrder;
    const [signedOut] = logout.mock.invocationCallOrder;
    expect(aborted).toBeLessThan(signedOut ?? 0);
    // The shell stays: the login screen after the reload needs it offline.
    expect(stores.has("balance-static-b1")).toBe(true);
    expect(client.getQueryCache().getAll()).toHaveLength(0);
    expect(window.localStorage.getItem("balance-rq-cache")).toBeNull();
  });
});

describe("the lock before the first paint (#2022)", () => {
  it("covers the app in the first commit and draws nothing of it underneath (#2755)", () => {
    // A layout effect runs after the commit's DOM is written and before the browser paints it. The
    // probe used to commit, hidden, under the overlay; now no commit of it happens while locked.
    const seen: { overlay: boolean }[] = [];
    function Probe() {
      useLayoutEffect(() => {
        seen.push({ overlay: document.body.textContent?.includes("App locked") ?? false });
      }, []);
      return <p>{"dashboard"}</p>;
    }

    render(
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider>
          <AppLockGate>
            <Probe />
          </AppLockGate>
        </I18nProvider>
      </QueryClientProvider>,
    );

    expect(seen).toEqual([]);
    expect(screen.getByText("App locked")).toBeInTheDocument();
    expect(screen.queryByText("dashboard")).toBeNull();
  });
});
