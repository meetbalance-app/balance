import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";
import type { CategoryRead } from "@/lib/types";

/**
 * THE SERVER SAYS WHICH CATEGORIES SHIP (#1359). Settings kept its own list of the standard ids
 * and it fell eight behind the tree: Huisdieren, Kinderen, Wonen and five more showed their raw
 * Dutch name in an editable box and offered Delete. `cat_pets` is one of the eight — the row that
 * broke — and it reaches this screen with nothing but the flag the API sets.
 */

/** The two categories only the demo seeds: named in every language, in no install's tree. And
 *  the two system rows Settings never draws (`SYSTEM_CATEGORY_IDS` there): nothing to rename. */
const DEMO_ONLY = new Set(["cat_moving", "cat_wedding"]);
const NOT_DRAWN = new Set(["cat_uncategorized", "cat_internal"]);
const NAMES = en.categoryNames as Record<string, string>;
/** Every shipped id, each under a stored name no language uses, so a raw name on screen shows. */
const EVERY_SHIPPED: CategoryRead[] = Object.keys(NAMES)
  .filter((id) => !DEMO_ONLY.has(id) && !NOT_DRAWN.has(id))
  .map((id) => ({
    id,
    name: `raw-${id}`,
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    is_shipped: true,
  }));
let served: CategoryRead[] = [];

const CATS: CategoryRead[] = [
  {
    id: "cat_pets",
    name: "Huisdieren",
    color: null,
    icon: "paw-print",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    is_shipped: true,
  },
  {
    id: "cat_hobby_x",
    name: "Model trains",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    is_shipped: false,
  },
];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: served, isLoading: false }),
    useUpdateCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCategoryName: () => (id: string, fallback: string) =>
      id === "cat_pets" ? "Pets" : (NAMES[id] ?? fallback),
  };
});

vi.mock("@/hooks/queries/budgets", () => ({
  useBudgetEnvelopes: () => ({ data: undefined }),
}));

import { CategoriesSection } from "./categories-section";

/** A button whose name is Delete, read straight off the DOM: `queryByRole` walks the accessibility
 *  tree, and forty of those in one test ran past the timeout under coverage. */
function hasDelete(): boolean {
  return Array.from(document.querySelectorAll("button")).some(
    (b) => (b.getAttribute("aria-label") ?? b.textContent ?? "").trim() === "Delete",
  );
}

function open(id: string): HTMLElement {
  fireEvent.click(document.querySelector(`[data-category-chip="${id}"]`)!);
  return document.querySelector(`[data-category-editor="${id}"]`) as HTMLElement;
}

describe("a shipped category, as the API marks it (#1359)", () => {
  it("shows its translated name and no Delete", () => {
    served = CATS;
    render(<CategoriesSection />);
    const editor = open("cat_pets");
    expect(editor.querySelector('input[type="text"]')).toBeNull();
    expect(editor.textContent).toContain("Pets");
    expect(editor.textContent).not.toContain("Huisdieren");
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("leaves the reader's own category renamable and deletable", () => {
    served = CATS;
    render(<CategoriesSection />);
    const editor = open("cat_hobby_x");
    expect(editor.querySelector('input[type="text"]')).not.toBeNull();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(hasDelete()).toBe(true);
  });
});

/* EVERY SHIPPED CATEGORY, NOT ONE (#1359's acceptance): the ids are en.json's names minus the
   demo's two, which `test_every_shipped_category_marked.py` holds to the backend's SHIPPED_IDS. */
describe("every shipped category in Settings (#1359)", () => {
  it("shows each one's translated name and offers no Delete on any", () => {
    served = EVERY_SHIPPED;
    render(<CategoriesSection />);
    expect(EVERY_SHIPPED.length).toBeGreaterThan(30);
    for (const cat of EVERY_SHIPPED) {
      const editor = open(cat.id);
      expect(editor, cat.id).not.toBeNull();
      expect(editor.querySelector('input[type="text"]'), cat.id).toBeNull();
      expect(editor.textContent, cat.id).not.toContain(`raw-${cat.id}`);
      expect(hasDelete(), cat.id).toBe(false);
    }
  });
});
