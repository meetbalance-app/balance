import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { AccountRead, BankImportDateReading, BankImportPreviewResult } from "@/lib/types";

import { ImportTransactionsDialog } from "./import-transactions-dialog";

/**
 * A CSV'S DATE SUCH AS 09/10/2026 READS TWO WAYS (#1831): 9 October day first, 10 September month
 * first. Where the file itself does not say, the review asks: the installation's country answers
 * first and stands checked, the reader can choose the other, and where the country says nothing
 * either (it writes the year first) neither stands checked and Import waits for the answer. The
 * answer goes with the check run again and with the import, so the commit reads the rows the same
 * way. A file whose own dates decided asks nothing.
 */

vi.mock("@/hooks/use-api", () => ({
  useAccounts: vi.fn(),
  useBankImportPreflight: vi.fn(),
  useStartImport: vi.fn(),
  useTask: vi.fn(),
  useCreateAccountForce: vi.fn(),
  useUndoImportRun: vi.fn(),
  useUpdateAccount: vi.fn(),
}));

const ACCOUNT: Partial<AccountRead> = {
  id: "acc-us",
  name: "Checking",
  is_active: true,
  iban: "US00DOLLAR0000000001",
};

function reading(fields: Partial<BankImportDateReading>): BankImportDateReading {
  return {
    order: "mdy",
    decided_by: "country",
    example: "09/10/2026",
    example_day_first: "2026-10-09",
    example_month_first: "2026-09-10",
    ...fields,
  };
}

function preview(
  dateReading: BankImportDateReading | null,
  day = "2026-09-10",
): BankImportPreviewResult {
  return {
    bank_key: "generic_csv",
    bank_name: "CSV",
    account_resolution: {
      detected_iban: null,
      matched_account_id: "acc-us",
      matched_account_name: "Checking",
      needs_manual_linking: false,
    },
    total_rows: 1,
    psd2_coverage_start: null,
    rows: [
      {
        import_token: `tok-${day}`,
        line_number: 2,
        booking_date: day,
        merchant_name: "Coffee",
        description_raw: "Coffee",
        amount: -12.5,
        currency: "USD",
        counterparty_iban: null,
        counterparty_name: null,
        potential_duplicate: false,
        duplicate_match: null,
        in_psd2_window: false,
        already_imported: false,
        source_page: null,
        source_lines: [],
        raw_line_excerpt: "",
        parse_strategy: "plain-text",
        confidence: 1,
        warnings: [],
        field_confidence: { booking_date: 1, amount: 1, sign: 1, description: 1 },
      },
    ],
    date_reading: dateReading,
  };
}

const preflight = vi.fn();
const start = vi.fn();

async function upload() {
  const user = userEvent.setup();
  render(<ImportTransactionsDialog open onClose={() => {}} />);
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(input, new File(["Date,Amount\n"], "checking.csv", { type: "text/csv" }));
  return user;
}

describe("ImportTransactionsDialog — which comes first in a CSV's dates (#1831)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // A queued answer a failed test left unread must not reach the next one.
    preflight.mockReset();
    start.mockReset();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [ACCOUNT],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    start.mockReturnValue(new Promise(() => {}));
    vi.mocked(useApi.useStartImport).mockReturnValue({
      mutateAsync: start,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useStartImport>);
    vi.mocked(useApi.useTask).mockReturnValue(undefined);
    for (const hook of [useApi.useCreateAccountForce, useApi.useUndoImportRun]) {
      vi.mocked(hook).mockReturnValue({ mutateAsync: vi.fn(), isPending: false } as never);
    }
    vi.mocked(useApi.useUpdateAccount).mockReturnValue({ mutate: vi.fn() } as never);
  });

  it("shows the country's answer checked, and checks again in the order the reader chooses", async () => {
    preflight
      .mockResolvedValueOnce(preview(reading({ order: "mdy", decided_by: "country" })))
      .mockResolvedValueOnce(
        preview(reading({ order: "dmy", decided_by: "reader" }), "2026-10-09"),
      );
    const user = await upload();

    const question = await screen.findByTestId("import-date-order");
    expect(question).toHaveTextContent(/installation's country/i);
    const group = within(question).getByRole("radiogroup");
    const monthFirst = within(group).getByRole("radio", {
      name: /month first: 09\/10\/2026 is 10 September/i,
    });
    const dayFirst = within(group).getByRole("radio", {
      name: /day first: 09\/10\/2026 is 9 October/i,
    });
    expect(monthFirst).toHaveAttribute("aria-checked", "true");
    expect(dayFirst).toHaveAttribute("aria-checked", "false");

    await user.click(dayFirst);
    await waitFor(() => expect(preflight).toHaveBeenCalledTimes(2));
    expect(preflight.mock.calls[1]![0]).toMatchObject({
      targetAccountId: "acc-us",
      dateOrder: "dmy",
    });
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: /day first/i })).toHaveAttribute(
        "aria-checked",
        "true",
      ),
    );

    // The answer goes with the import, so the commit reads the rows as the review showed them.
    await user.click(screen.getByRole("button", { name: /import 1 transaction/i }));
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
    expect(start.mock.calls[0]![0]).toEqual([
      expect.objectContaining({ targetAccountId: "acc-us", dateOrder: "dmy" }),
    ]);
  });

  it("waits for the answer where neither the file nor the country decided", async () => {
    preflight
      .mockResolvedValueOnce(preview(reading({ order: "dmy", decided_by: "none" })))
      .mockResolvedValueOnce(preview(reading({ order: "mdy", decided_by: "reader" })));
    const user = await upload();

    const question = await screen.findByTestId("import-date-order");
    expect(question).toHaveTextContent(/year comes first/i);
    for (const radio of within(question).getAllByRole("radio")) {
      expect(radio).toHaveAttribute("aria-checked", "false");
    }
    const importButton = screen.getByRole("button", { name: /import 1 transaction/i });
    expect(importButton).toBeDisabled();

    await user.click(within(question).getByRole("radio", { name: /month first/i }));
    await waitFor(() => expect(importButton).toBeEnabled());
    expect(preflight.mock.calls[1]![0]).toMatchObject({ dateOrder: "mdy" });
  });

  it("asks nothing where the file's own dates decided, or it has no such date", async () => {
    preflight.mockResolvedValue(preview(reading({ decided_by: "file", example: null })));
    await upload();
    await screen.findByRole("button", { name: /import 1 transaction/i });
    expect(screen.queryByTestId("import-date-order")).toBeNull();
  });
});
