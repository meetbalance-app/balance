/**
 * A failed unlock never lowers the app lock (#1615).
 *
 * The owner deletes the phone's passkey from the laptop — what you do when the phone is lost. The
 * phone keeps its session, and its next tap on "Unlock with passkey" got a 400 from the options
 * ("No passkey registered for this account."), ran `disableAppLock()` and the gate stood aside over
 * the ledger. A refused assertion did the same. The real lock module runs here behind the real
 * gate; only the network and the browser's passkey sheet are stubbed.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { browserSupportsWebAuthn, startAuthentication } from "@simplewebauthn/browser";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, authApi } from "@/lib/api";
import { I18nProvider } from "@/lib/i18n/context";
import en from "@/lib/i18n/messages/en.json";
import {
  AppLockNoPasskeyError,
  readAppLockState,
  unlockWithAppLock,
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

const LOCK = { enabled: true, credentialId: "cred-phone", userId: null };
const NO_PASSKEY = new ApiError(400, "No passkey registered for this account.");

beforeEach(() => {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred-phone");
  window.sessionStorage.clear();
  vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
});

function renderGate() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider>
        <AppLockGate>
          <p>{"dashboard"}</p>
        </AppLockGate>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("the app lock once the account's last passkey is gone (#1615)", () => {
  it("stays shut and offers only signing out", async () => {
    vi.mocked(authApi.webauthnAuthenticateOptions).mockRejectedValue(NO_PASSKEY);
    renderGate();

    fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No passkey can unlock the app any longer.",
    );
    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.queryByText("dashboard")).toBeNull();
    expect(screen.getByRole("button", { name: "Sign out and use password" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unlock with passkey" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Lost access to your passkey?" })).toBeNull();
    expect(readAppLockState()).toEqual(LOCK);
  });

  it("tells the caller no passkey is left and leaves the lock as it was", async () => {
    vi.mocked(authApi.webauthnAuthenticateOptions).mockRejectedValue(NO_PASSKEY);

    await expect(unlockWithAppLock()).rejects.toBeInstanceOf(AppLockNoPasskeyError);
    expect(startAuthentication).not.toHaveBeenCalled();
    expect(readAppLockState()).toEqual(LOCK);
  });

  it("keeps the lock through a refused assertion, with the unlock still offered", async () => {
    vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
      challenge_id: "c-1615",
      options: { challenge: "abc", rpId: "balance.internal" },
    });
    vi.mocked(startAuthentication).mockResolvedValue({ id: "cred-phone" } as never);
    vi.mocked(authApi.webauthnAuthenticateVerify).mockRejectedValue(
      new ApiError(400, "Passkey authentication failed."),
    );
    renderGate();

    fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Passkey unlock failed.");
    expect(await screen.findByRole("button", { name: "Unlock with passkey" })).toBeEnabled();
    expect(screen.queryByText("dashboard")).toBeNull();
    expect(readAppLockState()).toEqual(LOCK);
  });
});

describe("the app lock on a braked address (#2166)", () => {
  it("says to wait rather than to try again or use the password, which wait too", async () => {
    vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
      challenge_id: "c-2166",
      options: { challenge: "abc", rpId: "balance.internal" },
    });
    vi.mocked(startAuthentication).mockResolvedValue({ id: "cred-phone" } as never);
    vi.mocked(authApi.webauthnAuthenticateVerify).mockRejectedValue(
      new ApiError(429, "Too many attempts. Max 10 per 60s."),
    );
    renderGate();

    fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(en.authAppLock.rateLimited);
    expect(alert).not.toHaveTextContent(en.authAppLock.unlockFailed);
    expect(readAppLockState()).toEqual(LOCK);
  });
});
