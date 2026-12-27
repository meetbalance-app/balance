import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TransactionSplitEditor } from "./transaction-split-editor";
import type { TransactionSplit } from "@/lib/types";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/**
 * A SPLIT'S PARTS ON THE GRID OF THE TRANSACTION'S CURRENCY (#1906).
 *
 * The editor rounded every part, the sum and the remainder to the cent whatever the currency: a
 * dinar part of 1.234 was saved as 1.23, so the parts the server stored no longer added up to the
 * payment they divide, and a change of one fil read as no change at all. A yen part was held to
 * hundredths of a yen, which no yen payment has.
 */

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
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCategoryUsage: () => ({ data: undefined }),
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

function renderEditor(amount: number, currency: string, initialSplits: TransactionSplit[]) {
  const onSave = vi.fn();
  render(
    <TransactionSplitEditor
      amount={amount}
      currency={currency}
      initialSplits={initialSplits}
      saving={false}
      onSave={onSave}
    />,
  );
  return onSave;
}

const DINAR: TransactionSplit[] = [
  { category_id: "c_groc", amount: -1.234, note: "" },
  { category_id: "c_din", amount: -1.235, note: "" },
];

describe("the split editor on the currency's grid", () => {
  it("saves a dinar part with its fils", () => {
    const onSave = renderEditor(-2.469, "KWD", DINAR);
    const notes = screen.getAllByPlaceholderText("txnDetail.splitNotePlaceholder");
    fireEvent.change(notes[0]!, { target: { value: "shared" } });
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledWith([
      { category_id: "c_groc", amount: -1.234, note: "shared" },
      { category_id: "c_din", amount: -1.235, note: null },
    ]);
  });

  it("counts a change of one fil as a change", () => {
    renderEditor(-2.469, "KWD", DINAR);
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    fireEvent.change(amounts[0]!, { target: { value: "-1.233" } });
    fireEvent.change(amounts[1]!, { target: { value: "-1.236" } });
    expect(screen.getByText("txnDetail.splitBalanced")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "common.save" })).toBeEnabled();
  });

  it("reads a yen part in whole yen", () => {
    const onSave = renderEditor(-1200, "JPY", []);
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitChooseCategory" }));
    fireEvent.click(screen.getByRole("button", { name: /^Dining/ }));
    // A fraction of a yen is no part of a yen payment: the part reads as ¥1,200 and balances.
    fireEvent.change(screen.getByLabelText("txnDetail.splitAmountLabel"), {
      target: { value: "-1200.4" },
    });
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledWith([{ category_id: "c_din", amount: -1200, note: null }]);
  });

  /* THE FIGURES IT CHECKS ARE THE FIGURES IT SAVES. The balance once added the parts as typed and
     Save then rounded each one on its own: two yen parts of -600.5 under a payment of -1201 read
     as balanced, went out as -600 twice, and the server refused the -1200 they add up to. */
  it("does not call a yen split balanced when its saved parts fall short", () => {
    const onSave = renderEditor(-1201, "JPY", [
      { category_id: "c_groc", amount: -600, note: "" },
      { category_id: "c_din", amount: -601, note: "" },
    ]);
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    fireEvent.change(amounts[0]!, { target: { value: "-600.5" } });
    fireEvent.change(amounts[1]!, { target: { value: "-600.5" } });
    expect(screen.queryByText("txnDetail.splitBalanced")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).not.toHaveBeenCalled();
  });

  it("refuses a yen part that rounds to nothing", () => {
    const onSave = renderEditor(-1200, "JPY", [{ category_id: "c_groc", amount: -1200, note: "" }]);
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    fireEvent.click(screen.getAllByRole("button", { name: "txnDetail.splitChooseCategory" })[0]!);
    fireEvent.click(screen.getByRole("button", { name: /^Dining/ }));
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    // A part of 0.4 yen is a part of nothing, which the server refuses.
    fireEvent.change(amounts[1]!, { target: { value: "-0.4" } });
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).not.toHaveBeenCalled();
  });

  it("does not call a dinar split balanced a fil short", () => {
    // Two parts of -1.2345 are saved as -1.234 twice: -2.468 of a -2.469 payment.
    const onSave = renderEditor(-2.469, "KWD", DINAR);
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    fireEvent.change(amounts[0]!, { target: { value: "-1.2345" } });
    fireEvent.change(amounts[1]!, { target: { value: "-1.2345" } });
    expect(screen.queryByText("txnDetail.splitBalanced")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).not.toHaveBeenCalled();
  });

  it("rounds a typed part once, half away from zero, through its text (#1850)", () => {
    /* 1.005 is 1.00499999… as a float, and `Math.round(1.005 * 100)` made it a cent less than the
       server's rule: two such parts read as 2.00 of a payment of 2.02 and could not be saved. */
    const onSave = renderEditor(2.02, "EUR", [
      { category_id: "c_groc", amount: 1.01, note: "" },
      { category_id: "c_din", amount: 1.01, note: "" },
    ]);
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    fireEvent.change(amounts[0]!, { target: { value: "1.005" } });
    fireEvent.change(amounts[1]!, { target: { value: "1.005" } });
    fireEvent.change(screen.getAllByPlaceholderText("txnDetail.splitNotePlaceholder")[0]!, {
      target: { value: "half" },
    });
    expect(screen.getByText("txnDetail.splitBalanced")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "common.save" }));
    expect(onSave).toHaveBeenCalledWith([
      { category_id: "c_groc", amount: 1.01, note: "half" },
      { category_id: "c_din", amount: 1.01, note: null },
    ]);
  });

  it("adds a negative half the same way, away from zero", () => {
    renderEditor(-2.02, "EUR", []);
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    fireEvent.click(screen.getByRole("button", { name: "txnDetail.splitAddPart" }));
    const amounts = screen.getAllByLabelText("txnDetail.splitAmountLabel");
    fireEvent.change(amounts[0]!, { target: { value: "-1.005" } });
    fireEvent.change(amounts[1]!, { target: { value: "-1.005" } });
    expect(screen.getByText("txnDetail.splitBalanced")).toBeInTheDocument();
  });
});
