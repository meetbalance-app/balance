/**
 * THE HOSTED PRINT TEMPLATE'S CONTRACT (#2250, part 2; the owner's decision R2 of 12 October 2026).
 *
 * A hosted installation does not print its scheduled reports: it sends the report's DATA to the
 * shared renderer, and the renderer draws it with this template — built from the same app version,
 * held by the renderer, and the only script that runs there. The tenant supplies no script and no
 * markup: what it sends is the render payload the in-process path stashes for
 * `/render/report-template/[sessionId]`, checked here before anything is drawn.
 *
 * The renderer loads the template's `index.html`, calls `window.balancePrint({ report, labels })`
 * and prints when the promise settles; a rejection is a refused job. What this does is what the
 * in-process path does between `page.goto` and `page.pdf`: mount `ReportTemplatePrint`, wait for
 * the charts to take their size (`previewIsReady`), then the same finish (`finishingOf`,
 * `injectFinish`, `awaitReportFaces` in `lib/report-pdf-finish.ts`).
 */
import type { RenderTemplatePayload } from "@/app/render/report-template/[sessionId]/report-template-print";
import {
  awaitReportFaces,
  finishingOf,
  injectFinish,
  isCanvasPaperDocument,
  parseLabels,
  previewIsReady,
  readReportMeta,
  readSheetSize,
  sheetOrRefuse,
  type PdfLabels,
} from "@/lib/report-pdf-finish";

/** What the renderer hands the template. */
export interface PrintInput {
  report: RenderTemplatePayload;
  labels: PdfLabels;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/**
 * The input, or a refusal naming the field. Shape only: every value reaches the page through React,
 * which writes text as text, and the payload's own reader (`ReportTemplatePrint`) treats an absent
 * optional field as an older backend's session.
 */
export function readPrintInput(input: unknown): PrintInput {
  if (!isRecord(input) || !isRecord(input.report)) throw new Error("report: not an object");
  const report = input.report;
  if (!isRecord(report.config)) throw new Error("report.config: not an object");
  if (!Array.isArray(report.config.widgets)) throw new Error("report.config.widgets: not a list");
  if (!Array.isArray(report.resolved_widgets))
    throw new Error("report.resolved_widgets: not a list");
  for (const key of ["template_name", "template_description", "from_date", "to_date", "locale"]) {
    if (typeof report[key] !== "string") throw new Error(`report.${key}: not text`);
  }
  if (report.generated_at !== null && typeof report.generated_at !== "string") {
    throw new Error("report.generated_at: not text");
  }
  for (const key of [
    "excluded_names",
    "warnings",
    "fx_estimate_currencies",
    "fx_stale_currencies",
  ]) {
    const list = report[key];
    if (
      list !== undefined &&
      !(Array.isArray(list) && list.every((item) => typeof item === "string"))
    ) {
      throw new Error(`report.${key}: not a list of text`);
    }
  }
  return { report: report as unknown as RenderTemplatePayload, labels: parseLabels(input.labels) };
}

/**
 * Wait the way `waitForPreviewReady` does: the faces of the moment, then the charts filling their
 * boxes (recharts sizes itself one frame after it mounts), then a breath.
 */
export async function untilReady(timeoutMs = 12_000): Promise<void> {
  const started = Date.now();
  const tick = () => new Promise((resolve) => setTimeout(resolve, 50));
  /* The report first — React renders after this call returns, and the locale switch holds the
     target back until its dictionary is in — then the faces it asked for, then its charts. */
  while (!document.getElementById("report-builder-print-target")) {
    if (Date.now() - started > timeoutMs) throw new Error("the report did not lay itself out");
    await tick();
  }
  await document.fonts.ready;
  while (!previewIsReady(true)) {
    if (Date.now() - started > timeoutMs) throw new Error("the report did not lay itself out");
    await tick();
  }
  await new Promise((resolve) => setTimeout(resolve, 200));
}

/** The finish `finishReportPdf` gives the in-process page, in this document. */
export async function finishHere(labels: PdfLabels): Promise<void> {
  const meta = readReportMeta();
  if (!meta) throw new Error("Report metadata could not be read for export");
  const sheet = isCanvasPaperDocument() ? sheetOrRefuse(readSheetSize()) : null;
  injectFinish(finishingOf(meta, labels, sheet));
  await awaitReportFaces();
}
