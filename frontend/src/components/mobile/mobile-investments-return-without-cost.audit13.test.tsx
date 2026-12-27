/**
 * Audit 13 (functional), #2825 INV-4: the phone printed a return of +0 for holdings that have no cost.
 *
 * `GET /investments/summary` answers `cost: 0` and `priced_value: 0` when no active holding carries
 * a cost basis (measured on the route: {value: 1000.0, priced_value: 0.0, cost: 0.0}). The desktop
 * card reads that as "no return" (`investments-widget.tsx`: `hasPnl` needs a cost above zero; #456,
 * "Without a cost there is no return, never one from zero"). The phone's card
 * (`mobile-dashboard-cards.tsx` InvestmentsCardMobile) only asks `cost == null`, so it subtracts
 * 0 from 0 and printed "+€0" in the income ink beside the title: a measured return of nothing.
 * It now shows no return there, as the desktop card does; a portfolio level with its cost prints
 * "€0" with no sign (#559), and a cost the server withheld stays a withheld figure.
 */
import { renderWithI18n as render } from "@/test/render";
import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const answers: Record<string, unknown> = {};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  const nothingYet = { data: undefined, isLoading: false, isFetching: false, isError: false };
  return {
    ...Object.fromEntries(
      Object.keys(actual).map((name) => [name, () => answers[name] ?? nothingYet]),
    ),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { InvestmentsCardMobile } from "./mobile-dashboard-cards";

const answered = (data: unknown) => ({ data, isLoading: false, isFetching: false, isError: false });

beforeEach(() => {
  for (const key of Object.keys(answers)) delete answers[key];
});

describe("the phone's investments card without any cost basis", () => {
  it("states no return, as the desktop card does, rather than +0", () => {
    answers.useInvestments = answered([
      {
        id: "h1",
        name: "World ETF",
        kind: "etf",
        current_value: 1000,
        cost_basis: null,
        currency: "EUR",
        is_active: true,
      },
    ]);
    // The route's own answer for one holding without a cost basis.
    answers.useInvestmentSummary = answered({
      base_currency: "EUR",
      holding_count: 1,
      value: 1000,
      priced_value: 0,
      cost: 0,
      kinds: [{ kind: "etf", holding_count: 1, value: 1000, priced_value: 0, cost: 0 }],
      unconvertible_currencies: [],
    });
    const { container } = render(<InvestmentsCardMobile />);
    const text = container.textContent ?? "";

    expect(
      /\+\s*€\s*0(?![\d.,])/.test(text),
      `the card reads "${text}": a return of +€0 is printed for a holding with no cost basis`,
    ).toBe(false);
    // The card itself is there: its title, its value and the holding, only no return beside them.
    expect(screen.getByText("World ETF")).toBeInTheDocument();
    expect(text).toMatch(/€\s*1[.,]?000/);
    expect(text).not.toMatch(/€\s*0(?![\d.,])/);
  });

  const summary = (priced: number, cost: number | null) =>
    answered({
      base_currency: "EUR",
      holding_count: 1,
      value: 1000,
      priced_value: priced,
      cost,
      kinds: [{ kind: "etf", holding_count: 1, value: 1000, priced_value: priced, cost }],
      unconvertible_currencies: [],
    });
  const holding = answered([
    {
      id: "h1",
      name: "World ETF",
      kind: "etf",
      current_value: 1000,
      cost_basis: 800,
      currency: "EUR",
      is_active: true,
    },
  ]);

  it("prints a real gain with its sign", () => {
    answers.useInvestments = holding;
    answers.useInvestmentSummary = summary(1000, 800);
    const { container } = render(<InvestmentsCardMobile />);
    expect(container.textContent).toMatch(/\+\s*€\s*200(?![\d.,])/);
  });

  it("prints a portfolio level with its cost as €0 with no sign", () => {
    answers.useInvestments = holding;
    answers.useInvestmentSummary = summary(800, 800);
    const { container } = render(<InvestmentsCardMobile />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/€\s*0(?![\d.,])/);
    expect(text).not.toMatch(/[+−-]\s*€\s*0(?![\d.,])/);
    expect(screen.getByText(/€\s*0$/).closest("span")?.className).toContain("text-text-primary");
  });

  it.each([
    [800.4, "a gain"],
    [799.7, "a loss"],
  ])(
    "prints a return under half a euro (%s, %s) as €0 with no sign and the plain ink",
    (priced) => {
      answers.useInvestments = holding;
      answers.useInvestmentSummary = summary(priced, 800);
      const { container } = render(<InvestmentsCardMobile />);
      const text = container.textContent ?? "";
      expect(text).toMatch(/€\s*0(?![\d.,])/);
      expect(text).not.toMatch(/[+−-]\s*€\s*0(?![\d.,])/);
      const ink = screen.getByText(/€\s*0$/).closest("span")?.className ?? "";
      expect(ink).toContain("text-text-primary");
      expect(ink).not.toMatch(/text-(income|expense)/);
    },
  );

  it("prints a loss with its minus in the expense ink", () => {
    answers.useInvestments = holding;
    answers.useInvestmentSummary = summary(600, 800);
    const { container } = render(<InvestmentsCardMobile />);
    expect(container.textContent).toMatch(/−\s*€\s*200(?![\d.,])/);
    expect(screen.getByText(/200$/).closest("span")?.className).toContain("text-expense");
  });

  it("keeps a withheld cost a withheld figure", () => {
    answers.useInvestments = holding;
    answers.useInvestmentSummary = summary(1000, null);
    render(<InvestmentsCardMobile />);
    expect(screen.getAllByText(/—/).length).toBeGreaterThan(0);
  });
});
