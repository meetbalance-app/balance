import type { ReactNode } from "react";

import { waitAtBoxPaceInEachTest } from "@/test/box-pace";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ImportRunRead,
  PaginatedTransactions,
  TransactionFilter,
  TransactionRead,
} from "@/lib/types";

import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { DuplicateSuspectsDialog } from "./duplicate-suspects-dialog";

/** What a refused put-back says (#1574), and the refusal the server answers it with. */
const NOT_PUT_BACK = "Not put back: a loan can't go above zero.";
const loanRefusal = () => new ApiError(422, "A loan in credit.", "loan.in_credit");

function txn(id: string, booking_date: string, amount = -42.5): TransactionRead {
  return {
    id,
    account_id: "acc_1",
    booking_date,
    value_date: booking_date,
    amount,
    currency: "EUR",
    counterparty_name: "Coffee Shop",
    counterparty_iban: null,
    description: "Koffie",
    raw_payload: {},
    category_id: null,
    is_manual_override: false,
    is_internal_transfer: false,
    matched_transfer_id: null,
    notes: null,
    tags: null,
    splits: null,
    categorization_source: null,
    default_category_id: null,
    categorization_confidence: null,
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-06-01T00:00:00Z",
    import_source: "psd2",
  } as TransactionRead;
}

const mergeDuplicates = vi.fn(() => Promise.resolve({ merged: 1, keep_id: "t_old" }));
const unmergeDuplicates = vi.fn(() => Promise.resolve({ restored: 1 }));
const hideAgainRoute = vi.fn(() => Promise.resolve({ hidden: 2, left: 0 }));
const importRuns = vi.fn((): Promise<ImportRunRead[]> => Promise.resolve([]));
const list = vi.fn((): Promise<PaginatedTransactions> =>
  Promise.resolve({
    items: [txn("t_hidden", "2026-06-05")],
    total: 1,
    page: 1,
    pages: 1,
    page_size: 200,
  }),
);

vi.mock("@/lib/api", async (importOriginal) => ({
  // The real module for everything but the calls: a refusal is read through `ApiError`'s code.
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    transactions: {
      mergeDuplicates: (...a: unknown[]) => mergeDuplicates(...(a as [])),
      unmergeDuplicates: (...a: unknown[]) => unmergeDuplicates(...(a as [])),
      hideAgain: (...a: unknown[]) => hideAgainRoute(...(a as [])),
      list: (...a: unknown[]) => list(...(a as [])),
      importRuns: (...a: unknown[]) => importRuns(...(a as [])),
      patch: vi.fn(() => Promise.resolve()),
    },
  },
}));

vi.mock("@/hooks/use-chart-colors", () => ({
  useChartColors: () => ({ getCategoryColor: () => "#000" }),
}));

vi.mock("@/hooks/use-api", () => ({
  // Oldest first — the backend orders each group by booking_date ascending.
  useDuplicateSuspects: () => ({
    data: {
      groups: [[txn("t_old", "2026-06-01"), txn("t_new", "2026-06-02")]],
      // More groups exist than this response carries: the tab must print the TOTAL.
      total_groups: 7,
      returned_groups: 1,
      truncated: false,
    },
    isLoading: false,
  }),
  useAccounts: () => ({ data: [{ id: "acc_1", name: "Betaalrekening" }] }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  // Nothing re-imported on this ledger: the band at the top of the tab stays away (#847).
  useDoubleImportStatus: () => ({
    data: { measured: true, hidden_rows: 0, pairs: 0, measured_at: null, undo_available: false },
  }),
}));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get:
        (_t, k) =>
        ({ children, ...p }: { children?: ReactNode; [k: string]: unknown }) =>
          React.createElement(typeof k === "string" ? k : "div", p, children),
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

describe("DuplicateSuspectsDialog merge/recovery", () => {
  beforeEach(() => vi.clearAllMocks());

  it("merges a pair in one press, and offers Undo", async () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);

    /* THE CONFIRM STEP IS GONE, and that is the point rather than a shortcut. It existed because
       merging read as destructive; the subtitle now says in the first clause that merging deletes
       nothing, and the rows underneath ARE the evidence you decide on. A second press that only
       repeats the first is a step, not a safeguard — the safeguard is Undo, and it is still here.

       With exactly two there is nothing to choose, so the button says what it does. */
    fireEvent.click(screen.getByText("Merge"));

    await waitFor(() =>
      // Oldest kept, later one hidden — the backend orders each group ascending.
      expect(mergeDuplicates).toHaveBeenCalledWith("t_old", ["t_new"]),
    );

    const undo = await screen.findByText("Undo");
    fireEvent.click(undo);
    await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["t_new"]));
  });

  it("states the difference instead of asking the reader to find it", async () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);

    /* The fixture pair differs on ONE field, the date, and the group says so with both values
       spelled out. That sentence is the whole redesign: the dialog used to show a group twice
       over and leave the comparison to the reader. */
    expect(screen.getByText(/date differs/i)).toBeTruthy();
    // And the counterparty stands beside the amount rather than as a cut description.
    expect(screen.getByText("Coffee Shop")).toBeTruthy();
  });

  it("names the group identical when nothing tells the rows apart", async () => {
    // The alarming case: two rows the data cannot separate at all. It gets the warning glyph, and
    // saying so is more use than six lines the reader has to diff by eye.
    const { differenceIn } = await import("./duplicate-difference");
    const labels = { account: () => "acc", category: () => "cat" };
    const same = { ...txn("a", "2026-06-01") };
    const twin = { ...txn("b", "2026-06-01") };

    expect(differenceIn([same, twin], labels)).toEqual({ kind: "identical" });
  });

  it("lists hidden duplicates and restores one without database access", async () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);

    // The tab is "Hidden", not "Hidden duplicates": the second word said the tab held a second
    // KIND of duplicate, where it holds what you have already dealt with.
    fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));
    await waitFor(() =>
      expect(list).toHaveBeenCalledWith({
        merged_only: true,
        exclude_internal: false,
        page_size: 200,
      }),
    );

    // One word for one action: the tab's own foot promises "putting back", so the button says it.
    const restore = await screen.findByText("Put back");
    fireEvent.click(restore);
    await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["t_hidden"]));
  });

  it("groups what an import undo hid under one head per import, and nothing else", async () => {
    // Her rule of 21 September 2026 (#1041): the head names the file and the date of the undo, is
    // not a control, and the rows under it do not repeat the reason; a row hidden by hand keeps
    // its own card and its own line.
    const run = { id: "run_a", filename: "ING-september.csv", undone_at: "2026-09-21T09:12:03" };
    const grouped: PaginatedTransactions = {
      items: [
        { ...txn("t_hand", "2026-09-04"), duplicate_of_id: "t_hand" },
        { ...txn("t_run_1", "2026-09-02"), duplicate_of_id: "t_run_1", import_run_id: run.id },
        { ...txn("t_run_2", "2026-09-03"), duplicate_of_id: "t_run_2", import_run_id: run.id },
        // From the same import, hidden by hand BEFORE the undo? No: the run says undone, so it is
        // the undo's; a row of a run that still stands keeps its own card (t_standing).
        {
          ...txn("t_standing", "2026-09-05"),
          duplicate_of_id: "t_standing",
          import_run_id: "run_b",
        },
      ],
      total: 3,
      page: 1,
      pages: 1,
      page_size: 200,
    };
    list.mockImplementation(() => Promise.resolve(grouped));
    importRuns.mockImplementation(() =>
      Promise.resolve([
        {
          id: "run_a",
          created_at: "2026-09-21T09:00:00",
          filename: "ING-september.csv",
          account_id: null,
          source_format: "csv",
          imported: 2,
          hidden: 2,
          undone_at: run.undone_at,
        },
        {
          id: "run_b",
          created_at: "2026-09-20T09:00:00",
          filename: "ABN-augustus.pdf",
          account_id: null,
          source_format: "bank-statement",
          imported: 1,
          hidden: 1,
          undone_at: null,
        },
      ]),
    );
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));

      await screen.findByText(/^ING-september\.csv · undone /);
      expect(screen.getAllByText(/· undone /)).toHaveLength(1);
      expect(screen.queryByRole("button", { name: /undone/ })).toBeNull();
      // Two reason lines in the whole tab: the hand-hidden row's and the standing run's row. The
      // two rows under the head have none.
      expect(screen.getAllByText(/^hidden by you on /)).toHaveLength(2);
      // After the undo a row is a row: each keeps its own Put back, and it works per row.
      const restores = screen.getAllByText("Put back");
      expect(restores).toHaveLength(4);
      fireEvent.click(restores[2]!);
      await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["t_run_1"]));
    } finally {
      list.mockImplementation(() =>
        Promise.resolve({
          items: [txn("t_hidden", "2026-06-05")],
          total: 1,
          page: 1,
          pages: 1,
          page_size: 200,
        }),
      );
    }
  });

  it("dates a hidden row and an import by the installation's day, not the UTC one (#1973)", async () => {
    // Naive server stamps at 22:30 UTC are past midnight in Amsterdam: the next day there.
    const hidden: PaginatedTransactions = {
      items: [
        {
          ...txn("t_hand", "2026-09-04"),
          duplicate_of_id: "t_hand",
          updated_at: "2026-09-21T22:30:00",
        },
        { ...txn("t_run", "2026-09-02"), duplicate_of_id: "t_run", import_run_id: "run_u" },
        { ...txn("t_imp", "2026-09-03"), duplicate_of_id: "eb_x", import_run_id: "run_i" },
      ],
      total: 3,
      page: 1,
      pages: 1,
      page_size: 200,
    };
    const run = (id: string, created_at: string, undone_at: string | null): ImportRunRead => ({
      id,
      created_at,
      filename: `${id}.csv`,
      account_id: null,
      source_format: "csv",
      imported: 1,
      hidden: 1,
      undone_at,
    });
    list.mockImplementation(() => Promise.resolve(hidden));
    importRuns.mockImplementation(() =>
      Promise.resolve([
        run("run_u", "2026-09-20T09:00:00", "2026-09-23T22:30:00"),
        run("run_i", "2026-09-25T22:30:00", null),
      ]),
    );
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));

      expect(
        await screen.findByText(`hidden by you on ${formatDate("2026-09-22")}`),
      ).toBeInTheDocument();
      expect(
        screen.getByText(`run_u.csv · undone ${formatDate("2026-09-24")}`),
      ).toBeInTheDocument();
      expect(
        screen.getByText(new RegExp(`^run_i\\.csv · imported ${formatDate("2026-09-26")} · `)),
      ).toBeInTheDocument();
    } finally {
      list.mockImplementation(() =>
        Promise.resolve({
          items: [txn("t_hidden", "2026-06-05")],
          total: 1,
          page: 1,
          pages: 1,
          page_size: 200,
        }),
      );
      importRuns.mockImplementation(() => Promise.resolve([]));
    }
  });

  it("names a row the sync hid for the bank, not for the reader (#1606)", async () => {
    // A pending payment the bank stopped listing is hidden by the sync as its own survivor, and
    // its payload says so: "hidden by you" would name the wrong hand.
    const hidden: PaginatedTransactions = {
      items: [
        { ...txn("t_hand", "2026-09-04"), duplicate_of_id: "t_hand" },
        {
          ...txn("t_hold", "2026-09-03", -150),
          duplicate_of_id: "t_hold",
          raw_payload: { status: "PDNG", _balance_sync_context: { hidden_by_sync: "lapsed" } },
        },
      ],
      total: 2,
      page: 1,
      pages: 1,
      page_size: 200,
    };
    list.mockImplementation(() => Promise.resolve(hidden));
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));

      await screen.findByText(/^no longer listed by your bank · hidden on /);
      expect(screen.getAllByText(/^hidden by you on /)).toHaveLength(1);
    } finally {
      list.mockImplementation(() =>
        Promise.resolve({
          items: [txn("t_hidden", "2026-06-05")],
          total: 1,
          page: 1,
          pages: 1,
          page_size: 200,
        }),
      );
    }
  });
});

/**
 * THE TAB'S NUMBER IS THE COUNT, NOT THE PAYLOAD.
 *
 * The screen used to show the groups that fitted in one response and then count what it showed,
 * so a bound inside the endpoint reached the reader as a measurement. A tester read "493" off it
 * with no way to know whether that was how many duplicates he had or how many the query would
 * return.
 */
describe("the duplicates tab states how many there are", () => {
  it("prints the total the scan found, not the number of groups it received", () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={() => {}} />);
    const tab = screen.getByText(/Possibly duplicate/i).closest("button");
    expect(tab).toHaveTextContent("7");
  });

  it("says the list is not all of it", () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={() => {}} />);
    expect(screen.getByText(/Showing 1 of 7 groups/i)).toBeInTheDocument();
  });
});

/**
 * WHAT AN IMPORT HID, BY THAT IMPORT, AND ALL OF IT (#1546). Rows an import marked as already there
 * from another source stood under Hidden as "merged on {date}" with nothing saying an import did it,
 * the tab stopped at one page of 200 while its number counted them all, and nothing could be done
 * to more than one card at a time. Without the change each of these fails: no head names the file,
 * there is no "Put back all" and no "Show more", and the tab has no filter and no way to open on it.
 */
describe("the Hidden tab by import, by filter, and all of it", () => {
  const page = (items: TransactionRead[], pageNo = 1, pages = 1): PaginatedTransactions => ({
    items,
    total: items.length,
    page: pageNo,
    pages,
    page_size: 200,
  });
  const RUN: ImportRunRead = {
    id: "run_m",
    created_at: "2026-09-25T20:00:00",
    filename: "ABN-september.pdf",
    account_id: "acc_1",
    source_format: "bank-statement",
    imported: 12,
    hidden: 2,
    marked_duplicate: 2,
    undone_at: null,
  };
  const marked = [
    { ...txn("imp_a", "2026-09-02"), duplicate_of_id: "eb_a", import_run_id: "run_m" },
    { ...txn("imp_b", "2026-09-03"), duplicate_of_id: "eb_b", import_run_id: "run_m" },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    importRuns.mockImplementation(() => Promise.resolve([RUN]));
  });

  const restoreDefaults = () => {
    list.mockImplementation(() => Promise.resolve(page([txn("t_hidden", "2026-06-05")])));
    importRuns.mockImplementation(() => Promise.resolve([]));
  };

  it("puts what an import hid under its file, and puts all of it back at once", async () => {
    list.mockImplementation(() => Promise.resolve(page(marked)));
    unmergeDuplicates.mockImplementationOnce(() => Promise.resolve({ restored: 2 }));
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));

      expect(await screen.findByText(/^ABN-september\.pdf · imported /)).toBeInTheDocument();
      // The head says why; the rows under it carry no "merged on" line of their own.
      expect(screen.queryByText(/^merged on /)).toBeNull();

      fireEvent.click(screen.getByRole("button", { name: /Put back all 2/ }));

      // Gathered from the server by the import, not read off the rows that happen to be loaded.
      await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["imp_a", "imp_b"]));
      expect(list).toHaveBeenCalledWith(
        expect.objectContaining({ import_run_ids: ["run_m"], merged_only: true, page_size: 1000 }),
      );
      expect(await screen.findByText("2 transactions put back.")).toBeInTheDocument();

      // The Undo hides each row again the way it was, behind the row it stood behind: one call.
      fireEvent.click(screen.getByText("Undo"));
      await waitFor(() =>
        expect(hideAgainRoute).toHaveBeenCalledWith([
          { id: "imp_a", duplicate_of_id: "eb_a" },
          { id: "imp_b", duplicate_of_id: "eb_b" },
        ]),
      );
      expect(hideAgainRoute).toHaveBeenCalledTimes(1);
      expect(mergeDuplicates).not.toHaveBeenCalled();
    } finally {
      restoreDefaults();
    }
  });

  /* ITS OWN BUDGET: 250 rows rendered twice is 1.5 s alone, and 25 to 41 s under the whole suite
     beside the coverage run, past the 20 s the quick gate gives every case (measured twice on
     1 October 2026). Paging needs more rows than one page of 200, so the rows cannot shrink. */
  it("reaches every hidden row, a page at a time", { timeout: 90_000 }, async () => {
    const all = Array.from({ length: 250 }, (_, i) => ({
      ...txn(`h_${i}`, "2026-06-05"),
      duplicate_of_id: `h_${i}`,
    }));
    list.mockImplementation((filter?: TransactionFilter) => {
      const pageNo = filter?.page ?? 1;
      const size = filter?.page_size ?? 200;
      const items = all.slice((pageNo - 1) * size, pageNo * size);
      return Promise.resolve({
        items,
        total: all.length,
        page: pageNo,
        pages: Math.ceil(all.length / size),
        page_size: size,
      });
    });
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));

      await waitFor(() => expect(screen.getAllByText("Put back")).toHaveLength(200));
      fireEvent.click(screen.getByRole("button", { name: "Show more (50 left)" }));

      await waitFor(() => expect(screen.getAllByText("Put back")).toHaveLength(250));
      expect(screen.queryByRole("button", { name: /^Show more/ })).toBeNull();
    } finally {
      restoreDefaults();
    }
  });

  it("opens on Hidden filtered on its import, and the chip lets go of it", async () => {
    list.mockImplementation(() => Promise.resolve(page(marked)));
    try {
      renderWithI18n(
        <DuplicateSuspectsDialog onClose={vi.fn()} initialView="hidden" importRunIds={["run_m"]} />,
      );

      await waitFor(() =>
        expect(list).toHaveBeenCalledWith(
          expect.objectContaining({ merged_only: true, import_run_ids: ["run_m"], page: 1 }),
        ),
      );
      expect(await screen.findByText("Only ABN-september.pdf")).toBeInTheDocument();
      expect(screen.getByText("2 hidden transactions match.")).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Show every hidden transaction" }));

      await waitFor(() => expect(screen.queryByTestId("hidden-import-filter")).toBeNull());
      expect(screen.queryByTestId("hidden-filter-count")).toBeNull();
    } finally {
      restoreDefaults();
    }
  });

  it("filters on an account, and puts the whole filtered set back", async () => {
    const mine = ["f_1", "f_2", "f_3"].map((id) => ({
      ...txn(id, "2026-07-01"),
      duplicate_of_id: id,
    }));
    list.mockImplementation(() => Promise.resolve(page(mine)));
    const user = userEvent.setup();
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} initialView="hidden" />);

      await user.click(await screen.findByRole("combobox", { name: "Account" }));
      await user.click(await screen.findByRole("option", { name: "Betaalrekening" }));

      await waitFor(() =>
        expect(list).toHaveBeenCalledWith(
          // A hidden transfer is hidden too: the list leaves transfers out unless asked.
          expect.objectContaining({
            merged_only: true,
            exclude_internal: false,
            account_id: "acc_1",
            page: 1,
          }),
        ),
      );
      // Enabled once the filtered rows have arrived: the previous list's count is never acted on.
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /Put back all 3/ })).toBeEnabled(),
      );
      await user.click(screen.getByRole("button", { name: /Put back all 3/ }));

      await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["f_1", "f_2", "f_3"]));
      expect(list).toHaveBeenCalledWith(
        expect.objectContaining({
          merged_only: true,
          exclude_internal: false,
          account_id: "acc_1",
          page_size: 1000,
        }),
      );
    } finally {
      restoreDefaults();
    }
  });

  it("says so when the server refuses a group put back for a loan (#1574)", async () => {
    list.mockImplementation(() => Promise.resolve(page(marked)));
    unmergeDuplicates.mockImplementationOnce(() => Promise.reject(loanRefusal()));
    try {
      renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));
      fireEvent.click(await screen.findByRole("button", { name: /Put back all 2/ }));
      expect(await screen.findByText(NOT_PUT_BACK)).toBeInTheDocument();
      // Nothing went back, so nothing is offered to hide again.
      expect(screen.queryByText("Undo")).toBeNull();
    } finally {
      restoreDefaults();
    }
  });
});

/* A MERGE OR A PUT-BACK THE SERVER REFUSES SAYS SO (#1574). Hiding a row, or putting one back, that
   would take a hand-kept loan above zero is refused; the dialog used to give the group back, or
   leave the row under Hidden, without a word. */
describe("a merge or a put-back the server refuses (#1574)", () => {
  beforeEach(() => vi.clearAllMocks());
  waitAtBoxPaceInEachTest(); // its refusals went past the usual second under the full gate's load (#2703)

  it("says a merge would take a loan above zero, and gives the group back", async () => {
    mergeDuplicates.mockImplementationOnce(() => Promise.reject(loanRefusal()));
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
    fireEvent.click(screen.getByText("Merge"));
    expect(await screen.findByText("Not merged: a loan can't go above zero.")).toBeInTheDocument();
    expect(await screen.findByText("Merge")).toBeInTheDocument();
    expect(screen.queryByText("Undo")).toBeNull();
  });

  it("says so when the Undo of a merge is refused", async () => {
    unmergeDuplicates.mockImplementationOnce(() => Promise.reject(loanRefusal()));
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
    fireEvent.click(screen.getByText("Merge"));
    fireEvent.click(await screen.findByText("Undo"));
    expect(await screen.findByText(NOT_PUT_BACK)).toBeInTheDocument();
  });

  it("says a put-back would take a loan above zero, and the row stays under Hidden", async () => {
    unmergeDuplicates.mockImplementationOnce(() => Promise.reject(loanRefusal()));
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));
    fireEvent.click(await screen.findByText("Put back"));
    expect(await screen.findByText(NOT_PUT_BACK)).toBeInTheDocument();
    expect(screen.getByText("Put back")).toBeInTheDocument();
  });
});
