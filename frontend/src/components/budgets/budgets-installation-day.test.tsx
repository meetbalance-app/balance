/**
 * The Budgets screen stands in the installation's month, not the browser's (#2108, item 1).
 *
 * The browser's clock is pinned on 31 October 2026 at 23:30 and the installation's day is
 * 1 November: a reader in a zone west of the installation, around midnight at the turn of a month.
 * The running month is November on the server, so it is November here too: the month the screen
 * opens on, its day count, the way back to it, the line under the board and the pill clause.
 */
import { renderHook } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import { I18nProvider } from "@/lib/i18n/context";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

vi.mock("@/lib/dates", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  installationToday: () => new Date(2026, 10, 1),
  todayIso: () => "2026-11-01",
}));

vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useBudgetEnvelopes: vi.fn(),
}));

vi.mock("@/components/budgets/budgets-assign-bar", () => ({
  BudgetsAssignBar: () => <div data-testid="the-assign-bar" />,
}));
vi.mock("@/components/budgets/budgets-list", () => ({
  BudgetsList: () => <div data-testid="the-list" />,
}));

import * as useApi from "@/hooks/use-api";
import { BudgetsHeader } from "./budgets-header";
import { BudgetsOutsideLine } from "./budgets-outside-line";
import { BudgetsScreen } from "./budgets-screen";
import { useWorksThrough } from "./budgets-works-through";

function boardWith(over: Record<string, unknown> = {}) {
  vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
    data: {
      month_key: "",
      items: [],
      hidden: [],
      first_month: null,
      total_spent: 0,
      outside_category_ids: [],
      outside_spent: null,
      ...over,
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 31, 23, 30));
  answerFetches({
    "/api/v1/budgets/envelopes/unclosed-months": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
  });
  boardWith();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the Budgets screen at the turn of the installation's month", () => {
  it("opens on the installation's month and counts its day", () => {
    const { container } = render(<BudgetsScreen />);

    expect(vi.mocked(useApi.useBudgetEnvelopes)).toHaveBeenCalledWith("2026-11");
    const kicker = container.querySelector(".label-micro")?.textContent ?? "";
    expect(kicker).toMatch(/^November 2026 · new month · /);
  });

  it("counts the installation's day of its month once something is spent", () => {
    boardWith({ total_spent: 5 });
    const { container } = render(<BudgetsScreen />);

    const kicker = container.querySelector(".label-micro")?.textContent ?? "";
    expect(kicker).toMatch(/^November 2026 · day 1 of 30 · /);
  });

  it("pages back to the installation's running month", async () => {
    const user = userEvent.setup();
    const onMonthChange = vi.fn();
    render(
      <BudgetsHeader
        monthKey="2026-08"
        onMonthChange={onMonthChange}
        standing={{ state: "past" }}
        envelopeCount={3}
        firstMonth={null}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Back to November" }));

    expect(onMonthChange).toHaveBeenCalledWith("2026-11");
  });

  it("says this month under the installation's running month", () => {
    boardWith({ outside_category_ids: ["cat_a"], outside_spent: 40 });
    const { container } = render(<BudgetsOutsideLine monthKey="2026-11" />);

    const line = container.querySelector("[data-outside-envelopes]")?.textContent ?? "";
    expect(line).toMatch(/this month$/);
    expect(line).not.toContain("November");
  });

  it("tells a change to the browser's month that it works through the months after it", () => {
    const { result } = renderHook(() => useWorksThrough("2026-10"), { wrapper: I18nProvider });

    expect(result.current("Moved", 50)).toBe(
      "Moved · every month from November on has been recalculated",
    );
  });
});
