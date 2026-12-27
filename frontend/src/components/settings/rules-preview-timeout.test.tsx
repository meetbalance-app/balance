/**
 * A FAILED PREVIEW SAYS SO, AND LEAVES NO COUNT BEHIND (#1391).
 *
 * The preview reads every transaction now, and its only protection is the server's time limit.
 * When that runs out the answer is a 422 — and the form used to keep the previous pattern's count,
 * shown as the answer to the one now typed. Now the count goes, and the sentence says which
 * failure it was: out of time (the server's `rules.test_timed_out`) or a pattern that does not
 * parse (a 422 without that code) — never "nothing tried yet" about a pattern that was just tried.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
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

const { testMutate, testMutateAsync } = vi.hoisted(() => ({
  testMutate: vi.fn(),
  testMutateAsync: vi.fn(),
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
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: testMutateAsync, mutate: testMutate, isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

type Handlers = {
  onSuccess: (r: RuleTestResult) => void;
  onError: (err: unknown) => void;
};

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

function lastHandlers(): Handlers {
  const calls = testMutate.mock.calls;
  return calls[calls.length - 1]![1] as Handlers;
}

/** Open rule 4 as the form and let the 400 ms debounce fire the live preview. */
function openRule(): Handlers {
  render(<RulesSection />);
  fireEvent.click(document.querySelector('[data-rule-row="4"]')!);
  act(() => {
    vi.advanceTimersByTime(450);
  });
  return lastHandlers();
}

const TIMED_OUT = () =>
  new ApiError(422, "Pattern took too long to evaluate", "rules.test_timed_out");

describe("a rule preview that failed", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    testMutate.mockReset();
    testMutateAsync.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("clears the last count and names the time limit when the scan runs out of time", () => {
    const first = openRule();
    act(() => {
      first.onSuccess(result({ match_count: 1, total_scanned: 3 }));
    });
    expect(screen.getByText("1 of 3")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Pattern"), { target: { value: "(a+)+$" } });
    act(() => {
      vi.advanceTimersByTime(450);
    });
    const second = lastHandlers();
    act(() => {
      second.onError(TIMED_OUT());
    });

    expect(screen.queryByText("1 of 3")).toBeNull();
    expect(screen.getByText(/took too long to check against all your transactions/)).toBeTruthy();
  });

  it("names a pattern that does not parse, and does not claim nothing was tried", () => {
    const handlers = openRule();
    act(() => {
      handlers.onError(new ApiError(422, "API POST /rules/test → 422"));
    });

    expect(screen.getByText(/not a pattern Balance can read yet/)).toBeTruthy();
    expect(screen.queryByText(/took too long/)).toBeNull();
    expect(screen.queryByText(/Nothing tried yet/)).toBeNull();
    // What Save does is still true after a failed try, so that sentence stays.
    expect(screen.getByText(/^Saving also files/)).toBeTruthy();
  });

  it("the Test button sends the rule's category and says when it ran out of time", async () => {
    testMutateAsync.mockRejectedValue(TIMED_OUT());
    const handlers = openRule();
    act(() => {
      handlers.onSuccess(result({ match_count: 1, total_scanned: 3 }));
    });
    expect(screen.getByText("1 of 3")).toBeTruthy();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Test" }));
    });

    expect(testMutateAsync).toHaveBeenCalledTimes(1);
    const [request] = testMutateAsync.mock.calls[0] as [Record<string, unknown>];
    expect(request.category_id).toBe("cat_salary");
    expect(screen.queryByText("1 of 3")).toBeNull();
    expect(screen.getByText(/took too long to check against all your transactions/)).toBeTruthy();
  });
});
