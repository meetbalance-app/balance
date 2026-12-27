/**
 * A holding's value is a series of observations, and the screen has to show the series (#161).
 *
 * The table and its GET have existed since the pension work; the only writer was the UPO CSV
 * importer, so a holding without a pension export had no history at all — changing its value meant
 * overwriting `current_value` and losing what it was before. The screen showed a bare COUNT of
 * those rows and nothing else: a number with no dates, no amounts and no way in.
 *
 * WHY A COUNT IS NOT A HISTORY, which is the whole of what these assertions are about. Since #557
 * nobody but the owner writes this number, so an untouched figure is exactly as old as the day it
 * was typed. "3 observations" cannot tell a reader whether the last one was this morning or in
 * March, and the help page has said for weeks that the largest class on this card can be the least
 * current thing on it. The dates are what make that visible; the count never can.
 */
import { within } from "@testing-library/react";

import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { getInstallationTimeZone } from "@/lib/installation-region";
import type { Investment, InvestmentSnapshot } from "@/lib/types";

const HOLDING: Investment = {
  id: "inv_etf",
  name: "World ETF",
  kind: "etf",
  current_value: 12500,
  cost_basis: null,
  currency: "EUR",
  is_active: true,
  quantity: null,
  ticker_symbol: null,
  isin: null,
  last_valued: null,
} as Investment;

/** Newest first, the order the endpoint returns them in. */
const HISTORY: InvestmentSnapshot[] = [
  {
    id: "snap_2",
    investment_id: "inv_etf",
    snapshot_date: "2026-06-19",
    value: 12500,
    source: "manual",
  },
  {
    id: "snap_1",
    investment_id: "inv_etf",
    snapshot_date: "2026-03-01",
    value: 9000,
    source: "manual",
  },
] as InvestmentSnapshot[];

const snapshots = { current: [] as InvestmentSnapshot[] };
const addSnapshot = vi.fn();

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

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [HOLDING], isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: snapshots.current, isLoading: false }),
    useAddInvestmentSnapshot: () => ({ mutate: addSnapshot, isPending: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

/**
 * Open the one holding's ROW, which since her panel 35 is where everything but the figure lives.
 * A quiet row is one read line and nothing else — the history and delete buttons that used to
 * stand on every row moved into the open one, with words beside their glyphs. The read line is
 * itself the button, so its accessible name is everything on it, starting with the name.
 */
function openRow() {
  fireEvent.click(screen.getByRole("button", { name: /World ETF/ }));
}

/** Open the one holding's history. Its accessible name is the panel's own heading word. */
function openHistory() {
  render(<AssetsTopicSection />);
  openRow();
  fireEvent.click(screen.getByRole("button", { name: "Value history" }));
}

/**
 * Today as the panel means it: the INSTALLATION's calendar day (#1799), computed by a different
 * route than the component's own so the two are not the same mistake agreeing with itself. It was
 * the process's local day, which is another day for two hours every night (#1862).
 */
function today(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: getInstallationTimeZone() });
}

/**
 * Type into the panel's value box.
 *
 * SCOPED TO THE FORM, and not because scoping is tidy. The row above carries a value field of its
 * own and BOTH are labelled "Value" — `valuePlaceholder` on the holding's current figure,
 * `valueLabel` on this dated one. By name they are indistinguishable, here and to a screen reader.
 */
function typeValue(amount: string) {
  const form = screen.getByRole("button", { name: "Add value" }).closest("div")!;
  // A textbox since #574: the value box takes a comma now, so it is no longer a `spinbutton`.
  fireEvent.change(within(form).getByRole("textbox"), { target: { value: amount } });
}

beforeEach(() => {
  snapshots.current = HISTORY;
  addSnapshot.mockClear();
});

describe("an investment's value history", () => {
  it("stays shut until a reader asks for it", () => {
    render(<AssetsTopicSection />);
    // A quiet row does not even offer it: the button is inside the open row now.
    expect(screen.queryByRole("button", { name: "Value history" })).toBeNull();
    expect(screen.queryByText("2026-06-19")).toBeNull();
    openRow();
    expect(screen.getByRole("button", { name: "Value history" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.queryByText("2026-06-19")).toBeNull();
  });

  it("shows each observation's date and amount, not only how many there are", () => {
    openHistory();

    // THE ASSERTION THE ISSUE WAS FILED FOR. A count satisfies "the app knows about three
    // observations"; only the dates answer "is this figure current".
    expect(screen.getByText("2026-06-19")).toBeInTheDocument();
    expect(screen.getByText("2026-03-01")).toBeInTheDocument();
    /* THE AMOUNTS AS THIS PANEL ACTUALLY PRINTS THEM. An earlier `/12[.,]500/` was satisfied by
       a "Total value" footer, never by the snapshot; the panel then printed "€ 12,5K" in the row
       notation. Since her A12 of 5 October 2026 it prints the whole amount, as the list above it
       does, and the footer is long gone, so this match is the snapshot's own. */
    expect(screen.getByText(/12[.,]500/)).toBeInTheDocument();
    expect(screen.queryByText(/12[.,]5K/)).toBeNull();
    expect(screen.getByText(/9[.,]000/)).toBeInTheDocument();
  });

  it("says what changed since the observation before it", () => {
    openHistory();
    // 12500 against the 9000 below it in the list. The oldest row has nothing to compare with and
    // must therefore carry no delta at all — a "+€9,000" on the first entry ever recorded would be
    // a rise out of nothing.
    expect(screen.getByText(/\+.*3[.,]500/)).toBeInTheDocument();
    expect(screen.queryByText(/\+.*9[.,]000/)).toBeNull();
  });

  it("sends the value with today's date, taken off the local clock", () => {
    openHistory();
    typeValue("13100");
    fireEvent.click(screen.getByRole("button", { name: "Add value" }));

    expect(addSnapshot).toHaveBeenCalledTimes(1);
    expect(addSnapshot.mock.calls[0]![0]).toMatchObject({
      id: "inv_etf",
      body: { snapshot_date: today(), value: 13100 },
    });
  });

  it("sends the day you picked, not the day you happened to type it", () => {
    openHistory();

    // The date is a real input rather than a stamp: open the calendar and choose the 5th of this
    // month. A panel that always sent today would pass the test above and fail this one — and the
    // difference matters most for the entry somebody is catching up on, which is exactly the case
    // the backend refuses to promote.
    fireEvent.click(screen.getByLabelText("As of"));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "5" }));
    typeValue("9500");
    fireEvent.click(screen.getByRole("button", { name: "Add value" }));

    expect(addSnapshot.mock.calls[0]![0]).toMatchObject({
      body: { snapshot_date: `${today().slice(0, 8)}05`, value: 9500 },
    });
  });

  it("says so plainly when a holding has nothing written down yet", () => {
    snapshots.current = [];
    openHistory();
    expect(screen.getByText("No dated values yet")).toBeInTheDocument();
  });
});
