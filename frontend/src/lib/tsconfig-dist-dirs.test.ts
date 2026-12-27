import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * EVERY DIST DIR THIS REPO BUILDS INTO IS DECLARED TWICE, AND THE TWO LISTS MUST AGREE.
 *
 * Next 16 generates a SECOND types directory per build — `<distDir>/dev/types` beside
 * `<distDir>/types` — and `next typegen` ADDS the one it is using to `include` if it is not
 * already there. So a build into a dist dir that is listed once and not twice rewrites a tracked
 * file as a side effect. Measured right after the 16.3.4 bump: one preflight run left
 * `tsconfig.json` modified, which is enough for `deploy-review.sh` to refuse the very tree it had
 * just gated.
 *
 * The fix was to list all five up front. This is the part that keeps them in step, because the
 * instruction to do so was a comment, and a comment is not a mechanism.
 */
describe("tsconfig include", () => {
  const raw = readFileSync(join(process.cwd(), "tsconfig.json"), "utf8");
  /* tsconfig.json is JSONC — it carries comments, so it is read with a regex over the include
     entries rather than a JSON parser that would refuse the file. */
  const entries = [...raw.matchAll(/"(\.[\w.-]+)\/((?:dev\/)?types)\/\*\*\/\*\.ts"/g)];

  const dirsWith = (kind: string) =>
    new Set(entries.filter(([, , k]) => k === kind).map(([, dir]) => dir));

  it("declares a dev/types entry for every dist dir it declares a types entry for", () => {
    const plain = dirsWith("types");
    const dev = dirsWith("dev/types");

    expect(plain.size, "no dist dirs found — the regex stopped matching the file").toBeGreaterThan(
      3,
    );
    expect([...plain].filter((dir) => !dev.has(dir))).toEqual([]);
  });

  it("declares no dev/types entry for a dist dir it does not otherwise know", () => {
    // The reverse direction: a stray entry left behind by a one-off build (`.next-next16` was one
    // while the Next 16 bump was being measured) is dead weight that reads as a supported path.
    const plain = dirsWith("types");
    const dev = dirsWith("dev/types");

    expect([...dev].filter((dir) => !plain.has(dir))).toEqual([]);
  });
});
