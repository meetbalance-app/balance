/**
 * The line under the board (#1079, F29; her answer of 20 September 2026).
 *
 * Given the categories the board says spent without an envelope, the line counts them, says what
 * they spent, and routes to exactly their transactions in the month on screen. A month that is not
 * this one is named; a withheld sum keeps the count and drops the amount; nothing outside draws no
 * line at all.
 */
import { renderWithI18n as render, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { formatEur } from "@/lib/utils";

const { envelopesMock } = vi.hoisted(() => ({ envelopesMock: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      budgets: { ...(actual.api.budgets as object), envelopes: envelopesMock },
    },
  };
});

import { BudgetsOutsideLine } from "./budgets-outside-line";

function board(ids: string[], spent: number | null) {
  return {
    month_key: "",
    items: [],
    hidden: [],
    outside_category_ids: ids,
    outside_spent: spent,
  };
}

async function lineIn(container: HTMLElement): Promise<Element> {
  return waitFor(() => {
    const el = container.querySelector("[data-outside-envelopes]");
    if (!el) throw new Error("no line yet");
    return el;
  });
}

beforeEach(() => envelopesMock.mockReset());

describe("the line under the board", () => {
  it("counts the categories without an envelope and what they spent this month", async () => {
    envelopesMock.mockResolvedValue(board(["cat_a", "cat_b", "cat_c", "cat_d"], 312));
    const { container } = render(<BudgetsOutsideLine monthKey={monthKeyOf(installationToday())} />);

    const line = await lineIn(container);
    expect(line.textContent).toBe(
      `4 categories without an envelope · ${formatEur(312, "row")} this month`,
    );
  });

  it("routes to exactly those categories' transactions in the month on screen", async () => {
    envelopesMock.mockResolvedValue(board(["cat_hobby", "cat_gifts"], 70));
    const { container } = render(<BudgetsOutsideLine monthKey="2025-02" />);

    const href = (await lineIn(container)).querySelector("a")?.getAttribute("href") ?? "";
    const url = new URL(href, "http://balance.test");
    expect(url.pathname).toBe("/transactions");
    expect(url.searchParams.get("txn_cats")).toBe("cat_hobby,cat_gifts");
    expect(url.searchParams.get("from")).toBe("2025-02-01");
    expect(url.searchParams.get("to")).toBe("2025-02-28");
    // In the board's scope (#2825, DRL-2), so the list holds and sums what this line counted.
    expect(url.searchParams.get("txn_scope")).toBe("budget");
  });

  it("names a month that is not this one", async () => {
    envelopesMock.mockResolvedValue(board(["cat_hobby"], 40));
    const { container } = render(<BudgetsOutsideLine monthKey="2025-06" />);

    expect((await lineIn(container)).textContent).toBe(
      `1 category without an envelope · ${formatEur(40, "row")} in June`,
    );
  });

  it("keeps the count and drops the amount when the sum is withheld", async () => {
    envelopesMock.mockResolvedValue(board(["cat_hobby", "cat_gifts"], null));
    const { container } = render(<BudgetsOutsideLine monthKey="2025-06" />);

    expect((await lineIn(container)).textContent).toBe("2 categories without an envelope");
  });

  it("draws no line when everything spent reached an envelope", async () => {
    envelopesMock.mockResolvedValue(board([], 0));
    const { container } = render(<BudgetsOutsideLine monthKey="2025-06" />);

    await waitFor(() => expect(envelopesMock).toHaveBeenCalledTimes(1));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container.querySelector("[data-outside-envelopes]")).toBeNull();
    expect(container.textContent).toBe("");
  });
});
