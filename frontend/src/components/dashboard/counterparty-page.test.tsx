/**
 * One page per counterparty (#1082, F52): the server's figures drawn, nothing added, the list under it.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { CounterpartyOverview } from "@/lib/types";

const { overviewMock } = vi.hoisted(() => ({ overviewMock: vi.fn() }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/counterparty/Albert%20Heijn",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return { ...actual, api: { ...actual.api, counterparties: { overview: overviewMock } } };
});

/* The list under the figures is the whole transaction card; this test is about the figures. */
vi.mock("@/components/dashboard/transaction-table", () => ({
  TransactionTable: ({
    drilldownSearch,
    drilldownCounterparty,
  }: {
    drilldownSearch?: string;
    drilldownCounterparty?: string;
  }) => (
    <div
      data-table-search={drilldownSearch ?? ""}
      data-table-counterparty={drilldownCounterparty ?? ""}
    />
  ),
}));

import { CounterpartyPage } from "./counterparty-page";

const OVERVIEW: CounterpartyOverview = {
  base_currency: "EUR",
  name: "Albert Heijn",
  iban: "NL00AH000001",
  transaction_count: 148,
  paid_total: 6120.4,
  received_total: 12.5,
  first_date: "2024-01-03",
  last_date: "2026-09-19",
  top_category_id: "cat_groceries",
  top_category_name: "Groceries",
  categories: [
    {
      category_id: "cat_groceries",
      category_name: "Groceries",
      transaction_count: 146,
      amount: -6100.4,
    },
    { category_id: null, category_name: null, transaction_count: 2, amount: -20 },
  ],
  months: [
    { month: "2026-08", paid: 310.2, received: 0, transaction_count: 9 },
    { month: "2026-09", paid: null, received: null, transaction_count: 3 },
  ],
  unconvertible_currencies: [],
};

/* NO `beforeEach` ON THE MOCK. Measured on 20 September 2026: a `mockReset` or `mockClear` in a
   `beforeEach` left the rejected promise of the 404 case unhandled and failed the test with the
   rejection itself; each case sets its own implementation, which replaces the previous one. */

describe("the counterparty page", () => {
  it("says so when no row names the counterparty", async () => {
    // The client throws an ApiError on a 404; a rejected query is what the page reads.
    overviewMock.mockRejectedValue(new ApiError(404, "Counterparty not found."));
    const { container } = render(<CounterpartyPage name="Nobody" />);
    await waitFor(() =>
      expect(container.querySelector("[data-counterparty-empty]")).not.toBeNull(),
    );
    expect(screen.getByText("No transaction names Nobody.")).toBeInTheDocument();
    expect(container.querySelector("[data-table-search]")).toBeNull();
    /* The head's one control reads a WORD, not a key: the page shipped with `t("common.back")`
       before `common.back` existed, and the owner read "common.back" on :3010 (21 September 2026).
       No gate reads a `t()` literal against en.json, so this pins the word on the surface. */
    expect(screen.getByRole("button", { name: "Back" })).toBeInTheDocument();
  });

  it("draws the server's figures and mounts the list filtered on the same name", async () => {
    overviewMock.mockResolvedValue(OVERVIEW);
    const { container } = render(<CounterpartyPage name="Albert Heijn" />);

    await waitFor(() =>
      expect(container.querySelector("[data-counterparty-figures]")).not.toBeNull(),
    );
    await waitFor(() => expect(screen.getByText("€6,120")).toBeInTheDocument());
    expect(screen.getByText("€13")).toBeInTheDocument();
    expect(screen.getByText("148")).toBeInTheDocument();
    // The top-category figure and the category list both name it.
    expect(screen.getAllByText("Groceries").length).toBe(2);
    // The stored name, as the figures count it, not a word search (#2825, DRL-3).
    const table = container.querySelector("[data-table-search]");
    expect(table?.getAttribute("data-table-counterparty")).toBe("Albert Heijn");
    expect(table?.getAttribute("data-table-search")).toBe("");
    // A withheld month draws a hairline, not a bar of zero.
    const months = container.querySelectorAll("[data-counterparty-months] li");
    expect(months.length).toBe(2);
    expect(months[1]!.getAttribute("title")).toMatch(/withheld/);
  });

  it("withholds a total the server withheld and names the currency", async () => {
    overviewMock.mockResolvedValue({
      ...OVERVIEW,
      paid_total: null,
      received_total: null,
      unconvertible_currencies: ["GBP"],
    });
    const { container } = render(<CounterpartyPage name="Albert Heijn" />);
    await waitFor(() =>
      expect(container.querySelector("[data-counterparty-withheld]")).not.toBeNull(),
    );
    expect(screen.getByText(/GBP has no exchange rate/)).toBeInTheDocument();
    expect(screen.queryByText("€6,120")).toBeNull();
  });

  it("says the figures are all-time, and names the fourth as a name — a majority stands alone", async () => {
    /* Her answer of 21 September 2026: two clocks on one screen need a word. The four figures and
       the twelve months are always everything; they carry it as a micro-label. The fourth figure is
       a name, in row ink: no serif, no tabular figures. 146 of 148 is a clear majority. */
    overviewMock.mockResolvedValue(OVERVIEW);
    const { container } = render(<CounterpartyPage name="Albert Heijn" />);
    await waitFor(() =>
      expect(container.querySelector("[data-figure-plain]")?.textContent).not.toBe("—"),
    );
    expect(container.querySelector("[data-counterparty-scope]")?.textContent).toBe(
      "All transactions",
    );
    const fourth = container.querySelector<HTMLElement>("[data-figure-plain]");
    expect(fourth?.textContent).toBe("Groceries");
    expect(fourth?.className, "a name is not a number").not.toMatch(/\bnum\b/);
    expect(fourth?.className).not.toContain("tabular");
  });

  it("names the top category with its share when no category holds a majority", async () => {
    /* "Boodschappen · 4 van 11" — two counts the server sent, no sum made here. */
    overviewMock.mockResolvedValue({
      ...OVERVIEW,
      transaction_count: 11,
      categories: [
        {
          category_id: "cat_groceries",
          category_name: "Groceries",
          transaction_count: 4,
          amount: -400,
        },
        {
          category_id: "cat_household",
          category_name: "Household",
          transaction_count: 4,
          amount: -300,
        },
        { category_id: null, category_name: null, transaction_count: 3, amount: -30 },
      ],
    });
    const { container } = render(<CounterpartyPage name="Albert Heijn" />);
    await waitFor(() =>
      expect(container.querySelector("[data-figure-plain]")?.textContent).not.toBe("—"),
    );
    expect(container.querySelector("[data-figure-plain]")?.textContent).toBe("Groceries · 4 of 11");
  });
});

describe("the reader's own name heads the page (#1234)", () => {
  it("puts the label in the title and the bank's text in the eyebrow", async () => {
    overviewMock.mockResolvedValue({ ...OVERVIEW, label: "AH on the corner" });
    render(<CounterpartyPage name="Albert Heijn" />);
    await waitFor(() => expect(screen.getByText("AH on the corner")).toBeInTheDocument());
    expect(screen.getByText("Albert Heijn")).toHaveClass("label-micro");
  });
});
