/**
 * The curve stays ON across a reload for the reader who switched it on — and the two ways the
 * script that does that silently failed.
 *
 * OFF IS THE DEFAULT since 13 September 2026 — the owner's decision, for a fresh install and,
 * once, for every existing reader. The switch itself is ordinary React; what is not ordinary is
 * the no-flash script that has to set the page's state BEFORE the first paint, because the curve
 * is a `body` background and React can only reach it after mount. That script is rendered by a
 * SERVER component, and this file pins the things about it that broke without a sound.
 *
 * WHAT ACTUALLY HAPPENED, on the review instance, 12 September 2026. `layout.tsx` imported the
 * storage key from `use-dashboard-config.ts`, which is `"use client"`. A server component that
 * imports a value out of a client module gets a client REFERENCE rather than the value, so the
 * interpolated script went out reading `localStorage.getItem(undefined)`, the read threw, the
 * script's own `catch` swallowed it, and the switch changed nothing on the next load. Nothing
 * appeared in the console, no CSP violation fired, the script was in the DOM with a valid nonce,
 * and the stored preference was correct. The only way to see it was to read the served HTML.
 *
 * These are source assertions on purpose: rendering an App Router server layout in vitest would
 * measure a different thing, and the defect is not in what the script DOES — it is in which module
 * the value came from.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { GROUND_OFF_BY_DEFAULT_SINCE, STORAGE_KEY, applyGround } from "@/lib/ground";

const read = (rel: string) => readFileSync(join(process.cwd(), "src", rel), "utf8");

describe("the ground's no-flash script can actually read the preference", () => {
  it("takes the key from a module with no client directive", () => {
    const layout = read("app/layout.tsx");
    expect(layout, "the script needs the key, so the layout has to import it").toContain(
      "STORAGE_KEY",
    );
    expect(
      layout,
      'the key must come from "@/lib/ground" — importing it from the "use client" hook yields a ' +
        "client reference, and the script goes out reading localStorage.getItem(undefined)",
    ).toMatch(/import \{ GROUND_OFF_BY_DEFAULT_SINCE, STORAGE_KEY \} from "@\/lib\/ground";/);
  });

  it("and that module is not itself a client module, or the import is worth nothing", () => {
    expect(read("lib/ground.ts")).not.toMatch(/^\s*["']use client["']/m);
  });

  it("interpolates the key and the version rather than second literals", () => {
    const layout = read("app/layout.tsx");
    expect(
      layout,
      "a hand-typed key would work today and drift silently the day the hook's key changes",
    ).toContain("localStorage.getItem(${JSON.stringify(STORAGE_KEY)})");
    expect(STORAGE_KEY).toBe("balance.dashboard.config");
    expect(
      layout,
      "the version too: the hook and the script must agree on which `true` is a choice",
    ).toContain("c.version>=${GROUND_OFF_BY_DEFAULT_SINCE}");
    expect(GROUND_OFF_BY_DEFAULT_SINCE).toBe(8);
  });

  it("only an explicit true, stored since v8, turns it on — in the script as in the hook", () => {
    // Absent reads as OFF, and so does a `true` from before v8: that one is v7's own default,
    // written into every board on its first load, and reading it as a choice would keep the curve
    // on for exactly the readers who never opened the switch. The script sets "on" and nothing
    // else — "off" is the stylesheet's resting state and needs no script to arrive at.
    const layout = read("app/layout.tsx");
    expect(layout).toContain("c.ground===true&&c.version>=");
    expect(layout).toContain('document.body.dataset.grond="on"');
    expect(layout, "off is the default, not something the script arranges").not.toContain(
      'dataset.grond="off"',
    );
  });
});

describe("applyGround puts the state where the stylesheet looks for it", () => {
  it("writes off and on rather than adding and removing the attribute", () => {
    applyGround(false);
    expect(document.body.dataset.grond).toBe("off");
    applyGround(true);
    expect(document.body.dataset.grond).toBe("on");
  });

  it("the stylesheet paints the curve only under that attribute, after both body rules", () => {
    const css = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8");
    // The RULE, not the first mention: the comments above the body rules name it too.
    const rule = css.indexOf('body[data-grond="on"] {');
    expect(rule, "no rule reads the attribute, so the switch changes nothing").toBeGreaterThan(0);
    /* Same specificity as `.dark body` (0,1,1), so only source order separates them: placed
       earlier this wins in light and loses in dark, which reads as a theme bug rather than a
       missing rule. What has to come first is every rule that PAINTS the background — the ten
       rungs below also select `.dark body`, but each one sets `--grond-curve` and nothing else,
       so they are not in this race and counting them would make this assertion unsatisfiable. */
    const painters = [
      ...css.matchAll(/(^|\n)\s*(\.dark )?body \{[^}]*background: var\(--grond-wash\)/g),
    ].map((m) => m.index ?? 0);
    expect(painters.length, "the two body rules must paint the wash, and only the wash").toBe(2);
    expect(Math.max(...painters), "the on rule must come after both painters").toBeLessThan(rule);
    expect(
      [...css.matchAll(/background: var\(--grond-curve\), var\(--grond-wash\)/g)].length,
      "the curve is painted in exactly one place: the switched-on state",
    ).toBe(1);

    /* The print rule names the switched-on selector as well: `body[data-grond="on"]` is (0,1,1)
       and a bare `body` in the print block is (0,0,1), so without that third name the curve a
       reader switched on would print from light mode, source order notwithstanding. */
    const onPaper = css.search(
      /@media print \{\s*body,\s*\.dark body,\s*body\[data-grond="on"\] \{\s*background: none;/,
    );
    expect(onPaper, "the print rule that strips the ground is gone").toBeGreaterThan(0);
    expect(rule, "print takes everything away and must still win").toBeLessThan(onPaper);
  });

  it("the sticky band follows the switch rather than painting the curve on its own", () => {
    /* The header repaints the page's ground under itself so the page cannot run through the
       wordmark. Painting the curve there unconditionally was invisible on a desktop — the bar
       ends above the curve's shoulder — and a stripe of curve inside the header on a notched
       phone whenever the page itself had none. So the band's own rules carry the wash alone, and
       one rule keyed on the same attribute adds the curve back. */
    const css = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8");
    const band = (selector: string) => {
      const at = css.indexOf(`\n  ${selector} {`);
      expect(at, `${selector} must have a rule`).toBeGreaterThan(0);
      return css.slice(at, css.indexOf("}", at));
    };
    expect(band(".safe-band")).not.toContain("--grond-curve");
    expect(band(".dark .safe-band")).not.toContain("--grond-curve");
    expect(band('body[data-grond="on"] .safe-band')).toContain(
      "var(--grond-curve), var(--grond-wash)",
    );
  });
});
