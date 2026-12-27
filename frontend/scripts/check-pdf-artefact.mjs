#!/usr/bin/env node
/**
 * Look at the PDF that comes out.
 *
 * WHY THIS EXISTS. Every check in this repo reads source, DOM or JSON. Not one opens the artefact
 * the reader receives, and in one morning that gap let two opposite defects through, neither of
 * which any existing test could see:
 *
 *   1. All fourteen exported reports were set in the WRONG TYPEFACE. The embedded face was
 *      present, injected and loaded; a rule elsewhere with the same family name could not load,
 *      and the browser walked the font stack down to the host's sans instead. Every unit test
 *      passed. `document.fonts.check` answered true throughout.
 *   2. The first repair produced fourteen A4 documents of the right length with ZERO fonts and
 *      ZERO text — pages that render and say nothing. Every unit test passed again.
 *
 * So this asks the three questions that would have caught both, of the bytes themselves:
 *   · does it carry TEXT?      (defect 2)
 *   · which FONTS are in it?   (defect 1 and 2)
 *   · how many PAGES?          (a document that collapsed to one page is not the same document)
 *
 * NO EXTERNAL TOOLS for the three questions above: the PDF is parsed with zlib, which ships with
 * Node — font names out of the /BaseFont entries, page count out of the page objects, and text
 * out of the inflated content streams by way of the text-showing operators.
 *
 * THE WORDS ARE THE FOURTH QUESTION, and they need poppler. Counting text-showing operators says
 * the document is not blank; it cannot say the footer carries the FX caveat, or that a refused
 * block's sentence made it onto paper and its figure did not.
 * Those are read with `pdftotext` (`pdfWords`), and the rule that kept external tools out is
 * kept the other way round: when the tool is MISSING the words are reported as NOT MEASURED —
 * the caller's assertion goes red — never as measured-and-fine. A gate that skips is worse than a
 * gate that fails.
 */
import { spawnSync } from "node:child_process";
import { inflateSync } from "node:zlib";

/**
 * The words on each page, as poppler reads them: `{ pages, text }` — `pages[i]` is page i+1 with
 * layout kept (`-layout`), so a running footer stays one line, and `text` is the whole document.
 * Throws when `pdftotext` is not installed or exits non-zero: an absent tool is a red, not a skip.
 */
export function pdfWords(bytes) {
  const buf = Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes);
  const run = spawnSync("pdftotext", ["-layout", "-enc", "UTF-8", "-", "-"], {
    input: buf,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (run.error) {
    const missing = run.error.code === "ENOENT";
    throw new Error(
      missing
        ? "the words were NOT MEASURED: `pdftotext` is not installed (poppler-utils). This gate " +
            "reads the produced document; without the reader it cannot pass."
        : `the words were NOT MEASURED: pdftotext could not run (${run.error.message})`,
    );
  }
  if (run.status !== 0) {
    throw new Error(
      `the words were NOT MEASURED: pdftotext exited ${run.status}: ${run.stderr.toString("utf8").trim()}`,
    );
  }
  const text = run.stdout.toString("utf8");
  // pdftotext ends every page with a form feed, the last one included.
  const pages = text.split("\f");
  if (pages.length > 1 && pages[pages.length - 1].trim() === "") pages.pop();
  return { pages, text };
}

/** Font programs the renderer host substitutes when ours does not arrive. Their presence IS the bug. */
const FALLBACK_FACES = [/Liberation/i, /DejaVu/i, /Nimbus/i, /FreeSans/i, /Times/i, /Courier/i];

/* THE FACE NAME IS IN THE DESCRIPTOR. Chromium writes one Type-3 subset per weight, and its
   /FontName sits on a /FontDescriptor the font object points at — so a reader that looks inside
   the font object finds nothing and can only report the resource name (/F6). */
function faceByResource(latin) {
  const dictOf = new Map();
  for (const m of latin.matchAll(/(?:^|\n)(\d+)\s+0\s+obj/g)) {
    const at = m.index + m[0].length;
    const stops = [latin.indexOf("stream", at), latin.indexOf("endobj", at)].filter(
      (x) => x !== -1,
    );
    dictOf.set(m[1], latin.slice(at, Math.min(...stops)));
  }
  const descName = new Map();
  for (const [n, d] of dictOf) {
    const m = d.match(/\/FontName\s*\/([A-Za-z0-9+._-]+)/);
    if (m) descName.set(n, m[1].replace(/^[A-Z]{6}\+/, ""));
  }
  const fontFace = new Map();
  for (const [n, d] of dictOf) {
    if (!/\/Type\s*\/Font/.test(d)) continue;
    const m = d.match(/\/FontDescriptor\s+(\d+)\s+0\s+R/);
    if (m && descName.has(m[1])) fontFace.set(n, descName.get(m[1]));
  }
  const byResource = new Map();
  for (const m of latin.matchAll(/\/Font\s*<<([^>]*)>>/g)) {
    for (const f of m[1].matchAll(/\/(F\d+)\s+(\d+)\s+0\s+R/g)) {
      if (fontFace.has(f[2])) byResource.set(f[1], fontFace.get(f[2]));
    }
  }
  return byResource;
}

const _mul = (a, b) => [
  a[0] * b[0] + a[1] * b[2],
  a[0] * b[1] + a[1] * b[3],
  a[2] * b[0] + a[3] * b[2],
  a[2] * b[1] + a[3] * b[3],
  a[4] * b[0] + a[5] * b[2] + b[4],
  a[4] * b[1] + a[5] * b[3] + b[5],
];
const _scale = (m) => Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2]));
const _TOKEN = /(<[0-9a-fA-F\s]*>|\([^)]*\)|\[[^\]]*\]|\/[^\s/[\]<>()]+|[-\d.]+|[A-Za-z'"*]+)/g;

/** Every text-showing operation as {face, pt}, with the size it is actually drawn at. */
function textRuns(buf, latin) {
  const byResource = faceByResource(latin);
  const runs = [];
  for (const m of latin.matchAll(/stream\r?\n/g)) {
    const start = m.index + m[0].length;
    const end = latin.indexOf("endstream", start);
    if (end < 0) continue;
    let d;
    try {
      d = inflateSync(buf.subarray(start, end)).toString("latin1");
    } catch {
      continue;
    }
    if (!/\bTf\b/.test(d)) continue;
    let ctm = [1, 0, 0, 1, 0, 0];
    let tm = [1, 0, 0, 1, 0, 0];
    let face = "?";
    let size = 0;
    const stack = [];
    const ops = [];
    for (const t of d.matchAll(_TOKEN)) {
      const v = t[1];
      if (!/^[A-Za-z'"*]+$/.test(v)) {
        ops.push(v);
        continue;
      }
      const a = ops.splice(0, ops.length);
      if (v === "q") stack.push([ctm.slice(), face, size]);
      else if (v === "Q") {
        const p = stack.pop();
        if (p) [ctm, face, size] = [p[0], p[1], p[2]];
      } else if (v === "cm" && a.length >= 6) ctm = _mul(a.slice(-6).map(Number), ctm);
      else if (v === "Tf" && a.length >= 2) {
        face = byResource.get(String(a[a.length - 2]).replace(/^\//, "")) ?? "?";
        size = Number(a[a.length - 1]);
      } else if (v === "Tm" && a.length >= 6) tm = a.slice(-6).map(Number);
      else if (v === "BT") tm = [1, 0, 0, 1, 0, 0];
      else if (v === "Tj" || v === "TJ" || v === "'" || v === '"') {
        runs.push({ face, pt: Number((size * _scale(tm) * _scale(ctm)).toFixed(1)) });
      }
    }
  }
  return runs;
}

export function inspectPdf(bytes) {
  const buf = Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes);
  const latin = buf.toString("latin1");

  /* BOTH SPELLINGS. Chromium's PDF writer names the face in the font DESCRIPTOR as /FontName and
     may or may not repeat it as /BaseFont — the reports measured here carry ten /FontName entries
     and not one /BaseFont. A reader that knows only the textbook key reports "no fonts embedded"
     about a document full of them, which is a gate that fails loudly in the wrong direction. */
  const fonts = [
    ...new Set(
      [...latin.matchAll(/\/(?:BaseFont|FontName)\s*\/([A-Za-z0-9+._-]+)/g)].map((m) =>
        m[1].replace(/^[A-Z]{6}\+/, ""),
      ),
    ),
  ];

  // Count page OBJECTS, not the /Pages tree node: "/Type /Page" also prefixes "/Pages".
  const pages = [...latin.matchAll(/\/Type\s*\/Page(?![sA-Za-z])/g)].length;

  /* TEXT COMES OUT OF THE CONTENT STREAMS, inflated. A PDF can carry a font and still show
     nothing — that was defect 2 — so the presence of a face is not evidence of text. */
  let showText = 0;
  const sample = [];
  for (const m of latin.matchAll(/stream\r?\n/g)) {
    const start = m.index + m[0].length;
    const end = latin.indexOf("endstream", start);
    if (end < 0) continue;
    let data;
    try {
      data = inflateSync(buf.subarray(start, end)).toString("latin1");
    } catch {
      continue; // not a flate stream (an embedded font, an image); nothing to read here
    }
    /* HEX STRINGS COUNT TOO. A subset font with Identity-H encoding — which is what every face in
       these reports is — shows text as <004800650...> Tj, never as (Hello) Tj. Counting only the
       literal form reported zero text operators for a document whose every page is covered in
       words. */
    for (const op of data.matchAll(
      /(?:\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)\s*Tj|\[[^\]]*\]\s*TJ/g,
    )) {
      showText += 1;
      if (sample.length < 5) {
        const words = [...op[0].matchAll(/\((?:\\.|[^\\()])*\)/g)]
          .map((s) => s[0].slice(1, -1))
          .join("");
        if (words.trim()) sample.push(words.trim().slice(0, 40));
      }
    }
  }
  /* WHICH FACE DRAWS, not which face is present. Embedding answered yes for two weeks while the
     serif carried 4,3% of the text and every heading and every amount came out in the sans. */
  const runs = textRuns(buf, latin);
  const byFace = {};
  for (const r of runs) byFace[r.face] = (byFace[r.face] ?? 0) + 1;
  const largest = runs.reduce((a, b) => (b.pt > a.pt ? b : a), { face: "?", pt: 0 });
  return { fonts, pages, showText, sample, runs, byFace, largest };
}

/** @returns {string[]} findings — empty means the artefact is sound. */
export function judgePdf(report, { expectFace, minPages = 1, minText = 20 }) {
  const findings = [];
  if (report.pages < minPages) {
    findings.push(`${report.pages} page(s); expected at least ${minPages}`);
  }
  if (report.showText < minText) {
    findings.push(
      `${report.showText} text-showing operator(s); expected at least ${minText}. ` +
        `A document of the right length that says nothing is the failure this number exists for.`,
    );
  }
  if (report.fonts.length === 0) {
    findings.push("no embedded font at all — nothing can be drawing text");
  }
  if (expectFace && !report.fonts.some((f) => f.toLowerCase().includes(expectFace.toLowerCase()))) {
    findings.push(
      `the declared face "${expectFace}" is not embedded; the document carries ` +
        `${report.fonts.join(", ") || "nothing"}`,
    );
  }
  for (const face of report.fonts) {
    if (FALLBACK_FACES.some((re) => re.test(face))) {
      findings.push(
        `"${face}" is a host substitute — our face did not arrive, and a report set in the ` +
          `renderer's default is not the document we designed`,
      );
    }
  }
  return findings;
}
