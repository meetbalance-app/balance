/**
 * THE PREVIEW APPLIES THE ENGINE'S DIRECTION RULE (#1018).
 *
 * The engine never files a payment out under an income category, whatever stage proposed it — the
 * reader's own rule included. The preview used to count every row the pattern hit, so a rule
 * aimed at Salaris reported matches it was never going to make. Now the request carries the
 * category the rule assigns, the server leaves the refused rows out of the count and reports them
 * apart, and the reading line under the answer says so — only when there are some.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CategoryRead, RuleRead, RuleTestResult } from "@/lib/types";

const RULES: RuleRead[] = [
  {
    id: 4,
    pattern: "(?i)albert.heijn|jumbo",
    match_field: "counterparty_name",
    category_id: "cat_salary",
    priority: 100,
    is_active: true,
    amount_min: null,
    amount_max: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-01T00:00:00Z",
  },
];

const CATS: CategoryRead[] = [
  {
    id: "cat_salary",
    name: "Salary",
    color: null,
    icon: "wallet",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

const { testMutate } = vi.hoisted(() => ({ testMutate: vi.fn() }));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: RULES, isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: testMutate, isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

function result(partial: Partial<RuleTestResult>): RuleTestResult {
  return {
    match_count: 1,
    total_scanned: 3,
    samples: [],
    unmatched_samples: [],
    months: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1],
    months_start: "2025-10-01",
    already_categorized: 0,
    oldest_match: null,
    refused_by_direction: 0,
    ...partial,
  };
}

describe("the rule preview and the engine's direction rule", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    testMutate.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("sends the category the rule assigns, and names the rows the engine will refuse", () => {
    render(<RulesSection />);
    fireEvent.click(document.querySelector('[data-rule-row="4"]')!);
    act(() => {
      vi.advanceTimersByTime(450); // past the 400 ms debounce
    });

    expect(testMutate).toHaveBeenCalledTimes(1);
    const [request, handlers] = testMutate.mock.calls[0] as [
      Record<string, unknown>,
      { onSuccess: (r: RuleTestResult) => void },
    ];
    expect(request.category_id).toBe("cat_salary");

    act(() => {
      handlers.onSuccess(result({ match_count: 1, refused_by_direction: 2 }));
    });
    expect(screen.getByText(/2 more are payments out and never become income/)).toBeTruthy();
  });

  it("says nothing about direction when nothing was refused", () => {
    render(<RulesSection />);
    fireEvent.click(document.querySelector('[data-rule-row="4"]')!);
    act(() => {
      vi.advanceTimersByTime(450);
    });
    const [, handlers] = testMutate.mock.calls[0] as [
      Record<string, unknown>,
      { onSuccess: (r: RuleTestResult) => void },
    ];
    act(() => {
      handlers.onSuccess(result({ match_count: 3, refused_by_direction: 0 }));
    });
    expect(screen.queryByText(/payments? out and never become/)).toBeNull();
  });
});
