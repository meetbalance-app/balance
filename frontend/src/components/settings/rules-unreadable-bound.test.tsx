/**
 * AN AMOUNT BOUND THAT CANNOT BE READ IS NOT "NO BOUND" — her answer B1 of 24 September 2026:
 * *"Overal de weigerzin. Een bedrag dat stil wordt genegeerd, leest als opgeslagen, en dat is erger
 * dan een fout."* Here the silence was worse than a drop: an unreadable minimum travelled as `null`,
 * which the engine reads as no minimum, so the rule was saved WIDER than typed and the preview
 * counted a rule nobody wrote.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CategoryRead, RuleRead } from "@/lib/types";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";

const RULES: RuleRead[] = [
  {
    id: 4,
    pattern: "(?i)albert.heijn|jumbo",
    match_field: "counterparty_name",
    category_id: "cat_groceries",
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
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: "cart",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

const { updateRule, testMutate } = vi.hoisted(() => ({
  updateRule: vi.fn(),
  testMutate: vi.fn(),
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
    useUpdateRule: () => ({ mutateAsync: updateRule, mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: testMutate, isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

const REFUSAL = "I can't read that amount.";
const openRule = () => fireEvent.click(document.querySelector('[data-rule-row="4"]')!);

beforeEach(() => {
  updateRule.mockReset();
  updateRule.mockResolvedValue({ recategorized: 0 });
  testMutate.mockReset();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("an amount bound the rule form cannot read", () => {
  it("is refused under its field instead of saving the rule without it", async () => {
    render(<RulesSection />);
    openRule();
    const min = screen.getByLabelText("Min. €");
    fireEvent.change(min, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const refusal = screen.getByText(REFUSAL);
    expect(refusal).toHaveAttribute("role", "alert");
    expect(min).toHaveAttribute("aria-invalid", "true");
    expect(min).toHaveAttribute("aria-describedby", refusal.id);
    expect(min).toHaveValue("twaalf");
    expect(updateRule).not.toHaveBeenCalled();

    fireEvent.change(min, { target: { value: "12,50" } });
    expect(screen.queryByText(REFUSAL)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateRule).toHaveBeenCalledTimes(1));
    expect(updateRule.mock.calls[0]![0]).toMatchObject({ id: 4, body: { amount_min: 12.5 } });
  });

  it("is refused on Test as well, and nothing is tried", () => {
    render(<RulesSection />);
    openRule();
    fireEvent.change(screen.getByLabelText("Min. €"), { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(testMutate).not.toHaveBeenCalled();
  });

  it("takes a bound of only spaces as no bound, as before", async () => {
    render(<RulesSection />);
    openRule();
    fireEvent.change(screen.getByLabelText("Min. €"), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.queryByText(REFUSAL)).toBeNull();
    await waitFor(() => expect(updateRule).toHaveBeenCalledTimes(1));
    expect(updateRule.mock.calls[0]![0]).toMatchObject({ id: 4, body: { amount_min: null } });
  });

  it("counts nothing rather than a rule wider than the one typed", () => {
    vi.useFakeTimers();
    render(<RulesSection />);
    openRule();
    fireEvent.change(screen.getByLabelText("Max. €"), { target: { value: "twaalf" } });
    act(() => {
      vi.advanceTimersByTime(450); // past the 400 ms debounce
    });
    expect(testMutate).not.toHaveBeenCalled();
  });
});

/* THE BOUND IS IN THE BASE, and the label names the base's sign (#1850): "Min. €" on a dollar
   installation named a currency the amount is not in. */
describe("the amount bounds on a dollar installation", () => {
  afterEach(() => setInstallationRegion({ ...DEFAULT_REGION }));

  it("names the dollar", () => {
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
    render(<RulesSection />);
    openRule();
    expect(screen.getByLabelText("Min. $")).toBeInTheDocument();
    expect(screen.getByLabelText("Max. $")).toBeInTheDocument();
    expect(screen.queryByLabelText("Min. €")).toBeNull();
  });
});
