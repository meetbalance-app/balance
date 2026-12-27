import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import type { BankImportCommitResult, BankImportPreviewResult, TaskRead } from "@/lib/types";
import { formatDate, formatMoney } from "@/lib/utils";

import { ImportTransactionsDialog } from "./import-transactions-dialog";

/**
 * THE KINDS A READER CAN CHOOSE FROM ARE THE SAME SET WHEREVER THEY ARE CHOOSING.
 *
 * This dialog's create-account-on-the-spot picker carried its own private list of two kinds, so
 * a credit-card statement — a real thing banks export — could only be imported onto an account
 * created as spendable checking money. That is the third surface where the set drifted; the set
 * now comes from the shared MANUAL_ACCOUNT_KINDS constant, and this test is the drift alarm for
 * this surface specifically: inheriting the constant is an argument, rendering the options is
 * the measurement.
 */

vi.mock("@/hooks/use-api", () => ({
  useAccounts: vi.fn(),
  useBankImportPreflight: vi.fn(),
  useStartImport: vi.fn(),
  useTask: vi.fn(),
  useCreateAccountForce: vi.fn(),
  useUndoImportRun: vi.fn(),
}));

type Sent = { file: File; targetAccountId: string; selectedTokens: string[] }[];

/**
 * THE IMPORT AS THE SERVER RUNS IT (#1541): the start answers at once with the running task, and
 * `GET /tasks` then reports it done, with what its files added up to and the runs they stamped.
 * Each argument is what one file's commit came to. Returns the start, to read what was sent.
 */
function serverImport(...perFile: Partial<BankImportCommitResult>[]) {
  const startedAt = "2026-09-29T10:00:00+00:00";
  const sum = (key: keyof BankImportCommitResult) =>
    perFile.reduce((total, file) => total + (Number(file[key]) || 0), 0);
  const done: TaskRead = {
    kind: "import",
    status: "done",
    phase: "sort",
    done: 0,
    total: 0,
    started_at: startedAt,
    finished_at: startedAt,
    result: {
      imported: sum("imported"),
      duplicates_skipped: sum("duplicates_skipped"),
      skipped_unselected: sum("skipped_unselected"),
      already_imported: sum("already_imported"),
      marked_duplicate: sum("marked_duplicate"),
      files: perFile.length,
    },
    error: null,
    file: null,
    runs: perFile.flatMap((file) => (file.import_run_id ? [file.import_run_id] : [])),
  };
  const start = vi
    .fn<(items: Sent) => Promise<TaskRead>>()
    .mockResolvedValue({ ...done, status: "running", finished_at: null });
  vi.mocked(useApi.useStartImport).mockReturnValue({
    mutateAsync: start,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useStartImport>);
  vi.mocked(useApi.useTask).mockReturnValue(done);
  return start;
}

const unmerge = vi.fn((ids: string[]) => Promise.resolve({ restored: ids.length }));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...(actual.api.transactions as Record<string, unknown>),
        unmergeDuplicates: (ids: string[]) => unmerge(ids),
      },
    },
  };
});

const PREVIEW: BankImportPreviewResult = {
  bank_key: "generic",
  bank_name: "Test Bank",
  account_resolution: {
    detected_iban: "NL91ABNA0417164300",
    matched_account_id: null,
    matched_account_name: null,
    needs_manual_linking: true,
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

describe("ImportTransactionsDialog — create-account kind picker", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(PREVIEW),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it("offers the full kind set for the account it creates", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);

    // The dialog shell portals to document.body, so the render container is empty.
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input).not.toBeNull();
    const file = new File(["date,amount\n2026-08-01,-12.50"], "statement.csv", {
      type: "text/csv",
    });
    await user.upload(input, file);

    // The preview resolves and the unmatched-IBAN card offers to create the account.
    const nameField = await screen.findByPlaceholderText(/new account name/i);
    expect(nameField).toBeInTheDocument();

    // The shared KindPicker renders here too — radio rows, not a select — so the set AND the
    // consequence lines are the same wherever an account is being made.
    await waitFor(() => {
      expect(screen.getByRole("radio", { name: /checking account/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("radio", { name: /savings account/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /credit card/i })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /broker account/i })).toBeInTheDocument();
    // Checking is this surface's default: a statement is usually a payment account's.
    expect(screen.getByRole("radio", { name: /checking account/i })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });
});

/**
 * NO INVENTED BALANCE (#629). This form asks for a name and a kind, so it sends no balance —
 * the `balance: 0` it used to send was written by the server as a figure the reader typed.
 * And the reader is told what creating the account did to the books, because neither outcome
 * (a reactivated account keeping its old balance, a new one without any) shows from the name.
 */
describe("ImportTransactionsDialog — creating an account sends no balance and says what happened", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(PREVIEW),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
  });

  async function createFromStatement(mutateAsync: ReturnType<typeof vi.fn>) {
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(
      input,
      new File(["date,amount\n2026-08-01,-12.50"], "statement.csv", { type: "text/csv" }),
    );
    await user.type(await screen.findByPlaceholderText(/new account name/i), "Spaarpot");
    await user.click(screen.getByRole("button", { name: /create new manual account/i }));
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
    return (mutateAsync.mock.calls[0] ?? [])[0] as Record<string, unknown>;
  }

  it("sends no balance, and says the account was created without one", async () => {
    const mutateAsync = vi.fn().mockResolvedValue({
      id: "acc-new",
      name: "Spaarpot",
      balance: 0,
      balance_source: "absent",
      balance_as_of: null,
      currency: "EUR",
      is_active: true,
    });
    const payload = await createFromStatement(mutateAsync);
    expect(payload).not.toHaveProperty("balance");
    expect(payload).toMatchObject({ iban: "NL91ABNA0417164300", name: "Spaarpot" });
    const notice = await screen.findByTestId("import-account-notice");
    expect(notice).toHaveTextContent(/Spaarpot was created without a balance/i);
  });

  it("says a reactivated account keeps the balance it had", async () => {
    const mutateAsync = vi.fn().mockResolvedValue({
      id: "acc-old",
      name: "Spaarpot",
      balance: 10,
      balance_source: "user",
      balance_as_of: "2026-03-01",
      currency: "EUR",
      is_active: true,
    });
    await createFromStatement(mutateAsync);
    const notice = await screen.findByTestId("import-account-notice");
    expect(notice).toHaveTextContent(/Spaarpot is active again/i);
    expect(notice).toHaveTextContent(/10/);
  });
});

/**
 * ALREADY IMPORTED IS NOT A SUSPICION (#794). A row whose source line the account already
 * carries is the same line of the same statement, whatever the parser made of it then or now.
 * It arrives unticked, cannot be ticked, says why, and the file's header says how many.
 */
describe("ImportTransactionsDialog — a row the ledger already carries", () => {
  const ALREADY: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: "NL91ABNA0417164300",
      matched_account_id: "acc-1",
      matched_account_name: "Betaalrekening",
      needs_manual_linking: false,
    },
    total_rows: 2,
    rows: [
      PREVIEW.rows[0]!,
      {
        ...PREVIEW.rows[0]!,
        import_token: "tok-2",
        line_number: 2,
        merchant_name: "Tribuut",
        already_imported: true,
      },
    ],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc-1", name: "Betaalrekening", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(ALREADY),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it("arrives unticked, cannot be ticked, and the file says how many", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));

    const box = await screen.findByRole("checkbox", { name: /already imported/i });
    expect(box).toBeDisabled();
    expect(box).not.toBeChecked();
    expect(screen.getByText(/1 transactions are already in your ledger/i)).toBeInTheDocument();
    expect(
      screen.getByText(/this line of this statement was imported before/i),
    ).toBeInTheDocument();

    // The other row is an ordinary one: ticked by default, and still tickable. Row boxes follow
    // the header's select-all box, so the last enabled box is the ordinary row's.
    const boxes = screen.getAllByRole("checkbox");
    const enabled = boxes.filter((b) => b !== box && !(b as HTMLInputElement).disabled);
    const ordinary = enabled[enabled.length - 1];
    expect(ordinary).toBeDefined();
    expect(ordinary).toBeChecked();
    // And with one row un-tickable and the other ticked, "all" is satisfied for the header.
    expect(enabled[0]).toBeChecked();
  });
});

/**
 * UNDONE FROM THE DONE PANEL (#1041, her F64): one line with the result and Undo. The server hides
 * the run's untouched rows and says how many it kept; the line repeats that and the bar offers
 * to put the hidden rows back.
 */
describe("ImportTransactionsDialog — undo this import", () => {
  const MATCHED: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: "NL91ABNA0417164300",
      matched_account_id: "acc_1",
      matched_account_name: "Betaal",
      needs_manual_linking: false,
    },
  };
  const undoMutate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc_1", name: "Betaal", is_manual: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(MATCHED),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport({ imported: 1, import_run_id: "run_abc" });
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    undoMutate.mockResolvedValue({
      run_id: "run_abc",
      row_count: 318,
      hidden: 312,
      kept_edited: 6,
      already_hidden: 0,
      hidden_ids: ["imp_1", "imp_2"],
    });
    vi.mocked(useApi.useUndoImportRun).mockReturnValue({
      mutateAsync: undoMutate,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUndoImportRun>);
  });

  it("offers the undo on the done panel, says what was kept, and puts the rows back on Undo", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    const line = await screen.findByTestId("import-undo-line");
    expect(line).toHaveTextContent("Wrong file, or the wrong account?");
    await user.click(screen.getByTestId("import-undo"));
    await waitFor(() => expect(undoMutate).toHaveBeenCalledWith("run_abc"));
    await waitFor(() =>
      expect(screen.getByTestId("import-undo-line")).toHaveTextContent(
        "312 of 318 rows hidden; 6 you have worked on since were kept",
      ),
    );
    expect(screen.queryByTestId("import-undo")).toBeNull();
    // The bar's Undo puts the hidden rows back.
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(unmerge).toHaveBeenCalledWith(["imp_1", "imp_2"]));
  });

  it("counts a row a duplicate is hidden behind among the kept (#1577)", async () => {
    undoMutate.mockResolvedValue({
      run_id: "run_abc",
      row_count: 318,
      hidden: 311,
      kept_edited: 6,
      kept_linked: 1,
      already_hidden: 0,
      hidden_ids: ["imp_1"],
    });
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    await screen.findByTestId("import-undo-line");
    await user.click(screen.getByTestId("import-undo"));
    await waitFor(() =>
      expect(screen.getByTestId("import-undo-line")).toHaveTextContent(
        "311 of 318 rows hidden; 7 were kept because you have worked on them since or a duplicate is hidden behind them",
      ),
    );
  });

  it("puts every row the undo hid back in one call (#1597)", async () => {
    const many = Array.from({ length: 250 }, (_, i) => `imp_${i}`);
    undoMutate.mockResolvedValue({
      run_id: "run_abc",
      row_count: 250,
      hidden: 250,
      kept_edited: 0,
      already_hidden: 0,
      hidden_ids: many,
    });
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    await screen.findByTestId("import-undo-line");
    await user.click(screen.getByTestId("import-undo"));
    await waitFor(() => expect(screen.queryByTestId("import-undo")).toBeNull());
    // A hundred ids per call sent these in three.
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(unmerge).toHaveBeenCalledWith(many));
    expect(unmerge).toHaveBeenCalledTimes(1);
  });

  it("says so when putting the rows back is refused, and the line still says they are hidden (#1574)", async () => {
    unmerge.mockImplementationOnce(() =>
      Promise.reject(new ApiError(422, "A loan in credit.", "loan.in_credit")),
    );
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    await screen.findByTestId("import-undo-line");
    await user.click(screen.getByTestId("import-undo"));
    await user.click(await screen.findByRole("button", { name: "Undo" }));

    expect(
      await screen.findByText("Not put back: a loan can't go above zero."),
    ).toBeInTheDocument();
    expect(unmerge).toHaveBeenCalledWith(["imp_1", "imp_2"]);
    expect(screen.getByTestId("import-undo-line")).toHaveTextContent("312 of 318 rows hidden");
  });

  it("says so when the undo itself is refused, and still offers it (#1725)", async () => {
    undoMutate.mockRejectedValueOnce(new ApiError(422, "A loan in credit.", "loan.in_credit"));
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    await screen.findByTestId("import-undo-line");
    await user.click(screen.getByTestId("import-undo"));

    expect(await screen.findByText("Not hidden: a loan can't go above zero.")).toBeInTheDocument();
    expect(screen.getByTestId("import-undo-line")).toHaveTextContent(
      "Wrong file, or the wrong account?",
    );
    expect(screen.getByTestId("import-undo")).toBeInTheDocument();
  });

  it("offers no undo when nothing was written", async () => {
    serverImport({ imported: 0, duplicates_skipped: 1, import_run_id: null });
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));
    await screen.findByText(/0 transactions imported/i);
    expect(screen.queryByTestId("import-undo-line")).toBeNull();
  });
});

/**
 * WHAT TO CHECK, IN WORDS, AND WHAT HOLDS FOR THE FILE, ONCE (#1544). Each row showed a
 * percentage, "Read certainty", and on a real statement it was one number on every row: a figure
 * about the file, never about the row. A row now names the field of that row to check and shows
 * nothing when there is none; a year the file does not state is said once, above the rows; and the
 * totals the statement states are the check on the whole file, compared by the server. A warning
 * code the dialog has no sentence for still shows as it came, in the row's details.
 */
describe("ImportTransactionsDialog — what to check, in words", () => {
  const SHOP = { ...PREVIEW.rows[0]!, confidence: 1, warnings: [] };
  const BAKERY = { ...SHOP, import_token: "tok-2", line_number: 2, merchant_name: "Bakery" };
  const TOTALS = {
    stated_out: 512.34,
    stated_in: 1000,
    opening: 1000,
    closing: 1487.66,
    adds_up: true,
    misses: [],
  };

  function reviewOf(
    shop: string[],
    bakery: string[] = [],
    extra: Partial<BankImportPreviewResult> = {},
  ): BankImportPreviewResult {
    return {
      ...PREVIEW,
      account_resolution: {
        detected_iban: "NL91ABNA0417164300",
        matched_account_id: "acc-1",
        matched_account_name: "Betaalrekening",
        needs_manual_linking: false,
      },
      total_rows: 2,
      rows: [
        { ...SHOP, warnings: shop },
        { ...BAKERY, warnings: bakery },
      ],
      ...extra,
    };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc-1", name: "Betaalrekening", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  async function openReview(preview: BankImportPreviewResult) {
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(preview),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await screen.findByText("Shop");
    return user;
  }

  it("shows no percentage and nothing to check where every field was read for certain", async () => {
    await openReview(reviewOf([]));
    expect(screen.queryByRole("columnheader", { name: /read certainty/i })).toBeNull();
    expect(screen.queryByText(/^\d+\s?%$/)).toBeNull();
    expect(screen.queryByText(/^To check:/)).toBeNull();
  });

  it("names the field to check on the row that has one, and says why in its details", async () => {
    const warnings = ["sign_inferred_from_description", "a_code_from_tomorrow"];
    const user = await openReview(reviewOf(warnings));
    expect(screen.getAllByText(/^To check:/)).toHaveLength(1);
    expect(screen.getByText("To check: in or out")).toBeInTheDocument();

    await user.click(screen.getByText("Shop"));
    expect(
      screen.getByText(
        "The file does not say whether this is money in or out. Balance took it from the description.",
      ),
    ).toBeInTheDocument();
    // A code with no sentence yet is shown as it came, never dropped.
    expect(screen.getByText("a_code_from_tomorrow")).toBeInTheDocument();
  });

  it("says a row is a batch of several payments, and asks nothing to be checked (#1963)", async () => {
    const user = await openReview(reviewOf(["batch_entry"]));
    expect(screen.queryByText(/^To check:/)).toBeNull();

    await user.click(screen.getByText("Shop"));
    expect(
      screen.getByText(
        "The bank booked several payments together on this line. A counterparty is shown only when they all share one.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("batch_entry")).toBeNull();
  });

  it("filters on the rows to check, and has no filter on a percentage any more", async () => {
    const user = await openReview(reviewOf(["description_kind_unknown"]));
    expect(screen.queryByRole("button", { name: "Low confidence" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Has warnings" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "To check" }));
    expect(screen.getByText("To check: description")).toBeInTheDocument();
    expect(screen.queryByText("Bakery")).toBeNull();
  });

  it("says a year the file does not state once, above the rows, and on no row", async () => {
    const guessed = ["date_year_guessed"];
    const user = await openReview(reviewOf(guessed, guessed));
    const said = "The file gives no year for its dates. Balance assumed 2026; check the dates.";
    expect(screen.getAllByText(said)).toHaveLength(1);
    expect(screen.queryByText(/^To check:/)).toBeNull();

    await user.click(screen.getByText("Shop"));
    expect(screen.getAllByText(said)).toHaveLength(1);
    expect(screen.queryByText(/no year for this date/)).toBeNull();
  });

  it("says the rows add up to the statement's own totals where they do", async () => {
    await openReview(reviewOf([], [], { totals: TOTALS }));
    const line = screen.getByTestId("import-totals-hold").textContent;
    expect(line).toContain(
      `The rows add up to the statement's totals: ${formatMoney(512.34)} out and ${formatMoney(1000)} in.`,
    );
    expect(line).toContain(`from ${formatMoney(1000)} to ${formatMoney(1487.66)}.`);
    expect(screen.queryByTestId("import-totals-differ")).toBeNull();
  });

  it("says which total and by how much where the rows do not add up", async () => {
    const off = { figure: "out" as const, statement: 512.34, rows: 512, difference: 0.34 };
    await openReview(reviewOf([], [], { totals: { ...TOTALS, adds_up: false, misses: [off] } }));
    const differ = screen.getByTestId("import-totals-differ").textContent;
    expect(differ).toContain("The rows do not add up to the statement's totals.");
    expect(differ).toContain(`Total out: the statement says ${formatMoney(512.34)}`);
    expect(differ).toContain(`the rows come to ${formatMoney(512)}`);
    expect(differ).toContain(`a difference of ${formatMoney(0.34)}.`);
    expect(screen.queryByTestId("import-totals-hold")).toBeNull();
  });

  it("names the page a scan gave no text from, and says its totals checked nothing (#1644)", async () => {
    await openReview(
      reviewOf([], [], {
        scan: { pages_without_text: [2], pages_past_cap: [], totals_checked: false },
      }),
    );
    expect(screen.getByTestId("import-scan-no-text").textContent).toBe(
      "Nothing could be read on page 2 of this scan. Any transactions there are missing from the list.",
    );
    expect(screen.getByTestId("import-scan-totals").textContent).toBe(
      "The totals in the statement's header could not be read from this scan, so the rows have not been checked against them.",
    );
    expect(screen.queryByTestId("import-scan-past-cap")).toBeNull();
  });

  it("says the pages of a scan past the cap were not read (#1644)", async () => {
    await openReview(
      reviewOf([], [], {
        scan: { pages_without_text: [], pages_past_cap: [25], totals_checked: true },
      }),
    );
    expect(screen.getByTestId("import-scan-past-cap").textContent).toBe(
      "Page 25 was not read: Balance reads a limited number of scanned pages per file. Any transactions there are missing from the list.",
    );
    expect(screen.queryByTestId("import-scan-no-text")).toBeNull();
    expect(screen.queryByTestId("import-scan-totals")).toBeNull();
  });

  it("writes a run of pages as its first and last page", async () => {
    await openReview(
      reviewOf([], [], {
        scan: {
          pages_without_text: [2, 3, 4, 7],
          pages_past_cap: [25, 26, 27],
          totals_checked: true,
        },
      }),
    );
    expect(screen.getByTestId("import-scan-no-text").textContent).toContain(
      "Nothing could be read on pages 2–4, 7 of this scan.",
    );
    expect(screen.getByTestId("import-scan-past-cap").textContent).toContain(
      "Pages 25–27 were not read:",
    );
  });

  it("says nothing of a scan for a file OCR did not read", async () => {
    await openReview(reviewOf([]));
    expect(screen.queryByTestId("import-scan-no-text")).toBeNull();
    expect(screen.queryByTestId("import-scan-past-cap")).toBeNull();
    expect(screen.queryByTestId("import-scan-totals")).toBeNull();
  });

  it("dates the PSD2 banner in the reader's format", async () => {
    const inWindow = { ...SHOP, booking_date: "2026-03-15", in_psd2_window: true };
    await openReview(reviewOf([], [], { psd2_coverage_start: "2026-03-01", rows: [inWindow] }));
    const banner = await screen.findByText(/PSD2 coverage starts on/);
    expect(banner.textContent).toContain(`starts on ${formatDate("2026-03-01")} —`);
  });
});

/**
 * ANOTHER ACCOUNT, ANOTHER CHECK (#1455). A file whose IBAN names no account waits for the
 * reader's choice (it no longer lands on the first account in the list), and choosing one runs
 * the preflight again for it, so "already imported" speaks about the account that was chosen. The
 * done panel says how many rows the server hid as a second copy from another source.
 */
describe("ImportTransactionsDialog — the check follows the account the reader picks", () => {
  const CHECKED: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: "NL91ABNA0417164300",
      matched_account_id: "acc-2",
      matched_account_name: "Spaar",
      needs_manual_linking: false,
    },
    rows: [{ ...PREVIEW.rows[0]!, already_imported: true }],
  };
  const preflight = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [
        { id: "acc-1", name: "Betaal", is_active: true },
        { id: "acc-2", name: "Spaar", is_active: true },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    preflight.mockImplementation(({ targetAccountId }: { targetAccountId?: string }) =>
      Promise.resolve(targetAccountId ? CHECKED : PREVIEW),
    );
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it("waits for a choice instead of taking the first account, and checks again for the one chosen", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));

    // The IBAN named no account: nothing is chosen, so nothing can be imported yet.
    expect(await screen.findByRole("button", { name: /import 1 transaction/i })).toBeDisabled();
    expect(preflight).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Spaar" }));

    await waitFor(() =>
      expect(preflight).toHaveBeenLastCalledWith(
        expect.objectContaining({ targetAccountId: "acc-2" }),
      ),
    );
    const box = await screen.findByRole("checkbox", { name: /already imported/i });
    expect(box).toBeDisabled();
    expect(box).not.toBeChecked();
  });

  it("says on the done panel how many rows it hid as a second copy from another source", async () => {
    preflight.mockResolvedValue({ ...CHECKED, rows: PREVIEW.rows });
    serverImport({ imported: 1, marked_duplicate: 1, import_run_id: null });
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: /import 1 transaction/i }));

    expect(await screen.findByTestId("import-marked-duplicate")).toHaveTextContent(
      "Already in your ledger from another source, hidden as duplicates: 1",
    );
  });
});

/**
 * THE IMPORT IS A TASK ON THE SERVER, AND THE DIALOG MAY CLOSE (#1541). Since #1454 the dialog
 * sent its files one request at a time and was held shut until the last one was in: closed, it
 * would have stopped the import between two files. Now every file goes up in one request and the
 * server works through them as a task, which the activity row follows; the dialog follows it for
 * as long as it is open, and closing it stops nothing.
 */
describe("ImportTransactionsDialog — the import runs on the server", () => {
  const MATCHED: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: "NL91ABNA0417164300",
      matched_account_id: "acc_1",
      matched_account_name: "Betaal",
      needs_manual_linking: false,
    },
  };
  const STARTED = "2026-09-29T10:00:00+00:00";
  const RUNNING: TaskRead = {
    kind: "import",
    status: "running",
    phase: "read",
    done: 1,
    total: 2,
    started_at: STARTED,
    finished_at: null,
    result: {},
    error: null,
    file: "abn-2026.csv",
    runs: [],
  };
  const start = vi.fn<(items: Sent) => Promise<TaskRead>>();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc_1", name: "Betaal", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(MATCHED),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    start.mockResolvedValue(RUNNING);
    vi.mocked(useApi.useStartImport).mockReturnValue({
      mutateAsync: start,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useStartImport>);
    vi.mocked(useApi.useTask).mockReturnValue(undefined);
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    vi.mocked(useApi.useUndoImportRun).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUndoImportRun>);
  });

  async function importTwo(onClose: () => void) {
    const user = userEvent.setup();
    const view = render(<ImportTransactionsDialog open onClose={onClose} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, [
      new File(["x"], "ing-2026.csv", { type: "text/csv" }),
      new File(["y"], "abn-2026.csv", { type: "text/csv" }),
    ]);
    await user.click(await screen.findByRole("button", { name: /import 2 transactions/i }));
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
    return { user, view };
  }

  it("sends both files in one start and closes after the first while the second goes in", async () => {
    const onClose = vi.fn();
    vi.mocked(useApi.useTask).mockReturnValue(RUNNING);
    const { user } = await importTwo(onClose);

    const [sent] = start.mock.calls[0]!;
    expect(sent.map((item) => [item.file.name, item.targetAccountId, item.selectedTokens])).toEqual(
      [
        ["ing-2026.csv", "acc_1", ["tok-1"]],
        ["abn-2026.csv", "acc_1", ["tok-1"]],
      ],
    );
    // The first file is in and the server is on the second: the button says so, and says which.
    expect(await screen.findByRole("button", { name: /importing 2 of 2/i })).toBeDisabled();
    expect(screen.getByTitle("abn-2026.csv")).toBeInTheDocument();
    // Nothing holds the dialog: the cross and Escape both close it.
    for (const close of screen.getAllByRole("button", { name: "Close" })) {
      expect(close).toBeEnabled();
    }
    await user.keyboard("{Escape}");
    expect(onClose, "the dialog closes while the second file goes in").toHaveBeenCalledTimes(1);
  });

  it("shows what every file came to once the task is done, with the undo over their runs", async () => {
    const { view } = await importTwo(vi.fn());
    vi.mocked(useApi.useTask).mockReturnValue({
      ...RUNNING,
      status: "done",
      phase: "sort",
      done: 2,
      finished_at: STARTED,
      file: "abn-2026.csv",
      result: { imported: 2, duplicates_skipped: 0, skipped_unselected: 0, already_imported: 0 },
      runs: ["run_1", "run_2"],
    });
    view.rerender(<ImportTransactionsDialog open onClose={vi.fn()} />);

    expect(await screen.findByText(/2 transactions imported/i)).toBeInTheDocument();
    expect(screen.getByTestId("import-undo-line")).toBeInTheDocument();
  });

  it("says the import failed when the task stopped badly", async () => {
    const { view } = await importTwo(vi.fn());
    vi.mocked(useApi.useTask).mockReturnValue({
      ...RUNNING,
      status: "error",
      finished_at: STARTED,
      error: "ImportRefused: Target account not found.",
    });
    view.rerender(<ImportTransactionsDialog open onClose={vi.fn()} />);

    expect(await screen.findByText("Import failed.")).toBeInTheDocument();
    expect(screen.queryByTestId("import-undo-line")).toBeNull();
  });

  it("says so when an import is already running, rather than that this one failed", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    start.mockRejectedValueOnce(new ApiError(409, "import is already running"));
    await importTwo(vi.fn());

    expect(await screen.findByText(/an import is already running/i)).toBeInTheDocument();
    expect(screen.queryByText("Import failed.")).toBeNull();
  });

  it("says the demo does not import, rather than that the import failed (#2052)", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    start.mockRejectedValueOnce(new ApiError(403, "Import is not available in demo mode."));
    await importTwo(vi.fn());

    expect(
      await screen.findByText(
        "The demo does not import files. Your own installation of Balance does.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("Import failed.")).toBeNull();
  });

  it("still says the import failed when a refusal is not the demo's (#2052)", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    start.mockRejectedValueOnce(new ApiError(403, "Forbidden"));
    await importTwo(vi.fn());

    expect(await screen.findByText("Import failed.")).toBeInTheDocument();
    expect(screen.queryByText(/the demo does not import/i)).toBeNull();
  });
});

/**
 * A REFUSED FILE SAYS WHY, AND WHAT TO DO (#2052). Besides the statement of two accounts (#1885),
 * the server refuses a file with four more fixed sentences: a format no parser reads, an OFX or QFX
 * file it cannot read, an ABN AMRO file without rows, and a server without the OCR programs. Each
 * showed "Could not read this file."; each now has a sentence of its own.
 */
describe("ImportTransactionsDialog — a refused file says why", () => {
  const preflight = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it.each([
    [
      "a format no parser reads",
      "Unsupported bank statement format. No parser matched the input.",
      "Balance cannot read this kind of file. Export the statement from your bank as CSV, CAMT.053, MT940, OFX or QFX; from ABN AMRO or ICS, the PDF statement works too.",
    ],
    [
      "an OFX file cut short",
      "The OFX file ends before its statement does: it is cut short. Export the statement again and import that file.",
      "This OFX or QFX file is cut short, damaged, or holds no bank or card statement. Download it from your bank once more and import the new file.",
    ],
    [
      "an OFX statement whose currency is no code",
      "The OFX statement names its currency in a form that is not a three-letter code. Export the statement again and import that file.",
      "This OFX or QFX file is cut short, damaged, or holds no bank or card statement. Download it from your bank once more and import the new file.",
    ],
    [
      "an ABN AMRO file without rows",
      "No ABN AMRO transaction rows detected in file.",
      "No transactions were found in this ABN AMRO file. Import the PDF statement itself, or the bank's own export of your transactions.",
    ],
    [
      "a server without the OCR programs",
      "Missing OCR runtime dependencies for PDF import: pdftoppm, tesseract",
      "The text-recognition programs that read a scanned statement are missing on this server. Run the installer again to add them.",
    ],
  ])("says so for %s, not that the file could not be read", async (_case, detail, shown) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    preflight.mockRejectedValueOnce(new ApiError(422, detail));
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.ofx", { type: "application/x-ofx" }));

    expect(await screen.findByText(shown)).toBeInTheDocument();
    expect(screen.queryByText("Could not read this file.")).toBeNull();
  });
});

/**
 * PASTED ROWS, THE SECOND HALF OF F17 (#1076). Rows copied from a bank's web page or a spreadsheet
 * go through the check a file goes through, as a file of their own: the commit reads the very
 * bytes the check read, and the account is chosen the way a file's is.
 */
describe("ImportTransactionsDialog — rows pasted instead of a file", () => {
  /* A TAB AT THE START OF EVERY LINE: a table copied with an empty first column. Trimmed, the
     heading line would lose its tab and every heading would sit one column left of its cells. */
  const PASTED = "\tDatum\tOmschrijving\tBedrag\n\t15-09-2026\tBakker\t-4,20\n";
  const NAMES_NO_ACCOUNT: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: null,
      matched_account_id: null,
      matched_account_name: null,
      needs_manual_linking: true,
    },
  };
  const LINKED: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: null,
      matched_account_id: "acc-1",
      matched_account_name: "Betaal",
      needs_manual_linking: false,
    },
  };
  const preflight = vi.fn();
  let start: ReturnType<typeof serverImport>;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc-1", name: "Betaal", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    preflight.mockImplementation(({ targetAccountId }: { targetAccountId?: string }) =>
      Promise.resolve(targetAccountId ? LINKED : NAMES_NO_ACCOUNT),
    );
    start = serverImport({ imported: 1, import_run_id: null });
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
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

  async function pasteAndRead() {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /or paste rows/i }));
    fireEvent.change(screen.getByLabelText(/paste the rows here/i), {
      target: { value: PASTED },
    });
    await user.click(screen.getByRole("button", { name: /read these rows/i }));
    return user;
  }

  it("has nothing to read until something is pasted", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    await user.click(screen.getByRole("button", { name: /or paste rows/i }));
    expect(screen.getByRole("button", { name: /read these rows/i })).toBeDisabled();
  });

  it("sends the rows through the check as a plain-text file, exactly as pasted", async () => {
    await pasteAndRead();

    await waitFor(() => expect(preflight).toHaveBeenCalledTimes(1));
    const sent = preflight.mock.calls[0]![0].file as File;
    expect(sent.type).toBe("text/plain");
    expect(sent.name).toBe("Pasted rows");
    expect(await sent.text()).toBe(PASTED);
    // The review is a file's: the row it read, and no import until an account is chosen.
    expect(await screen.findByText("Shop")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /import 1 transaction/i })).toBeDisabled();
  });

  it("imports them onto the account the reader picks, from the text the check read", async () => {
    const user = await pasteAndRead();

    await user.click(await screen.findByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Betaal" }));
    await waitFor(() =>
      expect(preflight).toHaveBeenLastCalledWith(
        expect.objectContaining({ targetAccountId: "acc-1" }),
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /import 1 transaction/i })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: /import 1 transaction/i }));

    await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
    const [sent] = start.mock.calls[0]![0];
    expect(sent!.targetAccountId).toBe("acc-1");
    expect(sent!.file).toBe(preflight.mock.calls[0]![0].file);
  });

  it("says the rows could not be read, not that a file could not", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    preflight.mockRejectedValueOnce(new Error("422"));
    await pasteAndRead();

    expect(await screen.findByText(/these rows could not be read/i)).toBeInTheDocument();
    expect(screen.queryByText(/could not read this file/i)).toBeNull();
  });

  it("says the rows could not be read when no parser matched them, not which formats a file may have (#2052)", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    preflight.mockRejectedValueOnce(
      new ApiError(422, "Unsupported bank statement format. No parser matched the input."),
    );
    await pasteAndRead();

    expect(await screen.findByText(/these rows could not be read/i)).toBeInTheDocument();
    expect(screen.queryByText(/cannot read this kind of file/i)).toBeNull();
  });
});

/**
 * THE WELCOME CARD KEEPS THE FILE IT CHOSE (#1276). Her import route ticks step 2 with the file's
 * name and puts Continue on step 3, so the card must hear which file was picked, and a close must
 * not throw the review away when the card asks it not to. Every other caller starts over on close.
 */
describe("ImportTransactionsDialog — a caller that keeps the batch", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(PREVIEW),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  /** Pick a file, close on the review, and open the dialog again. */
  async function chooseCloseReopen(keepOnClose: boolean) {
    const chosen = vi.fn();
    const ui = (open: boolean) => (
      <ImportTransactionsDialog
        open={open}
        onClose={() => {}}
        keepOnClose={keepOnClose}
        onFilesChosen={chosen}
      />
    );
    const user = userEvent.setup();
    const view = render(ui(true));
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "ing-2026.csv", { type: "text/csv" }));
    await screen.findByPlaceholderText(/new account name/i);
    await user.click(screen.getAllByRole("button", { name: "Close" })[0]!);
    view.rerender(ui(false));
    view.rerender(ui(true));
    return chosen;
  }

  it("names the chosen file and reopens on the review it left", async () => {
    const chosen = await chooseCloseReopen(true);
    expect(chosen).toHaveBeenCalledWith(["ing-2026.csv"]);
    expect(chosen).not.toHaveBeenCalledWith([]);
    expect(screen.getByPlaceholderText(/new account name/i)).toBeInTheDocument();
  });

  it("starts over for every other caller, and says the file is gone", async () => {
    const chosen = await chooseCloseReopen(false);
    expect(chosen).toHaveBeenLastCalledWith([]);
    expect(screen.queryByPlaceholderText(/new account name/i)).toBeNull();
  });
});

/**
 * A FILE THAT NAMES NO IBAN CAN STILL MAKE ITS ACCOUNT (#1552). A credit-card statement from ICS
 * prints no IBAN of the card, and making its account stopped at "No IBAN found". The form asks for
 * the number the account is made under instead, with the account form's floor of eight characters.
 */
describe("ImportTransactionsDialog — an account from a file that names no IBAN", () => {
  const NO_IBAN: BankImportPreviewResult = {
    ...PREVIEW,
    bank_key: "ics_card_text",
    bank_name: "ICS",
    account_resolution: {
      detected_iban: null,
      matched_account_id: null,
      matched_account_name: null,
      needs_manual_linking: true,
    },
  };
  const create = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(NO_IBAN),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    create.mockResolvedValue({
      id: "acc-card",
      name: "Creditcard",
      balance: 0,
      balance_source: "absent",
      balance_as_of: null,
      currency: "EUR",
      is_active: true,
    });
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: create,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  async function typeAndCreate(accountNumber: string) {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["%PDF-"], "card.pdf", { type: "application/pdf" }));
    await user.type(await screen.findByPlaceholderText(/new account name/i), "Creditcard");
    await user.type(screen.getByPlaceholderText(/account number/i), accountNumber);
    await user.click(screen.getByRole("button", { name: /create new manual account/i }));
  }

  it("makes the account under the number the reader types", async () => {
    await typeAndCreate("1234 5678 90");

    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create.mock.calls[0]![0]).toMatchObject({ iban: "1234567890", name: "Creditcard" });
    expect(await screen.findByTestId("import-account-notice")).toHaveTextContent(
      /Creditcard was created without a balance/i,
    );
  });

  it("refuses a number shorter than eight characters, and says why", async () => {
    await typeAndCreate("1234");

    // Once in the line under the field, once more as the refusal.
    await waitFor(() => expect(screen.getAllByText(/at least 8 characters/i)).toHaveLength(2));
    expect(create).not.toHaveBeenCalled();
  });
});

/**
 * A SUSPECT IS ASKED ABOUT BEFORE IT GOES IN (#1545). The owner's statement had all 89 rows on
 * "Potential duplicate", and one tick on "all" and one click on Import wrote them. Import now asks
 * first when the selection holds a suspect, with the count and per file, and "only the others"
 * leaves the suspects out. A selection without one is not asked about.
 */
describe("ImportTransactionsDialog — a question before suspects go in", () => {
  const ROW = PREVIEW.rows[0]!;
  const SUSPECTS: BankImportPreviewResult = {
    ...PREVIEW,
    account_resolution: {
      detected_iban: "NL91ABNA0417164300",
      matched_account_id: "acc-1",
      matched_account_name: "Betaal",
      needs_manual_linking: false,
    },
    total_rows: 5,
    psd2_coverage_start: "2026-07-01",
    rows: [
      { ...ROW, import_token: "tok-a" },
      { ...ROW, import_token: "tok-b" },
      { ...ROW, import_token: "tok-s1", potential_duplicate: true },
      { ...ROW, import_token: "tok-s2", potential_duplicate: true },
      { ...ROW, import_token: "tok-s3", in_psd2_window: true },
    ],
  };
  let commit: ReturnType<typeof serverImport>;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [{ id: "acc-1", name: "Betaal", is_active: true }],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue(SUSPECTS),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    commit = serverImport({ imported: 5, import_run_id: null });
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
    vi.mocked(useApi.useUndoImportRun).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useUndoImportRun>);
  });

  /** Upload the files, tick "all" in each, and press Import. */
  async function tickAllAndImport(names: string[]) {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(
      input,
      names.map((name) => new File(["x"], name, { type: "text/csv" })),
    );
    for (let i = 0; i < names.length; i++) {
      // Only the open file has a table, and its header box is the first checkbox on the page.
      if (i > 0) await user.click(screen.getByText(names[i]!));
      await user.click((await screen.findAllByRole("checkbox"))[0]!);
    }
    await user.click(screen.getByRole("button", { name: /import \d+ transactions/i }));
    return user;
  }

  it("asks before three suspects go in, says how many, and writes nothing yet", async () => {
    await tickAllAndImport(["statement.csv"]);

    const question = await screen.findByRole("dialog", { name: "Import 3 possible duplicates?" });
    expect(question).toHaveTextContent(/hides each one it recognizes as a copy/i);
    expect(within(question).getByRole("button", { name: "Import anyway" })).toBeInTheDocument();
    expect(commit).not.toHaveBeenCalled();
  });

  it("imports only the others, without the three", async () => {
    const user = await tickAllAndImport(["statement.csv"]);

    await user.click(await screen.findByRole("button", { name: "Import only the others (2)" }));
    await waitFor(() => expect(commit).toHaveBeenCalledTimes(1));
    const [sent] = commit.mock.calls[0]![0];
    expect([...sent!.selectedTokens].sort()).toEqual(["tok-a", "tok-b"]);
  });

  it("goes back without writing, and imports all five when told to anyway", async () => {
    const user = await tickAllAndImport(["statement.csv"]);

    await user.click(await screen.findByRole("button", { name: "Back" }));
    expect(screen.queryByRole("dialog", { name: /possible duplicates/i })).toBeNull();
    expect(commit).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /import 5 transactions/i }));
    await user.click(await screen.findByRole("button", { name: "Import anyway" }));
    await waitFor(() => expect(commit).toHaveBeenCalledTimes(1));
    const [sent] = commit.mock.calls[0]![0];
    expect(sent!.selectedTokens).toHaveLength(5);
  });

  it("counts per file when more than one file goes in", async () => {
    await tickAllAndImport(["ing.csv", "abn.csv"]);

    const question = await screen.findByRole("dialog", { name: "Import 6 possible duplicates?" });
    const perFile = within(question).getAllByRole("listitem");
    expect(perFile.map((line) => line.textContent)).toEqual(["ing.csv3", "abn.csv3"]);
  });

  it("asks nothing when the suspects are left unticked", async () => {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));

    const button = await screen.findByRole("button", { name: /import 2 transactions/i });
    // Two ordinary rows beside the suspects: not the whole file, so no summary sentence either.
    expect(screen.queryByTestId("import-all-suspect")).toBeNull();
    await user.click(button);
    await waitFor(() => expect(commit).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("dialog", { name: /possible duplicate/i })).toBeNull();
  });

  it("says in one sentence when every row of a file is a suspect", async () => {
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue({ ...SUSPECTS, rows: SUSPECTS.rows.slice(2) }),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));

    expect(await screen.findByTestId("import-all-suspect")).toHaveTextContent(
      "This statement looks like it is already on this account.",
    );
  });
});

/**
 * THE IBAN BESIDE THE NAME (#1547). The target account listed names only, and the IBAN the file
 * names stood in the summary, away from the choice. Each option now carries its IBAN shortened, the
 * account with the file's IBAN is chosen and listed first under a heading that says so, and an
 * account with another IBAN can still be chosen, with one line under the field.
 */
describe("ImportTransactionsDialog — the target account shows its IBAN", () => {
  const FILE_IBAN = "NL91ABNA0417164300";
  /** The preview as the server answers it: checked for the account asked, or the IBAN's own. */
  const checkedFor = (accountId: string): BankImportPreviewResult => ({
    ...PREVIEW,
    account_resolution: {
      detected_iban: FILE_IBAN,
      matched_account_id: accountId,
      matched_account_name: null,
      needs_manual_linking: false,
    },
  });
  const preflight = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [
        { id: "acc-1", name: "Betaal", iban: "NL02RABO0123456789", is_active: true },
        { id: "acc-2", name: "Betaal ABN", iban: FILE_IBAN, is_active: true },
        { id: "acc-3", name: "Kas", iban: "", is_active: true },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    preflight.mockImplementation(({ targetAccountId }: { targetAccountId?: string }) =>
      Promise.resolve(checkedFor(targetAccountId ?? "acc-2")),
    );
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  async function openReview() {
    const user = userEvent.setup();
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(input, new File(["x"], "statement.csv", { type: "text/csv" }));
    return user;
  }

  it("shows the name and the shortened IBAN on every option and in the field", async () => {
    const user = await openReview();

    const field = await screen.findByRole("combobox");
    await waitFor(() => expect(field).toHaveTextContent("Betaal ABN · NL91…4300"));
    await user.click(field);
    expect(await screen.findByRole("option", { name: "Betaal · NL02…6789" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Betaal ABN · NL91…4300" })).toBeInTheDocument();
    // An account without an IBAN shows its name alone.
    expect(screen.getByRole("option", { name: "Kas" })).toBeInTheDocument();
  });

  it("chooses the account with the file's IBAN and lists it first, under a heading that says so", async () => {
    const user = await openReview();

    await user.click(await screen.findByRole("combobox"));
    const options = await screen.findAllByRole("option");
    expect(options[0]).toHaveTextContent("Betaal ABN · NL91…4300");
    expect(options[0]).toHaveAttribute("data-state", "checked");
    const matching = screen.getByRole("group", { name: "Matches the IBAN in this file" });
    expect(within(matching).getAllByRole("option")).toHaveLength(1);
    const others = screen.getByRole("group", { name: "Other accounts" });
    expect(within(others).getAllByRole("option")).toHaveLength(2);
  });

  it("warns when an account with another IBAN is chosen, and stops when the matching one is back", async () => {
    const user = await openReview();
    await screen.findByRole("combobox");
    expect(screen.queryByTestId("import-account-other-iban")).toBeNull();

    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Betaal · NL02…6789" }));
    expect(await screen.findByTestId("import-account-other-iban")).toHaveTextContent(
      "The file belongs to a different IBAN: NL91…4300.",
    );

    await user.click(screen.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Betaal ABN · NL91…4300" }));
    await waitFor(() => expect(screen.queryByTestId("import-account-other-iban")).toBeNull());
  });
});

describe("ImportTransactionsDialog — a file no reader takes is said, not dropped (#1971)", () => {
  const preflight = vi.fn().mockResolvedValue(PREVIEW);
  const UNREADABLE =
    "Balance cannot read this kind of file. Choose a bank statement as PDF, CSV, CAMT.053 (XML), MT940, OFX or QFX.";

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: preflight,
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it("names a dropped spreadsheet beside the statement it reads, and sends it nowhere", async () => {
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const zone = screen.getByRole("button", { name: /drop your file here/i });
    const statement = new File(["date,amount\n2026-08-01,-12.50"], "statement.csv", {
      type: "text/csv",
    });
    // Excel's own file, which the browser types by its MIME: it came in and was refused later.
    const workbook = new File(["x"], "budget.xls", { type: "application/vnd.ms-excel" });
    fireEvent.drop(zone, { dataTransfer: { files: [statement, workbook] } });

    await waitFor(() => {
      expect(screen.getByText("budget.xls")).toBeInTheDocument();
      expect(screen.getByText(UNREADABLE)).toBeInTheDocument();
    });
    expect(preflight).toHaveBeenCalledTimes(1);
    expect(preflight.mock.calls[0]?.[0]).toMatchObject({ file: statement });
  });

  it("says so for a dropped file of an unknown kind, where it used to do nothing", async () => {
    render(<ImportTransactionsDialog open onClose={() => {}} />);
    const zone = screen.getByRole("button", { name: /drop your file here/i });
    fireEvent.drop(zone, { dataTransfer: { files: [new File(["x"], "notes.txt")] } });

    await waitFor(() => {
      expect(screen.getByText("notes.txt")).toBeInTheDocument();
      expect(screen.getByText(UNREADABLE)).toBeInTheDocument();
    });
    expect(preflight).not.toHaveBeenCalled();
  });
});

/* SHUT AND IDLE, THE DIALOG ASKS FOR NO TASK LIST (#2673): the dashboard mounts two of them, and
   each read `GET /tasks` on every first load. Open, it follows the list as before. */
describe("ImportTransactionsDialog — the task list is read while it is open", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useBankImportPreflight>);
    serverImport();
    vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useCreateAccountForce>);
  });

  it("shut, it reads nothing; open, it reads the import task", () => {
    const view = render(<ImportTransactionsDialog open={false} onClose={() => {}} />);
    expect(useApi.useTask).toHaveBeenCalled();
    expect(vi.mocked(useApi.useTask).mock.calls.every(([, enabled]) => enabled === false)).toBe(
      true,
    );

    view.rerender(<ImportTransactionsDialog open onClose={() => {}} />);
    expect(useApi.useTask).toHaveBeenLastCalledWith("import", true);
  });
});
