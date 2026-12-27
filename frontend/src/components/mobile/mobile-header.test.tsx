/**
 * On a phone, a sync that FAILED must not look like a sync that found nothing (#527).
 *
 * The row took the bare `mutate` and called `triggerSync()` with no handler for a rejection, and
 * read `is_syncing` from the status and nothing else. So both ways a sync can fail — the request
 * that starts it, and the run itself — ended with the row back at its resting label: the same
 * screen a successful sync with no new transactions leaves behind. The desktop header reports
 * both, in danger ink, with the reason.
 *
 * The mutation is faked at the hook boundary rather than at the network, because what is under
 * test is what the component does WITH a failure, not TanStack's rejection path.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderWithI18n, screen, fireEvent } from "@/test/render";
import type { ActivityRecent, DashboardAlert, DashboardInsight, SyncStatus } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";

const syncFails = { current: false };
const status = { current: null as Partial<SyncStatus> | null };
const triggered = vi.fn();
const push = vi.fn();
const strip = { current: undefined as { open_with_impact: number } | undefined };
const recent = { current: undefined as ActivityRecent | undefined };
const alerts = { current: [] as DashboardAlert[] };
const insights = { current: [] as DashboardInsight[] };

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-api", () => ({
  useTriggerSync: () => ({
    isPending: false,
    // What `useMutation`'s `mutate` does: run, then hand the outcome to the per-call callbacks.
    mutate: (_vars?: unknown, opts?: { onError?: (e: Error) => void }) => {
      triggered();
      if (syncFails.current) opts?.onError?.(new Error("Bank refused the request"));
    },
  }),
  useSyncStatus: () => ({ data: status.current }),
  useDashboardAlerts: () => ({ data: alerts.current }),
  useDashboardInsights: () => ({ data: insights.current }),
  useAcknowledgeDashboardAlert: () => ({ mutate: vi.fn() }),
  useQuestionsStrip: () => ({ data: strip.current }),
  /* THE REAL SHAPE, not a stub returning a query object. `useCategoryName` returns a RESOLVER —
     `(id, fallback) => string` — and the notification title calls it. A blanket `vi.fn()` here
     would hand back undefined and the sheet would throw on the first alert carrying a category. */
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));
vi.mock("@/hooks/queries/activity", () => ({
  useRecentActivity: () => ({ data: recent.current }),
}));

/* The two panels are the desktop's own and are measured where they live; what this file measures
   is that the phone's sheet opens them. */
vi.mock("@/components/auth/recovery-codes-panel", () => ({
  RecoveryCodesPanel: ({ open }: { open: boolean }) =>
    open ? <div data-testid="recovery-codes-panel" /> : null,
}));
vi.mock("@/components/auth/totp-reenroll-panel", () => ({
  TotpReenrollPanel: ({ open }: { open: boolean }) =>
    open ? <div data-testid="two-step-panel" /> : null,
}));

import { MobileHeader } from "./mobile-header";

function openAccountSheet() {
  renderWithI18n(<MobileHeader />);
  fireEvent.click(screen.getByLabelText("Account"));
}

beforeEach(() => {
  syncFails.current = false;
  status.current = null;
  triggered.mockClear();
  push.mockClear();
  strip.current = undefined;
  recent.current = undefined;
  alerts.current = [];
  insights.current = [];
  window.localStorage.removeItem("balance.locale");
});

describe("the phone's sync row", () => {
  it("says nothing about failure when the sync starts cleanly", () => {
    openAccountSheet();
    // The row opens its list (#1454); "Sync now" at the list's foot is what the row's tap did.
    fireEvent.click(screen.getByText("Sync"));
    fireEvent.click(screen.getByText("Sync now"));
    expect(triggered).toHaveBeenCalled();
    expect(screen.queryByText(/Sync failed|refused/)).toBeNull();
  });

  it("reports a request that was refused", () => {
    syncFails.current = true;
    openAccountSheet();
    fireEvent.click(screen.getByText("Sync"));
    fireEvent.click(screen.getByText("Sync now"));
    expect(screen.getByText("Bank refused the request")).toBeInTheDocument();
  });

  it("reports a run that failed after it started", () => {
    // The commoner failure: the POST is accepted and the background run dies. No callback fires
    // for this one — it arrives in the activity list the row reads (#1454).
    recent.current = {
      running: [],
      finished: [
        {
          id: "event:4",
          kind: "sync",
          finished_at: new Date().toISOString(),
          failed: true,
          detail: { error: "Consent expired" },
        },
      ],
    };
    openAccountSheet();
    expect(screen.getByText("Consent expired")).toBeInTheDocument();
  });

  it("falls back to a stated failure when the run reports no reason", () => {
    recent.current = {
      running: [],
      finished: [
        {
          id: "event:5",
          kind: "sync",
          finished_at: new Date().toISOString(),
          failed: true,
          detail: {},
        },
      ],
    };
    openAccountSheet();
    expect(screen.getByText("Sync failed")).toBeInTheDocument();
  });

  it("says what a running sync is doing, not only that it runs (#1187)", () => {
    status.current = {
      is_syncing: true,
      phase: "transactions",
      progress_message: "Fetching transactions 3/6",
      current_account_name: "Boodschappen",
      transactions_synced: 120,
    };
    openAccountSheet();
    expect(
      screen.getByText("Fetching transactions · Boodschappen · 120 transactions"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/3\/6/)).toBeNull();
  });

  it("keeps a failure on the row until the list under it is opened (#1454)", () => {
    recent.current = {
      running: [],
      finished: [
        {
          id: "event:4",
          kind: "sync",
          finished_at: new Date().toISOString(),
          failed: true,
          detail: { error: "Consent expired" },
        },
      ],
    };
    openAccountSheet();
    expect(document.querySelector("[data-row-dot]"), "her danger dot on the glyph").not.toBeNull();
    fireEvent.click(screen.getByText("Sync failed"));
    expect(screen.getByText("Last 24 hours")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sync now" })).toBeInTheDocument();
    expect(document.querySelector("[data-row-dot]"), "opened is read").toBeNull();
  });

  it("carries the import the server runs, counted in rows (#1454, #1541)", () => {
    recent.current = {
      running: [{ kind: "import", phase: "save", done: 1240, total: 3000, file: "ing-2026.csv" }],
      finished: [],
    };
    openAccountSheet();
    expect(screen.getByText("Importing")).toBeInTheDocument();
    expect(screen.getByText("1,240 of 3,000")).toBeInTheDocument();
    expect(document.querySelector("[data-row-progress]")?.getAttribute("data-row-progress")).toBe(
      "41",
    );
  });
});

/**
 * THE PHONE'S DOOR TO QUESTIONS (#1377). Nothing on the phone led to /questions — not a tab, the
 * dashboard, this bell or the engine view. The desktop bell's panel opens with "{n} questions about
 * your spending"; the phone's sheet now does too, off the same strip, and the dot counts it.
 */
describe("the questions line in the phone's bell", () => {
  const bell = () => screen.getByLabelText("Notifications");

  it("opens the question screen from the sheet", () => {
    strip.current = { open_with_impact: 3 };
    renderWithI18n(<MobileHeader />);
    fireEvent.click(bell());
    fireEvent.click(screen.getByText("3 questions about your spending"));
    expect(push).toHaveBeenCalledWith("/questions");
  });

  it("is content: the bell carries its dot and the sheet is not 'all caught up'", () => {
    strip.current = { open_with_impact: 1 };
    renderWithI18n(<MobileHeader />);
    expect(bell().querySelector("span")).not.toBeNull();
    fireEvent.click(bell());
    expect(screen.queryByText("You're all caught up.")).toBeNull();
  });

  it("draws no line and lights no dot with nothing to ask", () => {
    strip.current = { open_with_impact: 0 };
    renderWithI18n(<MobileHeader />);
    expect(bell().querySelector("span")).toBeNull();
    fireEvent.click(bell());
    expect(screen.queryByText(/questions? about your spending/)).toBeNull();
    expect(screen.getByText("You're all caught up.")).toBeInTheDocument();
  });
});

/**
 * THE ACCOUNT'S SECURITY ON A PHONE (#1377). The desktop account menu carries recovery codes,
 * two-step verification and devices and sessions; the phone's sheet carried none of them.
 */
describe("the phone's account sheet and the account's security", () => {
  it("opens the recovery codes the desktop menu opens", () => {
    openAccountSheet();
    fireEvent.click(screen.getByText("Recovery codes"));
    expect(screen.getByTestId("recovery-codes-panel")).toBeInTheDocument();
  });

  it("opens two-step verification's new authenticator", () => {
    openAccountSheet();
    fireEvent.click(screen.getByText("Two-step verification"));
    expect(screen.getByTestId("two-step-panel")).toBeInTheDocument();
  });

  it("routes to the phone's devices list", () => {
    openAccountSheet();
    fireEvent.click(screen.getByText("Devices and sessions"));
    expect(push).toHaveBeenCalledWith("/settings?s=sessions");
  });
});

/* THE PHONE'S BELL SPEAKS THE READER'S LANGUAGE (#2227, item 4). The sheet printed the backend's
   `label` and `message` as sent, which are English, while the desktop's list builds each kind's
   sentence from translated keys: a Dutch reader saw "3 past month(s) never closed" on the phone and
   "3 oude maanden staan nog open" on the desktop. */
describe("the phone's notification sheet in Dutch", () => {
  const unclosed: DashboardAlert = {
    id: "month_unclosed",
    kind: "month_unclosed",
    severity: "warning",
    label: "3 past month(s) never closed",
    amount: 3,
    limit: null,
    pct: null,
    message: "Balance closes them itself, after a copy, at its next start.",
    category_id: null,
    account_id: null,
  } as DashboardAlert;

  it("names an open month the way the desktop does, not in the backend's English", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    alerts.current = [unclosed];
    renderWithI18n(<MobileHeader />);
    // The Dutch dictionary loads after the first paint, so the bell is found once it speaks Dutch.
    fireEvent.click(await screen.findByLabelText(nl.header.notificationsAria));

    expect(
      screen.getByText(nl.alerts.monthUnclosed_plural.replace("{count}", "3")),
    ).toBeInTheDocument();
    expect(screen.getByText(nl.alerts.monthUnclosedDetail_plural)).toBeInTheDocument();
    expect(screen.queryByText(/never closed/)).toBeNull();
    expect(screen.queryByText(/after a copy/)).toBeNull();
  });

  it("keeps the backend's own words for a kind the desktop has no sentence for", () => {
    alerts.current = [
      { ...unclosed, id: "x", kind: "something_new" as DashboardAlert["kind"], label: "New kind" },
    ];
    renderWithI18n(<MobileHeader />);
    fireEvent.click(screen.getByLabelText("Notifications"));

    expect(screen.getByText("New kind")).toBeInTheDocument();
    expect(screen.getByText(unclosed.message!)).toBeInTheDocument();
  });
});

/* THE PHONE'S INSIGHTS SPEAK THE READER'S LANGUAGE TOO (#2239, item 2). The sheet printed each
   insight's `text` as sent, which is English, while the desktop builds the sentence from the
   insight's params through translated keys. */
describe("the phone's insights in Dutch", () => {
  const delay: DashboardInsight = {
    base_currency: "EUR",
    id: "salary_delay",
    type: "salary_delay",
    text: "Salary not received (3 working days late)",
    severity: "warning",
    value: 3,
    params: { days: 3 },
  } as DashboardInsight;

  it("words a known insight the way the desktop does, not in the backend's English", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    insights.current = [delay];
    renderWithI18n(<MobileHeader />);
    fireEvent.click(await screen.findByLabelText(nl.header.notificationsAria));

    expect(
      screen.getByText(nl.insights.pill_salary_delay.replace("{days}", "3")),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Salary not received/)).toBeNull();
  });

  it("keeps the backend's text for an insight without params", () => {
    insights.current = [{ ...delay, params: null }];
    renderWithI18n(<MobileHeader />);
    fireEvent.click(screen.getByLabelText("Notifications"));

    expect(screen.getByText(delay.text)).toBeInTheDocument();
  });
});
