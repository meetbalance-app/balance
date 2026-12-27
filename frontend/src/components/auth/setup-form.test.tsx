/**
 * #1614 — after a 2FA reset the setup screen asks for the account's own password.
 *
 * Once an account exists — a first run cut short, or one `reset_2fa` dropped back to the wizard —
 * the server refuses step 1 with a 401 when the password typed is not the account's own, and both
 * steps spend from the sign-in's brake. The form answered every refusal with "Something went
 * wrong"; it now says which password the screen wants and where a lost one is set, and a braked
 * run of attempts says to wait, on either step.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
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
// each fireEvent renders both again in jsdom: on a starved box this file took 85 s and two of its
// tests ran out of their 20 s (#2137). These tests are about the password, so each list holds two;
// the zones' spy is made per test, since the setup restores every spy after each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { ApiError } from "@/lib/api";
import { SetupForm } from "./setup-form";

const BEGUN = {
  provisioning_uri: "otpauth://totp/Balance:owner?secret=JBSWY3DPEHPK3PXP&issuer=Balance",
  secret: "JBSWY3DPEHPK3PXP",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
});

function submitStepOne(typed: string) {
  render(<SetupForm />);
  // The hidden native selects carry two countries and two zones, not some 650 options.
  expect(document.querySelectorAll("option")).toHaveLength(4);
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: typed } });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), { target: { value: typed } });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
}

describe("the setup form once an account exists (#1614)", () => {
  it("asks for the account's own password when the server refuses the one typed", async () => {
    setup.mockRejectedValue(new ApiError(401, "Invalid credentials."));
    submitStepOne("not-the-password-1");
    expect(await screen.findByText(en.auth.setupPasswordRefused)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
    expect(setup).toHaveBeenCalledWith("owner", "not-the-password-1");
  });

  it("says to wait when the attempts are braked", async () => {
    setup.mockRejectedValue(new ApiError(429, "Too many attempts. Max 10 per 60s."));
    submitStepOne("not-the-password-1");
    expect(await screen.findByText(en.auth.tooManyAttempts)).toBeInTheDocument();
  });

  it("says to wait when the code step runs into the brake", async () => {
    setup.mockResolvedValue(BEGUN);
    setupConfirm.mockRejectedValue(new ApiError(429, "Too many attempts. Max 10 per 60s."));
    submitStepOne("supersecret-pass-123");
    fireEvent.change(await screen.findByLabelText(en.auth.enrollConfirm), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: en.auth.verify }));
    expect(await screen.findByText(en.auth.tooManyAttempts)).toBeInTheDocument();
    expect(setupConfirm).toHaveBeenCalledWith("owner", "supersecret-pass-123", "123456");
  });

  // #1978: wrong passwords on either step lock the account as wrong sign-ins do, from any address.
  it("says the account is locked when step 1 meets the account's lock", async () => {
    setup.mockRejectedValue(
      new ApiError(423, "Account temporarily locked after too many failed attempts."),
    );
    submitStepOne("supersecret-pass-123");
    expect(await screen.findByText(en.auth.accountLocked)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
  });

  it("says the account is locked when the code step meets the lock", async () => {
    setup.mockResolvedValue(BEGUN);
    setupConfirm.mockRejectedValue(
      new ApiError(423, "Account temporarily locked after too many failed attempts."),
    );
    submitStepOne("supersecret-pass-123");
    fireEvent.change(await screen.findByLabelText(en.auth.enrollConfirm), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: en.auth.verify }));
    expect(await screen.findByText(en.auth.accountLocked)).toBeInTheDocument();
  });
});
