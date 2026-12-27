/**
 * AN AMOUNT THAT CANNOT BE READ IS REFUSED OUT LOUD — her answer B1 of 24 September 2026:
 * *"Overal de weigerzin. Een bedrag dat stil wordt genegeerd, leest als opgeslagen, en dat is
 * erger dan een fout."* On a holding that was four silences: the row dropped the value or the
 * purchase price and closed as if saved, the dated value did nothing, and an unreadable expected
 * payout CLEARED the stored one.
 */
import { within } from "@testing-library/react";

import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { Investment } from "@/lib/types";

const REFUSAL = "I can't read that amount.";

const ETF: Investment = {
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

const PENSION: Investment = {
  ...ETF,
  id: "inv_pension",
  name: "Pension fund",
  kind: "pension",
  expected_monthly_payout: 250,
  pension_provider: null,
  pension_type: null,
  retirement_age: null,
} as Investment;

const holdings = { current: [ETF] as Investment[] };
const { update, addSnapshot } = vi.hoisted(() => ({ update: vi.fn(), addSnapshot: vi.fn() }));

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
    useInvestments: () => ({ data: holdings.current, isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
    useAddInvestmentSnapshot: () => ({ mutate: addSnapshot, isPending: false }),
    useUpdateInvestment: () => ({ mutate: update, isPending: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

beforeEach(() => {
  vi.clearAllMocks();
  holdings.current = [ETF];
});

describe("an amount on a holding that cannot be read", () => {
  it("keeps the row open and says so when the value cannot be read", () => {
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /World ETF/ }));
    const value = screen.getByLabelText("Value");
    fireEvent.change(value, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const refusal = screen.getByText(REFUSAL);
    expect(refusal).toHaveAttribute("role", "alert");
    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(value).toHaveAttribute("aria-describedby", refusal.id);
    expect(update).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();

    fireEvent.change(value, { target: { value: "13100" } });
    expect(screen.queryByText(REFUSAL)).toBeNull();
  });

  it("refuses a purchase price it cannot read instead of dropping it", () => {
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /World ETF/ }));
    const price = screen.getByLabelText("Purchase price");
    fireEvent.change(price, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(price).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();
  });

  it("refuses a dated value it cannot read, and adds nothing", () => {
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /World ETF/ }));
    fireEvent.click(screen.getByRole("button", { name: "Value history" }));
    const form = screen.getByRole("button", { name: "Add value" }).closest("div")!;
    const value = within(form).getByRole("textbox");
    fireEvent.change(value, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Add value" }));

    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(addSnapshot).not.toHaveBeenCalled();
  });

  it("does not clear the expected payout on text it cannot read", () => {
    holdings.current = [PENSION];
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /Pension fund/ }));
    const payout = screen.getByPlaceholderText("Expected payout / month");
    fireEvent.change(payout, { target: { value: "twaalf" } });
    fireEvent.blur(payout);

    expect(update).not.toHaveBeenCalled();
    const refusal = screen.getByText(REFUSAL);
    expect(payout).toHaveAttribute("aria-invalid", "true");
    expect(payout).toHaveAttribute("aria-describedby", refusal.id);

    fireEvent.change(payout, { target: { value: "300" } });
    expect(screen.queryByText(REFUSAL)).toBeNull();
  });

  it("keeps the row open when Save follows a payout it cannot read", () => {
    holdings.current = [PENSION];
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /Pension fund/ }));
    const payout = screen.getByPlaceholderText("Expected payout / month");
    fireEvent.change(payout, { target: { value: "twaalf" } });
    // A click on Save blurs the field first, as a real click does.
    fireEvent.blur(payout);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(update).not.toHaveBeenCalled();
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
  });

  it("still clears the payout when the field is emptied", () => {
    holdings.current = [PENSION];
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /Pension fund/ }));
    const payout = screen.getByPlaceholderText("Expected payout / month");
    fireEvent.change(payout, { target: { value: "" } });
    fireEvent.blur(payout);

    expect(update).toHaveBeenCalledWith({
      id: PENSION.id,
      body: { expected_monthly_payout: null },
    });
    expect(screen.queryByText(REFUSAL)).toBeNull();
  });
});
