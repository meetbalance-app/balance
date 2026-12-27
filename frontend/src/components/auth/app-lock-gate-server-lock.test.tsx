/**
 * THE SERVER HOLDS THE APP LOCK TOO (#2270).
 *
 * The lock lived in this browser alone, so the open session still answered the API under a locked
 * screen. Now the gate tells the server every time the lock comes down (`POST /auth/app-lock`), and
 * a session the server holds locked answers 423 with `X-App-Locked`: the gate then draws the lock,
 * whatever this browser's storage says, and only a passkey of the account (or signing out) opens it.
 *
 * The real gate, the real lock module and the real API client run here; the server's answers are a
 * stubbed `fetch`, and the passkey sheet is stood in for.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { browserSupportsWebAuthn, startAuthentication } from "@simplewebauthn/browser";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, authApi } from "@/lib/api";
import { I18nProvider } from "@/lib/i18n/context";
import { isAppLockedByServer, setAppLockSessionUnlocked } from "@/lib/security/app-lock";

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

function Accounts() {
  const rows = useQuery({
    queryKey: ["accounts"],
    queryFn: () => api.accounts.list(),
    retry: false,
  });
  return (
    <p data-testid="accounts">{rows.isError ? "refused" : rows.data ? "listed" : "loading"}</p>
  );
}

function renderGate() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider>
        <AppLockGate>
          <Accounts />
        </AppLockGate>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

function lockOn() {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred-phone");
}

function serverAnswers(locked: { value: boolean }) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
    locked.value
      ? new Response(
          JSON.stringify({ detail: { code: "auth.app_locked", message: "The app is locked." } }),
          { status: 423, headers: { "Content-Type": "application/json", "X-App-Locked": "1" } },
        )
      : new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } }),
  );
}

function passkeyAnswers() {
  vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
    challenge_id: "c-2270",
    options: { challenge: "abc", rpId: "balance.internal" },
  });
  vi.mocked(startAuthentication).mockResolvedValue({ id: "cred-laptop" } as never);
  vi.mocked(authApi.webauthnAuthenticateVerify).mockResolvedValue({
    verified: true,
    credential_id: "cred-laptop",
  } as never);
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  // An unlock written ends the server's mark a test before may have left; then the tab is locked.
  setAppLockSessionUnlocked(true);
  setAppLockSessionUnlocked(false);
  vi.clearAllMocks();
  vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the gate tells the server when the lock comes down", () => {
  it("locks the session on the server in the first render that is locked", async () => {
    lockOn();
    renderGate();
    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    await waitFor(() => expect(authApi.lockApp).toHaveBeenCalledTimes(1));
  });

  it("asks nothing of the server while the lock is off or open", async () => {
    serverAnswers({ value: false });
    renderGate();
    await waitFor(() => expect(screen.getByTestId("accounts")).toHaveTextContent("listed"));
    expect(authApi.lockApp).not.toHaveBeenCalled();
  });
});

describe("a session the server holds locked", () => {
  it("draws the lock over an open app though this browser reads the lock as off", async () => {
    const locked = { value: true };
    serverAnswers(locked);
    passkeyAnswers();
    renderGate();

    expect(await screen.findByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.getByTestId("accounts")).not.toBeVisible();
    expect(isAppLockedByServer()).toBe(true);

    // The unlock asks for a passkey of the account, with no hint, and writes no lock state here.
    locked.value = false;
    fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));
    await waitFor(() => expect(screen.getByTestId("accounts")).toHaveTextContent("listed"));
    expect(authApi.webauthnAuthenticateOptions).toHaveBeenCalledWith(null);
    expect(startAuthentication).toHaveBeenCalledTimes(1);
    expect(isAppLockedByServer()).toBe(false);
    expect(window.localStorage.getItem("balance.app-lock.v1.enabled")).toBeNull();
  });

  it("stays shut when the passkey sheet is cancelled", async () => {
    serverAnswers({ value: true });
    vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
      challenge_id: "c-2270",
      options: { challenge: "abc", rpId: "balance.internal" },
    });
    vi.mocked(startAuthentication).mockRejectedValue(
      Object.assign(new Error("cancelled"), { name: "NotAllowedError" }),
    );
    renderGate();

    fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));
    await waitFor(() => expect(startAuthentication).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.getByTestId("accounts")).not.toBeVisible();
  });
});

describe("the server lock is not left to one call", () => {
  it("tries again until the server confirms it, and at once when the browser is back online", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      lockOn();
      vi.mocked(authApi.lockApp)
        .mockRejectedValueOnce(new TypeError("offline"))
        .mockRejectedValueOnce(new TypeError("offline"))
        .mockResolvedValue(undefined);
      renderGate();
      await act(async () => {});
      expect(authApi.lockApp).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000);
      });
      expect(authApi.lockApp).toHaveBeenCalledTimes(2);

      await act(async () => {
        window.dispatchEvent(new Event("online"));
      });
      expect(authApi.lockApp).toHaveBeenCalledTimes(3);

      // Confirmed: no more calls, whatever comes.
      await act(async () => {
        window.dispatchEvent(new Event("online"));
        await vi.advanceTimersByTimeAsync(60_000);
      });
      expect(authApi.lockApp).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it("locks a tab hidden past the lock's minutes while it is still hidden", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    let hidden = false;
    vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
    try {
      lockOn();
      setAppLockSessionUnlocked(true);
      serverAnswers({ value: false });
      renderGate();
      expect(screen.queryByRole("heading", { name: "App locked" })).toBeNull();

      hidden = true;
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
        await vi.advanceTimersByTimeAsync(5 * 60_000 - 1);
      });
      expect(authApi.lockApp).not.toHaveBeenCalled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
      });
      expect(authApi.lockApp).toHaveBeenCalledTimes(1);
      expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
