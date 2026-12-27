#!/usr/bin/env node
/**
 * check-legal-pages — the privacy, terms and imprint pages are published exactly when their switches
 * say so (#487).
 *
 * WHY THIS EXISTS. The three pages are in the tree with their text still open, and two switches in
 * landing/src/config.ts keep them unpublished: `PRIVACY_ENABLED` the privacy page, which goes live
 * for the waitlist, and `CLOUD_LEGAL_ENABLED` the terms and the imprint, which wait for Balance
 * Cloud (the owner's decision of 6 October 2026). Several things read each switch — vite.config.ts,
 * which adds a page's three entries only while its switch is on, the foot in components/Shared.tsx
 * and the row of pages in components/Legal.tsx, which name a page only while it is on, and
 * src/legal.ts, which hands the bundle only the documents that are on — and a switch with several
 * readers can come apart. Unlinked is not unpublished either: a URL that resolves is live whether or
 * not anything points at it. So this reads the BUILT site and holds it to the switches.
 *
 * WHAT IT CHECKS, page by page.
 *   Switch off: the page is not built in any locale; no built page links to it; and no built file,
 *     HTML or JS bundle, carries its text — read as its intro line in landing/src/legal.ts, and with
 *     every switch off as the pages' marker (`data-legal-page`) too — so it did not ship in a chunk
 *     nothing links to.
 *   Switch on: the page is built and prerendered in all three locales, carrying the marker for
 *     itself under `<html lang>` of its own locale; it shows every placeholder it still has
 *     (`[FULL NAME]`, landing/src/legal.ts) inside a marked element, never as bare text that could
 *     pass for a real detail; and every built page, home and founding included, links to it in its
 *     own locale.
 *   The privacy page as it goes live (acceptance 1 and 3 of #487): no placeholder at all, marked or
 *     not, because it goes live on the lawyer's text; and no Mollie, no KvK number and no table of
 *     Balance Cloud processing in its text, because those come with Cloud. CI's draft build sets
 *     LEGAL_DRAFT=1, the same variable that lets vite.config.ts build the page with its placeholders
 *     open, and then a marked placeholder passes.
 *   The waitlist (acceptance 4): every built form with an e-mail field links to the privacy page of
 *     its page's locale, and with the privacy switch off no such form is built at all.
 *
 * WHAT IT DOES NOT COVER, said out loud:
 *  - Whether the text is true, complete or lawful. That is the owner and the lawyer; the
 *    placeholders are the part of it a machine can see.
 *  - Whether dist is CURRENT (run it right after the build) and what the box SERVES. With the
 *    switch off, the landing server answers /privacy/ with the nearest page it has, the home page,
 *    and a 200 (backend/app/landing_static.py): not a legal page, and not a 404.
 *  - The build with the switch on is made only by CI (ci.yml, landing job), in its own checkout;
 *    the preflight builds the tree as it is.
 *
 * Usage: node scripts/check_legal_pages.mjs [--dist=DIR] [--config=FILE] [--legal=FILE]
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const LANDING = resolve(ROOT, "landing");
const argValue = (flag) => {
  const a = process.argv.find((x) => x.startsWith(`${flag}=`));
  return a ? resolve(a.slice(flag.length + 1)) : null;
};
const DIST = argValue("--dist") ?? resolve(LANDING, "dist");
const CONFIG = argValue("--config") ?? resolve(LANDING, "src/config.ts");
const LEGAL_SOURCE = argValue("--legal") ?? resolve(LANDING, "src/legal.ts");

/** Locale → path prefix, as landing/src/urls.ts builds them. */
const LOCALES = { en: "", nl: "nl/", de: "de/" };
const PAGES = ["privacy", "terms", "impressum"];
/** Which switch publishes which page (landing/src/config.ts). */
const SWITCH_OF = { privacy: "PRIVACY_ENABLED", terms: "CLOUD_LEGAL_ENABLED", impressum: "CLOUD_LEGAL_ENABLED" };
/** Each page's document in landing/src/legal.ts. */
const DOC_OF = { privacy: "PRIVACY", terms: "TERMS", impressum: "IMPRESSUM" };
/** The other built pages, which carry the same foot; mirrors landing/scripts/prerender.mjs ROUTES. */
const OTHER_PAGES = {
  en: ["index.html", "founding/index.html"],
  nl: ["nl/index.html", "founding/nl/index.html"],
  de: ["de/index.html", "founding/de/index.html"],
};
const MARKER = "data-legal-page";
/** CI's draft build (vite.config.ts): the privacy page may show its placeholders, marked. */
const DRAFT = process.env.LEGAL_DRAFT === "1";
/** What the privacy page names only once Balance Cloud and its payments are there (#487). */
const CLOUD_ONLY = ["Mollie", "KvK", "Chamber of Commerce", "In Balance Cloud"];
/** A placeholder as landing/src/legal.ts writes one, and the element components/Legal.tsx puts it in. */
const PLACEHOLDER = /\[[A-Z][A-Z0-9 ,:.\/-]*\]/g;
const MARKED = /<mark\b[^>]*\bdata-placeholder\b[^>]*>[^<]*<\/mark>/g;
/** A form, and the field that makes it a waitlist form: one that takes an e-mail address. */
const FORM = /<form\b[^>]*>[\s\S]*?<\/form>/gi;
const EMAIL_FIELD = /<input\b[^>]*\btype\s*=\s*"email"/i;
/** A same-site path that is this page, in whatever form it was written. */
const legalPath = (page) => new RegExp(`(?:^|/)${page}(?:/(?:index\\.html)?|\\.html)?$`, "i");

const findings = [];
const note = (file, what) => findings.push({ file: relative(ROOT, file), what });

function walk(dir, keep, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, keep, out);
    else if (keep(name)) out.push(full);
  }
  return out;
}
const bodyOf = (html) => {
  const at = html.search(/<body[\s>]/i);
  return at >= 0 ? html.slice(at) : html;
};
/** The same-site path of every href in a page's body; another site, mailto: and the like drop out. */
const pathsLinked = (html) =>
  [...bodyOf(html).matchAll(/\bhref\s*=\s*"([^"]*)"/gi)].flatMap(([, href]) => {
    try {
      const url = new URL(href, "https://meetbalance.app/");
      return url.hostname === "meetbalance.app" ? [url.pathname] : [];
    } catch {
      return [];
    }
  });
const urlOf = (locale, page) => `/${LOCALES[locale]}${page}/`;

/** The switches as config.ts writes them; any other shape is unreadable, and that is a finding. */
function readSwitches() {
  if (!existsSync(CONFIG)) return null;
  const text = readFileSync(CONFIG, "utf8");
  const switches = {};
  for (const name of new Set(Object.values(SWITCH_OF))) {
    const m = new RegExp(`^export const ${name}: boolean = (true|false);$`, "m").exec(text);
    if (!m) return null;
    switches[name] = m[1] === "true";
  }
  return switches;
}

/** A document's intro line as legal.ts writes it: the text a bundle carrying the document holds. */
function introOf(page) {
  if (!existsSync(LEGAL_SOURCE)) return null;
  const at = new RegExp(`^const ${DOC_OF[page]}: LegalDoc = \\{\\n  title: '[^']*',\\n  intro: '((?:[^'\\\\]|\\\\.)*)',$`, "m")
    .exec(readFileSync(LEGAL_SOURCE, "utf8"));
  return at ? at[1].replace(/\\(.)/g, "$1") : null;
}

function footNamesAll(file, html, locale, on) {
  const linked = new Set(pathsLinked(html));
  for (const page of on)
    if (!linked.has(urlOf(locale, page)))
      note(file, `does not link to ${urlOf(locale, page)} — with its switch on, every page's foot names the ${locale} ${page} page`);
}

const switches = readSwitches();
let pagesRead = 0;
let marked = 0;
if (switches === null) {
  note(CONFIG, `cannot read ${[...new Set(Object.values(SWITCH_OF))].map((n) => `\`export const ${n}: boolean = true|false;\``).join(" and ")} — the switches this check holds the build to`);
} else if (!existsSync(DIST)) {
  note(DIST, "dist does not exist — build first (cd landing && npm run build)");
} else {
  const on = PAGES.filter((page) => switches[SWITCH_OF[page]]);
  const off = PAGES.filter((page) => !switches[SWITCH_OF[page]]);
  const intros = new Map();
  for (const page of off) {
    const intro = introOf(page);
    if (intro) intros.set(page, intro);
    else note(LEGAL_SOURCE, `cannot read the ${page} page's intro — the line this check looks for in dist while its switch is off`);
    for (const [locale, prefix] of Object.entries(LOCALES))
      for (const rel of [`${prefix}${page}/index.html`, `${prefix}${page}.html`])
        if (existsSync(join(DIST, rel)))
          note(join(DIST, rel), `${urlOf(locale, page)} is built while its switch is off — a URL that resolves is published, linked or not`);
  }
  for (const file of walk(DIST, (name) => /\.(html|js)$/.test(name))) {
    const text = readFileSync(file, "utf8");
    if (!on.length && text.includes(MARKER)) note(file, `carries "${MARKER}" — the legal pages' text shipped while their switches are off`);
    for (const [page, intro] of intros)
      if (text.includes(intro)) note(file, `carries the ${page} text while its switch is off`);
    if (!file.endsWith(".html")) continue;
    if (!on.length) pagesRead++;
    const locale = /<html\b[^>]*\blang="([^"]*)"/i.exec(text)?.[1] ?? "en";
    for (const [form] of bodyOf(text).matchAll(FORM)) {
      if (!EMAIL_FIELD.test(form)) continue;
      if (!switches.PRIVACY_ENABLED)
        note(file, "carries a waitlist form while the privacy page is off — the form links to it, so the waitlist waits for it");
      else if (!pathsLinked(form).includes(urlOf(locale in LOCALES ? locale : "en", "privacy")))
        note(file, `carries a waitlist form that does not link to ${urlOf(locale in LOCALES ? locale : "en", "privacy")} — every waitlist form names the privacy page (#487)`);
    }
    for (const path of new Set(pathsLinked(text)))
      for (const page of off)
        if (legalPath(page).test(path)) note(file, `links to ${path} while its switch is off — a link to a page that is not built`);
  }
  for (const [locale, prefix] of on.length ? Object.entries(LOCALES) : []) {
    for (const page of on) {
      const file = join(DIST, `${prefix}${page}/index.html`);
      if (!existsSync(file)) {
        note(file, `${urlOf(locale, page)} is missing while its switch is on`);
        continue;
      }
      pagesRead++;
      const html = readFileSync(file, "utf8");
      const body = bodyOf(html);
      const lang = /<html\b[^>]*\blang="([^"]*)"/i.exec(html)?.[1];
      if (lang !== locale) note(file, `${urlOf(locale, page)} is <html lang="${lang ?? ""}">, not "${locale}"`);
      if (!body.includes(`${MARKER}="${page}"`))
        note(file, `${urlOf(locale, page)} does not carry ${MARKER}="${page}" — not prerendered, or not this page`);
      marked += (body.match(MARKED) ?? []).length;
      const bare = body.replace(MARKED, " ").replace(/<[^>]*>/g, " ").match(PLACEHOLDER) ?? [];
      for (const placeholder of new Set(bare))
        note(file, `${urlOf(locale, page)} shows ${placeholder} as bare text — a placeholder renders marked (legal.ts, Legal.tsx), or it reads as a real detail`);
      if (page === "privacy") {
        const text = body.replace(/<[^>]*>/g, " ");
        if (!DRAFT)
          for (const placeholder of new Set(text.match(PLACEHOLDER) ?? []))
            note(file, `${urlOf(locale, page)} still shows ${placeholder} — the privacy page goes live on the lawyer's text, with no placeholder open (LEGAL_DRAFT=1 is CI's draft build only)`);
        const article = /<article\b[^>]*>([\s\S]*?)<\/article>/i.exec(body)?.[1] ?? body;
        for (const word of CLOUD_ONLY)
          if (new RegExp(`\\b${word}\\b`).test(article.replace(/<[^>]*>/g, " ")))
            note(file, `${urlOf(locale, page)} names ${word} — the privacy page covers the public site and the waitlist, and that comes with Cloud (#487)`);
      }
      footNamesAll(file, html, locale, on);
    }
    for (const rel of OTHER_PAGES[locale]) {
      const file = join(DIST, rel);
      if (!existsSync(file)) {
        note(file, `${rel} is missing from dist — its foot cannot be read`);
        continue;
      }
      pagesRead++;
      footNamesAll(file, readFileSync(file, "utf8"), locale, on);
    }
  }
}

if (findings.length) {
  console.error(`[legal-pages] ${findings.length} finding(s):\n`);
  for (const f of findings) console.error(`  - ${f.file}\n      ${f.what}`);
  console.error(
    "\nThe legal pages are published by two switches in landing/src/config.ts: PRIVACY_ENABLED for the\n" +
      "privacy page, CLOUD_LEGAL_ENABLED for the terms and the imprint. The build (vite.config.ts), the\n" +
      "foot (components/Shared.tsx) and the text the bundle carries (src/legal.ts) all read them, and\n" +
      "the built site has to agree with them both ways.",
  );
  process.exit(1);
}
const onNow = PAGES.filter((page) => switches[SWITCH_OF[page]]);
const offNow = PAGES.filter((page) => !switches[SWITCH_OF[page]]);
console.log(
  onNow.length
    ? `[legal-pages] on: ${onNow.join(", ")} — ${pagesRead} built page(s) read, ${onNow.length * 3} legal page(s) built, ${marked} placeholder(s) shown marked` +
        (offNow.length ? `; off: ${offNow.join(", ")} — not built, not linked, none of their text in dist.` : ".")
    : `[legal-pages] switches off — ${pagesRead} built page(s) read; no legal page, no link to one and none of their text in dist.`,
);
console.log(
  "  NOT COVERED: whether the text is true or complete (the owner and the lawyer), whether dist is\n" +
    "  CURRENT (run this right after a build), and what the box SERVES.",
);
