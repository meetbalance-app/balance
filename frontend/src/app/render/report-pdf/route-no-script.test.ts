/**
 * The render page runs no WebSocket, and the on-demand route runs no script (#1351).
 *
 * The Chromium behind both render routes runs without a sandbox, in the process that holds the
 * app's environment. `newPdfPage` closes every WebSocket before it connects, and the on-demand
 * route — which prints HTML the caller sent — asks for a page with script off. Measured with a real
 * Chromium when this landed: with the WebSocket route no connection reached a listener, and with
 * script off Playwright's own `evaluate` and `page.pdf` still worked.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NextRequest } from "next/server";
import type { Browser } from "playwright";

type WsHandler = (ws: { close: () => void }) => void;

function fakeBrowser() {
  const seen: { options?: Record<string, unknown>; ws: WsHandler[] } = { ws: [] };
  const page = {
    routeWebSocket: vi.fn(async (_pattern: RegExp, handler: WsHandler) => {
      seen.ws.push(handler);
    }),
    route: vi.fn(async () => {}),
    setContent: vi.fn(async () => {
      throw new Error("stop after the page was made");
    }),
  };
  const browser = {
    newPage: vi.fn(async (options: Record<string, unknown>) => {
      seen.options = options;
      return page;
    }),
    close: vi.fn(async () => {}),
  };
  return { browser: browser as unknown as Browser, seen };
}

afterEach(() => {
  vi.doUnmock("@/lib/report-pdf-finish");
  vi.resetModules();
});

describe("the render page (#1351)", () => {
  it("closes every WebSocket, and keeps script on unless asked", async () => {
    const { newPdfPage } = await import("@/lib/report-pdf-finish");
    const { browser, seen } = fakeBrowser();
    await newPdfPage(browser);
    expect(seen.options?.javaScriptEnabled).toBe(true);
    const ws = { close: vi.fn() };
    seen.ws[0]!(ws);
    expect(ws.close).toHaveBeenCalledOnce();
  });

  it("the on-demand route asks for a page with script off", async () => {
    const { browser, seen } = fakeBrowser();
    vi.doMock("@/lib/report-pdf-finish", async (importOriginal) => ({
      ...(await importOriginal<typeof import("@/lib/report-pdf-finish")>()),
      launchPdfBrowser: async () => browser,
    }));
    const { POST } = await import("./route");
    const request = {
      json: async () => ({
        reportHtml: '<div id="report-builder-print-target"><p>x</p></div>',
        inlineStyleBlocks: [":root { --c-bg-base: 243 240 233; }"],
      }),
    } as unknown as NextRequest;
    await POST(request);
    expect(seen.options?.javaScriptEnabled).toBe(false);
    expect(seen.ws).toHaveLength(1);
  });
});
