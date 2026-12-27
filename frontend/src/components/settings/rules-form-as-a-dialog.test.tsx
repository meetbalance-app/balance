/**
 * A RULE FROM THE ROW, WHERE THE ROW IS — #773 point 3, the owner's decision of 21 September
 * 2026 (a reversal of the 19 September "after block #1077", on the precedent of #1072: build now
 * in the form that exists, she corrects afterwards).
 *
 * Measured: the dialog stand opens on the form already filled from the row (pattern, field,
 * category, the two candidates marked "from a transaction"); Save writes the rule and hands the
 * "N rows filed" answer out through `onClose`; Escape and the close mark hand out nothing; and
 * no list, strip or URL reading comes with it.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CategoryRead } from "@/lib/types";

const CATS: CategoryRead[] = [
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
    id: "cat_salary",
    name: "Salary",
    color: null,
    icon: "coins",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
];

const createMutateAsync = vi.fn();

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: createMutateAsync, mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
  };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: { ...actual.api, rules: { test: vi.fn(async () => ({ match_count: 3, sample: [] })) } },
  };
});

/* The category field is her C2 picker (#1388), which counts the categories when it opens — a
   request this file is not about, and one a test box has nobody to answer. */
vi.mock("@/hooks/queries/categories", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useCategoryUsage: () => ({ data: undefined }) };
});

import { RulesSection } from "./rules-section";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

const PREFILL = {
  pattern: "Sanne Voorbeeld",
  field: "counterparty_name" as const,
  category: "cat_groceries",
  altPattern: "Zakgeld week",
  altField: "description" as const,
};

beforeEach(() => {
  createMutateAsync.mockReset();
  createMutateAsync.mockResolvedValue({ recategorized: 12 });
});

describe("the rule form as a dialog", () => {
  it("opens on the form already filled from the row, with both candidates, and no list around it", () => {
    render(<RulesSection dialog={{ prefill: PREFILL, onClose: vi.fn() }} />);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(document.querySelector('[data-rule-form="new"]')).not.toBeNull();
    expect((screen.getByDisplayValue("Sanne Voorbeeld") as HTMLInputElement).value).toBe(
      "Sanne Voorbeeld",
    );
    expect(screen.getByText("Pre-filled from transaction")).toBeInTheDocument();
    // Both candidates, as the field each one matches on — the pattern itself is the input's.
    expect(screen.getByRole("button", { name: "Description" })).toBeInTheDocument();
    expect(document.querySelector("[data-rule-band]")).toBeNull();
    expect(document.querySelector("#rules-section")).toBeNull();
  });

  it("Save writes the rule and hands the answer out through onClose", async () => {
    const onClose = vi.fn();
    render(<RulesSection dialog={{ prefill: PREFILL, onClose }} />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutateAsync).toHaveBeenCalledTimes(1));
    expect(createMutateAsync.mock.calls[0]![0]).toMatchObject({
      pattern: "Sanne Voorbeeld",
      match_field: "counterparty_name",
      category_id: "cat_groceries",
    });
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(onClose.mock.calls[0]![0]).toMatch(/12/);
  });

  it("Escape closes without saving and hands out nothing", () => {
    const onClose = vi.fn();
    render(<RulesSection dialog={{ prefill: PREFILL, onClose }} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onClose.mock.calls[0]![0]).toBeUndefined();
    expect(createMutateAsync).not.toHaveBeenCalled();
  });

  it("chooses the rule's category in her C2 picker (#1388)", async () => {
    render(<RulesSection dialog={{ prefill: PREFILL, onClose: vi.fn() }} />);
    // The prefilled category reads on the trigger, as it does in the transaction drawer.
    fireEvent.click(screen.getByRole("button", { name: "Groceries" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Salary/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutateAsync).toHaveBeenCalledTimes(1));
    expect(createMutateAsync.mock.calls[0]![0]).toMatchObject({ category_id: "cat_salary" });
  });
});
