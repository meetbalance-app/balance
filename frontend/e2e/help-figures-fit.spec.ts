import fs from "node:fs";
import path from "node:path";

import { test, expect } from "@playwright/test";

/**
 * EVERY LABEL OF EVERY HELP DRAWING STAYS INSIDE ITS FRAME (#1827).
 *
 * `figures-stay-inside-their-frame.test.tsx` checks where a shape is PLACED, and says in its own
 * header what it cannot see: how wide a `<text>` renders, because jsdom lays nothing out. Three
 * drawings had labels running past their frame — to 705.7 and 759 of 700, one starting at −8, three
 * ending at 770, 723 and 723 — measured in Chromium with the app's font, and an SVG clips silently.
 * This is that measurement, on the help pages a reader opens: each page that names a drawing
 * (`:::figure` in `docs/help/`), every `<text>` of every drawing on it, its box against the viewBox.
 * The drawings' labels are English only (`help-ui.ts`), so the English pages measure all of them.
 */
const HELP = path.join(__dirname, "..", "..", "docs", "help");

const PAGES = fs
  .readdirSync(HELP)
  .filter((name) => name.endsWith(".md"))
  .map((name) => ({
    slug: name.replace(/\.md$/, ""),
    figures: [
      ...fs.readFileSync(path.join(HELP, name), "utf8").matchAll(/^:::figure ([\w-]+)/gm),
    ].map((match) => match[1]!),
  }))
  .filter((page) => page.figures.length > 0);

test("finds the pages that carry a drawing, so the loop below is not vacuous", () => {
  expect(PAGES.length).toBeGreaterThan(5);
});

for (const { slug, figures } of PAGES) {
  test(`the drawings on ${slug} keep every label inside their frame`, async ({ page }) => {
    await page.goto(`/help?p=${slug}`);
    const drawings = page.locator('main svg[role="img"][aria-labelledby][viewBox]');
    await expect(drawings).toHaveCount(figures.length, { timeout: 20_000 });
    await page.evaluate(() => document.fonts.ready);
    const outside = await drawings.evaluateAll((svgs) =>
      svgs.flatMap((svg) => {
        const [x0, y0, w, h] = (svg.getAttribute("viewBox") ?? "").split(/\s+/).map(Number) as [
          number,
          number,
          number,
          number,
        ];
        const title = svg.querySelector("title")?.textContent ?? "";
        return [...svg.querySelectorAll("text")].flatMap((text) => {
          const box = (text as SVGTextElement).getBBox();
          // 1.5 px of slack: a label set at x=0 whose first glyph has a negative side bearing (a
          // "t" in the app's font) reports x = −1.0, and that is the font, not a label running off.
          const inside =
            box.x >= x0 - 1.5 &&
            box.y >= y0 - 1.5 &&
            box.x + box.width <= x0 + w + 1.5 &&
            box.y + box.height <= y0 + h + 1.5;
          return inside
            ? []
            : [
                `${title}: "${text.textContent}" ${box.x.toFixed(1)}..${(box.x + box.width).toFixed(1)}`,
              ];
        });
      }),
    );
    expect(outside).toEqual([]);
  });
}
