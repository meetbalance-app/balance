import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { BankImportCommitResult, BankImportPreviewResult, TaskRead } from "@/lib/types";

import { ImportTransactionsDialog } from "./import-transactions-dialog";

/**
 * THE ROWS A CLOSED ACCOUNT LEFT OUT ARE SAID (#2172, item 3). A closed account takes no booking
 * after its closing day, so the import leaves those rows out and counts them; the done panel says
 * how many and how to get them in. Without the line the first test fails on finding it.
 */

vi.mock("@/hooks/use-api", () => ({
  useAccounts: vi.fn(),
  useBankImportPreflight: vi.fn(),
  useStartImport: vi.fn(),
  useTask: vi.fn(),
  useCreateAccountForce: vi.fn(),
  useUndoImportRun: vi.fn(),
}));

/** The import task as the server answers it (#1541): started, then done with what it added up. */
function serverImport(commit: BankImportCommitResult) {
  const done: TaskRead = {
    kind: "import",
    status: "done",
    phase: "sort",
    done: 1,
    total: 1,
    started_at: "2026-09-29T10:00:00+00:00",
    finished_at: "2026-09-29T10:00:01+00:00",
    result: {
      imported: commit.imported,
      duplicates_skipped: commit.duplicates_skipped,
      skipped_unselected: commit.skipped_unselected,
      already_imported: commit.already_imported,
      after_closing_day: commit.after_closing_day ?? 0,
    },
    error: null,
    file: null,
    runs: commit.import_run_id ? [commit.import_run_id] : [],
  };
  vi.mocked(useApi.useStartImport).mockReturnValue({
    mutateAsync: vi.fn().mockResolvedValue({ ...done, status: "running", finished_at: null }),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useStartImport>);
  vi.mocked(useApi.useTask).mockReturnValue(done);
}

const PREVIEW: BankImportPreviewResult = {
  bank_key: "generic",
  bank_name: "Test Bank",
  account_resolution: {
    detected_iban: "NL91ABNA0417164300",
    matched_account_id: "acc-2",
    matched_account_name: "Spaar",
    needs_manual_linking: false,
  },
  total_rows: 1,
  psd2_coverage_start: null,
  rows: [
    {
      import_token: "tok-1",
      line_number: 1,
      booking_date: "2026-08-01",
      merchant_name: "Shop",
      description_raw: "purchase",
      amount: -12.5,
      currency: "EUR",
      counterparty_iban: null,
      counterparty_name: null,
      potential_duplicate: false,
      duplicate_match: null,
      in_psd2_window: false,
      already_imported: false,
      source_page: null,
      source_lines: [1],
      raw_line_excerpt: "raw",
      parse_strategy: "csv",
      confidence: 0.9,
      warnings: [],
      field_confidence: { booking_date: 1, amount: 1, sign: 1, description: 1 },
    },
  ],
};

function committed(late: number): BankImportCommitResult {
  return {
    account_id: "acc-2",
    total_detected: 1 + late,
    selected_for_import: 1 + late,
    imported: 1,
    duplicates_skipped: 0,
    skipped_unselected: 0,
    already_imported: 0,
    matched_earlier_rows: 0,
    import_run_id: "run_x",
    after_closing_day: late,
    after_closing_day_lines: Array.from({ length: late }, (_, i) => i + 2),
  };
}

async function importOne(late: number) {
  serverImport(committed(late));
  const user = userEvent.setup();
  render(<ImportTransactionsDialog open onClose={vi.fn()} />);
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
  await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));
  await screen.findByTestId("import-undo-line");
}

describe("ImportTransactionsDialog — rows after a closed account's closing day", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc-2", name: "Spaar", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(PREVIEW),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    vi.mocked(useApi.useUndoImportRun).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUndoImportRun>);
  });

  it("says how many rows it left out and how to bring them in", async () => {
    await importOne(2);
    expect(screen.getByTestId("import-after-closing-day")).toHaveTextContent(
      "Dated after the account's closing day, not imported: 2. Reopen the account to import them.",
    );
  });

  it("says nothing when it left nothing out", async () => {
    await importOne(0);
    expect(screen.queryByTestId("import-after-closing-day")).toBeNull();
  });
});
