/**
 * Open the PDF the product actually produces.
 *
 * WHY. Every other check in this repo reads source, DOM or JSON. None opened the file the reader
 * receives — and in one morning that gap let two OPPOSITE defects through, neither visible to any
 * existing test:
 *
 *   1. All fourteen exported reports were set in the wrong typeface. The embedded face was
 *      present, injected and loaded; a rule elsewhere with the same family name could not load,
 *      and the browser walked the stack down to the host's sans. document.fonts.check answered
 *      true the whole time.
 *   2. The first repair produced fourteen A4 documents of the right length with zero fonts and
 *      zero text — pages that render and say nothing.
 *
 * IT DRIVES THE REAL ROUTE, NOT A FIXTURE PIPELINE. An earlier version of this check built its own
 * page and called `finishReportPdf` on it. It was green while the shipped export was wrong, which
 * is the worst state a gate can be in — worse than no gate, because it answers the question
 * confidently. It now POSTs a captured real payload to the route handler the backend calls, so
 * everything between the request and the bytes is the product: the local stylesheet load, the
 * screen-render wrapper, the overrides, the cover and TOC injection, and the print.
 *
 * WHAT IT NEEDS: a browser, and a build to read the app CSS from. CI's ordinary frontend job has
 * neither at test time, so it runs in its own step after the build (see .github/workflows/ci.yml).
 * It FAILS rather than skips when the build is missing — a gate that quietly measures nothing is
 * the shape it exists to replace.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { inspectPdf, judgePdf } from "../../scripts/check-pdf-artefact.mjs";
import canvasPayload from "./__fixtures__/report-canvas-export-payload.json";
import payload from "./__fixtures__/report-export-payload.json";
import { launchPdfBrowser } from "./report-pdf-finish";
import { referencesOutside } from "@/test/document-references";

/** The request body a real export sent, captured from the running app. */
const REAL_PAYLOAD = payload as Record<string, unknown>;

async function renderThroughTheRoute(
  body: Record<string, unknown> = REAL_PAYLOAD,
): Promise<Uint8Array> {
  // Imported lazily: the route module pulls in playwright at call time, and importing it at the
  // top of the file would load a browser driver into every test run in this directory.
  const { POST } = await import("@/app/render/report-pdf/route");
  const request = new Request("http://127.0.0.1/render/report-pdf", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const response = await POST(request as never);
  if (!response.ok) {
    throw new Error(
      `the render route refused the payload: ${response.status} ${await response.text()}`,
    );
  }
  return new Uint8Array(await response.arrayBuffer());
}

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

describe("the exported PDF, read as a file", () => {
  it(
    "carries text and more than one page, in the face it declares",
    { timeout: 180_000 },
    async () => {
      assertBuildPresent();
      const report = inspectPdf(await renderThroughTheRoute());

      const findings = judgePdf(report, { expectFace: "InstrumentSans", minPages: 2, minText: 20 });
      expect(
        findings,
        `the artefact is not sound: ${findings.join(" · ")}\n` +
          `measured: ${report.pages} page(s), ${report.showText} text operator(s), ` +
          `fonts [${report.fonts.join(", ") || "none"}]`,
      ).toEqual([]);

      expect(report.pages, "a real report paginates").toBeGreaterThan(1);
      expect(report.showText, "a document that says nothing is not a document").toBeGreaterThan(20);
    },
  );

  /**
   * WHO DRAWS THE TEXT, not merely which faces are in the file (#660, track 1 — closed).
   *
   * THE DEFECT. Her paper answer of 27 August puts headings, amounts and chart labels in
   * Newsreader and leaves running text and tables to the sans. The rule was written, the face was
   * embedded, the renderer reported at print time that six visible headings resolved to
   * "Newsreader PDF" with paintable=true, and the fonts.check API agreed. The artefact disagreed:
   * of 5.737 text-showing operations in a real twelve-block export, 249 — 4,3% — were in the
   * serif, and all 249 were one line of the data appendix. Every heading, every table amount and
   * the 40px cover title were painted in the body face.
   *
   * THE CAUSE. A universal selector beats a specific one ON A CHILD ELEMENT. The sans rule is
   * written against the print target and all its descendants; the serif rule named the headings
   * themselves. Our section titles carry their text in a span inside the h4 — so the h4 computed
   * to the serif, the span computed to the sans, and the paint follows the span. The one place
   * that came out right was the appendix total, the only amount with no wrapping element.
   *
   * WHAT IT COST. Four candidate causes died first — the face not embedding, a family-name
   * collision, the fonts.check API answering true, the stack falling through — over two days,
   * because it is invisible to anyone reading the rules and obvious within a minute of rendering
   * the real shapes and reading the computed style of the CHILD.
   *
   * WHY THE COUNT AND NOT THE FONT LIST. `judgePdf` above asks whether the face is EMBEDDED, and
   * it answered yes for two weeks while 4,3% of the text used it. Embedding is not drawing. This
   * is the only check in the repo that could have caught that, so it counts the operations.
   */
  /**
   * THE WORDMARK ON THE COVER IS THE THIRD FACE (her cover ruling of 4 September: "16px Lora 600
   * (merkoverdracht v3.2; tot 3 september stond hier Newsreader, dat was achterhaald)").
   *
   * MEASURED HERE RATHER THAN READ, because the same trap as #660 is one selector away: the face
   * loads, `document.fonts.check` says yes, and the mark still comes out in whatever painted the
   * line before. Red/green on this fixture, 4 September: with the rule the file carries
   * `Lora-SemiBold` and Newsreader loses exactly the eight runs of the mark (893 → 885); with the
   * old rule Lora is absent from the file altogether.
   *
   * A FONT-LIST ASSERTION IS THE RIGHT SHAPE HERE, unlike the share below it. The mark is six
   * letters on one sheet, so a share would be noise — but the face travels for the mark and for
   * nothing else, so its PRESENCE is exactly the question. The run parser cannot name the subset
   * (it lands in the "?" bucket), which is why this reads `fonts` and not `byFace`.
   */
  it("carries the cover wordmark's own face", { timeout: 180_000 }, async () => {
    assertBuildPresent();
    const report = inspectPdf(await renderThroughTheRoute());

    expect(
      report.fonts.some((face) => /Lora/i.test(face)),
      `the cover wordmark is set in Lora 600 and nothing else in the document is, so the face ` +
        `travels only if the mark is painted in it; the export carries ` +
        `[${report.fonts.join(", ")}].`,
    ).toBe(true);
  });

  it(
    "sets its headings and amounts in the serif, and can prove it from the bytes",
    { timeout: 180_000 },
    async () => {
      assertBuildPresent();
      const report = inspectPdf(await renderThroughTheRoute());

      expect(
        report.fonts.some((face) => /Newsreader/i.test(face)),
        `headings and amounts are set in Newsreader, so it must travel with the file; the export ` +
          `carries [${report.fonts.join(", ")}].`,
      ).toBe(true);

      const total = report.runs.length;
      const serif = Object.entries(report.byFace)
        .filter(([face]) => /Newsreader/i.test(face))
        .reduce((sum, [, n]) => sum + n, 0);
      const share = total === 0 ? 0 : serif / total;

      /* A FLOOR WELL UNDER THE MEASUREMENT AND WELL OVER THE DEFECT. This document measures ~39%
         and the broken one measured 4,3%; 25% separates them by a margin no ordinary edit crosses,
         and does not turn a report with one more paragraph of prose into a red build. */
      expect(
        share,
        `only ${(share * 100).toFixed(1)}% of ${total} text operation(s) are in the serif ` +
          `(${JSON.stringify(report.byFace)}). Headings and amounts are the serif's, and at this ` +
          `share they are being painted by something else.`,
      ).toBeGreaterThan(0.25);

      /* AND THE HEADINGS AS A CLASS, which is what the share above cannot isolate. R21: at 13px
         and up the serif is free, and in this document everything at that size is a heading, a
         section title or a headline figure — except the cover's subtitle, one line of prose at
         14.5px (`buildPrintCss`, `.cover-subtitle`) that her rule leaves to the sans. The class
         is therefore read from 15px up, above that line. Measured across a real twelve-block
         export, 14 September, the day the contents page left the mailed route: 152 of 160
         operations at 15px or larger are serif — the 47px title and the 19px block titles — and
         the eight that are not are the wordmark's, set in Lora by her cover ruling. At 13px the
         same document reads 152 of 259, because a text-showing operation is one glyph and the
         subtitle is 99 of them; with the contents page it read 505 of 672 (its block titles were
         serif too), which is how a 13px class held a 60% floor until the page went. Before the
         repair of #660 every one of those was sans: 0 of 670. A floor of 60% sits between 0 and
         95 with room on both sides. */
      const HEADING_FLOOR_PT = 11.25; // 15px
      const big = report.runs.filter((r) => r.pt >= HEADING_FLOOR_PT);
      const bigSerif = big.filter((r) => /Newsreader/i.test(r.face)).length;
      expect(big.length, "a report has text above body size").toBeGreaterThan(20);
      expect(
        bigSerif / big.length,
        `only ${((bigSerif / big.length) * 100).toFixed(1)}% of the ${big.length} text ` +
          `operation(s) at 15px or larger are in the serif. At that size this document is ` +
          `headings and figures, and those are the serif's.`,
      ).toBeGreaterThan(0.6);

      /* THE LARGEST TEXT ON THE PAGE IS THE TITLE, and a title is a heading. This is the assertion
         that was red before the repair for a reason no font list could show: the 40px cover title
         sits OUTSIDE the print target, so the serif rule never reached it at all. */
      expect(
        report.largest.face,
        `the largest text in the document (${report.largest.pt}pt) is set in ` +
          `${report.largest.face}; the title of a report is a heading.`,
      ).toMatch(/Newsreader/i);
    },
  );

  /**
   * A HOSTED INSTALLATION'S DOCUMENT PRINTS THE SAME FILE (#2250).
   *
   * A cloud tenant with a hosted renderer asks the route for the finished document and sends it to
   * a renderer that has no network and runs no script. Printed the way that renderer prints it — a
   * fresh context with script off, the document served at an address of its own, every request but
   * `data:` refused and recorded, `document.fonts.ready`, then `page.pdf()` with the options the app
   * sends — it must ask for nothing outside itself and give the bytes the in-process path gives
   * for the same payload (taken off the canvas in a real export), the two timestamps aside.
   * Measured on 12 October 2026: 0.81 MB of document, five pages, identical bytes.
   */
  it(
    "is the same file when a hosted renderer prints the finished document",
    { timeout: 180_000 },
    async () => {
      assertBuildPresent();
      const own = await renderThroughTheRoute(canvasPayload);

      const { POST } = await import("@/app/render/report-pdf/route");
      const answer = await POST(
        new Request("http://127.0.0.1/render/report-pdf", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ ...canvasPayload, output: "document" }),
        }) as never,
      );
      expect(answer.status).toBe(200);
      const { html } = (await answer.json()) as { html: string };
      expect(referencesOutside(html), "the renderer refuses a document that asks").toEqual([]);

      const browser = await launchPdfBrowser();
      try {
        const context = await browser.newContext({
          viewport: { width: 920, height: 1400 },
          deviceScaleFactor: 2,
          javaScriptEnabled: false,
        });
        const outside: string[] = [];
        let served = false;
        await context.route("**/*", (route) => {
          const url = route.request().url();
          if (!served && url === "https://render.invalid/") {
            served = true;
            return route.fulfill({
              status: 200,
              contentType: "text/html; charset=utf-8",
              body: html,
            });
          }
          if (url.startsWith("data:")) return route.continue();
          outside.push(url);
          return route.abort();
        });
        const page = await context.newPage();
        await page.goto("https://render.invalid/", { waitUntil: "load" });
        await page.evaluate(() => document.fonts.ready.then(() => undefined));
        const hosted = await page.pdf({
          format: "A4",
          printBackground: true,
          preferCSSPageSize: true,
          displayHeaderFooter: false,
        });
        expect(outside, "nothing is asked for while it prints").toEqual([]);

        const stamped = (bytes: Uint8Array) =>
          Buffer.from(bytes)
            .toString("latin1")
            .replace(/\/(CreationDate|ModDate) \(D:[^)]*\)/g, "/$1 ()");
        expect(stamped(hosted) === stamped(own), "the hosted file differs from the own one").toBe(
          true,
        );
      } finally {
        await browser.close();
      }
    },
  );
});
