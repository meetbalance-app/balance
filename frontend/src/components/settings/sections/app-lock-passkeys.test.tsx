/**
 * EVERY PASSKEY THE ACCOUNT HAS, ONE ROW EACH — #1084, the owner's decision of 20 September 2026
 * (B): the list carries what the model holds, no name column, delete per row.
 *
 * Three things are measured: the rows say device kind, added and last used, and the one whose
 * credential id this browser's lock state holds reads "this device"; deleting the own passkey
 * switches the lock off here (the lock must not outlive the only key that opens it); deleting
 * another one leaves the lock alone. And with no passkeys there is no list at all. A deleted passkey
 * is followed by the offer to sign out the other devices, only when pressed (#2028, #2123).
 */
import { renderWithI18n, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import type { WebAuthnCredentialRead } from "@/lib/types";

const lockState = { enabled: true, credentialId: "cred_laptop", userId: "u1" };
const disableAppLock = vi.fn(() => ({ enabled: false, credentialId: null, userId: null }));

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => lockState,
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  requestAppLockNow: vi.fn(),
  unlockWithAppLock: vi.fn(),
  disableAppLock: (...args: unknown[]) => disableAppLock(...(args as [])),
}));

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

/* The dialog answers yes: what is measured is what happens AFTER the reader confirmed. */
vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => () => Promise.resolve(true),
}));

import { AppLockSection } from "./app-lock";

const PHONE: WebAuthnCredentialRead = {
  id: 1,
  credential_id: "cred_phone",
  device_type: "multi_device",
  backed_up: true,
  transports: ["hybrid", "internal"],
  created_at: "2026-09-01T09:12:00",
  last_used_at: null,
};
const LAPTOP: WebAuthnCredentialRead = {
  id: 2,
  credential_id: "cred_laptop",
  device_type: "single_device",
  backed_up: false,
  transports: ["internal"],
  created_at: "2026-09-11T09:12:00",
  last_used_at: "2026-09-20T07:40:00",
};

let deleteMutate: ReturnType<typeof vi.fn>;

/* The step-up that deleting a passkey asks since #1759: the password and the current code. */
const STEP_UP = { currentPassword: "pw-1759", totpCode: "123456" };

async function stepUp() {
  await userEvent.type(await screen.findByLabelText("Current password"), STEP_UP.currentPassword);
  await userEvent.type(screen.getByLabelText("Verification code"), STEP_UP.totpCode);
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
}

function passkeys(rows: WebAuthnCredentialRead[]) {
  vi.mocked(useApi.usePasskeys).mockReturnValue({
    data: rows,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.usePasskeys>);
}

beforeEach(() => {
  vi.clearAllMocks();
  deleteMutate = vi.fn().mockResolvedValue(undefined);
  vi.mocked(useApi.useDeletePasskey).mockReturnValue({
    mutateAsync: deleteMutate,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useDeletePasskey>);
});

describe("the passkey list under the app lock", () => {
  it("lists what the model holds, and marks the row this browser unlocks with", () => {
    passkeys([PHONE, LAPTOP]);
    renderWithI18n(<AppLockSection />);
    const rows = document.querySelectorAll("[data-passkey-row]");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain("On several devices");
    /* The transports are the authenticator's word, not the reader's: not in the row (#1084). */
    expect(rows[0]!.textContent).not.toContain("hybrid");
    expect(rows[0]!.textContent).toContain("Never");
    expect(rows[0]!.getAttribute("data-passkey-row")).toBe("");
    expect(rows[1]!.textContent).toContain("Only on this device");
    expect(rows[1]!.textContent).toContain("this device");
    expect(rows[1]!.getAttribute("data-passkey-row")).toBe("this-device");
  });

  it("deleting the passkey this browser unlocks with switches the lock off here", async () => {
    passkeys([PHONE, LAPTOP]);
    renderWithI18n(<AppLockSection />);
    const own = document.querySelector('[data-passkey-row="this-device"]')!;
    await userEvent.click(own.querySelector("button")!);
    await stepUp();
    await waitFor(() => expect(deleteMutate).toHaveBeenCalledWith({ id: 2, ...STEP_UP }));
    expect(disableAppLock).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Passkey deleted.")).toBeInTheDocument();
  });

  it("deleting another device's passkey leaves this browser's lock alone", async () => {
    passkeys([PHONE, LAPTOP]);
    renderWithI18n(<AppLockSection />);
    const other = document.querySelector('[data-passkey-row=""]')!;
    await userEvent.click(other.querySelector("button")!);
    await stepUp();
    await waitFor(() => expect(deleteMutate).toHaveBeenCalledWith({ id: 1, ...STEP_UP }));
    expect(disableAppLock).not.toHaveBeenCalled();
  });

  it("asks the password and the code before a passkey goes, and keeps asking on a refusal (#1759)", async () => {
    deleteMutate.mockRejectedValue(
      new ApiError(401, "Password or authenticator code is incorrect."),
    );
    passkeys([PHONE, LAPTOP]);
    renderWithI18n(<AppLockSection />);
    const own = document.querySelector('[data-passkey-row="this-device"]')!;
    await userEvent.click(own.querySelector("button")!);
    expect(deleteMutate).not.toHaveBeenCalled();
    await stepUp();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect. A code works once",
    );
    expect(screen.getByLabelText("Verification code")).toHaveValue("");
    expect(disableAppLock).not.toHaveBeenCalled();
  });

  it("offers to sign out the other devices once a passkey is deleted, and only when asked (#2123)", async () => {
    logoutOthers.mockResolvedValue(undefined);
    passkeys([PHONE, LAPTOP]);
    renderWithI18n(<AppLockSection />);
    expect(document.querySelector("[data-sign-out-offer]")).toBeNull();
    const other = document.querySelector('[data-passkey-row=""]')!;
    await userEvent.click(other.querySelector("button")!);
    await stepUp();
    await waitFor(() => expect(deleteMutate).toHaveBeenCalledWith({ id: 1, ...STEP_UP }));

    const offer = await waitFor(() => {
      const found = document.querySelector<HTMLElement>("[data-sign-out-offer]");
      expect(found).not.toBeNull();
      return found!;
    });
    expect(offer).toHaveTextContent("Other devices stay signed in");
    expect(logoutOthers).not.toHaveBeenCalled();

    await userEvent.click(within(offer).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer).findByRole("status")).toHaveTextContent(
      "Other devices are signed out.",
    );
    expect(logoutOthers).toHaveBeenCalledTimes(1);
    expect(logoutAll).not.toHaveBeenCalled();
    expect(logout).not.toHaveBeenCalled();
  });

  it("draws no list while there is nothing to list", () => {
    passkeys([]);
    renderWithI18n(<AppLockSection />);
    expect(document.querySelector("[data-passkeys]")).toBeNull();
  });

  it("says nothing under a passkey whose authenticator reported no device kind", () => {
    passkeys([{ ...LAPTOP, device_type: null, backed_up: false }]);
    renderWithI18n(<AppLockSection />);
    const row = document.querySelector("[data-passkey-row]")!;
    expect(row.textContent).not.toContain("On several devices");
    expect(row.textContent).not.toContain("Only on this device");
    expect(row.textContent).toContain("Passkey");
  });
});
