import { renderWithI18n, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  AccountRead,
  BankImportDateReading,
  DateOrder,
  SourceKeyPlan,
  SourceKeysWritten,
} from "@/lib/types";

import { OldImportKeys } from "./old-import-keys";

/**
 * AN OLD STATEMENT RECOGNISED FROM THE DUPLICATES SCREEN (#1546). Rows imported before the re-import
 * key existed carry none, and keying them took a script nobody runs. The panel asks for the account
 * and the original file, shows the server's counts first, and writes only on the second press; a
 * plan with nothing to write offers no button. Without the change there is no panel to render and
 * every test here fails on its first query.
 */

const PLAN: SourceKeyPlan = {
  account_id: "acc_abn",
  lines: 89,
  groups: 84,
  rows_to_key: 86,
  groups_to_key: 81,
  groups_refused: 2,
  groups_already_keyed: 1,
  date_reading: null,
};
const WRITTEN: SourceKeysWritten = {
  account_id: "acc_abn",
  written: 86,
  groups_refused: 2,
  groups_already_keyed: 1,
  backup: "balance.db.stamphash.20260926_031500.bak",
};

type Call = [File, string, DateOrder?];
const planSourceKeys = vi.fn<(...a: Call) => Promise<SourceKeyPlan>>(() => Promise.resolve(PLAN));
const writeSourceKeys = vi.fn<(...a: Call) => Promise<SourceKeysWritten>>(() =>
  Promise.resolve(WRITTEN),
);

vi.mock("@/lib/api", () => ({
  api: {
    transactions: {
      planSourceKeys: (...a: unknown[]) => planSourceKeys(...(a as Call)),
      writeSourceKeys: (...a: unknown[]) => writeSourceKeys(...(a as Call)),
    },
  },
}));

const ACCOUNTS = [{ id: "acc_abn", name: "ABN Betaal" }] as AccountRead[];
const FILE = new File(["%PDF-1.7"], "Rekeningafschrift.pdf", { type: "application/pdf" });

async function askAboutTheFile() {
  const user = userEvent.setup();
  renderWithI18n(<OldImportKeys accounts={ACCOUNTS} />);
  await user.click(screen.getByRole("button", { name: "Let Balance recognize it" }));
  await user.click(screen.getByRole("combobox", { name: "Account" }));
  await user.click(await screen.findByRole("option", { name: "ABN Betaal" }));
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await user.upload(input, FILE);
  await user.click(screen.getByRole("button", { name: "Check" }));
  return user;
}

describe("OldImportKeys", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    planSourceKeys.mockImplementation(() => Promise.resolve(PLAN));
  });

  it("shows the counts first, and writes only on the second press", async () => {
    const user = await askAboutTheFile();

    expect(
      await screen.findByText("86 rows will be recognized as lines of this file."),
    ).toBeInTheDocument();
    expect(planSourceKeys).toHaveBeenCalledWith(FILE, "acc_abn", undefined);
    expect(screen.getByText(/^2 groups are skipped: /)).toBeInTheDocument();
    expect(
      screen.getByText("1 group was recognized before and stays as it is."),
    ).toBeInTheDocument();
    expect(writeSourceKeys).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Recognize 86 rows" }));

    await waitFor(() => expect(writeSourceKeys).toHaveBeenCalledWith(FILE, "acc_abn", undefined));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "86 rows recognized. Import this statement again and they show as Already imported.",
    );
  });

  it("offers nothing to write when every group is refused or recognised already", async () => {
    planSourceKeys.mockImplementation(() =>
      Promise.resolve({ ...PLAN, rows_to_key: 0, groups_to_key: 0 }),
    );
    await askAboutTheFile();

    expect(
      await screen.findByText("Nothing in this file to recognize on this account."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Recognize/ })).toBeNull();
  });

  it("says the file could not be read, and writes nothing", async () => {
    planSourceKeys.mockImplementation(() => Promise.reject(new Error("422")));
    await askAboutTheFile();

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not read this file.");
    expect(writeSourceKeys).not.toHaveBeenCalled();
  });

  /* THE DATE QUESTION (#1866), asked the way the import preview asks it (#1831): where the file's
     dates read two ways and nothing decides, the write waits for the answer, the plan is asked
     again in the order chosen, and the write reads the file in that order too. */
  it("asks which comes first in the file's dates, and sends the answer", async () => {
    const unanswered: BankImportDateReading = {
      order: "dmy",
      decided_by: "none",
      example: "09/10/2026",
      example_day_first: "2026-10-09",
      example_month_first: "2026-09-10",
    };
    planSourceKeys.mockImplementation((_file, _account, order) =>
      Promise.resolve({
        ...PLAN,
        date_reading: order ? { ...unanswered, order, decided_by: "reader" } : unanswered,
      }),
    );
    const user = await askAboutTheFile();

    const question = await screen.findByTestId("import-date-order");
    expect(
      within(question).getByText("Which comes first in this file's dates, the day or the month?"),
    ).toBeInTheDocument();
    expect(
      within(question).getByText(
        "The file does not say, and in your installation's country the year comes first. Choose one before Balance recognizes the rows.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Recognize/ })).toBeNull();

    await user.click(within(question).getByRole("radio", { name: /^Month first/ }));

    await waitFor(() => expect(planSourceKeys).toHaveBeenLastCalledWith(FILE, "acc_abn", "mdy"));
    expect(await screen.findByText("Read the way you chose.")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Recognize 86 rows" }));
    await waitFor(() => expect(writeSourceKeys).toHaveBeenCalledWith(FILE, "acc_abn", "mdy"));
  });
});
