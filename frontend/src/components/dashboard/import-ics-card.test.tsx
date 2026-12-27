import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type {
  AccountRead,
  BankImportCommitResult,
  BankImportPreviewResult,
  TaskRead,
} from "@/lib/types";

import { ImportTransactionsDialog } from "./import-transactions-dialog";

/**
 * AN ICS STATEMENT NAMES ITS CARD AND THE IBAN IT IS PAID AT (#1552, #1553; the owner's decisions
 * of 25 September 2026). The customer number fills the new account's number field, with the kind
 * on card. The issuer's IBAN is offered on the done panel to a card that has no settlement IBAN,
 * in one line, and set only when the reader presses; a card that has one, or an account that is
 * no card, is offered nothing. An OFX file names its account by a number too (#1796): the number
 * fills the field the same way, and the kind starts on card only for a credit card's statement.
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

const CUSTOMER_NUMBER = "12345678901";
const ISSUER_IBAN = "NL91ABNA0417164300";

function icsPreview(matchedAccountId: string | null): BankImportPreviewResult {
  return {
    bank_key: "ics_card_text",
    bank_name: "ICS",
    account_resolution: {
      detected_iban: null,
      detected_account_number: CUSTOMER_NUMBER,
      proposed_settlement_iban: ISSUER_IBAN,
      matched_account_id: matchedAccountId,
      matched_account_name: matchedAccountId ? "Creditcard" : null,
      needs_manual_linking: matchedAccountId === null,
    },
    total_rows: 1,
    psd2_coverage_start: null,
    rows: [
      {
        import_token: "tok-1",
        line_number: 1,
        booking_date: "2026-08-22",
        merchant_name: "BAKKERIJ DE KORENAAR",
        description_raw: "BAKKERIJ DE KORENAAR UTRECHT NL",
        amount: -12.5,
        currency: "EUR",
        counterparty_iban: null,
        counterparty_name: "BAKKERIJ DE KORENAAR",
        potential_duplicate: false,
        duplicate_match: null,
        in_psd2_window: false,
        already_imported: false,
        source_page: null,
        source_lines: [1],
        raw_line_excerpt: "raw",
        parse_strategy: "text-layer",
        confidence: 1,
        warnings: [],
        field_confidence: { booking_date: 1, amount: 1, sign: 1, description: 1 },
      },
    ],
  };
}

const CARD: Partial<AccountRead> = {
  id: "acc-card",
  name: "Creditcard",
  is_active: true,
  iban: CUSTOMER_NUMBER,
  manual_account_kind: "card",
  settlement_iban: null,
};

const preflight = vi.fn();
const create = vi.fn();
const update = vi.fn();

function withAccounts(accounts: Partial<AccountRead>[]) {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: accounts,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
}

async function uploadCardStatement() {
  const user = userEvent.setup();
  render(<ImportTransactionsDialog open onClose={() => {}} />);
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(input, new File(["%PDF-"], "ics-2026-09.pdf", { type: "application/pdf" }));
  return user;
}

async function importIt() {
  const user = await uploadCardStatement();
  await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));
  // The done panel: the run was stamped and a row written, so its Undo line stands.
  await screen.findByTestId("import-undo-line");
  return user;
}

describe("ImportTransactionsDialog — an ICS statement's card number and settlement IBAN", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    withAccounts([]);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport({
      account_id: "acc-card",
      total_detected: 1,
      selected_for_import: 1,
      imported: 1,
      duplicates_skipped: 0,
      skipped_unselected: 0,
      already_imported: 0,
      matched_earlier_rows: 0,
      marked_duplicate: 0,
      import_run_id: "run_x",
    });
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: create,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    vi.mocked(useApi.useUndoImportRun).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUndoImportRun>);
    update.mockImplementation((_vars: unknown, options?: { onSuccess?: () => void }) =>
      options?.onSuccess?.(),
    );
    vi.mocked(useApi.useUpdateAccount).mockReturnValue({
      mutate: update,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUpdateAccount>);
  });

  it("starts the new account on the customer number, as a card", async () => {
    preflight.mockResolvedValue(icsPreview(null));
    create.mockResolvedValue({
      id: "acc-card",
      name: "Creditcard",
      balance: 0,
      balance_source: "absent",
      balance_as_of: null,
      currency: "EUR",
      is_active: true,
    });
    const user = await uploadCardStatement();

    expect(await screen.findByPlaceholderText(/account number/i)).toHaveValue(CUSTOMER_NUMBER);
    expect(screen.getByRole("radio", { name: /credit card/i })).toHaveAttribute(
      "aria-checked",
      "true",
    );

    await user.type(screen.getByPlaceholderText(/new account name/i), "Creditcard");
    await user.click(screen.getByRole("button", { name: /create new manual account/i }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create.mock.calls[0]![0]).toMatchObject({
      iban: CUSTOMER_NUMBER,
      account_kind: "card",
    });
  });

  it("offers the statement's IBAN to a card without one, and sets it only on the press", async () => {
    withAccounts([CARD]);
    preflight.mockResolvedValue(icsPreview("acc-card"));
    const user = await importIt();

    const line = screen.getByTestId("import-settlement-proposal");
    expect(line).toHaveTextContent("NL91 ABNA 0417 1643 00");
    expect(update).not.toHaveBeenCalled();

    await user.click(within(line).getByRole("button", { name: /use as settlement iban/i }));
    expect(update).toHaveBeenCalledWith(
      { id: "acc-card", body: { settlement_iban: ISSUER_IBAN } },
      expect.anything(),
    );
    expect(await screen.findByText(/settlement iban saved for creditcard/i)).toBeInTheDocument();
  });

  it.each<[string, Partial<AccountRead>]>([
    ["a card that has one", { settlement_iban: "NL11ABNA0000000011" }],
    ["an account that is no card", { manual_account_kind: "checking" }],
  ])("offers nothing to %s", async (_label, fields) => {
    withAccounts([{ ...CARD, ...fields }]);
    preflight.mockResolvedValue(icsPreview("acc-card"));
    await importIt();

    expect(screen.queryByTestId("import-settlement-proposal")).toBeNull();
    expect(update).not.toHaveBeenCalled();
  });
});

describe("ImportTransactionsDialog — an OFX statement's account number", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    withAccounts([]);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: create,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it.each<[string, string, string]>([
    ["a bank statement", "ofx", "checking account"],
    ["a credit card's statement", "ofx_card", "credit card"],
  ])("fills in the number of %s and starts on its kind", async (_label, bankKey, kind) => {
    preflight.mockResolvedValue({
      ...icsPreview(null),
      bank_key: bankKey,
      bank_name: "OFX statement",
      account_resolution: {
        ...icsPreview(null).account_resolution,
        detected_account_number: "1234567890",
        proposed_settlement_iban: null,
      },
    });
    await uploadCardStatement();

    expect(await screen.findByPlaceholderText(/account number/i)).toHaveValue("1234567890");
    expect(screen.getByRole("radio", { name: new RegExp(kind, "i") })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });
});
