/**
 * THE CELL FILES AND DOES NOT ASK (#1313). A category chosen in the transaction list files that row
 * through the PATCH — which also teaches the memory, so the counterparty's other rows follow — and
 * nothing asks afterwards: the inline rule prompt that used to appear under the row is gone, and
 * asking about a counterparty is the question screen's job (#1310).
 *
 * THE PICKER IS DRIVEN FOR REAL — open, choose — because that is the path a reader takes.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CategoryRead, TransactionRead } from "@/lib/types";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

const mocks = vi.hoisted(() => ({ patchMutate: vi.fn(), archivedAsked: vi.fn() }));

vi.mock("@/hooks/use-api", () => ({
  useCategories: () => ({ data: CATEGORIES, isLoading: false }),
  useArchivedCategories: (enabled = true) => {
    mocks.archivedAsked(enabled);
    return { data: enabled ? ARCHIVED : undefined, isLoading: false };
  },
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  usePatchTransaction: () => ({ mutate: mocks.patchMutate, isPending: false }),
  useCategorySuggest: () => ({ data: undefined }),
  useCategoryUsage: () => ({ data: undefined }),
}));

const CATEGORIES: CategoryRead[] = (
  [
    ["cat_transport", "Transport"],
    ["cat_personal_care", "Personal care"],
  ] as const
).map(([id, name]) => ({
  id,
  name,
  parent_id: null,
  color: null,
  icon: null,
  monthly_budget: 0,
  exclude_from_cashflow: false,
  is_active: true,
})) as unknown as CategoryRead[];

// Deleted in Settings, so archived (#1078): in no picker, still the category of its rows.
const ARCHIVED = [
  { ...CATEGORIES[0], id: "cat_hobby", name: "Model building", is_archived: true },
] as unknown as CategoryRead[];

function txn(extra: Partial<TransactionRead> = {}): TransactionRead {
  return {
    id: "t1",
    account_id: "acc1",
    booking_date: "2026-09-02",
    value_date: null,
    amount: -37.65,
    currency: "EUR",
    counterparty_name: "KAPSALON VOORBEELD",
    counterparty_iban: null,
    description: "CCV*KAPSALON VOORBEELD",
    category_id: "cat_transport",
    is_manual_override: false,
    is_internal_transfer: false,
    matched_transfer_id: null,
    notes: null,
    tags: null,
    splits: null,
    categorization_source: "ml",
    default_category_id: null,
    categorization_confidence: 0.9,
    created_at: "2026-09-02T00:00:00Z",
    updated_at: "2026-09-02T00:00:00Z",
    import_source: "psd2",
    ...extra,
  };
}

beforeEach(() => {
  mocks.patchMutate.mockReset();
  mocks.archivedAsked.mockReset();
});

describe("the category cell", () => {
  it("files the row it was chosen on, and asks nothing afterwards", async () => {
    const user = userEvent.setup();
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn()} />);

    await user.click(screen.getByRole("button", { name: /Change category/ }));
    // `fireEvent`, not `user.click`: the picker's rows re-render on hover (see the picker).
    fireEvent.click(await screen.findByRole("button", { name: /^Personal care/i }));

    expect(mocks.patchMutate).toHaveBeenCalledWith({
      id: "t1",
      body: { category_id: "cat_personal_care" },
    });
    expect(screen.queryByRole("button", { name: /always|Not now|rule/i })).toBeNull();
  });

  it("files a split row whole: the parts go with the new category (#2825, TXN-14)", async () => {
    const user = userEvent.setup();
    const { CategoryCell } = await import("./transaction-category-cell");
    const split = [
      { category_id: "cat_transport", amount: -20 },
      { category_id: "cat_personal_care", amount: -17.65 },
    ];
    render(<CategoryCell transaction={txn({ splits: split } as Partial<TransactionRead>)} />);

    await user.click(screen.getByRole("button", { name: /Change category/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^Personal care/i }));

    expect(mocks.patchMutate).toHaveBeenCalledWith({
      id: "t1",
      body: { category_id: "cat_personal_care", splits: [] },
    });
  });

  it("hands a hand-filed row back to the engine", async () => {
    const user = userEvent.setup();
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn({ is_manual_override: true })} />);

    await user.click(screen.getByRole("button", { name: /Change category/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Reset to automatic/i }));

    expect(mocks.patchMutate).toHaveBeenCalledWith({ id: "t1", body: { reset_to_default: true } });
  });

  it("names no category on the reset, since the engine decides it afresh (#1971)", async () => {
    // The remembered default is not what the reset files: the engine asks again through the cut.
    const user = userEvent.setup();
    const { CategoryCell } = await import("./transaction-category-cell");
    render(
      <CategoryCell
        transaction={txn({
          is_manual_override: true,
          category_id: "cat_personal_care",
          default_category_id: "cat_transport",
        })}
      />,
    );

    await user.click(screen.getByRole("button", { name: /Change category/ }));

    expect(await screen.findByRole("button", { name: "Reset to automatic" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Reset to automatic.*Transport/ })).toBeNull();
  });

  it("marks who filed the row, never how sure the model was (#1313)", async () => {
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn({ categorization_confidence: 0.5 })} />);

    expect(screen.getByTitle("Categorized by smart matching")).toBeInTheDocument();
    expect(screen.queryByTitle(/confident|%/)).toBeNull();
  });

  it("names a row kept under an archived category, not '-' (#2825, TXN-7)", async () => {
    const user = userEvent.setup();
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn({ category_id: "cat_hobby" })} />);

    expect(screen.getByText("Model building")).toBeInTheDocument();
    expect(mocks.archivedAsked).toHaveBeenLastCalledWith(true);
    // Named, not offered: the picker still lists the active categories only.
    await user.click(screen.getByRole("button", { name: /Change category/ }));
    expect(await screen.findByRole("button", { name: /^Personal care/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Model building/i })).toBeNull();
  });

  it("asks for the archived list only when the active one lacks the row's category", async () => {
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn()} />);

    expect(screen.getByText("Transport")).toBeInTheDocument();
    expect(mocks.archivedAsked).toHaveBeenLastCalledWith(false);
  });

  it("gives a row the description step filed the automatic mark", async () => {
    const { CategoryCell } = await import("./transaction-category-cell");
    render(<CategoryCell transaction={txn({ categorization_source: "description" })} />);

    expect(screen.getByTitle("Categorized automatically")).toBeInTheDocument();
  });
});
