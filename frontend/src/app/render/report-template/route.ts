import { NextRequest, NextResponse } from "next/server";
import { releaseRenderSlot, renderCallerAllowed, tryAcquireRenderSlot } from "@/lib/render-caller";
import {
  finishReportPdf,
  launchPdfBrowser,
  newPdfPage,
  parseLabels,
  safeFileName,
} from "@/lib/report-pdf-finish";
import type { Browser } from "playwright";

interface TemplatePdfRequestBody {
  sessionId?: unknown;
  fileName?: unknown;
  labels?: unknown;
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
    const body = (await request.json()) as TemplatePdfRequestBody;
    const sessionId = typeof body.sessionId === "string" ? body.sessionId.trim() : "";
    const requestedFileName = typeof body.fileName === "string" ? body.fileName : "balance-report";
    const labels = parseLabels(body.labels);

    if (!sessionId) {
      return NextResponse.json({ detail: "sessionId is required" }, { status: 400 });
    }

    // Same-origin loopback render page; the page server-fetches the payload by sessionId. The demo
    // frontend serves two households (#1822): a render the American backend asked for names it,
    // and the page fetches from that household's backend.
    const origin = process.env.RENDER_SELF_ORIGIN ?? "http://127.0.0.1:3000";
    const allowedOrigin = new URL(origin).origin;
    const household = request.nextUrl.searchParams.get("household") === "us" ? "?household=us" : "";
    const renderUrl = `${origin}/render/report-template/${encodeURIComponent(sessionId)}${household}`;

    browser = await launchPdfBrowser();
    const page = await newPdfPage(browser);

    // SECURITY: the render page needs only its own document and Next's static assets
    // (chunks/CSS/self-hosted fonts under /_next/, incl. the lazily-imported locale dictionary).
    // Allow exactly those same-origin paths plus data/blob; abort everything else — the backend
    // (:8000), the /api proxy, the service worker, external fonts/images/telemetry. The report
    // data is injected server-side, so the browser never authenticates or fetches data itself.
    const isAllowed = (raw: string): boolean => {
      if (raw.startsWith("data:") || raw.startsWith("blob:") || raw === "about:blank") return true;
      let url: URL;
      try {
        url = new URL(raw);
      } catch {
        return false;
      }
      // Parsed-origin compare, NOT a string prefix: a prefix check would let
      // "http://127.0.0.1:3000.evil.com" or ":30000" slip through. new URL().origin
      // normalizes scheme+host+port, so only the true same origin matches.
      if (url.origin !== allowedOrigin) return false;
      return url.pathname.startsWith("/render/") || url.pathname.startsWith("/_next/");
    };
    await page.route("**/*", (route) => {
      if (isAllowed(route.request().url())) {
        void route.continue();
      } else {
        void route.abort();
      }
    });

    const response = await page.goto(renderUrl, { waitUntil: "networkidle" });
    if (!response || response.status() >= 400) {
      return new NextResponse(
        `Render page returned ${response?.status() ?? "no response"} (render session missing or expired?)`,
        { status: 502 },
      );
    }

    const pdfBytes = await finishReportPdf(page, labels);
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
    const message = error instanceof Error ? error.message : "Template PDF export failed";
    return new NextResponse(message, { status: 500 });
  } finally {
    if (browser) {
      await browser.close();
    }
    releaseRenderSlot();
  }
}
