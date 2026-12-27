import type { ReactNode } from "react";

import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { SavingsGoal } from "@/lib/types";
import { formatBalanceInput } from "@/lib/money-input";
import { formatEur } from "@/lib/utils";

import { SavingsGoalsCard } from "./savings-goals-card";

/**
 * "On track" is a claim, and the card may only make it when the server made it.
 *
 * `on_track` has THREE states — `true`, `false` and `null` — and `null` means the pace could not
 * be measured at all. It USED to be the common state, not a rare one: the rate was read from
 * positive `AccountBalanceAdjustment` rows, which only a manual balance edit or a reconcile
 * writes, so a goal on a SYNCED account produced none however much money arrived in it. The
 * server now also reads the account's own credits (#457, `tests/test_savings_goal_pace.py`), so
 * "could not tell" is back to meaning what it says: no history to read.
 *
 * The card collapsed those three into two. `on_track === false ? behind : onTrack` sent `null`
 * down the reassuring branch, and the summary above it counted the same way (`!== false`), so a
 * goal nobody had funded in six months read "On track" and was tallied as one — while the alert
 * pill on the same dashboard called that account critically behind.
 *
 * That is the absorber shape `scripts/check_nan_absorbers.py` forbids on money paths, on a state
 * instead of a number: the unknown swallowed into the favourable answer rather than withheld.
 * These pin the fix in both places, because a summary that disagrees with the badges under it is
 * worse than no summary.
 */

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/hooks/use-api", () => ({
  useSavingsGoals: vi.fn(),
  useDashboardSummary: vi.fn(),
  useUpdateAccount: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
}));

const goal = (over: Partial<SavingsGoal>): SavingsGoal => ({
  base_currency: "EUR",
  account_id: "acc",
  name: "Buffer",
  current_balance: 500,
  goal: 1000,
  progress: 0.5,
  target_date: "2027-01-01",
  months_remaining: 5,
  required_monthly: 100,
  recent_monthly_rate: null,
  projected_completion: null,
  on_track: null,
  ...over,
});

function mount(goals: SavingsGoal[]) {
  vi.mocked(useApi.useSavingsGoals).mockReturnValue({
    data: goals,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 0,
  } as unknown as ReturnType<typeof useApi.useSavingsGoals>);
  vi.mocked(useApi.useDashboardSummary).mockReturnValue({
    data: undefined,
  } as unknown as ReturnType<typeof useApi.useDashboardSummary>);
  render(<SavingsGoalsCard />);
}

beforeEach(() => vi.clearAllMocks());

describe("a pace nobody could measure", () => {
  it("does not say a goal is on track when the server did not say so", () => {
    mount([goal({ name: "Holiday", on_track: null })]);
    expect(screen.queryByText("On track")).not.toBeInTheDocument();
  });

  it("shows a dash instead, which is what every withheld figure in this app shows", () => {
    mount([goal({ name: "Holiday", on_track: null })]);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("keeps saying so when the goal is behind", () => {
    mount([goal({ name: "Holiday", on_track: false })]);
    expect(screen.getByText("Behind schedule")).toBeInTheDocument();
  });

  it("still says on track when the server measured it", () => {
    mount([goal({ name: "Holiday", on_track: true })]);
    expect(screen.getByText("On track")).toBeInTheDocument();
  });

  it("drops the dash once a pace arrives for that same goal", () => {
    // The two halves of #457 meet here: the label is the server's third state, and the server
    // now has a second place to measure it from. Same goal, same card, pace present.
    mount([goal({ name: "Holiday", on_track: true, recent_monthly_rate: 200 })]);
    expect(screen.queryByText("—")).not.toBeInTheDocument();
  });
});

describe("the summary counts what the badges show", () => {
  // The card's own rule, and the reason the tally and the badge move together: a summary that
  // disagrees with the rows under it is worse than having no summary at all.
  it("leaves an unmeasurable goal out of the on-track count", () => {
    mount([
      goal({ account_id: "a", name: "Measured", on_track: true }),
      goal({ account_id: "b", name: "Unknown", on_track: null }),
    ]);
    // One badge says "On track", one says nothing — so the tally must say one, not two.
    expect(screen.getAllByText("On track")).toHaveLength(1);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("counts a reached goal as reached rather than as on track", () => {
    mount([goal({ name: "Done", current_balance: 1000, goal: 1000, progress: 1, on_track: null })]);
    expect(screen.queryByText("—")).not.toBeInTheDocument();
    expect(screen.queryByText("On track")).not.toBeInTheDocument();
  });
});

describe("a balance nobody could measure (#1349)", () => {
  /* A goal on an account whose currency has no rate comes back with `current_balance` and
     `progress` null. The ring read that as 0%, the row as the whole goal still to go, and the
     answer above added it as € 0 — three figures, each a measurement nobody had made. */
  const mountTwo = () =>
    mount([
      goal({ account_id: "a", name: "Measured", current_balance: 500, progress: 0.5 }),
      goal({
        account_id: "b",
        name: "Foreign",
        current_balance: null,
        progress: null,
        required_monthly: null,
      }),
    ]);

  it("draws the ring without a percentage and says nothing is left to go", () => {
    mountTwo();
    expect(screen.getByText("50%")).toBeInTheDocument();
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
    // Only the measured goal has a remainder; the other one's is not known.
    expect(screen.getAllByText(/to go/)).toHaveLength(1);
  });

  it("makes the total unknown rather than the measured part alone", () => {
    mountTwo();
    /* € 500 is on the measured row once. It used to be there twice: the answer above added the
       unmeasured goal as nothing and printed the measured part as the whole. */
    expect(screen.getAllByText(formatEur(500, "sum"))).toHaveLength(1);
    // The answer and the unmeasured row's amount both print the dash.
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
  });
});

describe("the goal row is the way into its editor (her answer A3 of 24 September 2026)", () => {
  it("is a button in the tab order that adds no mark of its own", () => {
    mount([goal({ name: "Holiday" })]);
    const row = screen.getByRole("button", { name: /Holiday/ });
    expect(row).toHaveAttribute("tabindex", "0");
    // R17 stays whole: no pencil and no chevron — the ring is the row's only drawing.
    expect(row.querySelectorAll("svg")).toHaveLength(1);
  });

  it("opens the editor from the keyboard, filled with the goal", async () => {
    mount([goal({ name: "Holiday", goal: 1000 })]);
    const user = userEvent.setup();
    screen.getByRole("button", { name: /Holiday/ }).focus();
    await user.keyboard("{Enter}");

    const editor = await screen.findByRole("dialog");
    expect(within(editor).getByText("Holiday")).toBeInTheDocument();
    expect(within(editor).getByLabelText("Target amount")).toHaveValue(formatBalanceInput(1000));
  });

  it("opens the editor on a click as well", async () => {
    mount([goal({ name: "Holiday", goal: 1000 })]);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Holiday/ }));
    expect(await screen.findByRole("dialog", { name: "Holiday" })).toBeInTheDocument();
  });

  it("is named by what it does, not by everything it reads", () => {
    // Her answer of 25 September 2026: a short name for the screen reader.
    mount([goal({ name: "Holiday" })]);
    expect(screen.getByRole("button", { name: "Adjust the goal of Holiday" })).toBeInTheDocument();
  });
});

/**
 * Her F13 line under the card — her answer B3 of 24 September 2026: once per card while it prints
 * a dash, never per dash, and gone when it prints none.
 */
describe("her line for the dash (B3)", () => {
  const legends = () => document.querySelectorAll("[data-dash-legend]");

  it("stands once under the card when a balance is not measured, however many dashes it prints", () => {
    mount([
      goal({ account_id: "a", name: "Measured", on_track: true }),
      goal({
        account_id: "b",
        name: "Foreign",
        current_balance: null,
        progress: null,
        required_monthly: null,
        on_track: true,
      }),
    ]);
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(legends()).toHaveLength(1);
  });

  it("stands for the pace badge's dash too", () => {
    mount([goal({ name: "Holiday", on_track: null })]);
    expect(legends()).toHaveLength(1);
  });

  it("is gone when the card prints no dash", () => {
    mount([goal({ name: "Holiday", on_track: true })]);
    expect(screen.queryByText("—")).not.toBeInTheDocument();
    expect(legends()).toHaveLength(0);
  });

  it("is gone for a reached goal whose pace nobody measured, because its badge prints no dash", () => {
    mount([goal({ name: "Done", current_balance: 1000, goal: 1000, progress: 1, on_track: null })]);
    expect(legends()).toHaveLength(0);
  });
});

/**
 * The month at the end of a goal's row says what it is (#1537, the owner's decision of 2 October
 * 2026): the month the reader chose is the target, the month the measured pace lands on is
 * expected. One bare month stood in that place for both, so an estimate read as a promise.
 */
describe("the month under a goal says what it is (#1537)", () => {
  const chosen = goal({ account_id: "a", name: "Holiday", target_date: "2027-01-01" });
  const estimated = goal({
    account_id: "b",
    name: "House",
    target_date: null,
    months_remaining: null,
    required_monthly: null,
    recent_monthly_rate: 100,
    projected_completion: "2031-03-01",
  });

  afterEach(() => window.localStorage.clear());

  it("names the reader's own month as the target", () => {
    mount([chosen]);
    expect(screen.getByText(/target: Jan 2027/)).toBeInTheDocument();
    expect(screen.queryByText(/expected:/)).not.toBeInTheDocument();
  });

  it("names an estimate as expected", () => {
    mount([estimated]);
    expect(screen.getByText(/expected: Mar 2031/)).toBeInTheDocument();
    expect(screen.queryByText(/target:/)).not.toBeInTheDocument();
  });

  it("says the same two things in Dutch", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    mount([chosen, estimated]);
    expect(await screen.findByText(/doel: jan 2027/)).toBeInTheDocument();
    expect(screen.getByText(/verwacht: mrt 2031/)).toBeInTheDocument();
  });

  /* BOTH MONTHS EXIST on a goal with its own date and a measured pace, and the row has room for
     one. The estimate stands there, as it has since before her design pass; the date the reader
     set shows when there is no pace. The decision of 2 October 2026 names the words, not this
     order, so the order is pinned here: if the owner turns it round, this case turns with it. */
  it("shows the estimate, named as expected, when the goal has its own month as well", () => {
    mount([
      goal({
        name: "Holiday",
        target_date: "2027-01-01",
        recent_monthly_rate: 10,
        projected_completion: "2031-03-01",
        on_track: false,
      }),
    ]);
    expect(screen.getByText(/expected: Mar 2031/)).toBeInTheDocument();
    expect(screen.queryByText(/target:/)).not.toBeInTheDocument();
  });
});
