import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { BankImportCommitResult, BankImportPreviewResult, TaskRead } from "@/lib/types";

import { ImportTransactionsDialog } from "./import-transactions-dialog";

/**
 * FROM THE DONE PANEL TO WHAT THE IMPORT HID (#1546). The panel said "hidden as duplicates: N. Put
 * them back under Hidden", and offered no way there. It now has a button that opens the duplicates
 * screen on Hidden, filtered on this import's runs; the screen takes the import dialog's place, and
 * closing it closes both. Without the change there is no such button and the first test fails on
 * finding it. The duplicates screen itself is stood in for here; what it does with the filter is
 * `duplicate-suspects-dialog.test.tsx`'s.
 */

vi.mock("@/hooks/use-api", () => ({
  useAccounts: vi.fn(),
  useBankImportPreflight: vi.fn(),
  useStartImport: vi.fn(),
  useTask: vi.fn(),
  useCreateAccountForce: vi.fn(),
  useUndoImportRun: vi.fn(),
}));

/** The import task as the server answers it (#1541): started, then done with what `commit` came to. */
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
      marked_duplicate: commit.marked_duplicate ?? 0,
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

vi.mock("./duplicate-suspects-dialog", () => ({
  DuplicateSuspectsDialog: ({
    initialView,
    importRunIds,
    onClose,
  }: {
    initialView?: string;
    importRunIds?: string[];
    onClose: () => void;
  }) => (
    <div
      data-testid="duplicates-dialog"
      data-view={initialView}
      data-runs={(importRunIds ?? []).join(",")}
    >
      <button type="button" aria-label="close duplicates" onClick={onClose} />
    </div>
  ),
}));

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

function committed(marked: number): BankImportCommitResult {
  return {
    account_id: "acc-2",
    total_detected: 1,
    selected_for_import: 1,
    imported: 1,
    duplicates_skipped: 0,
    skipped_unselected: 0,
    already_imported: 0,
    matched_earlier_rows: 0,
    marked_duplicate: marked,
    import_run_id: "run_x",
  };
}

async function importOne(marked: number, onClose = vi.fn()) {
  serverImport(committed(marked));
  const user = userEvent.setup();
  render(<ImportTransactionsDialog open onClose={onClose} />);
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
  await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));
  // The done panel: the run was stamped and a row written, so its Undo line stands.
  await screen.findByTestId("import-undo-line");
  return user;
}

describe("ImportTransactionsDialog — the done panel's way to what it hid", () => {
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

  it("opens Hidden filtered on this import, in the import dialog's place", async () => {
    const onClose = vi.fn();
    const user = await importOne(2, onClose);
    expect(screen.getByTestId("import-marked-duplicate")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show them under Hidden" }));

    const duplicates = await screen.findByTestId("duplicates-dialog");
    expect(duplicates).toHaveAttribute("data-view", "hidden");
    expect(duplicates).toHaveAttribute("data-runs", "run_x");
    expect(screen.queryByTestId("import-marked-duplicate")).toBeNull();

    await user.click(screen.getByRole("button", { name: "close duplicates" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("offers no way there when the import hid nothing", async () => {
    await importOne(0);

    expect(screen.queryByTestId("import-marked-duplicate")).toBeNull();
    expect(screen.queryByRole("button", { name: "Show them under Hidden" })).toBeNull();
  });
});
