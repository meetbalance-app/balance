/**
 * A HOSTED INSTALLATION ASKS FOR THE DOCUMENT, NOT THE PDF (#2250).
 *
 * The backend of a cloud tenant with a hosted renderer posts `output: "document"`; the route then
 * answers the finished HTML — the wrapper, the styles and the print stylesheet `finishReportPdf`
 * would inject — and starts no browser. Without that field (every self-hosted installation) the
 * route goes on to its own browser, as before.
 */
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";

import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import type { NextRequest } from "next/server";

import canvas from "@/lib/__fixtures__/report-canvas-export-payload.json";
import legacy from "@/lib/__fixtures__/report-export-payload.json";
import { referencesOutside } from "@/test/document-references";

const launches = vi.hoisted(() => ({ count: 0 }));
vi.mock("@/lib/report-pdf-finish", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/report-pdf-finish")>()),
  launchPdfBrowser: async () => {
    launches.count += 1;
    throw new Error("no browser in a unit test");
  },
}));

/* A BUILD'S CSS AS NEXT EMITS IT: a web font by path, a library's image, an import — everything the
   hosted renderer refuses and the in-process page could never load either. */
let build: string;
beforeAll(() => {
  build = mkdtempSync(join(tmpdir(), "hosted-document-"));
  mkdirSync(join(build, "static", "chunks"), { recursive: true });
  writeFileSync(
    join(build, "static", "chunks", "app.css"),
    `@import url("https://fonts.example/a.css");
@font-face{font-family:Instrument;src:url(/_next/static/media/i.woff2) format("woff2")}
.leaflet-control-layers-toggle{background-image:url(images/layers.png)}
body{color:#111}`,
  );
});
afterAll(() => rmSync(build, { recursive: true, force: true }));
afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
  launches.count = 0;
});

async function post(body: Record<string, unknown>) {
  vi.stubEnv("NEXT_DIST_DIR", relative(process.cwd(), build));
  vi.resetModules();
  const { POST } = await import("./route");
  return POST({ json: async () => body } as unknown as NextRequest);
}

describe("the on-demand route, asked for the document", () => {
  it("answers the finished document and starts no browser", async () => {
    const res = await post({ ...canvas, output: "document" });

    expect(res.status).toBe(200);
    /* The caller's HTML on the app's origin is data inside JSON, never a page it shows. */
    expect(res.headers.get("content-type")).toMatch(/^application\/json/);
    expect(launches.count, "a hosted installation has no browser to start").toBe(0);
    const { html } = (await res.json()) as { html: string };
    expect(html).toContain('<main id="balance-screen-root">');
    expect(html).toContain('data-paper-export="canvas"');
    /* The print stylesheet, last in the head as the finisher appends it, at the sheet's size. */
    const head = html.slice(0, html.indexOf("</head>"));
    expect(head.lastIndexOf('<style id="pdf-print-css">')).toBeGreaterThan(
      head.indexOf('<style id="pdf-screen-overrides">'),
    );
    expect(head).toMatch(/@page\s*{[^}]*size: 794px 1123px;/);
    /* The face travels inside the document. */
    expect(head).toContain('font-family: "Instrument Sans PDF"');
    expect(head).toContain("data:font/woff2;base64,");
  });

  it("asks for nothing outside itself", async () => {
    const { html } = (await (await post({ ...canvas, output: "document" })).json()) as {
      html: string;
    };
    expect(referencesOutside(html)).toEqual([]);
  });

  it("refuses the single-column payload, which needs a DOM to finish", async () => {
    const res = await post({ ...legacy, output: "document" });
    expect(res.status).toBe(400);
    expect(launches.count).toBe(0);
  });
});

describe("the on-demand route, asked for the PDF as always", () => {
  it("goes to its own browser", async () => {
    const res = await post({ ...canvas });
    expect(await res.text()).toMatch(/no browser/);
    expect(launches.count, "the self-hosted path prints in-process, unchanged").toBe(1);
  });
});
