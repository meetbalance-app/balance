import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * #647 — a source test, deliberately.
 *
 * The defect was not in one axis but in a habit: five of the eight axes in the printed report
 * carried no `tickFormatter` at all, so recharts printed the raw JavaScript number — a DOT for
 * the decimal separator in a Dutch document, no thousands grouping, no locale. It only showed up
 * where the values happened to have decimals, which is why it survived.
 *
 * Rendering every chart type to assert this would need a DOM, a ResizeObserver stub and real
 * data; the invariant is about the markup, so the markup is what is asserted — the same shape as
 * `cashflow-bar-invariants.test.ts`.
 */
const SOURCE = readFileSync(join(__dirname, "report-print-document.tsx"), "utf8");

/** Strip comments so a `tickFormatter` mentioned in prose cannot satisfy the assertion. */
const CODE = SOURCE.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

/** The element ends at the first `/>` outside braces: a prop may hold an element of its own
    (`tick={<AxisAmountTick … />}`, #2128), whose `/>` is not the axis's. */
function closeOf(from: number): number {
  let depth = 0;
  for (let i = from; i < CODE.length - 1; i++) {
    const ch = CODE[i];
    if (ch === "{") depth++;
    else if (ch === "}") depth--;
    else if (depth === 0 && ch === "/" && CODE[i + 1] === ">") return i;
  }
  return -1;
}

function axisElements(tag: "XAxis" | "YAxis" | "PolarAngleAxis"): string[] {
  const out: string[] = [];
  const re = new RegExp(`<${tag}\\b`, "g");
  let m: RegExpExecArray | null;
  while ((m = re.exec(CODE)) !== null) {
    const close = closeOf(m.index);
    if (close === -1) continue;
    out.push(CODE.slice(m.index, close + 2));
  }
  return out;
}

describe("printed report axes", () => {
  it.each(["XAxis", "YAxis"] as const)("every %s carries a tickFormatter", (tag) => {
    const elements = axisElements(tag);
    expect(elements.length).toBeGreaterThan(0);
    const without = elements.filter((el) => !el.includes("tickFormatter"));
    expect(without).toEqual([]);
  });

  it("formats numeric ticks through the shared locale-aware helper", () => {
    expect(CODE).toContain("formatAxisLabel");
    // Never the bare constructor on an axis: that is what emitted the English point.
    const onAxes = [...axisElements("XAxis"), ...axisElements("YAxis")];
    for (const el of onAxes) {
      expect(el).not.toContain("Intl.NumberFormat");
    }
  });

  it("spells every category tick through the shared helper and never shortens it", () => {
    /* #647 stopped the axis BLANKING a long name; her §5 stops it CUTTING one: "Afkappen mag
       alleen waar dezelfde tekst elders voluit staat", and the ledger under a chart lists the
       series, not the categories, so an axis name has no second copy. The twelve-character cut
       lived in a local `axisLabel`; the helper that replaced it is tested on its own. */
    expect(CODE).not.toContain("function axisLabel");
    /* `xKey` rather than the literal `dataKey={xKey}`: since rule 70 (#1269) the line and area
       axes key on `ts` when the axis carries loose dates — and still spell every tick through the
       same helper, which is the invariant. */
    const categoryAxes = [
      ...axisElements("XAxis").filter((el) => el.includes("xKey")),
      ...axisElements("PolarAngleAxis"),
    ];
    expect(categoryAxes.length).toBe(4);
    for (const el of categoryAxes) {
      expect(el).toContain("axisTickLabel(");
    }
  });
});
