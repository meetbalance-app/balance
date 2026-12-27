/**
 * THE ROW'S TRANSFER FLAG SAYS WHY THE SERVER REFUSED IT (#2120, item 2). It handed the change to
 * the server and asked nothing back, so a refusal — a hand-kept loan the change would take above
 * zero, or any other — left the flag as it was without a word.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  configureHookMocks,
  resetTable,
  SAMPLE_TRANSACTION,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";

import { TransactionTable } from "./transaction-table";

function refusedWith(error: ApiError) {
  const mutate = vi.fn((_vars: unknown, options?: { onError?: (e: unknown) => void }) =>
    options?.onError?.(error),
  );
  vi.mocked(useApi.usePatchTransaction).mockReturnValue({ mutate } as never);
  return mutate;
}

describe("TransactionTable — a refused transfer flag", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it("says a loan refused the mark's removal", async () => {
    configureHookMocks(undefined, [{ ...SAMPLE_TRANSACTION, is_internal_transfer: true }]);
    const mutate = refusedWith(new ApiError(422, "A loan cannot.", "loan.in_credit"));
    render(<TransactionTable />);

    fireEvent.click(screen.getByRole("button", { name: "Remove internal transfer mark" }));

    expect(mutate).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Not changed: a loan can't go above zero.")).toBeInTheDocument();
  });

  it("says any other refusal of a new mark in the generic sentence", async () => {
    const mutate = refusedWith(new ApiError(500, "Internal Server Error"));
    render(
      <ConfirmProvider>
        <TransactionTable />
      </ConfirmProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Mark as internal transfer" }));
    fireEvent.click(await screen.findByRole("button", { name: "Mark as internal" }));

    expect(await screen.findByText("Something went wrong. Please try again.")).toBeInTheDocument();
    expect(mutate).toHaveBeenCalledTimes(1);
  });
});
