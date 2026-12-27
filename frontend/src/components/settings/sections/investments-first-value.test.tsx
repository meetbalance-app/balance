/**
 * The first value you record says, once, that keeping it current is yours (#551).
 *
 * Since price syncing went out there is exactly one way an investment's value changes: someone
 * types it. Nothing on this screen said so. The designer's ruling, 2026-08-24, rejected both
 * options we put to her — a line in the section description and an ageing "last updated" column —
 * with a reason worth keeping: **an ageing date solves a memory problem, and this is an expectation
 * problem.** At the moment of entering, nobody thinks there is anything to keep up. A column that
 * gets old only speaks to someone who already knows to look at it, and a section description is
 * skipped by exactly the people who already know.
 *
 * SO IT FIRES ONCE, AT THE SAVE, AND QUOTES THE DATE JUST RECORDED.
 *
 * WHAT MAKES "ONCE" TRUE, and it is not the flag. The notice can only fire on a save whose
 * pre-save list was EMPTY, and that emptiness is server truth in SQLite — not browser state. Once
 * one holding exists, `length === 0` is false on every device and after every restart, forever. The
 * stored flag only guards a repeat within one browser (delete everything, add again). That is the
 * shape the maintainer asked for: a "once" that does not restart with the session.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Investment } from "@/lib/types";

const state = {
  existing: [] as Investment[],
  createdAt: "2026-08-24T10:15:00",
};

const createMock = vi.fn((_body: unknown, opts?: { onSuccess?: (created: unknown) => void }) => {
  opts?.onSuccess?.({
    id: "inv_new",
    name: "Fonds",
    kind: "etf",
    current_value: 1000,
    currency: "EUR",
    is_active: true,
    last_valued: state.createdAt,
  });
});

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: state.existing, isLoading: false, isError: false }),
    // The assets share the list since #1820; an empty page opens its form once both have come.
    useManualAssets: () => ({ data: [], isLoading: false, isError: false }),
    useCreateInvestment: () => ({ mutate: createMock, isPending: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
  };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/dashboard/summary": NO_ANSWER,
    "/api/v1/preferences/investments.first-value-notice": NO_ANSWER,
  }),
);

const holding = (over: Partial<Investment>): Investment =>
  ({
    id: "inv_old",
    name: "Bestaand",
    kind: "etf",
    current_value: 500,
    currency: "EUR",
    is_active: true,
    last_valued: "2026-08-01T09:00:00",
    ...over,
  }) as Investment;

function enterAndSave(name = "Fonds", value = "1000") {
  /* Since her answer 9 an empty topic renders with the form already open, and these cases run both
     ways — no holdings and one existing holding — so open it only when it is shut. */
  if (!screen.queryByLabelText("Name")) {
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
  }
  /* The one form of Assets & liabilities opens on Property since #1820, so the holding's kind is
     chosen first — it is what makes the save a holding's. */
  fireEvent.click(screen.getByRole("combobox"));
  fireEvent.click(screen.getByRole("option", { name: "ETF" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: name } });
  fireEvent.change(screen.getByLabelText("Value"), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
}

beforeEach(() => {
  state.existing = [];
  createMock.mockClear();
  window.localStorage.clear();
});
afterEach(() => window.localStorage.clear());

describe("the first value someone records", () => {
  it("says once that keeping it current is theirs, with the date just recorded", () => {
    render(<AssetsTopicSection />);
    enterAndSave();

    expect(screen.getByText(/keeping it current is yours/i)).toBeInTheDocument();
    // THE DATE IS THE POINT, not the sentence. It quotes what was just written down, so the reader
    // learns that this figure carries a date and that the date is theirs to move. Bound to its own
    // clause rather than matched loosely: `formatDate` drops the year inside the current one, so a
    // bare "24 Aug" would also match a stray date somewhere else on the card.
    expect(screen.getByText(/as of 24 Aug/i)).toBeInTheDocument();
  });

  it("stays silent when a holding already exists", () => {
    // The trigger is server truth: a non-empty list means this is not a first value, on any device
    // and after any restart. No flag is consulted for this half.
    state.existing = [holding({})];
    render(<AssetsTopicSection />);
    enterAndSave("Tweede");

    expect(screen.queryByText(/keeping it current is yours/i)).toBeNull();
  });

  it("does not come back on a second first-save in the same browser", () => {
    // The half the flag exists for: delete everything and add again, same session, same device.
    window.localStorage.setItem("balance.investments.first-value-notice.v1", "1");
    render(<AssetsTopicSection />);
    enterAndSave();

    expect(screen.queryByText(/keeping it current is yours/i)).toBeNull();
  });
});
