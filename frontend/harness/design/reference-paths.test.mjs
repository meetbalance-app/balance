/**
 * The harness must say WHICH delivered file is missing, in a sentence (#585).
 *
 * All five reference paths point into `private/`, which is gitignored in full, so the delivery can
 * be replaced wholesale — its 614 files carry one mtime — and there is no second copy. What the
 * operator used to get was `ENOENT … open '/opt/…'`, or `variable block not found`, from whichever
 * read ran first: a stack trace that reads like a bug in the tool.
 *
 * These assertions are over the two pure functions, so they need neither the delivery nor its
 * absence to be arranged on disk.
 */
import { describe, expect, it } from "vitest";

import { absentFallbacks, missingReferences, referenceFailure } from "./config.mjs";

const CFG = {
  refHtml: "/delivered/SPEC/ijkpunt/BalanceDash.dc.html",
  refDir: "/delivered/SPEC/studies",
  refVars: "/shots/ref-vars-light.css",
  refComponentVars: "/shots/ref-vars-v35-light.css",
  refComponentVarsDark: "/shots/ref-vars-v35-dark.css",
};

const nothingExists = () => false;
const everythingExists = () => true;

describe("reference paths", () => {
  it("names every required path that is not on disk, and only those", () => {
    const missing = missingReferences(CFG, nothingExists);
    expect(missing.map((m) => m.key)).toEqual(["refHtml", "refDir"]);
    expect(missing[0].path).toBe(CFG.refHtml);
  });

  it("reports a missing fallback separately — it must not stop a harness that works", () => {
    // Measured 2026-08-27: all three of these were already gone and every run was green, because
    // the reference carries its own token block. Failing on them would break a working harness.
    expect(absentFallbacks(CFG, nothingExists).map((m) => m.key)).toEqual([
      "refVars",
      "refComponentVars",
      "refComponentVarsDark",
    ]);
  });

  it("finds nothing when the delivery is there", () => {
    expect(missingReferences(CFG, everythingExists)).toEqual([]);
    expect(absentFallbacks(CFG, everythingExists)).toEqual([]);
  });

  it("says which key, which path, what it is for, and that there is no copy", () => {
    const message = referenceFailure(missingReferences(CFG, nothingExists));
    expect(message).toContain("refHtml");
    expect(message).toContain(CFG.refHtml);
    expect(message).toContain("the ijkpunt");
    expect(message).toContain("OUTSIDE this repository");
    expect(message).toContain("local.config.json");
    // A stack trace is what this replaces: no `at ` frames, and it reads as prose.
    expect(message).not.toMatch(/^\s+at /m);
  });

  it("agrees with itself about how many there are", () => {
    expect(referenceFailure(missingReferences(CFG, nothingExists))).toContain(
      "2 reference paths named in",
    );
    expect(referenceFailure([{ key: "refHtml", what: "the ijkpunt", path: "/x" }])).toContain(
      "1 reference path named in",
    );
  });
});
