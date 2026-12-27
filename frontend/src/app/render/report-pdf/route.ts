import { NextRequest, NextResponse } from "next/server";
import { releaseRenderSlot, renderCallerAllowed, tryAcquireRenderSlot } from "@/lib/render-caller";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { canvasPaperSize, selfContainedCss } from "@/lib/report-hosted-document";
import {
  RENDER_WIDTH,
  buildPaperCss,
  finishReportPdf,
  launchPdfBrowser,
  newPdfPage,
  parseLabels,
  safeFileName,
} from "@/lib/report-pdf-finish";
import type { Browser } from "playwright";

interface PdfRequestBody {
  reportHtml?: unknown;
  stylesheetHrefs?: unknown;
  inlineStyleBlocks?: unknown;
  fileName?: unknown;
  exportProfile?: unknown;
  labels?: unknown;
  /** `"document"`: answer the finished HTML instead of printing it (#2250, a hosted renderer). */
  output?: unknown;
}

/**
 * THE BUILD THIS SERVER IS ACTUALLY RUNNING FROM.
 *
 * `next.config.js` reads `distDir: process.env.NEXT_DIST_DIR || ".next"`, and this route did not:
 * it looked in `.next` unconditionally. The gate builds into `.next-preflight` and the review
 * instance into `.next-shots`, so on both of those the directory does not exist — and the failure
 * was caught and discarded, so the PDF rendered with whatever inline blocks the caller happened to
 * send and nothing anywhere said the app's own stylesheet had not been found.
 *
 * One env var, read from the same place Next reads it.
 */
const DIST_DIR = process.env.NEXT_DIST_DIR || ".next";

/**
 * WHERE NEXT PUTS THE APP'S CSS, AND IT MOVED.
 *
 * Up to Next 15 the app's stylesheets were emitted to `<distDir>/static/css`. Next 16 emits them
 * into `<distDir>/static/chunks` beside the JavaScript — measured on a Next 16.3.4 build of this
 * app: `static/css` does not exist at all and four `.css` files sit in `static/chunks`. The route
 * read the old path unconditionally and returned a 500 saying the stylesheet was unavailable,
 * which is the whole of the Next 16 bump's remaining CI failure.
 *
 * BOTH ARE READ, and that is not belt-and-braces: while the bump is open, `main` builds on 15 and
 * this branch on 16, and the same source has to render a PDF on either. A directory that is not
 * there contributes nothing and is not an error — only finding NO stylesheet anywhere is.
 */
const CSS_DIRS = [
  ["static", "css"], // Next ≤ 15
  ["static", "chunks"], // Next ≥ 16
] as const;

async function loadLocalStylesheetFallback(): Promise<{ blocks: string[]; reason: string | null }> {
  const looked: string[] = [];
  const blocks: string[] = [];
  for (const segments of CSS_DIRS) {
    /* `turbopackIgnore`, and it is a real defect it prevents rather than a warning silenced.
       Turbopack traces a dynamic `path.join(process.cwd(), …)` by assuming the whole project might
       be read, and then COPIES the whole project — public folder included — into the server
       output. Its own words: "leads to all source files … to be deployed as part of the server
       code … can slow down deployments or lead to failures when size limits are exceeded", on a
       product whose hosts are documented at a 2 GB floor.
       Static scoping is not available: `DIST_DIR` is `NEXT_DIST_DIR` and the gate, the review
       instance and a deploy each build into a different one, which is the whole reason this reads
       it at runtime instead of importing. Opting out is therefore the accurate answer — this is a
       read of the BUILD's own output, which is by definition not part of the source trace. */
    const cssDir = path.join(/* turbopackIgnore: true */ process.cwd(), DIST_DIR, ...segments);
    looked.push(cssDir);
    let entries: string[];
    try {
      entries = await readdir(cssDir);
    } catch {
      continue; // Not this Next version's layout; the other entry covers it.
    }
    for (const fileName of entries.filter((entry) => entry.endsWith(".css")).sort()) {
      try {
        const content = await readFile(path.join(cssDir, fileName), "utf8");
        if (content.trim().length > 0) blocks.push(content);
      } catch {
        // Ignore single-file read failures; try remaining CSS files.
      }
    }
  }
  return {
    blocks,
    reason: blocks.length > 0 ? null : `no stylesheet found under ${looked.join(" or ")}`,
  };
}

async function resolveStyleBlocks(
  inlineStyleBlocks: string[],
): Promise<{ blocks: string[]; reason: string | null }> {
  // SECURITY: never fetch caller-supplied stylesheet URLs server-side (blind SSRF). The
  // app's own CSS is read from the local build, combined with the client's inline blocks.
  const local = await loadLocalStylesheetFallback();
  const mergedBlocks: string[] = [...inlineStyleBlocks, ...local.blocks];
  const seen = new Set<string>();
  const blocks = mergedBlocks.filter((block) => {
    const normalized = block.trim();
    if (!normalized || seen.has(normalized)) return false;
    seen.add(normalized);
    return true;
  });
  return { blocks, reason: local.reason };
}

function buildScreenRenderHtml(
  reportHtml: string,
  styleBlocks: string[],
  printCss: string | null = null,
): string {
  const inlineStyleTags = styleBlocks.map((block) => `<style>${block}</style>`).join("\n");
  const overrides = `<style id="pdf-screen-overrides">
html, body { margin: 0; padding: 0; background: #ffffff; }
#balance-screen-root { padding: 0; }
/* THE 688px COLUMN IS FOR THE OTHER PAYLOAD SHAPE — a single-column document that has to be
   given the width of an A4 text block. A payload taken off the canvas arrives as SHEETS, which
   carry their own 794px and their own 20mm margin; clamping those to 688 would print an A4 sheet
   two-thirds of the way across the page. */
#balance-screen-root #report-builder-print-target:not([data-paper-export]) {
  width: ${RENDER_WIDTH}px !important; max-width: ${RENDER_WIDTH}px !important; margin: 0 auto !important;
  background: #ffffff !important; border-radius: 0 !important; box-shadow: none !important; padding: 0 !important;
}
/* The professional cover/TOC (injected below) replace these in the export. */
#balance-screen-root .report-page-cover { display: none !important; }
#balance-screen-root .no-print,
#balance-screen-root .report-drilldown-panel,
#balance-screen-root .report-screen-hint,
#balance-screen-root .recharts-tooltip-wrapper,
#balance-screen-root [role="tooltip"] { display: none !important; }
#balance-screen-root * { animation: none !important; transition: none !important; }
</style>`;
  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    ${inlineStyleTags}
    ${overrides}${printCss === null ? "" : `\n    <style id="pdf-print-css">${printCss}</style>`}
  </head>
  <body class="report-screen-export">
    <main id="balance-screen-root">
      ${reportHtml}
    </main>
  </body>
</html>`;
}

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  if (!renderCallerAllowed(request)) {
    return NextResponse.json({ detail: "Not allowed" }, { status: 401 });
  }
  if (!tryAcquireRenderSlot()) {
    return NextResponse.json({ detail: "Busy rendering; try again shortly" }, { status: 429 });
  }
  let browser: Browser | null = null;

  try {
    const body = (await request.json()) as PdfRequestBody;
    const reportHtml = typeof body.reportHtml === "string" ? body.reportHtml : "";
    const requestedFileName = typeof body.fileName === "string" ? body.fileName : "balance-report";
    const labels = parseLabels(body.labels);

    const inlineStyleBlocks = Array.isArray(body.inlineStyleBlocks)
      ? body.inlineStyleBlocks
          .filter((value): value is string => typeof value === "string")
          .filter((value) => value.trim().length > 0)
      : [];

    if (!reportHtml || !reportHtml.includes("report-builder-print-target")) {
      return NextResponse.json({ detail: "Invalid report payload" }, { status: 400 });
    }

    const { blocks: resolvedStyleBlocks, reason: styleReason } =
      await resolveStyleBlocks(inlineStyleBlocks);
    /* LOUDLY, because the alternative is a document that renders and says nothing.
       A PDF with no stylesheet at all is not a degraded export, it is an unreadable one — the same
       class as the fourteen empty A4 pages `check-pdf-artefact.mjs` was written for — and it left
       the building silently for as long as this route looked in the wrong directory. When the
       caller DID send inline blocks the export is still usable, so that case warns instead of
       failing: refusing there would break a working path to report a missing fallback. */
    if (resolvedStyleBlocks.length === 0) {
      return NextResponse.json(
        { detail: `Report stylesheet unavailable: ${styleReason ?? "no style blocks resolved"}` },
        { status: 500 },
      );
    }
    if (styleReason) {
      console.warn(`[report-pdf] ${styleReason} — falling back to the caller's inline blocks`);
    }
    /* A HOSTED INSTALLATION PRINTS ELSEWHERE (#2250). The backend asks for the document instead
       of the PDF only when it has a hosted renderer to send it to; then no browser starts here.
       The document is what the browser below would hold at `page.pdf()`: the same wrapper and
       styles, with the print stylesheet `finishReportPdf` injects already in its head, and nothing
       in it that asks for a file. A self-hosted installation never sends `output`. */
    if (body.output === "document") {
      const sheet = canvasPaperSize(reportHtml);
      if (!sheet) {
        return NextResponse.json(
          { detail: "A hosted renderer prints a report taken off the canvas only" },
          { status: 400 },
        );
      }
      const finished = buildScreenRenderHtml(
        reportHtml,
        resolvedStyleBlocks.map(selfContainedCss),
        buildPaperCss(sheet),
      );
      /* AS JSON, NEVER AS A PAGE: the caller's own HTML answered as text/html would be a page on
         the app's origin. A string inside JSON is data to whoever asked for it. */
      return NextResponse.json({ html: finished }, { headers: { "Cache-Control": "no-store" } });
    }
    const htmlDocument = buildScreenRenderHtml(reportHtml, resolvedStyleBlocks);

    // Offline: this prints the caller's HTML, and nothing in it may reach the network. The browser
    // can resolve and dial nothing (OFFLINE_BROWSER_ARGS), because a `<link rel="prefetch">` is
    // fetched past the interception below.
    browser = await launchPdfBrowser({ offline: true });
    // Script off: this prints the caller's HTML, and nothing in it is meant to run (#1351).
    const page = await newPdfPage(browser, { javaScript: false });

    // SECURITY: abort every request from the client-supplied document too (CSS is inlined).
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith("data:") || url.startsWith("blob:") || url === "about:blank") {
        void route.continue();
      } else {
        void route.abort();
      }
    });

    await page.setContent(htmlDocument, { waitUntil: "networkidle" });

    // `false`: this route prints a serialised snapshot, so no script runs and nothing can
    // reflow. See the reflow note in report-pdf-finish.ts (#645).
    const pdfBytes = await finishReportPdf(page, labels, false);
    await page.close();

    return new NextResponse(pdfBytes, {
      status: 200,
      headers: {
        "Content-Type": "application/pdf",
        "Content-Disposition": `attachment; filename="${safeFileName(requestedFileName)}.pdf"`,
        "Cache-Control": "no-store",
      },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "PDF export failed";
    return new NextResponse(message, { status: 500 });
  } finally {
    if (browser) {
      await browser.close();
    }
    releaseRenderSlot();
  }
}
