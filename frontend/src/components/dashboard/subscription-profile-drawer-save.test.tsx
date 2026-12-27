/**
 * What the subscription panel writes, on a save and on the undo of a delete (#2167).
 *
 * The undo writes the deleted row back through the same PUT, so it has to carry whose the billing
 * cycle was: a cycle the reader cleared came back as one nobody set, and the next sync filled it.
 * A save leaves out the start date, which this panel does not edit: it sent the one its copy of
 * the list held, and so emptied a start date the sync had made while the panel stood open. It
 * sends the billing cycle only when the reader changed it, for the same reason: a cycle the sync
 * filled while the panel stood open was emptied, and marked the reader's, by a save of the status.
 */
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import type { RecurringExpense } from "@/lib/types";

const mocks = vi.hoisted(() => ({
  upsertAsync: vi.fn(async () => ({})),
  upsert: vi.fn(),
  remove: vi.fn(async () => undefined),
  showUndo: vi.fn(),
}));

vi.mock("@/hooks/use-api", () => ({
  useUpsertSubscriptionProfile: () => ({
    mutateAsync: mocks.upsertAsync,
    mutate: mocks.upsert,
    isPending: false,
  }),
  useDeleteSubscriptionProfile: () => ({ mutateAsync: mocks.remove, isPending: false }),
}));

/* PARTIAL: `@/test/render` wraps every render in the real `UndoToastProvider`. */
vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => mocks.showUndo,
}));

import { SubscriptionProfileDrawer } from "./subscription-profile-drawer";

const item: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000002167",
  label: "Streaming BV",
  counterparty_iban: "NL11FLIX0000002167",
  category_id: "cat_entertainment",
  category_name: "Entertainment",
  cadence: "monthly",
  average_amount: 15,
  last_amount: 15,
  monthly_equivalent: 15,
  annual_cost: 180,
  occurrences: 4,
  first_date: "2026-03-10",
  last_date: "2026-06-10",
  next_expected_date: "2026-07-10",
  is_active: true,
  amount_trend: null,
  monthly_equivalent_year_ago: null,
  confidence: 0.9,
  website_url: null,
  tab_override: null,
  is_subscription: true,
  is_fixed_cost: false,
  subscription_start_date: "2026-03-10",
  contract_end_date: null,
  notice_period_days: 30,
  subscription_billing_cycle: null,
  subscription_billing_cycle_by_reader: true,
  subscription_status: "active",
  notice_warning_days: null,
};

beforeEach(() => {
  vi.clearAllMocks();
});

/** Delete the profile, then press the undo the toast offers; the body the undo wrote back. */
async function undoneDelete(of: RecurringExpense): Promise<Record<string, unknown>> {
  renderWithI18n(<SubscriptionProfileDrawer open item={of} onClose={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: "Remove metadata" }));
  await waitFor(() => expect(mocks.showUndo).toHaveBeenCalledTimes(1));
  const [{ onUndo }] = mocks.showUndo.mock.calls[0] as [{ onUndo: () => void }];
  onUndo();
  expect(mocks.upsert).toHaveBeenCalledTimes(1);
  const [{ body }] = mocks.upsert.mock.calls[0] as [{ body: Record<string, unknown> }];
  return body;
}

describe("the undo of a delete (#2167, item 1)", () => {
  it("gives back a cycle the reader cleared as the reader's", async () => {
    const body = await undoneDelete(item);

    expect(body).toMatchObject({ billing_cycle: null, billing_cycle_by_reader: true });
  });

  it("gives back a cycle the sync wrote as the sync's", async () => {
    const body = await undoneDelete({
      ...item,
      subscription_billing_cycle: "unknown",
      subscription_billing_cycle_by_reader: false,
    });

    expect(body).toMatchObject({ billing_cycle: "unknown", billing_cycle_by_reader: false });
  });
});

/** Press Save; the body the save wrote. */
async function saved(of: RecurringExpense): Promise<Record<string, unknown>> {
  renderWithI18n(<SubscriptionProfileDrawer open item={of} onClose={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
  await waitFor(() => expect(mocks.upsertAsync).toHaveBeenCalledTimes(1));
  const [{ body }] = mocks.upsertAsync.mock.calls[0] as unknown as [
    { body: Record<string, unknown> },
  ];
  return body;
}

/** The panel's billing-cycle field: the second select, after the status. */
const cycleField = () => screen.getAllByRole("combobox")[1]!;

describe("a save (#2167)", () => {
  it("leaves out the start date, which the panel does not edit (item 2)", async () => {
    const body = await saved({ ...item, subscription_start_date: null });

    expect(body).not.toHaveProperty("start_date");
    expect(body).toMatchObject({ notice_period_days: 30, status: "active" });
  });

  it("leaves out a billing cycle the reader did not change (item 4)", async () => {
    const body = await saved({ ...item, subscription_billing_cycle_by_reader: false });

    expect(body).not.toHaveProperty("billing_cycle");
  });

  it("sends a billing cycle the reader chose (item 4)", async () => {
    const user = userEvent.setup();
    renderWithI18n(<SubscriptionProfileDrawer open item={item} onClose={() => undefined} />);
    await user.click(cycleField());
    await user.click(screen.getByRole("option", { name: "Yearly" }));
    await user.click(screen.getByRole("button", { name: "Save profile" }));

    await waitFor(() => expect(mocks.upsertAsync).toHaveBeenCalledTimes(1));
    const [{ body }] = mocks.upsertAsync.mock.calls[0] as unknown as [
      { body: Record<string, unknown> },
    ];
    expect(body).toMatchObject({ billing_cycle: "yearly" });
  });
});
