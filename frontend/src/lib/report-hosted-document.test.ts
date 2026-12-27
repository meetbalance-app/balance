/**
 * What a hosted installation reads off the payload and does to the stylesheet (#2250).
 */
import { describe, expect, it } from "vitest";

import canvas from "./__fixtures__/report-canvas-export-payload.json";
import legacy from "./__fixtures__/report-export-payload.json";
import { canvasPaperSize, selfContainedCss } from "./report-hosted-document";
import { referencesOutside } from "@/test/document-references";

describe("the paper of a canvas export", () => {
  it("is the sheet the canvas drew, read off the captured payload", () => {
    expect(canvasPaperSize(canvas.reportHtml)).toEqual({ width: 794, height: 1123 });
  });

  it("is Letter when the payload says so, and A4 when it says nothing", () => {
    const root = (paper: string) =>
      `<div class="x" ${paper} data-paper-export="canvas" id="report-builder-print-target"><section></section></div>`;
    expect(canvasPaperSize(root('data-report-paper="letter"'))).toEqual({
      width: 816,
      height: 1056,
    });
    expect(canvasPaperSize(root(""))).toEqual({ width: 794, height: 1123 });
    /* A `>` inside a value is not the end of the tag. */
    expect(canvasPaperSize(root('title="a > b" data-report-paper="letter"'))).toEqual({
      width: 816,
      height: 1056,
    });
  });

  it("is not there for any other payload", () => {
    expect(canvasPaperSize(legacy.reportHtml), "the single-column shape needs a DOM").toBeNull();
    expect(canvasPaperSize('<div data-paper-export="canvas"></div>')).toBeNull();
    expect(
      canvasPaperSize('<p>x</p><div id="report-builder-print-target" data-paper-export="canvas">'),
      "only the payload's own root counts",
    ).toBeNull();
  });
});

describe("a self-contained stylesheet", () => {
  const css = `@import url("https://fonts.example/a.css");
@import "theme.css";
@font-face { font-family: X; src: url(/_next/static/media/x.woff2) format("woff2"); }
@font-face { font-family: Y; src: url("data:font/woff2;base64,AAAA") format("woff2"); }
.map { background-image: url('images/layers.png'); }
.clip { clip-path: url(#clip); mask: url( "https://cdn.example/m.svg" ); }`;

  it("asks for nothing outside itself", () => {
    expect(referencesOutside(css).length, "the fixture is a real test").toBeGreaterThan(3);
    expect(referencesOutside(selfContainedCss(css))).toEqual([]);
  });

  it("keeps what it carries: the embedded face and the fragment", () => {
    const out = selfContainedCss(css);
    expect(out).toContain('url("data:font/woff2;base64,AAAA")');
    expect(out).toContain("url(#clip)");
    expect(out).not.toContain("_next/static/media");
  });
});

describe("a hostile stylesheet", () => {
  it("is read in linear time", () => {
    const started = performance.now();
    selfContainedCss("url(".repeat(100_000));
    selfContainedCss('url("'.repeat(100_000));
    selfContainedCss("@import ".repeat(100_000));
    expect(performance.now() - started, "a quadratic pattern holds the event loop").toBeLessThan(
      2_000,
    );
  });
});
