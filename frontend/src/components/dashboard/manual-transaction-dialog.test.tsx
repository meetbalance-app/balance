/**
 * A HAND-TYPED ROW CARRIES ITS KIND, ITS NOTES AND ITS TAGS — #1074, her F7, the owner's
 * decision of 20 September 2026 (A: the bank-account half falls; the form gets these three).
 *
 * Measured: the form sends the kind it was set to, the notes and the tags; the default kind is
 * expense; a transfer sends no category and says what the sign means; a tag still in its field
 * when Save is pressed is sent too. The server signs the amount by the kind — that is measured
 * in `test_a_hand_typed_row_carries_its_kind.py`, not here.
 */
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

/* The category field is her C2 picker (#1388), which counts the categories when it opens — a
   request this file is not about, and one a test box has nobody to answer. */
vi.mock("@/hooks/queries/categories", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useCategoryUsage: () => ({ data: undefined }) };
});

import { ManualTransactionDialog } from "./manual-transaction-dialog";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

let createMutate: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  createMutate = vi.fn().mockResolvedValue({});
  vi.mocked(useApi.useCreateManualTransaction).mockReturnValue({
    mutateAsync: createMutate,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useCreateManualTransaction>);
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [{ id: "acc_cash", name: "Cash", is_manual: true }],
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useCategories).mockReturnValue({
    data: [{ id: "cat_groceries", name: "Groceries", parent_id: null }],
  } as unknown as ReturnType<typeof useApi.useCategories>);
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, fallback: string) => fallback) as unknown as ReturnType<
      typeof useApi.useCategoryName
    >,
  );
});

async function typeTheAmount(user: ReturnType<typeof userEvent.setup>) {
  const amount = screen.getByPlaceholderText(/12,50/);
  await user.clear(amount);
  await user.type(amount, "25");
}

function sent(): Record<string, unknown> {
  expect(createMutate).toHaveBeenCalledTimes(1);
  return createMutate.mock.calls[0]![0] as Record<string, unknown>;
}

describe("the manual-transaction form", () => {
  it("sends the kind, the notes and the tags — expense by default, the field tag included", async () => {
    const user = userEvent.setup();
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    expect(screen.getByRole("button", { name: "Expense", pressed: true })).toBeInTheDocument();
    await typeTheAmount(user);
    await user.type(screen.getByPlaceholderText("Add a note…"), "Saturday market");
    const tagField = screen.getByPlaceholderText("Add tag…");
    await user.type(tagField, "cash{enter}");
    await user.type(tagField, "market");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutate).toHaveBeenCalled());
    const body = sent();
    expect(body.kind).toBe("expense");
    expect(body.amount).toBe(25);
    expect(body.notes).toBe("Saturday market");
    expect(body.tags).toEqual(["cash", "market"]);
  });

  it("a transfer sends no category, and the hint says what the sign means", async () => {
    const user = userEvent.setup();
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Transfer" }));
    expect(screen.queryByText("Category")).toBeNull();
    expect(screen.getByText(/Negative = leaves this account/)).toBeInTheDocument();
    await typeTheAmount(user);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutate).toHaveBeenCalled());
    const body = sent();
    expect(body.kind).toBe("transfer");
    expect(body.category_id).toBeNull();
    expect(body.tags).toEqual([]);
    expect(body.notes).toBeNull();
  });

  it("an income is a kind, not a sign the reader has to remember", async () => {
    const user = userEvent.setup();
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Income" }));
    expect(screen.getByText(/The kind decides the sign/)).toBeInTheDocument();
    await typeTheAmount(user);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutate).toHaveBeenCalled());
    expect(sent().kind).toBe("income");
  });
});

/**
 * THE CATEGORY IS CHOSEN IN HER C2 PICKER (#1388), and its empty answer reads "No category": the
 * owner's answer of 24 September 2026. It read "— Automatic —" over a server that then locked the
 * row in Uncategorised; what the server does with the empty answer now is measured in
 * `test_a_hand_typed_row_without_a_category_goes_to_the_engine.py`. Here: the trigger's word while
 * nothing is chosen, and the picker's own row that hands a choice back.
 */
describe("the category, in the one picker", () => {
  it("names the empty answer No category, and nothing on the form promises an automatic filing", () => {
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    expect(screen.getByRole("button", { name: "No category" })).toBeInTheDocument();
    expect(screen.queryByText(/automatic/i)).toBeNull();
  });

  it("sends the category chosen in the picker", async () => {
    const user = userEvent.setup();
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    await typeTheAmount(user);
    await user.click(screen.getByRole("button", { name: "No category" }));
    // `fireEvent`, not `user.click`: the picker's rows re-render on hover (see the picker).
    fireEvent.click(await screen.findByRole("button", { name: /^Groceries/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutate).toHaveBeenCalled());
    expect(sent().category_id).toBe("cat_groceries");
  });

  it("hands a chosen category back to No category through the picker's own row", async () => {
    const user = userEvent.setup();
    renderWithI18n(<ManualTransactionDialog onClose={() => {}} />);
    await typeTheAmount(user);
    await user.click(screen.getByRole("button", { name: "No category" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Groceries/ }));
    await user.click(screen.getByRole("button", { name: "Groceries" }));
    fireEvent.click(await screen.findByRole("button", { name: "No category" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createMutate).toHaveBeenCalled());
    expect(sent().category_id).toBeNull();
  });
});
