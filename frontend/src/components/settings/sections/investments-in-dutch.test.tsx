/**
 * A HOLDING SAVED IN DUTCH KEEPS ITS FIGURES (#1576).
 *
 * The row seeded its fields with `String(n)`, which writes a point, and read them back with
 * `parseMoney` in the reader's language, where a point before three digits groups thousands. So in
 * Dutch every save of the row, a new name or nothing at all, made a quantity of 1,234 into 1234 and
 * a value or a purchase price with three decimals a thousand times itself; the expected payout did
 * the same on the blur of its field. The quantity was a number field as well, which hands over a
 * point whatever the reader typed.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { Investment } from "@/lib/types";

vi.mock("@/lib/i18n/runtime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/i18n/runtime")>()),
  getActiveBcp47: () => "nl-NL",
}));

const ETF: Investment = {
  id: "inv_etf",
  name: "World ETF",
  kind: "etf",
  current_value: 12500.125,
  cost_basis: 10000.375,
  currency: "EUR",
  is_active: true,
  quantity: 1.234,
  ticker_symbol: null,
  isin: null,
  last_valued: null,
} as Investment;

const PENSION: Investment = {
  ...ETF,
  id: "inv_pension",
  name: "Pension fund",
  kind: "pension",
  quantity: null,
  cost_basis: null,
  expected_monthly_payout: 850.125,
  pension_provider: null,
  pension_type: null,
  retirement_age: null,
} as Investment;

const holdings = { current: [ETF] as Investment[] };
const { update } = vi.hoisted(() => ({ update: vi.fn() }));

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
    useUpdateInvestment: () => ({ mutate: update, isPending: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

const REFUSAL = "I can't read that number.";

beforeEach(() => {
  vi.clearAllMocks();
  holdings.current = [ETF];
});

function openRow(name: RegExp) {
  render(<AssetsTopicSection />);
  fireEvent.click(screen.getByRole("button", { name }));
}

describe("a holding saved in Dutch", () => {
  it("keeps a quantity of 1,234 at 1,234, and sends only the name that changed", () => {
    openRow(/World ETF/);
    expect(screen.getByLabelText("Quantity")).toHaveValue("1,234");
    fireEvent.change(screen.getByDisplayValue("World ETF"), { target: { value: "World ETF 2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(update).toHaveBeenCalledWith({ id: "inv_etf", body: { name: "World ETF 2" } });
  });

  it("reads a quantity typed with a comma", () => {
    openRow(/World ETF/);
    fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "2,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(update).toHaveBeenCalledWith({ id: "inv_etf", body: { quantity: 2.5 } });
  });

  it("refuses a quantity it cannot read, and says so", () => {
    openRow(/World ETF/);
    const quantity = screen.getByLabelText("Quantity");
    fireEvent.change(quantity, { target: { value: "12,5,0" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const refusal = screen.getByText(REFUSAL);
    expect(quantity).toHaveAttribute("aria-invalid", "true");
    expect(quantity).toHaveAttribute("aria-describedby", refusal.id);
    expect(update).not.toHaveBeenCalled();
  });

  it("leaves an expected payout with three decimals as it is", () => {
    holdings.current = [PENSION];
    openRow(/Pension fund/);
    const payout = screen.getByPlaceholderText("Expected payout / month");
    expect(payout).toHaveValue("850,125");
    fireEvent.blur(payout);

    expect(update).not.toHaveBeenCalled();
  });
});
