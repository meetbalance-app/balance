/**
 * The transactions screen carries the reports' period picker in its head (#1072).
 *
 * The screen mounted the table with no period at all, so nothing here could limit the list to a
 * week or a month. Now the head holds `PeriodPickerFlyout`, the table receives what it resolves
 * to, `?from=…&to=…` seeds it and is written back after the first change — beside the table's own
 * `txn_*` keys, never over them.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { installationToday } from "@/lib/dates";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({
  params: new URLSearchParams(""),
  replace: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/transactions",
  useRouter: () => ({ push: vi.fn(), replace: nav.replace }),
  useSearchParams: () => nav.params,
}));

/* The picker's brain reads three queries; none of them matters here, so all three answer "nothing
   yet" and the picker falls back to its own defaults (calendar months, this year to date). */
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useSystemConfig: () => ({ data: undefined }),
  useSalaryPeriods: () => ({ data: undefined }),
  useTransactionsDateRange: () => ({ data: undefined }),
}));

/* The table is the dashboard's whole card; this test is about what it is HANDED, not what it does
   with it, so it stands in for itself and prints its period. */
vi.mock("./transaction-table", () => ({
  TransactionTable: ({ period }: { period?: { from_date?: string; to_date?: string } }) => (
    <div data-table-from={period?.from_date ?? ""} data-table-to={period?.to_date ?? ""} />
  ),
}));

import { TransactionsPage } from "./transactions-page";

// The installation's day, as the app reads it (#1799), not the test process's clock (#1862).
const today = installationToday();
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

beforeEach(() => {
  nav.params = new URLSearchParams("");
  nav.replace.mockReset();
});

describe("the transactions screen's period (#1072)", () => {
  it("opens on ALL — a list is an archive — hands the table no period, and writes nothing to the URL", () => {
    const { container } = render(<TransactionsPage />);

    expect(container.querySelector("[data-page-head]")).not.toBeNull();
    const table = container.querySelector("[data-table-from]") as HTMLElement;
    /* Her answer of 21 September 2026: "een lijst is een archief" — a reader looking for last
       year's dentist may not first have to switch off a filter they never switched on. */
    expect(table.getAttribute("data-table-from")).toBe("");
    expect(table.getAttribute("data-table-to")).toBe("");
    expect(
      screen.getByRole("button", { expanded: false }).textContent,
      "and the control says so",
    ).toMatch(/All time/);
    expect(nav.replace).not.toHaveBeenCalled();
  });

  it("seeds the period from ?from and ?to, so a reloaded or shared link opens where it says", () => {
    nav.params = new URLSearchParams("from=2026-03-01&to=2026-03-31&txn_q=albert");
    const { container } = render(<TransactionsPage />);

    const table = container.querySelector("[data-table-from]") as HTMLElement;
    expect(table.getAttribute("data-table-from")).toBe("2026-03-01");
    expect(table.getAttribute("data-table-to")).toBe("2026-03-31");
  });

  it("writes the changed period to the URL and keeps the table's own keys beside it", async () => {
    nav.params = new URLSearchParams("txn_q=albert");
    const user = userEvent.setup();
    const { container } = render(<TransactionsPage />);

    await user.click(screen.getByRole("button", { expanded: false }));
    await user.click(await screen.findByText("This week"));

    await waitFor(() => expect(nav.replace).toHaveBeenCalled());
    const url = String(nav.replace.mock.calls.at(-1)?.[0]);
    const written = new URLSearchParams(url.split("?")[1] ?? "");
    expect(written.get("txn_q")).toBe("albert");
    expect(written.get("from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(written.get("to")).toBe(iso(today));
    const table = container.querySelector("[data-table-from]") as HTMLElement;
    expect(table.getAttribute("data-table-from")).toBe(written.get("from"));
  });

  it("reads a link with one day in it as that one day, written in full (her answer of 21 September)", () => {
    nav.params = new URLSearchParams("from=2026-09-20&to=2026-09-20");
    const { container } = render(<TransactionsPage />);
    const table = container.querySelector("[data-table-from]") as HTMLElement;
    expect(table.getAttribute("data-table-from")).toBe("2026-09-20");
    expect(table.getAttribute("data-table-to")).toBe("2026-09-20");
    const control = screen.getByRole("button", { expanded: false }).textContent ?? "";
    expect(control, "20 September, in full").toMatch(/20 September/);
    expect(control, "not a range of one day").not.toMatch(/–/);
    expect(control, "not the short month").not.toMatch(/\bSep\b/);
  });
});

describe("the workbench's old deep-link (#1313)", () => {
  it("sends ?cleanup=1 to the question screen without mounting the table that would write it back", () => {
    nav.params = new URLSearchParams("cleanup=1");
    const { container } = render(<TransactionsPage />);

    expect(nav.replace).toHaveBeenCalledWith("/questions");
    /* The table writes its filters into the URL 400 ms after it appears; mounted here, that write
       put the reader back on /transactions on a slow first load (CI, #1327). */
    expect(container.querySelector("[data-table-from]")).toBeNull();
  });

  it("leaves an ordinary visit alone", () => {
    const { container } = render(<TransactionsPage />);

    expect(nav.replace).not.toHaveBeenCalledWith("/questions");
    expect(container.querySelector("[data-table-from]")).not.toBeNull();
  });
});
