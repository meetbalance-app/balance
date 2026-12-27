import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import { NOT_MEASURED } from "@/lib/utils";
import type { CategoryBreakdown, CategoryBreakdownResponse } from "@/lib/types";

function item(category_id: string, category_name: string, total: number | null): CategoryBreakdown {
  return {
    category_id,
    category_name,
    parent_id: null,
    total,
    color: null,
    icon: null,
    percentage: 0,
    budget: 0,
    budget_used_pct: 0,
  };
}

const ANSWER: CategoryBreakdownResponse = {
  base_currency: "EUR",
  items: [item("cat_rent", "Rent", 600), item("cat_abroad", "Abroad", null)],
  grand_total: null,
  // The remainder of a withheld categorised total is withheld too, as the server sends it.
  uncategorized_total: null,
  total_spend: 1000,
};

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
  usePathname: () => "/reports",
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
    useCategoryBreakdown: () => ({ data: ANSWER.items, isLoading: false, isError: false }),
    useCategoryBreakdownFull: () => ({ data: ANSWER, isLoading: false, isError: false }),
  };
});

import { MobileReports } from "./mobile-reports";

describe("the phone's reports with a withheld category (#1850)", () => {
  it("lists the withheld category with the dash and gives it no bar", () => {
    const { container } = render(<MobileReports />);
    fireEvent.click(screen.getByLabelText("Categories"));
    const abroad = screen.getByText("Abroad").closest("button");
    expect(abroad, "the withheld category is listed").not.toBeNull();
    expect(abroad?.textContent).toContain(NOT_MEASURED);
    expect(abroad?.querySelector(".h-2")).toBeNull();
    expect(container.querySelectorAll("button .h-2")).toHaveLength(1);
  });

  it("draws no donut that closes over the gap", () => {
    const { container } = render(<MobileReports />);
    expect(container.querySelectorAll("span.tabular-nums")).toHaveLength(0);
  });
});
