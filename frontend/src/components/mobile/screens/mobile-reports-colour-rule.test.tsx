/**
 * The phone's report colours come from the id, never from `categories.color` (#1237).
 *
 * HER RULING OF 19 SEPTEMBER 2026 (stuk 4, vraag 4): the colour picker left Settings → Categories
 * with #1137 and is not replaced, the column stays in the database, and *"zolang de telefoon
 * `categories.color` leest, leest hij een waarde die niemand meer kan zetten."* So a hex stored by
 * the old picker must reach no pixel here: the mark beside a name is the family's colour computed
 * from the id (R2, `categoryMarkColor`), and the donut's slices stay on the tone ladder (R3, which
 * names the phone's donut).
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { CATEGORY_MUTED_PALETTE } from "@/lib/colors";
import type { CategoryBreakdown } from "@/lib/types";

const STORED_HEX = "#ff00aa";

const BREAKDOWN: CategoryBreakdown[] = [
  {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: STORED_HEX,
    icon: null,
    total: 420,
    percentage: 70,
    budget: 0,
    budget_used_pct: 0,
    parent_id: null,
  },
  {
    category_id: "cat_made_up_head",
    category_name: "Hobby projects",
    color: STORED_HEX,
    icon: null,
    total: 180,
    percentage: 30,
    budget: 0,
    budget_used_pct: 0,
    parent_id: null,
  },
];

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
    // The whole answer (#1685): the slices and the totals they come to, nothing uncategorised.
    useCategoryBreakdownFull: () => ({
      data: { items: BREAKDOWN, grand_total: 600, uncategorized_total: 0, total_spend: 600 },
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileReports } from "./mobile-reports";

/** Every 11px swatch standing before a category's name, as the inline style jsdom stored. */
function swatchesBefore(name: string): string[] {
  return screen
    .getAllByText(name)
    .map((label) => label.parentElement?.querySelector("span[style]")?.getAttribute("style") ?? "")
    .filter((style) => style.length > 0);
}

/** jsdom stores a hex colour as `rgb(r, g, b)`; the ladder is written in hex. */
function rgb(hex: string): string {
  const n = Number.parseInt(hex.slice(1), 16);
  return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
}

describe("the phone's report colours (#1237)", () => {
  it("draws the donut's slices on the tone ladder, never in the stored hex", () => {
    render(<MobileReports />);
    expect(swatchesBefore("Groceries")).toEqual([
      expect.stringContaining(rgb(CATEGORY_MUTED_PALETTE[0]!)),
    ]);
    expect(swatchesBefore("Hobby projects")).toEqual([
      expect.stringContaining(rgb(CATEGORY_MUTED_PALETTE[1]!)),
    ]);
    expect(document.body.innerHTML).not.toContain(rgb(STORED_HEX));
  });

  it("marks a category in the list with its family's colour, and a family-less one as neutral", () => {
    render(<MobileReports />);
    fireEvent.click(screen.getByLabelText("Categories"));
    // The tab draws its own donut legend (ladder) above the list (family mark): two swatches.
    expect(swatchesBefore("Groceries")).toEqual([
      expect.stringContaining(rgb(CATEGORY_MUTED_PALETTE[0]!)),
      expect.stringContaining("rgb(var(--cat-bood))"),
    ]);
    expect(swatchesBefore("Hobby projects")).toEqual([
      expect.stringContaining(rgb(CATEGORY_MUTED_PALETTE[1]!)),
      expect.stringContaining("rgb(var(--c-neutral))"),
    ]);
    expect(document.body.innerHTML).not.toContain(rgb(STORED_HEX));
  });
});
