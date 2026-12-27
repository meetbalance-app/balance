/**
 * audit13 MOB: the phone's Income sources draws the server's raw names; the desktop card tidies and
 * MERGES them first (income-sources.tsx:86-126, `normalizeIncomeSources`: processor prefix stripped,
 * card tail cut, title-cased, "two spellings of one employer merge into one row" - help
 * money-in-and-out.md:228, and :251 "every rule on this page holds there too" for the phone).
 * mobile-dashboard-cards.tsx sliced the raw list.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { formatEur } from "@/lib/utils";

/** One employer as a bank sync spells it and as a statement import spells it, plus a refund. */
const BASE = [
  { base_currency: "EUR", name: "WERKGEVER BV", total: 2000, count: 1 },
  { base_currency: "EUR", name: "Werkgever BV", total: 1500, count: 1 },
  { base_currency: "EUR", name: "CCV*BOLCOM", total: 20, count: 1 },
];
const state = {
  sources: BASE as { base_currency: string; name: string; total: number | null; count: number }[],
};
const PERIOD = { from_date: "2026-10-01", to_date: "2026-10-31", label: "October 2026" };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useIncomeSources: () => ({
      data: state.sources,
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    }),
  };
});

import { IncomeSourcesCard } from "./mobile-dashboard-cards";

beforeEach(() => {
  state.sources = BASE;
});

describe("audit13 MOB: the phone's income sources are the desktop's rows", () => {
  it("draws one employer once, at both spellings' total", () => {
    render(<IncomeSourcesCard period={PERIOD} />);
    const rows = screen.queryAllByText(/werkgever bv/i).map((el) => el.textContent);
    expect(
      rows,
      `the desktop card draws one row "Werkgever BV" ${formatEur(3500, "row")}; the phone draws ` +
        `${rows.length} rows (${rows.join(" | ")}) at ${formatEur(2000, "row")} and ${formatEur(1500, "row")}`,
    ).toHaveLength(1);
    expect(screen.queryByText(formatEur(3500, "row"))).not.toBeNull();
  });

  it("names a payment-processor payer as the desktop does", () => {
    render(<IncomeSourcesCard period={PERIOD} />);
    expect(
      screen.queryByText("CCV*BOLCOM"),
      `the desktop strips the processor prefix and reads "Bolcom"; the phone prints the bank's "CCV*BOLCOM"`,
    ).toBeNull();
    expect(screen.getByText("Bolcom")).toBeInTheDocument();
  });

  it("withholds the merged row, and the head, when one spelling has no rate", () => {
    state.sources = [BASE[0]!, { ...BASE[1]!, total: null }, BASE[2]!];
    render(<IncomeSourcesCard period={PERIOD} />);
    expect(screen.queryAllByText(/werkgever bv/i)).toHaveLength(1);
    expect(screen.queryByText(formatEur(2000, "row"))).toBeNull();
    expect(screen.getAllByText(formatEur(null, "row")).length).toBeGreaterThanOrEqual(2);
  });
});
