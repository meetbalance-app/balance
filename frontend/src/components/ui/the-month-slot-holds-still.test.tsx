/**
 * THE MONTH PICKER'S SLOT — her §2 of 12 September 2026, the half that belongs to the component.
 *
 * Her answer split the rule in two: *"de uitlijning is van het component, het vierde segment is
 * van de aanroeper."* This file guards the first half, which applies to every caller of
 * `mode="month"` — the budgets head, the dashboard's period stepper and the envelope detail's
 * due-date field — because *"een kiezer die op het ene scherm anders uitlijnt dan op het andere is
 * een tweede fout bovenop de eerste."*
 *
 * THREE RULES, AND THE THIRD IS THE ONE THAT WOULD ROT QUIETLY:
 *
 *   1 · The month is written out with its year — *"januari 2026, niet jan"*. `monthLabel`'s second
 *       argument is `short` and it DEFAULTS TO TRUE, so this read "sep 2026" for as long as the
 *       picker existed while every screen around it spelled the month in full.
 *   2 · The icon and the label are one group, centred. A day field is left-aligned and stays so:
 *       it is a form input, not a heading.
 *   3 · The slot is as wide as the widest month this locale can put in it, so the pill does not
 *       resize under the cursor when the month changes. Hers, and her reason for measuring rather
 *       than tabulating: *"Dan klopt hij in het Duits zonder dat iemand Dezember heeft nageteld,
 *       en er staat geen maat in mijn spec die bij de volgende taal verloopt."*
 *
 * WHY TWELVE HIDDEN COPIES AND NOT ONE. Which month is widest depends on glyphs and not on
 * letters: "mei" is three characters and "juli" four, and the shorter can be the wider. Counting
 * characters picks a string; rendering all twelve lets the browser pick the width. jsdom does no
 * layout, so what this file can assert is that all twelve are THERE and hidden — the arithmetic
 * happens in a real browser, and an assertion that pretended otherwise would be measuring nothing.
 *
 * AND WHY THEY CARRY NO FONT SIZE. `period-picker-flyout.tsx` restyles this label from outside
 * with `[&>span]:text-[17px]`. A size on the hidden copies would both break that caller and make
 * the measurement wrong for it; by inheriting, the slot measures itself at whatever size the
 * caller imposes.
 */
import { renderWithI18n as render } from "@/test/render";
import { fireEvent } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DateInput } from "@/components/ui/date-input";

const drawMonth = (value = "2026-09") =>
  render(<DateInput mode="month" value={value} onChange={() => {}} aria-label="Month" />);

const trigger = (c: HTMLElement) => c.querySelector("button") as HTMLButtonElement;
/** The one span the callers reach for with `[&>span]`, and the slot for month mode. */
const slot = (c: HTMLElement) => trigger(c).querySelector("span") as HTMLSpanElement;
/** THE LABEL A READER ACTUALLY SEES, and reading it is the whole point of having it separately.
 *  The first draft of this file asserted on `trigger.textContent`, which concatenates the twelve
 *  HIDDEN copies too — so "September 2026" was in it whatever the visible label said, and a
 *  mutation back to the abbreviated name passed. An assertion has to touch its own subject. */
const label = (c: HTMLElement) =>
  slot(c).querySelector("span:not([aria-hidden])") as HTMLSpanElement;

describe("the month slot", () => {
  it("writes the month out with its year, rather than abbreviating it", () => {
    const { container } = drawMonth();
    expect(
      label(container).textContent,
      "`monthLabel`'s `short` defaults to true — that default is the defect this asserts against",
    ).toBe("September 2026");
  });

  it("centres the icon and the label as one group", () => {
    const { container } = drawMonth();
    expect(trigger(container).className).toContain("justify-center");
    expect(
      trigger(container).className,
      "and the label does not take the row on its own — it is a group with the icon",
    ).not.toContain("text-left");
  });

  it("carries a hidden copy of every month, so the slot cannot resize under the cursor", () => {
    const { container } = drawMonth();
    const hidden = [...slot(container).querySelectorAll('[aria-hidden="true"]')];

    expect(hidden, "twelve, because which one is widest is a question about glyphs").toHaveLength(
      12,
    );
    for (const copy of hidden) {
      expect(copy.className, "hidden, not absent — an absent copy measures nothing").toContain(
        "invisible",
      );
      expect(copy.className, "and it contributes width without height").toContain("h-0");
      expect(copy.className).toContain("whitespace-nowrap");
      expect(
        copy.className,
        "no size of its own: a caller restyles this label from outside, and the measurement has to " +
          "inherit whatever size that caller imposes",
      ).not.toMatch(/text-\[/);
    }
    expect(
      hidden.map((c) => c.textContent).filter((text) => text?.includes("2026")),
      "every copy carries the year on screen, because the year is part of the slot's width",
    ).toHaveLength(12);
  });

  /* THE CHOOSER BEHIND THE PILL, and the reason this case exists at all. Her ruling of 12
     September was applied to the trigger and not to the twelve cells it opens, so the pill read
     "september 2026" over a grid that read "sep." — a control disagreeing with itself, found by
     the owner the same afternoon. Asserted against the trigger's OWN month word rather than
     against a hardcoded name, because this suite runs in one locale and the rule is not about
     that locale: whatever the pill spells out, the grid spells out the same way. */
  it("writes the months out in the chooser too, so the grid and the pill agree", () => {
    const { container } = drawMonth();
    const monthWord = label(container).textContent?.split(" ")[0] ?? "";
    expect(
      monthWord.length,
      "the trigger label is the subject here — read it first",
    ).toBeGreaterThan(4);

    fireEvent.click(trigger(container));
    /* `document`, not `container`: the panel renders through a portal, so a query scoped to the
       render root finds the trigger and nothing else — and an empty grid satisfies "no
       abbreviation survives" perfectly well. */
    const cells = [...document.querySelectorAll("button")].map((b) => b.textContent);
    expect(cells, "the grid must offer the same word the pill shows").toContain(monthWord);

    /* AND ALL TWELVE, against the twelve the SLOT already carries. A rule about abbreviations
       cannot be written as one: "May" and "mei" are three letters in full, so a length or a
       trailing-dot test either misses the case or fails on a correct one. The twelve hidden
       measuring copies in the trigger are the same twelve names the chooser should offer, and
       tying the two surfaces to each other is what the rule actually says. */
    const fromTheSlot = [...slot(container).querySelectorAll('[aria-hidden="true"]')].map(
      (copy) => copy.textContent?.split(" ")[0] ?? "",
    );
    expect(fromTheSlot).toHaveLength(12);
    for (const name of fromTheSlot) {
      expect(cells, `the chooser offers "${name}" exactly as the slot spells it`).toContain(name);
    }
  });

  it("leaves a day field alone, because that is a form input and not a heading", () => {
    const { container } = render(
      <DateInput mode="day" value="2026-09-11" onChange={() => {}} aria-label="Day" />,
    );
    expect(trigger(container).className).toContain("text-left");
    expect(trigger(container).className).not.toContain("justify-center");
    /* SPANS, not any hidden node: lucide puts `aria-hidden` on the calendar glyph itself, so a
       broader query finds the icon and reports a measuring copy that is not there. */
    expect(trigger(container).querySelectorAll('span[aria-hidden="true"]')).toHaveLength(0);
  });
});
