/**
 * The setup wizard on a hosted Balance opened without its welcome link (#2467).
 *
 * The server refuses setup without the tenant's setup token with `setup.token_required`. The form
 * says where the link is instead of a generic error, takes the token out of the address bar as
 * soon as it shows, and drops it once the account is made.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    // The place step 1 chose is written as soon as the confirmed code opens the session.
    api: {
      ...(actual.api as Record<string, unknown>),
      region: { write: async (body: unknown) => body },
    },
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      setup: (username: string, password: string) => setup(username, password),
      setupConfirm: (username: string, password: string, code: string) =>
        setupConfirm(username, password, code),
      // The session the confirmed code opened, read for its token to write the place (step 1).
      me: async () => ({ username: "owner", totp_enabled: true, csrf_token: "csrf-test" }),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh: vi.fn() }) }));

// The form's two selects hold every country (about 250) and every IANA time zone (about 400), and
// each fireEvent renders both again in jsdom, as in `setup-form.test.tsx` (#2137): under load the
// form's first render took some 3 s and every field change up to 0.5 s, and these tests ran out of
// their 20 s in the merge queue (20 Oct 2026). These tests are about the setup token, so each list
// holds two. The zones' spy is made per test, since the setup restores every spy after each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { ApiError } from "@/lib/api";
import { forgetSetupToken, holdSetupToken, setupTokenHeaders } from "@/lib/auth/setup-token";
import { SetupForm } from "./setup-form";

const TOKEN = "b".repeat(32) + "0123456789abcdef0123456789abcdef"; // a fixture
const PASSWORD = "Owner-1984-2026!";

function submitStepOne() {
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: PASSWORD } });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), {
    target: { value: PASSWORD },
  });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
  forgetSetupToken();
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("a hosted Balance's setup token", () => {
  it("says the welcome link opens setup, when the server wants it", async () => {
    setup.mockRejectedValue(
      new ApiError(403, "Welcome link only. [request_id=req-2467]", "setup.token_required"),
    );
    render(<SetupForm />);
    // The hidden native selects carry two countries and two zones, not some 650 options.
    expect(document.querySelectorAll("option")).toHaveLength(4);
    submitStepOne();
    expect(await screen.findByText(en.auth.setupTokenRequired)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
  });

  it("says the same when a hosted Balance has no setup token configured (#2230)", async () => {
    setup.mockRejectedValue(
      new ApiError(403, "No token. [request_id=req-2230]", "setup.token_not_configured"),
    );
    render(<SetupForm />);
    submitStepOne();
    expect(await screen.findByText(en.auth.setupTokenRequired)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
  });

  it.each(["setup.token_required", "setup.token_not_configured"])(
    "asks for a new reset link when a spent reset link's grant is refused as %s (#2628)",
    async (refusal) => {
      holdSetupToken("r".repeat(43));
      setup.mockRejectedValue(new ApiError(403, "refused", refusal));
      render(<SetupForm />);
      submitStepOne();
      expect(await screen.findByText(en.auth.setupResetLinkEnded)).toBeInTheDocument();
      expect(setupTokenHeaders()).toEqual({});
    },
  );

  it("still sends the reset link's token at the confirm 70 minutes after the hold, renewed by a setup at 50 (#2628)", async () => {
    // Only the clock is faked: the form's waits keep their real timers.
    const start = new Date("2026-10-30T12:00:00Z").getTime();
    const minute = 60 * 1000;
    vi.useFakeTimers({ toFake: ["Date"], now: start });
    try {
      const reset = "r".repeat(43);
      holdSetupToken(reset);
      const sent: Record<string, string>[] = [];
      setup.mockImplementation(async () => {
        sent.push(setupTokenHeaders());
        return { secret: "JBSWY3DPEHPK3PXP", provisioning_uri: "otpauth://totp/x" };
      });
      setupConfirm.mockImplementation(async () => {
        sent.push(setupTokenHeaders());
        return { recovery_codes: ["one-two"], recovery_key: null };
      });
      render(<SetupForm />);
      vi.setSystemTime(start + 50 * minute);
      submitStepOne();
      const code = await screen.findByLabelText(en.auth.enrollConfirm);
      vi.setSystemTime(start + 70 * minute);
      fireEvent.change(code, { target: { value: "123456" } });
      fireEvent.submit(code.closest("form")!);
      await waitFor(() => expect(setupConfirm).toHaveBeenCalled());
      expect(sent).toEqual([{ "X-Setup-Token": reset }, { "X-Setup-Token": reset }]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("names the account brake's wait, and the database setup cannot run on (#2628)", async () => {
    const braked = new ApiError(429, "braked", "setup.account_braked");
    braked.retryAfter = 90;
    setup.mockRejectedValueOnce(braked);
    render(<SetupForm />);
    submitStepOne();
    expect(
      await screen.findByText(en.auth.setupAccountBraked.replace("{minutes}", "2")),
    ).toBeInTheDocument();
    setup.mockRejectedValueOnce(new ApiError(503, "db", "setup.database_unsupported"));
    fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
    expect(await screen.findByText(en.auth.setupDatabaseUnsupported)).toBeInTheDocument();
  });

  it("says the activation link ran out while the form was open (#2623)", async () => {
    setup.mockRejectedValue(new ApiError(403, "Expired.", "setup.token_expired"));
    render(<SetupForm />);
    submitStepOne();
    expect(await screen.findByText(en.auth.setupLinkExpired)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
  });

  it("says another window made the account first, at either step (#2623)", async () => {
    setup.mockRejectedValueOnce(new ApiError(409, "Claimed.", "setup.already_claimed"));
    const { unmount } = render(<SetupForm />);
    submitStepOne();
    expect(await screen.findByText(en.auth.setupAlreadyClaimed)).toBeInTheDocument();
    unmount();

    setup.mockResolvedValue({ secret: "JBSWY3DPEHPK3PXP", provisioning_uri: "otpauth://totp/x" });
    setupConfirm.mockRejectedValue(new ApiError(409, "Setup is already complete."));
    render(<SetupForm />);
    submitStepOne();
    const code = await screen.findByLabelText(en.auth.enrollConfirm);
    fireEvent.change(code, { target: { value: "123456" } });
    fireEvent.submit(code.closest("form")!);
    expect(await screen.findByText(en.auth.setupAlreadyClaimed)).toBeInTheDocument();
  });

  it("leaves the address bar as the form shows, and is gone once the account is made", async () => {
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    setup.mockResolvedValue({ secret: "JBSWY3DPEHPK3PXP", provisioning_uri: "otpauth://totp/x" });
    setupConfirm.mockResolvedValue({ recovery_codes: ["one-two"], recovery_key: null });
    render(<SetupForm />);
    // The hidden native selects carry two countries and two zones, not some 650 options.
    expect(document.querySelectorAll("option")).toHaveLength(4);
    expect(window.location.hash).toBe("");
    expect(setupTokenHeaders()).toEqual({ "X-Setup-Token": TOKEN });

    submitStepOne();
    const code = await screen.findByLabelText(en.auth.enrollConfirm);
    fireEvent.change(code, { target: { value: "123456" } });
    fireEvent.submit(code.closest("form")!);
    await waitFor(() => expect(setupConfirm).toHaveBeenCalled());
    await waitFor(() => expect(setupTokenHeaders()).toEqual({}));
  });
});
