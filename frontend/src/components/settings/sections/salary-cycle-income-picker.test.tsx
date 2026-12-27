import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { SalaryCycleSection } from "./salary-cycle";

/**
 * The salary cycle's income categories are the one category picker with ticks — her answer A2 of
 * 24 September 2026, "de inkomenscategorieën bij de salariscyclus" on the desktop. A tick fills the
 * section's draft and nothing more: Save is still what commits it. While the backend chooses the
 * set itself the trigger cannot be opened, as the chips it replaced could not be pressed.
 */
vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: vi.fn(),
  useUpdateSystemConfig: vi.fn(),
  useCategories: vi.fn(),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useIncomeActiveCategories: vi.fn(),
  useRecurringExpenses: () => ({ data: [] }),
  useSalaryDetection: () => ({ data: undefined }),
}));

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

vi.mock("../settings-help", () => ({ SettingsHelp: () => null }));

const INCOME = [
  { id: "c_sal", name: "Salary", parent_id: null, is_archived: false },
  { id: "c_bonus", name: "Bonus", parent_id: null, is_archived: false },
].map((c) => ({ ...c, icon: "tag", monthly_budget: 0, is_excluded_from_cashflow: false }));

let update: ReturnType<typeof vi.fn>;

function config(auto: boolean) {
  vi.mocked(useApi.useSystemConfig).mockReturnValue({
    data: {
      salary_cycle_enabled: false,
      salary_day_auto: true,
      salary_day: 25,
      salary_detect_window_days: 3,
      forecast_income_category_ids: "c_sal",
      forecast_income_auto: auto,
    },
  } as never);
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  update = vi.fn().mockResolvedValue({});
  vi.mocked(useApi.useUpdateSystemConfig).mockReturnValue({
    mutateAsync: update,
    isPending: false,
  } as never);
  vi.mocked(useApi.useCategories).mockReturnValue({ data: INCOME } as never);
  vi.mocked(useApi.useIncomeActiveCategories).mockReturnValue({ data: INCOME } as never);
  config(false);
});

describe("the income categories are the picker with ticks", () => {
  it("reads the choice on the trigger, and a tick waits for Save", async () => {
    const user = userEvent.setup();
    render(<SalaryCycleSection />);

    await user.click(screen.getByRole("button", { name: "Salary" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    await user.click(within(dialog).getByRole("checkbox", { name: /^Bonus/ }));

    expect(screen.getByRole("button", { name: "Salary +1" })).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: "Done" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(
        expect.objectContaining({ forecast_income_category_ids: "c_sal,c_bonus" }),
      ),
    );
  });

  it("ticks a parent alone, so a family never moves the forecast in one go", async () => {
    const family = [
      ...INCOME,
      { ...INCOME[0], id: "c_side", name: "Side income", parent_id: "c_sal" },
    ];
    vi.mocked(useApi.useCategories).mockReturnValue({ data: family } as never);
    vi.mocked(useApi.useIncomeActiveCategories).mockReturnValue({ data: family } as never);
    vi.mocked(useApi.useSystemConfig).mockReturnValue({
      data: {
        salary_cycle_enabled: false,
        salary_day_auto: true,
        salary_day: 25,
        salary_detect_window_days: 3,
        forecast_income_category_ids: "",
        forecast_income_auto: false,
      },
    } as never);
    const user = userEvent.setup();
    render(<SalaryCycleSection />);

    await user.click(screen.getByRole("button", { name: "Choose a category" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    await user.click(within(dialog).getByRole("checkbox", { name: /^Salary/ }));

    expect(within(dialog).getByRole("checkbox", { name: /^Salary/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(within(dialog).getByRole("checkbox", { name: /Side income/ })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    await user.click(within(dialog).getByRole("button", { name: "Done" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(
        expect.objectContaining({ forecast_income_category_ids: "c_sal" }),
      ),
    );
  });

  it("cannot be opened while the backend chooses the set itself", () => {
    config(true);
    render(<SalaryCycleSection />);

    expect(screen.getByRole("button", { name: "Salary" })).toBeDisabled();
  });
});
