/**
 * DEVICES AND SESSIONS — #1087, her answer of 20 September 2026, rebuilt on her build letter of
 * the 21st: a row is a device, not a sign-in.
 *
 * Measured: sign-ins from one device on one network share ONE row with a count, and every
 * nameless sign-in falls into one "Unknown browser" row; the row this browser holds stands
 * first, carries the pill and "since", and has no sign-out button; the address is not in the
 * row, the place is; one clock per row; "Sign out" is a word, and pressing it on a grouped row
 * revokes every sign-in on that row and leaves this session alone; "Sign out everywhere" ends
 * every session and then leaves the way logout leaves. The dialog answers yes here — what is
 * measured is what happens after the reader confirmed.
 */
import { renderWithI18n, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ApiError, authApi } from "@/lib/api";
import { readAppLockState } from "@/lib/security/app-lock";
import type { AuthSessionRead } from "@/lib/types";

const logout = vi.fn(async () => {});

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => () => Promise.resolve(true),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { authApi: Record<string, unknown> };
  return { ...actual, authApi: { ...actual.authApi, logoutAll: vi.fn(async () => {}) } };
});

import { SessionsSection } from "./sessions";

const LAPTOP: AuthSessionRead = {
  id: 7,
  device: "Firefox on Linux",
  user_agent: "Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0",
  ip_address: "203.0.113.10",
  created_at: "2026-09-19T20:00:00",
  last_seen_at: "2026-09-21T08:00:00",
  current: true,
};
const PHONE: AuthSessionRead = {
  id: 9,
  device: "Safari on iPhone",
  user_agent: "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) Safari/604.1",
  ip_address: "203.0.113.23",
  created_at: "2026-09-20T07:40:00",
  last_seen_at: "2026-09-20T22:10:00",
  current: false,
};
/* The same phone, signed in again from the same network: a count on the phone's row, not a row. */
const PHONE_AGAIN: AuthSessionRead = {
  ...PHONE,
  id: 10,
  created_at: "2026-09-21T06:00:00",
  last_seen_at: "2026-09-21T06:30:00",
};
/* Two nameless sign-ins from the box itself — what a harness leaves behind: ONE row. */
const NAMELESS_1: AuthSessionRead = {
  id: 21,
  device: null,
  user_agent: null,
  ip_address: "127.0.0.1",
  created_at: "2026-09-21T05:00:00",
  last_seen_at: "2026-09-21T05:01:00",
  current: false,
};
const NAMELESS_2: AuthSessionRead = { ...NAMELESS_1, id: 22, last_seen_at: "2026-09-21T05:02:00" };

let revokeMutate: ReturnType<typeof vi.fn>;

function sessions(rows: AuthSessionRead[]) {
  vi.mocked(useApi.useSessions).mockReturnValue({
    data: rows,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSessions>);
}

beforeEach(() => {
  vi.clearAllMocks();
  revokeMutate = vi.fn().mockResolvedValue(undefined);
  vi.mocked(useApi.useRevokeSession).mockReturnValue({
    mutateAsync: revokeMutate,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useRevokeSession>);
  sessions([NAMELESS_1, PHONE, LAPTOP, PHONE_AGAIN, NAMELESS_2]);
  // This browser's app lock is on, with the passkey it unlocks with.
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred_here");
});

describe("devices and sessions — a row is a device", () => {
  it("draws one row per device, this device first, and gathers the nameless into one row", () => {
    renderWithI18n(<SessionsSection />);
    const rows = document.querySelectorAll("[data-session-row]");
    expect(rows).toHaveLength(3);
    // This device first, on the tint, with the pill and "since" — and no sign-out button.
    expect(rows[0]!.getAttribute("data-session-row")).toBe("this-device");
    expect(rows[0]!.textContent).toContain("Firefox on Linux");
    expect(rows[0]!.textContent).toContain("this device");
    expect(rows[0]!.textContent).toContain("since ");
    expect(rows[0]!.querySelector("button")).toBeNull();
    // The phone's two sign-ins are one row with a count; the newest clock is the row's.
    expect(rows[1]!.textContent).toContain("Safari on iPhone");
    expect(rows[1]!.getAttribute("data-sign-ins")).toBe("2");
    expect(rows[1]!.textContent).toContain("2 sign-ins");
    expect(rows[1]!.textContent).toContain("Unknown network");
    // The nameless two are one row, on the local network, and never the address.
    expect(rows[2]!.textContent).toContain("Unknown browser");
    expect(rows[2]!.textContent).toContain("Local network · 2 sign-ins");
    expect(document.querySelector("[data-sessions]")!.textContent).not.toContain("127.0.0.1");
    expect(document.querySelector("[data-sessions]")!.textContent).not.toContain("203.0.113");
    // The count under the title: devices and sign-ins, not floating at the right.
    expect(document.querySelector("[data-sessions-count]")!.textContent).toBe(
      "3 devices · 5 sign-ins",
    );
    // No nameless cross: the act carries its word.
    expect(screen.getAllByRole("button", { name: "Sign out" })).toHaveLength(2);
  });

  it("signs a grouped row out — every sign-in on it — and leaves this session alone", async () => {
    renderWithI18n(<SessionsSection />);
    const phone = document.querySelectorAll("[data-session-row]")[1]!;
    await userEvent.click(phone.querySelector("button")!);
    await waitFor(() => expect(revokeMutate).toHaveBeenCalledTimes(2));
    expect(revokeMutate).toHaveBeenCalledWith(9);
    expect(revokeMutate).toHaveBeenCalledWith(10);
    expect(logout).not.toHaveBeenCalled();
  });

  it("keeps the way into the help in the foot, not beside the title", () => {
    renderWithI18n(<SessionsSection />);
    const link = screen.getByRole("link", { name: "Open the help page about this screen" });
    expect(link.textContent).toBe("What is a session?");
    expect(link.getAttribute("href")).toBe("/help?p=security#setting-sessions");
  });

  it("signs out everywhere — this device too — and then leaves the way logout leaves", async () => {
    renderWithI18n(<SessionsSection />);
    await userEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    // After the dialog, the password and the current code (#1759).
    const panel = await screen.findByRole("dialog", { name: "Sign out on every device?" });
    expect(authApi.logoutAll).not.toHaveBeenCalled();
    await userEvent.type(within(panel).getByLabelText("Current password"), "pw-1759");
    await userEvent.type(within(panel).getByLabelText("Verification code"), "123456");
    await userEvent.click(within(panel).getByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(authApi.logoutAll).toHaveBeenCalledWith("pw-1759", "123456"));
    await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
    // The server ended this session already: a sign-out it then fails to answer is no news.
    expect(logout).toHaveBeenCalledWith({ endedOnServer: true });
    // Every passkey went with it, this browser's too, so its app lock goes off (#2103).
    expect(readAppLockState().enabled).toBe(false);
  });

  it("keeps asking on a refused password or code, and signs nobody out (#1759)", async () => {
    vi.mocked(authApi.logoutAll).mockRejectedValueOnce(
      new ApiError(401, "Password or authenticator code is incorrect."),
    );
    renderWithI18n(<SessionsSection />);
    await userEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    const panel = await screen.findByRole("dialog", { name: "Sign out on every device?" });
    await userEvent.type(within(panel).getByLabelText("Current password"), "pw-1759");
    await userEvent.type(within(panel).getByLabelText("Verification code"), "000000");
    await userEvent.click(within(panel).getByRole("button", { name: "Sign out everywhere" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect.",
    );
    expect(logout).not.toHaveBeenCalled();
  });
});

/**
 * A FAILED SIGN-OUT EVERYWHERE ENDS NOTHING, AND SAYS SO (#2016). Every failure but a refused
 * password or code closed the panel and signed this device out, with no word: after a 429 (the
 * brake of ten attempts a minute), a 5xx or no network the lost device stayed signed in, with its
 * passkeys and keys, and the owner saw the same sign-in screen a success shows.
 */
describe("a failed sign-out everywhere (#2016)", () => {
  it.each([
    ["the brake (429)", new ApiError(429, "Too many attempts. Max 10 per 60s.")],
    ["a server error (500)", new ApiError(500, "Internal Server Error")],
    ["no network", new TypeError("Failed to fetch")],
  ])(
    "keeps the panel open on %s, says nothing was signed out, and signs nobody out",
    async (_, error) => {
      vi.mocked(authApi.logoutAll).mockRejectedValueOnce(error);
      renderWithI18n(<SessionsSection />);
      await userEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
      const panel = await screen.findByRole("dialog", { name: "Sign out on every device?" });
      await userEvent.type(within(panel).getByLabelText("Current password"), "pw-1759");
      await userEvent.type(within(panel).getByLabelText("Verification code"), "123456");
      await userEvent.click(within(panel).getByRole("button", { name: "Sign out everywhere" }));
      expect(await within(panel).findByRole("alert")).toHaveTextContent(
        "Nothing was signed out: the server did not confirm it.",
      );
      expect(screen.getByRole("dialog", { name: "Sign out on every device?" })).toBe(panel);
      expect(logout).not.toHaveBeenCalled();
      expect(readAppLockState().enabled, "nothing was signed out, no passkey went").toBe(true);
      // The code may have been spent; the next attempt takes the next one, as after a refusal.
      expect(within(panel).getByLabelText("Verification code")).toHaveValue("");

      // The panel still works: the next attempt that gets its 204 signs this device out.
      await userEvent.type(within(panel).getByLabelText("Verification code"), "654321");
      await userEvent.click(within(panel).getByRole("button", { name: "Sign out everywhere" }));
      await waitFor(() => expect(authApi.logoutAll).toHaveBeenLastCalledWith("pw-1759", "654321"));
      await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
    },
  );
});
