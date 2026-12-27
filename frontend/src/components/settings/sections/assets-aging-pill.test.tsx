/**
 * THE PILL IN THE DRAWER CARRIES THE REAL AGE (#2064). An entry on Assets & liabilities is marked
 * once its newest dated value is as old as the threshold of its kind (her panel 22), and the mark
 * in its Value history said that threshold instead of the age: a mortgage three months behind read
 * "Behind · 1 month", a house thirty months behind "Behind · 12 months". Her answer 35d of 18
 * September 2026 settles both halves: the pill stays in the drawer and carries the real age, months
 * under two years and whole years from there; the quiet row carries no pill, because the block
 * under the list already names what is behind.
 *
 * SCOPED, because that block prints the same age pill for an entry whose list row carries its
 * newest `latest_as_of`, as every row here does: an unscoped "Behind · 2 years" is found in the
 * block on the old code too. Every assertion reads the open row's Value history panel, or the
 * closed row's own button.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ManualAsset, ManualAssetKind, ManualAssetValuation } from "@/lib/types";

/* THE INSTALLATION'S DAY, fixed before anything reads it: 17 September 2026, noon in Amsterdam.
   Only `Date` is faked; the timers the rendering uses stay real. */
vi.hoisted(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-17T10:00:00Z"));
});

const LIABILITY: ManualAssetKind[] = ["mortgage", "loan", "credit", "other_liability"];

const data = {
  assets: [] as ManualAsset[],
  valuations: {} as Record<string, ManualAssetValuation[]>,
};

/** An entry and its dated values, NEWEST FIRST as the endpoint orders them; the list row carries
 *  the newest `as_of`, as the server's read model does. */
function entry(name: string, kind: ManualAssetKind, ...asOf: string[]): void {
  const id = `a-${name}`;
  data.assets.push({
    id,
    name,
    kind,
    base_currency: "EUR",
    current_value: 100000,
    value_base: 100000,
    currency: "EUR",
    notes: null,
    is_active: true,
    is_liability: LIABILITY.includes(kind),
    last_valued: "2026-09-17",
    latest_as_of: asOf[0] ?? null,
  });
  data.valuations[id] = asOf.map((day, index) => ({
    id: `${id}-v${index}`,
    asset_id: id,
    as_of: day,
    value: 100000 - index * 1000,
    source: "manual",
  }));
}

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: { EUR: 1 }, missing: [], isPending: false }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => ({ data: data.assets, isLoading: false, isError: false }),
    // The holdings share the list since #1820; none here.
    useInvestments: () => ({ data: [], isLoading: false, isError: false }),
    useAssetValuations: (id: string) => ({ data: data.valuations[id] ?? [], isLoading: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";

/** Opens the entry's row and its Value history, and returns that panel: the line with its Add
 *  value button and the pill, and the dated rows under it. */
function openValueHistory(name: string): HTMLElement {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(name) }));
  fireEvent.click(screen.getByRole("button", { name: "Value history" }));
  return screen.getByRole("button", { name: "Add value" }).parentElement!.parentElement!;
}

beforeEach(() => {
  data.assets = [];
  data.valuations = {};
});

describe("the ageing pill on Assets & liabilities", () => {
  it("says how far behind a mortgage is, not the month its kind is judged on", () => {
    entry("Home loan", "mortgage", "2026-06-17", "2026-01-10");
    render(<AssetsTopicSection />);
    const panel = openValueHistory("Home loan");

    expect(within(panel).getByText("Behind · 3 months")).toBeInTheDocument();
    expect(within(panel).queryByText("Behind · 1 month")).toBeNull();
  });

  it("says a value thirty months old in whole years", () => {
    entry("House", "property", "2024-03-17");
    render(<AssetsTopicSection />);
    const panel = openValueHistory("House");

    expect(within(panel).getByText("Behind · 2 years")).toBeInTheDocument();
    expect(panel.textContent).not.toContain("12 months");
  });

  it("leaves a house valued eleven months ago unmarked", () => {
    entry("House", "property", "2025-10-17");
    render(<AssetsTopicSection />);
    const panel = openValueHistory("House");

    expect(panel.textContent).not.toContain("Behind");
  });

  it("marks a vehicle on the day it turns six months, and not the day before", () => {
    entry("Car", "vehicle", "2026-03-17");
    entry("Van", "vehicle", "2026-03-18");
    render(<AssetsTopicSection />);

    const car = openValueHistory("Car");
    expect(within(car).getByText("Behind · 6 months")).toBeInTheDocument();

    const van = openValueHistory("Van");
    expect(van.textContent).not.toContain("Behind");
  });

  it("puts no pill on the closed row, which the block under the list names instead", () => {
    entry("Home loan", "mortgage", "2026-06-17");
    render(<AssetsTopicSection />);

    const row = screen.getByRole("button", { name: /Home loan/ });
    expect(row.textContent).not.toContain("Behind");
    // The block is there and names it, so the row's silence is the design, not an empty list.
    expect(screen.getByText("1 of 1 items is behind")).toBeInTheDocument();
  });
});
