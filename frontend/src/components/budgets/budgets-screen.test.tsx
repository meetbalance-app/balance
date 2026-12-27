import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * THE SCREEN AROUND THE BLOCKS.
 *
 * Each block is pinned in its own file — the head in `budgets-header.test.tsx`, the bar in
 * `budgets-assign-bar.test.tsx`, the list in `budgets-list.test.tsx`. What this file is for is the
 * screen itself: that `/budgets` is the designer's page with those blocks in her order, and that
 * it calls itself by the word the chrome row and the palette use.
 *
 * IT REPLACES `budgets-page.test.tsx`, which asserted `PageHead` and that the head carried no
 * control. The second was true of the page that existed and is not true of this one: the head
 * carries a month picker on purpose. What survives from that file is the REASON behind its third
 * case — ONE Help per screen — and that is measured below by counting the anchors rather than by
 * looking for a single absence, which is a test that also passes when there are none.
 *
 * The bar and the list are stubbed out on purpose. Rendering the real ones here would measure them
 * twice and make this file fail for reasons that have nothing to do with the screen around them.
 */
vi.mock("@/components/budgets/budgets-assign-bar", () => ({
  BudgetsAssignBar: () => <div data-testid="the-assign-bar" />,
}));
vi.mock("@/components/budgets/budgets-list", () => ({
  BudgetsList: () => <div data-testid="the-list" />,
}));

/* THE BOARD IS THE ONLY HOOK THIS FILE STANDS IN FOR, and only for the case that needs a value on
   it: the first month reaches the picker THROUGH the screen, so a test of the head alone cannot
   see the wiring. The other cases run against the real hook, whose query never resolves here —
   which is the screen's own empty state and exactly what the fourth case is about. */
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useBudgetEnvelopes: vi.fn(() => ({ data: undefined, isLoading: true })),
}));

/* PARTIAL, and only `monthKeyOf`: it decides which month the screen OPENS on. `monthStanding` and
   everything else stay real, so the kicker below is derived by the code under test. */
vi.mock("@/lib/budget-month", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  monthKeyOf: vi.fn(
    (when: Date) => `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, "0")}`,
  ),
}));

import * as budgetMonth from "@/lib/budget-month";
import * as useApi from "@/hooks/use-api";
import { BudgetsScreen } from "./budgets-screen";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";
import { boardSpentTrace, stepLines } from "@/test/figure-panel";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/budgets/envelopes/unclosed-months": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
  }),
);

describe("the budgets screen", () => {
  it("heads the page with the app's head, under the screen's own name", () => {
    const { container } = render(<BudgetsScreen />);

    const head = container.querySelector("[data-page-head]");
    expect(head).not.toBeNull();
    /* `settingsEnvelopes.navTitle` — the same key as the chrome link and the palette entry.
       THE WORD CHANGED ON 10 SEPTEMBER 2026, the key did not. This screen and the dashboard's
       Budgets card were both called Budgets in all 22 locales while being two different systems,
       so the screen took the name the key had always given it. The card kept Budgets, and the old
       word survives as a search keyword in the palette so nobody loses the route. */
    expect(head).toHaveTextContent("Envelopes");
  });

  it("puts her list inside the region the overflow spec measures, with the bar above it", () => {
    /* `#envelopes` used to wrap the board because the board held the table. The table is gone and
       the list is what the overflow spec measures now, so the hook moved with the thing it is
       about. Her §5 bar stands above it, outside that region. */
    const { container } = render(<BudgetsScreen />);

    const region = container.querySelector("#envelopes");
    expect(region).not.toBeNull();
    expect(region?.querySelector("[data-testid='the-list']")).not.toBeNull();
    const bar = container.querySelector("[data-testid='the-assign-bar']");
    expect(bar).not.toBeNull();
    expect(region?.contains(bar!)).toBe(false);
  });

  it("carries no help mark outside its envelope board, and none in the head", () => {
    /* THE DUPLICATE THIS SCREEN SHIPPED ONCE. The old board's card carried a Help mark and the
       head carried one too, a hundred pixels apart. The card is gone — so the assertion is a
       COUNT. The version this replaces looked for `/help/budgets-and-envelopes`, a path
       `HelpLink` has never produced (it writes `/help?p=…`), so it passed on a screen with two of
       them and would pass on one with none.

       AND THE MARK LEFT THE HEAD ON 10 SEPTEMBER 2026 — the owner's ruling, and this assertion
       flipped with it. Her §2 did put it in the head, and the head's own note filed the tension
       the day it went in: Reports and Help each put ONE element in that slot, and this was the
       first head with two, a month picker and a help link sharing a row. It now stands with the
       sentence that explains the screen, which is where a reader looks for more of it.

       AND IT LEFT THE HEAD'S PARAGRAPH TOO, on 12 September 2026, when the owner struck the
       sub-text under Help, Reports and Envelopes: *"de Help bovenin bij enveloppen mag weg."* With
       the sentence gone the paragraph held one word, so the mark moved on to the envelope board's
       own `<h2>` — which this file MOCKS.

       SO THE COUNT HERE IS NOW ZERO, AND THAT IS NOT THE ASSERTION GOING SOFT. What this test can
       still see is every part of the screen that is not the list, and the defect it was written
       for — a second mark a hundred pixels from the first — lives exactly there. The claim it can
       no longer make, that ONE route out of this screen exists, moved to
       `day-one-links.test.tsx`, which renders `BudgetsList` for real and fails if the link is
       deleted. Between them the pair still says "exactly one, and not up here". */
    const { container } = render(<BudgetsScreen />);

    const marks = container.querySelectorAll('a[href="/help?p=budgets-and-envelopes"]');
    expect(marks).toHaveLength(0);
    expect(
      container.querySelector("[data-page-head]")?.querySelector("a[href^='/help']"),
    ).toBeNull();
  });

  it("still shows the month it is standing in when the board has nothing to say", () => {
    /* The screen renders before the board's query resolves, and on a fresh install it may never
       resolve to anything. The head is derived from the calendar, not from the board, so it has a
       month either way — an empty screen that cannot say which month it is showing is the one
       state that makes every figure under it unreadable. */
    const { container } = render(<BudgetsScreen />);

    const kicker = container.querySelector(".label-micro")?.textContent ?? "";
    expect(kicker).toMatch(/\d{4}/);
    expect(kicker).toContain("0 envelopes");
  });

  it("hands the board's first month to the picker, which is where the paging back stops", async () => {
    /* THE WIRING A HEAD-ONLY TEST CANNOT SEE. Her §9, point 5: the picker pages back to the first
       month with a transaction or a budget and no further. The floor is a property of the
       INSTALLATION and it arrives on the board, so the screen is the only place where "the board
       said June" and "the picker refuses May" meet.

       THESE TWO CASES USED TO BE ABOUT A CLOSE DATE — the kicker read "afgesloten op 1 september",
       and the second case was about dropping the clause where no close had happened. Both went
       with the close itself (her §10); what survives is the shape of the test, which is that a
       field on the board reaches the control that needs it. */
    const user = userEvent.setup();
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: { items: [], hidden: [], first_month: "2026-06", open_count: 0, closed_count: 0 },
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
    vi.mocked(budgetMonth.monthKeyOf).mockReturnValue("2026-09");

    render(<BudgetsScreen />);
    await user.click(screen.getByRole("button", { name: "Month" }));

    expect(await screen.findByRole("button", { name: /^June$/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^May$/ })).toBeDisabled();
  });

  it("pages as far back as it always did while the board is still answering", async () => {
    /* Null is "not known yet", never "there is nothing": a floor invented from an empty response
       would lock a reader out of their own history for as long as the request takes. */
    const user = userEvent.setup();
    /* SET BACK EXPLICITLY. `mockReturnValue` from the case above outlives it — `clearMocks` clears
       CALLS, not implementations — so leaving this out measures the previous case's board and the
       assertion passes or fails for a reason that has nothing to do with this one. */
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: undefined,
      isLoading: true,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
    vi.mocked(budgetMonth.monthKeyOf).mockReturnValue("2026-09");

    render(<BudgetsScreen />);
    await user.click(screen.getByRole("button", { name: "Month" }));

    expect(await screen.findByRole("button", { name: /^May$/ })).toBeEnabled();
  });

  it("says nothing carried in when one envelope's carry-in is withheld (#1850)", () => {
    const envelope = (category_id: string, opening_balance: number | null) => ({
      category_id,
      category_name: category_id,
      opening_balance,
      budgeted_amount: 100,
      spent_amount: 50,
      available_amount: opening_balance === null ? null : opening_balance + 50,
      target_amount: null,
      target_type: null,
    });
    const answer = (second: number | null) =>
      ({
        data: {
          items: [envelope("cat_a", 100), envelope("cat_b", second)],
          hidden: [],
          first_month: null,
          open_count: 2,
          closed_count: 0,
        },
        isLoading: false,
      }) as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>;
    vi.mocked(budgetMonth.monthKeyOf).mockReturnValue("2026-09");

    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue(answer(50));
    expect(render(<BudgetsScreen />).container.textContent).toMatch(/of which/);

    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue(answer(null));
    expect(render(<BudgetsScreen />).container.textContent).not.toMatch(/of which/);
  });

  it("opens the Spent gauge onto the board's own envelope lines (#2058)", async () => {
    /* THE WIRING THE GAUGE'S OWN TEST CANNOT SEE: the trace arrives on the board, and only the
       screen hands it to the gauge. The list is stubbed here, so the one Spent control is the
       gauge's. */
    const user = userEvent.setup();
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: {
        items: [],
        hidden: [],
        first_month: null,
        open_count: 0,
        closed_count: 0,
        total_spent: 80,
        total_spent_trace: boardSpentTrace([
          ["cat_groceries", "Groceries", 50],
          ["cat_fuel", "Fuel", 30],
        ]),
      },
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
    vi.mocked(budgetMonth.monthKeyOf).mockReturnValue("2026-09");

    render(<BudgetsScreen />);
    await user.click(screen.getByRole("button", { name: "How Spent is calculated" }));

    const lines = stepLines(await screen.findByTestId("figure-panel-body"));
    expect(lines.map((line) => line.label)).toEqual(["Groceries", "Fuel"]);
    expect(lines.reduce((sum, line) => sum + line.amount, 0)).toBe(80);
  });

  it("puts the line for what fell outside the envelopes under her list", () => {
    /* #1079, F29, her answer of 20 September 2026: one line UNDER the board, not a block on it.
       The line reads the board itself; what this measures is where the screen mounts it — inside
       the board's region and after the list, never above it. */
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: {
        items: [],
        hidden: [],
        first_month: null,
        open_count: 0,
        closed_count: 0,
        outside_category_ids: ["cat_hobby"],
        outside_spent: 40,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
    vi.mocked(budgetMonth.monthKeyOf).mockReturnValue("2026-09");

    const { container } = render(<BudgetsScreen />);

    const region = container.querySelector("#envelopes");
    const list = region?.querySelector("[data-testid='the-list']");
    const line = region?.querySelector("[data-outside-envelopes]");
    expect(list).not.toBeNull();
    expect(line).not.toBeNull();
    const children = Array.from(region!.children);
    expect(children.indexOf(line!)).toBeGreaterThan(children.indexOf(list!));
  });
});
