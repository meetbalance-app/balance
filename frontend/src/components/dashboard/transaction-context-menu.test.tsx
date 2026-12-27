import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RulesSection } from "@/components/settings/rules-section";

const hide = vi.fn();
const unmerge = vi.fn();
const patchTxn = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...(actual.api.transactions as Record<string, unknown>),
        hide: (id: string) => hide(id),
        unmergeDuplicates: (ids: string[]) => unmerge(ids),
        patch: (id: string, body: unknown) => patchTxn(id, body),
      },
    },
  };
});

import { RowContextMenu } from "./transaction-context-menu";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ApiError } from "@/lib/api";
import type { TransactionRead } from "@/lib/types";

/* THE FORM OPENS HERE NOW (#773 point 3): "Make a rule" hands its prefill to `RulesSection` in
   its dialog stand instead of to a `/settings/rules?rule_*` address. The form is the settings
   screen's own and is measured there; what this file measures is what the row hands it. */
vi.mock("@/components/settings/rules-section", () => ({ RulesSection: vi.fn(() => null) }));

const copyText = vi.fn();
vi.mock("@/lib/clipboard", () => ({ copyText: (text: string) => copyText(text) }));

/**
 * THE "MAKE A RULE" ITEM HANDS OVER A REGEX, and the destination compiles it as one.
 *
 * Both defects pinned here were reachable from one menu item on the busiest screen in the app.
 * A counterparty is full of regex metacharacters: measured over a 12,828-row ledger, 162 distinct
 * names produced a rule matching nothing (338 transactions behind them), 4 could not be saved at
 * all, and one — "PayPal (Europe) S.a.r.l. e" — missed its own row while its `.` wildcards claimed
 * 97 unrelated ones. And the category it prefilled could be a bucket the rule form deliberately
 * refuses to show.
 */
const txn = (over: Partial<TransactionRead> = {}): TransactionRead =>
  ({
    id: "txn_1",
    account_id: "acc_1",
    booking_date: "2026-03-01",
    amount: -18.5,
    currency: "EUR",
    counterparty_name: "Sanne Voorbeeld",
    counterparty_iban: "NL69INGB0123456789",
    description: "Naam: Sanne Voorbeeld | Omschrijving: Zakgeld week",
    category_id: "cat_groceries",
    ...over,
  }) as TransactionRead;

beforeEach(() => {
  vi.mocked(RulesSection).mockClear();
});

function mount(transaction: TransactionRead) {
  render(
    <ConfirmProvider>
      <RowContextMenu transaction={transaction} onShowAll={vi.fn()} onFilterCategory={vi.fn()} />
    </ConfirmProvider>,
  );
  fireEvent.click(screen.getByRole("button"));
}

/** The prefill the row handed the form, read back under the names the old address used, so the
 *  cases below say the same thing they said about the link. */
function openMenu(transaction: TransactionRead) {
  mount(transaction);
  const item = screen.getAllByRole("menuitem").find((li) => /rule/i.test(li.textContent ?? ""));
  expect(item).toBeTruthy();
  fireEvent.click(item!.querySelector("button")!);
  expect(RulesSection).toHaveBeenCalledTimes(1);
  const props = vi.mocked(RulesSection).mock.calls[0]![0];
  const prefill = props?.dialog?.prefill as unknown as Record<string, string | null | undefined>;
  const byName: Record<string, string | null | undefined> = {
    rule_pattern: prefill.pattern,
    rule_field: prefill.field,
    rule_category: prefill.category,
    rule_alt_pattern: prefill.altPattern,
    rule_alt_field: prefill.altField,
  };
  return { get: (name: string) => byName[name] ?? null };
}

describe("RowContextMenu — the rule prefill", () => {
  it("escapes the regex metacharacters in the counterparty it prefills", () => {
    const params = openMenu(txn({ counterparty_name: "PayPal (Europe) S.a.r.l. e" }));
    const pattern = params.get("rule_pattern");
    expect(pattern).toBe("PayPal \\(Europe\\) S\\.a\\.r\\.l\\. e");
    // The whole point: the escaped pattern still matches the row it came from.
    expect(new RegExp(pattern!, "i").test("PayPal (Europe) S.a.r.l. e")).toBe(true);
  });

  it("prefills a pattern that compiles, for a name that did not compile before", () => {
    const params = openMenu(txn({ counterparty_name: "Nld. Drogist. Service (DA/" }));
    const pattern = params.get("rule_pattern")!;
    expect(() => new RegExp(pattern)).not.toThrow();
    expect(new RegExp(pattern, "i").test("Nld. Drogist. Service (DA/")).toBe(true);
  });

  it("leaves a plain name alone", () => {
    const params = openMenu(txn());
    expect(params.get("rule_pattern")).toBe("Sanne Voorbeeld");
    expect(params.get("rule_field")).toBe("counterparty_name");
  });

  it("falls back to the description when there is no counterparty, and escapes that too", () => {
    const params = openMenu(
      txn({ counterparty_name: null, description: "Betaling +SIMPEL (06) abbo" }),
    );
    expect(params.get("rule_field")).toBe("description");
    expect(params.get("rule_pattern")).toBe("Betaling \\+SIMPEL \\(06\\) abbo");
  });

  it("passes a category the rule form can actually show", () => {
    expect(openMenu(txn({ category_id: "cat_groceries" })).get("rule_category")).toBe(
      "cat_groceries",
    );
  });

  it.each(["cat_internal", "cat_uncategorized"])(
    "does not prefill %s — the rule form drops it from its own picker",
    (categoryId) => {
      expect(openMenu(txn({ category_id: categoryId })).get("rule_category")).toBe("");
    },
  );
});

describe("RowContextMenu — offering both fields instead of guessing one", () => {
  it("carries the description candidate alongside the counterparty", () => {
    const params = openMenu(txn());
    expect(params.get("rule_field")).toBe("counterparty_name");
    expect(params.get("rule_pattern")).toBe("Sanne Voorbeeld");
    // The tester's own case: the field he actually wanted, offered rather than guessed.
    expect(params.get("rule_alt_field")).toBe("description");
    expect(params.get("rule_alt_pattern")).toBe("Zakgeld week");
  });

  it("escapes the alternative too", () => {
    const params = openMenu(txn({ description: "Naam: X | Omschrijving: Zakgeld (week) erbij" }));
    expect(params.get("rule_alt_pattern")).toBe("Zakgeld \\(week\\) erbij");
  });

  it.each([
    // A bank wrapping mid-word at 35 characters is how "Apri" and "Nove" look like candidates.
    ["a fragment too short to be a word", "Naam: X | Omschrijving: Apri"],
    ["no Omschrijving segment at all", "ALBERT HEIJN 1234"],
    ["a label and nothing else", "Naam: X | Omschrijving: Betaling"],
  ])("offers no alternative when the description holds %s", (_case, description) => {
    expect(openMenu(txn({ description })).get("rule_alt_pattern")).toBeNull();
  });

  it("offers no alternative when the description IS the pattern already", () => {
    const params = openMenu(txn({ counterparty_name: null }));
    expect(params.get("rule_field")).toBe("description");
    expect(params.get("rule_alt_pattern")).toBeNull();
  });
});

describe("RowContextMenu — hiding a row (#1234)", () => {
  it("asks first, hides on yes, and offers the undo that puts it back", async () => {
    hide.mockResolvedValue({ hidden: 1 });
    unmerge.mockResolvedValue({ restored: 1 });
    mount(txn());
    fireEvent.click(
      within(screen.getByRole("menuitem", { name: "Hide this row" })).getByRole("button"),
    );
    // The question names what happens; nothing has been sent yet.
    const dialog = await screen.findByRole("dialog");
    expect(hide).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Hide this row" }));
    await waitFor(() => expect(hide).toHaveBeenCalledWith("txn_1"));
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(unmerge).toHaveBeenCalledWith(["txn_1"]));
  });

  it("sends nothing when the reader says no", async () => {
    mount(txn());
    fireEvent.click(
      within(screen.getByRole("menuitem", { name: "Hide this row" })).getByRole("button"),
    );
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(hide).not.toHaveBeenCalled();
  });

  it("does not offer it on a row that is already hidden", () => {
    mount(txn({ duplicate_of_id: "txn_1" }));
    expect(screen.queryByRole("menuitem", { name: "Hide this row" })).toBeNull();
  });
});

describe("RowContextMenu — one booking out of the totals (#604)", () => {
  it("leaves it out without asking, and the undo counts it again", async () => {
    patchTxn.mockResolvedValue({});
    mount(txn());
    fireEvent.click(
      within(screen.getByRole("menuitem", { name: "Exclude from totals" })).getByRole("button"),
    );
    // Nothing disappears, so nothing is asked.
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() =>
      expect(patchTxn).toHaveBeenCalledWith("txn_1", { excluded_from_reports: true }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(patchTxn).toHaveBeenLastCalledWith("txn_1", { excluded_from_reports: false }),
    );
  });

  it("offers to count it again on a booking already left out", () => {
    mount(txn({ excluded_from_reports: true }));
    expect(screen.getByRole("menuitem", { name: "Count in totals again" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Exclude from totals" })).toBeNull();
  });

  it("is not offered on a row hidden as a duplicate", () => {
    mount(txn({ duplicate_of_id: "txn_1" }));
    expect(screen.queryByRole("menuitem", { name: "Exclude from totals" })).toBeNull();
  });
});

/* A COPY THAT DID NOT HAPPEN (#1379): over plain http on the LAN there is no clipboard object, and
   the menu used to close on a click that had copied nothing. It stays open and the row says so. */
describe("RowContextMenu — a copy that did not happen", () => {
  it("keeps the menu open and says so on the row it was asked from", async () => {
    copyText.mockResolvedValue(false);
    mount(txn());
    fireEvent.click(
      within(screen.getByRole("menuitem", { name: "Copy transaction ID" })).getByRole("button"),
    );
    expect(await screen.findByRole("menuitem", { name: "Copy failed" })).toBeInTheDocument();
    expect(copyText).toHaveBeenCalledWith("txn_1");
  });
});

/* A HIDE THE SERVER REFUSES SAYS SO (#1574). Hiding a row that would take a hand-kept loan above
   zero is refused, and so is putting one back; the menu used to end on nothing at all, the row
   simply still there. */
describe("RowContextMenu — a hide or its undo the server refuses (#1574)", () => {
  const NOT_HIDDEN = "Not hidden: a loan can't go above zero.";
  const NOT_PUT_BACK = "Not put back: a loan can't go above zero.";
  const loanRefusal = () => new ApiError(422, "A loan in credit.", "loan.in_credit");

  async function hideIt() {
    fireEvent.click(
      within(screen.getByRole("menuitem", { name: "Hide this row" })).getByRole("button"),
    );
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Hide this row" }));
  }

  it("says a loan would go above zero, and offers no undo", async () => {
    hide.mockRejectedValue(loanRefusal());
    mount(txn());
    await hideIt();
    expect(await screen.findByText(NOT_HIDDEN)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("says the generic sentence for any other failure", async () => {
    hide.mockRejectedValue(new ApiError(500, "Internal Server Error"));
    mount(txn());
    await hideIt();
    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
  });

  it("says so when the undo's put-back is refused, after the row has left the table", async () => {
    hide.mockResolvedValue({ hidden: 1 });
    unmerge.mockRejectedValue(loanRefusal());
    const { rerender } = render(
      <ConfirmProvider>
        <RowContextMenu transaction={txn()} onShowAll={vi.fn()} onFilterCategory={vi.fn()} />
      </ConfirmProvider>,
    );
    fireEvent.click(screen.getByRole("button"));
    await hideIt();
    await screen.findByRole("button", { name: "Undo" });
    // The hidden row leaves the table, and its menu with it, before the reader presses Undo.
    rerender(<ConfirmProvider>{null}</ConfirmProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(unmerge).toHaveBeenCalledWith(["txn_1"]));
    expect(await screen.findByText(NOT_PUT_BACK)).toBeInTheDocument();
  });
});
