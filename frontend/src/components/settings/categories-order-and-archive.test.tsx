import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CategoryRead } from "@/lib/types";

/**
 * TWO OF THE SEVEN IN #1078, in the existing Categories panel (her answer of 20 September 2026: one
 * list per object, with a grip on the left of every row).
 *
 * F54 — the order is the reader's. The list draws `(sort_order, name)` with nulls last, the order
 * the budget board funds in, and a move sends the WHOLE list, heads with their children first: the
 * reorder route writes position in it, so one id alone would be renumbered from 0.
 *
 * F53 — an archived category can be found again. Archiving had no lasting list, and the undo pill
 * was the only way back.
 */

const base = {
  color: null,
  icon: "tag",
  base_currency: "EUR",
  monthly_budget: 0,
  is_system: false,
};

/* In the order the API sends them, by name, with the positions a reorder wrote. */
const CATS: CategoryRead[] = [
  { ...base, id: "cat_energy", name: "Energy", parent_id: "cat_fixed_costs", sort_order: 2 },
  { ...base, id: "cat_fixed_costs", name: "Fixed costs", icon: "home", sort_order: 0 },
  { ...base, id: "cat_groceries", name: "Groceries" },
  { ...base, id: "cat_insurance", name: "Insurance", parent_id: "cat_fixed_costs", sort_order: 1 },
  { ...base, id: "cat_hobby_x", name: "Model trains", sort_order: 3 },
  { ...base, id: "cat_savings", name: "Savings" },
];

const { updateMock, reorderMock, archivedMock } = vi.hoisted(() => ({
  updateMock: vi.fn(),
  reorderMock: vi.fn(),
  archivedMock: vi.fn(),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useArchivedCategories: () => ({ data: archivedMock(), isLoading: false }),
    useUpdateCategory: () => ({ mutate: updateMock, isPending: false }),
    useReorderCategories: () => ({ mutate: reorderMock, isPending: false }),
    useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

vi.mock("@/hooks/queries/budgets", () => ({
  useBudgetEnvelopes: () => ({ data: undefined }),
}));

import { CategoriesSection } from "./categories-section";

function chips(root: ParentNode = document): string[] {
  return Array.from(root.querySelectorAll("[data-category-chip]")).map(
    (el) => el.getAttribute("data-category-chip") ?? "",
  );
}

function openHead() {
  fireEvent.click(
    document.querySelector('[data-category-head="cat_fixed_costs"] button[aria-expanded]')!,
  );
}

beforeEach(() => {
  archivedMock.mockReturnValue([]);
});

describe("the reader's order in the Categories panel (#1078, F54)", () => {
  it("draws the placed ones first and the rest by name, under a head and without one", () => {
    render(<CategoriesSection />);
    expect(chips()).toEqual(["cat_hobby_x", "cat_groceries", "cat_savings"]);
    openHead();
    const box = document.querySelector('[data-category-head="cat_fixed_costs"]')!;
    expect(chips(box)).toEqual(["cat_insurance", "cat_energy"]);
  });

  it("gives a head a grip of its own, left of the row that opens it (her A5)", () => {
    render(<CategoriesSection />);
    const grip = screen.getByRole("button", { name: /^Fixed costs, position 1 of 1/ });
    const head = document.querySelector('[data-category-head="cat_fixed_costs"]')!;
    expect(head.contains(grip)).toBe(true);
    // The grip opens nothing; the row beside it does.
    expect(grip.getAttribute("aria-expanded")).toBeNull();
    expect(head.querySelector("button[aria-expanded]")!.textContent).toContain("Fixed costs");
  });

  it("moves a chip one place with Ctrl+→, sends the whole list, and Undo sends the old one", () => {
    render(<CategoriesSection />);
    fireEvent.keyDown(document.querySelector('[data-category-chip="cat_hobby_x"]')!, {
      key: "ArrowRight",
      ctrlKey: true,
    });
    expect(reorderMock).toHaveBeenCalledTimes(1);
    expect(reorderMock.mock.calls[0]![0]).toEqual([
      "cat_fixed_costs",
      "cat_insurance",
      "cat_energy",
      "cat_groceries",
      "cat_hobby_x",
      "cat_savings",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(reorderMock).toHaveBeenCalledTimes(2);
    expect(reorderMock.mock.calls[1]![0]).toEqual([
      "cat_fixed_costs",
      "cat_insurance",
      "cat_energy",
      "cat_hobby_x",
      "cat_groceries",
      "cat_savings",
    ]);
  });

  it("leaves the first chip where it is on Ctrl+←, and a bare arrow moves nothing", () => {
    render(<CategoriesSection />);
    const first = document.querySelector('[data-category-chip="cat_hobby_x"]')!;
    fireEvent.keyDown(first, { key: "ArrowLeft", ctrlKey: true });
    fireEvent.keyDown(first, { key: "ArrowRight" });
    expect(reorderMock).not.toHaveBeenCalled();
  });
});

describe("an archived category can be brought back (#1078, F53)", () => {
  it("counts them on a line of their own, lists them on request, and brings one back", () => {
    archivedMock.mockReturnValue([
      { ...base, id: "cat_wedding", name: "Wedding", is_archived: true },
    ]);
    render(<CategoriesSection />);
    expect(screen.queryByRole("button", { name: "Bring back" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 1 archived category" }));
    const row = document.querySelector('[data-archived-category="cat_wedding"]')!;
    expect(row.textContent).toContain("Wedding");
    fireEvent.click(screen.getByRole("button", { name: "Bring back" }));
    expect(updateMock).toHaveBeenCalledWith({ id: "cat_wedding", body: { is_archived: false } });
  });

  it("draws no line when nothing is archived", () => {
    render(<CategoriesSection />);
    expect(document.querySelector("[data-archived-categories]")).toBeNull();
  });
});
