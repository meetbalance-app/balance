import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { NOT_MEASURED, formatEur } from "@/lib/utils";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { BudgetsList } from "./budgets-list";
import type { BudgetEnvelopeBoard } from "@/lib/types";
import { WITHHELD_SPENT_TRACE, boardSpentTrace, figureOf, stepLines } from "@/test/figure-panel";

type EnvelopeRow = BudgetEnvelopeBoard["items"][number];

/**
 * The envelope list (her section 6).
 *
 * WHAT IS WORTH PINNING HERE is not that a row renders but the four decisions inside it: which
 * figure carries which state in its ink (there is no status column), what a group's heading counts
 * when a filter is on, how a target reads through its own kind, and where a subline is silent
 * rather than zero.
 */
vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
  // THE THIRD TIME THIS FILE PATTERN HAS BITTEN, so it is worth writing down where it lives: a
  // whole-module `vi.mock` factory must list EVERY export the component imports, and it fails on
  // the first one missing -- taking the entire file with it, which reads like the component broke
  // rather than the mock. Adding a hook to a component is therefore also a change to its tests.
  useUpdateCategory: vi.fn(() => ({
    mutateAsync: vi.fn().mockResolvedValue({}),
    isPending: false,
  })),
  // The group order reads the category tree (#2058); not loaded unless a case says otherwise.
  useCategories: vi.fn(() => ({ data: undefined })),
}));
/* AND THE FOURTH TIME IS WHERE THE PATTERN CHANGES. The menu is stubbed rather than its hooks:
   this file is about the list, rendering the real menu would measure it twice, and every hook it
   grows would otherwise have to be added to the factory above. Its own behaviour is pinned next
   door, which is where a change to it should turn something red. */
vi.mock("@/components/budgets/budgets-auto-assign", () => ({
  BudgetsAutoAssign: () => <div data-testid="auto-assign" />,
}));
/* And her two makers, for the same reason: they reach `useCategories` and `useCreateCategory`,
   which this file's factory does not carry. They are measured in `budgets-add.test.tsx`. */
vi.mock("@/components/budgets/budgets-add", () => ({
  BudgetsAdd: () => <div data-testid="add-buttons" />,
}));
/* Same reasoning for the detail, and the case that proved it: "the row still opens" opened the row
   correctly and then died inside the detail on a hook this file does not mock. The behaviour under
   test had already happened; what failed was a component this file is not about. */
vi.mock("@/components/budgets/budgets-envelope-detail", () => ({
  BudgetsEnvelopeDetail: () => <div data-testid="envelope-detail" />,
}));

const row = (over: Partial<EnvelopeRow>): EnvelopeRow => ({
  base_currency: "EUR",
  envelope_id: "env_1",
  month_key: "2026-09",
  category_id: "cat_1",
  category_name: "Groceries",
  category_color: null,
  category_icon: null,
  parent_id: null,
  parent_name: null,
  rollover_enabled: true,
  status: "open",
  opening_balance: 0,
  budgeted_amount: 480,
  spent_amount: 212,
  available_amount: 268,
  target_amount: null,
  target_type: null,
  target_date: null,
  target_due_day: null,
  target_snoozed_month: null,
  note: null,
  target_needed: 0,
  suggested_allocation: 0,
  planned_amount: 0,
  refunded_amount: 0,
  own_spent_gross: 0,
  branch_lines: [],
  planned_count: 0,
  planned_unmeasured: false,
  planned_charges: [],
  planned_next_date: null,
  expected_end_of_month: null,
  ...over,
});

function board(items: EnvelopeRow[], more: Partial<BudgetEnvelopeBoard> = {}) {
  vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
    data: { month_key: "2026-09", items, ...more },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
}

function draw(items: EnvelopeRow[], more: Partial<BudgetEnvelopeBoard> = {}) {
  board(items, more);
  return render(<BudgetsList monthKey="2026-09" />);
}

const rows = (c: HTMLElement) => [...c.querySelectorAll("[data-envelope-row]")];
/** THE GROUP HEADING'S OWN WORDS. Reading `container.textContent` for "2 envelopes" passed while
 *  the count was broken, because the FOOT prints the same sentence about the whole month -- an
 *  assertion that never touched its subject. */
const groupText = (c: HTMLElement) =>
  [...c.querySelectorAll("[data-group-row]")].map((g) => g.textContent ?? "");
const rowText = (c: HTMLElement) => rows(c).map((r) => r.textContent ?? "");
/** The bar's own width, read as a number: the DOM normalises `85.0%` to `85%`. */
const meter = (r: Element) =>
  parseFloat((r.querySelector("span.rounded-\\[2px\\]") as HTMLElement | null)?.style.width ?? "0");

const daily = { parent_id: "cat_daily", parent_name: "Daily" };

/** The group headings' names alone, top to bottom. */
const groupNames = (c: HTMLElement) =>
  [...c.querySelectorAll("[data-group-row] .font-semibold")].map((n) => n.textContent);

/** The category tree `useCategories` answers with, as far as the order reads it. */
function tree(cats: { id: string; name: string; parent_id?: string; sort_order?: number }[]) {
  vi.mocked(useApi.useCategories).mockReturnValue({
    data: cats.map((c) => ({
      parent_id: null,
      sort_order: null,
      is_archived: false,
      ...c,
    })),
  } as never);
}

/** The foot's Spent: its fourth cell, after the checkbox column, the count and Budgeted. */
const footOf = (c: HTMLElement) => c.querySelector<HTMLElement>(".bg-bg-tint")!;
const footSpent = (c: HTMLElement) => footOf(c).children[3]?.textContent ?? "";

beforeEach(() => {
  vi.clearAllMocks();
  /* SET BACK, because `clearMocks` clears calls and not what a case told a mock to return: the
     group-order cases below load a category tree, and the next case would read it. */
  vi.mocked(useApi.useCategories).mockReturnValue({ data: undefined } as never);
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, fallback: string) => fallback) as never,
  );
});

describe("the envelope list", () => {
  it("puts envelopes under their group, with the group's own subtotals", () => {
    const { container } = draw([
      row({ ...daily, envelope_id: "e1", category_name: "Groceries", budgeted_amount: 480 }),
      row({
        ...daily,
        envelope_id: "e2",
        category_id: "cat_2",
        category_name: "Fuel",
        budgeted_amount: 120,
        spent_amount: 64,
        available_amount: 56,
      }),
    ]);

    expect(groupText(container)[0]).toContain("Daily");
    expect(groupText(container)[0]).toContain("2 envelopes");
    expect(groupText(container)[0]).toContain("600"); // 480 + 120
    expect(rows(container)).toHaveLength(2);
  });

  it("puts an envelope with no group under Without a group, and that heading is last", async () => {
    /* HER RULING OF 11 SEPTEMBER 2026, and this assertion used to say the opposite. It read "draws
       no group row for an envelope that has no group", which was her own V7 — no heading, loose
       rows at the top — and she withdrew it when we sent her what it does to a board with sixty
       ungrouped envelopes: "bij zestig ouderloze enveloppen zet bovenaan, zonder kop de
       rommeligste toestand op de meest zichtbare plek, zonder iets om op te klikken."

       LAST, NEVER FIRST: "een restbak wint nooit van een echte groep". `Zzz` is deliberately a
       name that sorts after everything, so passing this cannot be an accident of the alphabet. */
    const { container } = draw([
      row({ envelope_id: "loose", category_id: "cat_loose" }),
      row({
        envelope_id: "inside",
        category_id: "cat_in",
        parent_id: "cat_zzz",
        parent_name: "Zzz",
      }),
    ]);

    const headings = groupText(container);
    expect(headings).toHaveLength(2);
    expect(headings[0]).toContain("Zzz");
    expect(headings[1], "the rest bin sorts after a group whose name sorts after it").toContain(
      "Without a group",
    );
  });

  it("collapses the rest bin, which is what a board with sixty loose envelopes needs", async () => {
    /* HER FOURTH DIFFERENCE, and the reason the heading exists at all: one row the reader opens if
       they want it. Without a heading there is nothing to press. */
    const { container } = draw([row({ envelope_id: "loose", category_id: "cat_loose" })]);

    expect(rows(container)).toHaveLength(1);
    const toggle = container.querySelector("[data-group-row] button[aria-expanded]");
    expect(
      toggle,
      "the rest bin is an ordinary group row and carries the same toggle",
    ).not.toBeNull();

    await userEvent.click(toggle as HTMLElement);
    expect(rows(container), "collapsed, it hides its envelopes like any other group").toHaveLength(
      0,
    );
    expect(
      groupText(container),
      "and the heading itself stays, or it could not be reopened",
    ).toHaveLength(1);
  });

  it("does not draw the rest bin when every envelope has a group", () => {
    /* HER THIRD DIFFERENCE — "hij verdwijnt zodra hij leeg is". It is the same line that hides a
       real group a filter emptied, so this is one rule and not two. */
    const { container } = draw([
      row({
        envelope_id: "inside",
        category_id: "cat_in",
        parent_id: "cat_daily",
        parent_name: "Daily",
      }),
    ]);

    const headings = groupText(container);
    expect(headings).toHaveLength(1);
    expect(headings[0]).toContain("Daily");
    expect(headings.join(" ")).not.toContain("Without a group");
  });

  /* #2058: THE GROUPS STAND IN THE ORDER THE READER GAVE THEIR HEADS in Settings → Categories.
     They stood in the alphabet's, so a group dragged to the top there never reached this board. */
  describe("the order of the groups", () => {
    it("follows the heads' own order, not the alphabet's or the rows'", () => {
      // A's envelope comes first in the board's own order, and A comes first alphabetically.
      tree([
        { id: "cat_z", name: "Z", sort_order: 0 },
        { id: "cat_a", name: "A", sort_order: 5 },
        { id: "cat_a1", name: "A one", parent_id: "cat_a", sort_order: 1 },
        { id: "cat_z1", name: "Z one", parent_id: "cat_z", sort_order: 6 },
      ]);
      const { container } = draw([
        row({ envelope_id: "a1", category_id: "cat_a1", parent_id: "cat_a", parent_name: "A" }),
        row({ envelope_id: "z1", category_id: "cat_z1", parent_id: "cat_z", parent_name: "Z" }),
        row({ envelope_id: "loose", category_id: "cat_loose" }),
      ]);

      expect(groupNames(container)).toEqual(["Z", "A", "Without a group"]);
    });

    it("keeps Daily above Housing on a board nobody has reordered", () => {
      /* THE CASE THAT RULES OUT THE ROWS' ORDER. The board sorts envelopes by their OWN place and
         then by name, so with no place set Electricity comes first, and a group order read off the
         rows would lift Housing above Daily, where neither Settings nor the board put it. */
      tree([
        { id: "cat_daily", name: "Daily" },
        { id: "cat_housing", name: "Housing" },
        { id: "cat_fuel", name: "Fuel", parent_id: "cat_daily" },
        { id: "cat_groceries", name: "Groceries", parent_id: "cat_daily" },
        { id: "cat_electricity", name: "Electricity", parent_id: "cat_housing" },
      ]);
      const housing = { parent_id: "cat_housing", parent_name: "Housing" };
      const { container } = draw([
        row({ ...housing, envelope_id: "e1", category_id: "cat_electricity" }),
        row({ ...daily, envelope_id: "e2", category_id: "cat_fuel" }),
        row({ ...daily, envelope_id: "e3", category_id: "cat_groceries" }),
      ]);

      expect(groupNames(container)).toEqual(["Daily", "Housing"]);
    });

    it("leaves the rows inside a group in the board's own order", () => {
      tree([
        { id: "cat_daily", name: "Daily" },
        { id: "cat_fuel", name: "Fuel", parent_id: "cat_daily" },
        { id: "cat_groceries", name: "Groceries", parent_id: "cat_daily" },
      ]);
      const { container } = draw([
        row({
          ...daily,
          envelope_id: "e1",
          category_id: "cat_groceries",
          category_name: "Groceries",
        }),
        row({ ...daily, envelope_id: "e2", category_id: "cat_fuel", category_name: "Fuel" }),
      ]);

      const names = rows(container).map((r) => r.querySelector(".truncate")?.textContent);
      expect(names).toEqual(["Groceries", "Fuel"]);
    });

    it("sorts by the stored group name while the categories load, the rest bin last", () => {
      /* THE NAME THE ORDER READS IS THE STORED ONE, as `byReaderOrder` reads it once the tree is
         there: a shipped group shown as "Zulu" but stored as "Alpha" keeps the place it will have
         a moment later, rather than jumping when the categories arrive. */
      vi.mocked(useApi.useCategoryName).mockReturnValue(((id: string, fallback: string) =>
        id === "cat_alpha" ? "Zulu" : fallback) as never);
      const { container } = draw([
        row({ envelope_id: "loose", category_id: "cat_loose" }),
        row({
          envelope_id: "b",
          category_id: "cat_b",
          parent_id: "cat_bravo",
          parent_name: "Bravo",
        }),
        row({
          envelope_id: "a",
          category_id: "cat_a",
          parent_id: "cat_alpha",
          parent_name: "Alpha",
        }),
      ]);

      expect(groupNames(container)).toEqual(["Zulu", "Bravo", "Without a group"]);
    });

    it("puts a group whose head the categories do not hold after the ones they do", () => {
      tree([{ id: "cat_z", name: "Z", sort_order: 3 }]);
      const { container } = draw([
        row({ envelope_id: "a", category_id: "cat_a1", parent_id: "cat_a", parent_name: "A" }),
        row({ envelope_id: "z", category_id: "cat_z1", parent_id: "cat_z", parent_name: "Z" }),
        row({ envelope_id: "loose", category_id: "cat_loose" }),
      ]);

      expect(groupNames(container)).toEqual(["Z", "A", "Without a group"]);
    });
  });

  it("keeps the group's count describing the group, not the filter", async () => {
    /* A heading that moved with the chips would report a different household every time one was
       pressed -- and its subtotal would then disagree with the foot for the same envelopes. */
    const { container } = draw([
      row({ ...daily, envelope_id: "e1", available_amount: 268 }),
      row({ ...daily, envelope_id: "e2", category_id: "cat_2", available_amount: -29 }),
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Red" }));

    expect(rows(container)).toHaveLength(1);
    expect(groupText(container)[0]).toContain("2 envelopes");
    // Its subtotals describe the whole group too, so they cannot disagree with the foot.
    expect(groupText(container)[0]).toContain("960");
  });

  it("makes a group with nothing left in it disappear", async () => {
    const { container } = draw([
      row({ parent_id: "g1", parent_name: "Fixed", envelope_id: "e1", available_amount: 100 }),
      row({
        parent_id: "g2",
        parent_name: "Occasional",
        envelope_id: "e2",
        category_id: "cat_2",
        available_amount: -29,
      }),
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Red" }));

    expect(container.textContent).toContain("Occasional");
    expect(container.textContent).not.toContain("Fixed");
  });

  it("filters below-target on what the envelope still needs, not on having a target", async () => {
    const { container } = draw([
      row({ envelope_id: "e1", target_amount: 400, target_type: "monthly", target_needed: 0 }),
      row({
        envelope_id: "e2",
        category_id: "cat_2",
        category_name: "Clothing",
        target_amount: 85,
        target_type: "monthly",
        target_needed: 20,
      }),
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Below target" }));

    expect(rowText(container)).toHaveLength(1);
    expect(rowText(container)[0]).toContain("Clothing");
  });

  it("says nothing when there is nothing left to match", async () => {
    const { container } = draw([row({ available_amount: 268 })]);

    await userEvent.click(screen.getByRole("button", { name: "Red" }));

    expect(rows(container)).toHaveLength(0);
    expect(container.textContent).toContain("No envelope matches this filter");
  });

  it("says the envelopes could not be read, not that there are none, when the read fails (#1787)", async () => {
    const refetch = vi.fn();
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      refetch,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);

    render(<BudgetsList monthKey="2026-09" />);

    expect(screen.getByRole("alert")).toHaveTextContent("This card could not be updated.");
    expect(screen.queryByText("No envelopes yet.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("collapses a group without changing what it says about itself", async () => {
    const { container } = draw([row({ ...daily })]);

    await userEvent.click(screen.getByRole("button", { name: /group/i }));

    expect(rows(container)).toHaveLength(0);
    expect(groupText(container)[0]).toContain("1 envelope");
    expect(groupText(container)[0]).toContain("480");
  });

  it("carries the state in the ink of the figure that has it, with no status column", () => {
    /* The designer's rule for the list, from her delivery of 8 September 2026: "Geen
       statuskolom: rood is het rode getal, op is EUR 0 in gedempte inkt." */
    const red = draw([row({ available_amount: -29 })]).container;
    expect(rows(red)[0]!.querySelector(".text-expense-text")).not.toBeNull();
    expect(red.textContent).not.toContain("open");

    const spentOut = draw([row({ available_amount: 0, spent_amount: 480 })]).container;
    const available = [...rows(spentOut)[0]!.querySelectorAll(".num")].at(-2);
    expect(available?.className).toContain("text-text-muted");
  });

  it("draws a withheld available as the dash in the muted ink, and no meter (#1850)", () => {
    const { container } = draw([row({ spent_amount: null, available_amount: null })]);
    const available = [...rows(container)[0]!.querySelectorAll(".num")].at(-2);
    expect(available?.textContent).toBe(NOT_MEASURED);
    expect(available?.className).toContain("text-text-muted");
    expect(rows(container)[0]!.querySelector("span.rounded-\\[2px\\]")).toBeNull();
  });

  it("measures no meter against a ceiling whose carry-in is withheld (#1850)", () => {
    const { container } = draw([
      row({ budgeted_amount: 400, opening_balance: null, spent_amount: 200 }),
    ]);
    expect(rows(container)[0]!.querySelector("span.rounded-\\[2px\\]")).toBeNull();
  });

  it("mutes a spend of nothing, because a zero nobody made is not a figure to read", () => {
    const { container } = draw([row({ spent_amount: 0 })]);
    const spent = [...rows(container)[0]!.querySelectorAll(".num")].at(-3);
    expect(spent?.className).toContain("text-text-muted");
  });

  it("fills the meter with what was spent out of what the envelope had", () => {
    const { container } = draw([
      row({ budgeted_amount: 400, opening_balance: 100, spent_amount: 250 }),
    ]);
    expect(meter(rows(container)[0]!)).toBeCloseTo(50, 1); // 250 of 500
  });

  it("cannot overflow the meter, and computes no fill out of nothing", () => {
    const over = draw([
      row({ budgeted_amount: 100, opening_balance: 0, spent_amount: 400 }),
    ]).container;
    expect(meter(rows(over)[0]!)).toBe(100);

    const empty = draw([
      row({ budgeted_amount: 0, opening_balance: 0, spent_amount: 0 }),
    ]).container;
    expect(meter(rows(empty)[0]!)).toBe(0);
  });

  /* HER RULING OF 20 SEPTEMBER 2026 (#1236): spent is net, so a refund can push it below zero and
     a meter has no width for that; the figure keeps its sign in the ordinary ink; and the subline
     says what came back, only in a month that has one. */
  describe("a refund in the envelope", () => {
    it("stands the meter at zero when more came back than went out", () => {
      const { container } = draw([
        row({ budgeted_amount: 100, opening_balance: 0, spent_amount: -30 }),
      ]);
      expect(meter(rows(container)[0]!)).toBe(0);
    });

    it("prints a net spend below zero with its minus in the display ink, not the expense ink", () => {
      const { container } = draw([row({ spent_amount: -30, available_amount: 130 })]);
      const spent = [...rows(container)[0]!.querySelectorAll(".num")].at(-3);
      expect(spent?.textContent).toContain("30");
      expect(spent?.textContent).toMatch(/[-−]/);
      expect(spent?.className).toContain("text-text-primary");
      expect(spent?.className).not.toContain("expense");
    });

    it("says what came back as the last segment, and nothing when nothing came back", () => {
      const { container } = draw([
        row({
          envelope_id: "e1",
          spent_amount: 188,
          refunded_amount: 12,
          planned_amount: 210,
          planned_count: 1,
        }),
        row({ envelope_id: "e2", category_id: "cat_2", category_name: "Rent", spent_amount: 80 }),
      ]);
      const [withRefund, without] = rowText(container);
      expect(withRefund).toContain("back");
      expect(withRefund).toContain("12");
      // Last: after the planned segment, never before it.
      expect(withRefund!.indexOf("back")).toBeGreaterThan(withRefund!.indexOf("planned"));
      expect(without).not.toContain("back");
    });

    it("says a refund it could not convert with the dash, never as nothing (#1957)", () => {
      const { container } = draw([row({ spent_amount: null, refunded_amount: null })]);
      expect(rowText(container)[0]).toContain(`${NOT_MEASURED} back`);
    });
  });

  /* HER §6 AND HER ANSWER OF 20 SEPTEMBER 2026: a muted `·` stands between two segments that are
     both there — never first, never last, never with one — with 5px on each side of it. */
  describe("the subline's separator", () => {
    it("puts one dot between two segments and none around a lone one", () => {
      const two = draw([
        row({ opening_balance: 120, planned_amount: 210, planned_count: 1 }),
      ]).container;
      expect((rowText(two)[0]!.match(/·/g) ?? []).length).toBe(1);
      expect(rowText(two)[0]!.indexOf("·")).toBeGreaterThan(rowText(two)[0]!.indexOf("August"));

      const one = draw([row({ opening_balance: 120 })]).container;
      expect(rowText(one)[0]).not.toContain("·");

      const none = draw([row({})]).container;
      expect(rowText(none)[0]).not.toContain("·");
    });

    it("puts two dots between three segments, at 5px on each side", () => {
      const { container } = draw([
        row({ opening_balance: 120, planned_amount: 210, planned_count: 1, refunded_amount: 12 }),
      ]);
      expect((rowText(container)[0]!.match(/·/g) ?? []).length).toBe(2);
      const subline = rows(container)[0]!.querySelector(".gap-\\[5px\\]");
      expect(subline).not.toBeNull();
    });
  });

  it("names what the previous close carried in, and says nothing when it carried nothing", () => {
    /* Her V6: never "from August EUR 0". A zero that was never carried is not a fact. */
    const carried = draw([row({ opening_balance: 120 })]).container;
    expect(rowText(carried)[0]).toContain("August");

    const fresh = draw([row({ opening_balance: 0 })]).container;
    expect(rowText(fresh)[0]).not.toContain("August");
  });

  describe("the target column", () => {
    const withTarget = (over: Partial<EnvelopeRow>) => draw([row(over)]).container;
    /** The target cell's lines, top to bottom: the row's sixth cell, after the box, the name and
     *  the three figures. Read apart, because the row's own text also holds the name and figures. */
    const targetLines = (over: Partial<EnvelopeRow>) => {
      const cell = rows(withTarget(over))[0]?.children[5];
      return [...(cell?.children ?? [])].map((line) => line.textContent ?? "");
    };

    it("reads the amount through its kind, because one figure means eight things (#2077)", () => {
      const firstLine = (over: Partial<EnvelopeRow>) => targetLines(over)[0] ?? "";
      const lines = {
        monthly: firstLine({ target_amount: 85, target_type: "monthly" }),
        refill: firstLine({ target_amount: 500, target_type: "refill" }),
        weekly: firstLine({ target_amount: 28, target_type: "weekly" }),
        weeklyRefill: firstLine({ target_amount: 60, target_type: "weeklyRefill" }),
        yearly: firstLine({ target_amount: 900, target_type: "yearly", target_date: "2027-03-01" }),
        yearlySetAside: firstLine({ target_amount: 600, target_type: "yearlySetAside" }),
        byDate: firstLine({
          target_amount: 1200,
          target_type: "byDate",
          target_date: "2026-12-01",
        }),
        balance: firstLine({ target_amount: 5000, target_type: "balance" }),
      };
      expect(lines.monthly).toContain("/ mo");
      expect(lines.refill).toContain("up to");
      expect(lines.weekly).toContain("/ week");
      expect(lines.weeklyRefill).toBe(`up to ${formatEur(60, "row")} / week`);
      expect(lines.yearly).toContain("/ yr ·");
      expect(lines.yearlySetAside).toBe(`${formatEur(600, "row")} / yr aside`);
      expect(lines.byDate).toContain("Dec 2026");
      /* THE BALANCE WORDING IS ONE KIND'S, and every other kind falling into it is the defect:
         a weekly top-up and a yearly set-aside read "€ X balance", a target with no date. */
      const readAsBalance = Object.entries(lines).filter(([, line]) => line.includes("balance"));
      expect(readAsBalance.map(([kind]) => kind)).toEqual(["balance"]);
    });

    it("says how far behind a weekly top-up is, and nothing once it is topped up (#2077)", () => {
      const weeklyRefill = { target_amount: 60, target_type: "weeklyRefill" } as const;
      const behind = targetLines({ ...weeklyRefill, target_needed: 20 });
      expect(behind[1]).toContain("still needed");
      expect(behind[1]).toContain(formatEur(20, "row"));

      const met = targetLines({ ...weeklyRefill, target_needed: 0 });
      expect(met).toHaveLength(1);
      expect(met.join(" ")).not.toMatch(/still needed|on track|% reached/);

      expect(targetLines({ ...weeklyRefill, target_needed: null })[1]).toBe(NOT_MEASURED);
    });

    it("says how far behind a yearly set-aside is, never on track with no date (#2077)", () => {
      const yearlySetAside = { target_amount: 600, target_type: "yearlySetAside" } as const;
      const behind = targetLines({ ...yearlySetAside, target_needed: 50 });
      expect(behind[1]).toContain("still needed");
      expect(behind[1]).toContain(formatEur(50, "row"));

      const met = targetLines({ ...yearlySetAside, target_needed: 0, target_date: null });
      expect(met).toHaveLength(1);
      expect(met.join(" ")).not.toMatch(/still needed|on track|% reached/);
    });

    it("names the date a dated target is due", () => {
      const text = rowText(
        withTarget({ target_amount: 1200, target_type: "byDate", target_date: "2026-12-01" }),
      )[0];
      expect(text).toContain("Dec 2026");
    });

    it("prints an em-dash where no kind was ever chosen", () => {
      /* An amount with no kind cannot be read, so the column says so rather than guessing one. */
      const text = rowText(withTarget({ target_amount: 600, target_type: null }))[0];
      expect(text).toContain("—");
    });

    it("says nothing about a met target, because reached does not appear", () => {
      /* Hers, and it is what keeps the column readable: the reader is looking for the rows that
         are behind, and a second line under every row is a column of noise. */
      const text = rowText(
        withTarget({ target_amount: 85, target_type: "monthly", target_needed: 0 }),
      )[0];
      expect(text).not.toContain("still needed");
    });

    it("says how far behind a monthly target is", () => {
      const text = rowText(
        withTarget({ target_amount: 85, target_type: "monthly", target_needed: 20 }),
      )[0];
      expect(text).toContain("still needed");
      expect(text).toContain("20");
    });

    it("reports the rate a dated target is saving at rather than calling it behind", () => {
      /* A `byDate` target is never "behind": it is saving toward a date, and what a reader needs
         is the monthly rate that gets it there. */
      const text = rowText(
        withTarget({
          target_amount: 1200,
          target_type: "byDate",
          target_date: "2026-12-01",
          target_needed: 300,
        }),
      )[0];
      expect(text).toContain("on track");
      expect(text).toContain("300");
    });

    it("reports a balance target as a share of itself", () => {
      const text = rowText(
        withTarget({ target_amount: 5000, target_type: "balance", available_amount: 2500 }),
      )[0];
      expect(text).toContain("50% reached");
    });

    it("states no share and no verdict on a withheld figure (#1850)", () => {
      const balance = rowText(
        withTarget({ target_amount: 5000, target_type: "balance", available_amount: null }),
      )[0];
      expect(balance).not.toContain("% reached");
      const monthly = rowText(
        withTarget({ target_amount: 85, target_type: "monthly", target_needed: null }),
      )[0];
      expect(monthly).toContain(NOT_MEASURED);
    });
  });

  describe("selecting rows (her §8)", () => {
    it("shows the band the moment one box is ticked, and clears again", async () => {
      const user = userEvent.setup();
      const { container } = draw([row({}), row({ envelope_id: "e2", category_id: "cat_2" })]);

      await user.click(screen.getAllByRole("checkbox")[0]!);
      expect(container.textContent).toContain("1 envelope selected");

      await user.click(screen.getByRole("button", { name: /clear/i }));
      expect(container.textContent).not.toContain("selected");
    });

    it("does NOT open the row when the box is ticked, which is her whole instruction", async () => {
      /* "Klik op het vakje opent de rij niet — die stopPropagation is de hele opdracht." Ticking a
         box and opening the detail are two different intentions, and one swallowing the other is
         the defect she named. */
      const user = userEvent.setup();
      const { container } = draw([row({})]);

      await user.click(screen.getAllByRole("checkbox")[0]!);

      expect(rows(container)[0]).toHaveAttribute("aria-expanded", "false");
      expect(container.textContent).toContain("1 envelope selected");
    });

    it("still opens the row when the row itself is clicked", async () => {
      /* The other half: the stopPropagation must not have cost the row its own click. */
      const user = userEvent.setup();
      const { container } = draw([row({})]);

      await user.click(rows(container)[0]!);

      expect(rows(container)[0]).toHaveAttribute("aria-expanded", "true");
    });
  });

  it("foots the list with every envelope, including the ones a filter hid", async () => {
    /* The foot is about the month, not about the chips. A total that moved with the filter would
       be a different answer to "what does this month look like" for every press. */
    const { container } = draw([
      row({ envelope_id: "e1", budgeted_amount: 480, available_amount: 268, target_needed: 0 }),
      row({
        envelope_id: "e2",
        category_id: "cat_2",
        budgeted_amount: 120,
        available_amount: -29,
        target_needed: 132,
      }),
    ]);

    await userEvent.click(screen.getByRole("button", { name: "Red" }));

    expect(rows(container)).toHaveLength(1);
    expect(container.textContent).toContain("600"); // 480 + 120
    expect(container.textContent).toContain("132 needed");
  });

  /* ONE WITHHELD ROW WITHHOLDS THE SUM (#1581). A row whose spend could not be converted arrives
     with Spent and Available as null, and the foot and the group's heading added it as nothing:
     the rows that could be converted, printed as the whole. */
  it("foots a withheld row as unknown, not as nothing", () => {
    const { container } = draw([
      row({ ...daily, envelope_id: "e1" }),
      row({
        ...daily,
        envelope_id: "e2",
        category_id: "cat_2",
        category_name: "Abroad",
        budgeted_amount: 120,
        spent_amount: null,
        available_amount: null,
      }),
    ]);
    const figures = (selector: string) =>
      [...container.querySelectorAll(`${selector} span.num`)].map((cell) => cell.textContent);
    // Budgeted is stored and never withheld, so it still adds up: 480 + 120.
    const expected = [formatEur(600, "row"), NOT_MEASURED, NOT_MEASURED];
    expect(figures("[data-group-row]")).toEqual(expected);
    expect(figures(".bg-bg-tint")).toEqual(expected);
  });

  /* #2058: THE FOOT'S SPENT OPENS THE BOARD'S OWN TRACE, one line per envelope, as the help says.
     It was plain text, and only the dashboard's card opened `budget_spent.v1`. */
  describe("the foot's Spent", () => {
    const groceriesAndFuel = [
      row({
        envelope_id: "e1",
        category_id: "cat_groceries",
        category_name: "Groceries",
        spent_amount: 50,
      }),
      row({ envelope_id: "e2", category_id: "cat_fuel", category_name: "Fuel", spent_amount: 30 }),
    ];

    it("opens onto one line per envelope, and the lines add up to the foot", async () => {
      const user = userEvent.setup();
      const { container } = draw(groceriesAndFuel, {
        total_spent: 80,
        total_spent_trace: boardSpentTrace([
          ["cat_groceries", "Groceries", 50],
          ["cat_fuel", "Fuel", 30],
        ]),
      });
      const printed = figureOf(footSpent(container));

      await user.click(
        within(footOf(container)).getByRole("button", { name: "How Spent is calculated" }),
      );

      const lines = stepLines(await screen.findByTestId("figure-panel-body"));
      expect(lines.map((line) => line.label)).toEqual(["Groceries", "Fuel"]);
      expect(printed).toBe(80);
      expect(lines.reduce((sum, line) => sum + line.amount, 0)).toBe(printed);
    });

    it("prints the dash with nothing to open when a row's spend is withheld", () => {
      const { container } = draw(
        [
          groceriesAndFuel[0]!,
          { ...groceriesAndFuel[1]!, spent_amount: null, available_amount: null },
        ],
        { total_spent: null, total_spent_trace: WITHHELD_SPENT_TRACE },
      );

      expect(footSpent(container)).toBe(NOT_MEASURED);
      expect(within(footOf(container)).queryByRole("button")).toBeNull();
    });

    it("stays plain text when the board withholds its Spent while the rows still add up", () => {
      /* THE BOARD-WIDE WITHHOLD: a currency with no rate in a category outside every envelope
         withholds `total_spent` and its trace, and every row keeps a figure. A panel that says
         "cannot be converted" beside a printed sum would be two answers to one question. */
      const { container } = draw(groceriesAndFuel, {
        total_spent: null,
        total_spent_trace: WITHHELD_SPENT_TRACE,
      });

      expect(footSpent(container)).toBe(formatEur(80, "row"));
      expect(within(footOf(container)).queryByRole("button")).toBeNull();
    });
  });

  /* WHAT IS STILL COMING -- her §6 subline, built on 9 September 2026. A scheduled transaction
     belongs in the plan: the envelope shows what is coming, an under-funded one says so, and
     auto-assign funds it. Here
     an envelope holding EUR 90 with a EUR 210 direct debit four days out looked like an envelope
     that was fine. */
  describe("what an envelope still has coming", () => {
    it("prints it beside the name, and never as a zero", () => {
      const { container } = draw([
        row({ envelope_id: "e1", planned_amount: 210, planned_count: 1 }),
        row({ envelope_id: "e2", category_id: "cat_2", category_name: "Rent" }),
      ]);

      const [withPlan, without] = rowText(container);
      expect(withPlan).toContain("planned");
      /* NOT "€ 0 planned" on the other row. A zero here is not a quiet nothing -- it is a claim
         that a charge is coming and costs nothing, which is a fact nobody established. */
      expect(without).not.toContain("planned");
    });

    /* A PART IS NOT THE WHOLE (#1781). A charge with no euro price is left out of
       `planned_amount`, so EUR 210 with one of those beside it is EUR 210 and an unknown amount.
       The row printed the 210 as all that was coming, and printed nothing when the unpriced charge
       was the only one. */
    it("prints a dash where a planned charge has no euro price", () => {
      const { container } = draw([
        row({ envelope_id: "e1", planned_amount: 210, planned_count: 2, planned_unmeasured: true }),
        row({
          envelope_id: "e2",
          category_id: "cat_2",
          category_name: "Rent",
          planned_count: 1,
          planned_unmeasured: true,
        }),
      ]);

      const [part, unpriced] = rowText(container);
      expect(part).toContain("— planned");
      expect(part).not.toContain("210");
      expect(unpriced).toContain("— planned");
    });

    it("does not warn against an available that is withheld (#1850)", () => {
      const { container } = draw([
        row({ planned_amount: 210, planned_count: 1, available_amount: null }),
      ]);
      expect(rows(container)[0]!.querySelector(".text-warn")).toBeNull();
    });

    it("warns only when it does not fit, because a payment you can cover is not news", () => {
      const { container } = draw([
        row({ envelope_id: "e1", available_amount: 90, planned_amount: 210, planned_count: 1 }),
        row({
          envelope_id: "e2",
          category_id: "cat_2",
          available_amount: 400,
          planned_amount: 210,
          planned_count: 1,
        }),
      ]);

      const drawn = rows(container);
      expect(drawn, "both rows are on the board before either is read").toHaveLength(2);
      expect(
        drawn[0]?.querySelector(".text-warn"),
        "EUR 210 out of an envelope holding EUR 90 is the case this line exists for",
      ).not.toBeNull();
      expect(
        drawn[1]?.querySelector(".text-warn"),
        "and EUR 210 out of EUR 400 is not worth a colour",
      ).toBeNull();
    });
  });
});

describe("her §6: the chips bar is the card's first row", () => {
  /* MEASURED AS CLASSES, and the limit is the same one every layout assertion here carries: jsdom
     does no layout, so what this can see is the rules that produce her bar and not the bar. What
     it catches is the tidy-up that moves the chips back above the card, or gives them a ground of
     their own — both of which look harmless in a diff. */

  const bar = (c: HTMLElement) =>
    c.querySelector("button[aria-pressed]")?.parentElement as HTMLElement;

  it("sits inside the card, above the column headings, with nothing above it", () => {
    const { container } = draw([row({})]);
    const card = container.querySelector(".rounded-\\[14px\\]") as HTMLElement;
    expect(card, "the card must be findable").not.toBeNull();

    expect(card.contains(bar(container)), "the bar is INSIDE the card border").toBe(true);
    expect(
      bar(container).className,
      "and carries no ground of its own — the card's surface runs through it",
    ).not.toMatch(/\bbg-/);
    expect(
      bar(container).className,
      'nothing above it: "de kaartrand is de bovenkant"',
    ).not.toMatch(/border-t/);
    expect(
      bar(container).className,
      "not sticky — it is a state, not a control you need on the way down",
    ).not.toContain("sticky");
  });

  it("keeps her padding, so the first chip stands on the line of the rows", () => {
    const { container } = draw([row({})]);
    /* 11px 22px 11px 16px — the 16px left indent is the same one every row below it uses, which
       is what puts the first chip on the checkbox line rather than near it. */
    expect(bar(container).className).toContain("py-[11px]");
    expect(bar(container).className).toContain("pl-[16px]");
    expect(bar(container).className).toContain("pr-[22px]");
    expect(bar(container).className).toContain("gap-[5px]");
  });

  it("gives every chip her measures, and fills only the one that is on", async () => {
    const { container } = draw([row({})]);
    const chips = [...container.querySelectorAll("button[aria-pressed]")];
    expect(chips, "four filters").toHaveLength(4);

    for (const chip of chips) {
      /* HER 11 ROUNDS TO 11.5 — the ladder has no 11 and her own rounding table says so.
         Asserting her literal number here would pin a size the type-ladder gate refuses. */
      expect(chip.className).toContain("text-[11.5px]");
      expect(chip.className).toContain("px-[11px]");
      expect(chip.className).toContain("py-[5px]");
      expect(chip.className, "radius 999 is `rounded-pill` here").toContain("rounded-pill");
    }
    const on = chips.filter((c) => c.getAttribute("aria-pressed") === "true");
    expect(on, "exactly one is on").toHaveLength(1);
    expect(on[0]!.className, "filled in ink with light text").toContain("bg-text-primary");
    const off = chips.filter((c) => c.getAttribute("aria-pressed") !== "true");
    for (const chip of off) {
      expect(chip.className, "the others are a border and nothing else").toContain("border");
      expect(chip.className).not.toContain("bg-text-primary");
    }
  });
});

/* THE BOARD NAMES ITS BASE, and the foot and the group heads add on that grid (#1850): a dinar
   board that answered before `/region` was added on the euro's grid, and the memo kept it. */
describe("the envelope list on a dinar board whose region answers late", () => {
  afterEach(() => setInstallationRegion({ ...DEFAULT_REGION }));

  it("adds the foot and the group heads on the board's grid", () => {
    // 0.245 + 0.250 is 0.495 dinar (KWD 0 whole); on the euro's grid 0.25 + 0.25 (KWD 1).
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: {
        base_currency: "KWD",
        month_key: "2026-09",
        items: [
          row({ ...daily, envelope_id: "e1", budgeted_amount: 0.245 }),
          row({ ...daily, envelope_id: "e2", category_id: "cat_2", budgeted_amount: 0.25 }),
        ],
      },
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
    const { container, rerender } = render(<BudgetsList monthKey="2026-09" />);
    act(() => setInstallationRegion({ ...DEFAULT_REGION, country: "KW", baseCurrency: "KWD" }));
    rerender(<BudgetsList monthKey="2026-09" />);

    const head = groupText(container)[0]!;
    expect(head).toContain(formatEur(0.495, "row", "KWD"));
    expect(head).not.toContain(formatEur(0.5, "row", "KWD"));
    expect(container.textContent).not.toContain(formatEur(0.5, "row", "KWD"));
  });
});
