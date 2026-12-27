/**
 * The on-demand PDF route prints HTML its caller sent, and its browser asks the network for nothing.
 *
 * WHY. The route kept the browser off the network with request interception alone (`page.route`
 * aborting everything but data:, blob: and about:blank). Chromium fetches `<link rel="prefetch">`
 * past that interception: measured on 13 November 2026, a prefetch in the report HTML sent one GET
 * to a listener the frontend could reach, where every other way of asking for a URL was aborted.
 * The browser for this route is now launched with no way to resolve or dial anything
 * (`OFFLINE_BROWSER_ARGS` in report-pdf-finish.ts), so what the HTML asks for has nowhere to go.
 *
 * IT DRIVES THE REAL ROUTE, with a listener on loopback standing in for anything the frontend can
 * reach, and counts the connections it gets: none, for every kind of link hint, by address and by
 * name. And the PDF still comes out.
 *
 * WHAT IT NEEDS: a browser, so it runs in the artefact tier (vitest.artefact.config.mts), not the
 * fast loop. It needs no build: the caller's inline style block is enough for the route to print.
 */
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

const HINTS = [
  "prefetch",
  "prerender",
  "preconnect",
  "dns-prefetch",
  "preload",
  "modulepreload",
  "next",
  "stylesheet",
  "icon",
];

describe("the on-demand PDF route's browser", () => {
  let server: Server;
  let port = 0;
  let connections = 0;
  const requests: string[] = [];

  beforeAll(async () => {
    server = createServer((request, response) => {
      requests.push(`${request.method} ${request.url}`);
      response.end("x");
    });
    server.on("connection", () => {
      connections += 1;
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    port = (server.address() as AddressInfo).port;
  });

  afterAll(async () => {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  });

  it(
    "fetches none of the link hints in the caller's HTML, and still prints",
    { timeout: 120_000 },
    async () => {
      const links = HINTS.flatMap((rel) => [
        `<link rel="${rel}" href="http://127.0.0.1:${port}/${rel}-by-address">`,
        `<link rel="${rel}" href="http://localhost:${port}/${rel}-by-name">`,
      ]).join("");
      const { POST } = await import("@/app/render/report-pdf/route");
      const answer = await POST(
        new Request("http://127.0.0.1/render/report-pdf", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            // The finishing step waits for a print target of at least 300 by 220 pixels.
            reportHtml: `<div id="report-builder-print-target" style="min-height: 400px">${links}<h1>Report</h1><p>One line.</p></div>`,
            inlineStyleBlocks: ["body { color: #000000; }"],
          }),
        }) as never,
      );
      expect(answer.status, answer.status === 200 ? "" : await answer.clone().text()).toBe(200);
      expect(answer.headers.get("content-type")).toBe("application/pdf");
      const bytes = Buffer.from(await answer.arrayBuffer());
      expect(bytes.subarray(0, 5).toString("latin1")).toBe("%PDF-");
      // A request the browser had started would have landed by now: the route closes the browser
      // before it answers, and the listener is on this host.
      await new Promise((resolve) => setTimeout(resolve, 500));
      expect(requests).toEqual([]);
      expect(connections).toBe(0);
    },
  );
});
