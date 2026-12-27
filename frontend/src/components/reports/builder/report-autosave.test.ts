/**
 * Her §19 in one sentence: **"Een sessie met alleen tekstwijzigingen maakt geen versie."**
 *
 * That rule is only real if two signatures disagree about the same edit — a save must see a
 * retyped title, a version must not. Nothing else in the tree measures the difference, and it is
 * the difference that decides how many versions a day's work leaves behind.
 */
import { describe, expect, it } from "vitest";

import type { ReportTemplateConfig } from "@/lib/types";

import { saveSignature, structuralSignature } from "./report-autosave";

const BASE = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 5 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Where it went" },
    },
  ],
} as unknown as ReportTemplateConfig;

function withTitle(title: string): ReportTemplateConfig {
  return JSON.parse(
    JSON.stringify({
      ...BASE,
      widgets: [{ ...BASE.widgets[0], style: { title } }],
    }),
  ) as ReportTemplateConfig;
}

const meta = { name: "Household", description: "A story" };

describe("what a save sees and a version does not", () => {
  it("a retyped block title is a save and not a version", () => {
    const before = withTitle("Where it went");
    const after = withTitle("Where the money went");

    expect(saveSignature({ ...meta, config: before })).not.toEqual(
      saveSignature({ ...meta, config: after }),
    );
    expect(structuralSignature(before)).toEqual(structuralSignature(after));
  });

  it("so is a renamed report", () => {
    expect(saveSignature({ ...meta, config: BASE })).not.toEqual(
      saveSignature({ ...meta, name: "Quarter", config: BASE }),
    );
    /* NOTHING IS ASSERTED HERE ABOUT THE NAME AND THE STRUCTURE, on purpose: `structuralSignature`
       takes only the config, so "the name is not part of the structure" is true by the signature
       of the function and an expectation would be one that cannot fail. */
  });

  it("a changed metric is BOTH, because it changes what the report counts", () => {
    const after = JSON.parse(JSON.stringify(BASE)) as ReportTemplateConfig;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (after.widgets[0] as any).datasource.metrics = ["expense", "income"];

    expect(saveSignature({ ...meta, config: BASE })).not.toEqual(
      saveSignature({ ...meta, config: after }),
    );
    expect(structuralSignature(BASE)).not.toEqual(structuralSignature(after));
  });

  it("and so is moving a block, which is the arrangement and not the text", () => {
    const after = JSON.parse(JSON.stringify(BASE)) as ReportTemplateConfig;
    after.layout[0]!.y = 5;

    expect(structuralSignature(BASE)).not.toEqual(structuralSignature(after));
  });
});
