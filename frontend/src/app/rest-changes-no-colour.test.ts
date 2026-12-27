/**
 * ZEN CHANGES THE BOARD'S GEOMETRY AND NEVER ITS COLOUR — the owner's ruling of 11 September 2026.
 *
 * Until that day two rules made rest a colour change as well as a quieting: `html[data-rest="on"]
 * body` raised the page onto `--c-bg-elevated`, and `html[data-rest="on"] .card` put every card on
 * `--c-bg-tint` with a softer border and no shadow. His words: *"ik wil dezelfde kleuren houden als
 * ik Zen aanzet, nu is het zo dat als je Zen aanzet dat de kleuren van de background en kaart
 * veranderen, maar dat wil ik niet meer."*
 *
 * THE FOUR STATES, MEASURED ON THE RUNNING BOARD BEFORE ANY OF IT MOVED, because they had never
 * been put in one table and three of the four were surprises:
 *
 *     state          body                         card             border            shadow
 *     light/Alles    #F1EFE9  (--background)      --c-bg-surface   --c-border        card
 *     light/Zen      --c-bg-elevated              --c-bg-tint      --c-border-soft   none
 *     dark/Alles     --c-bg-base                  --c-bg-surface   --card-line       none
 *     dark/Zen       --c-bg-elevated              --c-bg-tint      --c-border-soft   none
 *
 * The light page floor was on `bg-background`, the Tailwind HSL token — a second colour system on
 * the one surface every other ground is a `--c-bg-*` triple on, and the two did not even agree
 * (hsl(40 24% 93%) is #F1EFE9 against `--c-bg-base` #F3F0E9). It is `--c-bg-base` now, his first
 * point.
 *
 * AND DARK KEEPS WHAT REST WAS LENDING IT, his third: the four declarations did not vanish, they
 * moved into `.dark .card` and `.dark body`. That inverts the card and the page there — the card
 * ends up DARKER than the floor it lies on, which is the opposite of light and is what he has been
 * looking at in Zen for weeks.
 *
 * WHAT THIS FILE READS is CSS text, which cannot see the cascade: it does not know which rule wins,
 * only what each one declares. That is enough for the fault it guards — a colour declaration
 * REAPPEARING inside a `data-rest` rule — and not enough for "the board renders the same in both
 * states", which needs a browser. `harness/design/zen-grond.mjs` is that browser, by hand.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "globals.css"), "utf8");

/** Every top-level rule as {selector, body}, comments stripped from the body. */
const rules = (() => {
  const out: { selector: string; body: string; line: number }[] = [];
  const opener = /(?:^|\n)([ \t]*)([^{}\n@][^{\n]*)\{/g;
  let match: RegExpExecArray | null;
  while ((match = opener.exec(css)) !== null) {
    let depth = 1;
    let i = opener.lastIndex;
    const start = i;
    while (i < css.length && depth > 0) {
      if (css[i] === "{") depth += 1;
      else if (css[i] === "}") depth -= 1;
      i += 1;
    }
    out.push({
      selector: match[2]!.trim().replace(/\s+/g, " "),
      body: css.slice(start, i - 1).replace(/\/\*[\s\S]*?\*\//g, ""),
      line: css.slice(0, match.index).split("\n").length,
    });
  }
  return out;
})();

/** The properties that decide what a surface looks like. `--card-ground` is one: it IS the ground. */
const PAINT =
  /(?:^|[;{\s])(background(?:-color|-image)?|border(?:-top)?-color|box-shadow|--card-ground)\s*:/;

const declares = (body: string, property: string) =>
  new RegExp(`(?:^|[;{\\s])${property}\\s*:\\s*([^;]+)`).exec(body)?.[1]?.trim() ?? null;

describe("rest quiets the board without repainting it", () => {
  it("declares no colour in any data-rest rule", () => {
    const painting = rules
      .filter((r) => r.selector.includes("data-rest"))
      .filter((r) => PAINT.test(r.body));
    expect(
      painting.map((r) => `${r.line}: ${r.selector}`),
      `a data-rest rule paints again. Zen is geometry: padding, gap, the floor height and where the
      shape sits. A colour here is the change the owner had removed, and it reads as tidy because
      the rule it would sit in is already about rest.`,
    ).toEqual([]);
  });

  it("still lets rest change the geometry, so the assertion above is not vacuous", () => {
    /* WITHOUT THIS, deleting every data-rest rule in the file would make the test above pass.
       Two lengths are asserted rather than one: that rest rules EXIST, and that they carry the
       measures that make the board quiet. */
    const restRules = rules.filter((r) => r.selector.includes("data-rest"));
    expect(restRules.length, "rest still has rules of its own").toBeGreaterThan(2);
    const geometry = restRules.filter((r) =>
      /(padding|gap|min-height|justify-content|display|grid)/.test(r.body),
    );
    expect(
      geometry.length,
      "rest still changes measures — otherwise the colour assertion passes on an empty state",
    ).toBeGreaterThan(0);
  });
});

describe("the page floor is one colour system", () => {
  /* THE FLOOR IS THE PAGE ELEMENT AGAIN, and his ruling never moved with it. It went out to
     `.app-ground` for half a day while her passe-partout existed and came back when she took the
     frame out on 11 September; what both cases ask is unchanged — which colour system is the floor
     on, and does dark keep the floor rest used to lend it. The ground is one token now, because
     the page and the sticky brand bar have to paint it identically, so the assertion reads the
     token's last layer: that is where the flat colour sits under the light and the curve.
     Since 13 September the resting page paints the wash alone — the curve is the reader's to
     switch on, under `body[data-grond="on"]` — so the floor IS the wash, and the assertion reads
     exactly that. */
  const grondFor = (selector: string) => {
    const rule = rules.find((r) => r.selector === selector);
    return rule?.body.match(/--grond-wash:([\s\S]*?);/)?.[1] ?? null;
  };

  it("puts the light page floor on --c-bg-base, not on the Tailwind HSL token", () => {
    const body = rules.find((r) => r.selector === "body" && /background|@apply/.test(r.body));
    expect(body, "the base `body` rule must be findable").toBeDefined();
    expect(
      body!.body,
      `the light page floor reads \`bg-background\`, which is the Tailwind HSL token
      (hsl(40 24% 93%) = #F1EFE9) while every other ground on this board is a --c-bg-* triple.
      They are not even the same colour: --c-bg-base is #F3F0E9.`,
    ).not.toMatch(/@apply[^;]*\bbg-background\b/);
    expect(
      declares(body!.body, "background"),
      "the page carries the ground, and the ground is one token",
    ).toBe("var(--grond-wash)");

    const light = grondFor(":root");
    expect(light, "`--grond-wash` must be defined in the light palette").not.toBeNull();
    expect(
      light!.trim().split(",").at(-1)!.trim(),
      "the flat colour under the light and the curve is --c-bg-base",
    ).toBe("rgb(var(--c-bg-base))");
  });

  it("gives dark the floor and the card that rest used to lend it", () => {
    const darkBody = rules.find((r) => r.selector === ".dark body");
    expect(darkBody, "`.dark body` must be findable").toBeDefined();
    expect(
      declares(darkBody!.body, "background"),
      "dark paints the same token, redefined for the theme",
    ).toBe("var(--grond-wash)");

    const dark = grondFor(".dark");
    expect(dark, "`--grond-wash` must be redefined in the dark palette").not.toBeNull();
    expect(
      dark!.trim().split(",").at(-1)!.trim(),
      "dark's floor is still the one rest used to raise it to — his ruling of 11 September",
    ).toBe("rgb(var(--c-bg-elevated))");

    const darkCard = rules.find((r) => r.selector === ".dark .card");
    expect(
      darkCard,
      "`.dark .card` must have a rule of its own, out of the variants' group",
    ).toBeDefined();
    /* `--c-card-bg`, not `--c-bg-tint`, since her card decision of 12 September: the dark card has
       a ground of its own now — #1E262D, measured at 1.046 above the page — instead of borrowing a
       token from the page's ladder. What his ruling asserts is untouched and is asserted above:
       the page is still `--c-bg-elevated`, and the card still sits a measured step off it rather
       than above it. */
    expect(
      declares(darkCard!.body, "background-color"),
      "dark's card has a ground of its own, a measured step off the page",
    ).toBe("rgb(var(--c-card-bg))");
    expect(declares(darkCard!.body, "border-color"), "and the soft border that came with it").toBe(
      "rgb(var(--c-border-soft))",
    );
  });
});

describe("a card publishes the ground it actually paints", () => {
  it("keeps --card-ground equal to the background in every rule that sets one", () => {
    /* THE BUG THIS EXISTS FOR: two elements inside Transacties — the sticky toolbar and the table
       head — need an opaque ground of their own because rows scroll under them. Both painted
       `bg-bg-surface` literally, which was true while a card had one ground and false the moment
       rest gave it another: measured, the card went to the tint and those two stayed on the
       surface, two lighter panels inside a quieter card. They read `--card-ground` now, so the
       variable has to keep telling the truth. */
    const mismatches = rules
      .filter((r) => /(^|[\s,>])\.card\b/.test(r.selector))
      .map((r) => ({
        where: `${r.line}: ${r.selector}`,
        ground: declares(r.body, "--card-ground"),
        painted: declares(r.body, "background-color"),
      }))
      .filter((r) => r.ground !== null || r.painted !== null)
      .filter((r) => r.ground !== null && r.painted !== null && r.ground !== r.painted);
    expect(
      mismatches,
      "a card that publishes one ground and paints another makes every sticky child wrong",
    ).toEqual([]);
  });
});
