/**
 * THE PUSH COLUMN OFFERS ONLY WHAT IS SENT, AND A REFUSED SAVE IS UNDONE OUT LOUD (#1628).
 *
 * Two defects in one grid. It drew a push switch on every row, including the weekly copilot digest
 * (which the server refuses with a 422, because it is not a push trigger) and the bank disconnect
 * (which nothing ever sends to a device). And a PATCH that failed left the switch where the reader
 * had put it, said nothing, and made every later switch send the refused set again: the grid
 * stopped saving until the page was reloaded.
 *
 * THE SWITCHES ARE THIS BROWSER'S OWN (#2065). The grid read the first active row of the list,
 * which holds every device, so a browser with no subscription of its own showed and changed
 * another device's events, and with push switched off server-side it drew live switches under the
 * line that says push is not available.
 *
 * The API is mocked at the module boundary and React Query is real, so the mutation's own error
 * path is what runs. `pushState` is what this browser's push hook says, read on every render.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { configure } from "@testing-library/react";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";

const { listSubscriptions, updateTriggers, subscribe, topicState, pushState } = vi.hoisted(() => ({
  listSubscriptions: vi.fn(),
  updateTriggers: vi.fn(),
  subscribe: vi.fn(),
  topicState: vi.fn(),
  pushState: {} as Record<string, unknown>,
}));

vi.mock("@/lib/api", () => ({
  api: {
    notifications: {
      listSubscriptions: () => listSubscriptions(),
      updateTriggers: (id: number, triggers: string) => updateTriggers(id, triggers),
      testPush: vi.fn(),
    },
  },
}));
vi.mock("@/hooks/queries/system", () => ({
  useSystemConfig: () => ({ data: { low_balance_threshold: 25, low_balance_auto: true } }),
  useUpdateSystemConfig: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/queries/dashboard", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/dashboard")>()),
  useRecurringExpenses: () => ({ data: [] }),
}));
vi.mock("@/hooks/queries/budgets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/budgets")>()),
  useBudgetEnvelopes: () => ({ data: { items: [] } }),
}));
vi.mock("@/hooks/use-web-push", () => ({
  useWebPush: () => ({
    state: { ...pushState },
    subscribe: (triggers: string) => subscribe(triggers),
    unsubscribe: vi.fn(),
    updateTriggers: vi.fn(),
  }),
}));
// The topic's state line goes into the chrome's context, not the DOM, so the hook is watched.
vi.mock("@/components/settings/settings-chrome", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/settings/settings-chrome")>()),
  useSettingsTopicState: (state: unknown) => topicState(state),
}));

import { NotificationMatrixSection } from "./notification-matrix";

const PHONE = {
  id: 7,
  endpoint: "https://push.invalid/phone",
  user_agent: null,
  triggers: "budget,sync_error",
  is_active: true,
};
const SENT = [
  "Large expense",
  "Upcoming bill",
  "Bank connection expiring",
  "Sync error",
  "Daily digest",
];
const FAILED = "Something went wrong. Please try again.";

// A loaded runner can take longer than the 1 s default for the first fetch and render (queue flake, 20 Oct).
configure({ asyncUtilTimeout: 5000 });

/* Found by its label, held to the switch role by the selector: a role lookup works out the role
   and name of every element of the grid, which under load can eat most of a waitFor's budget on
   its own (the phone settings hub's 404 test, #2490). The negatives below still ask by role. */
const pushSwitch = (event: string) =>
  screen.getByLabelText(`${event} push`, { selector: '[role="switch"]' });
const pushSwitches = () => screen.queryAllByRole("switch", { name: /\spush$/ });
const loaded = () =>
  waitFor(() => expect(pushSwitch("Budget overflow")).toHaveAttribute("aria-checked", "true"));
const stateLine = (line: string) =>
  waitFor(() => expect(topicState).toHaveBeenLastCalledWith({ line }));

beforeEach(() => {
  listSubscriptions.mockReset();
  updateTriggers.mockReset();
  subscribe.mockReset();
  topicState.mockReset();
  listSubscriptions.mockResolvedValue([PHONE]);
  for (const key of Object.keys(pushState)) delete pushState[key];
  Object.assign(pushState, {
    supported: true,
    enabled: true,
    vapidKey: "k",
    permission: "granted",
    subscribed: true,
    subscriptionId: 7,
    loading: false,
    triggers: "",
  });
});

describe("the push column", () => {
  it("draws a switch only where something sends the event", async () => {
    renderWithI18n(<NotificationMatrixSection />);
    await loaded();

    for (const event of SENT) {
      expect(pushSwitch(event)).toBeInTheDocument();
    }
    expect(screen.queryByRole("switch", { name: "Bank connection expired push" })).toBeNull();
    expect(screen.queryByRole("switch", { name: "Weekly copilot digest push" })).toBeNull();
  });

  it("undoes a refused save, says so, and does not send it again", async () => {
    updateTriggers.mockRejectedValueOnce(new Error("422 Unprocessable Entity"));
    updateTriggers.mockResolvedValueOnce({ ...PHONE, triggers: "budget,sync_error,large_debit" });
    renderWithI18n(<NotificationMatrixSection />);
    await loaded();

    fireEvent.click(pushSwitch("Daily digest"));

    const said = await screen.findByText(FAILED);
    expect(said).toHaveAttribute("role", "alert");
    expect(updateTriggers).toHaveBeenLastCalledWith(7, "budget,sync_error,daily_alerts");
    expect(pushSwitch("Daily digest")).toHaveAttribute("aria-checked", "false");

    // The next switch sends what the server holds plus its own change, not the refused set.
    await waitFor(() => expect(pushSwitch("Large expense")).not.toBeDisabled());
    fireEvent.click(pushSwitch("Large expense"));

    await waitFor(() => expect(updateTriggers).toHaveBeenCalledTimes(2));
    expect(updateTriggers).toHaveBeenLastCalledWith(7, "budget,sync_error,large_debit");
    expect(screen.queryByText(FAILED)).toBeNull();
  });
});

describe("the push column is this browser's own (#2065)", () => {
  const A = { ...PHONE, id: 7, triggers: "budget,sync_error" };
  const B = {
    ...PHONE,
    id: 9,
    endpoint: "https://push.invalid/laptop",
    triggers: "upcoming_bill,daily_alerts",
  };

  it("shows and changes the second subscription when this browser holds the second", async () => {
    listSubscriptions.mockResolvedValue([A, B]);
    pushState.subscriptionId = 9;
    updateTriggers.mockResolvedValue({ ...B, triggers: "upcoming_bill,daily_alerts,large_debit" });
    renderWithI18n(<NotificationMatrixSection />);

    await waitFor(() =>
      expect(pushSwitch("Upcoming bill")).toHaveAttribute("aria-checked", "true"),
    );
    expect(pushSwitch("Daily digest")).toHaveAttribute("aria-checked", "true");
    expect(pushSwitch("Budget overflow")).toHaveAttribute("aria-checked", "false");
    expect(pushSwitch("Sync error")).toHaveAttribute("aria-checked", "false");
    await stateLine("7 of 8 events on");

    fireEvent.click(pushSwitch("Large expense"));

    await waitFor(() => expect(updateTriggers).toHaveBeenCalledTimes(1));
    expect(updateTriggers).toHaveBeenCalledWith(9, "upcoming_bill,daily_alerts,large_debit");
    expect(updateTriggers).not.toHaveBeenCalledWith(7, expect.anything());
  });

  it("draws no push switch on a browser with no subscription of its own", async () => {
    // The other device carries a push-only event, so a count that read its row would say 6.
    listSubscriptions.mockResolvedValue([{ ...A, triggers: "budget,sync_error,daily_alerts" }]);
    Object.assign(pushState, { subscribed: false, subscriptionId: null });
    renderWithI18n(<NotificationMatrixSection />);

    await stateLine("5 of 8 events on");
    expect(listSubscriptions).toHaveBeenCalled();
    expect(pushSwitches()).toHaveLength(0);
  });

  it.each([
    ["push is switched off on the server", { enabled: false }],
    ["the browser has no Web Push", { supported: false }],
  ])("draws only the hint line when %s", async (_shape, off) => {
    listSubscriptions.mockResolvedValue([A]);
    // The id is left at 7 on purpose: the gate is the push column's own, not a missing id.
    Object.assign(pushState, off);
    renderWithI18n(<NotificationMatrixSection />);

    expect(
      await screen.findByText(
        "Push notifications aren't available in this browser (it needs Web Push support).",
      ),
    ).toBeInTheDocument();
    await stateLine("5 of 8 events on");
    expect(pushSwitches()).toHaveLength(0);
  });

  it("draws the switches once this browser has subscribed", async () => {
    listSubscriptions.mockResolvedValue([A]);
    Object.assign(pushState, { subscribed: false, subscriptionId: null });
    const fresh = { ...B, triggers: "daily_alerts" };
    subscribe.mockImplementation(async () => {
      Object.assign(pushState, { subscribed: true, subscriptionId: 9 });
      listSubscriptions.mockResolvedValue([A, fresh]);
      return true;
    });
    updateTriggers.mockResolvedValue({ ...fresh, triggers: "daily_alerts,large_debit" });
    renderWithI18n(<NotificationMatrixSection />);
    await stateLine("5 of 8 events on");
    expect(pushSwitches()).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Switch on" }));

    await waitFor(() => expect(pushSwitch("Daily digest")).toHaveAttribute("aria-checked", "true"));
    fireEvent.click(pushSwitch("Large expense"));
    await waitFor(() => expect(updateTriggers).toHaveBeenCalledTimes(1));
    expect(updateTriggers).toHaveBeenCalledWith(9, "daily_alerts,large_debit");
  });
});
