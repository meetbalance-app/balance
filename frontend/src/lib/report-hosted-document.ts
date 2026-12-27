/**
 * THE FINISHED DOCUMENT A HOSTED INSTALLATION SENDS TO ITS RENDERER (#2250).
 *
 * A cloud tenant prints on a separate renderer that has no network and runs no script: it takes one
 * self-contained HTML document and returns the PDF. What it must be sent is what the in-process
 * path holds just before `page.pdf()` in `finishReportPdf` — the screen-render wrapper, the styles,
 * and the print stylesheet that function injects. For a payload taken off the canvas (the only
 * shape the studio sends) that stylesheet is `buildPaperCss` of the sheet's size, and the sheet's
 * size is the paper's: `PAPER` is what the canvas draws a sheet at, so the size needs no browser to
 * measure it. A self-hosted installation never comes here.
 */
import { PAPER } from "@/components/reports/builder/report-paper";

/** The attributes of the payload's first element — the print target the studio cloned. */
function rootAttributes(html: string): Map<string, string> | null {
  const tag =
    /^\s*<[a-z][^\s/>]*((?:\s+[^\s"'=/>]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*)\s*\/?>/i.exec(
      html,
    );
  if (!tag) return null;
  const attributes = new Map<string, string>();
  for (const match of (tag[1] ?? "").matchAll(
    /([^\s"'=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g,
  )) {
    const name = match[1]!.toLowerCase();
    if (!attributes.has(name)) attributes.set(name, match[2] ?? match[3] ?? match[4] ?? "");
  }
  return attributes;
}

/**
 * The page size of a payload taken off the canvas, or null for any other payload.
 *
 * Only the canvas shape prints here: the other one (a single column the finisher gives a cover
 * and reads its words off) needs a DOM to read, and the studio no longer sends it. Paper absent is
 * A4, as everywhere in the app.
 */
export function canvasPaperSize(reportHtml: string): { width: number; height: number } | null {
  const root = rootAttributes(reportHtml);
  if (root?.get("id") !== "report-builder-print-target") return null;
  if (root.get("data-paper-export") !== "canvas") return null;
  const paper = PAPER[root.get("data-report-paper") === "letter" ? "letter" : "a4"];
  return { width: paper.width, height: paper.height };
}

/**
 * The stylesheet with every reference outside itself taken out.
 *
 * The app's build CSS names files — the web fonts Next emits, a map library's images — that the
 * in-process path could never load either: its page aborts every request but `data:`. The hosted
 * renderer refuses a document that asks at all (`external_reference`), so each such `url()` becomes
 * an empty `data:` one, which fails the same way the aborted request did (the face falls back, the
 * image is not drawn), and an `@import` goes. A `data:` URL and a fragment (`url(#clip)`) stay.
 *
 * LINEAR ON ANY INPUT: the client's own style blocks pass through here, so no pattern may scan
 * past the next `(` or `@` — `url(url(url(…` or `@import @import …` would otherwise cost the
 * square of their length on the event loop. A quoted URL holding a `(` is left as it is: a
 * `data:` one is fine, and any other the renderer refuses, which is a failed print, not a leak.
 * Not read either: `image-set()` with bare strings and CSS escapes; the same holds for them.
 */
export function selfContainedCss(css: string): string {
  return css
    .replace(/@import\s*(?:url\([^()]*\)|"[^"@]*"|'[^'@]*')[^;@]*;/gi, "")
    .replace(
      /url\(\s*(?:"([^"(]*)"|'([^'(]*)'|([^()"'\s]*))\s*\)/gi,
      (whole, double?: string, single?: string, bare?: string) => {
        const target = (double ?? single ?? bare ?? "").trim();
        return /^data:/i.test(target) || target.startsWith("#") ? whole : 'url("data:,")';
      },
    );
}
