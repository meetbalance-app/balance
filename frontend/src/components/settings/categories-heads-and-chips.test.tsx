import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { CategoryRead } from "@/lib/types";

/**
 * HER 1a OF 18 SEPTEMBER 2026 — "Koppen met chips, 640px". The four heads are the only structure
 * in this list; the rest is a collection of labels. So a head is a row with its count, a loose
 * category is a chip, and the one pill that stays is the exception ("Uitgesloten"): sixteen of
 * eighteen rows said "Inbegrepen", and a column that repeats one word on 89% of its rows tells
 * nothing.
 *
 * WHAT IS MEASURED HERE AND NOT ASSUMED: the shape of the list, not its pixels. That a chip row is
 * 640 wide is the design harness's business; that "Included" is nowhere on the screen, that the
 * count sits on the head, and that a chip opens its fields under the row it lives in — those are
 * this file's.
 */

const CATS: CategoryRead[] = [
  {
    id: "cat_fixed_costs",
    name: "Fixed costs",
    color: null,
    icon: "home",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_energy",
    name: "Energy",
    color: null,
    icon: "zap",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    parent_id: "cat_fixed_costs",
  },
  {
    id: "cat_insurance",
    name: "Insurance",
    color: null,
    icon: "shield",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    parent_id: "cat_fixed_costs",
  },
  {
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: "cart",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_hobby_x",
    name: "Model trains",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_savings",
    name: "Savings",
    color: null,
    icon: "piggy",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    is_excluded_from_cashflow: true,
  },
  {
    id: "cat_uncategorized",
    name: "Uncategorised",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

const updateMock = vi.fn();

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useUpdateCategory: () => ({ mutate: updateMock, isPending: false }),
    useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

vi.mock("@/hooks/queries/budgets", () => ({
  useBudgetEnvelopes: () => ({ data: undefined }),
}));

import { CategoriesSection } from "./categories-section";

function chip(id: string): HTMLElement {
  const el = document.querySelector(`[data-category-chip="${id}"]`);
  if (!el) throw new Error(`no chip for ${id}`);
  return el as HTMLElement;
}

describe("the categories list — heads as rows, the rest as chips (her 1a)", () => {
  it("draws a head as a row with its count, and a loose category as a chip", () => {
    render(<CategoriesSection />);
    // The row that opens the head; the icon tile beside it is the grip (#1078, F54).
    const head = document.querySelector(
      '[data-category-head="cat_fixed_costs"] button[aria-expanded]',
    );
    expect(head).not.toBeNull();
    expect(head!.textContent).toContain("Fixed costs");
    expect(head!.textContent).toContain("2 inside");
    expect(head!.getAttribute("aria-expanded")).toBe("false");
    // A head is not a chip and a chip is not a head.
    expect(document.querySelector('[data-category-chip="cat_fixed_costs"]')).toBeNull();
    expect(chip("cat_groceries").tagName).toBe("BUTTON");
    expect(chip("cat_hobby_x").tagName).toBe("BUTTON");
    // The loose ones stand under their own label with their number.
    expect(screen.getByText(/Without a group · 4/)).toBeInTheDocument();
  });

  it("says nothing on the sixteen and marks only the exception", () => {
    render(<CategoriesSection />);
    expect(screen.queryByText("Included")).toBeNull();
    // No column header over a column that no longer exists.
    expect(screen.queryByText("Name", { selector: ".label-micro" })).toBeNull();
    expect(chip("cat_savings").textContent).toContain("Excluded");
    expect(chip("cat_groceries").textContent).not.toContain("Excluded");
  });

  it("keeps the children behind the head until it is opened, then shows them as chips", () => {
    render(<CategoriesSection />);
    expect(document.querySelector('[data-category-chip="cat_energy"]')).toBeNull();
    fireEvent.click(
      document.querySelector('[data-category-head="cat_fixed_costs"] button[aria-expanded]')!,
    );
    expect(chip("cat_energy").tagName).toBe("BUTTON");
    expect(chip("cat_insurance").tagName).toBe("BUTTON");
    // The head's own fields open with it — panel 35's open row — and the way in for a child.
    expect(document.querySelector('[data-category-editor="cat_fixed_costs"]')).not.toBeNull();
    expect(screen.getByText("In this group")).toBeInTheDocument();
    // INSIDE THE HEAD'S OWN BOX — the owner, 19 September: chips hanging loose under the row
    // read as no hierarchy at all. The children and the head's fields are the box's contents.
    const box = document.querySelector('[data-category-head="cat_fixed_costs"]')!;
    expect(box.querySelector('[data-category-chip="cat_energy"]')).not.toBeNull();
    expect(box.querySelector('[data-category-editor="cat_fixed_costs"]')).not.toBeNull();
    // One stand at a time in the box: a child's fields replace the head's while it is open.
    fireEvent.click(chip("cat_energy"));
    expect(box.querySelector('[data-category-editor="cat_energy"]')).not.toBeNull();
    expect(box.querySelector('[data-category-editor="cat_fixed_costs"]')).toBeNull();
  });

  it("opens one chip's fields under its row, one at a time, and Escape closes them", () => {
    render(<CategoriesSection />);
    expect(document.querySelector("[data-category-editor]")).toBeNull();
    fireEvent.click(chip("cat_groceries"));
    expect(document.querySelector('[data-category-editor="cat_groceries"]')).not.toBeNull();
    expect(chip("cat_groceries").getAttribute("aria-expanded")).toBe("true");
    // The exclusion switch is in the open stand, not on the row.
    expect(screen.getByLabelText("Exclude from totals")).toBeInTheDocument();
    fireEvent.click(chip("cat_hobby_x"));
    expect(document.querySelector('[data-category-editor="cat_groceries"]')).toBeNull();
    expect(document.querySelector('[data-category-editor="cat_hobby_x"]')).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.querySelector("[data-category-editor]")).toBeNull();
  });

  it("does not make a button of a system category — nothing on it can change", () => {
    render(<CategoriesSection />);
    expect(chip("cat_uncategorized").tagName).toBe("SPAN");
    expect(chip("cat_uncategorized").getAttribute("title")).toBe("System category");
  });
});
