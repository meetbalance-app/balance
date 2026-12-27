import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TransactionSplitEditor } from "./transaction-split-editor";
import type { TransactionSplit } from "@/lib/types";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

// Interpolating stub so {amount} placeholders still render deterministically.
vi.mock("@/lib/i18n/context", () => ({
  useT: () => (key: string, params?: Record<string, unknown>) =>
    params ? `${key}${JSON.stringify(params)}` : key,
}));

vi.mock("@/hooks/queries/categories", () => ({
  useCategories: () => ({
    data: [
      { id: "c_groc", name: "Groceries", is_archived: false },
      { id: "c_din", name: "Dining", is_archived: false },
    ],
  }),
  /* THE PICKER RESOLVES ITS NAMES BY ID (#912), so the mocked module has to carry the resolver as
     well — a `vi.mock` factory REPLACES the module, and a missing export is a load error rather
     than an undefined call, which is why all six cases in this file went red at once and not the
     one that renders the picker. The fallback is returned unchanged: `c_groc` and `c_din` are not
     curated ids, so a real `useCategoryName` would answer with the stored name too. */
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  /* AND THE PICKER IS HER C2 NOW (#1388): it counts the categories when it opens and offers "new
     category" without leaving the drawer, so the replaced module carries those two hooks too, for
     the same reason as the resolver above. */
  useCategoryUsage: () => ({ data: undefined }),
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

function renderEditor(initialSplits: TransactionSplit[], onSave = vi.fn()) {
  render(
    <TransactionSplitEditor
      amount={-100}
      currency="EUR"
      initialSplits={initialSplits}
      saving={false}
      onSave={onSave}
    />,
  );
  return onSave;
}

const balanced: TransactionSplit[] = [
  { category_id: "c_groc", amount: -40, note: "" },
  { category_id: "c_din", amount: -60, note: "" },
];

describe("TransactionSplitEditor", () => {
  it("shows the empty hint and adds a part seeded with the remainder", () => {
    renderEditor([]);
    // The hint now NAMES the figure the parts have to reach, so the stub's key arrives with its
    // interpolation appended rather than alone — asserting on the key alone would pass while the
    // amount silently went missing.
    expect(screen.getByText(/txnDetail\.splitEmptyHint/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    const amountInput = screen.getByLabelText("txnDetail.splitAmountLabel") as HTMLInputElement;
    // First part defaults to the whole remaining amount (-100).
    expect(amountInput.value).toBe("-100");
  });

  it("disables save when the split set is unchanged", () => {
    renderEditor(balanced);
    expect(screen.getByRole("button", { name: "common.save" })).toBeDisabled();
    // Balanced set shows the balanced indicator, not a remainder.
    expect(screen.getByText("txnDetail.splitBalanced")).toBeInTheDocument();
  });

  it("saves a dirty, balanced split with a normalized payload", () => {
    const onSave = renderEditor(balanced);
    // Editing a note makes it dirty while keeping it balanced.
    const noteInputs = screen.getAllByPlaceholderText("txnDetail.splitNotePlaceholder");
    // getAllBy* throws on zero matches, so index 0 is guaranteed to exist.
    fireEvent.change(noteInputs[0]!, { target: { value: "  shared  " } });

    const saveButton = screen.getByRole("button", { name: "common.save" });
    expect(saveButton).toBeEnabled();
    fireEvent.click(saveButton);

    expect(onSave).toHaveBeenCalledWith([
      { category_id: "c_groc", amount: -40, note: "shared" },
      { category_id: "c_din", amount: -60, note: null },
    ]);
  });

  it("disables save when parts do not sum to the transaction amount", () => {
    renderEditor(balanced);
    const amountInputs = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    // -40 -> -30 leaves a -10 remainder (unbalanced).
    // getAllBy* throws on zero matches, so index 0 is guaranteed to exist.
    fireEvent.change(amountInputs[0]!, { target: { value: "-30" } });

    expect(screen.getByRole("button", { name: "common.save" })).toBeDisabled();
    // A remainder is surfaced (key + interpolated {amount}).
    expect(screen.getByText(/txnDetail\.splitRemaining/)).toBeInTheDocument();
  });

  it("disables save on a balanced-but-wrong-sign part (sign check, not balance/dirty)", () => {
    // Start from a valid set, then edit to -140 / +40. Those still sum to the parent
    // -100, so the set is BALANCED and DIRTY — meaning the only remaining reason save can
    // stay disabled is the per-part same-sign rule (+40 against an expense parent). This
    // isolates the sign validation; the previous version passed an unedited set, so save
    // was disabled merely for being unchanged and never exercised the sign path.
    renderEditor(balanced);
    const amountInputs = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    // The balanced fixture renders two parts, so indices 0 and 1 both exist.
    fireEvent.change(amountInputs[0]!, { target: { value: "-140" } });
    fireEvent.change(amountInputs[1]!, { target: { value: "40" } });

    // Balanced indicator proves remainder is 0 (so !balanced is not the disqualifier)...
    expect(screen.getByText("txnDetail.splitBalanced")).toBeInTheDocument();
    // ...yet save stays disabled purely because of the wrong-sign +40 part.
    expect(screen.getByRole("button", { name: "common.save" })).toBeDisabled();
  });

  it("clears splits by removing every part and saving []", () => {
    const onSave = renderEditor(balanced);
    // Re-query each iteration: removing by index invalidates a cached collection.
    while (screen.queryAllByLabelText("common.delete").length > 0) {
      // Loop guard proves at least one delete control exists, so index 0 is present.
      fireEvent.click(screen.getAllByLabelText("common.delete")[0]!);
    }
    expect(screen.getByText("txnDetail.splitClearedHint")).toBeInTheDocument();

    const saveButton = screen.getByRole("button", { name: "common.save" });
    expect(saveButton).toBeEnabled();
    fireEvent.click(saveButton);
    expect(onSave).toHaveBeenCalledWith([]);
  });

  it("chooses a part's category in her C2 picker (#1388)", () => {
    const onSave = renderEditor([]);
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    // The trigger reads its placeholder until a category is chosen, and opens the picker.
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitChooseCategory" }));
    fireEvent.click(screen.getByRole("button", { name: /^Dining/ }));

    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledWith([{ category_id: "c_din", amount: -100, note: null }]);
  });

  it("keeps a part's amount as typed and reads it at save (#1641)", () => {
    const onSave = vi.fn();
    render(
      <TransactionSplitEditor
        amount={1234.5}
        currency="EUR"
        initialSplits={[{ category_id: "c_groc", amount: 1000, note: "" }]}
        saving={false}
        onSave={onSave}
      />,
    );
    const amountInput = screen.getByLabelText("txnDetail.splitAmountLabel") as HTMLInputElement;
    // One character at a time. The field was drawn again from the figure each keystroke made, so
    // "1." came back as "1" and "1.234," as "1234": a separator vanished as it was typed.
    for (const typed of ["1", "1.", "1.2", "1.23", "1.234", "1.234,", "1.234,5"]) {
      fireEvent.change(amountInput, { target: { value: typed } });
      expect(amountInput.value).toBe(typed);
    }

    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledWith([{ category_id: "c_groc", amount: 1234.5, note: null }]);
  });
});
