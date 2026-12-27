import { renderWithI18n as render, fireEvent, screen } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";
import type { CategoryRead } from "@/lib/types";
import { ApiError } from "@/lib/api";
import { formatEur, formatMonthLabel } from "@/lib/utils";

/**
 * #2187, THE OWNER'S RULING A OF 12 OCTOBER 2026: the money moves with the category, and the user
 * sees one line saying so. Under a group that carries the budget for its branch a category is no
 * envelope, so the server moves what it held to the group and answers with `money_moved`; the
 * screen says it in one line. Refused only when a balance cannot be counted yet, and then the
 * screen says why and what to do instead, naming the category and the group.
 */

const CATS: CategoryRead[] = [
  {
    id: "cat_holiday",
    name: "Holiday",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_house",
    name: "House",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 500,
    is_system: false,
  },
];

const { updateMock, names } = vi.hoisted(() => ({
  updateMock: vi.fn(),
  names: {} as Record<string, string>,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useUpdateCategory: () => ({ mutate: updateMock, isPending: false }),
    useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCategoryName: () => (id: string, fallback: string) => names[id] ?? fallback,
  };
});

vi.mock("@/hooks/queries/budgets", () => ({
  useBudgetEnvelopes: () => ({ data: undefined }),
}));

// The group picker is a popover of its own; here it is one button that picks House.
vi.mock("@/components/dashboard/category-picker", () => ({
  CategoryPickerButton: ({
    onChange,
    ariaLabel,
  }: {
    onChange: (value: string) => void;
    ariaLabel: string;
  }) => <button type="button" aria-label={ariaLabel} onClick={() => onChange("cat_house")} />,
}));

import { CategoriesSection } from "./categories-section";

const REFUSAL =
  "What Holiday holds can't move with it into House here. Move the money to another envelope " +
  "first, then the category.";

type Options = { onError?: (err: unknown) => void; onSuccess?: (read: unknown) => void };

/** The server's answer to the move: Holiday under House, with what moved per month. */
function answered(
  months: { month_key: string; amount: number }[] | null,
  direction: "into_group" | "out_of_group" = "into_group",
  readyToAssign: { month_key: string; amount: number | null }[] = [],
  eachMonthAfter: number | null = null,
) {
  return (_vars: unknown, options?: Options) =>
    options?.onSuccess?.({
      ...CATS[0],
      parent_id: "cat_house",
      money_moved: months && {
        direction,
        group_id: "cat_house",
        group_name: "House",
        running_month: "2026-09",
        months,
        ready_to_assign: readyToAssign,
        ready_to_assign_each_month_after: eachMonthAfter,
      },
    });
}

function moveHolidayUnderHouse({ open = true } = {}) {
  const chip = document.querySelector('[data-category-chip="cat_holiday"]') as HTMLElement | null;
  if (!chip) throw new Error("no chip for cat_holiday");
  if (open) fireEvent.click(chip);
  const editor = document.querySelector('[data-category-editor="cat_holiday"]') as HTMLElement;
  const picker = editor.querySelector('button[aria-label="Group:"]') as HTMLElement | null;
  if (!picker) throw new Error("no group picker in the editor");
  fireEvent.click(picker);
}

/** The lines the open editor shows about the move, as the reader reads them. */
function statusLines(): (string | null)[] {
  const editor = document.querySelector('[data-category-editor="cat_holiday"]') as HTMLElement;
  return [...editor.querySelectorAll('[role="status"]')].map((p) => p.textContent);
}

beforeEach(() => {
  updateMock.mockReset();
  for (const id of Object.keys(names)) delete names[id];
});

describe("moving an envelope that holds money under a budgeted group (#2187)", () => {
  it("says why the move was refused and what to do instead, naming both", () => {
    updateMock.mockImplementation((_vars, options?: { onError?: (err: unknown) => void }) =>
      options?.onError?.(new ApiError(422, "refused", "categories.move_holds_money")),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();

    expect(updateMock).toHaveBeenCalledWith(
      { id: "cat_holiday", body: { parent_id: "cat_house" } },
      expect.anything(),
    );
    expect(screen.getByRole("alert").textContent).toBe(REFUSAL);
  });

  it("says what the category held in the running month, and each later plan on its own", () => {
    updateMock.mockImplementation(
      answered([
        { month_key: "2026-09", amount: 120 },
        { month_key: "2026-10", amount: 30 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();

    // 120 held and 30 planned for October: both named, never summed into one figure.
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. The ${formatEur(30)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("never adds a later plan to the balance: 120 held beside a plan of -120 is 120 moved", () => {
    updateMock.mockImplementationOnce(
      answered([
        { month_key: "2026-09", amount: 120 },
        { month_key: "2026-10", amount: -120 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. The ${formatEur(-120)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);

    // A plan below zero is named with its sign, never taken off what the category held.
    updateMock.mockImplementationOnce(
      answered([
        { month_key: "2026-09", amount: 20 },
        { month_key: "2026-10", amount: -600 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(20)} moved with Holiday to House. The ${formatEur(-600)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);

    // Nothing held and no shortfall in the running month: no "short by 0", but the plan that
    // moved is still named, so a move of later money never passes in silence.
    updateMock.mockImplementationOnce(answered([{ month_key: "2026-10", amount: 40 }]));
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `The ${formatEur(40)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);
  });

  it("names a shortfall that moved, and a later plan beside it in its own sentence", () => {
    updateMock.mockImplementationOnce(answered([{ month_key: "2026-09", amount: -30 }]));
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `Holiday was ${formatEur(30)} short; House now carries that shortfall.`,
    ]);

    updateMock.mockImplementationOnce(
      answered([
        { month_key: "2026-09", amount: -30 },
        { month_key: "2026-10", amount: 75 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `Holiday was ${formatEur(30)} short; House now carries that shortfall. The ${formatEur(75)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);
  });

  it("says nothing of money for another refusal, nor for a move that carried none", () => {
    updateMock.mockImplementationOnce((_vars, options?: Options) =>
      options?.onError?.(new ApiError(422, "refused", "something.else")),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(screen.queryByText(REFUSAL)).toBeNull();

    updateMock.mockImplementationOnce(answered(null));
    moveHolidayUnderHouse({ open: false });
    expect(updateMock).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(REFUSAL)).toBeNull();
    expect(statusLines()).toEqual([]);
  });

  it("says in one line that a category left its group and nothing else moved", () => {
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 70 }], "out_of_group"),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(updateMock).toHaveBeenCalledTimes(1);
    expect(statusLines()).toEqual([
      "Holiday left House. House keeps what it holds, and Ready to assign is unchanged.",
    ]);
  });

  it("does not word a later month below zero as a shortfall", () => {
    updateMock.mockImplementationOnce(
      answered([
        { month_key: "2026-09", amount: 120 },
        { month_key: "2026-10", amount: -20 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. The ${formatEur(-20)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to House too.`,
    ]);
  });

  it("says why a move that would change the balances was refused", () => {
    updateMock.mockImplementationOnce((_vars, options?: Options) =>
      options?.onError?.(new ApiError(422, "refused", "categories.move_changes_balances")),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(screen.getByRole("alert").textContent).toBe(
      "Moving Holiday there would change what the envelopes hold or Ready to assign, and that " +
        "can't be evened out by an amount. Nothing was changed.",
    );
  });
});

describe("the move line says what Ready to assign does (OA-24, 31 October 2026)", () => {
  it("money into an overspent group covers it, and Ready to assign rises by what it covers", () => {
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 100 },
        { month_key: "2026-10", amount: 100 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(100)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(100)}.`,
    ]);
  });

  it("money that covers part of the deficit says the part, never the whole", () => {
    // Holiday holds 120 and House is 200 overspent: House ends 80 short, Ready to assign +120.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 120 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(120)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(120)}.`,
    ]);
  });

  it("a shortfall the group covers in full raises Ready to assign by the shortfall", () => {
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: -30 }], "into_group", [
        { month_key: "2026-09", amount: 30 },
        { month_key: "2026-10", amount: 30 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `Holiday was ${formatEur(30)} short; House now carries that shortfall. House covers ` +
        `${formatEur(30)} of that shortfall from what it holds, so Ready to assign rises by ` +
        `${formatEur(30)}.`,
    ]);
  });

  it("a shortfall the group covers in part says the part it covers", () => {
    // Holiday is 30 short and House holds 10: House ends 20 short, Ready to assign +10.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: -30 }], "into_group", [
        { month_key: "2026-09", amount: 10 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `Holiday was ${formatEur(30)} short; House now carries that shortfall. House covers ` +
        `${formatEur(10)} of that shortfall from what it holds, so Ready to assign rises by ` +
        `${formatEur(10)}.`,
    ]);
  });

  it("says a fall as a fall, and names the month when the running one did not move", () => {
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 50 }], "into_group", [
        { month_key: "2026-09", amount: -20 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(50)} moved with Holiday to House. Ready to assign falls by ${formatEur(20)}.`,
    ]);

    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 50 }], "into_group", [
        { month_key: "2026-09", amount: 0 },
        { month_key: "2026-10", amount: 80 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(50)} moved with Holiday to House. From ${formatMonthLabel("2026-10")}, ` +
        `Ready to assign rises by ${formatEur(80)}.`,
    ]);
  });

  it("names a later month that moves by another amount, and one that is back as it was", () => {
    // House is 10 over in September and 200 over in October; Holiday's 120 moves in.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 10 },
        { month_key: "2026-10", amount: 120 },
        { month_key: "2026-11", amount: 120 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(10)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(10)}. ` +
        `From ${formatMonthLabel("2026-10")}, Ready to assign rises by ${formatEur(120)}.`,
    ]);

    // Only September was over: October holds the same either way.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 10 },
        { month_key: "2026-10", amount: 0 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(10)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(10)}. ` +
        `From ${formatMonthLabel("2026-10")}, Ready to assign is as it was.`,
    ]);

    // A later month one side could not read is said as such, and nothing past it is worded.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 10 },
        { month_key: "2026-10", amount: null },
        { month_key: "2026-11", amount: 120 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(10)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(10)}. ` +
        `From ${formatMonthLabel("2026-10")}, the change in Ready to assign could not be measured.`,
    ]);
  });

  it("names every later month whose change differs from the month before, not only the first", () => {
    // House is 10 over in September and 200 over in October; a House plan covers it in November.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 10 },
        { month_key: "2026-10", amount: 120 },
        { month_key: "2026-11", amount: 0 },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(10)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(10)}. ` +
        `From ${formatMonthLabel("2026-10")}, Ready to assign rises by ${formatEur(120)}. ` +
        `From ${formatMonthLabel("2026-11")}, Ready to assign is as it was.`,
    ]);

    // Three amounts that only grow, a repeat in between said once: 100, 500, 500, 600, 600.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 120 }], "into_group", [
        { month_key: "2026-09", amount: 100 },
        { month_key: "2026-10", amount: 500 },
        { month_key: "2026-11", amount: 500 },
        { month_key: "2026-12", amount: 600 },
        { month_key: "2027-01", amount: 600 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to House. That covers ${formatEur(100)} of House's ` +
        `overspending, so Ready to assign rises by ${formatEur(100)}. ` +
        `From ${formatMonthLabel("2026-10")}, Ready to assign rises by ${formatEur(500)}. ` +
        `From ${formatMonthLabel("2026-12")}, Ready to assign rises by ${formatEur(600)}.`,
    ]);
  });

  it("says a month that could not be read, and nothing when Ready to assign did not move", () => {
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 50 }], "into_group", [
        { month_key: "2026-09", amount: null },
      ]),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    const unread = `From ${formatMonthLabel("2026-09")}, the change in Ready to assign could not be measured.`;
    expect(statusLines()).toEqual([`${formatEur(50)} moved with Holiday to House. ${unread}`]);

    // A month that could not be read ends the search: a later month is not worded as the first.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 50 }], "into_group", [
        { month_key: "2026-09", amount: null },
        { month_key: "2026-10", amount: 80 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([`${formatEur(50)} moved with Holiday to House. ${unread}`]);

    // Every month at nothing: the money line alone.
    updateMock.mockImplementationOnce(
      answered([{ month_key: "2026-09", amount: 50 }], "into_group", [
        { month_key: "2026-09", amount: 0 },
        { month_key: "2026-10", amount: 0 },
      ]),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([`${formatEur(50)} moved with Holiday to House.`]);
  });

  it("says how much more each month after the list moves, since a month ahead counts its plan", () => {
    // A cleared plan of 80: October frees 80, and every month after it 80 more (#2748).
    updateMock.mockImplementationOnce(
      answered(
        [{ month_key: "2026-09", amount: 50 }],
        "into_group",
        [
          { month_key: "2026-09", amount: 0 },
          { month_key: "2026-10", amount: 80 },
        ],
        80,
      ),
    );
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    const october = formatMonthLabel("2026-10");
    expect(statusLines()).toEqual([
      `${formatEur(50)} moved with Holiday to House. From ${october}, Ready to assign rises by ` +
        `${formatEur(80)}. After ${october}, Ready to assign rises by a further ${formatEur(80)} ` +
        "every month.",
    ]);

    // A fall is said as a fall, also when no listed month moved.
    updateMock.mockImplementationOnce(
      answered(
        [{ month_key: "2026-09", amount: 50 }],
        "into_group",
        [
          { month_key: "2026-09", amount: 0 },
          { month_key: "2026-10", amount: 0 },
        ],
        -30,
      ),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(50)} moved with Holiday to House. After ${october}, Ready to assign falls by a ` +
        `further ${formatEur(30)} every month.`,
    ]);

    // A month that could not be read says so, and no step is worded beside it.
    updateMock.mockImplementationOnce(
      answered(
        [{ month_key: "2026-09", amount: 50 }],
        "into_group",
        [
          { month_key: "2026-09", amount: 0 },
          { month_key: "2026-10", amount: null },
        ],
        80,
      ),
    );
    moveHolidayUnderHouse({ open: false });
    expect(statusLines()).toEqual([
      `${formatEur(50)} moved with Holiday to House. From ${october}, the change in Ready to ` +
        "assign could not be measured.",
    ]);
  });

  it("names a shipped group as the screen does, not as it is stored", () => {
    // A shipped group is stored in Dutch and shown through the glossary: the line follows the
    // glossary, into the group and out of it.
    names.cat_house = "Housing";
    const stored =
      (direction: "into_group" | "out_of_group") => (_vars: unknown, options?: Options) =>
        options?.onSuccess?.({
          ...CATS[0],
          parent_id: direction === "into_group" ? "cat_house" : null,
          money_moved: {
            direction,
            group_id: "cat_house",
            group_name: "Wonen",
            running_month: "2026-09",
            months:
              direction === "into_group"
                ? [
                    { month_key: "2026-09", amount: 120 },
                    { month_key: "2026-10", amount: 30 },
                  ]
                : [],
            ready_to_assign: [],
          },
        });
    updateMock.mockImplementationOnce(stored("into_group"));
    render(<CategoriesSection />);
    moveHolidayUnderHouse();
    expect(statusLines()).toEqual([
      `${formatEur(120)} moved with Holiday to Housing. The ${formatEur(30)} planned for Holiday in ${formatMonthLabel("2026-10")} goes to Housing too.`,
    ]);

    updateMock.mockImplementationOnce(stored("out_of_group"));
    moveHolidayUnderHouse({ open: false });
    const [line] = statusLines();
    expect(line).toContain("Housing");
    expect(line).not.toContain("Wonen");
  });
});
