/**
 * audit13 MOB: the phone's spend pulse lays out the server's rows, which hold only the days that
 * carried a charge, as if they were every day: a week column closes only on a Sunday WITH a charge.
 *
 * mobile-dashboard-cards.tsx:342-354 builds the weeks from `days` (the API rows); the desktop card
 * (spend-pulse.tsx) and the phone's own average use `buildWindow`, which puts the empty days back.
 * Two Tuesdays without a charge on the Sunday between them share one cell, and the first is lost.
 */
import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

/** September 2026: the 1st and the 8th are Tuesdays, the 2nd a Wednesday, the 7th a Monday. */
const ROWS = [
  { day: "2026-09-01", total: 40, count: 1 },
  { day: "2026-09-02", total: 15, count: 1 },
  { day: "2026-09-07", total: 22, count: 1 },
  { day: "2026-09-08", total: 25, count: 1 },
];
const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-30", label: "September 2026" };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDailySpend: () => ({ data: { days: ROWS }, isLoading: false, isError: false }),
  };
});

import { SpendPulseCard } from "./mobile-dashboard-cards";

describe("audit13 MOB: the phone's spend pulse draws every day that carried a charge", () => {
  it("keeps Tuesday 1 September beside Tuesday 8 September", () => {
    const { container } = render(<SpendPulseCard period={PERIOD} />);
    const drawn = Array.from(container.querySelectorAll("div[title]"))
      .map((el) => (el.getAttribute("title") ?? "").slice(0, 10))
      .filter(Boolean);
    expect(
      drawn,
      `the server sent four days with spending (1, 2, 7 and 8 September); the phone's grid draws ` +
        `[${drawn.join(", ")}] - the 1st (EUR 40) is drawn over by the 8th, a week later`,
    ).toEqual(expect.arrayContaining(["2026-09-01", "2026-09-02", "2026-09-07", "2026-09-08"]));
  });

  it("puts Monday 7 September in the week after Wednesday 2 September", () => {
    const { container } = render(<SpendPulseCard period={PERIOD} />);
    const columnOf = (day: string) => {
      const cell = container.querySelector(`div[title^="${day}"]`);
      const column = cell?.parentElement;
      return column ? Array.from(column.parentElement!.children).indexOf(column) : -1;
    };
    const wed = columnOf("2026-09-02");
    const mon = columnOf("2026-09-07");
    expect(
      mon,
      `Monday 7 September is drawn in week column ${mon}, the same column as Wednesday 2 September ` +
        `(${wed}): the grid reads it as the Monday BEFORE that Wednesday`,
    ).toBeGreaterThan(wed);
  });
});
