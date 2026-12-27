import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { BudgetsGauges } from "./budgets-gauges";
import type { MonthStanding } from "@/lib/budget-month";
import { NOT_MEASURED } from "@/lib/utils";
import { WITHHELD_SPENT_TRACE, boardSpentTrace, figureOf, stepLines } from "@/test/figure-panel";

/**
 * The four gauges (her §4), and the cases that matter are the ones where a figure is ABSENT rather
 * than small. Every one of the three withheld states has a way of turning into a confident zero,
 * and a zero is an answer.
 */
const RUNNING: MonthStanding = { state: "current", day: 7, days: 30, fresh: false };

function draw(over: Partial<Parameters<typeof BudgetsGauges>[0]> = {}) {
  return render(
    <BudgetsGauges
      budgeted={3945}
      spent={2137}
      available={5008}
      toTarget={234}
      targetsWithoutKind={0}
      cost={4310}
      expectedIncome={4520}
      openingTotal={3200}
      planTotal={4080}
      envelopeCount={16}
      monthKey="2026-09"
      standing={RUNNING}
      {...over}
    />,
  );
}

/** Read a cell by its label, so a reordering of the grid does not silently move an assertion. */
const cell = (container: HTMLElement, label: string) => {
  const head = [...container.querySelectorAll(".label-micro")].find(
    (node) => node.textContent?.trim() === label,
  );
  return head?.parentElement?.textContent ?? "";
};

/** The figure alone, without the label above it or the subline under it. */
const figure = (container: HTMLElement, label: string) => {
  const head = [...container.querySelectorAll(".label-micro")].find(
    (node) => node.textContent?.trim() === label,
  );
  return head?.nextElementSibling?.textContent ?? "";
};

const SPENT_TRACE = boardSpentTrace([
  ["cat_groceries", "Groceries", 50],
  ["cat_fuel", "Fuel", 30],
]);

describe("the four gauges", () => {
  it("names all four and puts the right figure under each", () => {
    const { container } = draw();
    expect(cell(container, "Budgeted")).toContain("3,945");
    expect(cell(container, "Spent")).toContain("2,137");
    expect(cell(container, "Available")).toContain("5,008");
    expect(cell(container, "To target")).toContain("234");
  });

  it("counts the envelopes under Budgeted and the month's progress under Spent", () => {
    const { container } = draw();
    expect(cell(container, "Budgeted")).toContain("16 envelopes");
    // 2137 of 3945 is 54%, and the day is what makes that percentage readable.
    expect(cell(container, "Spent")).toContain("54%");
    expect(cell(container, "Spent")).toContain("day 7 of 30");
  });

  it("says the month has not been spent in rather than printing 0%", () => {
    const { container } = draw({ spent: 0 });
    expect(cell(container, "Spent")).toContain("not started yet");
    expect(cell(container, "Spent")).not.toContain("0%");
  });

  it("treats a rounding crumb as nothing spent", () => {
    /* Amounts are floats (ADR-0003). Half a cent is the floor the designer set for the same reason
       elsewhere: below it there is nothing a reader would call something. */
    const { container } = draw({ spent: 0.004 });
    expect(cell(container, "Spent")).toContain("not started yet");
  });

  it("lets a past month's day counter run full instead of changing register", () => {
    /* HER §4, V3 of 9 September: *"in de peiling Besteed vervalt de derde subregel — maand
       afgesloten wordt 31 van 31 dagen, zodat de dagteller volloopt in plaats van van register te
       wisselen."* The old sentence was a different KIND of sentence in the same slot, and it
       stopped being true when the close went. September has 30 days, so the pair is 30 of 30. */
    const { container } = draw({ standing: { state: "past" } });
    expect(cell(container, "Spent")).toContain("day 30 of 30");
    expect(cell(container, "Spent")).not.toContain("closed");
  });

  it("drops the Spent subline entirely when the figure is withheld", () => {
    /* `total_spent` is null when a currency in the month has no rate. A percentage of a number the
       screen does not have would be an answer where it has none — and "0%" under an em-dash is the
       most confident wrong thing this card could say. */
    const { container } = draw({ spent: null });
    const spent = cell(container, "Spent");
    expect(spent).not.toContain("%");
    expect(spent).not.toContain("day 7 of 30");
  });

  it("names what the previous close carried in, under Available", () => {
    const { container } = draw();
    expect(cell(container, "Available")).toContain("3,200");
    expect(cell(container, "Available")).toContain("August");
  });

  it("says nothing under Available when nothing was carried in", () => {
    /* Hers: the line is empty at a zero opening balance. "€ 0 from August" is not a fact — nothing
       was carried, so there is nothing to report. */
    const { container } = draw({ openingTotal: 0 });
    expect(cell(container, "Available")).not.toContain("August");
  });

  it("says the targets are met rather than printing a nothing", () => {
    const { container } = draw({ toTarget: 0 });
    expect(cell(container, "To target")).toContain("all met");
    expect(cell(container, "To target")).not.toContain("across all envelopes");
  });

  it("counts a crumb short as met, because a met target shows no second line", () => {
    const { container } = draw({ toTarget: 0.004 });
    expect(cell(container, "To target")).toContain("all met");
  });

  it("says a target has no kind rather than calling it met", () => {
    /* Every target set before the six kinds existed carries an amount and no kind, so it needs
       nothing — and "all met" would read as being on course when nothing was ever asked. */
    const { container } = draw({ toTarget: 0, targetsWithoutKind: 3 });
    expect(cell(container, "To target")).toContain("3 targets have no kind yet");
    expect(cell(container, "To target")).not.toContain("all met");
  });

  it("counts one of them in the singular", () => {
    const { container } = draw({ toTarget: 0, targetsWithoutKind: 1 });
    expect(cell(container, "To target")).toContain("1 target has no kind yet");
  });

  it("still withholds the subline when the figure itself is withheld", () => {
    const { container } = draw({ toTarget: null, targetsWithoutKind: 2 });
    expect(cell(container, "To target")).not.toContain("no kind yet");
  });

  it("gives Available its own way into the figure behind it", () => {
    /* The old board held the only control onto `budget_board.v1`; it came out with the duplicate
       totals row, so the way in lives on the gauge that prints the figure now. */
    const { container } = draw();
    expect(within(container).getByRole("button", { name: /Available/i })).toBeInTheDocument();
  });

  /* #2058: the help promises Spent opens as one line per envelope, and only the dashboard's card
     opened `budget_spent.v1`. The board ships the trace; the gauge that prints the figure opens it. */
  it("gives Spent its own way into the envelopes behind it, and they add up to the figure", async () => {
    const user = userEvent.setup();
    const { container } = draw({ spent: 80, spentTrace: SPENT_TRACE });
    const printed = figureOf(figure(container, "Spent"));

    await user.click(within(container).getByRole("button", { name: "How Spent is calculated" }));

    const lines = stepLines(await screen.findByTestId("figure-panel-body"));
    expect(lines.map((line) => line.label)).toEqual(["Groceries", "Fuel"]);
    expect(printed).toBe(80);
    expect(lines.reduce((sum, line) => sum + line.amount, 0)).toBe(printed);
  });

  it("prints a withheld Spent as the dash, with nothing to open", () => {
    const { container } = draw({ spent: null, spentTrace: WITHHELD_SPENT_TRACE });

    expect(figure(container, "Spent")).toBe(NOT_MEASURED);
    expect(within(container).queryByRole("button", { name: "How Spent is calculated" })).toBeNull();
  });

  it("makes no claim about targets when the figure is withheld", () => {
    const { container } = draw({ toTarget: null });
    const target = cell(container, "To target");
    expect(target).not.toContain("all met");
    expect(target).not.toContain("across all envelopes");
  });

  it("keeps the day when nothing is budgeted, because there is no percentage to take", () => {
    /* Dividing by a zero budget would print `Infinity%` or `NaN%`. The day still says where in the
       month the reader is, which is the half of the subline that survives without a denominator. */
    const { container } = draw({ budgeted: 0, spent: 120 });
    const spent = cell(container, "Spent");
    expect(spent).toContain("day 7 of 30");
    expect(spent).not.toContain("Infinity");
    expect(spent).not.toContain("NaN");
  });

  it("says nothing under Spent and To target when there is no envelope (#1538)", () => {
    /* A fresh instance: nothing on the board, so nothing to have started and no target to have
       met. "not started yet" stood beside a dashboard that had spent that month. */
    const { container } = draw({
      budgeted: 0,
      spent: 0,
      available: 0,
      toTarget: 0,
      cost: 0,
      openingTotal: 0,
      planTotal: 0,
      envelopeCount: 0,
    });
    const spent = cell(container, "Spent");
    const target = cell(container, "To target");
    // The cells are found, or the two absences below would prove nothing.
    expect(spent).toContain("Spent");
    expect(target).toContain("To target");
    expect(spent).not.toContain("not started yet");
    expect(target).not.toContain("all met");
  });
});

describe("her §4: the card's leftover height goes into the cells", () => {
  /* MEASURED AS CLASSES, NOT AS PIXELS, and the limit is worth stating: jsdom does no layout, so
     nothing here can see that the four sublines end up on one line. What it CAN see is the three
     rules that make them — the card distributing, the rows splitting evenly, and each cell pushing
     its own subline down — and those are exactly what a later tidy-up would remove without
     noticing. Her ruling of 11 September 2026: "de restruimte van de peilingenkaart gaat naar de
     cellen: gelijke rijen, subregel op de bodem." */

  it("lets the card fill its row and hands that height to the grid", () => {
    const { container } = draw();
    const card = container.firstElementChild as HTMLElement;

    expect(card.className, "the card is a column, or it has nothing to distribute").toContain(
      "flex-col",
    );
    expect(card.className, "and it takes the height its neighbour sets").toContain("h-full");

    const grid = card.querySelector(".grid") as HTMLElement;
    expect(grid, "the 2x2 grid must be findable").not.toBeNull();
    expect(grid.className, "the grid takes what is left after the cost line").toContain("flex-1");
    expect(
      grid.className,
      "two rows of equal height, which is what 'gelijke rijen' means",
    ).toContain("grid-rows-2");
  });

  it("puts every subline on its own cell's floor", () => {
    const { container } = draw();
    const heads = [...container.querySelectorAll(".label-micro")];
    expect(heads.length, "four cells, or this loop proves nothing").toBe(4);

    for (const head of heads) {
      const cellEl = head.parentElement as HTMLElement;
      expect(cellEl.className, `${head.textContent} is a column`).toContain("flex-col");
      const sub = cellEl.lastElementChild as HTMLElement;
      expect(sub.className, `${head.textContent}'s subline sits on the floor`).toContain("mt-auto");
      /* THE MINIMUM GAP LIVES ON THE FIGURE, not on the subline: two rules for one margin is a
         coin toss over which the build emits last, and the first draft of this had both. */
      expect(sub.className, "and it sets no second top margin of its own").not.toMatch(/mt-\[/);
    }
  });
});

describe("what this month costs (her decision 1)", () => {
  /* HERS, 10 September: a sentence under the four rather than a fifth cell, because it answers a
     different question — *"je kijkt er één keer naar en dan begin je"*. */

  it("is a sentence under the four and not a fifth cell", () => {
    const { container } = draw();

    expect(container.textContent).toContain("This month costs");
    /* FIVE CELLS WOULD PASS THE TEXT ASSERTION ABOVE. The grid is what she ruled on, so the grid
       is what is measured: four `.label-micro` heads in it, and the sentence outside it. */
    const grid = container.querySelector(".grid");
    expect(grid?.querySelectorAll(".label-micro")).toHaveLength(4);
    expect(grid?.textContent).not.toContain("This month costs");
  });

  it("leaves the margin to the reader while the income covers the month", () => {
    /* Why there is no margin cell, in the designer's words from her round of 10 September 2026:
       *"Het verschil reken je zelf — dat is de marge, en zodra ik hem uitreken wordt hij een derde
       getal dat om een cel gaat vragen."* */
    const { container } = draw({ cost: 4310, expectedIncome: 4520 });

    expect(container.textContent).toContain("based on the last three months");
    expect(container.textContent).not.toContain("more than is coming in");
  });

  it("turns round and names the gap once the income falls short", () => {
    const { container } = draw({ cost: 4310, expectedIncome: 4080 });

    expect(container.textContent).toContain("more than is coming in");
    /* The gap itself, and it is the one figure she DOES want computed — because then it is news
       rather than a subtraction the reader could do. */
    expect(container.textContent).toContain("230");
  });

  it("says only what it knows when there is nothing to average", () => {
    const { container } = draw({ cost: 4310, expectedIncome: null });

    expect(container.textContent).toContain("This month costs");
    expect(container.textContent).not.toContain("You expect");
  });

  it("says nothing at all when no envelope carries a target", () => {
    /* "This month costs € 0" is a fact about a screen nobody has filled in, not about a month. */
    const { container } = draw({ cost: 0, expectedIncome: 4520 });

    expect(container.textContent).not.toContain("This month costs");
  });
});

describe("the reference to the monthly plan (#909, her ruling of 19 September 2026)", () => {
  it("stands under Budgeted as a text link that names the plan's total and jumps to the dialog", () => {
    const { container } = draw();
    const link = [...container.querySelectorAll("a")].find((a) =>
      a.textContent?.includes("from the monthly plan"),
    );
    expect(link).toBeDefined();
    expect(link?.textContent).toContain("4,080");
    expect(link?.getAttribute("href")).toBe("/?plan=budgets");
    expect(cell(container, "Budgeted")).toContain("16 envelopes");
  });

  it("says nothing about the plan while the categories are still loading", () => {
    const { container } = draw({ planTotal: null });
    expect(cell(container, "Budgeted")).not.toContain("monthly plan");
    expect(cell(container, "Budgeted")).toContain("16 envelopes");
  });
});
