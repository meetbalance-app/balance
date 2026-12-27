import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BudgetsPoolCard } from "./budgets-pool-card";
import type { MonthStanding } from "@/lib/budget-month";

/**
 * The screen's one answer (her §3).
 *
 * Most of these are about the ORDER of her state ladder rather than about any single state: two of
 * them can be true at once, and which one the reader is told is the whole design. The rest are the
 * two states that look like errors and are not — a month ahead below zero, and a withheld figure.
 */
const RUNNING: MonthStanding = { state: "current", day: 7, days: 30, fresh: false };

/** N envelopes below zero, each 29 short — the figure her drawing uses for Clothing. */
const reds = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    categoryId: `cat_${i}`,
    name: `Envelope ${i + 1}`,
    shortfall: 29,
  }));

function draw(over: Partial<Parameters<typeof BudgetsPoolCard>[0]> = {}) {
  return render(
    <BudgetsPoolCard
      pool={695}
      envelopes={3945}
      accounts={4640}
      red={[]}
      overspent={0}
      monthKey="2026-09"
      standing={RUNNING}
      {...over}
    />,
  );
}

const chip = (c: HTMLElement) => c.querySelector("span.rounded-pill")?.textContent?.trim() ?? "";
const said = (c: HTMLElement) => c.querySelector("p")?.textContent ?? "";
/** The browser normalises `85.0%` to `85%` on the way into `style.width`, so read the number out
 *  rather than the string — the assertion is about the fraction, not about its formatting. */
const meterFill = (c: HTMLElement) =>
  parseFloat((c.querySelector("span.bg-text-primary") as HTMLElement | null)?.style.width ?? "0");

describe("the ready-to-assign card", () => {
  it("says in balance, and shows the figure in ink", () => {
    const { container } = draw();
    expect(chip(container)).toBe("in balance");
    expect(container.querySelector(".num")?.className).toContain("text-text-primary");
    expect(container.textContent).toContain("695");
  });

  it("counts red envelopes, singular and plural", () => {
    expect(chip(draw({ red: reds(1) }).container)).toBe("1 envelope in the red");
    expect(chip(draw({ red: reds(3) }).container)).toBe("3 envelopes in the red");
  });

  it("reports over-allocation ahead of a red envelope, because the pool is this card's subject", () => {
    /* HER ORDER, AND IT DECIDES WHICH TRUE THING IS SAID. Both are true here. The red envelope has
       its own line under this card; the pool has only this chip, so the pool wins it. */
    const { container } = draw({ pool: -240, red: reds(2) });
    expect(chip(container)).toBe("over-allocated");
  });

  it("calls a month ahead below zero waiting for salary, not over-allocated", () => {
    /* Not a warning at all: assigning ahead of the salary is the ordinary shape of a future month,
       and calling it over-allocated would tell a reader they had made a mistake they had not. */
    const { container } = draw({ pool: -500, standing: { state: "future" }, monthKey: "2026-10" });
    expect(chip(container)).toBe("waiting for salary");
    expect(said(container)).toContain("salary");
  });

  it("gives a past month the chip its standing deserves, never one that says closed", () => {
    /* HERS, 9 September 2026: *"De chip afgesloten gaat eruit: een voorbije maand krijgt gewoon de
       chip die bij zijn stand hoort."* A past month is not a state of the pool. What a reader
       needs to hear about it -- that it may still be changed -- is in the sentence instead. */
    const { container } = draw({
      pool: -240,
      red: reds(2),
      standing: { state: "past" },
    });
    expect(chip(container)).toBe("over-allocated");
    expect(chip(container)).not.toBe("closed");
    expect(said(container)).toContain("not fixed");
  });

  it("colours only a negative figure, and the minus is in the glyph", () => {
    /* R11. A positive pool is ink like every other figure on the screen; colouring it would make
       "in balance" read as an achievement rather than as the resting state. */
    const positive = draw().container.querySelector(".num")!;
    const negative = draw({ pool: -240 }).container.querySelector(".num")!;
    expect(positive.className).toContain("text-text-primary");
    expect(positive.className).not.toContain("text-expense-text");
    expect(negative.className).toContain("text-expense-text");
    expect(negative.textContent).toContain("−");
    expect(negative.textContent).not.toContain("-2");
  });

  it("treats a pool a half-cent under zero as balanced, not as over-allocated", () => {
    /* Amounts are floats (ADR-0003), so an exactly-assigned month can land a fraction below zero.
       Reporting that as over-allocated would put a red chip on a month that is exactly right. */
    const { container } = draw({ pool: -0.004 });
    expect(chip(container)).toBe("in balance");
  });

  it("fills the meter with what is in envelopes over what is on the accounts", () => {
    /* THE TWO ENDS ADD UP TO THE FIGURE BETWEEN THEM (her R18): 3.945 held plus 695 to assign is
       the 4.640 on the accounts. A meter whose ends did not reconcile to the number it sits under
       would be drawing a different sum from the one the card answers. */
    const { container } = draw();
    expect(meterFill(container)).toBeCloseTo(85.0, 1); // 3945 / 4640
    expect(container.textContent).toContain("In envelopes");
    expect(container.textContent).toContain("On your accounts");
  });

  it("cannot overflow its track when more is held than is on the accounts", () => {
    const { container } = draw({ envelopes: 5000, accounts: 1000, pool: -4000 });
    expect(meterFill(container)).toBe(100);
  });

  it("leaves the meter empty rather than computing a fill from nothing", () => {
    const { container } = draw({ envelopes: 0, accounts: 0, pool: 0 });
    expect(meterFill(container)).toBe(0);
  });

  it("tells a future month holding money that it is already waiting", () => {
    /* HER FOURTH SENTENCE, and it is the state the old ladder had no words for: a month ahead that
       is NOT short. It folded into "in balance", which says where the money is rather than that
       it is standing ready for a month that has not started. */
    const { container } = draw({ standing: { state: "future" }, monthKey: "2026-10" });
    expect(said(container)).toContain("already waiting");
  });

  it("says the figure is withheld instead of explaining a state it cannot know", () => {
    /* `ready_to_assign` is null when a currency has no rate, or when the envelopes total is itself
       withheld. The sentence for "in balance" would be a claim about money the screen could not
       add up. */
    const { container } = draw({ pool: null, accounts: null, envelopes: null });
    expect(said(container)).toContain("no exchange rate");
    expect(said(container)).not.toContain("The rest sits here");
  });

  it("gives a withheld pool no state, never the green in balance (#1954)", () => {
    /* Her ladder starts at the pool, so with no figure there is no telling which rung is true:
       the chip said "in balance" beside the sentence saying the figure is withheld, and with a red
       envelope it would have named the red where over-allocated may well win. The red row below
       still names the envelopes. */
    const withheld = { pool: null, accounts: null, envelopes: null };
    const { container } = draw(withheld);
    expect(said(container)).toContain("no exchange rate");
    expect(container.querySelector("span.rounded-pill")).toBeNull();
    const withRed = draw({ ...withheld, red: reds(2) }).container;
    expect(withRed.querySelector("span.rounded-pill")).toBeNull();
    expect(withRed.textContent).toContain("2 envelopes are at");
  });

  it("opens its own explanation, which came here with the figure", async () => {
    /* IT USED TO HANG ON THE OLD BOARD'S COPY of this amount. That copy went out when her list
       replaced the flat table -- it stood ten pixels under this card and said the same money --
       and the explanation had to move with the figure rather than leave with the duplicate. */
    const { container } = draw();
    const control = within(container).getByRole("button", { name: /Ready to assign/i });
    await userEvent.click(control);

    expect(await screen.findByText(/not in an envelope yet/i)).toBeInTheDocument();
  });

  it("still tells a past month it is changeable when the figure is withheld", () => {
    /* Being past is a fact about the month, not about the sum, so it survives a missing rate --
       and it is the one thing worth saying when there is no figure to say anything else about. */
    const { container } = draw({
      pool: null,
      accounts: null,
      envelopes: null,
      standing: { state: "past" },
    });
    expect(said(container)).toContain("not fixed");
  });
});

describe("the third term of her identity", () => {
  /* HER RULING OF 10 SEPTEMBER 2026. The pool reads past an envelope in the red, because what it
     is short has already left the account; the price is that `pool + in envelopes = accounts` gains
     a term. She accepted that price on one condition, and this is it: *"Een som met een term erbij
     is pas een regel als die term op het scherm staat; anders is het een gat."* */
  it("names what is in the red, so the three figures add up in view", () => {
    const { container } = draw({
      pool: 369,
      envelopes: 3916,
      accounts: 4314,
      overspent: 29,
      red: reds(1),
    });

    expect(container.textContent).toContain("29");
    expect(container.textContent).toMatch(/in the red and is not counted/i);
    // Her own arithmetic, in her own example: 369 + 3.916 + 29 = 4.314.
    expect(369 + 3916 + 29).toBe(4314);
  });

  it("says nothing where nothing is in the red, which is most months", () => {
    /* A zero is a measurement and an absence shows nothing — her rule for every subline on this
       screen, and the reason this is a second paragraph rather than a slot that can read "€ 0". */
    const { container } = draw({ overspent: 0 });
    expect(container.textContent).not.toMatch(/in the red and is not counted/i);
  });

  it("keeps a rounding crumb out of it", () => {
    /* Amounts are floats (ADR-0003). Half a cent is the floor the rest of this screen uses. */
    const { container } = draw({ overspent: 0.004 });
    expect(container.textContent).not.toMatch(/in the red and is not counted/i);
  });

  it("says nothing beside a withheld pool when what is short is withheld too (#2011)", () => {
    /* An envelope that could not be converted may be short as well, so the server withholds the
       sum with the pool. A line naming the other envelopes' shortfall would be a part read as the
       whole, beside a pool that says it is withheld. */
    const { container } = draw({ pool: null, envelopes: null, overspent: null, red: reds(1) });
    expect(container.textContent).not.toMatch(/in the red and is not counted/i);
    expect(said(container)).toMatch(/withheld/i);
  });
});
