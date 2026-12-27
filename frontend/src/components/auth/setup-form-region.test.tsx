/**
 * THE FIRST START CHOOSES WHERE THE INSTALLATION IS (#1799).
 *
 * Step 1 asks for the country and the time zone beside the account, guessed from the browser (its
 * zone, and the country of its language tag), and the choice is written once the session exists:
 * when the authenticator's code is confirmed, since `/region` is behind the sign-in, and not after
 * the last step, which a reload never reaches.
 *
 * EVERY WAIT ALLOWS FIVE SECONDS AND THE FIRST RENDER IS PAID BEFORE THE TEST, as in the
 * hidden-entry test (#2484). The form's first render is the cold cost: the time-zone list and the
 * country names (`Intl.supportedValuesOf`, `Intl.DisplayNames`) are built for the first time. The
 * test timed out at 20 s on a loaded runner (run 39406332949, 20 Oct 2026); locally under load the
 * first render was 12 s of the test's 19.6 s. The rest is not cold and a warm-up cannot pay it:
 * every change of a field draws the form again with both closed selects' items (some 250
 * countries, some 400 zones), about 2 s a step under load. So the test has its own minute: with the
 * warm-up it measured 7 to 22 s over ten runs under load, two of them past the 20 s default. A wait
 * that is met returns at once, so this costs nothing on a quiet box.
 */
import { configure } from "@testing-library/react";
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();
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
      // The session the confirmed code opened, read for its token to write the place (step 1).
      me: async () => ({ username: "owner", totp_enabled: true, csrf_token: "csrf-test" }),
    },
  };
});

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh }) }));

// The form's two selects hold every country (about 250) and every IANA time zone (about 400), and
// each fireEvent renders both again in jsdom, as in `setup-form.test.tsx` (#2137): under load the
// form's first render took some 3 s and every field change up to 0.5 s, and this test ran out of
// its 20 s in the merge queue (20 Oct 2026). Each list keeps the guess (the United States, New
// York) and the default (the Netherlands, Amsterdam), so the guess must still be found in it and
// win over the default. The zones' spy is made per test, since the setup restores every spy after
// each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { SetupForm } from "./setup-form";
import {
  DEFAULT_REGION,
  getBaseCurrency,
  getInstallationRegion,
  setInstallationRegion,
} from "@/lib/installation-region";

const zone = vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions");

configure({ asyncUtilTimeout: 5000 });

/** How long the warm-up may take: the form's first render measured about 12 s under load. */
const WARM_UP_MS = 60_000;

/** How long the test may take: its steps measured 7 to 22 s under load, the warm-up paid. */
const TEST_MS = 60_000;

// The form's first render, drawn once and thrown away; it writes nothing until a step is submitted.
beforeAll(() => {
  const { unmount } = render(<SetupForm />);
  unmount();
}, WARM_UP_MS);

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
  zone.mockReturnValue({
    ...new Intl.DateTimeFormat("en").resolvedOptions(),
    timeZone: "America/New_York",
  });
  vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
});

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

describe("the first start", { timeout: TEST_MS }, () => {
  it("guesses the browser's place and writes it once the session exists", async () => {
    setup.mockResolvedValue({ provisioning_uri: "otpauth://totp/x?secret=A", secret: "A" });
    setupConfirm.mockResolvedValue({ recovery_codes: ["AAAA-1111"], recovery_key: "ABCD-EFGH" });
    regionWrite.mockResolvedValue({
      country: "US",
      timezone: "America/New_York",
      currency: "USD",
      bank_route: "simplefin",
      first_weekday: "sun",
      price_index: true,
      chosen: true,
      // The backend's first start (#1851): an empty ledger in the US takes the dollar as its base.
      base_currency: "USD",
      base_currency_fixed: false,
    });
    render(<SetupForm />);
    // The hidden native selects carry two countries and two zones, not some 650 options.
    expect(document.querySelectorAll("option")).toHaveLength(4);

    expect(screen.getByRole("combobox", { name: en.auth.countryLabel })).toHaveTextContent(
      "United States",
    );
    expect(screen.getByRole("combobox", { name: en.auth.timezoneLabel })).toHaveTextContent(
      "America/New York",
    );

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
    fireEvent.click(await screen.findByRole("button", { name: en.auth.recoveryConfirm }));

    // Written with the confirmed code, before the last step and its refresh.
    await waitFor(() =>
      expect(regionWrite).toHaveBeenCalledWith({ country: "US", timezone: "America/New_York" }),
    );
    expect(refresh).not.toHaveBeenCalled();
    // The backups' recovery key is the last step (#2081); it does not write the place again.
    fireEvent.click(await screen.findByRole("button", { name: en.auth.recoveryKeyConfirm }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(regionWrite).toHaveBeenCalledOnce();
    await waitFor(() => expect(getInstallationRegion().country).toBe("US"));
    // And every formatter writes the base the first start chose.
    expect(getBaseCurrency()).toBe("USD");
  });
});
