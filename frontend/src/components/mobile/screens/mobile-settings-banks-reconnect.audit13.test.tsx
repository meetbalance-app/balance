/**
 * audit13 MOB: on the phone's Bank connections view, Reconnect on an account that has no bank
 * session behind it does NOTHING. `GET /sync/list-sessions` lists every linked account without a
 * stored session as its own entry (`source: "database_only"`, `aspsp_name: null`,
 * `reconnect_required: true`; sync.py:983-1015) - every account of a consent the reader
 * disconnected, for one (the session row goes, the Account rows stay). The phone's
 * `reconnect()` returns on `if (!name) return;` (mobile-settings.tsx:1119): no request, no
 * dialog, no sentence. The desktop's Renew opens the bank picker for exactly this case
 * (accounts-panel.tsx:718-727, `if (!soonest?.aspsp_name) { openConnect(false); return; }`).
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { BankRouteAnswer } from "@/lib/bank-route";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null }),
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));

const sync = { sessions: [] as unknown[] };
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSyncSessions: () => ({
      data: { sessions: sync.sessions, total: sync.sessions.length },
      isError: false,
      isLoading: false,
    }),
    useSimpleFinStatus: actual.useSimpleFinStatus,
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

const nav = { params: new URLSearchParams("s=banks") };
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

const answer: BankRouteAnswer = { route: "enable_banking", country: "NL" };
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => answer,
}));

const started = vi.fn(async () => ({ ok: true as const }));
vi.mock("@/lib/reconnect-bank", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/reconnect-bank")>()),
  startBankReconnect: (...args: unknown[]) => started(...(args as [])),
}));

import { MobileSettings } from "./mobile-settings";
import en from "@/lib/i18n/messages/en.json";
import userEvent from "@testing-library/user-event";

/** What the server lists for a linked account with no stored session (sync.py:997-1015). */
const DB_ONLY = {
  session_id: "db-only:acc_ing_1",
  accounts: [
    {
      uid: "acc_ing_1",
      name: "ING Betaalrekening",
      iban: "NL91INGB0001234567",
      identification: null,
      account_id: "acc_ing_1",
    },
  ],
  valid_until: null,
  reconnect_required: true,
  no_accounts_from_bank: false,
  aspsp_name: null,
  aspsp_country: null,
  can_disconnect: false,
  source: "database_only",
};

beforeEach(() => {
  // The bank picker asks for the country's banks when it opens; the case is about the tap.
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify({ aspsps: ["ING"] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    ),
  );
  started.mockClear();
  sync.sessions = [DB_ONLY];
  nav.params = new URLSearchParams("s=banks");
});

describe("audit13 MOB: Reconnect on the phone's bank list does what it says", () => {
  it("starts a new link for an account whose session is gone", async () => {
    render(<MobileSettings />);
    const button = screen.getByRole("button", { name: en.mobile.banksReconnect });
    await userEvent.click(button);
    const dialogs = screen.queryAllByRole("dialog");
    expect(
      started.mock.calls.length + dialogs.length,
      `the row "${en.mobile.banksUnknown}" (1 account, reconnect required) offers Reconnect; the tap sent nothing ` +
        `(startBankReconnect calls: ${started.mock.calls.length}) and opened nothing (dialogs: ${dialogs.length}); ` +
        `the desktop's Renew opens the bank picker here`,
    ).toBeGreaterThan(0);
    // The desktop's answer for this row: the bank picker, not a renewal of a bank it cannot name.
    expect(started).not.toHaveBeenCalled();
    expect(await screen.findByRole("dialog", { name: en.connectBank.title })).toBeInTheDocument();
  });

  it("control: a row with its bank's name starts the renewal", async () => {
    sync.sessions = [
      {
        ...DB_ONLY,
        session_id: "s-ing",
        aspsp_name: "ING",
        aspsp_country: "NL",
        source: "session",
        can_disconnect: true,
      },
    ];
    render(<MobileSettings />);
    await userEvent.click(screen.getByRole("button", { name: en.mobile.banksReconnect }));
    expect(started).toHaveBeenCalledTimes(1);
  });
});
