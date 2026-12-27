/**
 * The salary cycle's running month starts from the installation's day, not the browser's (#2108,
 * item 1).
 *
 * The browser's clock is pinned on 31 October 2026 at 23:30 and the installation's day is
 * 1 November, the anchor day: the cycle running on the server is November's, so the panel says
 * November's.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import * as useApi from "@/hooks/use-api";
import { formatDate } from "@/lib/utils";
import { SalaryCycleSection } from "./salary-cycle";

vi.mock("@/lib/dates", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  installationToday: () => new Date(2026, 10, 1),
  todayIso: () => "2026-11-01",
}));

vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: vi.fn(),
  useUpdateSystemConfig: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useCategories: vi.fn(() => ({ data: [] })),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useIncomeActiveCategories: vi.fn(() => ({ data: [] })),
  useRecurringExpenses: () => ({ data: [] }),
  useSalaryDetection: () => ({ data: undefined }),
}));

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

vi.mock("../settings-help", () => ({ SettingsHelp: () => null }));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 31, 23, 30));
  window.localStorage.clear();
  vi.mocked(useApi.useSystemConfig).mockReturnValue({
    data: {
      salary_cycle_enabled: true,
      salary_day_auto: false,
      salary_day: 1,
      salary_detect_window_days: 3,
      forecast_income_category_ids: "",
      forecast_income_auto: true,
    },
  } as never);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the salary cycle at the turn of the installation's month", () => {
  it("draws the cycle that runs on the installation's day", () => {
    render(<SalaryCycleSection />);

    const november = `${formatDate("2026-11-01", "row")} – ${formatDate("2026-11-30", "row")}`;
    expect(screen.getByText(november)).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(formatDate("2026-10-01", "row")))).toBeNull();
  });
});
