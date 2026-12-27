#!/usr/bin/env node
/**
 * check-paper-min-size — nothing on the sheet is set below 10.5px. Her `BOUWERSCHERM.md` §27.2.
 *
 * WHY IT IS A FLOOR AND WHY IT IS THIS NUMBER. At 96dpi 1px is 0.75pt, so 9px leaves a printer as
 * 6.75pt and 10.5px as 8pt — the size of a footnote in an annual report. Her own words: eleven
 * places on the sheet stood at 9px (three `Rapport` kickers, three scope words beside block heads,
 * `Bron` and `Bestemming`, two axes and two table heads), and all eleven were raised. **In the
 * chrome 9px stays valid** — "een monitor kun je dichterbij halen, een afdruk niet" — so this gate
 * has to know a sheet from a screen, and that is the whole of its difficulty.
 *
 * HOW IT TELLS THEM APART, and it is a decision rather than a guess:
 *  - `report-print-document.tsx` is read WHOLE. Every component in it draws either a block body on
 *    the sheet or the exported document; there is no chrome in that file.
 *  - `layout-grid-canvas.tsx` holds BOTH — the page chips, the zoom and the empty state are screen,
 *    the head, the running head, the footer, the cover and the block are paper. So only the named
 *    paper components are read, by finding each function and taking its body up to the next
 *    top-level `function`/`export` at column 0.
 *
 * WHAT A SIZE IS. Four forms reach the page and all four are read: an arbitrary utility
 * (`text-[9.5px]`), a Recharts tick prop (`fontSize: 10`), a Recharts JSX prop (`fontSize={10}`,
 * the form a `LabelList` takes), and a named class whose px value lives in `globals.css` or in the
 * Tailwind scale (`label-group` is 9px, `text-xs` is 11.5px). The two tables are READ FROM THOSE
 * FILES rather than written here: a copy of a number is a number that will disagree with itself,
 * and this repo has the scars.
 *
 * WHAT IT CANNOT SEE, stated because a green run here is not a green sheet:
 *  - a size set through a variable, a style object built elsewhere, or a class assembled at runtime;
 *  - a size on an element the sheet IMPORTS from outside these two files;
 *  - `svg`/`tspan` sizes that Recharts computes from a container rather than from a prop;
 *  - whether the element is actually visible on the sheet at all.
 * The measurement that covers those is the design harness, which renders the page and reads
 * `getComputedStyle` — this gate is the cheap half that runs on every push.
 *
 * Runs standalone: cd frontend && node scripts/check-paper-min-size.mjs
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "..", "src");

/** Her floor, in px, on the sheet at true size. */
export const PAPER_FLOOR = 10.5;

/** The paper components inside a file that also draws chrome. */
const PAPER_REGIONS = {
  "components/reports/builder/layout-grid-canvas.tsx": [
    "ReportHead",
    "RunningHead",
    "PaperFooter",
    "CoverSheet",
    "SortableCanvasCard",
  ],
  /* No region list: every component in this file draws the sheet or the exported document. */
  "components/reports/builder/report-print-document.tsx": null,
};

/** `.name { … font-size: 10.5px … }` for the utility classes the sheet uses. */
export function classSizesFromCss(css) {
  const sizes = new Map();
  const block = /\.([a-z0-9-]+)\s*\{([^}]*)\}/gi;
  for (const [, name, body] of css.matchAll(block)) {
    const size = /font-size:\s*([\d.]+)px/i.exec(body);
    if (size) sizes.set(name, Number(size[1]));
  }
  return sizes;
}

/** `xs: ["11.5px", …]` from the Tailwind scale, as `text-xs` → 11.5. */
export function classSizesFromTailwind(config) {
  const sizes = new Map();
  const section = /fontSize:\s*\{([\s\S]*?)\n\s{6}\},/.exec(config);
  if (!section) return sizes;
  for (const [, name, px] of section[1].matchAll(/["']?([\w-]+)["']?:\s*\[\s*["']([\d.]+)px/g)) {
    sizes.set(`text-${name}`, Number(px));
  }
  return sizes;
}

/** The body of a named function, from its declaration to the next one at column 0. */
export function regionOf(source, name) {
  const start = source.search(new RegExp(`^(?:export )?function ${name}\\b`, "m"));
  if (start < 0) return null;
  const rest = source.slice(start + 1);
  const next = rest.search(/^(?:export )?(?:function|const|class) /m);
  return next < 0 ? source.slice(start) : source.slice(start, start + 1 + next);
}

/** Every size this text sets, with the form it was written in. */
export function sizesIn(text, classSizes) {
  const found = [];
  for (const [, px] of text.matchAll(/text-\[([\d.]+)px\]/g)) {
    found.push({ px: Number(px), how: `text-[${px}px]` });
  }
  for (const [, px] of text.matchAll(/fontSize:\s*([\d.]+)/g)) {
    found.push({ px: Number(px), how: `fontSize: ${px}` });
  }
  /* THE JSX FORM, `fontSize={10}` on a `LabelList`. The bar-chart value labels stood at 10 under a
     green run here, because only the tick-object form above was read (readers' D1). */
  for (const [, px] of text.matchAll(/fontSize=\{([\d.]+)\}/g)) {
    found.push({ px: Number(px), how: `fontSize={${px}}` });
  }
  for (const [name, px] of classSizes) {
    const used = new RegExp(`(^|[\\s"'\`])${name}([\\s"'\`]|$)`, "m").test(text);
    if (used) found.push({ px, how: `${name} (${px}px)` });
  }
  return found;
}

/** One line per size below the floor, with the file, the region and how it was written. */
export function findings(files, classSizes, regions = PAPER_REGIONS) {
  const out = [];
  for (const [path, source] of files) {
    const names = regions[path];
    const parts = names
      ? names.map((name) => [name, regionOf(source, name)])
      : [["(whole file)", source]];
    for (const [name, text] of parts) {
      if (!text) {
        out.push({ path, region: name, px: null, how: "REGION NOT FOUND — rename or remove it" });
        continue;
      }
      for (const hit of sizesIn(text, classSizes)) {
        if (hit.px < PAPER_FLOOR) out.push({ path, region: name, ...hit });
      }
    }
  }
  return out;
}

function main() {
  const classSizes = new Map([
    ...classSizesFromCss(readFileSync(join(SRC, "app", "globals.css"), "utf8")),
    ...classSizesFromTailwind(readFileSync(join(HERE, "..", "tailwind.config.js"), "utf8")),
  ]);
  const files = Object.keys(PAPER_REGIONS).map((path) => [
    path,
    readFileSync(join(SRC, path), "utf8"),
  ]);
  const hits = findings(files, classSizes);

  const regionCount = Object.values(PAPER_REGIONS).reduce(
    (n, names) => n + (names ? names.length : 1),
    0,
  );
  console.log(
    `[paper-min-size] floor ${PAPER_FLOOR}px · ${regionCount} paper region(s) in ` +
      `${files.length} file(s) · ${classSizes.size} named size(s) resolved`,
  );

  if (!hits.length) {
    console.log("[paper-min-size] OK — nothing on the sheet is set below her floor.");
    return 0;
  }
  console.error(`\n[paper-min-size] ${hits.length} size(s) below ${PAPER_FLOOR}px on the sheet:`);
  for (const hit of hits) {
    console.error(`  ${hit.path}  ${hit.region}  ${hit.how}`);
  }
  console.error(
    "\nHer §27.2: at 96dpi that is under 8pt on paper. Raise it, or move the element off the\n" +
      "sheet — in the chrome 9px is still valid, because a monitor can be brought closer.",
  );
  return 1;
}

if (import.meta.url === `file://${process.argv[1]}`) process.exit(main());
