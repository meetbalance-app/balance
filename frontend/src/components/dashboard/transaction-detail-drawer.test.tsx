import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import type { ReactNode } from "react";

import { waitAtBoxPaceInEachTest } from "@/test/box-pace";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead, TransactionRead } from "@/lib/types";

import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ApiError } from "@/lib/api";
import { installationToday } from "@/lib/dates";
import { formatEur, toIsoDate } from "@/lib/utils";
import { TransactionDetailDrawer } from "./transaction-detail-drawer";

// Render motion elements as plain tags so the drawer mounts synchronously.
vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_target, key) => {
        const tag = typeof key === "string" ? key : "div";
        return ({ children, ...props }: { children?: ReactNode; [key: string]: unknown }) =>
          React.createElement(tag, props, children);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

// Hoisted so `vi.mock` can reach it: each test sets what the attachment list holds.
const mocks = vi.hoisted(() => ({
  attachments: [] as Record<string, unknown>[],
  patch: vi.fn(),
  deleteManual: vi.fn(),
}));

vi.mock("@/lib/use-body-scroll-lock", () => ({ useBodyScrollLock: () => {} }));

vi.mock("@/lib/api", async (importOriginal) => ({
  // The real module for everything but the calls: a refusal is read through `ApiError`'s code.
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { transactions: { attachmentFileUrlById: (id: number) => `/f/${id}` } },
}));

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  // The category picker offers "new category" without leaving the surface, so it holds the
  // create mutation, and it orders its list by how often a category is used. These tests are
  // about text selection and reach neither — but the picker is mounted, so both must exist.
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteRecurringOverride: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/hooks/use-api", () => ({
  usePatchTransaction: () => ({ mutate: mocks.patch, isPending: false }),
  useDeleteManualTransaction: () => ({ mutate: mocks.deleteManual, isPending: false }),
  useCategories: () => ({ data: [] }),
  useTransactionAttachments: () => ({ data: mocks.attachments }),
  useTransactionSubscriptionProfile: () => ({ data: null, isLoading: false, isError: false }),
  useUpsertTransactionSubscriptionProfile: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteTransactionSubscriptionProfile: () => ({ mutate: vi.fn(), isPending: false }),
  useUploadAttachment: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteAttachment: () => ({ mutate: vi.fn() }),
  useUnlinkAttachment: () => ({ mutate: vi.fn() }),
  useTransferCandidates: () => ({ data: [], isLoading: false }),
  useLinkTransferPartner: () => ({ mutate: vi.fn(), isPending: false }),
}));

// Stub child drawers/cells so the test isolates the detail view's own markup.
vi.mock("./transaction-split-editor", () => ({ TransactionSplitEditor: () => null }));
const explainProps = vi.hoisted(() => ({ last: null as { waiting?: boolean } | null }));
vi.mock("./decision-explain-drawer", () => ({
  DecisionExplainDrawer: (props: { waiting?: boolean }) => {
    explainProps.last = props;
    return null;
  },
}));
vi.mock("./transaction-map-popover", () => ({
  TransactionMapPopover: ({ city }: { city: string }) => <span>{city}</span>,
}));
/* PARTIAL, since 12 September 2026. The badge is stubbed because it needs a translator this
   suite does not mount; `importSourceMeta` is a pure switch over four string literals and the
   drawer now draws provenance with it, so replacing the whole module took away a function that
   has nothing to stand in for. */
vi.mock("./transaction-cells", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./transaction-cells")>()),
  CatSourceBadge: () => <span />,
}));

const ACCOUNT: AccountRead = {
  id: "acc_main",
  iban: "NL91ABNA0417164300",
  name: "Betaalrekening",
  balance: 1000,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: null,
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: null,
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const TRANSACTION: TransactionRead = {
  id: "txn_1",
  account_id: "acc_main",
  booking_date: "2026-05-10",
  value_date: "2026-05-10",
  amount: -42.5,
  currency: "EUR",
  counterparty_name: "Coffee Shop",
  counterparty_iban: "NL12TEST0000000012",
  description: "Koffie",
  raw_payload: { source: "test" },
  category_id: "cat_groceries",
  is_manual_override: false,
  is_internal_transfer: false,
  matched_transfer_id: null,
  notes: null,
  tags: null,
  splits: null,
  categorization_source: null,
  default_category_id: null,
  categorization_confidence: null,
  created_at: "2026-05-10T10:00:00Z",
  updated_at: "2026-05-10T10:00:00Z",
  import_source: "psd2",
};

function renderDrawer(over: Partial<TransactionRead> = {}) {
  return renderWithI18n(
    <TransactionDetailDrawer
      open
      transaction={{ ...TRANSACTION, ...over }}
      accounts={[ACCOUNT]}
      onClose={vi.fn()}
    />,
  );
}

describe("TransactionDetailDrawer selection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("keeps the amount/title header selectable via select-text", () => {
    // The panel renders through a PORTAL now (it is fixed to the viewport edge), so it is not
    // under the render container — querying that would report "no header" for a header that is
    // plainly on the page.
    renderDrawer();
    const header = document.body.querySelector("header");
    expect(header).not.toBeNull();
    // The amount lives in the <header>, which the global chrome rule marks
    // user-select:none; the drawer must opt it back in so the amount is copyable.
    expect(header).toHaveClass("select-text");
    expect(header).toHaveTextContent("Coffee Shop");
  });

  it("never suppresses selection on the drawer content", () => {
    renderDrawer();
    const drawer = document.body.querySelector("aside");
    expect(drawer).not.toBeNull();
    // The transaction fields (IBAN, description, counterparty, …) must stay
    // selectable — no select-none anywhere in the content subtree.
    expect(drawer!.querySelectorAll(".select-none")).toHaveLength(0);
    expect(drawer).toHaveTextContent("NL12TEST0000000012");
  });
});

describe("global user-select rule", () => {
  it("does not blanket .card (cards hold selectable data)", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/globals.css"), "utf8");
    // Isolate the selector list of the chrome non-select rule (comment close → declaration).
    const start = css.indexOf("*/", css.indexOf("Prevent accidental text-selection"));
    const declaration = css.indexOf("user-select: none", start);
    expect(start).toBeGreaterThan(-1);
    expect(declaration).toBeGreaterThan(start);
    const selectors = css.slice(start, declaration);
    expect(selectors).not.toContain(".card");
  });
});

/**
 * A ROW OUTLIVES ITS FILE, and the screen used to offer the download anyway.
 *
 * Measured on a production install: three of four attachment rows named a file that no longer
 * exists. They predate the move under `data/`, and the one-shot relocation deliberately leaves such
 * a row alone — rewriting it would move the breakage somewhere a reader is less likely to look.
 * Nothing said so. The reader saw a receipt, clicked it, and got a bare 404 that reads exactly like
 * a bug, with a broken thumbnail beside it.
 *
 * Nothing is deleted for them. The row stays, says what it is, and the delete button that was
 * always there is the only thing that removes it — their choice, not a repair behind their back.
 */
describe("an attachment whose file is gone", () => {
  const base = {
    user_id: null,
    transaction_id: "txn_1",
    content_type: "image/png",
    file_size: 2048,
    ocr_status: "matched",
    extracted_amount: null,
    extracted_date: null,
    created_at: "2026-05-10T00:00:00Z",
  };

  beforeEach(() => {
    mocks.attachments = [
      {
        ...base,
        id: 1,
        filename: "vanished.png",
        storage_path: "storage/a/1.png",
        file_missing: true,
      },
      {
        ...base,
        id: 2,
        filename: "here.png",
        storage_path: "data/attachments/1/here.png",
        file_missing: false,
      },
    ];
  });

  it("says the file is missing and offers no link to it", () => {
    renderDrawer();

    const gone = screen.getByText("vanished.png");
    expect(gone.tagName).not.toBe("A");
    expect(gone.closest("div")).toHaveTextContent(/file missing|bestand weg/i);
  });

  it("leaves a receipt that is still there exactly as it was", () => {
    renderDrawer();

    const present = screen.getByText("here.png");
    expect(present.tagName).toBe("A");
    expect(present).toHaveAttribute("href", "/f/2");
  });

  it("still offers the delete button, because removing it stays the reader's choice", () => {
    renderDrawer();

    // Two attachments, two delete buttons — the dead row is not hidden away, it is labelled.
    expect(screen.getAllByLabelText(/delete|verwijder/i).length).toBeGreaterThanOrEqual(2);
  });
});

describe("the reader's own name for the counterparty (#1234)", () => {
  it("offers the field above the notes and saves it with the panel's one save", () => {
    mocks.patch.mockClear();
    renderDrawer();
    const field = screen.getByLabelText("Your name for this counterparty");
    expect(field).toHaveAttribute("placeholder", "Coffee Shop");
    fireEvent.change(field, { target: { value: "  Bakery on the corner " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(mocks.patch).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "txn_1",
        body: expect.objectContaining({ counterparty_label: "Bakery on the corner" }),
      }),
    );
  });
});

describe("the balance after a booking (#2004)", () => {
  it("is written in the account's currency, not the base's", () => {
    // The bank sends the account's balance after the booking; on a dollar account it read €1,234.56.
    renderWithI18n(
      <TransactionDetailDrawer
        open
        transaction={{
          ...TRANSACTION,
          account_id: "acc_usd",
          currency: "USD",
          raw_payload: { balance_after_transaction: { amount: "1234.56", currency: "USD" } },
        }}
        accounts={[{ ...ACCOUNT, id: "acc_usd", currency: "USD" }]}
        onClose={vi.fn()}
      />,
    );
    const value = screen.getByText("Balance after").nextElementSibling;
    expect(value?.textContent).toBe(formatEur(1234.56, "exact", "USD"));
  });
});

/**
 * ONE BOOKING OUT OF THE TOTALS, FROM THE PANEL (#1377).
 *
 * The row menu's action opens on hover, and the phone opens this panel and no menu — so a phone
 * could neither leave a booking out nor count it again, and the panel showed no badge for one that
 * was. The same PATCH and the same undo as the menu; the button follows what was just done even
 * though the row the panel holds is a copy no refetch replaces.
 */
describe("one booking out of the totals, from the panel (#1377)", () => {
  beforeEach(() => {
    mocks.attachments = [];
    // What `useMutation`'s `mutate` does on success: hand the outcome to the per-call callbacks.
    mocks.patch
      .mockReset()
      .mockImplementation((_vars: unknown, opts?: { onSuccess?: () => void }) =>
        opts?.onSuccess?.(),
      );
  });

  afterEach(() => {
    mocks.patch.mockReset();
  });

  it("leaves it out without asking, shows the badge, and the undo counts it again", async () => {
    renderDrawer();
    expect(screen.queryByTestId("left-out-badge")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Exclude from totals" }));
    expect(screen.queryByRole("dialog", { name: /exclude/i })).toBeNull();
    expect(mocks.patch).toHaveBeenCalledWith(
      { id: "txn_1", body: { excluded_from_reports: true } },
      expect.anything(),
    );
    expect(screen.getByTestId("left-out-badge")).toHaveTextContent("Not in totals");
    expect(screen.getByRole("button", { name: "Count in totals again" })).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenLastCalledWith({
        id: "txn_1",
        body: { excluded_from_reports: false },
      }),
    );
    expect(screen.queryByTestId("left-out-badge")).toBeNull();
  });

  it("carries the badge on a booking already left out, and offers to count it again", () => {
    renderDrawer({ excluded_from_reports: true });
    expect(screen.getByTestId("left-out-badge")).toHaveTextContent("Not in totals");
    fireEvent.click(screen.getByRole("button", { name: "Count in totals again" }));
    expect(mocks.patch).toHaveBeenCalledWith(
      { id: "txn_1", body: { excluded_from_reports: false } },
      expect.anything(),
    );
  });

  it("is not offered on a row hidden as a duplicate", () => {
    renderDrawer({ duplicate_of_id: "txn_0" });
    expect(screen.queryByRole("button", { name: "Exclude from totals" })).toBeNull();
  });
});

/**
 * WAITING IS #1358'S ONE DEFINITION (#1313): no category, not an internal transfer, not filed by the
 * reader. A payment no stage placed keeps source `fallback` and `cat_uncategorized`, so a test on
 * the source alone would call it answered.
 */
describe("TransactionDetailDrawer tells the explain drawer whether the row waits", () => {
  const waitingFor = (patch: Partial<TransactionRead>) => {
    renderWithI18n(
      <TransactionDetailDrawer
        open
        transaction={{ ...TRANSACTION, ...patch }}
        accounts={[ACCOUNT]}
        onClose={vi.fn()}
      />,
    );
    return explainProps.last?.waiting;
  };

  it("waits with no category, even when a stage left its source on the row", () => {
    expect(
      waitingFor({ category_id: "cat_uncategorized", categorization_source: "fallback" }),
    ).toBe(true);
  });

  it("does not wait once it is filed, filed by the reader, or an internal transfer", () => {
    expect(waitingFor({ category_id: "cat_groceries" })).toBe(false);
    expect(waitingFor({ category_id: null, is_manual_override: true })).toBe(false);
    expect(waitingFor({ category_id: null, is_internal_transfer: true })).toBe(false);
  });
});

/**
 * A DELETE THE SERVER REFUSES SAYS SO (#1574). Deleting a debit typed on a hand-kept loan gives
 * the loan its amount back, and the server refuses one that would take the loan above zero. The
 * panel used to stay open on the row with nothing said; the bar now says why.
 */
describe("a delete the server refuses (#1574)", () => {
  waitAtBoxPaceInEachTest(); // its refusal went past the usual second under the full gate's load (#2703)
  type Callbacks = { onSuccess?: () => void; onError?: (error: unknown) => void };
  const NOT_DELETED = "Not deleted: a loan can't go above zero.";
  const LOAN: AccountRead = {
    ...ACCOUNT,
    id: "acc_loan",
    name: "Car loan",
    balance: -30,
    is_manual: true,
    manual_account_kind: "debt",
  };
  const TYPED: TransactionRead = {
    ...TRANSACTION,
    id: "manual_1574",
    account_id: "acc_loan",
    amount: -50,
  };

  beforeEach(() => {
    mocks.attachments = [];
    mocks.deleteManual.mockReset();
  });

  async function deleteIt(onClose: () => void) {
    renderWithI18n(
      <ConfirmProvider>
        <TransactionDetailDrawer open transaction={TYPED} accounts={[LOAN]} onClose={onClose} />
      </ConfirmProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete transaction" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete transaction" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  }

  it("says a loan would go above zero, and keeps the panel open", async () => {
    mocks.deleteManual.mockImplementation((_id: string, opts?: Callbacks) =>
      opts?.onError?.(new ApiError(422, "A loan in credit.", "loan.in_credit")),
    );
    const onClose = vi.fn();
    await deleteIt(onClose);
    expect(await screen.findByText(NOT_DELETED)).toBeInTheDocument();
    expect(mocks.deleteManual).toHaveBeenCalledWith("manual_1574", expect.anything());
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says the generic sentence for any other failure", async () => {
    mocks.deleteManual.mockImplementation((_id: string, opts?: Callbacks) =>
      opts?.onError?.(new ApiError(500, "Internal Server Error")),
    );
    await deleteIt(vi.fn());
    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
  });
});

/**
 * NOT RECURRING, FROM THE PANEL (#2059, the owner's decision B of 5 October 2026).
 *
 * The help told the reader to take a stopped charge or a one-off out of the recurring list, and no
 * screen could. The panel now offers it on a payment Balance counts as recurring: it asks first,
 * sets `is_recurring_override` to false on that payment, offers Undo, and the same panel offers the
 * way back. The phone hands this panel a copy of the row that no refetch replaces, and these tests
 * never replace it either, so the panel follows the mark on its own.
 */
describe("not recurring, from the panel (#2059)", () => {
  type Callbacks = { onSuccess?: () => void; onError?: (error: unknown) => void };
  // The detector reads the last 400 days up to today, so the dates count back from today.
  const daysAgo = (days: number) => {
    const day = installationToday();
    day.setDate(day.getDate() - days);
    return toIsoDate(day);
  };
  const RECURRING: Partial<TransactionRead> = {
    is_subscription: true,
    is_fixed_cost: false,
    booking_date: daysAgo(30),
  };

  function renderWithConfirm(over: Partial<TransactionRead> = {}) {
    return renderWithI18n(
      <ConfirmProvider>
        <TransactionDetailDrawer
          open
          transaction={{ ...TRANSACTION, ...over }}
          accounts={[ACCOUNT]}
          onClose={vi.fn()}
        />
      </ConfirmProvider>,
    );
  }

  const chip = (name: string) => screen.getByRole("button", { name });

  beforeEach(() => {
    mocks.attachments = [];
    mocks.patch
      .mockReset()
      .mockImplementation((_vars: unknown, opts?: Callbacks) => opts?.onSuccess?.());
  });

  afterEach(() => {
    mocks.patch.mockReset();
  });

  it("asks first, sends the mark for this payment, and shows the state with the chips off", async () => {
    renderWithConfirm(RECURRING);
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Not recurring" }));
    const dialog = await screen.findByRole("dialog", { name: "Not a recurring charge?" });
    expect(dialog).toHaveTextContent("Coffee Shop");
    expect(mocks.patch).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Not recurring" }));

    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith(
        { id: "txn_1", body: { is_recurring_override: false } },
        expect.anything(),
      ),
    );
    expect(screen.getByTestId("not-recurring-badge")).toHaveTextContent("Not recurring");
    expect(screen.getByRole("button", { name: "Recurring again" })).toBeInTheDocument();
    // The prop still says subscription: the panel shows the mark, not the copy it was handed.
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "false");
    expect(chip("Subscriptions")).toBeDisabled();
    expect(chip("Fixed costs")).toHaveAttribute("aria-pressed", "false");
    expect(chip("Fixed costs")).toBeDisabled();
    expect(screen.getByText("Not detected as subscription")).toBeInTheDocument();
  });

  it("puts back exactly what the payment held when the reader presses Undo", async () => {
    renderWithConfirm({ ...RECURRING, is_recurring_override: true });
    fireEvent.click(screen.getByRole("button", { name: "Not recurring" }));
    const dialog = await screen.findByRole("dialog", { name: "Not a recurring charge?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Not recurring" }));

    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenLastCalledWith({
        id: "txn_1",
        body: { is_recurring_override: true },
      }),
    );
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Not recurring" })).toBeInTheDocument();
  });

  it("sends nothing when the reader cancels", async () => {
    renderWithConfirm(RECURRING);
    fireEvent.click(screen.getByRole("button", { name: "Not recurring" }));
    const dialog = await screen.findByRole("dialog", { name: "Not a recurring charge?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Not a recurring charge?" })).toBeNull(),
    );
    expect(mocks.patch).not.toHaveBeenCalled();
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();
  });

  it("offers the way back on a payment already marked, without asking, with its own undo", async () => {
    // A counterparty the reader also pinned to a tab keeps its stored flag: the mark still wins.
    renderWithConfirm({ ...RECURRING, is_recurring_override: false });
    expect(screen.getByTestId("not-recurring-badge")).toHaveTextContent("Not recurring");
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(screen.getByRole("button", { name: "Recurring again" }));
    expect(screen.queryByRole("dialog", { name: "Not a recurring charge?" })).toBeNull();
    expect(mocks.patch).toHaveBeenCalledWith(
      { id: "txn_1", body: { is_recurring_override: null } },
      expect.anything(),
    );
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenLastCalledWith({
        id: "txn_1",
        body: { is_recurring_override: false },
      }),
    );
    expect(screen.getByTestId("not-recurring-badge")).toBeInTheDocument();
  });

  it("goes back to what it showed when the server refuses", async () => {
    mocks.patch.mockImplementation((_vars: unknown, opts?: Callbacks) =>
      opts?.onError?.(new ApiError(500, "Internal Server Error")),
    );
    renderWithConfirm(RECURRING);
    fireEvent.click(screen.getByRole("button", { name: "Not recurring" }));
    const dialog = await screen.findByRole("dialog", { name: "Not a recurring charge?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Not recurring" }));
    await waitFor(() => expect(mocks.patch).toHaveBeenCalled());
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();
    expect(screen.getByRole("button", { name: "Not recurring" })).toBeInTheDocument();
  });

  it("is not offered where it would change nothing", () => {
    const cases: Partial<TransactionRead>[] = [
      // Not counted as recurring: there is nothing to take out.
      { is_subscription: false, is_fixed_cost: false },
      // Money in, a row out of the totals, a hidden duplicate: the detector never reads them.
      { ...RECURRING, amount: 42.5 },
      { ...RECURRING, excluded_from_reports: true },
      { ...RECURRING, duplicate_of_id: "txn_0" },
      // Past the detector's window, or dated ahead: the flag stays lit from newer payments, but a
      // mark here would take nothing off the list.
      { ...RECURRING, booking_date: daysAgo(401) },
      { ...RECURRING, booking_date: daysAgo(-1) },
    ];
    for (const over of cases) {
      const { unmount } = renderWithConfirm(over);
      expect(screen.queryByRole("button", { name: "Not recurring" })).toBeNull();
      unmount();
    }
    // The window's first day and today still count.
    for (const days of [400, 0]) {
      const { unmount } = renderWithConfirm({ ...RECURRING, booking_date: daysAgo(days) });
      expect(screen.getByRole("button", { name: "Not recurring" })).toBeInTheDocument();
      unmount();
    }
    // A fixed cost is recurring too.
    renderWithConfirm({ is_subscription: false, is_fixed_cost: true, booking_date: daysAgo(30) });
    expect(screen.getByRole("button", { name: "Not recurring" })).toBeInTheDocument();
  });

  it("shows no mark the detector no longer reads, on a payment past its window", () => {
    // The charge is back on the list (the owner's second downside), so the panel says so too.
    renderWithConfirm({ ...RECURRING, booking_date: daysAgo(401), is_recurring_override: false });
    expect(screen.queryByTestId("not-recurring-badge")).toBeNull();
    expect(screen.queryByRole("button", { name: "Recurring again" })).toBeNull();
    expect(chip("Subscriptions")).toHaveAttribute("aria-pressed", "true");
    expect(chip("Subscriptions")).toBeEnabled();
  });
});
