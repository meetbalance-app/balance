/**
 * THE APP LOCK GATE KEEPS WHAT IT GUARDS MOUNTED WHEN THE LOCK SWITCHES (#2028).
 *
 * Adding a passkey switches this browser's lock on, and deleting the passkey it unlocks with
 * switches it off. The gate answered that switch with a different tree, a bare fragment against two
 * wrapping divs, so React remounted everything under it: the settings page, the phone shell, the
 * dashboard. The note and the offer to sign out the other devices that follow the change were gone
 * before the reader saw them, on every surface that offers it after a passkey change.
 *
 * Measured under the real gate, the real lock library and its events; only the server (`authApi`),
 * the browser's passkey sheet (`startRegistration`, `startAuthentication`) and the per-row delete
 * are stood in for. A passkey added locks the app at once, so the reader unlocks first, as in the
 * app, and then finds the note and the offer, which signs out only when pressed and never this
 * device (#2123).
 */
import { act, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";
import * as useApi from "@/hooks/use-api";
import type { WebAuthnCredentialRead } from "@/lib/types";

vi.mock("@simplewebauthn/browser", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@simplewebauthn/browser")>();
  return {
    ...actual,
    startRegistration: vi.fn(async () => ({ id: "cred_new", rawId: "cred_new", response: {} })),
    startAuthentication: vi.fn(async () => ({ id: "cred_new", rawId: "cred_new", response: {} })),
  };
});

const server = {
  registerOptions: vi.fn(),
  registerVerify: vi.fn(),
  authenticateOptions: vi.fn(),
  authenticateVerify: vi.fn(),
  logoutAll: vi.fn(),
  logoutOthers: vi.fn(),
};
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { authApi: Record<string, unknown> };
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      lockApp: vi.fn().mockResolvedValue(undefined),
      webauthnRegisterOptions: (...args: unknown[]) => server.registerOptions(...args),
      webauthnRegisterVerify: (...args: unknown[]) => server.registerVerify(...args),
      webauthnAuthenticateOptions: (...args: unknown[]) => server.authenticateOptions(...args),
      webauthnAuthenticateVerify: (...args: unknown[]) => server.authenticateVerify(...args),
      logoutAll: (...args: unknown[]) => server.logoutAll(...args),
      logoutOthers: () => server.logoutOthers(),
    },
  };
});

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

const logout = vi.fn();
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout, status: { demo_instance: false } }),
}));

const nav = { pathname: "/settings", params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

// The invitation's "asked once" preference is written to the server too; that is not measured here.
vi.mock("@/lib/reader-prefs", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, writePreference: vi.fn(async () => true) };
});

import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { MobileSettings } from "@/components/mobile/screens/mobile-settings";
import { AppLockSection } from "@/components/settings/sections/app-lock";
import { AppLockGate } from "./app-lock-gate";
import { AppLockInvitation } from "./app-lock-invitation";

/** The passkey this browser unlocks with. */
const OWN: WebAuthnCredentialRead = {
  id: 11,
  credential_id: "cred_here",
  device_type: "multi_device",
  backed_up: true,
  transports: ["internal"],
  created_at: "2026-09-01T08:00:00Z",
  last_used_at: "2026-09-23T08:00:00Z",
};

const STEP_UP = { currentPassword: "pw-2028", totpCode: "123456" };
const deleteOne = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
  answerFetches({ "/api/v1/region": NO_ANSWER });
  // jsdom has no WebAuthn; the library asks for this constructor before anything else.
  vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
  nav.pathname = "/settings";
  nav.params = new URLSearchParams();
  server.registerOptions.mockResolvedValue({ challenge_id: "reg-1", options: {} });
  server.registerVerify.mockResolvedValue({ verified: true, credential_id: "cred_new" });
  server.authenticateOptions.mockResolvedValue({ challenge_id: "auth-1", options: {} });
  server.authenticateVerify.mockResolvedValue({ verified: true, credential_id: "cred_new" });
  server.logoutAll.mockResolvedValue(undefined);
  server.logoutOthers.mockResolvedValue(undefined);
  logout.mockResolvedValue(undefined);
  deleteOne.mockResolvedValue(undefined);
  vi.mocked(useApi.usePasskeys).mockReturnValue({ data: [OWN], isLoading: false } as never);
  vi.mocked(useApi.useDeletePasskey).mockReturnValue({
    mutateAsync: deleteOne,
    isPending: false,
  } as never);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** This browser's lock is on and this tab is unlocked: the state a passkey deletion starts from. */
function lockOnAndUnlocked() {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred_here");
  window.sessionStorage.setItem("balance.app-lock.v1.session-unlocked", "1");
}

function renderUnderTheGate(ui: React.ReactElement) {
  return renderWithI18n(
    <ConfirmProvider>
      <AppLockGate>{ui}</AppLockGate>
    </ConfirmProvider>,
  );
}

const offer = () => document.querySelector<HTMLElement>("[data-sign-out-offer]");

/** The step-up panel whose password field is showing: fill its two fields and press its action. */
async function stepUp(title: string, action: string) {
  await waitFor(() => expect(screen.getByLabelText("Current password")).toBeInTheDocument());
  const panel = screen.getByRole("dialog", { name: title });
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: STEP_UP.currentPassword },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), {
    target: { value: STEP_UP.totpCode },
  });
  fireEvent.click(within(panel).getByRole("button", { name: action }));
}

/** A passkey added locks the app at once (#1353): the reader unlocks before reading on. */
async function addAPasskeyAndUnlock(enable: () => HTMLElement) {
  fireEvent.click(enable());
  await stepUp("Add a passkey", "Enable passkey lock");
  fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Unlock with passkey" })).toBeNull(),
  );
  expect(server.authenticateOptions).toHaveBeenCalledWith("cred_new");
}

/** The offer is there and in reach, does nothing by itself, and signs the other devices out. */
async function takeTheOffer() {
  await waitFor(() => expect(offer()).not.toBeNull());
  expect(server.logoutOthers).not.toHaveBeenCalled();
  fireEvent.click(within(offer()!).getByRole("button", { name: "Sign out other devices" }));
  expect(await within(offer()!).findByRole("status")).toHaveTextContent(
    "Other devices are signed out.",
  );
  expect(server.logoutOthers).toHaveBeenCalledTimes(1);
  expect(server.logoutAll).not.toHaveBeenCalled();
  expect(logout).not.toHaveBeenCalled();
}

describe("the offer outlives the lock switching, on the desktop's App lock", () => {
  it("after a passkey is added", async () => {
    vi.mocked(useApi.usePasskeys).mockReturnValue({ data: [], isLoading: false } as never);
    renderUnderTheGate(<AppLockSection />);
    expect(offer()).toBeNull();

    await addAPasskeyAndUnlock(() => screen.getByRole("button", { name: "Enable passkey lock" }));
    expect(screen.getByText(/App lock is enabled on this device/)).toBeInTheDocument();
    await takeTheOffer();
  });

  it("after the passkey this browser unlocks with is deleted", async () => {
    lockOnAndUnlocked();
    renderUnderTheGate(<AppLockSection />);
    expect(offer()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Delete this passkey?" }));
    const confirm = await screen.findByRole("dialog", { name: "Delete this passkey?" });
    fireEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await stepUp("Delete this passkey?", "Delete");
    await waitFor(() => expect(deleteOne).toHaveBeenCalledWith({ id: 11, ...STEP_UP }));
    await waitFor(() =>
      expect(window.localStorage.getItem("balance.app-lock.v1.enabled")).toBeNull(),
    );

    expect(await screen.findByText("Passkey deleted.")).toBeInTheDocument();
    await takeTheOffer();
  });
});

describe("the offer outlives the lock switching, on the phone's App lock", () => {
  beforeEach(() => {
    nav.params = new URLSearchParams("s=applock");
  });

  it("after a passkey is added", async () => {
    vi.mocked(useApi.usePasskeys).mockReturnValue({ data: [], isLoading: false } as never);
    renderUnderTheGate(<MobileSettings />);
    expect(offer()).toBeNull();

    await addAPasskeyAndUnlock(() => screen.getByRole("button", { name: "Enable passkey lock" }));
    expect(screen.getByText(/App lock is enabled on this device/)).toBeInTheDocument();
    await takeTheOffer();
  });

  it("after the passkey this browser unlocks with is deleted", async () => {
    lockOnAndUnlocked();
    renderUnderTheGate(<MobileSettings />);
    expect(offer()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText(/App lock switches off here/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await stepUp("Delete this passkey?", "Delete");
    await waitFor(() => expect(deleteOne).toHaveBeenCalledWith({ id: 11, ...STEP_UP }));
    await waitFor(() =>
      expect(window.localStorage.getItem("balance.app-lock.v1.enabled")).toBeNull(),
    );

    expect(await screen.findByText("Passkey deleted.")).toBeInTheDocument();
    await takeTheOffer();
  });
});

describe("the offer outlives the lock switching, on the dashboard's passkey invitation", () => {
  it("after a passkey is added", async () => {
    // The invitation shows at 1024px and narrower only.
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === "(max-width: 1024px)",
      media: query,
      addEventListener() {},
      removeEventListener() {},
      addListener() {},
      removeListener() {},
      onchange: null,
      dispatchEvent: () => false,
    }));
    vi.useFakeTimers();
    renderUnderTheGate(<AppLockInvitation />);
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    vi.useRealTimers();
    expect(document.querySelector("[data-app-lock-invitation]")).not.toBeNull();
    expect(offer()).toBeNull();

    await addAPasskeyAndUnlock(() => screen.getByRole("button", { name: "Enable passkey lock" }));
    expect(screen.getByText(/App lock is enabled on this device/)).toBeInTheDocument();
    await takeTheOffer();
  });
});
