/**
 * The period picker's range stepper — «/‹/›/» in Periode mode — measured on the hook and its
 * flyout themselves.
 *
 * These cases went through the Reports page, which carried the picker in its head. Insights
 * replaced that page (the designer's brief of 25 September 2026) and the page's tests went with it;
 * the hook and the flyout did not — /transactions carries both — so the stepping those tests
 * pinned is pinned here, against the pair alone: the range the hook resolves to, and the flyout as
 * the only control on the screen.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("@/hooks/use-api", () => ({
  useTransactionsDateRange: vi.fn(() => ({
    data: { earliest: "2024-01-15", latest: "2026-05-15" },
  })),
  useSystemConfig: vi.fn(() => ({ data: { salary_cycle_enabled: false } })),
  useSalaryPeriods: vi.fn(() => ({ data: [] })),
}));

import { PeriodPickerFlyout } from "@/components/dashboard/period-picker-flyout";
import { usePeriodPicker } from "./use-period-picker";

/** A screen reduced to its picker: the range it resolves to, and the flyout that moves it. */
function Picker() {
  const { filter, pickerProps } = usePeriodPicker();
  return (
    <>
      <output data-testid="range" data-from={filter.from_date} data-to={filter.to_date} />
      <PeriodPickerFlyout {...pickerProps} />
    </>
  );
}

/** The `{ from_date, to_date }` the picker resolves to now. */
function range() {
  const { from, to } = screen.getByTestId("range").dataset;
  return { from_date: from, to_date: to };
}

/** Open the period-picker flyout (its trigger is the only aria-haspopup button). */
function openPicker() {
  fireEvent.click(document.querySelector<HTMLElement>('[aria-haspopup="true"]')!);
}

describe("the period picker's range stepper", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });

  afterAll(() => {
    vi.useRealTimers();
  });

  it("defaults to the current year to date (Periode mode)", () => {
    render(<Picker />);
    expect(range()).toEqual({ from_date: "2026-01-01", to_date: "2026-05-15" });
  });

  it("opens in Periode mode with the «/‹/›/» stepper over the from/to fields", () => {
    render(<Picker />);
    openPicker();
    // The range stepper + the from/to fields are both present; it is NOT month mode.
    expect(screen.getByLabelText("Previous period")).toBeInTheDocument();
    expect(screen.getByLabelText("Next period")).toBeInTheDocument();
    expect(screen.getByLabelText("Previous year")).toBeInTheDocument();
    expect(screen.getByLabelText("Next year")).toBeInTheDocument();
    expect(screen.getByLabelText("Range start date")).toBeInTheDocument();
    expect(screen.queryByLabelText("Select month")).not.toBeInTheDocument();
  });

  it("‹ on this-year-to-date jumps to the previous full calendar year", () => {
    render(<Picker />);
    openPicker();
    fireEvent.click(screen.getByLabelText("Previous period"));
    // Viewing 2026 so far → the whole previous year.
    expect(range()).toEqual({ from_date: "2025-01-01", to_date: "2025-12-31" });
  });

  it("« on a year-shaped window also goes to the previous year (single == double)", () => {
    render(<Picker />);
    openPicker();
    fireEvent.click(screen.getByLabelText("Previous year"));
    expect(range()).toEqual({ from_date: "2025-01-01", to_date: "2025-12-31" });
  });

  it("› back into the current year re-caps it at today (never a future Dec 31)", () => {
    render(<Picker />);
    openPicker();
    fireEvent.click(screen.getByLabelText("Previous period")); // → full 2025
    fireEvent.click(screen.getByLabelText("Next period")); // → back to 2026, capped at today
    expect(range()).toEqual({ from_date: "2026-01-01", to_date: "2026-05-15" });
  });

  it("« steps a shorter period back one year (year-over-year)", () => {
    render(<Picker />);
    openPicker();
    // Pick a 3-month window (ends today), then jump a year back with «.
    fireEvent.click(screen.getByRole("button", { name: "3M" }));
    openPicker();
    fireEvent.click(screen.getByLabelText("Previous year"));
    expect(range()).toEqual({ from_date: "2025-03-01", to_date: "2025-05-15" });
  });

  it("‹ on a non-month-aligned window shifts it by its exact day length", () => {
    render(<Picker />);
    openPicker();
    // "Last 3 months" ends today (mid-month) → not calendar-aligned → day-length shift.
    fireEvent.click(screen.getByRole("button", { name: "3M" }));
    openPicker();
    fireEvent.click(screen.getByLabelText("Previous period"));
    expect(range()).toEqual({ from_date: "2025-12-15", to_date: "2026-02-28" });
  });

  it("disables forward stepping while the period already reaches today", () => {
    render(<Picker />);
    openPicker();
    // The current year runs to Dec 31 (past today) — you can't scroll into the future.
    expect(screen.getByLabelText("Next period")).toBeDisabled();
    expect(screen.getByLabelText("Next year")).toBeDisabled();
    // …but you can still scroll back.
    expect(screen.getByLabelText("Previous period")).not.toBeDisabled();
  });
});
