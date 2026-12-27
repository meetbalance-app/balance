/**
 * THE PHONE'S BANK CONNECTIONS ROW SPEAKS FOR THE INSTALLATION'S OWN ROUTE (#2158, item 1).
 *
 * The hub's row counted Enable Banking's sessions whatever the route, so a SimpleFIN installation
 * with a working bridge read "0 active connections", and an import-only one the same. On SimpleFIN
 * the row now gives the bridge's own state, on import the route, and the count only where Enable
 * Banking is the bank link. Where only import reaches, the view behind the row says "No bank
 * connections yet." no more either: the desktop's panel draws nothing there (#1932).
 *
 * The SimpleFIN status is the real hook, answered as a server would, so a hub that asked it on
 * another route would meet the network brake.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { BankRouteAnswer } from "@/lib/bank-route";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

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

const nav = { params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

let answer: BankRouteAnswer = { route: "simplefin", country: "US" };
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => answer,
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

/** What `GET /simplefin/status` answers, with one account per name under each institution. */
function bridge(over: { connected: boolean; revoked?: boolean; institutions?: string[][] }) {
  return {
    connected: over.connected,
    connected_at: over.connected ? "2026-10-01T09:00:00Z" : null,
    revoked: over.revoked ?? false,
    revoked_message: null,
    last_sync_at: null,
    last_error: null,
    errors: [],
    institutions: (over.institutions ?? []).map((accounts, i) => ({
      name: `Bank ${i + 1}`,
      url: null,
      accounts: accounts.map((name) => ({ id: name, name })),
    })),
    history_complete: true,
    requests_last_day: 0,
    request_budget: 24,
    next_request_at: null,
    next_sync_at: null,
    has_manual_accounts: false,
  };
}

/** The Bank connections row's description, once it has stopped saying nothing yet. */
async function banksRow(expected: string | RegExp): Promise<HTMLElement> {
  const row = await vi.waitFor(() => {
    const found = document.querySelector<HTMLElement>('[data-settings-row="banks"]');
    if (!found) throw new Error("no Bank connections row");
    within(found).getByText(expected);
    return found;
  });
  return row;
}

beforeEach(() => {
  sync.sessions = [];
  nav.params = new URLSearchParams();
});

describe("the phone's Bank connections row", () => {
  it("gives SimpleFIN Bridge's state on its route, not a count of no sessions", async () => {
    answer = { route: "simplefin", country: "US" };
    answerFetches({
      "/api/v1/simplefin/status": bridge({
        connected: true,
        institutions: [["Checking", "Savings"], ["Card"]],
      }),
    });
    render(<MobileSettings />);
    const row = await banksRow("Connected · 3 accounts");
    expect(within(row).queryByText(/active connection/)).toBeNull();
  });

  it("says SimpleFIN refused access where it did", async () => {
    answer = { route: "simplefin", country: "US" };
    answerFetches({
      "/api/v1/simplefin/status": bridge({ connected: true, revoked: true, institutions: [["A"]] }),
    });
    render(<MobileSettings />);
    await banksRow("SimpleFIN refused access; the sync has stopped.");
  });

  it("says the bridge is not connected before it is", async () => {
    answer = { route: "simplefin", country: "US" };
    answerFetches({ "/api/v1/simplefin/status": bridge({ connected: false }) });
    render(<MobileSettings />);
    const row = await banksRow("SimpleFIN Bridge is not connected");
    expect(within(row).queryByText(/active connection/)).toBeNull();
  });

  it("gives the dash and the hub's error when the bridge's state cannot be read (#1788)", async () => {
    answer = { route: "simplefin", country: "US" };
    answerFetches({ "/api/v1/simplefin/status": NO_ANSWER });
    render(<MobileSettings />);
    /* THE READ HAS FAILED FIRST (#2189). The row says the dash while the read is still on its way
       too, so a wait for the dash ended before the failure and left the button to a one-second
       role query, which polled the whole hub and timed out at a load of 39. The hub's error is
       one selector; the row and the button are read once it stands. */
    const error = await vi.waitFor(() => {
      const found = document.querySelector<HTMLElement>('[role="alert"]');
      if (!found) throw new Error("the hub does not say a read failed yet");
      return found;
    });
    expect(within(error).getByRole("button", { name: /try again/i })).toBeInTheDocument();
    const row = await banksRow("—");
    expect(within(row).queryByText(/connected|active connection/i)).toBeNull();
  });

  it("names the route where only a statement import reaches", async () => {
    answer = { route: "import", country: "JP" };
    render(<MobileSettings />);
    const row = await banksRow("No bank link in Japan yet");
    expect(within(row).queryByText(/active connection/)).toBeNull();
  });

  it("still counts Enable Banking's sessions on its route, and asks SimpleFIN nothing", async () => {
    answer = { route: "enable_banking", country: "NL" };
    sync.sessions = [SESSION, { ...SESSION, session_id: "s-2" }];
    render(<MobileSettings />);
    await banksRow("2 active connections");
  });
});

describe("the phone's Bank connections view where only import reaches", () => {
  it("draws no 'No bank connections yet', only the route's sentence", async () => {
    answer = { route: "import", country: "JP" };
    nav.params = new URLSearchParams("s=banks");
    render(<MobileSettings />);
    expect(document.querySelector('[data-bank-route="import"]')).not.toBeNull();
    expect(screen.queryByText("No bank connections yet.")).toBeNull();
  });

  it("still lists a session that stands there", () => {
    answer = { route: "import", country: "JP" };
    sync.sessions = [SESSION];
    nav.params = new URLSearchParams("s=banks");
    render(<MobileSettings />);
    expect(screen.getByText("ING")).toBeInTheDocument();
  });
});
