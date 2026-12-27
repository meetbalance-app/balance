/**
 * A block refuses to draw when its settings no longer match the data it was given.
 *
 * THE DEFECT. `detectMetricKeys` prefers the metrics the widget asks for, and when none of them
 * is present in the dataset it falls back to "any numeric column row 0 happens to have". So a
 * widget switched from [income, expense] to [net] keeps drawing income and expense — under a
 * heading that now says Net. Nothing on the page says the picture answers a question the reader
 * is no longer asking.
 *
 * This is the precondition for a live loop, not a nicety. The moment editing is instant, config
 * and dataset are out of step for a beat on every change, and a renderer that guesses in that gap
 * produces a prettier wrong number — which is the one outcome that would make this whole
 * programme a mistake.
 *
 * THE ASSERTION IS THE READER'S: the old figures must not be on the page. A `data-` attribute
 * carries the same fact for the two PDF paths, which scrape a fixed DOM contract.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";
import { widgetAnswerState } from "./resolution-scope";
import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** What the reader is asking for now: one metric, `net`. */
const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "income_vs_expense_trend",
        dimensions: ["month"],
        metrics: ["net"],
        filters: { exclude_internal: true },
      },
      style: { title: "Net result" },
    },
  ],
};

/** What the backend answered, before the metric was changed: income and expense, and no net. */
const STALE: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "income_vs_expense_trend",
    question: {
      datasource_key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["income", "expense"],
      filters: { exclude_internal: true },
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [{ month: "2026-01", income: 4820, expense: 3110 }],
  },
];

function renderWith(resolved: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={resolved}
      templateName="Board pack"
      templateDescription="A complete household story"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
}

describe("a block whose settings disagree with its data", () => {
  it("does not draw the figures it was not asked for", () => {
    const { unmount } = renderWith(STALE);
    /* SEPARATORS STRIPPED FIRST. The figures render as "4,820" and "3,110", so searching the raw
       text for "4820" is an assertion that cannot fail — it would have passed against the very
       defect it was written for, in every locale. */
    const digits = (document.body.textContent ?? "").replace(/[.,\u202f\u00a0\s]/g, "");
    expect(
      digits,
      "4820 is the previous question's income; printing it under a heading that says Net is the defect",
    ).not.toContain("4820");
    expect(digits, "3110 is the previous question's expense").not.toContain("3110");
    unmount();
  });

  it("says so where the chart would have been", () => {
    const { unmount } = renderWith(STALE);
    const refused = document.querySelector("[data-widget-refused]");
    expect(
      refused,
      "the block must declare its refusal in the DOM both PDF paths scrape",
    ).not.toBeNull();
    expect(
      (refused?.textContent ?? "").trim().length,
      "and say something to the reader",
    ).toBeGreaterThan(0);
    unmount();
  });

  it("refuses when the question matches but the data carries neither column", () => {
    /* THE HOLE THE STALE CHECK CANNOT REACH, and the reason `detectMetricKeys` had to stop
       guessing rather than lean on the check above. Both sides record the metrics as REQUESTED,
       and the datasource coerces to what it supports AFTER the stamp is taken — so the question
       and the widget agree exactly while the dataset carries no `net` at all. There is nothing
       stale to detect, and the fallback drew income and expense under the Net heading. */
    const coerced: ReportResolvedWidget[] = [
      {
        ...STALE[0]!,
        question: { ...STALE[0]!.question!, metrics: ["net"] },
        dataset: [{ month: "2026-01", income: 4820, expense: 3110 }],
      },
    ];
    const { unmount } = renderWith(coerced);
    const digits = (document.body.textContent ?? "").replace(/[.,\u202f\u00a0\s]/g, "");
    expect(digits, "income drawn under a heading that says Net").not.toContain("4820");
    expect(digits, "expense drawn under a heading that says Net").not.toContain("3110");
    const refused = document.querySelector('[data-widget-refused="metric-not-in-dataset"]');
    expect(refused, "and it names the reason, which is not an empty period").not.toBeNull();
    unmount();
  });

  /* ── The appendix is a second reader of the same refusal ────────────────────────────────────
   *
   * Held by nothing: the digit assertions above run over `document.body.textContent`, so they DO
   * reach the appendix — but only for the metric-mismatch gate. A block refused because its
   * PERIOD moved took a different path, and nothing looked at what the appendix did with it.
   *
   * It is the harder place to notice, because a reader who has accepted the block's refusal has
   * stopped looking, and the appendix prints "up to six rows for auditability" — the section
   * whose whole purpose is that a figure can be checked. */
  it("keeps a period-refused block's figures out of the data appendix too", () => {
    const lastPeriod: ReportResolvedWidget[] = [
      {
        ...STALE[0]!,
        question: {
          ...STALE[0]!.question!,
          metrics: ["net"],
          from_date: "2025-12-01",
          to_date: "2025-12-31",
        },
        dataset: [{ month: "2025-12", net: 9421 }],
      },
    ];

    /* THE FIXTURE GUARD. Staleness has six causes and every one of them empties the appendix, so
       a fixture that is stale for the WRONG reason passes while testing nothing. Under its own
       window this answer answers; only the document's window makes it stale. */
    expect(
      widgetAnswerState(CONFIG.widgets[0]!, lastPeriod[0], {
        fromDate: "2025-12-01",
        toDate: "2025-12-31",
      }),
      "the fixture must be refused for its PERIOD and nothing else",
    ).toBe("answers");

    const view = renderWith(lastPeriod);

    expect(
      document.querySelector('[data-widget-refused="question-changed"]'),
      "the block itself refuses, which is the precondition for the claim below",
    ).not.toBeNull();

    const appendix = document.querySelector(".report-print-appendix");
    expect(appendix, "there is an appendix to look at").not.toBeNull();
    expect(
      document.querySelectorAll("article.report-appendix-widget"),
      "exactly one block, so a zero-node selector cannot pass",
    ).toHaveLength(1);

    const digits = (appendix?.textContent ?? "").replace(/[.,\s\u00a0]/g, "");
    expect(digits, "9421 is December's net; this document's window is January").not.toContain(
      "9421",
    );
    expect(
      appendix?.querySelector("table"),
      "the appendix must not table a refused block's rows",
    ).toBeNull();

    /* DELIBERATELY NOT ASSERTED: the wording. The zeroed summary prints "0 rows" and "No rows
       returned for this widget" — the "the period was empty" falsehood `MissingMetricState`
       exists to avoid, restated one section down. Pinning those strings would cement the defect
       into a test. It is recorded as a finding instead. */
    view.unmount();
  });

  it("draws normally when the answer matches the question", () => {
    const matching: ReportResolvedWidget[] = [
      {
        ...STALE[0]!,
        question: { ...STALE[0]!.question!, metrics: ["net"] },
        dataset: [{ month: "2026-01", net: 1710 }],
      },
    ];
    const { unmount } = renderWith(matching);
    expect(
      document.querySelector("[data-widget-refused]"),
      "a matching answer must not be refused — a rule that only ever refuses is no rule",
    ).toBeNull();
    unmount();
  });
});

/* ── The refusal on the surface a customer's PDF is printed from ────────────────────────────────
 *
 * Every case above mounts `ReportPrintDocument` directly, which proves the screen and the
 * DOM-scrape path refuse. It proves nothing about the HEADLESS page — the surface every
 * scheduled subscription PDF is actually printed from — because nothing anywhere asserts that
 * page mounts the same component over its stored payload.
 *
 * That is the wiring the invariant is about: "a redesign that renders the paper from a different
 * component than the screen loses the refusal on exactly the surface where it matters most, and
 * it would not be visible in any screenshot". A dashboard card can be re-opened and questioned;
 * a document sent to an accountant cannot.
 *
 * SCOPED TO THE PRINT TARGET, not to `document.body`: this page injects a `<style>` block whose
 * CSS text is a text node in the body, and it carries digits (`688px`, `0`) that a body-wide
 * digit assertion would search. */
describe("the refusal reaches the headless render path", () => {
  function headlessPayload(resolved: ReportResolvedWidget[]): RenderTemplatePayload {
    return {
      config: CONFIG,
      resolved_widgets: resolved,
      template_name: "Board pack",
      template_description: "A complete household story",
      from_date: "2026-01-01",
      to_date: "2026-01-31",
      generated_at: "2026-02-15T10:00:00",
      locale: "en",
    };
  }

  function renderHeadless(resolved: ReportResolvedWidget[]) {
    return renderWithI18n(<ReportTemplatePrint payload={headlessPayload(resolved)} />);
  }

  function printRoot(): HTMLElement {
    const root = document.getElementById("report-builder-print-target");
    if (!root) throw new Error("the headless page mounted no print target at all");
    return root;
  }

  const digitsOf = (el: HTMLElement) => (el.textContent ?? "").replace(/[.,\s\u00a0]/g, "");

  it("carries a stale block's refusal, and not its figures", () => {
    const view = renderHeadless(STALE);
    const root = printRoot();

    /* THE ANTI-VACUITY GUARD. Without it, a page that rendered nothing at all would satisfy
       every "does not contain" assertion below. */
    expect(root.getAttribute("data-report-template")).toBe("Board pack");

    const refused = root.querySelector('[data-widget-refused="question-changed"]');
    expect(refused, "the headless page carries the refusal, by its exact reason").not.toBeNull();
    expect(
      (refused?.textContent ?? "").trim().length,
      "and it SAYS something where the chart would have been",
    ).toBeGreaterThan(0);

    const digits = digitsOf(root);
    expect(digits, "last question's income must not print under this one's heading").not.toContain(
      "4820",
    );
    expect(digits, "nor its expense").not.toContain("3110");
    view.unmount();
  });

  it("carries a missing-metric refusal on the same path", () => {
    const coerced: ReportResolvedWidget[] = [
      { ...STALE[0]!, question: { ...STALE[0]!.question!, metrics: ["net"] } },
    ];
    const view = renderHeadless(coerced);
    const root = printRoot();

    expect(root.querySelector('[data-widget-refused="metric-not-in-dataset"]')).not.toBeNull();
    const digits = digitsOf(root);
    expect(digits).not.toContain("4820");
    expect(digits).not.toContain("3110");
    view.unmount();
  });

  it("draws normally on the same path, so the two above are about the refusal", () => {
    /* THE NEGATIVE CONTROL. Without it, a headless page that had stopped rendering the document
       entirely would pass both cases above. */
    const matching: ReportResolvedWidget[] = [
      {
        ...STALE[0]!,
        question: { ...STALE[0]!.question!, metrics: ["net"] },
        dataset: [{ month: "2026-01", net: 1710 }],
      },
    ];
    const view = renderHeadless(matching);
    const root = printRoot();

    expect(root.querySelector("[data-widget-refused]"), "nothing to refuse here").toBeNull();
    expect(digitsOf(root), "and the figure it was asked for is drawn").toContain("1710");
    view.unmount();
  });
});
