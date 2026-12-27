/**
 * APP LOCK CAN BE SWITCHED ON FROM A PHONE (#137).
 *
 * `docs/help/security.md` promises it under the heading "App lock, on a phone", and it was the one
 * thing a phone could not do. `AppLockGate` locks this shell and the state is per-device
 * `localStorage`, so the lock itself worked from the day it shipped; `auth-gate.tsx` hands every
 * viewport under 768px to `MobileAppShell`, and its settings `View` union had no app-lock entry —
 * not even the "manage on a larger screen" fallback, which would at least have been honest.
 *
 * THIS IS THE ISSUE'S OWN ACCEPTANCE SENTENCE, built as written: *"renders `MobileSettings` at
 * 392px, finds an 'App lock' row, opens it, and asserts its enable button calls
 * `registerAppLockPasskey`."*
 *
 * IT ASSERTS THE LIBRARY CALL, NOT THE BUTTON. A test that only checked a button appeared would
 * pass on a row that opens a view drawing the right words over nothing — which is precisely the
 * shape #137 is about, since the promise in the help page was already there.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";

const registerAppLockPasskey = vi.fn();
const lockState = { enabled: false, credentialId: null as string | null };
/* A SWITCH, NOT `vi.resetModules()`. Re-importing the screen to change one stub also re-imports
   the providers `renderWithI18n` wrapped it in, and the component then throws "useI18n must be
   used within an I18nProvider" — a failure about the test's own plumbing, not about the screen. */
const support = { passkeys: true };

vi.mock("@/lib/security/app-lock", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/security/app-lock")>();
  return {
    isAppLockSupported: () => support.passkeys,
    readAppLockState: () => lockState,
    subscribeAppLockEvents: () => () => {},
    registerAppLockPasskey: (...args: unknown[]) => registerAppLockPasskey(...args),
    disableAppLock: () => ({ enabled: false, credentialId: null }),
    // The real one (#1583): which failure gets which sentence is the screen's to get right.
    isPasskeyAlreadyOnDevice: actual.isPasskeyAlreadyOnDevice,
  };
});

/* The hub reads a dozen queries to build its row descriptions; none of them is this test's
   subject, so one stub answers for all of them rather than a table that rots separately. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
/* Settings → System's answer, which App lock reads to know whether it may offer a passkey (#2083). */
const connection: { data: unknown; isLoading: boolean } = { data: undefined, isLoading: false };
vi.mock("@/hooks/queries/system", () => ({
  useSystemVersion: () => ({ data: undefined }),
  useSystemHealth: () => ({ data: undefined }),
  useSystemConnection: () => connection,
  useSystemConfig: () => ({ data: undefined }),
}));
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ user: null, logout: vi.fn() }) }));
const startBankReconnect = vi.fn();
vi.mock("@/lib/reconnect-bank", () => ({
  startBankReconnect: (...args: unknown[]) => startBankReconnect(...args),
}));

const params = new URLSearchParams();
const replace = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => params,
}));

import * as useApi from "@/hooks/use-api";
import { Envelopes, MobileSettings } from "./mobile-settings";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => {
  // The hub asks the installation's bank route (#1932), answered by nothing, as in CI (#1907).
  answerFetches({ "/api/v1/region": NO_ANSWER });
  registerAppLockPasskey.mockReset().mockResolvedValue({ enabled: true, credentialId: "cred_1" });
  replace.mockReset();
  connection.data = undefined;
  connection.isLoading = false;
  support.passkeys = true;
  params.delete("s");
  window.innerWidth = 392;
});

describe("app lock on a phone", () => {
  it("offers a row for it in the settings hub", () => {
    render(<MobileSettings />);
    expect(screen.getByText(/app lock/i)).toBeInTheDocument();
  });

  it("registers a passkey when the reader enables it", async () => {
    /* Opening the view through the URL parameter rather than a click, because that is what the row
       does — "which section is open lives in the URL, not in state" (#528) — and a test that
       clicked would be asserting the router mock rather than the screen. */
    params.set("s", "applock");
    render(<MobileSettings />);

    const enable = screen.getByRole("button", { name: /enable passkey lock/i });
    fireEvent.click(enable);

    /* The password and the code first (#1353): the step-up panel opens and runs the registration. */
    fireEvent.change(await screen.findByLabelText(/current password/i), {
      target: { value: "pw-1353" },
    });
    fireEvent.change(screen.getByLabelText(/verification code/i), { target: { value: "123456" } });
    const confirm = screen.getAllByRole("button", { name: /enable passkey lock/i }).at(-1)!;
    fireEvent.click(confirm);

    await waitFor(() => expect(registerAppLockPasskey).toHaveBeenCalledTimes(1));
    expect(registerAppLockPasskey).toHaveBeenCalledWith("balance-user", {
      currentPassword: "pw-1353",
      totpCode: "123456",
    });
  });

  it("says the device already has a passkey when the browser reports one (#1583)", async () => {
    registerAppLockPasskey.mockRejectedValue(new DOMException("known", "InvalidStateError"));
    params.set("s", "applock");
    render(<MobileSettings />);

    fireEvent.click(screen.getByRole("button", { name: /enable passkey lock/i }));
    fireEvent.change(await screen.findByLabelText(/current password/i), {
      target: { value: "pw-1583" },
    });
    fireEvent.change(screen.getByLabelText(/verification code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getAllByRole("button", { name: /enable passkey lock/i }).at(-1)!);

    expect(
      await screen.findByText(/This device already has a passkey for your account/),
    ).toBeInTheDocument();
  });

  it("says so plainly where passkeys are not available, instead of offering a button that cannot work", async () => {
    support.passkeys = false;
    params.set("s", "applock");
    render(<MobileSettings />);

    await waitFor(() =>
      expect(screen.getByText(/does not support WebAuthn passkeys/i)).toBeInTheDocument(),
    );
    expect(screen.queryByRole("button", { name: /enable passkey lock/i })).toBeNull();
  });

  it("offers no passkey on the box's own address behind a proxy, and says why (#2083)", () => {
    connection.data = { reach: "proxy", passkey_notice: "past_the_proxy" };
    params.set("s", "applock");
    render(<MobileSettings />);
    expect(screen.queryByRole("button", { name: /enable passkey lock/i })).toBeNull();
    expect(
      screen.getByText("Passkeys work through your own domain, not through this address."),
    ).toBeInTheDocument();
  });

  it("offers no passkey while the connection answer is still on its way (#2166)", () => {
    connection.isLoading = true;
    params.set("s", "applock");
    render(<MobileSettings />);
    expect(screen.queryByRole("button", { name: /enable passkey lock/i })).toBeNull();
  });

  it("offers no passkey where its name does not fit this visit, and says why (#2166)", () => {
    connection.data = {
      reach: "direct",
      passkey_name: "balance.example.org",
      visit_name: "192.0.2.10",
      passkey_notice: "cannot_add",
    };
    params.set("s", "applock");
    render(<MobileSettings />);
    expect(screen.queryByRole("button", { name: /enable passkey lock/i })).toBeNull();
    expect(
      screen.getByText(
        /A passkey cannot be added from this address\. The passkey name is balance\.example\.org, and this visit comes in on 192\.0\.2\.10\./,
      ),
    ).toBeInTheDocument();
  });
});

describe("the sorting row", () => {
  it("says what the screen behind it does, not an ML threshold (#1313)", () => {
    render(<MobileSettings />);

    expect(screen.getByText("How your transactions are sorted")).toBeInTheDocument();
    expect(screen.queryByText(/ML threshold/i)).toBeNull();
  });
});

describe("the envelopes on a phone (#1538)", () => {
  it("says there are none yet instead of three totals of nothing", () => {
    /* A fresh instance read Budgeted, Spent and Available as three zeros over no envelope at all.
       The sentence is the one the desktop board says in the same case. */
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: { items: [], total_budgeted: 0, total_spent: 0, total_available: 0 },
    } as never);
    render(<Envelopes />);

    expect(screen.getByText("No envelopes yet.")).toBeInTheDocument();
    expect(screen.queryByText("Budgeted")).toBeNull();
  });
});

/**
 * A FAILED READ IS NOT A ZERO (#1788). Measured by `e2e/bad-api-answers.spec.ts` at 390 px: with
 * every read failing, the hub said "0 active connections", "0 categories" and "€0 budgeted this
 * month", and `/budgets` drew "Budgeted €0" over two dashes — figures nobody received, with no
 * sentence saying so. And an accounts answer that is not a list reached `.filter` and took the
 * shell down.
 */
describe("the settings hub and the envelopes when their reads fail (#1788)", () => {
  const HUB_READS = [
    "useCategories",
    "useAccounts",
    "useSyncSessions",
    "useBudgetEnvelopes",
    "useNotificationChannels",
  ] as const;
  const failed = { data: undefined, isError: true, isLoading: false, refetch: vi.fn() };

  afterEach(() => {
    // Back to the file's blanket stub, so no answer given here reaches another test.
    for (const hook of HUB_READS) vi.mocked(useApi[hook]).mockReset();
  });

  it("says the hub could not be updated, and prints no count it did not receive", () => {
    for (const hook of HUB_READS) vi.mocked(useApi[hook]).mockReturnValue(failed as never);
    render(<MobileSettings />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    const shown = document.body.textContent ?? "";
    expect(shown).not.toMatch(/\b0 (active|savings|categor|channel)/);
    expect(shown).not.toContain(formatEur(0, "row"));
  });

  it("still counts what it did receive", () => {
    // The non-vacuity half: an answered list keeps its count, and no sentence is shown.
    vi.mocked(useApi.useCategories).mockReturnValue({
      data: [{ id: "c1" }, { id: "c2" }],
      isError: false,
    } as never);
    render(<MobileSettings />);

    expect(screen.getByText("2 categories")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reads an accounts answer that is not a list as empty, under the sentence", () => {
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: { items: [{ id: "a1", is_manual: true }] },
      isError: false,
    } as never);
    render(<MobileSettings />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
  });

  it.each([
    ["failed", failed],
    ["answered in the wrong shape", { data: { items: [{ id: "a1", is_manual: true }] } }],
  ])("the manual accounts say so when the accounts read %s", (_what, answer) => {
    vi.mocked(useApi.useAccounts).mockReturnValue(answer as never);
    params.set("s", "manual");
    render(<MobileSettings />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.mobile.manualEmpty)).toBeNull();
  });

  it.each([
    ["failed", failed],
    ["answered in the wrong shape", { data: [{ items: [] }], isError: false }],
  ])("says the envelopes could not be updated when the board read %s", (_what, answer) => {
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue(answer as never);
    render(<Envelopes />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText("Budgeted")).toBeNull();
    expect(screen.queryByText(en.settingsEnvelopes.noEnvelopes)).toBeNull();
  });
});

describe("a renewal that fails shows its request id (#2071)", () => {
  afterEach(() => {
    vi.mocked(useApi.useSyncSessions).mockReset();
    startBankReconnect.mockReset();
  });

  it("draws the id inside the reconnect card", async () => {
    params.set("s", "banks");
    vi.mocked(useApi.useSyncSessions).mockReturnValue({
      data: {
        sessions: [
          {
            session_id: "sess-1",
            aspsp_name: "Testbank",
            aspsp_country: "NL",
            psu_type: "personal",
            source: "enable_banking",
            valid_until: "2027-01-01",
            can_disconnect: true,
            accounts: [],
          },
        ],
      },
      isLoading: false,
    } as never);
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "failed",
      error: new ApiError(500, "Internal server error.", undefined, "reqphone1"),
    });
    render(<MobileSettings />);

    fireEvent.click(screen.getByRole("button", { name: en.mobile.banksReconnect }));

    const sentence = await screen.findByText(en.connectBank.startFailed);
    expect(within(sentence.parentElement!).getByText("reqphone1")).toBeVisible();
    expect(sentence.textContent).not.toContain("reqphone1");
  });
});
