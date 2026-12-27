/**
 * Reports rank on one money field and then cut (#514) — and the cut must not read an order the
 * server never promised.
 *
 * `sort` is stable, so two categories at the same total keep the order they ARRIVED in, and that
 * order came from a `GROUP BY` with no `ORDER BY`. #928 gave every backend consumer a stated
 * order; this file pins the other half of the acceptance — that the surfaces do not depend on it
 * at all. Same rows in, opposite order in, identical names out.
 *
 * THE ASSERTION IS FORWARD-AGAINST-REVERSED AND NOT AN ABSOLUTE LIST, deliberately. It is the
 * acceptance sentence itself, and it does not have to be rewritten when a cap or a piece of markup
 * moves. What it needs guarding against is passing on nothing at all, so every case also asserts
 * how many names it actually found: two empty renders agree perfectly.
 *
 * THE REPORTS PAGE'S OVERVIEW RING WAS THE FIRST SURFACE HERE, and it left with that page when
 * Insights replaced it (the designer's brief of 25 September 2026). The printed report's two
 * widgets below are the builder's, which did not change, so the file moved in beside them.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import { GeneratedWidgetVisualization } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** Distinctive, non-overlapping words: none is a substring of another, and none occurs in the
 *  surrounding chrome — so finding one in the rendered text means the row was drawn. */
const WORDS = [
  "Zephyr",
  "Quartz",
  "Nimbus",
  "Basalt",
  "Cobalt",
  "Dahlia",
  "Ember",
  "Fjord",
  "Gypsum",
  "Harrow",
];

/** The order the given names appear in the rendered text. Selector-free on purpose: this compares
 *  one render against another, so any extraction that is consistent between the two is sound. */
function orderOfNames(root: HTMLElement, names: string[]): string[] {
  const text = root.textContent ?? "";
  return names
    .map((name) => ({ name, at: text.indexOf(name) }))
    .filter((hit) => hit.at >= 0)
    .sort((a, b) => a.at - b.at)
    .map((hit) => hit.name);
}

/* ── the printed report's widgets ─────────────────────────────────────────── */

function renderWidget(widget: ReportTemplateWidget, dataset: Array<Record<string, unknown>>) {
  const resolved: ReportResolvedWidget = {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: widget.datasource?.key ?? "",
    dataset,
  };
  return renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={resolved}
      period={{ fromDate: "2026-01-01", toDate: "2026-01-31" }}
    />,
  );
}

const PIE_WIDGET: ReportTemplateWidget = {
  id: "p1",
  type: "pie",
  datasource: {
    key: "spending_by_category",
    dimensions: ["category"],
    metrics: ["amount"],
    filters: {},
  },
  style: { title: "Where it went" },
};

/* Two clear winners and eight tied, against a five-segment ring that gives its last place to the
   "Other" bucket — so four names are drawn and two of them come out of the tie. */
const PIE_ROWS = WORDS.map((word, i) => ({
  category: word,
  category_id: `c_${String(i).padStart(2, "0")}`,
  amount: i < 2 ? 900 - i : 100,
}));

describe("the printed report's donut", () => {
  it("draws the same slices whichever order the dataset arrives in", () => {
    const forward = renderWidget(PIE_WIDGET, PIE_ROWS);
    const first = orderOfNames(forward.container, WORDS);
    forward.unmount();

    const backward = renderWidget(PIE_WIDGET, [...PIE_ROWS].reverse());
    const second = orderOfNames(backward.container, WORDS);
    backward.unmount();

    expect(first.length, "the ring must name some slices").toBeGreaterThan(1);
    expect(second, "same rows, opposite order in, identical slices out").toEqual(first);
  });
});

const SANKEY_WIDGET: ReportTemplateWidget = {
  id: "s1",
  type: "sankey",
  datasource: {
    key: "cashflow_by_category",
    dimensions: ["counterparty", "category"],
    metrics: ["amount"],
    filters: {},
  },
  style: { title: "Where the money went" },
};

/* TEN TIED SOURCES ABOVE TWENTY DISTINCT ONES, against a legend that ranks 8 and prints 5. So the
   five names on the sheet are five of ten equals, and nothing but the input's order picks them.

   THE FIRST VERSION OF THIS FIXTURE PUT THE TIE AT THE BOTTOM and the test passed — on nothing.
   The tied rows never reached any cap, `orderOfNames` returned [] from both renders, and two empty
   lists agree perfectly. That is why the length assertion below is not decoration. */
const SANKEY_ROWS = [
  ...WORDS.map((word) => ({ counterparty: word, category: "Groceries", amount: 500 })),
  ...Array.from({ length: 20 }, (_, i) => ({
    counterparty: `Payee ${String(i).padStart(2, "0")}`,
    category: "Groceries",
    amount: 100 - i,
  })),
];

describe("the printed report's money flow", () => {
  it("lists the same counterparties whichever order the dataset arrives in", () => {
    const forward = renderWidget(SANKEY_WIDGET, SANKEY_ROWS);
    const first = orderOfNames(forward.container, WORDS);
    forward.unmount();

    const backward = renderWidget(SANKEY_WIDGET, [...SANKEY_ROWS].reverse());
    const second = orderOfNames(backward.container, WORDS);
    backward.unmount();

    expect(first.length, "the legend prints five names, and five of ten equals is the point").toBe(
      5,
    );
    expect(second, "same flows, opposite order in, identical legend out").toEqual(first);
  });
});
