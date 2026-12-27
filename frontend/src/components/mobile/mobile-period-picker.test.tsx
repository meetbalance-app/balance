/**
 * "This month" follows the clock instead of the month it was chosen in (#529).
 *
 * The button stored `{mode:"month", year, month}` — the month resolved once, at the moment of the
 * tap — so a reader who picked it in August still saw August in September, under a label that said
 * This month. `resolvePeriod` has always followed the clock for this key; only the button pinned
 * it.
 *
 * Measured with a fixed clock advanced across a month boundary, because that is the one condition
 * under which the two behaviours differ at all.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { renderWithI18n, screen, fireEvent } from "@/test/render";

import {
  MobilePeriodPill,
  resolvePeriod,
  defaultPeriod,
  type PeriodSel,
} from "./mobile-period-picker";

const t = (k: string) => k;

afterEach(() => vi.useRealTimers());

function at(iso: string, sel: PeriodSel) {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(iso));
  return resolvePeriod(sel, t);
}

describe("choosing This month", () => {
  it("hands the parent a preset, not the month it was tapped in", () => {
    // THE ASSERTION THAT MEASURES THE FIX. `resolvePeriod` has always followed the clock for this
    // key, so a test of the resolver alone is green on both sides of the change and proves
    // nothing — the pinning happened in what the button STORED.
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-20T10:00:00"));
    const onChange = vi.fn();
    renderWithI18n(
      <MobilePeriodPill sel={{ mode: "month", year: 2026, month: 6 }} onChange={onChange} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /juli|july|2026/i }));
    fireEvent.click(screen.getByText("This month"));
    expect(onChange).toHaveBeenCalledWith({ mode: "preset", key: "this_month" });
  });

  it("resolves to a different month once the month changes", () => {
    const sel: PeriodSel = { mode: "preset", key: "this_month" };
    const august = at("2026-08-20T10:00:00", sel);
    const september = at("2026-09-03T10:00:00", sel);
    expect(august.from_date).toBe("2026-08-01");
    expect(september.from_date).toBe("2026-09-01");
    /* THIS LINE USED TO READ `"2026-09-30"`, AND IT WAS GREEN, AND IT WAS WRONG — rewritten
       30 August 2026 rather than deleted, because what it pinned is the defect and the record of
       that is worth more than a clean file.
       At a clock of 3 September it asserted a window running to the 30th: 28 of the 31 days had
       not happened. Every per-period figure on the phone was then divided by, compared against or
       drawn across three weeks of future, and the desktop — which has always capped the current
       month at today — showed different numbers for the same named month. Month-to-date is the
       one definition; a test that fixed the other one in place is how it survived. */
    expect(september.to_date).toBe("2026-09-03");
  });

  it("does not cap a month that is already over", () => {
    // The other side of the cap, so "always end at today" cannot creep in: a closed month is
    // complete, and truncating it would silently shorten every historical comparison.
    const sel: PeriodSel = { mode: "month", year: 2026, month: 7 };
    const resolved = at("2026-09-03T10:00:00", sel);
    expect(resolved.from_date).toBe("2026-08-01");
    expect(resolved.to_date).toBe("2026-08-31");
  });

  it("caps the month stepper's current month at today too", () => {
    // The stepper and the preset are two ways to ask for the same month; they must answer alike.
    const stepper = at("2026-09-03T10:00:00", { mode: "month", year: 2026, month: 8 });
    const preset = at("2026-09-03T10:00:00", { mode: "preset", key: "this_month" });
    expect(stepper.to_date).toBe("2026-09-03");
    expect(stepper.to_date).toBe(preset.to_date);
    expect(stepper.from_date).toBe(preset.from_date);
  });

  it("still pins a month the reader chose deliberately", () => {
    // The other half: picking August from the month stepper must keep showing August.
    const sel: PeriodSel = { mode: "month", year: 2026, month: 7 };
    expect(at("2026-09-03T10:00:00", sel).from_date).toBe("2026-08-01");
  });

  it("leaves the same shape in defaultPeriod, which is evaluated on mount", () => {
    // Recorded rather than changed: the default is a pinned month too, and it is resolved once
    // when the screen mounts. It only diverges in a session left open across midnight on the last
    // day of a month, which is a different question from the one this issue asks.
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-20T10:00:00"));
    expect(defaultPeriod()).toEqual({ mode: "month", year: 2026, month: 7 });
  });
});
