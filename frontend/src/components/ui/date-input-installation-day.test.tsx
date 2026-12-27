/**
 * The date pickers open on, and mark, the installation's day, not the browser's (#2118, item 2).
 *
 * The browser's clock is pinned on 31 December 2025 at 23:30 and the installation's day is
 * 1 January 2026: a reader in a zone west of the installation, around midnight at the turn of a
 * year. The picker opens on January 2026 and marks its first, its month and its year as today's.
 */
import userEvent from "@testing-library/user-event";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import { DateInput } from "./date-input";
import { DateRangeInput } from "./date-range-input";

vi.mock("@/lib/dates", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  installationToday: () => new Date(2026, 0, 1),
  todayIso: () => "2026-01-01",
}));

/** The mark a day, a month or a year carries when it is today's. */
const TODAY_MARK = "text-accent";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2025, 11, 31, 23, 30));
});

afterEach(() => {
  vi.useRealTimers();
});

async function openPicker(label: string) {
  await userEvent.setup().click(screen.getByRole("button", { name: label }));
  return within(screen.getByRole("dialog", { name: label }));
}

describe("the day picker at the turn of the installation's year", () => {
  it("opens on January 2026 with the first marked as today", async () => {
    render(<DateInput value="" onChange={vi.fn()} aria-label="Date" />);
    const picker = await openPicker("Date");

    expect(picker.getByRole("button", { name: "January" })).toBeInTheDocument();
    expect(picker.getByRole("button", { name: "2026" })).toBeInTheDocument();
    expect(picker.getByRole("button", { name: "1" })).toHaveClass(TODAY_MARK);
    expect(picker.getByRole("button", { name: "31" })).not.toHaveClass(TODAY_MARK);
  });

  it("marks January in the month chooser", async () => {
    render(<DateInput value="" onChange={vi.fn()} aria-label="Date" />);
    const picker = await openPicker("Date");

    await userEvent.setup().click(picker.getByRole("button", { name: "January" }));
    expect(picker.getByRole("button", { name: "January" })).toHaveClass(TODAY_MARK);
    expect(picker.getByRole("button", { name: "December" })).not.toHaveClass(TODAY_MARK);
  });

  it("marks 2026 in the year chooser", async () => {
    // A date in another year, so the year chooser's own selection is not the current year.
    render(<DateInput value="2024-06-15" onChange={vi.fn()} aria-label="Date" />);
    const picker = await openPicker("Date");

    await userEvent.setup().click(picker.getByRole("button", { name: "2024" }));
    expect(picker.getByRole("button", { name: "2026" })).toHaveClass(TODAY_MARK);
    expect(picker.getByRole("button", { name: "2025" })).not.toHaveClass(TODAY_MARK);
  });
});

describe("the month picker at the turn of the installation's year", () => {
  it("sizes its slot for 2026 and opens on 2026 with January marked", async () => {
    render(<DateInput mode="month" value="" onChange={vi.fn()} aria-label="Month" />);
    expect(screen.getByText("January 2026")).toBeInTheDocument();
    expect(screen.queryByText("January 2025")).toBeNull();

    const picker = await openPicker("Month");
    expect(picker.getByRole("button", { name: "2026" })).toBeInTheDocument();
    expect(picker.getByRole("button", { name: "January" })).toHaveClass(TODAY_MARK);
    expect(picker.getByRole("button", { name: "December" })).not.toHaveClass(TODAY_MARK);
  });
});

describe("the range picker at the turn of the installation's year", () => {
  it("marks the installation's first of January as today, not the browser's 31 December", async () => {
    render(
      <DateRangeInput
        value={{ from: "2025-12-10", to: "2025-12-12" }}
        onChange={vi.fn()}
        min="2025-12-01"
        max="2026-01-01"
        aria-label="Range"
      />,
    );
    const picker = await openPicker("Range");
    expect(picker.getByRole("button", { name: "31" })).not.toHaveClass(TODAY_MARK);

    await userEvent.setup().click(picker.getByRole("button", { name: "Next" }));
    expect(picker.getByRole("button", { name: "1" })).toHaveClass(TODAY_MARK);
  });
});
