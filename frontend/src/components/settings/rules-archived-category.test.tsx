/**
 * A RULE TO AN ARCHIVED CATEGORY STAYS, MARKED (#1968).
 *
 * Deleting a category archives it, and the engine files no new row under it any more. The rule
 * that points at it stays on the Rules page, so bringing the category back makes it file again —
 * but it is marked, with the archived category's own name, where it read a bare id before. Its
 * form starts without a category: the server refuses an archived one, so Save waits until the
 * reader chooses another.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { CategoryRead, RuleRead } from "@/lib/types";

function rule(id: number, categoryId: string): RuleRead {
  return {
    id,
    pattern: `pattern${id}`,
    match_field: "counterparty_name",
    category_id: categoryId,
    priority: 100,
    is_active: true,
    amount_min: null,
    amount_max: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-01T00:00:00Z",
  };
}

function category(id: string, name: string, archived: boolean): CategoryRead {
  return {
    id,
    name,
    color: null,
    icon: null,
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
    is_archived: archived,
  };
}

const RULES = [rule(1, "cat_klusjes"), rule(2, "cat_groceries")];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: RULES, isLoading: false }),
    useCategories: () => ({
      data: [category("cat_groceries", "Groceries", false)],
      isLoading: false,
    }),
    useArchivedCategories: () => ({
      data: [category("cat_klusjes", "Odd jobs", true)],
      isLoading: false,
    }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

describe("a rule whose category was archived", () => {
  it("names the category and marks the rule, and only that rule", () => {
    render(<RulesSection />);

    const marked = document.querySelector<HTMLElement>('[data-rule-row="1"]')!;
    const live = document.querySelector<HTMLElement>('[data-rule-row="2"]')!;
    expect(marked.textContent).toContain("Odd jobs");
    expect(marked.textContent).not.toContain("cat_klusjes");
    expect(marked.textContent).toContain("category archived");
    expect(live.textContent).toContain("Groceries");
    expect(live.textContent).not.toContain("category archived");
  });

  it("opens its form with Save waiting for another category", () => {
    render(<RulesSection />);

    fireEvent.click(document.querySelector('[data-rule-row="1"]')!);

    expect(screen.getByRole("button", { name: "Save" })).toHaveProperty("disabled", true);
  });

  it("keeps the category of a rule to a live one in its form", () => {
    render(<RulesSection />);

    fireEvent.click(document.querySelector('[data-rule-row="2"]')!);

    expect(screen.getByRole("button", { name: "Save" })).toHaveProperty("disabled", false);
  });
});
