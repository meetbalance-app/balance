/**
 * The hosted print template's contract (#2250, part 2): what it accepts, and that its finish is
 * the in-process finish.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import payload from "@/lib/__fixtures__/report-template-payload.json";
import { finishingOf, parseLabels, readReportMeta } from "@/lib/report-pdf-finish";

import { finishHere, readPrintInput } from "./print";

describe("what the template accepts", () => {
  it("takes a render payload and its labels", () => {
    const input = readPrintInput({ report: payload, labels: { page: "Pagina" } });
    expect(input.report.template_name).toBe(payload.template_name);
    expect(input.labels.page).toBe("Pagina");
  });

  it.each([
    ["no object", null, /report: not an object/],
    ["no report", { labels: {} }, /report: not an object/],
    ["no config", { report: { ...payload, config: "x" } }, /report\.config: not an object/],
    [
      "no widgets",
      { report: { ...payload, config: { ...payload.config, widgets: {} } } },
      /widgets: not a list/,
    ],
    ["no resolved widgets", { report: { ...payload, resolved_widgets: null } }, /resolved_widgets/],
    ["a name that is not text", { report: { ...payload, template_name: 7 } }, /template_name/],
    ["a date that is not text", { report: { ...payload, generated_at: 7 } }, /generated_at/],
    ["warnings that are not text", { report: { ...payload, warnings: [{}] } }, /warnings/],
  ])("refuses %s", (_name, input, message) => {
    expect(() => readPrintInput(input)).toThrow(message);
  });
});

describe("the template's finish", () => {
  const fonts = (document as unknown as { fonts?: unknown }).fonts;
  beforeEach(() => {
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: { load: async () => [], ready: Promise.resolve() },
    });
    document.head.innerHTML = "";
    document.body.innerHTML = `<main id="balance-screen-root" data-report-cover="on">
      <div id="report-builder-print-target" data-report-template="Half year">
        <h1 class="report-cover-title">Half year</h1>
        <article class="report-print-widget"><h4><span>Income</span></h4></article>
      </div></main>`;
  });
  afterEach(() => {
    Object.defineProperty(document, "fonts", { configurable: true, value: fonts });
  });

  it("adds what the in-process finish adds: the cover first, the print stylesheet last", async () => {
    const labels = parseLabels({});
    const expected = finishingOf(readReportMeta()!, labels, null);
    await finishHere(labels);
    const root = document.getElementById("balance-screen-root")!;
    expect(root.firstElementChild?.outerHTML).toBe(
      new DOMParser().parseFromString(expected.coverHtml, "text/html").body.firstElementChild
        ?.outerHTML,
    );
    expect(document.head.lastElementChild?.id).toBe("pdf-print-css");
    expect(document.head.lastElementChild?.textContent).toBe(expected.css);
  });

  it("keeps a report name inside the stylesheet's string, however it is written", () => {
    document.querySelector(".report-cover-title")!.textContent = "Half\n}} * { display: none }";
    const { css } = finishingOf(readReportMeta()!, parseLabels({}), null);
    expect(css).not.toContain("\n}} * { display: none }");
    expect(css).toContain("Half\\a }} * { display: none }");
  });

  it("refuses a document with no report in it", async () => {
    document.body.innerHTML = "<main></main>";
    await expect(finishHere(parseLabels({}))).rejects.toThrow(/metadata/);
  });
});
