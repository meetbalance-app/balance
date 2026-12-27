/**
 * A REPEAT INSIDE A REPEAT (#1970).
 *
 * `(a+)+` can hold the app for minutes on one description, so the server refuses it on save and
 * in the preview with the code `rules.nested_repeat`, and the form says what to change instead of
 * calling it unreadable. A rule stored before the refusal is skipped by the engine: its row says
 * so, or it would stop filing without a word.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import type { CategoryRead, RuleRead } from "@/lib/types";

function rule(id: number, pattern: string, skipped: boolean): RuleRead {
  return {
    id,
    pattern,
    match_field: "description",
    category_id: "cat_groceries",
    priority: 100,
    is_active: true,
    amount_min: null,
    amount_max: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-01T00:00:00Z",
    pattern_skipped: skipped,
  };
}

const RULES = [rule(1, "^(\\w+\\s?)+$", true), rule(2, "jumbo", false)];

const CATS: CategoryRead[] = [
  {
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: null,
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
];

const { testMutate, updateMutateAsync } = vi.hoisted(() => ({
  testMutate: vi.fn(),
  updateMutateAsync: vi.fn(),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: RULES, isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: updateMutateAsync, mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: testMutate, isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

const NESTED = () =>
  new ApiError(422, "The pattern repeats a part that itself repeats", "rules.nested_repeat");

describe("a pattern with a repeat inside a repeat", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    testMutate.mockReset();
    updateMutateAsync.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("marks the stored rule the engine skips, and only that rule", () => {
    render(<RulesSection />);

    const skipped = document.querySelector<HTMLElement>('[data-rule-row="1"]')!;
    const live = document.querySelector<HTMLElement>('[data-rule-row="2"]')!;
    expect(skipped.textContent).toContain("pattern skipped");
    expect(live.textContent).not.toContain("pattern skipped");
  });

  it("says what to change when the preview refuses it", () => {
    render(<RulesSection />);
    fireEvent.click(document.querySelector('[data-rule-row="1"]')!);
    act(() => {
      vi.advanceTimersByTime(450);
    });
    const calls = testMutate.mock.calls;
    const handlers = calls[calls.length - 1]![1] as { onError: (err: unknown) => void };
    act(() => {
      handlers.onError(NESTED());
    });

    expect(screen.getByText(/Repeat the inner part only/)).toBeTruthy();
    expect(screen.queryByText(/not a pattern Balance can read yet/)).toBeNull();
  });

  it("says what to change when Save is refused", async () => {
    updateMutateAsync.mockRejectedValue(NESTED());
    render(<RulesSection />);
    fireEvent.click(document.querySelector('[data-rule-row="2"]')!);
    fireEvent.change(screen.getByLabelText("Pattern"), { target: { value: "(a+)+" } });

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });

    expect(updateMutateAsync).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/Repeat the inner part only/)).toBeTruthy();
    expect(screen.queryByText(/Something went wrong/)).toBeNull();
  });
});
