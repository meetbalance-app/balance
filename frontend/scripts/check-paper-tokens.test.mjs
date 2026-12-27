/**
 * The gate has to be able to FAIL, and this is what says so.
 *
 * A completeness check is the easiest kind to write wrong: parse nothing, compare two empty sets,
 * report OK. So the parser is fed a block it must read, a block missing a token, and a block whose
 * value is the light one where P3 says it must be a step darker.
 */
import { describe, expect, it } from "vitest";

import { PAPER_LINES, colourTokens, declarationsIn } from "./check-paper-tokens.mjs";

const CSS = `
  :root {
    --c-bg-surface: 252 250 246;
    --c-border: 227 222 210;
    --r2: 9px;
    --ctl-line: rgb(227 222 210);
  }
  .report-paper,
  .dark .report-paper {
    --c-bg-surface: 252 250 246;
    --c-border: 209 203 188;
  }
`;

describe("the paper-token gate", () => {
  it("reads a block, and reads only the r g b triples as colours", () => {
    const light = declarationsIn(CSS, "  :root {");
    expect(light).not.toBeNull();
    /* `--r2` is a length and `--ctl-line` is a complete colour function; neither can be compared as
       a triple, and counting them would make the gate fail on tokens it cannot check. */
    expect([...colourTokens(light).keys()]).toEqual(["--c-bg-surface", "--c-border"]);
  });

  it("finds the sheet's own block, under both selectors", () => {
    const paper = declarationsIn(CSS, "  .report-paper,");
    expect(paper?.get("--c-bg-surface")).toBe("252 250 246");
  });

  it("knows a missing token from a present one", () => {
    const light = colourTokens(declarationsIn(CSS, "  :root {"));
    const paper = declarationsIn(
      CSS.replace("    --c-border: 209 203 188;\n", ""),
      "  .report-paper,",
    );
    const missing = [...light.keys()].filter((name) => !paper.has(name));
    expect(missing).toEqual(["--c-border"]);
  });

  it("holds P3 as a value and not as a hope", () => {
    // The three the sheet moves, and the value it moves each of them to.
    expect(Object.keys(PAPER_LINES).sort()).toEqual([
      "--c-border",
      "--c-border-soft",
      "--c-border-strong",
    ]);
    expect(PAPER_LINES["--c-border"]).toBe("209 203 188");
    // And a sheet that kept the light value would be caught: it is not what P3 asks for.
    const paper = declarationsIn(CSS.replace("209 203 188", "227 222 210"), "  .report-paper,");
    expect(paper.get("--c-border")).not.toBe(PAPER_LINES["--c-border"]);
  });

  it("returns null rather than guessing when the block is not there", () => {
    expect(declarationsIn(CSS, "  .nothing-like-this {")).toBeNull();
  });
});
