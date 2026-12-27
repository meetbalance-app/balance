/**
 * WHAT IS UNDER THE APP LOCK, AND WHAT A STORAGE ERROR DOES TO IT (#2755).
 *
 * The gate made the app transparent and aria-hidden and left it mounted, so the ledger stood in the
 * DOM behind the overlay and its queries kept fetching, against the help's "before Balance draws
 * anything". And a read of the lock's state that threw counted as "off": one storage error and the
 * ledger showed with no passkey asked.
 *
 * The real gate and the real lock module run here; only the server (`authApi`) and the browser's
 * passkey sheet are stood in for. The ledger is a component that reads through React Query, so a
 * fetch is counted where the app would make one.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { browserSupportsWebAuthn, startAuthentication } from "@simplewebauthn/browser";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { authApi } from "@/lib/api";
import { I18nProvider } from "@/lib/i18n/context";
import {
  readAppLockState,
  requestAppLockNow,
  setAppLockSessionUnlocked,
} from "@/lib/security/app-lock";

vi.mock("@simplewebauthn/browser", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@simplewebauthn/browser")>();
  return { ...actual, startAuthentication: vi.fn(), browserSupportsWebAuthn: vi.fn() };
});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      lockApp: vi.fn().mockResolvedValue(undefined),
      webauthnAuthenticateOptions: vi.fn(),
      webauthnAuthenticateVerify: vi.fn(),
    },
  };
});

import { AppLockGate } from "./app-lock-gate";

const fetchLedger = vi.fn(async () => ["Rent"]);

/** The ledger: a query the app would fetch, and a draft only this mounted component holds. */
function Ledger() {
  const rows = useQuery({ queryKey: ["ledger"], queryFn: fetchLedger });
  const [draft, setDraft] = useState("");
  return (
    <div data-testid="ledger">
      <p>{rows.data?.join(", ") ?? "loading"}</p>
      <input aria-label="Draft" value={draft} onChange={(e) => setDraft(e.target.value)} />
    </div>
  );
}

function renderGate(client = new QueryClient()) {
  render(
    <QueryClientProvider client={client}>
      <I18nProvider>
        <AppLockGate>
          <Ledger />
        </AppLockGate>
      </I18nProvider>
    </QueryClientProvider>,
  );
  return client;
}

function lockOn() {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred-phone");
}

function passkeyAnswers(id = "cred-phone") {
  vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
    challenge_id: "c-2755",
    options: { challenge: "abc", rpId: "balance.internal" },
  });
  vi.mocked(startAuthentication).mockResolvedValue({ id } as never);
  vi.mocked(authApi.webauthnAuthenticateVerify).mockResolvedValue({
    verified: true,
    credential_id: id,
  } as never);
}

async function unlock() {
  fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Unlock with passkey" })).toBeNull(),
  );
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  setAppLockSessionUnlocked(false);
  vi.clearAllMocks();
  vi.mocked(authApi.webauthnAuthenticateOptions).mockReset();
  vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("a locked app has nothing under the lock (#2755)", () => {
  it("draws no element of the ledger and fires none of its queries", async () => {
    lockOn();
    renderGate();

    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.queryByTestId("ledger")).toBeNull();
    // Long enough for a mounted query to have started its fetch.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(fetchLedger).not.toHaveBeenCalled();
  });

  it("draws the ledger and fetches it once unlocked", async () => {
    lockOn();
    passkeyAnswers();
    renderGate();

    await unlock();

    expect(await screen.findByText("Rent")).toBeVisible();
    expect(fetchLedger).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("ledger").closest("[inert]")).toBeNull();
  });
});

describe("a lock that comes down over the open app (#2755, #2028)", () => {
  it("hides the ledger, stops its queries, and gives it back as it was", async () => {
    lockOn();
    window.sessionStorage.setItem("balance.app-lock.v1.session-unlocked", "1");
    passkeyAnswers();
    const client = renderGate();
    expect(await screen.findByText("Rent")).toBeVisible();
    fireEvent.change(screen.getByLabelText("Draft"), { target: { value: "half a note" } });
    expect(fetchLedger).toHaveBeenCalledTimes(1);

    act(() => requestAppLockNow());

    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.getByTestId("ledger")).not.toBeVisible();
    expect(screen.getByTestId("ledger").closest("[inert]")).not.toBeNull();
    // What would refetch every observed query does not reach the hidden ledger.
    await act(async () => {
      await client.invalidateQueries();
    });
    expect(fetchLedger).toHaveBeenCalledTimes(1);

    await unlock();

    expect(screen.getByTestId("ledger")).toBeVisible();
    expect(screen.getByTestId("ledger").closest("[inert]")).toBeNull();
    expect(screen.getByLabelText("Draft")).toHaveValue("half a note");
    // The query stood stale under the lock; the unlock observes it again and it refetches.
    await waitFor(() => expect(fetchLedger).toHaveBeenCalledTimes(2));
  });
});

describe("Lock now in a tab that read the lock as off (#2755)", () => {
  it("draws the lock screen over the hidden app, not a blank page", async () => {
    renderGate();
    expect(await screen.findByText("Rent")).toBeVisible();

    // Another tab switched the lock on; this one only hears "Lock now".
    lockOn();
    act(() => requestAppLockNow());

    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unlock with passkey" })).toBeInTheDocument();
    expect(screen.getByTestId("ledger")).not.toBeVisible();
  });
});

describe("a lock whose state cannot be read stays shut (#2755)", () => {
  /** The browser refuses this origin's storage for the lock's keys, as a blocked store does. */
  function storageThrows() {
    const getItem = Storage.prototype.getItem;
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
      if (key.startsWith("balance.app-lock.v1.")) {
        throw new DOMException("The operation is insecure.", "SecurityError");
      }
      return getItem.call(this, key);
    });
  }

  it("shows the lock, never the ledger", async () => {
    storageThrows();
    renderGate();

    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.queryByTestId("ledger")).toBeNull();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(fetchLedger).not.toHaveBeenCalled();
  });

  it("opens only to a passkey of the account, and leaves the stored state alone", async () => {
    storageThrows();
    passkeyAnswers("cred-other");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderGate();

    await unlock();

    // No credential to hint: the server names every passkey of the account, and one is asked for.
    expect(authApi.webauthnAuthenticateOptions).toHaveBeenCalledWith(null);
    expect(startAuthentication).toHaveBeenCalled();
    expect(await screen.findByText("Rent")).toBeVisible();
    // The passkey that answered is not written as this browser's lock: it was never read as on.
    expect(setItem).not.toHaveBeenCalledWith(
      "balance.app-lock.v1.credential-id",
      expect.anything(),
    );
    expect(readAppLockState().unreadable).toBe(true);
  });

  it("lets a password sign-in in this tab through, though storage cannot hold its unlock", () => {
    storageThrows();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
    // What the login form does after the password and the code (the way out of a lock no passkey
    // opens): without a copy in memory, the gate locked again and the reader went round in a loop.
    setAppLockSessionUnlocked(true);
    renderGate();

    expect(screen.queryByRole("heading", { name: "App locked" })).toBeNull();
    expect(screen.getByTestId("ledger")).toBeInTheDocument();
  });
});
