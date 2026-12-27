import { describe, expect, it } from "vitest";

import { buildPrintCss, parseLabels, type ReportMeta } from "./report-pdf-finish";

/**
 * A RULE THAT CANNOT WIN IS A RULE THAT WAS NEVER WRITTEN, and nothing else in the toolchain can
 * see it.
 *
 * The defect, measured on this branch before it shipped: her paper answer asks for 30px of air
 * between blocks, so `.report-print-row { margin-bottom: 30px }` was added to the print CSS — and
 * forty-six lines below it, in the same injected stylesheet, `.report-print-row { … margin-bottom:
 * 5mm }` already stood. Identical selector, identical specificity, so source order decides and the
 * later one wins every element. The export kept the spacing it had. The CSS parsed, the class was
 * on the element, the full gate was green, and the only way to find it was to read both rules.
 *
 * `check-css-shadowed.mjs` exists for exactly this shape and could not reach it: it reads
 * `globals.css`, and this stylesheet is a template literal in a TypeScript module that is composed
 * at request time and injected into a headless page. A gate that cannot see the file cannot fail
 * on it, which is why this one calls the builder rather than reading a file.
 *
 * WHAT IT ASSERTS: within one cascade context, no exact selector may set the same property twice.
 * Equal selector text means equal specificity, so the earlier declaration is unreachable — always,
 * not sometimes. Two declarations in ONE block are left alone: that is the fallback idiom (a plain
 * colour under a gradient), and both are intended.
 */

const META: ReportMeta = {
  template: "Household cashflow",
  generatedAt: "2026-08-29 09:00",
  title: "Household cashflow",
  subtitle: "A test fixture",
  period: "2026-01-01 - 2026-12-31",
  domain: "balance.local",
  fxEstimate: "",
  cover: "on",
  paper: "a4",
  widgets: [{ title: "Money flow" }],
  labels: {},
};

type Declaration = {
  selector: string;
  property: string;
  important: boolean;
  context: string;
  block: number;
  line: number;
};

/**
 * Every declaration in the sheet, with the at-rule context it sits in.
 *
 * Deliberately a scanner and not a regex over whole rules: the sheet holds `@media`, `@page` and
 * `@font-face` blocks, and a declaration inside one of those is not competing with the same
 * selector outside it. Comparing across contexts would invent findings; ignoring the nesting
 * would miss them.
 */
function readDeclarations(css: string): Declaration[] {
  const out: Declaration[] = [];
  const stack: string[] = [];
  let buffer = "";
  let block = 0;
  let line = 1;

  const flush = (selectorList: string, body: string, blockId: number, atLine: number) => {
    const context = stack.join(" > ");
    for (const rawSelector of selectorList.split(",")) {
      const selector = rawSelector.replace(/\s+/g, " ").trim();
      if (!selector) continue;
      for (const rawDecl of body.split(";")) {
        const colon = rawDecl.indexOf(":");
        if (colon < 0) continue;
        const property = rawDecl.slice(0, colon).replace(/\s+/g, " ").trim().toLowerCase();
        if (!property || property.startsWith("--")) continue;
        out.push({
          selector,
          property,
          important: /!important/i.test(rawDecl),
          context,
          block: blockId,
          line: atLine,
        });
      }
    }
  };

  // Comments carry example CSS in this codebase; strip them before anything else.
  const source = css.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));

  for (let i = 0; i < source.length; i++) {
    const char = source[i];
    if (char === "\n") line++;
    if (char === "{") {
      const head = buffer.replace(/\s+/g, " ").trim();
      buffer = "";
      if (head.startsWith("@")) {
        stack.push(head);
        continue;
      }
      // A plain rule: consume to its matching close brace. Nesting inside a plain rule does not
      // occur in this sheet, and treating it as flat would misattribute declarations, so assert
      // rather than assume.
      const end = source.indexOf("}", i);
      expect(end, `unterminated rule near line ${line}`).toBeGreaterThan(i);
      const body = source.slice(i + 1, end);
      expect(body, `nested rule near line ${line} is not supported by this reader`).not.toContain(
        "{",
      );
      flush(head, body, ++block, line);
      line += (body.match(/\n/g) ?? []).length;
      i = end;
      continue;
    }
    if (char === "}") {
      stack.pop();
      buffer = "";
      continue;
    }
    buffer += char;
  }
  return out;
}

describe("the injected print stylesheet", () => {
  const css = buildPrintCss(META, parseLabels({}));
  const declarations = readDeclarations(css);

  it("is actually read by this test", () => {
    // THE INSTRUMENT FIRST. A reader that returns nothing passes every assertion below it.
    expect(declarations.length).toBeGreaterThan(150);
    expect(
      declarations.some(
        (d) =>
          d.selector === "#report-builder-print-target .report-print-row" &&
          d.property === "margin-bottom",
      ),
      "her 30px rule is no longer in the sheet under the selector this test knows",
    ).toBe(true);
  });

  it("declares no rule a later rule silently overrides", () => {
    const byKey = new Map<string, Declaration[]>();
    for (const decl of declarations) {
      const key = `${decl.context}||${decl.selector}||${decl.property}`;
      byKey.set(key, [...(byKey.get(key) ?? []), decl]);
    }

    const dead: string[] = [];
    for (const group of byKey.values()) {
      // Same block twice is the fallback idiom, not a defect.
      const blocks = new Set(group.map((d) => d.block));
      if (blocks.size < 2) continue;
      for (let i = 0; i < group.length - 1; i++) {
        const decl = group[i]!;
        const later = group.slice(i + 1);
        const beaten = decl.important
          ? later.some((d) => d.important && d.block !== decl.block)
          : later.some((d) => d.block !== decl.block);
        if (beaten) {
          dead.push(
            `${decl.selector} { ${decl.property} } at line ${decl.line} is overridden by an ` +
              `identical selector later in the same sheet`,
          );
        }
      }
    }

    expect(dead.sort()).toEqual([]);
  });
});
