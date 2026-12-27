/**
 * A DELETED RULE SAYS WHAT IT MOVED (#2056).
 *
 * Saving a rule says how many transactions it re-filed. Deleting one re-files them too, and the
 * bar said only "Rule removed". The delete now answers with the same numbers, and the bar beside
 * Undo reads them; a scan that ran out of time says so instead of a count, as a save does (#2025).
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { act, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import type { CategoryRead, RuleDeleteResult, RuleRead } from "@/lib/types";

const RULE: RuleRead = {
  id: 4,
  pattern: "(?i)albert.heijn|jumbo",
  match_field: "counterparty_name",
  category_id: "cat_groceries",
  priority: 70,
  is_active: true,
  amount_min: 5,
  amount_max: 120,
  created_at: "2026-09-01T00:00:00Z",
  updated_at: "2026-09-01T00:00:00Z",
};

const CATS: CategoryRead[] = [
  {
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: "cart",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

type Handlers = {
  onSuccess: (result: RuleDeleteResult) => void;
  onError: (err: unknown) => void;
};

const { delMutate, createMutate } = vi.hoisted(() => ({
  delMutate: vi.fn(),
  createMutate: vi.fn(),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: [RULE], isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: vi.fn(), mutate: createMutate, isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: delMutate, isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

/** Delete rule 4 from its form; the mutation answers after the press, as a request does. */
async function deleteRule(answer: (handlers: Handlers) => void): Promise<void> {
  delMutate.mockImplementation((_id: number, handlers: Handlers) => {
    void Promise.resolve().then(() => answer(handlers));
  });
  render(<RulesSection />);
  fireEvent.click(document.querySelector('[data-rule-row="4"]')!);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  });
  expect(delMutate).toHaveBeenCalledTimes(1);
  expect(delMutate.mock.calls[0]![0]).toBe(4);
}

const said = (result: RuleDeleteResult) => (handlers: Handlers) => handlers.onSuccess(result);

/** The undo bar holding `text`, or a failure when there is none. */
function bar(text: string): HTMLElement {
  return screen.getByText(text).closest('[role="status"]') as HTMLElement;
}

describe("deleting a rule", () => {
  beforeEach(() => {
    delMutate.mockReset();
    createMutate.mockReset();
  });

  it("says how many transactions it re-filed, beside Undo", async () => {
    await deleteRule(said({ matched: 2, recategorized: 2, timed_out: false }));

    const shown = bar("Rule removed. 2 transactions re-filed.");
    expect(shown).not.toBeNull();
    expect(within(shown).getByRole("button", { name: "Undo" })).toBeTruthy();
  });

  it("says one transaction in the singular", async () => {
    await deleteRule(said({ matched: 1, recategorized: 1, timed_out: false }));

    expect(bar("Rule removed. 1 transaction re-filed.")).not.toBeNull();
  });

  it("says nothing moved when the rows were already where another rule puts them", async () => {
    await deleteRule(said({ matched: 2, recategorized: 0, timed_out: false }));

    expect(bar("Rule removed. Nothing moved.")).not.toBeNull();
    expect(screen.queryByText(/re-filed/)).toBeNull();
  });

  it("raises no bar when the delete fails, and says it failed", async () => {
    await deleteRule((handlers) =>
      handlers.onError(new ApiError(500, "API DELETE /rules/4 → 500")),
    );

    expect(screen.queryByText(/^Rule removed/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    expect(screen.getByText("Something went wrong. Please try again.")).toBeTruthy();
  });

  it("Undo puts the same rule back", async () => {
    await deleteRule(said({ matched: 2, recategorized: 2, timed_out: false }));

    fireEvent.click(
      within(bar("Rule removed. 2 transactions re-filed.")).getByRole("button", { name: "Undo" }),
    );

    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(createMutate.mock.calls[0]![0]).toEqual({
      pattern: "(?i)albert.heijn|jumbo",
      match_field: "counterparty_name",
      category_id: "cat_groceries",
      priority: 70,
      is_active: true,
      amount_min: 5,
      amount_max: 120,
    });
  });

  it("says it ran out of time instead of a count", async () => {
    await deleteRule(said({ matched: 0, recategorized: 0, timed_out: true }));

    const shown = screen.getByText(/^Rule removed\. .*took too long/);
    expect(shown.textContent).not.toMatch(/\d/);
    expect(screen.queryByText(/Nothing moved/)).toBeNull();
    expect(
      within(shown.closest('[role="status"]') as HTMLElement).getByRole("button", { name: "Undo" }),
    ).toBeTruthy();
  });
});

describe("the delete call", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("hands the screen the numbers a rule delete answers with", async () => {
    const answer = { matched: 2, recategorized: 2, timed_out: false };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify(answer), { status: 200 })),
    );

    await expect(api.rules.delete(4)).resolves.toEqual(answer);
  });

  it("still resolves to nothing on a delete that answers 204", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));

    await expect(api.categories.delete("cat-1")).resolves.toBeUndefined();
  });
});
