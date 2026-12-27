// Shared PDF-finishing pipeline for the report renderers. Both the on-demand export
// (/render/report-pdf, setContent of the user's captured DOM) and the headless template
// export (/render/report-template, page.goto a server-rendered page) load the report into a
// Chromium page differently, but from there the finish is IDENTICAL — wait for the recharts
// preview to lay out, scrape the cover metadata, inject the professional cover/TOC + print
// CSS, and print a real vector PDF. Keeping it in one module guarantees a pixel-identical PDF.
//
// Server-only: launchPdfBrowser dynamic-imports playwright at runtime; the Browser/Page types
// are erased, so importing this module never pulls playwright into a client bundle.
import type { Browser, Page } from "playwright";
import { C } from "@/lib/colors";
import {
  REPORT_AMOUNT_FONT_STACK,
  REPORT_FIGURE_CSS,
  REPORT_FONT_FACE,
  REPORT_WORDMARK_FONT_STACK,
  REPORT_FONT_STACK,
} from "./report-font";

export interface PdfLabels {
  contents: string;
  page: string;
  generated: string;
  /** Footer caveat when a held currency has no loaded rate (#166). */
  fxEstimate: string;
}

export interface ReportMeta {
  template: string;
  generatedAt: string;
  title: string;
  subtitle: string;
  period: string;
  domain: string;
  /** Held currencies no exchange rate converts (#166). Non-empty means every figure in this
   *  document that holds one is withheld, never estimated 1:1 — stated once in the running
   *  footer rather than annotated per figure. */
  fxEstimate: string;
  widgets: { title: string }[];
  /** Her section 13 dialog, stamped on the payload by the studio: `"on"` / `"off"` for the cover
   *  and `"a4"` / `"letter"` for the sheet. Empty on a payload written before the dialog existed,
   *  where the honest reading is the old behaviour — a cover, on A4. */
  cover: string;
  paper: string;
  // Cover/TOC chrome labels scraped from the report DOM (localized by the React tree's active
  // i18n locale). Empty when the document predates this contract — then the passed labels win.
  labels: Partial<PdfLabels>;
  /** Her section 23 on the mailed route: the filter line for page 1 and the word for every
   *  footer, plus the accounts line for the cover — read off hidden lines the render page adds
   *  inside the document. Optional: the on-demand payload carries them on the sheet itself. */
  filterLine?: string;
  filtered?: string;
  accounts?: string;
  accountsLabel?: string;
  /** The held currencies whose rate is out of date (#2008), and the words the footer names them
   *  with, off a hidden line the render page adds. */
  fxStale?: string;
  fxStaleLabel?: string;
}

// The report is rendered at this fixed pixel width, which equals the A4 content area
// (210mm − 2×14mm margins ≈ 688px @96dpi) so charts fit at scale 1.
export const RENDER_WIDTH = 688;

export function parseLabels(value: unknown): PdfLabels {
  const obj = value && typeof value === "object" ? (value as Record<string, unknown>) : {};
  const pick = (key: string, fallback: string): string =>
    typeof obj[key] === "string" && (obj[key] as string).trim().length > 0
      ? (obj[key] as string)
      : fallback;
  return {
    contents: pick("contents", "Contents"),
    page: pick("page", "Page"),
    generated: pick("generated", "Generated"),
    fxEstimate: pick("fxEstimate", "No exchange rate available"),
  };
}

export function safeFileName(value: string): string {
  const normalized = value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
  return normalized || "balance-report";
}

function esc(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/**
 * Escape a string for use inside a CSS `content: "..."` declaration. A control character too: a raw
 * newline ends a CSS string, and a report name carrying one could close the rule it stands in and
 * write rules of its own (#2250 — on the hosted renderer the name is a tenant's data). Written as a
 * hex escape with its terminating space, which `content` prints as the character it names.
 */
function cssStr(value: string): string {
  const quoted = value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  return Array.from(quoted, (c) => {
    const code = c.charCodeAt(0);
    return code < 0x20 || code === 0x7f ? `\\${code.toString(16)} ` : c;
  }).join("");
}

/* THE "GENERATED" STAMP CAME OFF THE COVER with the rest of the colofon. Her rule puts the data's
   as-of date in the head of page 1 and nowhere else — "de peildatum van de gegevens staat in de kop
   van pagina 1" — so the fallback formatter that existed to fill a cover row went with the row. */

/**
 * The readiness predicate the renderer polls — EXPORTED and self-contained, because it runs in
 * the browser: Playwright serialises the function's source and evaluates it in the page, so it
 * may reference nothing but `document`. Exporting it is what lets a jsdom test hold it against the
 * DOM a chart library actually produces, which is how the recharts 3 shape below was found.
 * @internal Test seam (#1560): the renderer runs it in the page; the tests run it in jsdom.
 */
export function previewIsReady(expectReflow: boolean): boolean {
  const root = document.getElementById("report-builder-print-target");
  if (!root) return false;

  // LAYOUT geometry, deliberately not getBoundingClientRect(). A rect is the
  // VISUALLY transformed box, so an ancestor `transform: scale()` shrinks it and
  // these bounds start failing: 688px at scale 0.43 measures 296 and trips the
  // width check, with height tripping far earlier on a short document. The result
  // would be a 12-second timeout and no useful error.
  //
  // Nothing scales an ancestor in the headless page today — the on-demand path
  // sends only the target's subtree, and the template route renders no transform —
  // but the interactive preview is gaining zoom, the two share this module, and the
  // injected `transform: none !important` below covers the target and its
  // DESCENDANTS. It cannot reach an ancestor. offsetWidth/offsetHeight are the
  // layout box and are immune, which removes the class rather than the instance.
  // Measured in a real browser across scales 1 to 0.25: the rect version failed
  // from 0.8 down; this one passes at every scale.
  if (root.offsetWidth < 300 || root.offsetHeight < 220) return false;

  const wrappers = Array.from(root.querySelectorAll<HTMLElement>(".recharts-wrapper"));
  if (wrappers.length === 0) return true;

  // recharts seeds its size from getBoundingClientRect() and only corrects it when
  // the ResizeObserver delivers contentRect — the layout box — one frame later. In
  // that first frame the SVG serialises at the SCALED width (measured: 550 at scale
  // 0.8, 275 at 0.4), which `clientWidth > 0` happily accepts. Requiring the chart
  // to fill its own container is the invariant that is false in exactly that frame.
  //
  // ONLY WHERE SOMETHING CAN STILL REFLOW. This check waits for recharts to correct a
  // size, and recharts can only do that where it is RUNNING. The template route does a
  // real `page.goto`, so React mounts and the ResizeObserver fires — there the wait is
  // exactly right. The on-demand route posts a SERIALISED SNAPSHOT of a DOM the browser
  // already rendered: `.recharts-wrapper` arrives carrying the pixel width it had on the
  // reader's screen (measured: 196px inside a 236px `100%` container, and 588 inside
  // 628), no script runs, and no ResizeObserver will ever deliver anything. So the wait
  // ran its full 12 seconds and the export 500'd for every report holding a chart —
  // thirteen of the fourteen built-in templates. The one that exported was the one with
  // no chart in it (#645).
  //
  // The charts on that path are therefore drawn at the width they were captured at,
  // which is a smaller and separate defect: it makes a chart narrower than its slot, it
  // does not make it wrong.
  if (!expectReflow) return true;

  return wrappers.every((w) => {
    if (w.clientWidth <= 0 || w.clientHeight <= 0) return false;
    /* THE CONTAINER, NOT THE PARENT. recharts 3 (the bump of 6 September, #881) puts a
           0x0 `overflow: visible` div between its ResponsiveContainer and the wrapper, so the
           container can measure itself without its content pushing back. Against that parent
           the wrapper can never be within a pixel, and this predicate — written for recharts 2,
           where the wrapper's parent WAS the container — waited its full twelve seconds on every
           mailed report with a chart in it. Measured on the review stack, 13 September: wrapper
           318, parent 0, container 318; a schedule's test send answered "PDF renderer returned
           500: page.waitForFunction: Timeout 12000ms exceeded" while the same report without its
           chart went out. The nearest ancestor with a width is the box the chart has to fill. */
    let box: HTMLElement | null = w.parentElement;
    while (box && box.clientWidth <= 0) box = box.parentElement;
    if (!box) return true;
    return Math.abs(w.clientWidth - box.clientWidth) <= 1;
  });
}

async function waitForPreviewReady(page: Page, expectReflow: boolean): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.evaluate(async () => {
    if ("fonts" in document) {
      await (document as Document & { fonts?: { ready?: Promise<unknown> } }).fonts?.ready;
    }
  });
  await page.emulateMedia({ media: "screen" });
  await page.waitForFunction(previewIsReady, expectReflow, { timeout: 12000 });
  await page.waitForTimeout(200);
}

/**
 * The sheet's own layout box, which is what the page has to be.
 *
 * LAYOUT GEOMETRY, not `getBoundingClientRect` — the same reason `waitForPreviewReady` gives one
 * screen up: the stack is drawn at the reader's zoom, and a rect reports the scaled box. The
 * export strips the transform, but reading a number that a transform CAN change would put a
 * silent dependency on the order of two lines.
 */
async function measureSheet(page: Page): Promise<{ width: number; height: number }> {
  return sheetOrRefuse(await page.evaluate(readSheetSize));
}

/**
 * The first sheet's layout box — self-contained, so Playwright can run it in the page and the hosted
 * print template (#2250) can call it in its own document.
 * @internal Shared by the two finishers.
 */
export function readSheetSize(): { width: number; height: number } | null {
  const sheet = document.querySelector<HTMLElement>(
    "[data-paper-page], [data-paper-cover], [data-paper-appendix]",
  );
  return sheet ? { width: sheet.offsetWidth, height: sheet.offsetHeight } : null;
}

/** @internal Shared by the two finishers. */
export function sheetOrRefuse(box: { width: number; height: number } | null): {
  width: number;
  height: number;
} {
  if (!box || box.width < 300 || box.height < 300) {
    throw new Error("The exported paper has no sheet to take a page size from");
  }
  return box;
}

/**
 * WHAT THE DOCUMENT SAYS ABOUT ITSELF, read off the DOM — EXPORTED and self-contained for the
 * same reason as `previewIsReady`: Playwright serialises it into the page, so it may reference
 * nothing but its argument and `document`, and a jsdom test can hold it against markup.
 *
 * PAPER AND COVER COME OFF THE NEAREST CARRIER: the print target itself when the studio's export
 * stamped its clone, or the render wrapper above it on the mailed route — which never stamped
 * anything until 14 September 2026, so a scheduled send of a Letter report printed A4.
 * @internal Test seam (#1560): the renderer runs it in the page; the tests run it in jsdom.
 */
export function readReportMeta(): ReportMeta | null {
  const root = document.getElementById("report-builder-print-target");
  if (!root) return null;
  const carried = (name: string): string =>
    (root.closest(`[${name}]`) ?? root).getAttribute(name) ?? "";
  const text = (sel: string): string => (root.querySelector(sel)?.textContent ?? "").trim();
  const widgets = Array.from(root.querySelectorAll<HTMLElement>(".report-print-widget")).map(
    (el) => {
      /* THE TITLE IS THE FIRST SPAN of the head; the block's own period and the scope chip
         stand after it. `span:last-child` read the chip once the chip existed — measured on
         the mailed route, 13 September: a contents page of four blocks that all read
         "Kasstroom". */
      const titleEl = el.querySelector("h4 > span:first-child") ?? el.querySelector("p");
      return { title: (titleEl?.textContent ?? "").trim() };
    },
  );
  const attr = (name: string): string => (root.getAttribute(name) ?? "").trim();
  const labels: Record<string, string> = {};
  for (const [key, name] of [
    ["contents", "data-pdf-label-contents"],
    ["page", "data-pdf-label-page"],
    ["generated", "data-pdf-label-generated"],
    ["fxEstimate", "data-pdf-label-fx-estimate"],
  ]) {
    if (!key || !name) continue;
    const value = attr(name);
    if (value) labels[key] = value;
  }
  return {
    template: root.getAttribute("data-report-template") ?? "",
    generatedAt: root.getAttribute("data-report-generated-at") ?? "",
    /* THE COVER'S OWN WORDS, and only the ones that build something. `eyebrow` and `periodLabel`
       used to be read here too -- off `.report-cover-kicker` and `.report-cover-period-label` --
       and neither field was referenced anywhere in this file or in the render route. The designer
       took those two labels off the sheet on 10 September 2026 (her question 3: the builder was
       drawing a sheet the reader never receives), so the selectors are gone and the two dead
       reads went with them. */
    title: text(".report-cover-title"),
    subtitle: text(".report-cover-subtitle"),
    period: text(".report-cover-period"),
    domain: text(".report-cover-domain"),
    fxEstimate: root.getAttribute("data-report-fx-estimate") ?? "",
    cover: carried("data-report-cover"),
    paper: carried("data-report-paper"),
    widgets,
    labels,
    filterLine: text(".report-cover-filter"),
    filtered: text(".report-cover-filtered"),
    accounts: text(".report-cover-accounts"),
    accountsLabel: root.querySelector(".report-cover-accounts")?.getAttribute("data-label") ?? "",
    fxStale: text(".report-cover-fx-stale"),
    fxStaleLabel: root.querySelector(".report-cover-fx-stale")?.getAttribute("data-label") ?? "",
  };
}

async function extractReportMeta(page: Page): Promise<ReportMeta> {
  const meta = await page.evaluate(readReportMeta);
  if (!meta) throw new Error("Report metadata could not be read for export");
  return meta;
}

/** The Balance letterhead — the "Tegenwicht" mark + lowercase wordmark (the report is
 *  rendered on a light page, so the ink variant). */
function brandMark(): string {
  return `<span class="bm">
    <svg class="bm-mark" viewBox="0 0 60 96" fill="none" stroke="${C.brandInk}" stroke-width="5" aria-hidden="true">
      <circle cx="30" cy="63" r="22"></circle>
      <circle cx="30" cy="23" r="11.5" stroke="${C.logoDot}"></circle>
    </svg>
    <span class="bm-word">balance<span class="bm-dot">.</span></span>
  </span>`;
}

/**
 * HER COVER (`besluiten/ANTWOORD-voorblad.md`), and it is mostly a list of what came off.
 *
 *   "Wat er niet op staat: bron, omvang en valuta horen niet op het voorblad. Die stonden er eerst
 *    als colofon van vier velden. Ze zijn eraf, want de blokken zelf zeggen het al — een omslag die
 *    de inhoud napraat, voegt niets toe. (…) Geen grafiek, geen afbeelding, geen kleurvlak. (…)
 *    Geen paginanummer en geen voettekst."
 *
 * So four things this used to draw are gone: the 4mm accent bar across the top (a kleurvlak), the
 * `<dl>` of period / generated / scenario (the colofon she removed by name), the domain link, and
 * the eyebrow — her cover carries the report's own words and nothing about the report.
 *
 * WHAT IS LEFT, in her measurements: the wordmark small in the top-left at 16px in the serif; the
 * title block in the LOWER THIRD and not centred, at 47px with `text-wrap: pretty`; the description
 * under it at 14px over at most 390px, "zodat de regellengte leesbaar blijft"; a 46px dash; and one
 * line, the period. The margin is the content pages' own 20mm, not this file's old 32/26/24.
 * @internal Test seam (#1560): the tests read the cover without a browser.
 */
export function buildCoverHtml(meta: ReportMeta): string {
  return `<section class="rpt-cover">
    <div class="cover-top">${brandMark()}</div>
    <div class="cover-mid">
      <h1 class="cover-title">${esc(meta.title || meta.template || "Report")}</h1>
      ${meta.subtitle ? `<p class="cover-subtitle">${esc(meta.subtitle)}</p>` : ""}
      <div class="cover-rule"></div>
      ${meta.period ? `<p class="cover-period">${esc(meta.period)}</p>` : ""}
      ${meta.filterLine ? `<p class="cover-filter">${esc(meta.filterLine)}</p>` : ""}
      ${
        meta.accounts
          ? `<p class="cover-accounts-label">${esc(meta.accountsLabel ?? "")}</p><p class="cover-accounts">${esc(meta.accounts)}</p>`
          : ""
      }
    </div>
  </section>`;
}

/**
 * What her ruling puts in the serif: headings, amounts and chart labels (27 August).
 *
 * ONE LIST, BECAUSE TWO OF THEM DISAGREED AND THE DISAGREEMENT READ AS A DEFECT IN THE APP. The
 * rule below covered `.num` and `.font-amount`; the self-report further down measured
 * `.num, .font-amount, .tabular`. `.tabular` is a digit-width class and is not in the rule, so
 * whenever a bare `.tabular` element came first in the document the report announced
 * `amount="Instrument Sans PDF"` — and #660 recorded that as "the amounts do not even resolve to
 * the serif". The amounts were fine. The instrument was looking at a wider set than the rule.
 *
 * Chart tick labels are in here because recharts renders them as SVG text, which inherits from the
 * chart container rather than from a class we control.
 */
const SERIF_TARGETS = [
  "h1",
  "h2",
  "h3",
  "h4",
  /* AND THE APP'S OWN SERIF CLASS, which is how the canvas asks for it. Measured on the first
     export taken off the canvas: the report title and every block title came out in the sans while
     the two halves were otherwise identical page for page. The list selected by TAG, and the sheet
     puts its title in an `<input>` (it is renameable in place, her §29) and its block headings in a
     span carrying `font-serif`. Neither is an h1. A tag list can only ever cover one renderer's
     habits; the class is what both of them mean. */
  ".font-serif",
  ".num",
  ".font-amount",
  ".recharts-cartesian-axis-tick text",
  ".recharts-label",
  ".recharts-text",
];

/**
 * THE PAYLOAD IS ALREADY PAPER — the sheets the reader was looking at, cloned off the canvas.
 *
 * What is deliberately NOT here, against `buildPrintCss` below it: a cover, a contents page, a
 * running head, a page footer, a heading scale, a table rule, a card reset. The sheet draws all of
 * them itself, in the words and at the sizes on screen, which is the whole of her §13 — "wat je op
 * het canvas ziet, is wat er in het bestand komt".
 *
 * ONE DELIBERATE DIFFERENCE FROM THE SCREEN, and it is hers: the page is WHITE. Her paper answer
 * of 27 August, §3: "Achtergrond blijft ongezet (de pagina is wit, zoals een geprint document
 * betaamt)." On screen a sheet needs a ground to be a sheet lying on a table; in a file the sheet
 * is the page. The ink, the lines and the palette are the same values either way — `.report-paper`
 * pins those — so this changes the ground and nothing that stands on it.
 * @internal Test seam (#1560): the tests read the sheet's CSS without a browser.
 */
export function buildPaperCss(sheet: { width: number; height: number }): string {
  return `
${REPORT_FONT_FACE}

/* The three faces we brought with us — the third is scoped to the wordmark, below, named on the report and on everything inside it. */
#report-builder-print-target,
#report-builder-print-target * {
  font-family: ${REPORT_FONT_STACK};
}
/* And what her ruling of 27 August puts in the serif — headings, amounts, chart labels — plus
   every descendant of them, because a heading whose text sits in a span is painted by the span. */
${SERIF_TARGETS.flatMap((selector) => [
  `#report-builder-print-target ${selector}`,
  `#report-builder-print-target ${selector} *`,
]).join(",\n")} {
  font-family: ${REPORT_AMOUNT_FONT_STACK};
}
/* THE WORDMARK IS THE THIRD FACE, and it is declared after the two blanket rules above because it
   has to beat both: the sans rule paints every descendant, and .font-serif sits in SERIF_TARGETS.
   Her cover ruling of 4 September names the face — "16px Lora 600 (merkoverdracht v3.2)" — and on
   screen .font-logo already resolves to it. Without this rule the exported cover fell back to
   Georgia: the app's Lora URL cannot resolve on a page that blocks every network request.
   (No backticks in this comment: it lives inside a template literal, and one would end it.) */
#report-builder-print-target .font-logo,
#report-builder-print-target .font-logo * {
  font-family: ${REPORT_WORDMARK_FONT_STACK};
}
${REPORT_FIGURE_CSS}

@page {
  /* THE PAGE IS THE SHEET, TO THE PIXEL, AND IT IS MEASURED RATHER THAN NAMED.
     Her §1 gives the sizes — "A4 (794 x 1123 bij 96dpi) is de standaard, Letter (816 x 1056) is de
     instelbare uitzondering" — and the CSS keyword A4 is NOT the same number: Chromium lays it out as
     1122.52px, so a 1123px sheet is half a pixel too tall and every sheet pushed a blank page
     after it. Measured on the first export off the canvas: four sheets, five pages, the fifth
     empty. Taking the size from the sheet in hand cannot drift from the sheet in hand.

     The 20mm margin she also names is drawn BY THE SHEET, so the page itself has none — a second
     margin here would inset the sheet inside the page and lose 20mm off every edge. */
  size: ${sheet.width}px ${sheet.height}px;
  margin: 0;
}

:root { --paper-sheet-height: ${sheet.height}px; }

* { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
* { animation: none !important; transition: none !important; }

/* The app shell pins the body to the viewport so the SPA never page-scrolls. A fixed body is out
   of flow, leaving <html> 0-height, so print sees one viewport and page.pdf yields one page. */
html, body, #balance-screen-root {
  position: static !important;
  overflow: visible !important;
  height: auto !important;
  margin: 0 !important;
  padding: 0 !important;
  background: none !important;
}
/* The stack is a screen layout: a column with a gap, inset under the paper lane, at the reader's
   zoom. In a file it is a run of pages. (The id is doubled to outrank the render route's own
   688px clamp, which is written for the other payload shape.) */
#balance-screen-root #report-builder-print-target,
#report-builder-print-target {
  display: block !important;
  width: auto !important;
  max-width: none !important;
  margin: 0 !important;
  padding: 0 !important;
  gap: 0 !important;
  background: none !important;
  transform: none !important;
  box-shadow: none !important;
  border-radius: 0 !important;
}
#report-builder-print-target > * { margin: 0 !important; gap: 0 !important; }

/* ONE SHEET, ONE PAGE — and the sheet stops being an object lying on a table. Her edge and her
   lift (globals.css, .report-paper) are what make a sheet read as paper ON A SCREEN; printed, the
   page IS the paper and a border round it is a line 2cm outside the margin.

   BEFORE, NOT AFTER, AND THAT IS A REPAIR OF A REPAIR. Written as a break AFTER every
   sheet, the last one pushes a blank page out of the machine, so it needed an exception for
   whichever sheet is last — and the exception did not fire: dnd-kit appends two 1x1 live regions
   to the stack, so a last-child selector matched an aria announcement and not the final sheet. Four
   sheets, five pages, the fifth empty, twice. A break BEFORE each sheet but the first needs no
   exception and cannot be defeated by anything appended after the last one. */
#report-builder-print-target [data-paper-cover],
#report-builder-print-target [data-paper-appendix],
#report-builder-print-target [data-paper-page] {
  break-inside: avoid;
  page-break-inside: avoid;
  /* ONE PIXEL SHORTER THAN THE PAGE, AND THAT PIXEL IS THE WHOLE FIX. Chromium does not lay the
     page out at exactly the size it is given: 794px by 1123px came back as 595.92 x 841.92pt,
     which is 794.56 x 1122.56px — half a pixel SHORT on the height. A sheet of 1123 then overflows
     its own page by 0.44px and Chromium starts another one, so a four-sheet report printed five
     pages and the fifth was empty. Measured twice: once with the A4 keyword (1122.52px, same
     result)
     and once with the sheet's own measurement.
     The pixel comes off the foot of a 76px margin, where nothing is drawn. */
  height: calc(var(--paper-sheet-height) - 1px) !important;
  margin: 0 !important;
  border: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
  background: none !important;
  overflow: hidden !important;
}
/* THE APPENDIX SHEETS BREAK LIKE ANY OTHER. They carry their own attribute (see the
   report-appendix module) and every rule above that names only the other two would have let four
   sheets run together into one long page with no height, no break and no clipping.
   No backticks in this note on purpose: it sits inside a template literal. */
#report-builder-print-target > * + * [data-paper-cover],
#report-builder-print-target > * + * [data-paper-appendix],
#report-builder-print-target > * + * [data-paper-page] {
  break-before: page;
  page-break-before: always;
}

/* WHAT THE HAND LEFT ON THE SHEET. The marked chrome is removed before the payload is sent; these
   two are states rather than elements — a block the reader had selected wears a ring and a tint,
   and a chip menu may be standing open — so they come off here, where states can be reached. */
#report-builder-print-target [data-widget-id] {
  background: none !important;
  box-shadow: none !important;
}
#report-builder-print-target [role="menu"],
#report-builder-print-target [data-page-menu] {
  display: none !important;
}
`;
}

/** @internal Test seam (#1560): the tests read the print CSS without a browser. */
export function buildPrintCss(meta: ReportMeta, labels: PdfLabels): string {
  const runningTitle = cssStr(`balance · ${meta.title || meta.template || "Report"}`);
  // The cover is a page of its own and takes the page's size: her second sheet (Letter,
  // 8.5 × 11 in) is 215.9 × 279.4 mm; it stood at A4's millimetres under a Letter page rule.
  const coverSize =
    meta.paper === "letter"
      ? { width: "215.9mm", height: "279.4mm" }
      : { width: "210mm", height: "297mm" };
  // The domain, plus the FX caveat when it applies. One line, on every page, permanently
  // on the artefact — an accountant-grade PDF must not leave the building with a foreign
  // amount it had no rate for, withheld from its figures, and no record of it.
  // And her section 23's one word, on every page of a filtered report.
  const footL = cssStr(
    [
      meta.domain || "meetbalance.app",
      meta.fxEstimate ? `${labels.fxEstimate}: ${meta.fxEstimate}` : "",
      meta.fxStale ? `${meta.fxStaleLabel || "Exchange rate out of date"}: ${meta.fxStale}` : "",
      meta.filtered || "",
    ]
      .filter(Boolean)
      .join(" · "),
  );
  // "<Page> N / M" — a single localized word + a locale-neutral "N / M" counter. Avoids a
  // standalone "of" connector, which has no reliable single-word translation in many languages.
  const pageWord = cssStr(labels.page);
  return `
${REPORT_FONT_FACE}

/* THE REPORT BODY, not just the chrome we inject. The cover, the TOC and the running head all
   named the report stack already; the scraped report content did not, so it inherited from the
   app CSS — where .report-builder-preview asks for "Inter" (a family this app has never loaded)
   and the next entry is the "Instrument Sans" whose app face cannot resolve on this page.
   Both miss, and the body was drawn in the host's sans.

   Amounts and headings are handed to the serif by the rule below, not left to inherit this one. */
/* NO :not() CHAIN HERE, and the reason is measured. The selector used to exclude .num and
   .font-amount and their descendants, which was a workaround from when the serif was not embedded
   and those classes had to be left to fall through. A :not() takes the specificity of its
   argument, so four of them weighed that selector at 1,4,0 while the serif rule below weighs
   1,0,1 — the sans won every heading and every amount, and the export embedded no serif at all
   while the headings printed perfectly well in the wrong face. A plain universal selector weighs
   nothing, so the rule below simply wins on being more specific. */
#report-builder-print-target,
#report-builder-print-target * {
  font-family: ${REPORT_FONT_STACK};
}

/* THE SERIF TAKES WHAT SHE GAVE IT: headings, amounts and chart labels (her paper answer, 27
   August). The sans keeps running text and tables.

   AND EVERY DESCENDANT OF THEM, which is the whole of #660 track 1. A universal selector beats a
   specific one ON A CHILD ELEMENT: the id-plus-star selector matches the span INSIDE an h4, while
   the id-plus-h4 selector never applies to that span at all. Our section titles put their text in
   a span, so the heading resolved to the serif and the letters were painted by the sans. Measured
   on the artefact rather than argued: 5.737 text operations in a real twelve-block export, of
   which 249 — 4,3% — were Newsreader, and every one of them was the single num line in the data
   appendix, the one place with no wrapping element. Four candidate causes died before this one
   (the font not embedding, the family name colliding, the fonts.check API answering true, the
   stack falling through), and it cost two days: invisible to anyone reading the rules, and obvious
   the moment you render the real shapes and read the computed style of the CHILD.

   (No backticks in this note on purpose — it sits inside a template literal, and one of them ends
   the stylesheet.)

   The .num and .font-amount classes were EXCLUDED from the sans rule above while Newsreader was
   not embedded — they asked for a face that never travelled, so they fell to whatever serif the
   host had. Now they are named outright, which is what closes the open half of #260 rather than
   working around it. Chart tick labels are included because recharts renders them as SVG text,
   which inherits from the chart container and not from a class we control. */
${SERIF_TARGETS.flatMap((selector) => [
  `#report-builder-print-target ${selector}`,
  `#report-builder-print-target ${selector} *`,
]).join(",\n")} {
  font-family: ${REPORT_AMOUNT_FONT_STACK};
}

/* PAPER HAS NO CARDS. Measured in her four report documents: 55 block elements, ZERO with a card
   ground, five 1px rules in the border tint, and every border-radius in the file is 2px on a chart
   bar. A section there is a heading, a hairline under it, and 30px of air before the next one.
   Ours drew every block as a rounded, tinted, bordered card — and on a white page that reads louder
   still, which is what "a report out of a webapp" means.

   PRINT-ONLY, BY SCOPE. The same components render on the canvas, where the card is right and
   deliberate. Everything here hangs off the print target's id, so the screen cannot see it.

   The rule under a heading stays: that IS her hairline, and it is the only line she draws. */
#report-builder-print-target.report-builder-preview,
#report-builder-print-target .report-print-widget,
#report-builder-print-target .report-block-shell,
#report-builder-print-target .report-chart-shell,
#report-builder-print-target .report-print-table-scroll,
#report-builder-print-target .report-print-appendix,
#report-builder-print-target .report-appendix-widget,
#report-builder-print-target .report-print-header,
#report-builder-print-target .report-sankey-side,
#report-builder-print-target .report-print-appendix-table {
  background: none !important;
  border: 0 !important;
  border-radius: 0 !important;
  box-shadow: none !important;
}
/* Her air between sections, in place of the padding a card used to supply.

   THE ID IS LOAD-BEARING, and leaving it off is why this rule did nothing at all. Written as a
   bare .report-print-row it tied on specificity with the .report-print-row rule forty-six lines
   below, which sets margin-bottom: 5mm — and a tie is decided by source order, so her 30px lost
   on every element, in every export, silently. Nothing failed: the CSS parsed, the class was on
   the element, the gate was green, and the page simply kept the spacing it already had. An id
   outranks a class whatever the order, which is what every other rule in this block already does.
   print-css-invariants.test.ts now refuses a second rule for the same selector and property. */
#report-builder-print-target .report-print-widget { padding: 0 !important; }
#report-builder-print-target .report-print-row { margin-bottom: 30px; }

/* HER SECTION, MEASURED IN ALL FIVE OF HER REPORT DRAWINGS.
   A section there is: a Newsreader heading, then a 1px rule in --c-border EXACTLY 4px under it,
   running the FULL text column, then 16px of air, then the content. Her 29 August drawings carry
   the heading at 20px; her 9 September rounding table sends 20 to 19, and M6c forbids 20 outright
   — so 19, the rung. Every size on this route is a rung of her twelve (A15), held by
   report-print-css-ladder.test.ts; the one exception is the cover's wordmark, a mark and not a
   rung (M6c: 16px Lora 600).

   Ours was a 17px heading with a 10px gap to a rule that belonged to the WIDGET's header — so on a
   two-up row it drew two short rules side by side at the same height, which she never does, and one
   step lighter than hers (#EDE9DF against #E3DED2). The rule is the section's, not the block's. */
#report-builder-print-target .report-print-widget > header {
  border-bottom: 0 !important;
  padding-bottom: 0 !important;
  margin-bottom: 16px !important;
}
#report-builder-print-target .report-print-widget > header > h4,
#report-builder-print-target .report-print-widget > header > h4 > span {
  font-size: 19px !important;
  line-height: 1.25 !important;
  font-weight: 600 !important;
}
#report-builder-print-target .report-print-row {
  border-bottom: 1px solid ${C.border};
  padding-bottom: 0;
}
#report-builder-print-target .report-print-row:last-of-type { border-bottom: 0; }
#report-builder-print-target .report-print-widget > header::after {
  content: "";
  display: block;
  height: 1px;
  background: ${C.border};
  margin-top: 4px;
}

/* HER TABLE. Body ink is --c-text-primary, not the secondary one step lighter; the header rule is
   1.5px in the primary ink and every body row carries a 1px --c-border rule under it. Ours drew one
   1px --c-border-soft rule under the header and nothing at all between rows, in the lighter ink
   throughout — a table with no horizontal structure below its first line. */
#report-builder-print-target .report-print-table-scroll th,
#report-builder-print-target .report-print-table-scroll td {
  color: ${C.textPrimary} !important;
}
#report-builder-print-target .report-print-table-scroll th {
  border-bottom: 1.5px solid ${C.textPrimary} !important;
}
#report-builder-print-target .report-print-table-scroll tbody tr > td {
  border-bottom: 1px solid ${C.border};
}
#report-builder-print-target .report-print-table-scroll tbody tr:last-child > td {
  border-bottom: 0;
}

/* Instrument Sans has proportional digits by default, so a report's columns need this said
   out loud. Under Hanken the same rule would have been inert. */
${REPORT_FIGURE_CSS}

@page {
  /* HER SECOND SHEET (besluiten/ANTWOORD-canvas-is-papier.md section 1): "A4 (794 x 1123 bij 96dpi) is de
     standaard, Letter (816 x 1056) is de instelbare uitzondering". ONE page rule owns this: a
     page rule sent up with the client's inline styles is overridden by this block, which is
     written after them. */
  size: ${meta.paper === "letter" ? "Letter" : "A4"};
  margin: 20mm 14mm 15mm;
  @top-left { content: "${runningTitle}"; font-family: ${REPORT_FONT_STACK}; font-size: 10.5px; color: ${C.muted}; }
  @bottom-left { content: "${footL}"; font-family: ${REPORT_FONT_STACK}; font-size: 10.5px; color: ${C.muted}; }
  @bottom-right { content: "${pageWord} " counter(page) " / " counter(pages); font-family: ${REPORT_FONT_STACK}; font-size: 10.5px; color: ${C.muted}; }
}
@page :first { margin: 0; @top-left { content: none } @bottom-left { content: none } @bottom-right { content: none } }

* { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
/* The app shell pins the body to the viewport (position:fixed + overflow:hidden) so the
   SPA never page-scrolls — a fixed body is out of flow, leaving <html> 0-height, so print
   only sees one viewport and page.pdf yields a single page. Return the body to normal flow
   so <html> grows to the full document height and the whole report paginates. */
html, body, #balance-screen-root {
  position: static !important;
  /* WHITE, AND UNSET IS WHAT SHE ASKED FOR (her paper answer, 27 August, section 3):
     "Achtergrond blijft ongezet (de pagina is wit, zoals een geprint document betaamt)."
     This said C.surface, so every sheet carried three page-sized fills of the app's CARD colour —
     measured in the bytes of a real export. It has to be SAID rather than dropped, because the app
     shell sets a ground of its own that would otherwise come through. */
  background: #fff !important;
  overflow: visible !important;
  height: auto !important;
  max-height: none !important;
  min-height: 0 !important;
  inset: auto !important;
}

/* Document flow + page breaks. framer-motion leaves a transform on the print target;
   a transformed element is atomic for pagination (cannot break across pages), so we
   neutralise it and force a plain block flow that paginates. */
#report-builder-print-target { width: 100% !important; max-width: 100% !important; transform: none !important; opacity: 1 !important; }
#report-builder-print-target * { transform: none !important; }
.report-document-flow { display: block !important; }
/* THE ROW SURVIVES THE PRINT RESET. The flow is forced to a plain block so it paginates, and its
   children used to be the blocks themselves; they are rows now, and a row is the one place in this
   document where a horizontal arrangement has to hold — it is what the reader arranged. Without
   this line the reset above would flatten every side-by-side pair back into a stack, which is the
   defect this row exists to remove. */
.report-print-row { display: flex !important; align-items: stretch; gap: 4mm; margin-bottom: 5mm; }
.report-print-row:last-child { margin-bottom: 0; }
.report-print-row > .report-print-widget { margin-bottom: 0; }
.report-print-row, .report-print-widget, .report-print-ribbon-card, .report-appendix-widget, .report-print-appendix tr { break-inside: avoid; }
/* A ROW HOLDING A TABLE BREAKS ANYWAY, for the same reason the table itself does — see below.
   Keeping the row atomic would push a page-and-a-half table whole onto the next page and run it
   off the bottom, which is the defect the table rule was written for, one level up. */
.report-print-row:has(.report-print-widget[data-widget-type="table"]),
.report-print-row:has(.report-print-widget[data-widget-type="statement"]) { break-inside: auto; }
.report-page-intro, .report-page-widgets, .report-page-appendix { break-inside: auto; }
/* A TABLE RUNS ON. Everything above keeps a widget whole, which is right for a chart and wrong
   for a table: an atomic table taller than the page is pushed whole to the next one and then
   runs off its bottom edge. The scroll container has to go too — a scroller cannot fragment —
   and the header must repeat, or the second page is a grid of numbers with no column names.
   Without all three, none of them does anything. */
.report-print-widget[data-widget-type="table"] { break-inside: auto; }
.report-print-widget[data-widget-type="table"] .report-print-table-scroll { overflow: visible !important; height: auto !important; }
/* A STATEMENT IS A TABLE TOO (#665): the same three, for the block that used to be a stack of
   divs and could therefore not repeat a column head. Its rows are tr elements, so the rule under
   this one keeps each line whole; its head is a thead, so the browser repeats it on every page the
   block runs on to. */
.report-print-widget[data-widget-type="statement"] { break-inside: auto; }
.report-print-widget[data-widget-type="statement"] .report-print-statement,
.report-print-widget[data-widget-type="statement"] .report-print-statement-scroll { overflow: visible !important; height: auto !important; }
thead { display: table-header-group; }
/* THE TOTAL STANDS ONCE, ON THE CONTINUATION — her §5, "de totaalregel op het vervolg". As a
   footer group the browser repeats a tfoot at the foot of EVERY page fragment, the way it
   repeats a thead at the head: measured on the mailed route, 13 September, a fifteen-row table
   that broke after its tenth row printed "Totaal € 45.024,08" at the bottom of page 3 and again
   under its last five rows on page 4 — a table that ends twice. A row group prints where it
   stands, after the last row. */
tfoot { display: table-row-group; }
tr { break-inside: avoid; }
/* HER §5, "minimaal drie rijen na de breuk". orphans/widows count line boxes and never table
   rows, so on this markup they could never fire; what Chromium honours on rows is a break that may
   not START either of the last two body rows — which sends it back before the third-last — nor the
   total, or the total stands alone on the continuation. A preference, not a wall: a table too short
   to break well still breaks rather than overflow. */
tbody > tr:nth-last-child(-n+2), tfoot { break-before: avoid; }
.report-print-widget { box-shadow: none !important; }

/* ── Letterhead ── */
.bm { display: inline-flex; align-items: center; gap: 2.4mm; }
.bm-mark { height: 9.5mm; width: auto; }
.bm-word { font-family: ${REPORT_FONT_STACK}; font-weight: 700; letter-spacing: -0.02em; color: ${C.brandInk}; }
.bm-dot { color: ${C.logoDot}; }

/* ── Cover ── */
/* HER MARGIN IS THE CONTENT PAGES' OWN — 76px, "dezelfde marge als de inhoudspagina's (76px
   ~ 2 cm)" — and the title block sits in the LOWER THIRD, pushed there rather than centred. */
.rpt-cover { position: relative; width: ${coverSize.width}; height: ${coverSize.height}; box-sizing: border-box; padding: 20mm; display: flex; flex-direction: column; background: #fff; break-after: page; font-family: ${REPORT_FONT_STACK}; color: ${C.textPrimary}; overflow: hidden; }
.rpt-cover .bm-word { font-size: 16px; font-family: ${REPORT_WORDMARK_FONT_STACK}; font-weight: 600; }
.rpt-cover .bm-mark { height: 6mm; }
.cover-top { flex: 0 0 auto; }
.cover-mid { margin-top: auto; }
/* 47px in the serif, with the wrap she asks for so a long title breaks where a reader would. */
.cover-title { margin: 0; font-family: ${REPORT_AMOUNT_FONT_STACK}; font-size: 47px; font-weight: 500; line-height: 1.1; color: ${C.textPrimary}; text-wrap: pretty; }
/* 14px over at most 390px — her measure, "zodat de regellengte leesbaar blijft". */
.cover-subtitle { margin: 5mm 0 0; font-size: 14.5px; line-height: 1.5; color: ${C.textSecondary}; max-width: 103mm; }
/* Her 46px dash, and in the ink rather than the accent: the cover carries no colour field. */
.cover-rule { margin: 8mm 0 6mm; width: 12.2mm; height: 0.5mm; background: ${C.textPrimary}; }
.cover-period { margin: 0; font-size: 12.5px; color: ${C.textSecondary}; }
/* Her section 23 line and her accounts line (section 4), under the period on the cover. */
.cover-filter { margin: 2mm 0 0; font-size: 12.5px; color: ${C.textSecondary}; }
.cover-accounts-label { margin: 5mm 0 0; font-size: 10.5px; letter-spacing: 0.06em; text-transform: uppercase; color: ${C.muted}; }
.cover-accounts { margin: 1mm 0 0; font-size: 12.5px; color: ${C.textSecondary}; }
`;
}

/**
 * A browser with no network at all, for the on-demand route, which prints HTML the caller sent.
 *
 * Request interception is not enough there on its own: Chromium fetches `<link rel="prefetch">`
 * past `page.route` (measured 13 November 2026: one GET reached a listener the frontend could
 * reach). With every name and address mapped to "not found", nothing is looked up or dialled
 * (measured: no connection for any link hint, by address or by name); and should a later Chromium
 * dial an address without asking the resolver, every request still goes to a proxy that is not
 * there, loopback included. `^NOTFOUND` fails a name before the resolver is asked (`~NOTFOUND`
 * no longer means that to Chromium). WebRTC's UDP, which a proxy does not carry, is refused too:
 * the route runs no page script, so nothing could start it, but nothing gets out if one ever does.
 * Playwright talks to the browser over a pipe, which none of this touches. The template route
 * keeps the network: it loads our own page from loopback.
 */
const OFFLINE_BROWSER_ARGS = [
  "--host-resolver-rules=MAP * ^NOTFOUND",
  "--proxy-server=http://127.0.0.1:9",
  "--proxy-bypass-list=<-loopback>",
  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
] as const;

/** Launch a headless Chromium tuned for small/containerised servers (see route comments). */
export async function launchPdfBrowser({
  offline = false,
}: { offline?: boolean } = {}): Promise<Browser> {
  const { chromium } = await import("playwright");
  return chromium.launch({
    headless: true,
    args: [
      "--no-sandbox",
      "--disable-setuid-sandbox",
      "--disable-dev-shm-usage",
      "--disable-gpu",
      ...(offline ? OFFLINE_BROWSER_ARGS : []),
    ],
  });
}

/**
 * A print-sized page (deviceScaleFactor 2 for crisp charts).
 *
 * NO WEBSOCKET, EVER, AND NO SCRIPT WHERE NOTHING NEEDS ONE (#1351, the owner's ruling). The
 * Chromium runs without a sandbox of its own, as the frontend service's user, which cannot open the
 * backend's `.env` or data and holds only its allowlisted settings (#1765). Network egress
 * was already routed away per request, but a WebSocket is not a request the per-request route sees;
 * `routeWebSocket` closes every one before it connects (measured: none reaches a listener, where
 * without it one did). `javaScript: false` is for the on-demand route, which prints HTML the caller
 * sent: nothing in it is meant to run, so a `<script>` in it does not. Playwright's own `evaluate`
 * and `waitForFunction`, which the finishing step uses, still work with page script off (measured).
 * The template route renders our own React page and keeps script on.
 */
export async function newPdfPage(
  browser: Browser,
  { javaScript = true }: { javaScript?: boolean } = {},
): Promise<Page> {
  const page = await browser.newPage({
    viewport: { width: 920, height: 1400 },
    deviceScaleFactor: 2,
    javaScriptEnabled: javaScript,
  });
  await page.routeWebSocket(/.*/, (ws) => ws.close());
  return page;
}

/**
 * Finish a report PDF on a page that has ALREADY loaded the #report-builder-print-target
 * report (via setContent or page.goto): wait for recharts to lay out, scrape the cover
 * metadata, inject the cover + TOC + print CSS, and print a real vector A4 PDF.
 */
/**
 * @param expectReflow whether the page can still lay itself out. True for the template route,
 * which mounts React; false for the on-demand route, which prints a serialised snapshot where
 * nothing runs and therefore nothing can ever settle.
 */
interface ReportFontState {
  loaded: string[];
  heading: string | null;
  headings: number;
  headingWeight: string | null;
  headingSize: string | null;
  canPaintHeading: boolean | null;
  amount: string | null;
  body:
    | string
    | null; /** Digit-column elements the serif rule does not cover — a number, not a verdict. */
  tabularOutsideTheRule: number;
}

/**
 * What the renderer resolved, on one line, at print time.
 *
 * A warning rather than silence when a face the document names is not loaded: a report set in the
 * wrong typeface prints perfectly and looks fine, so nothing else in this pipeline can notice it.
 * It never throws — a worse-looking report is not worth refusing to produce.
 */
function logReportFontState(state: ReportFontState): void {
  const embedded = new Set(state.loaded);
  const missing = ["Instrument Sans PDF", "Newsreader PDF"].filter((face) => !embedded.has(face));
  const summary =
    `[report-pdf] faces loaded: ${state.loaded.join(", ") || "none"} | ` +
    `${state.headings} visible heading(s) in ${state.heading ?? "n/a"} ` +
    `@${state.headingWeight ?? "?"}/${state.headingSize ?? "?"} paintable=${state.canPaintHeading} | ` +
    `amount=${state.amount ?? "n/a"} (+${state.tabularOutsideTheRule} tabular outside the rule) | ` +
    `body=${state.body ?? "n/a"}`;
  if (missing.length > 0) {
    console.warn(`${summary} | NOT LOADED: ${missing.join(", ")}`);
    return;
  }
  console.info(summary);
}

/*
 * THE FINISH IN FOUR PARTS, so two finishers share them (#2250): `finishReportPdf` below drives
 * them through Playwright for this installation's own browser, and the hosted print template
 * (`src/print-template/`) calls them in its own document on the shared renderer. The three that
 * run in the page are self-contained — they may reference nothing but their argument and
 * `document` — for the same reason as `previewIsReady`.
 */

/** @internal Shared by the two finishers. */
export function isCanvasPaperDocument(): boolean {
  return (
    document.getElementById("report-builder-print-target")?.getAttribute("data-paper-export") ===
    "canvas"
  );
}

/** What the finish adds: the cover (or none) and the print stylesheet. @internal Shared by the two finishers. */
export function finishingOf(
  meta: ReportMeta,
  labels: PdfLabels,
  canvasSheet: { width: number; height: number } | null,
): { coverHtml: string; css: string } {
  // The report DOM carries localized chrome labels (rendered in the report's own language);
  // prefer them over the request labels so the cover/TOC/footer match the report locale.
  const effectiveLabels: PdfLabels = {
    contents: meta.labels.contents || labels.contents,
    page: meta.labels.page || labels.page,
    generated: meta.labels.generated || labels.generated,
    fxEstimate: meta.labels.fxEstimate || labels.fxEstimate,
  };
  /* HER RULE IS THE READER'S (`besluiten/ANTWOORD-voorblad.md`): "het is nooit verplicht en nooit verboden".
     The studio stamps the choice — automatic from three sheets, overridable either way — and a
     payload written before the dialog existed carries nothing, which keeps the old behaviour. */
  /* NOTHING IS BUILT ON TOP OF PAPER. A cover the canvas already drew would be the second one;
     a contents page is refused outright by her own checklist ("Niets extra op het voorblad. Geen
     inhoudsopgave, geen logo, geen makersnaam"); and both were reaching the file — measured on
     2 September, a report the canvas drew on four sheets came back as seven pages. */
  const coverHtml = canvasSheet || meta.cover === "off" ? "" : buildCoverHtml(meta);
  /* NO CONTENTS PAGE, ON EITHER ROUTE. The mailed route built one for as long as it existed; the
     canvas export never did, and her §24 (4 September) says the attachment IS the document the
     PDF step makes — "één lade, ongeacht de route" — which her R2 restates for the cover: "niets
     extra: geen inhoudsopgave". The owner confirmed the removal on 14 September (status, the
     one true regression the second readers found). */
  const css = canvasSheet ? buildPaperCss(canvasSheet) : buildPrintCss(meta, effectiveLabels);
  return { coverHtml, css };
}

/** Put the cover ahead of the report and the print stylesheet last in the head. @internal Shared by the two finishers. */
export function injectFinish(payload: { coverHtml: string; css: string }): void {
  const style = document.createElement("style");
  style.id = "pdf-print-css";
  style.textContent = payload.css;
  document.head.appendChild(style);
  const root = document.getElementById("balance-screen-root");
  if (root && payload.coverHtml) root.insertAdjacentHTML("afterbegin", payload.coverHtml);
}

/**
 * WAIT FOR THE FACE WE JUST INJECTED, and this is not belt-and-braces — it is the difference
 * between a report with text and one without.
 *
 * The embedded face carries `font-display: block`, which is correct for paper: never show a
 * fallback, because a document set half in one face and half in another is worse than one that
 * waits. But the block period means the text is INVISIBLE until the face is ready, and the
 * print CSS is injected moments before printing. Measured: printing straight after the injection
 * produced fourteen A4 documents of the right length with ZERO fonts and ZERO extractable text —
 * pages that render and say nothing.
 *
 * `waitForPreviewReady` does await `document.fonts.ready`, but it runs BEFORE this face exists, so
 * it can only promise something about the fonts of the moment. This await is about the one we
 * brought with us.
 * @internal Shared by the two finishers.
 */
export async function awaitReportFaces(): Promise<void> {
  try {
    await Promise.all([
      document.fonts.load('16px "Instrument Sans PDF"'),
      document.fonts.load('16px "Newsreader PDF"'),
    ]);
  } catch {
    // A face that refuses to load must not hold the export hostage; fonts.ready still settles
    // and the stack falls back, which is a worse-looking report rather than no report.
  }
  await document.fonts.ready;
}

export async function finishReportPdf(page: Page, labels: PdfLabels, expectReflow = true) {
  await waitForPreviewReady(page, expectReflow);

  const meta = await extractReportMeta(page);
  /* IS THIS PAYLOAD ALREADY PAPER? The studio stamps it when the export is taken off the canvas.
     Read from the document rather than passed in, because both routes into this function hand
     over a page and not a payload — and the answer has to be about the DOM that is going to be
     printed, not about what a caller believed it sent. */
  const isCanvasPaper = await page.evaluate(isCanvasPaperDocument);
  const finish = finishingOf(meta, labels, isCanvasPaper ? await measureSheet(page) : null);

  // Inject the cover ahead of the report content and the print stylesheet, then
  // print to a real (vector, paginated) PDF — no screenshotting.
  await page.evaluate(injectFinish, finish);
  await page.evaluate(awaitReportFaces);

  /* THE RENDERER SAYS WHAT IT SEES, at the moment it prints.
   *
   * Three separate diagnoses of a font defect were built by RECONSTRUCTING this pipeline outside
   * it, and all three were worthless: each one clipped to a single page, so the headings whose
   * face was in question never reached the output at all. The reconstruction was the problem, not
   * the reasoning applied to it.
   *
   * So the pipeline reports on itself instead. This costs one page.evaluate and answers the only
   * question that was ever hard: which faces are loaded, and what face do the elements that matter
   * actually resolve to, HERE, in the document being printed. */
  /* MEASURED IN PRINT MEDIA, because that is what page.pdf() renders. Reading a computed style in
     screen media and reasoning about the printed result is the same reconstruction error as
     rebuilding the pipeline outside itself, one layer down.
     And VISIBLE elements only: the first heading in the document sits inside the screen cover,
     which the render route hides, so "the first h1..h4" reports 0x0 and answers about nothing. */
  await page.emulateMedia({ media: "print" });
  const amountSelector = SERIF_TARGETS.filter((selector) => selector.startsWith(".")).join(", ");
  const fontReport = await page.evaluate((amountSelector) => {
    const target = document.getElementById("report-builder-print-target");
    const visible = (element: Element): boolean => {
      const box = element.getBoundingClientRect();
      return box.width > 0 && box.height > 0;
    };
    const familyOf = (selector: string): string | null => {
      const element = [...(target?.querySelectorAll(selector) ?? [])].find(visible);
      return element ? getComputedStyle(element).fontFamily.split(",")[0]!.trim() : null;
    };
    const count = (selector: string) =>
      [...(target?.querySelectorAll(selector) ?? [])].filter(visible).length;
    /* CAN IT ACTUALLY PAINT THIS TEXT, at this weight and size? `getComputedStyle` reports which
       declaration the cascade chose, not whether the browser can use the face — a subset without
       the glyphs, or a weight outside the face's range, resolves in the cascade and still paints
       from the next family in the stack. `document.fonts.check` takes the text for exactly this. */
    const headingElement = [...(target?.querySelectorAll("h1, h2, h3, h4") ?? [])].find(visible);
    const headingStyle = headingElement ? getComputedStyle(headingElement) : null;
    const canPaintHeading =
      headingElement && headingStyle
        ? document.fonts.check(
            `${headingStyle.fontStyle} ${headingStyle.fontWeight} ${headingStyle.fontSize} "Newsreader PDF"`,
            headingElement.textContent ?? "",
          )
        : null;
    return {
      loaded: [...document.fonts]
        .filter((face) => face.status === "loaded")
        .map((face) => face.family),
      heading: familyOf("h1, h2, h3, h4"),
      headings: count("h1, h2, h3, h4"),
      headingWeight: headingStyle?.fontWeight ?? null,
      headingSize: headingStyle?.fontSize ?? null,
      canPaintHeading,
      /* THE SET THE RULE COVERS, handed in rather than written out again — the two lists used to
         differ by `.tabular`, and the report blamed the app for it (#660, track 2). */
      amount: familyOf(amountSelector),
      /* And what sits OUTSIDE it: elements that line up digits without asking for the serif. Not a
         defect — a number, so a ruling about which of them belong in the serif has something to
         be about instead of being argued from an example. */
      tabularOutsideTheRule: count(".tabular:not(.num):not(.font-amount)"),
      body: familyOf("td, p"),
    };
  }, amountSelector);
  logReportFontState(fontReport);

  const pdf = await page.pdf({
    format: "A4",
    printBackground: true,
    preferCSSPageSize: true,
    displayHeaderFooter: false,
  });
  return new Uint8Array(pdf);
}
