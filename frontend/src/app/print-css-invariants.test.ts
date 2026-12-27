import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * A source test, deliberately — the same shape as `report-print-axes.test.ts`.
 *
 * The defect is a selector that matches nothing, and no rendering test can see it: the rules are
 * valid, they cascade correctly, and they wait for an element that is never created. The app's
 * only `<body>` is a static className in `layout.tsx`; nothing calls `classList.add` and nothing
 * calls `window.print()`. Nor are the rules merely inert — `/render/report-pdf` inlines the app
 * stylesheets into the document it prints, so they travel into every export as bytes.
 */
const APP = join(process.cwd(), "src/app");
const CSS_SOURCE = readFileSync(join(APP, "globals.css"), "utf8");
/* A comment is not a rule. The note recording WHY the dead block was deleted names the class it
   deleted, and a reader that counts it reports the removal as the defect — the same trap
   `check-amount-tabular.mjs` documents, where a doc comment flagged itself. */
const CSS = CSS_SOURCE.replace(/\/\*[\s\S]*?\*\//g, "");
const LAYOUT = readFileSync(join(APP, "layout.tsx"), "utf8");

describe("globals.css print rules", () => {
  it("scopes no rule to a class the app's body never carries", () => {
    const bodyTag = LAYOUT.match(/<body[^>]*>/)?.[0] ?? "";
    const carried = new Set(
      (bodyTag.match(/className="([^"]*)"/)?.[1] ?? "").split(/\s+/).filter(Boolean),
    );
    /* THE INSTRUMENT FIRST. If the body tag stops being a literal className — a template
       literal, a variable, a helper — this reader returns an empty set and the sweep below
       passes on nothing, which is exactly the shape of failure this file exists to catch. */
    expect(carried, "layout.tsx's <body> className is no longer a plain string").toContain(
      "min-h-dvh",
    );

    const scoped = new Set([...CSS.matchAll(/\bbody\.([A-Za-z0-9_-]+)/g)].map((m) => m[1] ?? ""));
    expect(
      [...scoped].filter((cls) => !carried.has(cls)).sort(),
      "these rules wait for a body class nothing sets, and are inlined into every PDF export",
    ).toEqual([]);
  });

  it("keeps no report print rule no component can reach", () => {
    // Zero references repo-wide outside this stylesheet.
    expect(CSS).not.toContain(".report-print-kpi");
  });
});
