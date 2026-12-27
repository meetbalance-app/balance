/**
 * THE BACKUPS' RECOVERY KEY AT THE FIRST START (#2081, item 6).
 *
 * Right after the account and the authenticator, as step 4 of 4: the key setup's answer carries,
 * shown this once with where it belongs (a password manager, not this server, not where the
 * off-site copy is), and the screen finishes only from there. A setup after a 2FA reset gets no new
 * key, and the step says the one there is still opens the backups.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();
const refresh = vi.fn(async () => {});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    api: {
      ...(actual.api as Record<string, unknown>),
      region: { write: vi.fn(async () => ({})) },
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

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh }) }));

// The form's two selects hold every country (about 250) and every IANA time zone (about 400), and
// each fireEvent renders both again in jsdom, as in `setup-form.test.tsx` (#2137): under load the
// form's first render took some 3 s and every field change up to 0.5 s, and these tests ran out of
// their 20 s in the merge queue (20 Oct 2026). These tests are about the recovery key, so each list
// holds two. The zones' spy is made per test, since the setup restores every spy after each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { SetupForm } from "./setup-form";

const KEY = "ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD"; // shaped like a key, plainly not one

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
  setup.mockResolvedValue({ provisioning_uri: "otpauth://totp/x?secret=A", secret: "A" });
});

async function throughTheCodes() {
  render(<SetupForm />);
  // The hidden native selects carry two countries and two zones, not some 650 options.
  expect(document.querySelectorAll("option")).toHaveLength(4);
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
  expect(screen.queryByTestId("recovery-key")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: en.auth.recoveryConfirm }));
}

describe("the recovery key at the first start", () => {
  it("shows the key once, after the codes, with where it belongs, and finishes from there", async () => {
    setupConfirm.mockResolvedValue({ recovery_codes: ["AAAA-1111"], recovery_key: KEY });
    await throughTheCodes();

    expect(await screen.findByText("Step 4 of 4")).toBeInTheDocument();
    expect(screen.getByTestId("recovery-key")).toHaveTextContent(KEY);
    expect(screen.getByText(en.auth.recoveryKeyWhere)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyNotHere)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyOnce)).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: en.auth.recoveryKeyConfirm }));
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  });

  it("says the key there is still opens the backups after a 2FA reset", async () => {
    setupConfirm.mockResolvedValue({ recovery_codes: ["AAAA-1111"], recovery_key: null });
    await throughTheCodes();

    expect(await screen.findByText(en.auth.recoveryKeyKept)).toBeInTheDocument();
    expect(screen.queryByTestId("recovery-key")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  });
});
