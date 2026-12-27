/**
 * The palette finds counterparties, savings goals, assets and transactions (#1077, F20).
 *
 * Her answer of 20 September 2026: the palette finds transactions by counterparty and by amount.
 * Which rows a query finds is `usePaletteTransactions`, tested beside it; this is the palette's
 * half. The rows are asked for once the typing settles, each kind comes under its own heading and
 * opens its own place, the arrow keys reach them like any other row, and an empty box offers none
 * of them.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ManualAsset, SavingsGoal, TransactionRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

const push = vi.fn();
const asked = vi.hoisted(() => ({ queries: [] as string[] }));

// The palette reads the deployment for its help pages (#2874); this file's reader is self-hosted.
vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({ data: undefined }),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
}));

vi.mock("next-themes", () => ({
  useTheme: () => ({ setTheme: vi.fn(), resolvedTheme: "light" }),
}));

vi.mock("@/hooks/use-api", () => ({
  useAccounts: () => ({ data: [] }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (id: string) => id,
  useTriggerSync: () => ({ mutate: vi.fn() }),
  useSavingsGoals: () => ({ data: GOALS }),
  useManualAssets: () => ({ data: ASSETS }),
  usePaletteTransactions: (query: string) => {
    asked.queries.push(query);
    return { data: query.length >= 2 ? FOUND : undefined };
  },
}));

vi.mock("@/components/dashboard/transaction-detail-drawer", () => ({
  TransactionDetailDrawer: ({ transaction }: { transaction: TransactionRead | null }) => (
    <div data-testid="drawer">{transaction?.id}</div>
  ),
}));

import { CommandPalette } from "./command-palette";

function row(partial: Partial<TransactionRead>): TransactionRead {
  return {
    id: "t",
    account_id: "acc1",
    booking_date: "2026-09-10",
    value_date: null,
    amount: -10,
    currency: "EUR",
    counterparty_name: null,
    counterparty_iban: null,
    description: null,
    category_id: null,
    is_internal_transfer: false,
    tags: null,
    ...partial,
  } as TransactionRead;
}

/* One payee under two spellings, a row found by its description only, and a move between own
   accounts: one counterparty is offered, and every row is offered as a row. */
const FOUND: TransactionRead[] = [
  row({ id: "t1", amount: -42.15, counterparty_name: "ALBERT HEIJN 1308" }),
  row({ id: "t2", amount: -3.1, counterparty_name: "Albert Heijn 1308" }),
  row({ id: "t3", amount: -19.99, counterparty_name: "BOL.COM", description: "albert order" }),
  row({ id: "t4", amount: -500, counterparty_name: "Albert savings", is_internal_transfer: true }),
];
const GOALS = [{ account_id: "acc_sav", name: "Holiday fund" }] as SavingsGoal[];
const ASSETS = [{ id: "as1", name: "House on the canal" }] as ManualAsset[];

function openPalette() {
  render(<CommandPalette />);
  fireEvent(window, new CustomEvent("kb:openPalette"));
}

function type(value: string) {
  fireEvent.change(screen.getByRole("combobox", { hidden: true }), { target: { value } });
}

/** The row showing this amount, found by the figure at its right edge. */
async function rowWith(amount: number) {
  const figure = await screen.findByText(formatEur(amount, "exact", "EUR", true));
  return figure.closest("[role='option']") as HTMLElement;
}

beforeEach(() => {
  asked.queries = [];
});

describe("the palette finds what the list holds (#1077, F20)", () => {
  it("asks the server once the typing settles, not on every keystroke", async () => {
    openPalette();
    type("albert");
    expect(asked.queries.at(-1)).toBe("");
    await rowWith(-42.15);
    expect(asked.queries.at(-1)).toBe("albert");
  });

  it("opens a row it found in the list's own drawer, and closes", async () => {
    openPalette();
    type("albert");
    fireEvent.click(await rowWith(-42.15));
    expect(screen.getByTestId("drawer")).toHaveTextContent("t1");
    expect(screen.queryByRole("combobox", { hidden: true })).toBeNull();
  });

  it("reaches a found row with the arrow keys, like every other row", async () => {
    openPalette();
    type("albert");
    const index = Number((await rowWith(-42.15)).getAttribute("data-index"));
    const input = screen.getByRole("combobox", { hidden: true });
    for (let step = 0; step < index; step += 1) fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("drawer")).toHaveTextContent("t1");
  });

  it("offers each payee once, and opens its page", async () => {
    openPalette();
    type("albert");
    const payee = await screen.findByRole("option", { name: "ALBERT HEIJN 1308" });
    // The second spelling, the row found by its description, and the move between own accounts.
    expect(screen.queryByRole("option", { name: "Albert Heijn 1308" })).toBeNull();
    expect(screen.queryByRole("option", { name: "BOL.COM" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Albert savings" })).toBeNull();
    fireEvent.click(payee);
    expect(push).toHaveBeenCalledWith("/counterparty/ALBERT%20HEIJN%201308");
  });

  it("opens a savings goal in the accounts panel where the header takes it", async () => {
    const take = (event: Event) => event.preventDefault();
    window.addEventListener("kb:openAccounts", take);
    try {
      openPalette();
      type("holiday");
      fireEvent.click(await screen.findByRole("option", { name: "Holiday fund" }));
      expect(push).not.toHaveBeenCalled();
      expect(screen.queryByRole("combobox", { hidden: true })).toBeNull();
    } finally {
      window.removeEventListener("kb:openAccounts", take);
    }
  });

  it("goes to the dashboard for a goal where no header takes it", async () => {
    openPalette();
    type("holiday");
    fireEvent.click(await screen.findByRole("option", { name: "Holiday fund" }));
    expect(push).toHaveBeenCalledWith("/");
  });

  it("opens an asset where it is kept, in Settings", async () => {
    openPalette();
    type("house");
    fireEvent.click(await screen.findByRole("option", { name: "House on the canal" }));
    expect(push).toHaveBeenCalledWith("/settings/assets");
  });

  it("offers none of them with an empty box", () => {
    openPalette();
    expect(screen.queryByRole("option", { name: "Holiday fund" })).toBeNull();
    expect(screen.queryByRole("option", { name: "House on the canal" })).toBeNull();
    expect(screen.queryByText(formatEur(-42.15, "exact", "EUR", true))).toBeNull();
  });
});
