/**
 * The other leg, named by the reader (#1075): the strip names the partner's account when there is
 * one, the action opens the candidates — same amount the other way, nearest first — and one press
 * pairs the row with the pick.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const candidates = vi.fn();
const link = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...(actual.api.transactions as Record<string, unknown>),
        transferCandidates: (id: string) => candidates(id),
        linkTransferPartner: (id: string, partnerId: string) => link(id, partnerId),
      },
    },
  };
});

import type { AccountRead, TransactionRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";
import { TransferPartner } from "./transfer-partner";

const ACCOUNTS = [
  { id: "acc_current", name: "Current" },
  { id: "acc_savings", name: "Savings" },
] as AccountRead[];

const ROW = {
  id: "txn_out",
  account_id: "acc_current",
  booking_date: "2026-07-10",
  amount: -250,
  currency: "EUR",
  is_internal_transfer: false,
  category_id: "cat_uncategorized",
  matched_transfer_id: null,
} as unknown as TransactionRead;

beforeEach(() => {
  vi.clearAllMocks();
  candidates.mockResolvedValue([
    {
      id: "txn_in_near",
      account_id: "acc_savings",
      booking_date: "2026-07-11",
      amount: 250,
      currency: "EUR",
      counterparty_name: "Own current",
      description: null,
      days_apart: 1,
    },
    {
      id: "txn_in_late",
      account_id: "acc_savings",
      booking_date: "2026-07-15",
      amount: 250,
      currency: "EUR",
      counterparty_name: null,
      description: "From current",
      days_apart: 5,
    },
  ]);
  link.mockResolvedValue({
    ...ROW,
    is_internal_transfer: true,
    matched_transfer_id: "txn_in_near",
  });
});

describe("the transfer partner strip", () => {
  it("names the partner's account on a paired row", () => {
    render(
      <TransferPartner
        transaction={
          {
            ...ROW,
            is_internal_transfer: true,
            matched_transfer_id: "txn_in_near",
            matched_transfer_account_id: "acc_savings",
          } as TransactionRead
        }
        accounts={ACCOUNTS}
      />,
    );
    expect(screen.getByTestId("transfer-partner-account")).toHaveTextContent("Savings");
    expect(screen.getByTestId("transfer-pick-open")).toHaveTextContent("Change the other leg");
  });

  it("asks for the candidates only when opened, lists them nearest first, and pairs on a press", async () => {
    render(<TransferPartner transaction={ROW} accounts={ACCOUNTS} />);
    expect(screen.queryByTestId("transfer-partner-account")).toBeNull();
    expect(candidates).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("transfer-pick-open"));
    await waitFor(() => expect(screen.getAllByTestId("transfer-candidate")).toHaveLength(2));
    expect(candidates).toHaveBeenCalledWith("txn_out");
    const rows = screen.getAllByTestId("transfer-candidate");
    expect(rows[0]).toHaveTextContent("Savings");
    expect(rows[0]).toHaveTextContent("Own current");
    expect(rows[1]).toHaveTextContent("From current");

    fireEvent.click(rows[0]!);
    await waitFor(() => expect(link).toHaveBeenCalledWith("txn_out", "txn_in_near"));
    await waitFor(() => expect(screen.queryByTestId("transfer-candidates")).toBeNull());
  });

  it("says so when no row qualifies", async () => {
    candidates.mockResolvedValue([]);
    render(<TransferPartner transaction={ROW} accounts={ACCOUNTS} />);
    fireEvent.click(screen.getByTestId("transfer-pick-open"));
    await waitFor(() =>
      expect(screen.getByTestId("transfer-candidates")).toHaveTextContent(
        "No row on another account carries this amount the other way within two weeks.",
      ),
    );
    expect(screen.queryByTestId("transfer-candidate")).toBeNull();
  });

  it("writes a candidate in its own currency (#2004)", async () => {
    // The other leg of a dollar transfer read "−€13" for −$12.50: the base's sign on the row's figure.
    candidates.mockResolvedValue([
      {
        id: "txn_usd",
        account_id: "acc_savings",
        booking_date: "2026-07-11",
        amount: 12.5,
        currency: "USD",
        counterparty_name: "Dollar leg",
        description: null,
        days_apart: 1,
      },
    ]);
    render(<TransferPartner transaction={ROW} accounts={ACCOUNTS} />);
    fireEvent.click(screen.getByTestId("transfer-pick-open"));
    const [row] = await screen.findAllByTestId("transfer-candidate");
    expect(row!.textContent).toContain(formatEur(12.5, "row", "USD"));
    expect(row!.textContent).not.toContain(formatEur(12.5, "row", "EUR"));
  });

  it("draws nothing for a row hidden as a duplicate", () => {
    render(
      <TransferPartner
        transaction={{ ...ROW, duplicate_of_id: "txn_other" } as TransactionRead}
        accounts={ACCOUNTS}
      />,
    );
    expect(screen.queryByTestId("transfer-partner")).toBeNull();
  });
});
