/**
 * What the transaction panel's contract block writes, on a save and on the undo of a delete (#2167).
 *
 * The undo writes the deleted contract back through the same PUT, so it has to carry whose the
 * billing cycle was: a cycle the reader cleared came back as one nobody set, and the next sync
 * filled it. A save sends the start date only when the reader changed it: the copy the panel held
 * could be older than the one the sync made, and the sync no longer fills an emptied one. The
 * billing cycle likewise: a cycle the sync filled after the panel read the profile was emptied,
 * and marked the reader's, by a save of anything else.
 */
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead, TransactionRead, TransactionSubscriptionProfile } from "@/lib/types";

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

const mocks = vi.hoisted(() => ({
  profile: null as TransactionSubscriptionProfile | null,
  upsert: vi.fn(),
  remove: vi.fn(),
  showUndo: vi.fn(),
}));

vi.mock("@/lib/use-body-scroll-lock", () => ({ useBodyScrollLock: () => {} }));

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { transactions: { attachmentFileUrlById: (id: number) => `/f/${id}` } },
}));

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteRecurringOverride: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/hooks/use-api", () => ({
  usePatchTransaction: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteManualTransaction: () => ({ mutate: vi.fn(), isPending: false }),
  useCategories: () => ({ data: [] }),
  useTransactionAttachments: () => ({ data: [] }),
  useTransactionSubscriptionProfile: () => ({
    data: mocks.profile,
    isLoading: false,
    isError: false,
  }),
  useUpsertTransactionSubscriptionProfile: () => ({ mutate: mocks.upsert, isPending: false }),
  useDeleteTransactionSubscriptionProfile: () => ({ mutate: mocks.remove, isPending: false }),
  useUploadAttachment: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteAttachment: () => ({ mutate: vi.fn() }),
  useUnlinkAttachment: () => ({ mutate: vi.fn() }),
  useTransferCandidates: () => ({ data: [], isLoading: false }),
  useLinkTransferPartner: () => ({ mutate: vi.fn(), isPending: false }),
}));

/* PARTIAL: `@/test/render` wraps every render in the real `UndoToastProvider`. */
vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => mocks.showUndo,
}));

vi.mock("./transaction-split-editor", () => ({ TransactionSplitEditor: () => null }));
vi.mock("./decision-explain-drawer", () => ({ DecisionExplainDrawer: () => null }));
vi.mock("./transaction-map-popover", () => ({
  TransactionMapPopover: ({ city }: { city: string }) => <span>{city}</span>,
}));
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
  id: "txn_2167",
  account_id: "acc_main",
  booking_date: "2026-05-10",
  value_date: "2026-05-10",
  amount: -12.99,
  currency: "EUR",
  counterparty_name: "Streaming BV",
  counterparty_iban: "NL11FLIX0000002167",
  description: "Abonnement",
  raw_payload: { source: "test" },
  category_id: "cat_entertainment",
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
  is_subscription: true,
};

const PROFILE: TransactionSubscriptionProfile = {
  transaction_id: "txn_2167",
  key_kind: "iban",
  key_value: "NL11FLIX0000002167",
  is_subscription: true,
  is_recurring_override: null,
  profile_exists: true,
  start_date: "2026-03-10",
  contract_end_date: null,
  notice_period_days: 30,
  billing_cycle: null,
  billing_cycle_by_reader: true,
  status: "active",
};

function renderDrawer(profile: TransactionSubscriptionProfile) {
  mocks.profile = profile;
  return renderWithI18n(
    <TransactionDetailDrawer
      open
      transaction={TRANSACTION}
      accounts={[ACCOUNT]}
      onClose={vi.fn()}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.remove.mockImplementation((_vars: unknown, opts?: { onSuccess?: () => void }) =>
    opts?.onSuccess?.(),
  );
});

/** Delete the contract, then press the undo the toast offers; the body the undo wrote back. */
async function undoneDelete(profile: TransactionSubscriptionProfile) {
  renderDrawer(profile);
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(mocks.showUndo).toHaveBeenCalledTimes(1));
  const [{ onUndo }] = mocks.showUndo.mock.calls[0] as [{ onUndo: () => void }];
  onUndo();
  expect(mocks.upsert).toHaveBeenCalledTimes(1);
  const [{ body }] = mocks.upsert.mock.calls[0] as [{ body: Record<string, unknown> }];
  return body;
}

describe("the undo of a contract's delete (#2167, item 1)", () => {
  it("gives back a cycle the reader cleared as the reader's", async () => {
    const body = await undoneDelete(PROFILE);

    expect(body).toMatchObject({ billing_cycle: null, billing_cycle_by_reader: true });
  });

  it("gives back a cycle the sync wrote as the sync's", async () => {
    const body = await undoneDelete({
      ...PROFILE,
      billing_cycle: "unknown",
      billing_cycle_by_reader: false,
    });

    expect(body).toMatchObject({ billing_cycle: "unknown", billing_cycle_by_reader: false });
  });
});

/** Change what `edit` changes and press Save; the body the save wrote. */
function saved(profile: TransactionSubscriptionProfile, edit: () => void) {
  renderDrawer(profile);
  edit();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(mocks.upsert).toHaveBeenCalledTimes(1);
  const [{ body }] = mocks.upsert.mock.calls[0] as [{ body: Record<string, unknown> }];
  return body;
}

const noticeInput = () => document.body.querySelector<HTMLInputElement>('input[type="number"]')!;

describe("a contract save (#2167)", () => {
  it("leaves out a start date the reader did not change (item 2)", () => {
    const body = saved({ ...PROFILE, start_date: null }, () =>
      fireEvent.change(noticeInput(), { target: { value: "14" } }),
    );

    expect(body).not.toHaveProperty("start_date");
    expect(body).toMatchObject({ notice_period_days: 14 });
  });

  it("sends a start date the reader changed (item 2)", () => {
    const body = saved(PROFILE, () => {
      // The contract's first day field: its calendar, then the 20th of the month it shows.
      fireEvent.click(document.body.querySelector('button.input-base[aria-haspopup="dialog"]')!);
      const calendar = document.body.querySelector<HTMLElement>(".op-overlay")!;
      fireEvent.click(within(calendar).getByRole("button", { name: "20" }));
    });

    expect(body).toMatchObject({ start_date: "2026-03-20" });
  });

  it("leaves out a billing cycle the reader did not change (item 4)", () => {
    const body = saved({ ...PROFILE, billing_cycle_by_reader: false }, () =>
      fireEvent.change(noticeInput(), { target: { value: "14" } }),
    );

    expect(body).not.toHaveProperty("billing_cycle");
  });

  it("sends a billing cycle the reader chose (item 4)", async () => {
    const user = userEvent.setup();
    renderDrawer(PROFILE);
    const cycle = screen
      .getAllByRole("combobox")
      .find((field) => field.textContent?.includes("Auto from detection"))!;
    await user.click(cycle);
    await user.click(screen.getByRole("option", { name: "Yearly" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(mocks.upsert).toHaveBeenCalledTimes(1);
    const [{ body }] = mocks.upsert.mock.calls[0] as [{ body: Record<string, unknown> }];
    expect(body).toMatchObject({ billing_cycle: "yearly" });
  });
});
