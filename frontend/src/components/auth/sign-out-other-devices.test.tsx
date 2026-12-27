/**
 * The offer after a second factor changes signs out the OTHER devices only (#2123).
 *
 * It was "Sign out everywhere" (#2028): `POST /logout-all` behind the step-up, which also signed
 * this device out, deleted every passkey (the one just added among them) and switched every API
 * key off, so taking the offer undid what the reader had just done. The owner's decision of
 * 5 October 2026 made it an act of its own, in the designer's words of the same day: the button
 * "Sign out other devices", the sentence above it, and the line after the click. This device stays
 * signed in and its app lock stays on; "Sign out everywhere" stays in Devices and sessions.
 */
import { QueryClient } from "@tanstack/react-query";
import { renderWithI18n, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, authApi } from "@/lib/api";
import { readAppLockState } from "@/lib/security/app-lock";

const logout = vi.fn(async () => {});

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { authApi: Record<string, unknown> };
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      logoutAll: vi.fn(async () => {}),
      logoutOthers: vi.fn(async () => {}),
    },
  };
});

import { SignOutOtherDevicesOffer } from "./sign-out-other-devices";

const SENTENCE =
  "Other devices stay signed in. Sign them out here; this one stays signed in, and your passkeys and API keys keep working.";
const DONE = "Other devices are signed out.";

/** This browser's app lock, switched on with the passkey it unlocks with. */
function lockThisBrowser() {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred_here");
}

const offer = () => document.querySelector<HTMLElement>("[data-sign-out-offer]")!;

beforeEach(() => {
  window.localStorage.clear();
  logout.mockClear();
  vi.mocked(authApi.logoutAll).mockReset().mockResolvedValue(undefined);
  vi.mocked(authApi.logoutOthers).mockReset().mockResolvedValue(undefined);
  lockThisBrowser();
});

describe("the offer to sign out the other devices", () => {
  it("says this device, the passkeys and the API keys stay, in the designer's sentence", () => {
    renderWithI18n(<SignOutOtherDevicesOffer />);

    expect(offer()).toHaveTextContent(SENTENCE);
    expect(offer()).not.toHaveTextContent(
      /this one signs out too|passkey is removed|stops working/,
    );
    expect(within(offer()).getByRole("button", { name: "Sign out other devices" })).toBeVisible();
    expect(within(offer()).queryByRole("button", { name: "Sign out everywhere" })).toBeNull();
  });

  it("signs the other devices out on the click, and this one stays signed in with its lock", async () => {
    const invalidate = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    renderWithI18n(<SignOutOtherDevicesOffer />);

    await userEvent.click(within(offer()).getByRole("button", { name: "Sign out other devices" }));

    expect(await within(offer()).findByRole("status")).toHaveTextContent(DONE);
    expect(authApi.logoutOthers).toHaveBeenCalledTimes(1);
    // The devices list is read again: the ones signed out leave it.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["sessions"] });
    invalidate.mockRestore();
    // Not the act of Devices and sessions, no step-up, and this device is not signed out.
    expect(authApi.logoutAll).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(logout).not.toHaveBeenCalled();
    // No passkey went, so this browser's app lock stays as it was.
    expect(readAppLockState()).toEqual({ enabled: true, credentialId: "cred_here", userId: null });
    // Done is done: the offer's button is gone with its sentence.
    expect(within(offer()).queryByRole("button")).toBeNull();
    expect(offer()).not.toHaveTextContent(SENTENCE);
  });

  it("draws the phone's own button on the phone shell, with the same act", async () => {
    renderWithI18n(<SignOutOtherDevicesOffer phone />);

    await userEvent.click(within(offer()).getByRole("button", { name: "Sign out other devices" }));

    expect(await within(offer()).findByRole("status")).toHaveTextContent(DONE);
    expect(authApi.logoutOthers).toHaveBeenCalledTimes(1);
    expect(logout).not.toHaveBeenCalled();
  });
});

/**
 * A FAILED OFFER ENDS NOTHING, AND SAYS SO, as Devices and sessions does since #2016: the sentence
 * and the button stay for another try, and the line under them says nothing was signed out.
 */
describe("a failed offer", () => {
  it.each([
    ["the demo (403)", new ApiError(403, "Not available in the demo.")],
    ["a server error (500)", new ApiError(500, "Internal Server Error")],
    ["no network", new TypeError("Failed to fetch")],
  ])("on %s says nothing was signed out and keeps the button", async (_, error) => {
    vi.mocked(authApi.logoutOthers).mockRejectedValueOnce(error);
    renderWithI18n(<SignOutOtherDevicesOffer />);

    await userEvent.click(within(offer()).getByRole("button", { name: "Sign out other devices" }));

    expect(await within(offer()).findByRole("alert")).toHaveTextContent(
      "Nothing was signed out: the server did not confirm it. Try again in a minute.",
    );
    expect(offer()).not.toHaveTextContent(DONE);
    expect(logout).not.toHaveBeenCalled();
    expect(readAppLockState().enabled).toBe(true);

    // The next try that gets its 204 says so, and the failure line goes.
    await userEvent.click(within(offer()).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer()).findByRole("status")).toHaveTextContent(DONE);
    await waitFor(() => expect(within(offer()).queryByRole("alert")).toBeNull());
    expect(authApi.logoutOthers).toHaveBeenCalledTimes(2);
  });
});
