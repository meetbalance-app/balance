/**
 * A row typed by hand is fully the reader's (#1065, #1066): the five fields draft into the PATCH
 * body the drawer sends, only what changed travels, an unreadable amount is `null` (refused by the
 * panel's attempt, not sent), and a bank row never counts as manual.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { AccountRead, TransactionRead } from "@/lib/types";
import { setActiveLocale } from "@/lib/i18n/runtime";

import { ManualRowFields, changesOf, draftOf, isManualRow } from "./manual-row-fields";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_cash",
    iban: "MANUAL-1",
    name: "Contant",
    balance: 100,
    currency: "EUR",
    is_active: true,
    hidden_by_user: false,
    is_manual: true,
    is_own_account: true,
    manual_account_kind: "cash",
    ...over,
  }) as AccountRead;

const row = (over: Partial<TransactionRead>): TransactionRead =>
  ({
    id: "manual_abc",
    account_id: "acc_cash",
    booking_date: "2026-09-12",
    value_date: "2026-09-12",
    amount: -25,
    currency: "EUR",
    counterparty_name: "Groenteman",
    description: "Markt",
    category_id: "cat_groceries",
    is_internal_transfer: false,
    ...over,
  }) as TransactionRead;

const ACCOUNTS = [
  account({}),
  account({ id: "acc_jar", name: "Potje" }),
  account({ id: "acc_bank", name: "Betaal", is_manual: false }),
];

describe("what counts as a row typed by hand", () => {
  it("is a manual_ id on a manual account, and nothing else", () => {
    expect(isManualRow(row({}), ACCOUNTS)).toBe(true);
    expect(isManualRow(row({ id: "txn_bank_1" }), ACCOUNTS)).toBe(false);
    expect(isManualRow(row({ account_id: "acc_bank" }), ACCOUNTS)).toBe(false);
  });
});

describe("the draft and what travels", () => {
  it("sends only the fields that changed, trimmed, and clears an emptied text", () => {
    const txn = row({});
    const draft = { ...draftOf(txn), amount: "-40", counterparty_name: "  Boer ", description: "" };
    expect(changesOf(txn, draft)).toEqual({
      amount: -40,
      counterparty_name: "Boer",
      description: null,
    });
  });

  it("sends nothing when nothing changed, and null when the amount is not a number", () => {
    const txn = row({});
    expect(changesOf(txn, draftOf(txn))).toEqual({});
    expect(changesOf(txn, { ...draftOf(txn), amount: "abc" })).toBeNull();
    expect(changesOf(txn, { ...draftOf(txn), amount: "0" })).toBeNull();
  });

  it("reads a comma as the decimal separator", () => {
    const txn = row({});
    expect(changesOf(txn, { ...draftOf(txn), amount: "-12,5" })).toEqual({ amount: -12.5 });
  });

  it("opened in Dutch, sends nothing for an amount with three decimals (#1576)", () => {
    // `String(n)` drafted "-12.345", which Dutch reads with a thousands point: a Save that
    // changed nothing sent -12345.
    setActiveLocale("nl");
    try {
      const txn = row({ amount: -12.345 });
      expect(draftOf(txn).amount).toBe("-12,345");
      expect(changesOf(txn, draftOf(txn))).toEqual({});
    } finally {
      setActiveLocale("en");
    }
  });
});

describe("the fields", () => {
  it("edits into the draft and offers Delete", () => {
    const onChange = vi.fn();
    const onDelete = vi.fn();
    render(
      <ManualRowFields
        draft={draftOf(row({}))}
        onChange={onChange}
        accounts={ACCOUNTS}
        onDelete={onDelete}
        deleting={false}
      />,
    );
    fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "-30" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ amount: "-30" }));
    fireEvent.change(screen.getByLabelText("Counterparty (optional)"), {
      target: { value: "Boer" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ counterparty_name: "Boer" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete transaction" }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });
});
