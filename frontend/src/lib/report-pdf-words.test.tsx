/**
 * Read the WORDS of the PDF the mailed route produces.
 *
 * `report-pdf-artefact.test.ts` proves the file carries text, pages and the right faces. It cannot
 * say WHAT the text says, and four invariants are about exactly that (#788, tier 4 — rules 36, 53,
 * 56 and 69): a refused block's sentence reaches the paper and its figure does not; the FX caveat
 * rides in the running footer of every page; the injected cover names the report and the blocks
 * follow it in their order. (Rule 58, a simulated projection saying so on the cover, left with
 * scenario planning, #1392.) Each was held by a DOM test at best, and a DOM test measures the
 * page the browser was handed, not the one the reader receives.
 *
 * RULE 56 USED TO READ "and the contents page lists its blocks". The mailed route's contents page
 * left on 14 September — her R2 ("niets extra: geen inhoudsopgave") and §24 (the attachment IS the
 * document the PDF step makes), confirmed by the owner; `report-pdf-contents.test.ts` holds the
 * finisher's side. This test holds the paper's side: the label the page stamps for a contents
 * heading reaches no page, and the blocks stand on the sheets in the order the layout gives them.
 *
 * THE DOCUMENT IS THE PRODUCT'S OWN. The mailed route's page (`ReportTemplatePrint`) is rendered
 * here, its print target serialised and POSTed to the same route handler the backend calls, so
 * the cover, the footer and the print are the shipped code. The words come back out through
 * poppler (`pdfWords`), and a missing poppler is a red, never a skip.
 *
 * It needs a browser and a build (the route inlines the built stylesheets), so it runs with the
 * artefact check — `vitest.artefact.config.mts`, its own CI step after the build.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import {
  ReportTemplatePrint,
  type RenderTemplatePayload,
} from "@/app/render/report-template/[sessionId]/report-template-print";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { renderWithI18n, waitFor } from "@/test/render";
import { pdfWords } from "../../scripts/check-pdf-artefact.mjs";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** Proves a build exists to read the app CSS from, so a missing one fails here and not silently. */
function assertBuildPresent(): void {
  const root = process.cwd();
  const candidates = [process.env.NEXT_DIST_DIR, ".next", ".next-preflight", ".next-shots"].filter(
    (dir): dir is string => Boolean(dir),
  );
  for (const dir of candidates) {
    try {
      readFileSync(join(root, dir, "BUILD_ID"));
      return;
    } catch {
      continue;
    }
  }
  throw new Error(
    `no build found under ${candidates.join(", ")}. This check reads the artefact, and the route ` +
      `inlines the built app stylesheets — without them it would measure a page the product never ` +
      `serves. Build the frontend first.`,
  );
}

const CONFIG = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 3 },
    { widgetId: "w3", x: 0, y: 7, w: 12, h: 4 },
  ],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
      },
      style: { title: "Where the money went" },
    },
    {
      id: "w2",
      type: "kpi",
      datasource: { key: "cashflow_by_category", dimensions: ["category"], metrics: ["net"] },
      style: { title: "Net result" },
    },
    {
      id: "w3",
      type: "table",
      datasource: { key: "income_vs_expense_trend", dimensions: ["month"], metrics: ["net"] },
      style: { title: "Month by month" },
    },
  ],
} as unknown as ReportTemplateConfig;

/* w3 asks for `net`; its answer carries income and expense and no net — the shape the refusal
   test on the DOM uses. 777777 is the figure that must NOT reach the paper; 123456 the one that must. */
const ANSWERS = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["expense"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [
      { category: "Groceries", expense: 123456 },
      { category: "Rent", expense: 1425.5 },
    ],
  },
  {
    widget_id: "w2",
    widget_type: "kpi",
    datasource_key: "cashflow_by_category",
    question: {
      datasource_key: "cashflow_by_category",
      dimensions: ["category"],
      metrics: ["net"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [{ category: "Groceries", net: -120 }],
  },
  {
    widget_id: "w3",
    widget_type: "table",
    datasource_key: "income_vs_expense_trend",
    question: {
      datasource_key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["net"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-01-31",
    },
    dataset: [{ month: "2026-01", income: 777777, expense: 3110 }],
  },
] as unknown as ReportResolvedWidget[];

const PAYLOAD: RenderTemplatePayload = {
  config: CONFIG,
  resolved_widgets: ANSWERS,
  template_name: "Household board pack",
  template_description: "A complete household story",
  from_date: "2026-01-01",
  to_date: "2026-01-31",
  generated_at: "2026-02-15T10:00:00",
  locale: "en",
  fx_estimate_currencies: ["USD"],
  filtered: true,
  excluded_names: ["Platinum Card"],
};

interface Scraped {
  reportHtml: string;
  labels: { contents: string; fxEstimate: string; page: string };
  refusal: string;
  period: string;
  blockTitles: string[];
}

/** The mailed route's page, rendered by the product and serialised the way the export sends it. */
async function renderTheMailedPage(): Promise<Scraped> {
  const view = renderWithI18n(<ReportTemplatePrint payload={PAYLOAD} />);
  const target = await waitFor(() => {
    const el = document.getElementById("report-builder-print-target");
    if (!el) throw new Error("the print target is not in the DOM yet");
    return el;
  });
  const attr = (name: string) => target.getAttribute(name) ?? "";
  const scraped: Scraped = {
    reportHtml: target.outerHTML,
    labels: {
      contents: attr("data-pdf-label-contents"),
      fxEstimate: attr("data-pdf-label-fx-estimate"),
      page: attr("data-pdf-label-page"),
    },
    refusal: target.querySelector("[data-widget-refused]")?.textContent?.trim() ?? "",
    period: target.querySelector(".report-cover-period")?.textContent?.trim() ?? "",
    blockTitles: Array.from(target.querySelectorAll("h4 > span:first-child")).map(
      (el) => el.textContent?.trim() ?? "",
    ),
  };
  view.unmount();
  return scraped;
}

async function renderThroughTheRoute(reportHtml: string): Promise<Uint8Array> {
  const { POST } = await import("@/app/render/report-pdf/route");
  const request = new Request("http://127.0.0.1/render/report-pdf", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      reportHtml,
      fileName: "words",
    }),
  });
  const response = await POST(request as never);
  if (!response.ok) {
    throw new Error(
      `the render route refused the payload: ${response.status} ${await response.text()}`,
    );
  }
  return new Uint8Array(await response.arrayBuffer());
}

/** One space between words: poppler keeps layout, and a sentence may wrap on the sheet. */
const flat = (text: string) => text.replace(/\s+/g, " ").trim();
/** Digits only, so "€ 123,456.00" and "€ 123.456,00" both read as 12345600. */
const digits = (text: string) => text.replace(/[^0-9]/g, "");

describe("the words of the mailed PDF, read back out of the file", () => {
  it(
    "cover, blocks, footer and refusal all reach the paper — the contents page and the refused figure do not",
    { timeout: 180_000 },
    async () => {
      assertBuildPresent();
      const scraped = await renderTheMailedPage();
      expect(scraped.refusal, "the instrument: the page refused the block").toContain(
        "does not carry that figure",
      );
      expect(scraped.blockTitles, "the instrument: three block titles on the page").toHaveLength(3);
      expect(scraped.labels.fxEstimate, "the instrument: the FX label is on the page").not.toBe("");
      expect(
        scraped.labels.contents,
        "the instrument: the page stamps a contents label, so its absence below can fail",
      ).not.toBe("");

      const { pages, text } = pdfWords(await renderThroughTheRoute(scraped.reportHtml));
      expect(pages.length, "the cover and at least one content page").toBeGreaterThanOrEqual(2);
      const cover = flat(pages[0]!);
      const sheets = flat(pages.slice(1).join(" "));
      const body = flat(text);

      /* RULE 56 — the injected cover, and the blocks in their order on the sheets after it. */
      expect(cover, "the cover names the report").toContain(PAYLOAD.template_name);
      expect(cover, "the cover carries the period line the document scraped").toContain(
        flat(scraped.period),
      );
      expect(cover, "the cover carries her section-23 filter line").toContain(
        "Filter: without Platinum Card",
      );
      expect(body, "no page carries the contents heading (her R2, 14 September)").not.toContain(
        scraped.labels.contents,
      );
      let at = 0;
      for (const title of scraped.blockTitles) {
        const found = sheets.indexOf(title, at);
        expect(found, `the sheets carry "${title}" after the block before it`).toBeGreaterThan(-1);
        at = found + title.length;
      }

      /* RULES 53 AND 69 — the FX caveat rides in the running footer of every page after the
         cover, with the domain and her section-23 word beside it. */
      for (const [index, page] of pages.slice(1).entries()) {
        const line = flat(page);
        expect(line, `page ${index + 2} carries the domain in its footer`).toContain(
          "meetbalance.app",
        );
        expect(line, `page ${index + 2} carries the FX caveat in its footer`).toContain(
          `${scraped.labels.fxEstimate}: USD`,
        );
        expect(line, `page ${index + 2} carries the "filtered" word in its footer`).toContain(
          "filtered",
        );
      }

      /* RULE 36 — the refusal is a DOM contract the print honours: the sentence is on the paper,
         the figures of the previous question are not, and a measured figure beside them is. */
      expect(body, "the refused block's sentence is on the paper").toContain(flat(scraped.refusal));
      expect(digits(body), "the measured expense reached the paper (instrument)").toContain(
        "123456",
      );
      expect(
        digits(body),
        "777777 is the income of the question the block no longer asks; printing it is the defect",
      ).not.toContain("777777");
    },
  );
});
