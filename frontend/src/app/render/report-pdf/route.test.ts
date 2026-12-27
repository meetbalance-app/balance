/**
 * THE EXPORT MUST NOT PRINT AN UNSTYLED DOCUMENT AND SAY NOTHING.
 *
 * This route inlines the app's own stylesheet into the headless page. It looked for it under a
 * hardcoded `.next`, while `next.config.js` reads `distDir: process.env.NEXT_DIST_DIR || ".next"`
 * — so on the gate's build (`.next-preflight`) and on the review instance (`.next-shots`) the
 * directory does not exist. The `readdir` failure was caught and discarded, which means the one
 * signal that anything was wrong was the appearance of the PDF.
 *
 * Two assertions, and the second is what stops the first from being a blunt instrument: no
 * stylesheet AND no inline blocks is a document nobody can read, and it fails; no stylesheet but
 * usable inline blocks is a degraded export that still carries the report, and it proceeds.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NextRequest } from "next/server";

/* NO REAL BROWSER. The twin below deliberately gets PAST the stylesheet check, and without this it
   would then spend thirteen seconds failing to launch Chromium and return the SAME 500 — so the
   assertion would pass for the wrong reason and the test would be measuring the harness. */
vi.mock("@/lib/report-pdf-finish", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/report-pdf-finish")>()),
  launchPdfBrowser: async () => {
    throw new Error("no browser in a unit test");
  },
}));

const REPORT_HTML = '<div id="report-builder-print-target"><p>€ 1.234,56</p></div>';

function request(body: Record<string, unknown>): NextRequest {
  return { json: async () => body } as unknown as NextRequest;
}

async function postWith(distDir: string, body: Record<string, unknown>) {
  vi.stubEnv("NEXT_DIST_DIR", distDir);
  vi.resetModules();
  const { POST } = await import("./route");
  return POST(request({ reportHtml: REPORT_HTML, ...body }));
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("the on-demand PDF route", () => {
  it("refuses when the app's stylesheet is not where the build put it", async () => {
    const res = await postWith(".next-there-is-no-such-build", {});
    expect(res.status, "an unstyled PDF must not leave the building quietly").toBe(500);
    const payload = (await res.json()) as { detail?: string };
    // The message names the directory it looked in, because "unstyled" without a path sends the
    // next reader to the CSS rather than to the env var.
    expect(payload.detail ?? "").toMatch(/stylesheet/i);
    expect(payload.detail ?? "").toMatch(/next-there-is-no-such-build/);
  });

  it("proceeds when the caller supplied usable styles of its own", async () => {
    /* THE TWIN. Without it the assertion above is satisfied by a route that refuses everything,
       and this is the path that actually ships: the browser sends its own inline blocks. */
    const res = await postWith(".next-there-is-no-such-build", {
      inlineStyleBlocks: [":root { --c-bg-base: 243 240 233; }"],
    });
    /* The browser is stubbed out, so this still ends in a 500 — but a DIFFERENT one, and which
       one is the whole question. The stylesheet gate must not be what stopped it. */
    const body = await res.text();
    expect(body, "the stylesheet gate must not fire here").not.toMatch(/stylesheet/i);
    expect(body, "it got as far as the browser, which is what this asserts").toMatch(/no browser/);
  });
});
