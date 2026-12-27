/**
 * LEAVING THE FIRST START BETWEEN THE AUTHENTICATOR AND THE LAST STEP.
 *
 * Once the authenticator code is confirmed the account is set up and signed in: a reload, a
 * closed tab or the back button from step 3 or 4 opens the app on the next start, and the setup
 * screen never comes back. Three things lived only in this screen until its last button:
 *
 *   1. the recovery codes and the backups' recovery key, shown once — leaving went without a word,
 *      so a reader who reloaded never saw them and had no sign they were gone;
 *   2. the country and time zone chosen at step 1, written only by the last button — leaving
 *      kept the defaults (the Netherlands, Amsterdam, the euro) whatever step 1 said;
 *   3. the last button itself: a refresh that could not reach the server left it on
 *      "Finishing…", disabled, with nothing to press.
 */
import { configure } from "@testing-library/react";
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();
const me = vi.fn();
const regionWrite = vi.fn();
const refresh = vi.fn(async () => {});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    api: {
      ...(actual.api as Record<string, unknown>),
      region: { write: (body: unknown) => regionWrite(body) },
    },
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      setup: (username: string, password: string) => setup(username, password),
      setupConfirm: (username: string, password: string, code: string) =>
        setupConfirm(username, password, code),
      me: () => me(),
    },
  };
});

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh }) }));

// Two countries and two zones, as in `setup-form-region.test.tsx`: the full lists made each step
// slow under load (#2137).
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { SetupForm } from "./setup-form";

configure({ asyncUtilTimeout: 5000 });

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
  // Made per test: the setup restores every spy after each one.
  vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
    ...new Intl.DateTimeFormat("en").resolvedOptions(),
    timeZone: "America/New_York",
  });
  vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
  setup.mockResolvedValue({ provisioning_uri: "otpauth://totp/x?secret=A", secret: "A" });
  setupConfirm.mockResolvedValue({ recovery_codes: ["AAAA-1111"], recovery_key: null });
  me.mockResolvedValue({ username: "owner", totp_enabled: true, csrf_token: "csrf-test" });
  regionWrite.mockResolvedValue({ country: "US", timezone: "America/New_York" });
});

/** Whether leaving the page now would be asked about first. */
function leavingIsAsked(): boolean {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

async function toTheCodes() {
  render(<SetupForm />);
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), {
    target: { value: "supersecret-123" },
  });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), {
    target: { value: "supersecret-123" },
  });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
  fireEvent.change(await screen.findByLabelText(en.auth.enrollConfirm), {
    target: { value: "123456" },
  });
  fireEvent.click(screen.getByRole("button", { name: en.auth.verify }));
  expect(await screen.findByText("Step 3 of 4")).toBeInTheDocument();
}

describe("leaving the first start before its last step", { timeout: 60_000 }, () => {
  it("asks before the page is left while the codes and the key are on screen", async () => {
    const first = render(<SetupForm />);
    // Step 1 holds nothing that is lost for good: leaving it is not asked about.
    expect(leavingIsAsked()).toBe(false);
    first.unmount();

    await toTheCodes();
    expect(leavingIsAsked()).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: en.auth.recoveryConfirm }));
    expect(await screen.findByText("Step 4 of 4")).toBeInTheDocument();
    expect(leavingIsAsked()).toBe(true);
  });

  it("writes the place step 1 chose as soon as the account is signed in, before the codes", async () => {
    await toTheCodes();
    await waitFor(() =>
      expect(regionWrite).toHaveBeenCalledWith({ country: "US", timezone: "America/New_York" }),
    );
    expect(refresh).not.toHaveBeenCalled();
  });

  it("gives the last button back when the refresh it waits for changes nothing", async () => {
    await toTheCodes();
    fireEvent.click(screen.getByRole("button", { name: en.auth.recoveryConfirm }));
    // The real refresh swallows a failed read and leaves the status as it was: the form stays.
    fireEvent.click(await screen.findByRole("button", { name: en.auth.continue }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(screen.getByRole("button", { name: en.auth.continue })).toBeEnabled(),
    );
  });
});
