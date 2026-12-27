/**
 * REAL ESTATE STANDS ONCE (#1820) — the owner, 30 September 2026. Assets & liabilities has had a
 * house since it existed, as Property, beside the mortgage on it; the investment kind "Real estate"
 * was a second door to the same thing, and since the investments list moved onto that same page the
 * two stood one screen apart.
 *
 * So the kind is no longer OFFERED — not when adding a holding, and not as a choice on a holding of
 * another kind. A holding that already carries it is not converted (that would be a migration, and
 * nothing asks for one): it keeps its kind, shows it, and can still be moved to another kind. Its
 * picker keeps "Real estate" as its current value, because a Radix select whose value is in none of
 * its items draws an empty trigger — the holding would look kindless.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Investment, InvestmentKind } from "@/lib/types";

function holding(id: string, kind: InvestmentKind): Investment {
  return {
    id,
    name: id,
    kind,
    current_value: 100000,
    cost_basis: null,
    currency: "EUR",
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin: null,
    last_valued: null,
  } as Investment;
}

const holdings = { current: [] as Investment[] };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: holdings.current, isLoading: false, isError: false }),
    // The assets share the list since #1820; an empty page opens its form once both have come.
    useManualAssets: () => ({ data: [], isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
  };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: { EUR: 1 }, missing: [], isPending: false }),
}));

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

const OFFERED = ["Stock", "ETF", "Fund", "Pension", "Other investment"];

describe("the investment kinds", () => {
  it("offers no real estate when a holding is added", async () => {
    holdings.current = [];
    const user = userEvent.setup();
    render(<AssetsTopicSection />);

    // An empty list renders with the add form open (her answer 9). Since #1820 it is the one form
    // of Assets & liabilities, and the holdings' kinds are a group of its one picker.
    await user.click(screen.getByRole("combobox", { name: "Type" }));
    const group = screen.getByRole("group", { name: "Investments" });
    expect(
      within(group)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(OFFERED);
    expect(screen.queryByRole("option", { name: "Real estate" })).toBeNull();
  });

  it("offers no real estate on a holding of another kind", async () => {
    holdings.current = [holding("World ETF", "etf")];
    const user = userEvent.setup();
    render(<AssetsTopicSection />);

    fireEvent.click(screen.getByRole("button", { name: /World ETF/ }));
    const row = screen.getByRole("combobox", { name: "Investment type" });
    await user.click(row);
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(OFFERED);
  });

  it("keeps an existing real-estate holding's kind on show, and lets it move away", async () => {
    holdings.current = [holding("Holiday flat", "real_estate")];
    const user = userEvent.setup();
    render(<AssetsTopicSection />);

    // The quiet row names the kind it carries.
    expect(
      within(screen.getByRole("button", { name: /Holiday flat/ })).getByText("Real estate"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Holiday flat/ }));
    const picker = screen.getByRole("combobox", { name: "Investment type" });
    expect(picker).toHaveTextContent("Real estate");

    await user.click(picker);
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Real estate",
      ...OFFERED,
    ]);
  });
});
