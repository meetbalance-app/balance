/**
 * The Budgets head says which month it is standing in, and says nothing it cannot know.
 *
 * Her §2 gives the kicker four shapes and §9 gives the screen three month states. TWO OF THESE
 * CASES USED TO BE ABOUT A CLOSE — one dated it, one dropped the clause where no close had
 * happened — because rollover came from the close rather than from the turn of the month, so "a
 * month that has gone by" and "a month that was closed" were different facts. Since B2 they are
 * one fact and her §2 gives it one word.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BudgetsHeader } from "./budgets-header";
import { monthKeyOf, type MonthStanding } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/budgets/envelopes/unclosed-months": NO_ANSWER }));

function draw(
  standing: MonthStanding,
  onMonthChange = vi.fn(),
  monthKey = "2026-09",
  firstMonth: string | null = null,
) {
  return render(
    <BudgetsHeader
      monthKey={monthKey}
      onMonthChange={onMonthChange}
      standing={standing}
      envelopeCount={16}
      firstMonth={firstMonth}
    />,
  );
}

/** The kicker is one line of dot-separated clauses; read it as text so the joins are covered too.
 *  `.label-micro` — `PageHead`'s eyebrow, at 10.5px. It read `.label-group` (9px) until
 *  10 September 2026, when the designer corrected her own deel-1 choice: a page head is the most
 *  permanent thing a screen has, and her duration test puts anything permanent on 10.5. Which is
 *  what her §2 for this screen said all along. */
const kicker = (container: HTMLElement) =>
  container.querySelector(".label-micro")?.textContent?.trim() ?? "";

describe("the Budgets head's kicker", () => {
  it("counts the day of the running month", () => {
    const { container } = draw({ state: "current", day: 7, days: 30, fresh: false });
    expect(kicker(container)).toBe("September 2026 · day 7 of 30 · 16 envelopes");
  });

  it("calls day one with nothing spent a new month instead of day 1 of 30", () => {
    const { container } = draw({ state: "current", day: 1, days: 30, fresh: true });
    expect(kicker(container)).toBe("September 2026 · new month · 16 envelopes");
  });

  it("gives a past month one word, and never the word the close used", () => {
    /* HER §2, 9 September: *"Er komt tekst: · voorbij ·. Eén woord, hetzelfde register als de
       andere drie."* And the rule under it, which is why the second assertion is here: *"Het woord
       afgesloten komt op dit scherm nergens meer voor."* Leaving it EMPTY was the other option she
       weighed and rejected — the head would then jump between months, which is movement without
       meaning. */
    const { container } = draw({ state: "past" }, vi.fn(), "2026-08");
    expect(kicker(container)).toBe("August 2026 · gone by · 16 envelopes");
    expect(kicker(container)).not.toContain("closed");
  });

  it("names a month ahead as assigned ahead", () => {
    const { container } = draw({ state: "future" }, vi.fn(), "2026-10");
    expect(kicker(container)).toBe("October 2026 · assigned ahead · 16 envelopes");
  });

  it("counts one envelope in the singular", () => {
    const { container } = render(
      <BudgetsHeader
        monthKey="2026-09"
        onMonthChange={vi.fn()}
        standing={{ state: "future" }}
        envelopeCount={1}
        firstMonth={null}
      />,
    );
    expect(kicker(container)).toContain("1 envelope");
    expect(kicker(container)).not.toContain("1 envelopes");
  });
});

describe("the head is the app's head", () => {
  it("renders `PageHead` rather than a head of its own", () => {
    /* THE OWNER'S RULING OF 8 SEPTEMBER — "precies zo als de koppen van reports of help". The
       delivery drew 40px against `PageHead`'s 34, which was a real question (40 is a rung of the
       ladder and 34 is a parked deviation) and he answered it: uniform wins. Asserted on the
       component rather than on the number, because the number lives in `PageHead` and is its to
       change for all four screens at once. */
    const { container } = draw({ state: "current", day: 7, days: 30, fresh: false });
    expect(container.querySelector("[data-page-head]")).not.toBeNull();
  });

  it("carries no help link, because the one action slot holds the picker", () => {
    /* `PageHead` takes ONE control, never two. Reports spends it on its period picker, Help on its
       search box, this on the month picker — which leaves no room for a Help link and thereby ends
       the duplicate the board's own Help mark used to make. The board keeps its mark;
       `day-one-links.test.tsx` requires it of that file. */
    const { container } = draw({ state: "current", day: 7, days: 30, fresh: false });
    expect(container.querySelector('a[href="/help/budgets-and-envelopes"]')).toBeNull();
  });

  it("puts the month picker in that slot, and it is the app's own picker", () => {
    /* The owner's second ruling: the pickers are Balance's own. `DateInput mode="month"` is the one
       the board twenty lines below already used, so "same design language" here is the same
       component rather than a lookalike. Looked for INSIDE the head, so a picker that drifted out
       of the action slot fails here rather than passing on a page that happens to hold one. */
    const { container } = draw({ state: "current", day: 7, days: 30, fresh: false });
    const head = container.querySelector("[data-page-head]")!;
    expect(head.querySelector('button[aria-label="Month"]')).not.toBeNull();
  });

  it("shows the month it is standing in, not the one it started on", () => {
    const { container } = draw({ state: "past" }, vi.fn(), "2025-12");
    expect(container.textContent).toContain("December 2025");
  });
});

describe("the way back to the running month", () => {
  /* HER §10 IS NOW ONE BUTTON IN THIS HEAD. The screen used to end in a foot with it in; she struck
     the foot and moved the button, because it was never a closing action: *"Terug naar september
     was nooit een afsluit-handeling, het was bladeren."* */
  it("offers it on a month the reader paged to, and pages back to the running one", async () => {
    const user = userEvent.setup();
    const onMonthChange = vi.fn();
    draw({ state: "past" }, onMonthChange, "2026-08");

    await user.click(screen.getByRole("button", { name: /back to/i }));

    expect(onMonthChange).toHaveBeenCalledWith(monthKeyOf(installationToday()));
  });

  it("is absent on the running month, where it would say nothing", () => {
    const { container } = draw({ state: "current", day: 7, days: 30, fresh: false });
    expect(container.textContent).not.toMatch(/back to/i);
  });

  it("stands inside the picker's own shell, not loose beside it", () => {
    /* IT WAS A TEXT BUTTON AND IT IS A SEGMENT since 12 September 2026 — her
       `ANTWOORD-maandkiezer-chipsbalk-placeholder`: *"achter ›, binnen dezelfde schil, met een
       haarlijn --c-border-soft ertussen"*, and *"wat vervalt: de losse tekstknop `Naar september`
       naast de kiezer."*

       SO THE TEXT NO LONGER CARRIES THE VERB, and this assertion moved with it. What is drawn is a
       dot and the month word; "back to October" is the ACCESSIBLE name, which is where a verb
       belongs once the shape says the rest. Matching `head.textContent` against /back to/ was
       reading the old label off the screen, and it went red on a segment that works. */
    const { container } = draw({ state: "future" }, vi.fn(), "2026-10");
    const head = container.querySelector("[data-page-head]")!;
    const jump = screen.getByRole("button", { name: /back to/i });
    expect(head.contains(jump), "the jump belongs to the head").toBe(true);
    /* INSIDE THE SHELL, which is the half of her ruling the old test could not have caught: the
       shell is the box that carries the picker's border, and the segment is its last child. */
    const shell = head.querySelector(".head-control")!;
    expect(shell.contains(jump), "the jump belongs inside the picker's shell").toBe(true);
    expect(jump.textContent, "the segment draws the month, not the verb").not.toMatch(/back to/i);
  });
});

describe("how far back the picker goes", () => {
  it("stops at the first month this installation has anything in", async () => {
    /* The designer's §9, point 5, as built on 10 September 2026 (#965), which sets where the
       picker stops going back:
       *"De kiezer bladert terug tot de eerste maand met een transactie of een
       begroting, en niet verder. Een lege maand vóór het begin van de gegevens is een leeg scherm
       met een vraag erin, en die vraag heeft geen antwoord."* */
    const user = userEvent.setup();
    draw({ state: "current", day: 7, days: 30, fresh: false }, vi.fn(), "2026-09", "2026-06");

    await user.click(screen.getByRole("button", { name: "Month" }));

    expect(await screen.findByRole("button", { name: /^June$/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^May$/ })).toBeDisabled();
  });

  it("pages as far back as it always did while the board is still answering", async () => {
    /* Null is "not known yet", never "there is nothing" — a floor invented from an empty response
       would lock a reader out of their own history for as long as the request takes. */
    const user = userEvent.setup();
    draw({ state: "current", day: 7, days: 30, fresh: false }, vi.fn(), "2026-09", null);

    await user.click(screen.getByRole("button", { name: "Month" }));

    expect(await screen.findByRole("button", { name: /^May$/ })).toBeEnabled();
  });
});
