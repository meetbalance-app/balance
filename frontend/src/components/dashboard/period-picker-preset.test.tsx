import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PeriodPickerFlyout } from "./period-picker-flyout";
import { I18nProvider } from "@/lib/i18n/context";

/**
 * "VORIGE MAAND" WHEN THERE IS NO PREVIOUS MONTH.
 *
 * Measured on the day-one instance (oldest booking 28 aug, today 30 aug): the two back-arrows in
 * the month stepper rendered `disabled`, and the preset chip that makes the same journey stayed
 * live. Clicking it shut the popover and changed nothing — `applyPreviousMonth` clamps its target
 * up to the ledger's first month, which is the month already selected.
 *
 * THE TRAP THIS FILE EXISTS TO KEEP OUT is the obvious fix. `canGoPrevMonth` is already a prop
 * and already false in exactly that state, so reusing it looks free — and it is wrong. That flag
 * asks "can the stepper step back from WHERE YOU ARE"; the chip always aims at the month before
 * TODAY. A reader sitting in the ledger's oldest month has `canGoPrevMonth === false` and a
 * previous month full of data to jump to, and reusing the flag would take that button away. So
 * the third case below is the one that matters: it is green under the correct condition and red
 * under the tempting one.
 */

const noop = () => {};

function props(over: Partial<React.ComponentProps<typeof PeriodPickerFlyout>> = {}) {
  return {
    periodMode: "month" as const,
    selectedMonth: "2026-08",
    customFrom: "2026-08-01",
    customTo: "2026-08-30",
    selectedSalaryKey: null,
    activeLabel: "augustus 2026",
    canGoPrevMonth: false,
    canGoNextMonth: false,
    earliestMonth: "2026-08",
    currentMonth: "2026-08",
    earliestDate: "2026-08-28",
    today: "2026-08-30",
    salaryEnabled: false,
    salaryPeriods: undefined,
    salaryIndex: 0,
    setPeriodMode: noop,
    setSelectedMonth: noop,
    setCustomFrom: noop,
    setCustomTo: noop,
    setSelectedSalaryKey: noop,
    applyCurrentMonth: noop,
    applyPreviousMonth: noop,
    applyLastMonths: noop,
    applyThisWeek: noop,
    formatMonthLabel: (v: string) => v,
    shiftMonthValue: (v: string, delta: number) => {
      const [y, m] = v.split("-").map(Number);
      const d = new Date(y!, m! - 1 + delta, 1);
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    },
    ...over,
  };
}

async function openAndFindPreset(over: Parameters<typeof props>[0] = {}) {
  const user = userEvent.setup();
  render(
    <I18nProvider>
      <PeriodPickerFlyout {...props(over)} />
    </I18nProvider>,
  );
  await user.click(screen.getByRole("button", { name: /augustus 2026/i }));
  /* BY TEXT, not by accessible name. The arrow and the chip stopped sharing a name in #873 —
     `period.prevMonth` now reads "One month back" — so a name query no longer matches both. The
     text query stays anyway: it selects the control that HAS the words in it, which is the one
     this file is about, and it does not become wrong the next time a label is rewritten. */
  return { user, chip: (await screen.findByText(/vorige maand|previous month/i)) as HTMLElement };
}

describe("the previous-month preset", () => {
  it("is disabled when the previous month is older than the whole ledger", async () => {
    const { chip } = await openAndFindPreset();
    expect(chip).toBeDisabled();
  });

  it("does not fire when it is disabled", async () => {
    const applyPreviousMonth = vi.fn();
    const { user, chip } = await openAndFindPreset({ applyPreviousMonth });
    await user.click(chip);
    // A dead button that still closes the popover is the behaviour that was measured: the reader
    // sees the panel shut and reads that as "it did something".
    expect(applyPreviousMonth).not.toHaveBeenCalled();
  });

  it("stays live for a reader sitting in the ledger's oldest month", async () => {
    // canGoPrevMonth is false here — the stepper cannot step back from March — but the ledger
    // runs to today, so July 2026 exists and the chip has somewhere to go. This is the case that
    // fails if the fix reuses canGoPrevMonth.
    const { chip } = await openAndFindPreset({
      selectedMonth: "2026-03",
      earliestMonth: "2026-03",
      canGoPrevMonth: false,
    });
    expect(chip).toBeEnabled();
  });

  it("stays live on an install with no transactions at all", async () => {
    // `earliestMonth` is null when the ledger is empty, so nothing is known to be out of range and
    // the button is not taken away on a guess.
    const { chip } = await openAndFindPreset({ earliestMonth: null });
    expect(chip).toBeEnabled();
  });
});
