/**
 * THE TRANSACTION TABLE'S ROWS: what a row says and how it looks, the empty and the failed list,
 * and the page it draws. The search box, the query, the filters and the URL have files of their
 * own (`transaction-table-{search,query,filters,url}.test.tsx`, #1842), and the five share
 * `src/test/transaction-table-harness.tsx`.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  configureHookMocks,
  lastFilter,
  resetTable,
  SAMPLE_CATEGORIES,
  SAMPLE_TRANSACTION,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import en from "@/lib/i18n/messages/en.json";

import { TransactionTable } from "./transaction-table";

describe("TransactionTable — the rows", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it("shows query error state with retry action", async () => {
    const user = userEvent.setup({ delay: null });
    const retryMock = vi.fn();

    vi.mocked(useApi.useTransactions).mockImplementation(
      () =>
        ({
          data: undefined,
          isLoading: false,
          isError: true,
          error: new Error("API unreachable"),
          refetch: retryMock,
        }) as never,
    );

    render(<TransactionTable />);

    expect(screen.getByText(/Could not load transactions\./)).toBeInTheDocument();
    // AND NOT THE DIAGNOSTIC. "API unreachable" is the client's own technical string, appended
    // to the translated sentence and shown in all 22 locales — the #646 defect, and this test
    // used to assert it. The reason a reader can act on is the sentence; the rest goes to the
    // console for whoever has to fix it.
    expect(screen.queryByText(/API unreachable/)).toBeNull();

    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(retryMock).toHaveBeenCalledTimes(1);
  });

  it("says only the title without a ledger, and its advice for an empty period (#1538)", () => {
    /* The empty instance: no account, no transaction, no filter on. "Adjust the period or filters,
       or sync again" sent the reader to controls with nothing behind them. */
    configureHookMocks(undefined, []);
    vi.mocked(useApi.useTransactionsDateRange).mockReturnValue({
      data: { earliest: null, latest: null },
    } as never);
    const { unmount } = render(<TransactionTable />);
    expect(screen.getByText("No transactions found")).toBeInTheDocument();
    expect(screen.queryByText(/sync again to fetch new transactions/)).toBeNull();
    unmount();

    // A ledger with nothing in the period: there the advice is still the answer.
    configureHookMocks(undefined, []);
    render(<TransactionTable />);
    expect(screen.getByText(/sync again to fetch new transactions/)).toBeInTheDocument();
  });

  it("draws the page it asked for, not every row of the answer (#1787)", () => {
    // An answer holding far more rows than the page asked for: 10,000 of them took 15 to 36
    // seconds to reach the screen, since every one was drawn.
    configureHookMocks(
      undefined,
      Array.from({ length: 50 }, (_, i) => ({
        ...SAMPLE_TRANSACTION,
        id: `txn_bulk_${i}`,
        counterparty_name: `Payee ${i}`,
      })),
    );

    render(<TransactionTable />);

    expect(lastFilter?.page_size).toBe(10);
    expect(screen.getAllByText(/^Payee \d+$/)).toHaveLength(10);
    expect(screen.getByText("Payee 9")).toBeInTheDocument();
    expect(screen.queryByText("Payee 10")).not.toBeInTheDocument();
  });

  it("reads a categories answer that is not a list as none, and says so (#1792)", () => {
    // An object where the list belongs: the table and each row's category cell called `.map`
    // and `.find` on it, and the page fell to the error screen.
    const retryCategories = vi.fn();
    vi.mocked(useApi.useCategories).mockReturnValue({
      data: { items: SAMPLE_CATEGORIES },
      isError: false,
      refetch: retryCategories,
    } as never);

    render(<TransactionTable />);

    expect(screen.getByText("Coffee Shop")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    fireEvent.click(screen.getByRole("button", { name: en.common.retry }));
    expect(retryCategories).toHaveBeenCalledTimes(1);
  });

  it("renders internal transfers as plain category labels", () => {
    configureHookMocks(undefined, [
      {
        ...SAMPLE_TRANSACTION,
        id: "txn_internal_style",
        category_id: "cat_internal",
        is_internal_transfer: true,
      },
    ]);

    render(<TransactionTable />);

    // Found by SHAPE, not by ink: the assertion below is that this is plain text rather than a
    // pill, and pinning the exact text colour made the test fail when the category cell took the
    // delivered secondary ink — a change that has nothing to do with what is being checked.
    const badge = screen
      .getAllByText("Internal transfer")
      .map((el) => el.closest("span.inline-flex"))
      .find((el): el is HTMLElement => !!el);
    expect(badge).not.toBeNull();
    if (!badge) {
      throw new Error("Internal transfer label not found");
    }
    // The category cell is plain text — no pill (tinted bg / border / radius).
    expect(badge.className).toMatch(/text-text-(primary|secondary)/);
    expect(badge).not.toHaveClass("bg-bg-tint");
    expect(badge).not.toHaveClass("rounded-pill");

    // The design no longer paints a green "kruispost" bar/tint on transfer rows.
    const row = screen.getByText("Coffee Shop").closest("tr");
    expect(row).not.toHaveClass("kruispost-row");
  });

  it("sets the row's description, initials and count badges at 500 — her K4", () => {
    /* Her card-and-weight decision of 12 September moved four groups from 600 to 500 and kept
       every size: "regelbeschrijvingen in de lijst", "de initialen in de transactielijst (CA, EF,
       AH)", "de telbadge naast een sectiekop". The description was the one row name still at
       600, and beside a 400 amount that contrast read as the amount being smaller — the owner's
       fourth finding of 13 September. */
    configureHookMocks(undefined, [SAMPLE_TRANSACTION]);
    render(<TransactionTable />);

    const name = screen.getByText("Coffee Shop");
    expect(name.className, "the description").toContain("font-medium");
    expect(name.className).not.toContain("font-semibold");

    // "CS" — the bubble MerchantLogo draws from the counterparty's two words.
    const initials = screen.getByText("CS");
    expect(initials.closest("tr"), "the initials sit in the same row").toBe(name.closest("tr"));
    expect(initials.className, "the initials").toContain("font-medium");
    expect(initials.className).not.toContain("font-semibold");
  });

  it("puts the reader's own name in row ink and the bank's text in the micro beside it (#1234)", () => {
    /* Her answer of 21 September: "jouw naam in rij-inkt, de banktekst als micro ernaast, op één
       regel". The first build had them the other way round. */
    configureHookMocks(undefined, [
      { ...SAMPLE_TRANSACTION, counterparty_label: "Bakery on the corner" },
    ]);
    render(<TransactionTable />);

    const name = screen.getByTestId("row-name");
    expect(name).toHaveTextContent("Bakery on the corner");
    expect(name.className, "the label takes the row ink").toContain("text-text-primary");
    expect(name.className).not.toContain("label-micro");

    const bankText = screen.getByTestId("counterparty-bank-text");
    expect(bankText).toHaveTextContent("Coffee Shop");
    expect(bankText.className, "the bank's text is the micro").toContain("label-micro");
    expect(bankText.parentElement, "on one line").toBe(name.parentElement);
  });

  it("marks a row left out of the totals on its own, and not one whose category is out (her answer of 24 September)", () => {
    configureHookMocks(undefined, [{ ...SAMPLE_TRANSACTION, excluded_from_reports: true }]);
    const { unmount } = render(<TransactionTable />);
    expect(screen.getByTestId("left-out-badge")).toHaveTextContent("Not in totals");
    // The amount keeps its ink and gets no strike-through: the booking is neither wrong nor void.
    expect(document.querySelector(".line-through")).toBeNull();
    unmount();

    vi.mocked(useApi.useCategories).mockReturnValue({
      data: SAMPLE_CATEGORIES.map((c) =>
        c.id === SAMPLE_TRANSACTION.category_id ? { ...c, is_excluded_from_cashflow: true } : c,
      ),
    } as never);
    render(<TransactionTable />);
    expect(screen.queryByTestId("left-out-badge")).toBeNull();
  });

  it("draws the bank's text as the name when no label is set", () => {
    configureHookMocks(undefined, [SAMPLE_TRANSACTION]);
    render(<TransactionTable />);

    expect(screen.getByTestId("row-name")).toHaveTextContent("Coffee Shop");
    expect(screen.queryByTestId("counterparty-bank-text")).toBeNull();
  });

  it("renders internal transfer rows without a special green bar", () => {
    configureHookMocks(undefined, [
      {
        ...SAMPLE_TRANSACTION,
        id: "txn_internal_legacy",
        category_id: "cat_internal",
        is_internal_transfer: false,
      },
    ]);

    render(<TransactionTable />);

    expect(screen.getAllByText("Internal transfer").length).toBeGreaterThan(0);
    const row = screen.getByText("Coffee Shop").closest("tr");
    expect(row).not.toHaveClass("kruispost-row");
  });
});
