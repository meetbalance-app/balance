/**
 * EVERY PASSKEY GOES ONLY WHEN THE READER CHOOSES IT (#1583).
 *
 * "Reset & try again" wiped every passkey of the account on the session alone, and a failed
 * registration did the same by itself. Measured on the section with the real step-up panel: a
 * failed enable deletes nothing, and a device that already holds a passkey is told so in a
 * sentence; "Reset & try again" opens the panel in its delete-all form, which names what goes, and
 * nothing is deleted until the password and the code are sent; after that the list is read again
 * and the add panel opens, which is the "try again". A passkey added, and every passkey deleted, are
 * followed by the offer to sign out the other devices, only when pressed (#2028, #2123).
 */
import { QueryClient } from "@tanstack/react-query";
import { WebAuthnError } from "@simplewebauthn/browser";
import { within } from "@testing-library/react";
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { WebAuthnCredentialRead } from "@/lib/types";

const register = vi.fn();
const deleteAll = vi.fn();

vi.mock("@/lib/security/app-lock", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/security/app-lock")>();
  return {
    isAppLockSupported: () => true,
    readAppLockState: () => ({ enabled: false, credentialId: null, userId: null }),
    subscribeAppLockEvents: () => () => {},
    requestAppLockNow: vi.fn(),
    unlockWithAppLock: vi.fn(),
    disableAppLock: vi.fn(),
    registerAppLockPasskey: (...args: unknown[]) => register(...args),
    deleteAllAppLockPasskeys: (...args: unknown[]) => deleteAll(...args),
    // The real one: which failure gets which sentence is what is measured here.
    isPasskeyAlreadyOnDevice: actual.isPasskeyAlreadyOnDevice,
  };
});

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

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

import { disableAppLock } from "@/lib/security/app-lock";
import { AppLockSection } from "./app-lock";

const PHONE: WebAuthnCredentialRead = {
  id: 1,
  credential_id: "cred_phone",
  device_type: "multi_device",
  backed_up: true,
  transports: ["internal"],
  created_at: "2026-09-01T09:12:00",
  last_used_at: null,
};

let deleteOne: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  deleteOne = vi.fn().mockResolvedValue(undefined);
  vi.mocked(useApi.usePasskeys).mockReturnValue({
    data: [PHONE],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.usePasskeys>);
  vi.mocked(useApi.useDeletePasskey).mockReturnValue({
    mutateAsync: deleteOne,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useDeletePasskey>);
});

/** Fill the open step-up panel's two fields and press its action. */
function sendStepUp(panel: HTMLElement, action: string) {
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: "pw-1583" },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), {
    target: { value: "123456" },
  });
  fireEvent.click(within(panel).getByRole("button", { name: action }));
}

async function failTheEnable() {
  fireEvent.click(screen.getByRole("button", { name: "Enable passkey lock" }));
  sendStepUp(await screen.findByRole("dialog", { name: "Add a passkey" }), "Enable passkey lock");
}

describe("the app lock section, when enabling fails (#1583)", () => {
  it("tells a device that already holds a passkey so, and deletes nothing", async () => {
    register.mockRejectedValueOnce(
      new WebAuthnError({
        message: "The authenticator was previously registered",
        code: "ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED",
        cause: new DOMException("known", "InvalidStateError"),
      }),
    );
    renderWithI18n(<AppLockSection />);

    await failTheEnable();

    expect(
      await screen.findByText(
        "This device already has a passkey for your account. Delete it under Settings → App lock, then add it again.",
      ),
    ).toBeInTheDocument();
    expect(deleteAll).not.toHaveBeenCalled();
    expect(deleteOne).not.toHaveBeenCalled();
  });

  it("deletes every passkey only behind the step-up, then opens the add panel again", async () => {
    register.mockRejectedValueOnce(new Error("verify refused"));
    deleteAll.mockResolvedValueOnce({ enabled: false, credentialId: null, userId: null });
    const invalidate = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    renderWithI18n(<AppLockSection />);

    await failTheEnable();
    await screen.findByText("Could not enable app lock. Please try again.");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add a passkey" })).toBeNull());
    expect(deleteAll).not.toHaveBeenCalled();

    // The explicit choice: a panel that says what goes, and nothing gone yet.
    fireEvent.click(screen.getByRole("button", { name: "Reset & try again" }));
    const panel = await screen.findByRole("dialog", { name: "Delete every passkey?" });
    expect(within(panel).getByText(/on all your other devices/)).toBeInTheDocument();
    expect(deleteAll).not.toHaveBeenCalled();

    // The step-up: the password and the code go with the request.
    sendStepUp(panel, "Delete all passkeys");
    await waitFor(() =>
      expect(deleteAll).toHaveBeenCalledWith({ currentPassword: "pw-1583", totpCode: "123456" }),
    );
    expect(await screen.findByText(/Every passkey is deleted/)).toBeInTheDocument();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["passkeys"] });
    expect(await screen.findByRole("dialog", { name: "Add a passkey" })).toBeInTheDocument();
    invalidate.mockRestore();
  });
});

describe("the app lock section, after a passkey is added or every one deleted (#2028)", () => {
  const offer = () => document.querySelector<HTMLElement>("[data-sign-out-offer]");

  it("offers to sign out the other devices once a passkey is added, and only when asked (#2123)", async () => {
    register.mockResolvedValueOnce({ enabled: true, credentialId: "cred_new", userId: "u1" });
    logoutOthers.mockResolvedValueOnce(undefined);
    renderWithI18n(<AppLockSection />);
    expect(offer()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Enable passkey lock" }));
    sendStepUp(await screen.findByRole("dialog", { name: "Add a passkey" }), "Enable passkey lock");
    await screen.findByText(/App lock is enabled on this device/);
    await waitFor(() => expect(offer()).not.toBeNull());
    expect(offer()).toHaveTextContent("your passkeys and API keys keep working");
    expect(logoutOthers).not.toHaveBeenCalled();

    fireEvent.click(within(offer()!).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer()!).findByRole("status")).toHaveTextContent(
      "Other devices are signed out.",
    );
    expect(logoutOthers).toHaveBeenCalledTimes(1);
    expect(logoutAll).not.toHaveBeenCalled();
    expect(logout).not.toHaveBeenCalled();
    // The passkey just added stays, and so does the lock it switched on here.
    expect(disableAppLock).not.toHaveBeenCalled();
  });

  it("offers it as well once every passkey is deleted", async () => {
    register.mockRejectedValueOnce(new Error("verify refused"));
    deleteAll.mockResolvedValueOnce({ enabled: false, credentialId: null, userId: null });
    renderWithI18n(<AppLockSection />);
    await failTheEnable();
    await screen.findByText("Could not enable app lock. Please try again.");
    expect(offer()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Reset & try again" }));
    sendStepUp(
      await screen.findByRole("dialog", { name: "Delete every passkey?" }),
      "Delete all passkeys",
    );
    expect(await screen.findByText(/Every passkey is deleted/)).toBeInTheDocument();
    await waitFor(() => expect(offer()).not.toBeNull());
    expect(logoutOthers).not.toHaveBeenCalled();
  });
});
