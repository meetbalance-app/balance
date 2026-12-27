/**
 * Every advertised shortcut has a listener (#466).
 *
 * `a — Toggle accounts panel` was listed in the overlay and dispatched an event nothing consumed,
 * so the overlay documented a shortcut that had never worked. This test does not name that one
 * event: it derives the dispatched set from the hook and the listening set from the tree, so the
 * NEXT dangling event fails here too.
 */
import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

function walk(dir: string, out: string[] = []): string[] {
  for (const e of readdirSync(dir)) {
    const p = join(dir, e);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(p)) out.push(p);
  }
  return out;
}

const src = join(process.cwd(), "src");
const files = walk(src);
const all = files.map((f) => readFileSync(f, "utf8")).join("\n");

const dispatched = new Set(
  [
    ...readFileSync(join(src, "hooks/use-keyboard-shortcuts.ts"), "utf8").matchAll(
      /new CustomEvent\(\s*["'`](kb:[a-zA-Z]+)["'`]/g,
    ),
  ].map((m) => m[1]),
);
const listened = new Set(
  [...all.matchAll(/addEventListener\(\s*["'`](kb:[a-zA-Z]+)["'`]/g)].map((m) => m[1]),
);

describe("keyboard shortcuts", () => {
  it("dispatches nothing it does not also listen for", () => {
    expect(dispatched.size).toBeGreaterThan(0);
    const dangling = [...dispatched].filter((e) => !listened.has(e));
    expect(dangling).toEqual([]);
  });
});
