/**
 * The dashboard's first download carries none of the help articles (#1378).
 *
 * `content.json` holds every help page, some 1.9 MB, and it rode into the dashboard through one
 * import: the figure panel on seven cards read its definitions from `@/lib/help`. #1481 gave the
 * definitions a file of their own and checks the panel's own import lines. This checks the route:
 * it follows every static import from the root layout and the dashboard page, file by file, the
 * way the bundler gathers the first chunk, and fails when the corpus is among them again, through
 * the panel or through any other door. A dynamic `import()` is a chunk of its own and an
 * `import type` is erased, so neither is followed. Walked over the tree before #1481, this reaches
 * `content.json`; over main it does not.
 */
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { SRC, walk } from "@/test/import-walk";

const CORPUS = join(SRC, "lib", "help", "content.json");
// The dashboard is a chunk of its own since the sign-in screen stopped waiting for it: the root
// layout and the page reach it through `import()`. What the dashboard downloads is those chunks
// too, so its own module and the signed-in layout's are entries here as well.
const ENTRIES = [
  join(SRC, "app", "layout.tsx"),
  join(SRC, "app", "page.tsx"),
  join(SRC, "components", "layout", "authenticated-layout.tsx"),
  join(SRC, "components", "dashboard", "dashboard-page.tsx"),
];

describe("the dashboard's first bundle", () => {
  const { files, unresolved } = walk(ENTRIES);

  it("is walked whole: every import of this repository's own code resolves to a file", () => {
    expect(unresolved).toEqual([]);
    // The instrument first: a walk that stopped at its entries would pass the next case on nothing.
    expect(files.size).toBeGreaterThan(100);
    expect(files.has(join(SRC, "components", "dashboard", "figure-explain.tsx"))).toBe(true);
  });

  it("does not carry the help articles", () => {
    expect(files.has(CORPUS), "content.json is reachable from the dashboard route").toBe(false);
  });
});
