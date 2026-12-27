/**
 * DEVICES, SESSIONS AND PASSKEYS ON A PHONE, AND ITS DOOR TO QUESTIONS (#1377).
 *
 * The desktop has a devices list with "Sign out everywhere" and a passkey list under the app-lock
 * switch; the phone had neither. `/settings/sessions` reached a phone only as the desktop's
 * fixed-column table under the phone chrome, with no route to it, and the phone's app-lock view
 * drew the switch and nothing else — so a session or a passkey left on a lost device could not be
 * removed from the phone in hand.
 *
 * THESE ASSERT THE CALLS, not the words: a view that drew the list over nothing would pass a test
 * that only looked for it, which is the shape the gap had — the help already promised it. A passkey
 * added or deleted is followed by the offer to sign out the other devices, which signs out only
 * when pressed (#2028) and never this phone (#2123).
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import type { AuthSessionRead, WebAuthnCredentialRead } from "@/lib/types";

const lockState = { enabled: true, credentialId: "cred_here" as string | null };
const disableLock = vi.fn();

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => lockState,
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: () => disableLock(),
}));

/* The hub reads a dozen queries to build its row descriptions; one stub answers for all of them,
   and the four this file is about are set per test below. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
/* use-api re-exports this module, so the stub above only reaches the hooks named here; the
   system, salary and external views read more of them than the hub does. */
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

const logout = vi.fn();
/* The one field of the auth status this file reads: whether this is the demo instance. */
const status = { demo_instance: false };
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ user: null, logout, status }) }));

const logoutAll = vi.fn();
const logoutOthers = vi.fn();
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

const push = vi.fn();
const nav = { pathname: "/settings", params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

import { MobileSettings } from "./mobile-settings";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

/** This phone, and a laptop that signed in twice from one network: two rows, three sign-ins. */
const SESSIONS: AuthSessionRead[] = [
  {
    id: 1,
    device: "Safari on iPhone",
    user_agent: "ua-phone",
    ip_address: "203.0.113.20",
    created_at: "2026-09-01T08:00:00Z",
    last_seen_at: "2026-09-24T08:00:00Z",
    current: true,
  },
  {
    id: 2,
    device: "Chrome on Windows",
    user_agent: "ua-laptop",
    ip_address: "203.0.113.9",
    created_at: "2026-09-02T08:00:00Z",
    last_seen_at: "2026-09-20T08:00:00Z",
    current: false,
  },
  {
    id: 3,
    device: "Chrome on Windows",
    user_agent: "ua-laptop",
    ip_address: "203.0.113.9",
    created_at: "2026-09-03T08:00:00Z",
    last_seen_at: "2026-09-21T08:00:00Z",
    current: false,
  },
];

/** The passkey this browser unlocks with, and one on another device. */
const PASSKEYS: WebAuthnCredentialRead[] = [
  {
    id: 11,
    credential_id: "cred_here",
    device_type: "multi_device",
    backed_up: true,
    transports: ["internal"],
    created_at: "2026-09-01T08:00:00Z",
    last_used_at: "2026-09-23T08:00:00Z",
  },
  {
    id: 12,
    credential_id: "cred_elsewhere",
    device_type: "single_device",
    backed_up: false,
    transports: ["usb"],
    created_at: "2026-09-05T08:00:00Z",
    last_used_at: null,
  },
];

const revoke = vi.fn();
const deletePasskey = vi.fn();

/* The step-up that signing out everywhere and deleting a passkey ask since #1759. */
const STEP_UP = { currentPassword: "pw-1759", totpCode: "123456" };

async function stepUp(title: string, act: string) {
  const panel = await screen.findByRole("dialog", { name: title });
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: STEP_UP.currentPassword },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), {
    target: { value: STEP_UP.totpCode },
  });
  fireEvent.click(within(panel).getByRole("button", { name: act }));
}

beforeEach(() => {
  lockState.enabled = true;
  status.demo_instance = false;
  nav.pathname = "/settings";
  nav.params = new URLSearchParams();
  push.mockReset();
  logout.mockReset().mockResolvedValue(undefined);
  logoutAll.mockReset().mockResolvedValue(undefined);
  logoutOthers.mockReset().mockResolvedValue(undefined);
  revoke.mockReset().mockResolvedValue(undefined);
  deletePasskey.mockReset().mockResolvedValue(undefined);
  disableLock.mockReset();
  vi.mocked(useApi.useSessions).mockReturnValue({ data: SESSIONS, isLoading: false } as never);
  vi.mocked(useApi.useRevokeSession).mockReturnValue({
    mutateAsync: revoke,
    isPending: false,
  } as never);
  vi.mocked(useApi.usePasskeys).mockReturnValue({ data: PASSKEYS } as never);
  vi.mocked(useApi.useDeletePasskey).mockReturnValue({
    mutateAsync: deletePasskey,
    isPending: false,
  } as never);
});

describe("devices and sessions on a phone", () => {
  it("offers a row for it in the settings hub", () => {
    render(<MobileSettings />);
    expect(screen.getByText("Devices and sessions")).toBeInTheDocument();
  });

  it("signs a device out — every sign-in on its row — after asking in place", async () => {
    nav.params = new URLSearchParams("s=sessions");
    render(<MobileSettings />);
    expect(screen.getByText("Safari on iPhone")).toBeInTheDocument();
    expect(screen.getByText("this device")).toBeInTheDocument();

    // This device has no Sign out of its own: the account sheet has that.
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(revoke).not.toHaveBeenCalled();
    expect(screen.getByText(/Every sign-in from Chrome on Windows ends/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledTimes(2));
    expect(revoke.mock.calls.map((call) => call[0]).sort()).toEqual([2, 3]);
  });

  it("signs out everywhere with the desktop's sequence, after saying this device goes too", async () => {
    nav.params = new URLSearchParams("s=sessions");
    render(<MobileSettings />);

    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    expect(logoutAll).not.toHaveBeenCalled();
    expect(screen.getByText(/this one too/)).toBeInTheDocument();

    // The confirmation's button opens the step-up panel: the password and the code (#1759).
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    expect(logoutAll).not.toHaveBeenCalled();
    await stepUp("Sign out on every device?", "Sign out everywhere");
    await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
    expect(logoutAll).toHaveBeenCalledWith(STEP_UP.currentPassword, STEP_UP.totpCode);
    // The server ended this session already: a sign-out it then fails to answer is no news.
    expect(logout).toHaveBeenCalledWith({ endedOnServer: true });
    // Every passkey went with it, this phone's too, so its app lock goes off (#2103).
    expect(disableLock).toHaveBeenCalledTimes(1);
  });

  /* A failed sign-out everywhere ends nothing, and says so (#2016): it closed the panel and
     signed this phone out with no word, while the lost device stayed signed in. */
  it.each([
    ["the brake (429)", new ApiError(429, "Too many attempts. Max 10 per 60s.")],
    ["a server error (500)", new ApiError(500, "Internal Server Error")],
    ["no network", new TypeError("Failed to fetch")],
  ])(
    "keeps the panel open on %s, says nothing was signed out, and signs nobody out",
    async (_, error) => {
      logoutAll.mockRejectedValueOnce(error);
      nav.params = new URLSearchParams("s=sessions");
      render(<MobileSettings />);
      fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
      fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
      await stepUp("Sign out on every device?", "Sign out everywhere");
      const panel = screen.getByRole("dialog", { name: "Sign out on every device?" });
      expect(await within(panel).findByRole("alert")).toHaveTextContent(
        "Nothing was signed out: the server did not confirm it.",
      );
      expect(logoutAll).toHaveBeenCalledTimes(1);
      expect(logout).not.toHaveBeenCalled();
      expect(disableLock).not.toHaveBeenCalled();
      expect(within(panel).getByLabelText("Verification code")).toHaveValue("");

      // The panel still works: the next attempt that gets its 204 signs this phone out.
      await stepUp("Sign out on every device?", "Sign out everywhere");
      await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
      expect(logoutAll).toHaveBeenCalledTimes(2);
    },
  );

  it("opens the same list at /settings/sessions, the desktop header's route", () => {
    nav.pathname = "/settings/sessions";
    render(<MobileSettings />);
    expect(screen.getByText("Safari on iPhone")).toBeInTheDocument();
  });

  // The shell hands every other topic here too (#2067): it opens the hub, not the sessions list.
  it("opens the hub at /settings/notifications", () => {
    nav.pathname = "/settings/notifications";
    render(<MobileSettings />);
    expect(screen.getByText("Devices and sessions")).toBeInTheDocument();
    expect(screen.queryByText("Safari on iPhone")).toBeNull();
  });
});

describe("the passkey list on a phone", () => {
  it("lists the account's passkeys under the switch, this browser's marked", () => {
    nav.params = new URLSearchParams("s=applock");
    render(<MobileSettings />);
    expect(screen.getAllByText("Passkey")).toHaveLength(2);
    expect(screen.getByText("this device")).toBeInTheDocument();
    expect(screen.getByText("On several devices")).toBeInTheDocument();
    expect(screen.getByText("Only on this device")).toBeInTheDocument();
  });

  it("deletes another device's passkey after asking, and leaves the lock here alone", async () => {
    nav.params = new URLSearchParams("s=applock");
    render(<MobileSettings />);

    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    expect(deletePasskey).not.toHaveBeenCalled();
    expect(screen.getByText(/can no longer unlock the app/)).toBeInTheDocument();

    // The second row's button is now its confirmation; the first row still offers its own.
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    expect(deletePasskey).not.toHaveBeenCalled();
    await stepUp("Delete this passkey?", "Delete");
    await waitFor(() => expect(deletePasskey).toHaveBeenCalledWith({ id: 12, ...STEP_UP }));
    expect(disableLock).not.toHaveBeenCalled();
  });

  it("switches the lock off here when the passkey this browser unlocks with is deleted", async () => {
    nav.params = new URLSearchParams("s=applock");
    render(<MobileSettings />);

    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]!);
    expect(screen.getByText(/App lock switches off here/)).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]!);
    await stepUp("Delete this passkey?", "Delete");
    await waitFor(() => expect(deletePasskey).toHaveBeenCalledWith({ id: 11, ...STEP_UP }));
    await waitFor(() => expect(disableLock).toHaveBeenCalledTimes(1));
  });
});

describe("the offer to sign out the other devices on a phone (#2028, #2123)", () => {
  const offer = () => document.querySelector<HTMLElement>("[data-sign-out-offer]");

  async function takeTheOffer() {
    expect(logoutOthers).not.toHaveBeenCalled();
    fireEvent.click(within(offer()!).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer()!).findByRole("status")).toHaveTextContent(
      "Other devices are signed out.",
    );
    expect(logoutOthers).toHaveBeenCalledTimes(1);
    // Not Sign out everywhere: this phone stays signed in, and no passkey went with it.
    expect(logoutAll).not.toHaveBeenCalled();
    expect(logout).not.toHaveBeenCalled();
    expect(disableLock).not.toHaveBeenCalled();
  }

  it("follows a passkey added, and signs out only when asked", async () => {
    lockState.enabled = false;
    nav.params = new URLSearchParams("s=applock");
    render(<MobileSettings />);
    expect(offer()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Enable passkey lock" }));
    await stepUp("Add a passkey", "Enable passkey lock");
    expect(await screen.findByText(/App lock is enabled on this device/)).toBeInTheDocument();
    await waitFor(() => expect(offer()).not.toBeNull());
    expect(offer()).toHaveTextContent("this one stays signed in");
    await takeTheOffer();
  });

  it("follows a passkey deleted, and signs out only when asked", async () => {
    nav.params = new URLSearchParams("s=applock");
    render(<MobileSettings />);
    expect(offer()).toBeNull();

    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[1]!);
    await stepUp("Delete this passkey?", "Delete");
    await waitFor(() => expect(deletePasskey).toHaveBeenCalledWith({ id: 12, ...STEP_UP }));
    await waitFor(() => expect(offer()).not.toBeNull());
    await takeTheOffer();
  });
});

describe("the engine view's door to Questions", () => {
  it("opens the question screen", () => {
    nav.params = new URLSearchParams("s=engine");
    render(<MobileSettings />);
    fireEvent.click(screen.getByRole("button", { name: "Categorize" }));
    expect(push).toHaveBeenCalledWith("/questions");
  });
});

/* THE DEMO LOCK ON A PHONE (#1572). The desktop blurs a topic the register marks `demoLocked`; the
   phone drew the same topics open, the devices list and "Sign out everywhere" among them. The
   views are written out here rather than read from the register, so a view that loses its lock is
   a red test and not a shorter list. */
const LOCKED_IN_DEMO = [
  "enable",
  "banks",
  "sync",
  "salary",
  "applock",
  "sessions",
  "memory",
  "system",
  "external",
  // #1636: the channels reach outside, so the demo closes them on both shells.
  "notif",
];
const OPEN_IN_DEMO = ["rules", "merchants", "engine"];

describe("the demo on a phone", () => {
  beforeEach(() => {
    status.demo_instance = true;
  });

  it.each(LOCKED_IN_DEMO)("puts ?s=%s behind the desktop's demo notice", (view) => {
    nav.params = new URLSearchParams(`s=${view}`);
    render(<MobileSettings />);
    expect(screen.getByText("Not available in demo")).toBeInTheDocument();
  });

  it.each(OPEN_IN_DEMO)("leaves ?s=%s open, as the desktop leaves its topic", (view) => {
    nav.params = new URLSearchParams(`s=${view}`);
    render(<MobileSettings />);
    expect(screen.queryByText("Not available in demo")).not.toBeInTheDocument();
  });

  it("locks nothing outside the demo", () => {
    status.demo_instance = false;
    nav.params = new URLSearchParams("s=sessions");
    render(<MobileSettings />);
    expect(screen.getByText("Safari on iPhone")).toBeInTheDocument();
    expect(screen.queryByText("Not available in demo")).not.toBeInTheDocument();
  });
});
