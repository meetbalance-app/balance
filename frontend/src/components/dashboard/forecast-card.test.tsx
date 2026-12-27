/**
 * The time axis names its two ends and nothing else (23 August, her ruling).
 *
 * The axis carried three labels for two ends: the month's first day, the last day, and a "today"
 * that was positioned at elapsed/total along the line. Around the 20th that word slides over the
 * end-of-month label — every month, in exactly the days the forecast is read most.
 *
 * Nothing is lost by removing it. That the dot is today is already said three times over: the
 * solid line STOPS there, the dashed line BEGINS there, and the dot sits on that point. What was
 * explicitly not done — shrink it, let it dodge, show it only before the 20th — removes the
 * collision and keeps the surplus.
 *
 * The clock is fixed at the 27th, which is inside the window where the two labels collided.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { MonthForecast } from "@/lib/types";
import { NOT_MEASURED } from "@/lib/utils";

const forecast = { current: null as MonthForecast | null };

vi.mock("@/hooks/use-api", () => ({
  useForecast: () => ({
    data: forecast.current,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: Date.now(),
  }),
}));

import { ForecastCard } from "./forecast-card";

function monthForecast(): MonthForecast {
  return {
    base_currency: "EUR",
    month: "2026-08",
    days_total: 31,
    days_elapsed: 27,
    actual_income: 3200,
    actual_expenses: 2100,
    actual_net: 1100,
    baseline_income: 3200,
    baseline_expenses: 2400,
    based_on_months: 6,
    projected_income: 3200,
    projected_expenses: 2400,
    projected_net: 800,
    current_net_worth: 48000,
    projected_net_worth: 48800,
    current_balance: 5200,
    projected_balance: 4900,
    remaining_days: 4,
    remaining_fraction: 4 / 31,
    expected_income_remaining: 0,
    expected_expenses_remaining: 300,
    expected_net_remaining: -300,
    confidence_score: 0.8,
    confidence_level: "high",
    confidence_factors: [],
    // The axis only exists with a trend to draw it under: `daily_actuals` is the endpoint's
    // "sparkline for elapsed days", one row per day gone.
    daily_actuals: Array.from({ length: 27 }, (_, i) => ({
      date: `2026-08-${String(i + 1).padStart(2, "0")}`,
      income: i === 0 ? 3200 : 0,
      expenses: 78,
      net: i === 0 ? 3122 : -78,
    })),
    upcoming_recurring: [],
    salary_expected_date: null,
  } as MonthForecast;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-08-27T10:00:00"));
  forecast.current = monthForecast();
});
afterEach(() => vi.useRealTimers());

describe("the forecast's time axis", () => {
  it("names the first and the last day of the month", () => {
    renderWithI18n(<ForecastCard />);
    expect(screen.getByText("1 Aug")).toBeInTheDocument();
    expect(screen.getByText("31 Aug")).toBeInTheDocument();
  });

  it("does not name today a fourth time", () => {
    // The word, in any of the twenty-two languages it had, is gone from the axis. Asserted by
    // its absence from the whole card rather than from one row: a label that moved somewhere
    // else on the card would still be the surplus this removes.
    renderWithI18n(<ForecastCard />);
    expect(screen.queryByText(/^today$/i)).toBeNull();
  });
});

describe("what the card states on thin history (#763)", () => {
  function earlyMonth(): MonthForecast {
    // Three days into a 30-day month: the line may cover a tenth of the axis, not two thirds.
    return {
      ...monthForecast(),
      month: "2026-09",
      days_total: 30,
      days_elapsed: 3,
      daily_actuals: [1, 2, 3].map((day) => ({
        date: `2026-09-0${day}`,
        income: 0,
        expenses: 40,
        net: -40,
      })),
    } as MonthForecast;
  }

  it("puts today on its own day, so what happened is as long as the month gone by", () => {
    vi.setSystemTime(new Date("2026-09-03T10:00:00"));
    forecast.current = earlyMonth();
    const { container } = renderWithI18n(<ForecastCard />);
    const today = container.querySelector("circle");
    expect(today, "the card drew no line to measure").not.toBeNull();
    // Day 3 of 30 on a 300-wide axis: (3 - 1) / (30 - 1) * 300 = 20.7. Spread by index, it sat at
    // two thirds of the width (200).
    expect(Number(today?.getAttribute("cx"))).toBeCloseTo(20.7, 0);
  });

  it("states no confidence while one month is all there is", () => {
    forecast.current = {
      ...monthForecast(),
      based_on_months: 1,
      confidence_score: null,
      confidence_level: "unmeasured",
    } as MonthForecast;
    const { container } = renderWithI18n(<ForecastCard />);
    // No cone: the band is the confidence drawn, and there is none to draw.
    expect(container.querySelector('path[fill-opacity="0.12"]')).toBeNull();
    // No confidence word, no confidence bars, no figure panel: the savings rate keeps its own
    // percentage, which is a measured figure, so the assertion names the confidence and only it.
    expect(container.textContent?.toLowerCase()).not.toContain("confidence");
    expect(container.querySelector('[aria-controls="figure-panel-confidence"]')).toBeNull();
  });
});

/* A SAVINGS RATE WITHOUT AN INCOME IS NOT 0% (#1719). With no expected income, or a figure that is
   not a number, the rate cannot be measured, and the card printed "0%" as if nothing were saved. */
describe("the forecast's savings rate", () => {
  it.each([0, Number.NaN])("is a dash when the expected income is %s", (income) => {
    forecast.current = { ...monthForecast(), projected_income: income } as MonthForecast;
    renderWithI18n(<ForecastCard />);
    const line = screen.getByText(/savings rate/i);
    expect(line.textContent).toMatch(/savings rate —/);
    expect(line.textContent).not.toMatch(/0\s?%/);
  });

  it("is the share saved when there is an income", () => {
    renderWithI18n(<ForecastCard />);
    expect(screen.getByText(/savings rate/i).textContent).toMatch(/savings rate 25\s?%/);
  });
});

describe("a withheld figure in the forecast (#1850)", () => {
  it("is a dash in the savings rate when the projected result is withheld", () => {
    forecast.current = { ...monthForecast(), projected_net: null };
    renderWithI18n(<ForecastCard />);
    expect(screen.getByText(/savings rate/i).textContent).toMatch(/savings rate —/);
  });

  it("puts no sign on an amount still to come that is withheld", () => {
    forecast.current = {
      ...monthForecast(),
      expected_income_remaining: null,
      expected_expenses_remaining: null,
    };
    renderWithI18n(<ForecastCard />);
    fireEvent.focus(screen.getByRole("button", { name: "confidence" }));
    for (const label of ["+ Income (remaining)", "− Expenses (remaining)"])
      expect(screen.getByText(label).nextElementSibling?.textContent).toBe(NOT_MEASURED);
  });

  it("draws no line through a day whose net is withheld", () => {
    const month = monthForecast();
    forecast.current = {
      ...month,
      daily_actuals: month.daily_actuals.map((d, i) => (i === 3 ? { ...d, net: null } : d)),
    };
    const { container } = renderWithI18n(<ForecastCard />);
    expect(container.querySelector('circle[r="2.5"]')).toBeNull();
  });
});
