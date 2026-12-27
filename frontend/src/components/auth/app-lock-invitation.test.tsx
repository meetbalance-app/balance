/**
 * THE PASSKEY INVITATION REACHES A PHONE — #765 §2, the owner's decision of 20 September 2026.
 *
 * Measured: on a narrow viewport with passkeys supported and no lock on, the card appears after
 * its 1100ms; "No" writes the asked-once preference and the card leaves; a browser that was
 * already asked never sees it; and the phone shell renders it on the dashboard route, which is
 * the whole repair — the desktop page's ≤1024px test never reached a phone. A passkey added here is
 * followed by the offer to sign out the other devices, which signs out only when pressed (#2028)
 * and keeps this device, its passkey and its lock (#2123).
 */
import { act } from "react";
import { within } from "@testing-library/react";
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const lock = { supported: true, enabled: false };
const writePreference = vi.fn(async () => true);
const disableLock = vi.fn();

vi.mock("@/lib/security/app-lock", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/security/app-lock")>();
  return {
    isAppLockSupported: () => lock.supported,
    readAppLockState: () => ({ enabled: lock.enabled, credentialId: lock.enabled ? "c" : null }),
    registerAppLockPasskey: vi.fn(),
    disableAppLock: () => disableLock(),
    // The real one (#1583): which failure gets which sentence is the card's to get right.
    isPasskeyAlreadyOnDevice: actual.isPasskeyAlreadyOnDevice,
  };
});
vi.mock("@/lib/reader-prefs", () => ({
  writePreference: (...args: unknown[]) => writePreference(...(args as [])),
}));

const logoutAll = vi.fn();
const logoutOthers = vi.fn();
const logout = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { authApi: Record<string, unknown> };
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      logoutAll: (...args: unknown[]) => logoutAll(...args),
      logoutOthers: () => logoutOthers(),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ logout }) }));

/* Settings → System's answer, read before the card shows (#2083). */
let connection: { data: unknown; isLoading: boolean } = { data: undefined, isLoading: false };
vi.mock("@/hooks/use-api", () => ({ useSystemConnection: () => connection }));

import { registerAppLockPasskey } from "@/lib/security/app-lock";
import { AppLockInvitation } from "./app-lock-invitation";

beforeEach(() => {
  vi.useFakeTimers();
  connection = { data: undefined, isLoading: false };
  lock.supported = true;
  lock.enabled = false;
  disableLock.mockReset();
  window.localStorage.clear();
  window.matchMedia = ((query: string) => ({
    matches: query === "(max-width: 1024px)",
    media: query,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    onchange: null,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

const card = () => document.querySelector("[data-app-lock-invitation]");

describe("the passkey invitation", () => {
  it("appears after its pause on a narrow screen that can do passkeys and has no lock", () => {
    renderWithI18n(<AppLockInvitation />);
    expect(card()).toBeNull();
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(card()).not.toBeNull();
    expect(screen.getByText("No")).toBeInTheDocument();
  });

  it("never appears on the box's own address behind a proxy (#2083)", () => {
    connection = { data: { reach: "proxy", passkey_notice: "past_the_proxy" }, isLoading: false };
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(card()).toBeNull();
    expect(screen.queryByRole("button", { name: /enable passkey lock/i })).toBeNull();
  });

  it("waits for that answer, and appears through the proxy", () => {
    connection = { data: undefined, isLoading: true };
    const view = renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(card()).toBeNull();
    connection = { data: { reach: "proxy", passkey_notice: null }, isLoading: false };
    view.rerender(<AppLockInvitation />);
    expect(card()).not.toBeNull();
  });

  it("asks once: No writes the preference and the card leaves", () => {
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    act(() => {
      screen.getByText("No").click();
    });
    expect(card()).toBeNull();
    expect(writePreference).toHaveBeenCalledWith("app-lock-onboarding", "1");
  });

  it("never returns to a browser that was already asked, or that has the lock on", () => {
    window.localStorage.setItem("balance.app-lock-onboarding.v1", "1");
    const asked = renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(card()).toBeNull();
    asked.unmount();

    window.localStorage.clear();
    lock.enabled = true;
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(card()).toBeNull();
  });

  it("asks for the password and the code before a passkey is added, and Cancel leaves the card (#1353)", () => {
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    act(() => {
      screen.getByRole("button", { name: /enable passkey lock/i }).click();
    });
    expect(screen.getByLabelText(/current password/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/verification code/i)).toBeInTheDocument();
    expect(registerAppLockPasskey).not.toHaveBeenCalled();

    act(() => {
      screen.getByRole("button", { name: /cancel/i }).click();
    });
    expect(screen.queryByLabelText(/current password/i)).toBeNull();
    expect(card()).not.toBeNull();
    expect(writePreference).not.toHaveBeenCalled();
  });

  it("tells a device that already holds a passkey so (#1583)", async () => {
    vi.mocked(registerAppLockPasskey).mockRejectedValueOnce(
      new DOMException("known", "InvalidStateError"),
    );
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    // The card is up; what follows is promises, and the real clock lets the queries wait for them.
    vi.useRealTimers();

    fireEvent.click(screen.getByRole("button", { name: /enable passkey lock/i }));
    fireEvent.change(screen.getByLabelText(/current password/i), { target: { value: "pw-1583" } });
    fireEvent.change(screen.getByLabelText(/verification code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getAllByRole("button", { name: /enable passkey lock/i }).at(-1)!);

    expect(
      await screen.findByText(/This device already has a passkey for your account/),
    ).toBeInTheDocument();
  });

  it("offers to sign out the other devices once a passkey is added, and only when asked (#2123)", async () => {
    vi.mocked(registerAppLockPasskey).mockResolvedValueOnce({
      enabled: true,
      credentialId: "c",
      userId: "u1",
    });
    logoutOthers.mockResolvedValueOnce(undefined);
    renderWithI18n(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    vi.useRealTimers();
    const offer = () => document.querySelector<HTMLElement>("[data-sign-out-offer]");

    fireEvent.click(screen.getByRole("button", { name: /enable passkey lock/i }));
    fireEvent.change(screen.getByLabelText(/current password/i), { target: { value: "pw-2028" } });
    fireEvent.change(screen.getByLabelText(/verification code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getAllByRole("button", { name: /enable passkey lock/i }).at(-1)!);
    await waitFor(() => expect(offer()).not.toBeNull());
    expect(offer()).toHaveTextContent("Other devices stay signed in");
    expect(logoutOthers).not.toHaveBeenCalled();

    fireEvent.click(within(offer()!).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer()!).findByRole("status")).toHaveTextContent(
      "Other devices are signed out.",
    );
    expect(logoutOthers).toHaveBeenCalledTimes(1);
    expect(logoutAll).not.toHaveBeenCalled();
    expect(logout).not.toHaveBeenCalled();
    // The passkey just added stays, and so does the lock it switched on.
    expect(disableLock).not.toHaveBeenCalled();
  });
});
