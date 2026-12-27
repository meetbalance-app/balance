/**
 * The investments card reads its figures from `GET /investments/summary` (#1850). When that read
 * fails the card says so, as it does for its list, with a retry that reads the summary again —
 * it does not leave the board as if there were nothing held.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import userEvent from "@testing-library/user-event";

import { renderWithI18n as render, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { Investment } from "@/lib/types";

const refetchList = vi.fn();
const refetchTotals = vi.fn();

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, isError: false });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({
      data: [
        {
          id: "h1",
          name: "World ETF",
          kind: "etf",
          current_value: 1000,
          cost_basis: 900,
          currency: "EUR",
          is_active: true,
          last_valued: null,
        } as Investment,
      ],
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: refetchList,
      dataUpdatedAt: 1,
    }),
    useInvestmentSummary: () => ({
      data: undefined,
      isLoading: false,
      isFetching: false,
      isError: true,
      refetch: refetchTotals,
      dataUpdatedAt: 0,
    }),
  };
});

vi.mock("@/hooks/queries/dashboard", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useDashboardSummary: () => ({ data: undefined, isLoading: false }) };
});

import { InvestmentsWidget } from "./investments-widget";

const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-30" };

beforeEach(() => {
  refetchList.mockReset();
  refetchTotals.mockReset();
});

describe("the investments card when its summary cannot be read", () => {
  it("stays on the board with the error sentence, and its retry reads the summary again", async () => {
    render(<InvestmentsWidget period={PERIOD} />);

    expect(screen.getByText(en.investments_widget.title)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);

    await userEvent.click(screen.getByRole("button", { name: en.common.retry }));
    expect(refetchTotals).toHaveBeenCalledTimes(1);
  });
});
