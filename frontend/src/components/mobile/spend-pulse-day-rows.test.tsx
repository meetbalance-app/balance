/**
 * Each day letter of the phone's Uitgavenpatroon stands on its own day's row (#1684).
 *
 * THE DEFECT. The letter column carried `pt-[18px]`, room for a header row the card does not have:
 * the week columns beside it start at the top. Eighteen pixels on a 22-pixel row pitch put each
 * letter almost a whole row low, so Wednesday 23 September stood beside the "T" of Tuesday.
 *
 * jsdom has no layout, so this reads the classes that decide where a row lands: the same pitch
 * (cell height and gap) on both sides, and no vertical offset on the letter column that the week
 * column does not carry as well. Then the day itself: the cell for a Wednesday sits at the index of
 * the "W".
 */
import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

/** A Monday, a Tuesday and a Wednesday of one week. */
const ROWS = [
  { day: "2026-09-21", total: 12, count: 1 },
  { day: "2026-09-22", total: 30, count: 2 },
  { day: "2026-09-23", total: 18, count: 1 },
];
const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-25", label: "September 2026" };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDailySpend: () => ({ data: { days: ROWS }, isLoading: false, isError: false }),
  };
});

import { SpendPulseCard } from "./mobile-dashboard-cards";

/** The classes on `el` that move its children up or down. */
function verticalOffsets(el: Element): string[] {
  return Array.from(el.classList).filter((c) => /^-?(p|pt|py|m|mt|my|top|translate-y)-/.test(c));
}

/** The classes that set the row pitch: a row's height and the gap between rows. */
function pitch(column: Element): string[] {
  const row = column.firstElementChild!;
  return [
    ...Array.from(column.classList).filter((c) => c.startsWith("gap-")),
    ...Array.from(row.classList).filter((c) => c.startsWith("h-")),
  ];
}

describe("the phone's spending pattern (#1684)", () => {
  it("sets every day letter on the row of its own day", () => {
    const { container } = render(<SpendPulseCard period={PERIOD} />);
    const letters = en.mobile.dowShort.split(",");

    const wednesday = container.querySelector<HTMLElement>('[title^="2026-09-23"]');
    expect(wednesday, "the Wednesday cell is drawn").not.toBeNull();
    const week = wednesday!.parentElement!;
    const scroller = week.parentElement!;
    const row = scroller.parentElement!;
    const letterColumn = row.firstElementChild!;
    expect(
      Array.from(letterColumn.children).map((c) => c.textContent),
      "the first child of the row is the letter column",
    ).toEqual(letters);

    // The same pitch on both sides, or the letters drift a little further off every row.
    expect(pitch(letterColumn)).toEqual(pitch(week));
    expect(week.children).toHaveLength(letters.length);

    // No offset on the letter column that the week column does not have too.
    expect(verticalOffsets(letterColumn)).toEqual([
      ...verticalOffsets(scroller),
      ...verticalOffsets(week),
    ]);

    // And the day itself: Wednesday's cell sits at the index of the "W".
    const index = Array.from(week.children).indexOf(wednesday!);
    expect(index).toBe(2);
    expect(letterColumn.children[index]!.textContent).toBe(letters[2]);
  });
});
