/**
 * THE HOSTED PRINT TEMPLATE, PRINTED THE WAY THE SHARED RENDERER PRINTS IT (#2250, part 2).
 *
 * The renderer loads the built template from its own files, script on and no network, hands it a
 * scheduled report's data and prints. This does the same with the built `print-template/` and a
 * render payload the backend produced, and opens the file: text, pages, the faces the report is
 * set in — and nothing asked of anywhere but the template itself, also when the data carries
 * markup, which the template must write as text.
 *
 * WHAT IT NEEDS: a browser and `npm run build:print-template`, so it runs in the artefact step after
 * the build (ci.yml), and FAILS rather than skips without the template.
 */
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { inspectPdf, judgePdf } from "../../scripts/check-pdf-artefact.mjs";
import payload from "@/lib/__fixtures__/report-template-payload.json";
import { launchPdfBrowser } from "@/lib/report-pdf-finish";

const TEMPLATE = path.resolve(process.cwd(), "print-template");
const ORIGIN = "https://render.invalid";

function builtTemplate(): { id: string } {
  const manifest = path.join(TEMPLATE, "template.json");
  if (!existsSync(manifest)) {
    throw new Error(
      "no print template under frontend/print-template: run `npm run build:print-template`",
    );
  }
  return JSON.parse(readFileSync(manifest, "utf8")) as { id: string };
}

function filesUnder(dir: string, prefix = ""): string[] {
  return readdirSync(path.join(dir, prefix), { withFileTypes: true })
    .flatMap((entry) => {
      const relative = path.posix.join(prefix, entry.name);
      return entry.isDirectory() ? filesUnder(dir, relative) : [relative];
    })
    .sort();
}

async function printThroughTheTemplate(report: unknown) {
  const browser = await launchPdfBrowser();
  try {
    const context = await browser.newContext({
      viewport: { width: 920, height: 1400 },
      deviceScaleFactor: 2,
      javaScriptEnabled: true,
    });
    const outside: string[] = [];
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (url.protocol === "data:") return route.continue();
      if (url.origin !== ORIGIN) {
        outside.push(url.href);
        return route.abort();
      }
      const file = path.join(TEMPLATE, url.pathname === "/" ? "index.html" : url.pathname);
      if (!file.startsWith(`${TEMPLATE}${path.sep}`) || !existsSync(file)) {
        return route.fulfill({ status: 404, body: "" });
      }
      const type = file.endsWith(".js")
        ? "text/javascript"
        : file.endsWith(".css")
          ? "text/css"
          : "text/html";
      return route.fulfill({ status: 200, contentType: type, body: readFileSync(file) });
    });
    const page = await context.newPage();
    await page.goto(`${ORIGIN}/index.html`, { waitUntil: "load" });
    await page.evaluate((input) => window.balancePrint!(input), { report, labels: {} });
    const pdf = await page.pdf({
      format: "A4",
      printBackground: true,
      preferCSSPageSize: true,
      displayHeaderFooter: false,
    });
    return { pdf: new Uint8Array(pdf), outside };
  } finally {
    await browser.close();
  }
}

describe("the hosted print template", () => {
  it("is named by the hash of what it is made of", () => {
    const { id } = builtTemplate();
    const hash = createHash("sha256");
    for (const file of filesUnder(TEMPLATE).filter((name) => name !== "template.json")) {
      hash.update(`${file}\0`);
      hash.update(readFileSync(path.join(TEMPLATE, file)));
      hash.update("\0");
    }
    expect(id).toBe(hash.digest("hex"));
  });

  it(
    "prints a scheduled report with its text, its pages and its faces",
    { timeout: 180_000 },
    async () => {
      builtTemplate();
      const { pdf, outside } = await printThroughTheTemplate(payload);
      expect(outside, "the template asks for nothing outside itself").toEqual([]);
      const report = inspectPdf(pdf);
      expect(judgePdf(report, { expectFace: "InstrumentSans", minPages: 2, minText: 20 })).toEqual(
        [],
      );
      expect(report.fonts.some((face: string) => /Newsreader/i.test(face))).toBe(true);
    },
  );

  it("writes the data's markup as text and runs none of it", { timeout: 180_000 }, async () => {
    builtTemplate();
    const hostile =
      '<img src="https://evil.example/a.png" onerror="fetch(\'https://evil.example/b\')"><script>fetch("https://evil.example/c")</script>';
    const { pdf, outside } = await printThroughTheTemplate({
      ...payload,
      template_name: `Half year ${hostile}`,
      template_description: hostile,
    });
    expect(outside, "nothing in the data reaches the network").toEqual([]);
    expect(inspectPdf(pdf).showText).toBeGreaterThan(20);
  });
});
