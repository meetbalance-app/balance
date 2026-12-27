/**
 * THE PHONE'S BANK CONNECTIONS VIEW SPEAKS FOR ITS OWN ROUTE (#2120, item 5).
 *
 * The list is Enable Banking's sessions (`/sync/list-sessions`), so on a SimpleFIN installation it
 * is always empty, and the view said "No bank connections yet." under an intro that had just said
 * the banks are listed on SimpleFIN Bridge's own page. A failed renewal linked Enable Banking's
 * setup guide on every route.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { BankRouteAnswer } from "@/lib/bank-route";
import { useSystemConfig } from "@/hooks/use-api";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null }),
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));

let sessions: unknown[] = [];
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSyncSessions: () => ({ data: { sessions }, isLoading: false }),
  };
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout: vi.fn(), status: { demo_instance: false } }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams("s=banks"),
}));

let answer: BankRouteAnswer = { route: "simplefin", country: "US" };
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => answer,
}));

const reconnect = vi.fn();
vi.mock("@/lib/reconnect-bank", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/reconnect-bank")>()),
  startBankReconnect: (...args: unknown[]) => reconnect(...args),
}));

import { MobileSettings } from "./mobile-settings";

const SESSION = {
  session_id: "s-1",
  aspsp_name: "ING",
  aspsp_country: "NL",
  psu_type: "personal",
  valid_until: "2026-12-01T00:00:00Z",
  accounts: [{ uid: "a-1" }],
  can_disconnect: true,
};

/** The renewal of the one listed bank, refused. */
async function failRenewal() {
  sessions = [SESSION];
  reconnect.mockResolvedValue({ ok: false, reason: "failed", error: new Error("refused") });
  render(<MobileSettings />);
  fireEvent.click(screen.getByRole("button", { name: /Reconnect/ }));
  await screen.findByText("Could not start the bank link.");
}

beforeEach(() => {
  sessions = [];
  reconnect.mockReset();
  vi.mocked(useSystemConfig).mockReturnValue({ data: undefined } as never);
});

describe("the phone's Bank connections view", () => {
  it("does not say 'No bank connections yet' on a SimpleFIN installation", () => {
    answer = { route: "simplefin", country: "US" };
    render(<MobileSettings />);
    expect(
      screen.getByText("Your banks link through SimpleFIN Bridge and are listed on its own page."),
    ).toBeInTheDocument();
    expect(screen.queryByText("No bank connections yet.")).toBeNull();
  });

  it("still says it where Enable Banking is the bank link", () => {
    answer = { route: "enable_banking", country: "NL" };
    render(<MobileSettings />);
    expect(screen.getByText("No bank connections yet.")).toBeInTheDocument();
  });

  it.each([
    ["simplefin", "US"],
    ["import", "JP"],
  ] as const)(
    "links no Enable Banking guide after a failed renewal on the %s route",
    async (route, country) => {
      answer = { route, country };
      await failRenewal();
      expect(screen.queryByRole("link", { name: /Enable Banking setup guide/ })).toBeNull();
    },
  );

  it("links Enable Banking's guide after a failed renewal on its own route", async () => {
    answer = { route: "enable_banking", country: "NL" };
    await failRenewal();
    expect(screen.getByRole("link", { name: /Enable Banking setup guide/ })).toHaveAttribute(
      "href",
      expect.stringContaining("enable-banking.md"),
    );
  });

  /* A hosted reader runs no server (launch audit, hosted onboarding): the self-hosting guide is
     not theirs, and their bank link is set up in the app's settings. */
  it("links the app's own bank settings instead on a hosted Balance", async () => {
    answer = { route: "enable_banking", country: "NL" };
    vi.mocked(useSystemConfig).mockReturnValue({ data: { deployment: "cloud" } } as never);
    await failRenewal();
    expect(screen.queryByRole("link", { name: /Enable Banking setup guide/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Set up Enable Banking" })).toHaveAttribute(
      "href",
      "/settings/enable-banking",
    );
  });
});
