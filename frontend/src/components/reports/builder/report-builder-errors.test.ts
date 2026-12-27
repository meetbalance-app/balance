import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * #646 — the reader never sees the renderer's own words.
 *
 * A failed export used to put `err.message` on screen, and that message is the backend's
 * diagnostic: "PDF renderer returned 500: page.waitForFunction: Timeout 12000ms exceeded." —
 * raw, English, in front of a Dutch reader, on all 22 locales. Measured on the running app
 * before the repair. The same family as #445.
 *
 * A source test, because the seam is which value reaches `setError`, not what the DOM does with
 * it afterwards.
 */
/* Escaped before it becomes a pattern: `$` is a legal identifier character and a regex anchor,
   and a name read out of a file is data wherever it came from. */
const esc = (name: string) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

const SOURCE = readFileSync(join(__dirname, "report-builder-studio.tsx"), "utf8");
const CODE = SOURCE.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

/* EVERY FILE IN THE BUILDER, NOT ONE. The check above opened `report-builder-studio.tsx` and
   nothing else, so the drilldown panel next door put the backend's own sentence in a red box for
   any failure and nothing objected — the same defect, in the second of the two doors. And the
   sinks are DISCOVERED rather than listed: naming them by hand is how `setSaveError` slipped
   past a check that named `setError`. #654 carries the repo-wide sweep; this one covers the
   directory the defect keeps recurring in. */
const BUILDER_FILES = readdirSync(__dirname)
  .filter((name) => /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name))
  .map((name) => ({
    name,
    code: readFileSync(join(__dirname, name), "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/^\s*\/\/.*$/gm, "")
      .replace(/\s+/g, " "),
  }));

describe("report builder export failures", () => {
  /* WIDENED, because the line-at-a-time version had a hole and something walked through it.
     `generateReport` wrote

         const message = err instanceof Error ? err.message : t("…");
         setError(message);

     — the same raw backend string reaching the reader that #646 was filed for, one line apart
     from where it was fixed, and invisible to a filter that reads one line at a time. The check
     now asks the question the defect is actually about: does any `err.message` end up in a
     variable that `setError` is handed, however it is spelled across lines. */
  it("never routes a raw error message to the reader", () => {
    const flat = CODE.replace(/\s+/g, " ");
    const offenders: string[] = [];

    /* BOTH SINKS. The check watched `setError` and never `setSaveError`, so three template
       paths showed the reader a raw backend string with nothing objecting. A gate that names one
       of two doors is a gate nobody has to walk past. */
    for (const sink of ["setError", "setSaveError"]) {
      if (new RegExp(`${esc(sink)}\\([^)]*err[^)]*\\.message`).test(flat)) {
        offenders.push(`${sink}(err.message)`);
      }
    }

    // The two-line spelling: a binding that holds `err.message`, then handed to setError.
    for (const match of flat.matchAll(
      /(?:const|let)\s+(\w+)\s*=\s*[^;]*\berr\b[^;]*\.message[^;]*;/g,
    )) {
      const name = match[1];
      for (const sink of ["setError", "setSaveError"]) {
        if (name && new RegExp(`${esc(sink)}\\(\\s*${esc(name)}\\s*\\)`).test(flat)) {
          offenders.push(`${sink}(${name}) where ${name} holds err.message`);
        }
      }
    }

    expect(offenders).toEqual([]);
  });

  it("routes no raw error message to the reader anywhere in the builder", () => {
    const offenders: string[] = [];
    for (const { name, code } of BUILDER_FILES) {
      const sinks = new Set([...code.matchAll(/\b(set[A-Za-z]*Error)\s*\(/g)].map((m) => m[1]!));
      /* THE INSTRUMENT. A file with no error sink contributes nothing, which is correct — but a
         sweep that found NO sink in ANY file would pass while reading nothing at all. */
      if (sinks.size === 0) continue;
      for (const sink of sinks) {
        if (new RegExp(`${esc(sink)}\\([^)]*\\berr\\b[^)]*\\.message`).test(code)) {
          offenders.push(`${name}: ${sink}(err.message)`);
        }
      }
      for (const match of code.matchAll(
        /(?:const|let)\s+(\w+)\s*=\s*[^;]*\berr\b[^;]*\.message[^;]*;/g,
      )) {
        const held = match[1];
        for (const sink of sinks) {
          if (held && new RegExp(`${esc(sink)}\\(\\s*${esc(held)}\\s*\\)`).test(code)) {
            offenders.push(`${name}: ${sink}(${held}) where ${held} holds err.message`);
          }
        }
      }
    }
    expect(
      BUILDER_FILES.some(({ code }) => /\bset[A-Za-z]*Error\s*\(/.test(code)),
      "no error sink was found in the whole builder — the sweep read nothing",
    ).toBe(true);
    expect(offenders).toEqual([]);
  });

  it("uses the translated export-failure sentences", () => {
    /* THE PDF'S SENTENCE MOVED INTO HER DIALOG (§25): "de dialoog blijft open (…) en eronder staat
       één regel die zegt wat er NIET gebeurd is". Still a key, still translated — what changed is
       which sink it reaches and that it now says the report is untouched, which is the half a
       reader needs and "export failed" leaves open. */
    /* A hosted renderer's refusal gets its own sentence (#2250, `printFailureKey`); every other
       failure keeps this one. */
    expect(CODE).toContain(
      'setExportError(t(printFailureKey(err, "reports.builderUi.exportDialog.failed")))',
    );
    /* AND EXCEL'S, IN ITS OWN DIALOG (#789, block regels.json): her §25 gives all three exports
       one failure shape, and Excel had no dialog to stand in — its sentence was a line under the
       bar behind the menu the reader had just used. */
    expect(CODE).toContain('setExcelError(t("reports.builderUi.excelDialog.failed"))');
    expect(CODE).not.toContain("xlsxExportError");
  });

  it("keeps the diagnostic for whoever has to fix it", () => {
    expect(CODE).toContain('console.error("[reports] PDF export failed"');
  });

  it("announces the failure, not only draws it", () => {
    const pane = readFileSync(join(__dirname, "render-preview-pane.tsx"), "utf8");
    expect(pane).toMatch(/role="alert"[\s\S]{0,120}\{error\}/);
    /* AND THE ONE INSIDE HER DIALOG. A sentence drawn under a dialog's buttons is a sentence a
       screen reader passes on its way to them; the rule that produced the assertion above holds
       wherever the sentence lands. */
    const dialog = readFileSync(join(__dirname, "report-export-dialog.tsx"), "utf8");
    expect(dialog).toMatch(/role="alert"[\s\S]{0,160}\{error\}/);
    const excel = readFileSync(join(__dirname, "report-excel-dialog.tsx"), "utf8");
    expect(excel).toMatch(/role="alert"[\s\S]{0,160}\{error\}/);
  });
});
