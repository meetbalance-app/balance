/**
 * A withheld income source stays on the phone's list, with the dash (#2004).
 *
 * The Cash flow tab kept only the sources whose total was above zero, and read a withheld total
 * (a currency with no rate, null on the wire) as 0 to decide it — so the source left the list
 * without a word, and the bars beside the rest looked like the whole of what came in. The desktop
 * card keeps it, last, with the dash; the phone now does the same.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { formatEur, NOT_MEASURED } from "@/lib/utils";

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
  usePathname: () => "/insights",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    // The server's order: the measured sources by total, a withheld one last.
    useIncomeSources: () => ({
      data: [
        { base_currency: "EUR", name: "Employer", total: 3000, count: 1 },
        // The same payer as a statement import spells it: one row with the desktop card (#2825, MOB-4).
        { base_currency: "EUR", name: "EMPLOYER", total: 500, count: 1 },
        {
          base_currency: "EUR",
          name: "Zurich client",
          total: null,
          count: 2,
          unconvertible_currencies: ["CHF"],
        },
      ],
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileReports } from "./mobile-reports";

describe("the phone's income sources with a withheld total (#2004)", () => {
  it("keeps the source on the list, with the dash in the muted ink", () => {
    render(<MobileReports />);
    fireEvent.click(screen.getByLabelText(en.mobile.tab.cashflow));

    const name = screen.getByText("Zurich Client");
    const amount = name.nextElementSibling!;
    expect(amount.textContent).toBe(NOT_MEASURED);
    expect(amount.className).not.toContain("text-income");
    expect(screen.getByText("Employer")).toBeInTheDocument();
  });

  it("draws one payer in two spellings once, at both spellings' total, as the desktop card does", () => {
    render(<MobileReports />);
    fireEvent.click(screen.getByLabelText(en.mobile.tab.cashflow));
    expect(screen.queryAllByText(/^employer$/i)).toHaveLength(1);
    expect(screen.getByText("Employer").nextElementSibling!.textContent).toBe(
      formatEur(3500, "row"),
    );
  });
});
