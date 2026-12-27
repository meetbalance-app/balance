/**
 * The line at the top of Budgets for the oldest open month (#409, her ruling of 20 September 2026).
 *
 * Given three open months from the server, the line names the OLDEST, with its year, and counts the
 * rest; it draws no month picker (#273) and, per the owner's ruling of the same day, no
 * *Bekijken* — the close preview left with B3. Given none, it renders nothing at all. Since #2186 it
 * says why the month is still open: Balance closes it by itself, or the reason it cannot.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";

import type { UnclosedMonth } from "@/lib/types";

const { unclosedMock } = vi.hoisted(() => ({ unclosedMock: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      budgets: { ...(actual.api.budgets as object), unclosedMonths: unclosedMock },
    },
  };
});

import { BudgetsOpenMonthLine } from "./budgets-open-month-line";

const THREE: UnclosedMonth[] = [
  { month_key: "2026-06", reason: null, currencies: [] },
  { month_key: "2026-07", reason: null, currencies: [] },
  { month_key: "2026-08", reason: null, currencies: [] },
];

async function theLine(container: HTMLElement): Promise<Element> {
  return waitFor(() => {
    const el = container.querySelector("[data-open-month-line]");
    if (!el) throw new Error("no line yet");
    return el;
  });
}

beforeEach(() => unclosedMock.mockReset());

describe("the open-month line", () => {
  it("names the oldest open month and counts the rest", async () => {
    unclosedMock.mockResolvedValue(THREE);
    const { container } = render(<BudgetsOpenMonthLine />);

    const line = await waitFor(() => {
      const el = container.querySelector("[data-open-month-line]");
      if (!el) throw new Error("no line yet");
      return el;
    });
    expect(line.getAttribute("data-open-month-line")).toBe("2026-06");
    expect(line.textContent).toBe(
      "June 2026 is still open · Balance closes it by itself · and 2 more months",
    );
    // No picker, no preview: nothing on the line can be operated.
    expect(container.querySelector("button, select, a, input")).toBeNull();
    expect(screen.queryByText(/July|August/)).toBeNull();
  });

  it("leaves out the rest-clause when the month is alone", async () => {
    unclosedMock.mockResolvedValue([THREE[1]]);
    const { container } = render(<BudgetsOpenMonthLine />);

    await waitFor(() => expect(container.querySelector("[data-open-month-line]")).not.toBeNull());
    expect(container.textContent).toBe("July 2026 is still open · Balance closes it by itself");
  });

  it("names the year, so a backlog from an earlier year is not read as this one", async () => {
    unclosedMock.mockResolvedValue([{ month_key: "2024-10", reason: null, currencies: [] }]);
    const { container } = render(<BudgetsOpenMonthLine />);

    expect((await theLine(container)).textContent).toMatch(/^October 2024 is still open/);
  });

  it("names the currencies a month waits on for a rate", async () => {
    unclosedMock.mockResolvedValue([
      { month_key: "2026-09", reason: "no_rate", currencies: ["AED", "THB"] },
      { month_key: "2026-10", reason: null, currencies: [] },
    ]);
    const { container } = render(<BudgetsOpenMonthLine />);

    const line = await theLine(container);
    expect(line.getAttribute("data-open-month-reason")).toBe("no_rate");
    expect(line.textContent).toBe(
      "September 2026 is still open · no exchange rate for AED, THB yet; Balance closes it by " +
        "itself once there is one · and 1 more month",
    );
  });

  it("says no copy could be made, and that Balance tries again", async () => {
    unclosedMock.mockResolvedValue([{ month_key: "2026-09", reason: "no_backup", currencies: [] }]);
    const { container } = render(<BudgetsOpenMonthLine />);

    expect((await theLine(container)).textContent).toBe(
      "September 2026 is still open · no copy of your data could be made, so Balance tries again " +
        "at its next start",
    );
  });

  it("calls a close that left rows open a fault to report", async () => {
    unclosedMock.mockResolvedValue([{ month_key: "2026-09", reason: "left_open", currencies: [] }]);
    const { container } = render(<BudgetsOpenMonthLine />);

    expect((await theLine(container)).textContent).toBe(
      "September 2026 is still open · a fault in Balance kept it open; please report it",
    );
    expect(container.querySelector("button, select, a, input")).toBeNull();
  });

  it("says Balance closes a month whose plan is not recorded yet by itself", async () => {
    unclosedMock.mockResolvedValue([
      { month_key: "2026-09", reason: "not_recorded", currencies: [] },
    ]);
    const { container } = render(<BudgetsOpenMonthLine />);

    expect((await theLine(container)).textContent).toBe(
      "September 2026 is still open · Balance closes it by itself",
    );
  });

  it("renders nothing when no past month is open", async () => {
    unclosedMock.mockResolvedValue([]);
    const { container } = render(<BudgetsOpenMonthLine />);

    await waitFor(() => expect(unclosedMock).toHaveBeenCalledTimes(1));
    expect(container.querySelector("[data-open-month-line]")).toBeNull();
    expect(container.textContent).toBe("");
  });
});
