#!/usr/bin/env node
/**
 * check-landing-links — an internal link on a localized landing page must stay in that locale.
 *
 * WHY THIS EXISTS. The landing holds the reader's language in exactly one place: the URL path
 * (`/`, `/nl/`, `/de/`, and a page family's own paths under them). There is no cookie and
 * no query string; a `localStorage` note is written only when the header switcher is clicked and
 * read only on the English root. So the only thing that carries the language from one page to
 * the next is the href of the link between them — and on 2026-09-04 every cross-page link in
 * `landing/src` was a literal English URL: the "Founding" link on `/nl/` and `/de/` went to
 * `/founding/`, and all four ways back from `/founding/nl/` went to `/` (#818). A reader who chose
 * Dutch was handed English at the first click. That page left the site in December 2026; its three
 * addresses forward to the home page of their language, and this holds that they do (REDIRECTS).
 *
 * WHAT THIS CHECKS. Two halves, because the defect has two shapes:
 *
 *  1. THE BUILT PAGES (`landing/dist`, written by the prerender). For every prerendered page, every
 *     navigation target in the BODY — `href` on any element (`<a>`, `<area>`, SVG `xlink:href`),
 *     `<form action>`, `formaction`, and a `<meta http-equiv=refresh>` URL — is resolved the way a
 *     browser resolves it, relative to the page it stands on: root-relative (`/nl/`),
 *     relative (`../`), absolute same-site (`https://meetbalance.app/…`, `//meetbalance.app/…`),
 *     `…/index.html`, and the whitespace / backslash forms the URL parser tolerates all come out
 *     as the same page. A target that is another landing page must be that page's variant in the
 *     reader's own locale. The one exception is the language switcher: a link that DECLARES its
 *     target language with `hreflang` — and only within the same page family (home→home,
 *     privacy→privacy), with a declaration that matches the URL; anything else carrying
 *     `hreflang` is a drop wearing a badge, and fails. The `<head>` is not read: canonical and
 *     `rel=alternate` links point across locales by design. HTML comments are not read.
 *     Three states that are NOT a pass, because each would let this check be green over nothing:
 *     a page with no non-switcher internal link (the body was never prerendered), a built page
 *     this file does not know (a family added to the prerender but not registered here), and a
 *     missing `dist` on a run that was supposed to read it.
 *  2. THE SOURCE (`landing/src`). A literal path in `href=`/`action=`/`formaction=` — quoted, in
 *     JSX braces, or a template literal without `${}` — a fixed locale key (`HOME_URLS.en`,
 *     `PRIVACY_URLS['nl']`), or a literal path handed to `location.href`/`assign`/`replace`
 *     cannot follow the page's locale, so it is wrong wherever it stands; the target must be an
 *     expression over `locale` (`HOME_URLS[locale]`, `PRIVACY_URLS[locale]` in
 *     `landing/src/urls.ts`). This half needs no build and catches the bug at edit time. Code
 *     comments are stripped first.
 *
 * A link to an internal page this file does not know is also a failure: a new page family has to
 * be registered in FAMILIES with its per-locale URLs, or the check would silently skip it.
 *
 * WHAT IT DOES NOT COVER, said out loud because a gate that hides its reach goes blind:
 *  - Navigation whose target is computed at runtime — the source half sees literals only, so a
 *    `window.location` built from a variable, or a link whose href comes from an API response, is
 *    judged only if the prerender wrote it into the body. The root's preferred-locale redirect
 *    (main.tsx) is of that kind.
 *  - Whether `dist` is CURRENT (run this right after `npm run build`; CI and the preflight heavy
 *    stage do) and what the box SERVES (#735) — that is `scripts/smoke_public.sh`.
 *  - A page family that is prerendered under a path this file does not list is reported, but its
 *    OWN links are not judged until it is registered.
 *
 * Usage: node scripts/check_landing_links.mjs [--dist=DIR] [--src=DIR] [--src-only]
 *   --src-only runs half 2 alone — for the quick gate, which has no build and must not read a
 *   dist that the heavy stage may be rewriting at that moment.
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
const SRC = argValue("--src") ?? resolve(LANDING, "src");
const SRC_ONLY = process.argv.includes("--src-only");

/** The site's own host: a URL on it is internal, whatever form it was written in. */
const BASE = "https://meetbalance.app";
const OWN_HOSTS = new Set(["meetbalance.app"]);

/**
 * Every landing page, by family and locale. Mirrors `ROUTES` in landing/scripts/prerender.mjs and
 * the maps in landing/src/urls.ts — a page added there must be added here, or
 * links to it (and the built page itself) fail as "unknown" below rather than going unchecked.
 */
const FAMILIES = {
  home: { en: "/", nl: "/nl/", de: "/de/" },
  privacy: { en: "/privacy/", nl: "/nl/privacy/", de: "/de/privacy/" },
  terms: { en: "/terms/", nl: "/nl/terms/", de: "/de/terms/" },
  impressum: { en: "/impressum/", nl: "/nl/impressum/", de: "/de/impressum/" },
};
/** Addresses of a page that left the site, each forwarding to the home page of its language: static
 *  files in landing/public, so an old link or a search result still arrives somewhere. */
const REDIRECTS = { "/founding/": "/", "/founding/nl/": "/nl/", "/founding/de/": "/de/" };
/** A legal page is built only while its switch (landing/src/config.ts) is on (#487), so a
 *  dist without them is the switch, not a gap. Whether they SHOULD be there is
 *  scripts/check_legal_pages.mjs; when they are, their links are judged here like any other. */
const SWITCHED_FAMILIES = new Set(["privacy", "terms", "impressum"]);
const PAGE_BY_PATH = new Map();
for (const [family, byLocale] of Object.entries(FAMILIES))
  for (const [locale, path] of Object.entries(byLocale)) PAGE_BY_PATH.set(path, { family, locale });

/**
 * THE HEAD'S OWN REDIRECT, and why it is checked here rather than trusted.
 *
 * `landing/index.html` decides the reader's language before anything paints — it is the first
 * script in the document, and it constructs its target as `"/" + pref + "/"`. That is a SECOND
 * place that knows the URL shape, and the first is `HOME_URLS` in landing/src/urls.ts (mirrored in
 * `FAMILIES.home` above). Two places that can disagree about a path is exactly what the rest of
 * this file exists to stop, so the same rule applies to the one link no reader ever clicks.
 *
 * WHAT IT MEASURES: every locale the script names has a page in the home family, and every
 * non-English home page is named by the script. It cannot see whether the script RUNS — that is
 * the browser measurement in the commit that moved it — only that its targets exist.
 */
function checkHeadRedirect() {
  const head = readFileSync(join(LANDING, "index.html"), "utf8");
  /* NO TAG REGEX. Matching `<script>…</script>` to find the block was the first version and CodeQL
     was right about it (js/bad-tag-filter): the pattern misses `<SCRIPT>`, and a regex that tries
     to understand HTML is wrong in more ways than that one. Nothing here needs the tag — the
     redirect identifies itself by what it does, and this file has exactly one `location.replace`
     and one `pref === "xx"` family. Reading the text is both correct and unambiguous. */
  if (!head.includes("location.replace")) {
    findings.push({
      file: "landing/index.html",
      what: "no preferred-locale redirect in the head — it decides the language before the page paints, and without it a Dutch or German reader gets the English page and stays on it",
    });
    return;
  }
  const named = new Set([...head.matchAll(/pref === "([a-z]{2})"/g)].map((m) => m[1]));
  const expected = new Set(Object.keys(FAMILIES.home).filter((l) => l !== "en"));
  for (const locale of named)
    if (!expected.has(locale))
      findings.push({
        file: "landing/index.html",
        what: `the head redirect sends "${locale}" to /${locale}/, which is not a home page in this build`,
      });
  for (const locale of expected)
    if (!named.has(locale))
      findings.push({
        file: "landing/index.html",
        what: `/${locale}/ exists but the head redirect never sends anyone there — that reader lands on the English root and stays`,
      });
}

/** The file the prerender writes for a served path: '/' → index.html, '/nl/' → nl/index.html. */
const distFile = (path) => join(DIST, path === "/" ? "index.html" : `${path.replace(/^\//, "")}index.html`);

/**
 * Resolve a navigation target the way a browser would, against the page it stands on.
 * Returns { path } for a same-site PAGE (normalized: trailing slash, `index.html` folded),
 * null for what is not a page navigation (fragment, mailto/tel/javascript, another site, an
 * asset), or { invalid } when the URL parser rejects it.
 */
function resolveInternal(rawHref, pagePath) {
  let href = String(rawHref).replace(/[\t\n\r]/g, "").trim(); // the URL spec strips these
  if (href === "" || href.startsWith("#")) return null;
  if (/^(mailto|tel|javascript|data):/i.test(href)) return null;
  href = href.replace(/\\/g, "/"); // special schemes treat a backslash as a slash
  let url;
  try {
    url = new URL(href, BASE + pagePath);
  } catch {
    return { invalid: rawHref };
  }
  if (!OWN_HOSTS.has(url.hostname)) return null;
  let p = url.pathname.replace(/\/index\.html?$/i, "/");
  if (/\.[a-z0-9]+$/i.test(p) && !/\.html?$/i.test(p)) return null; // /favicon.svg, /install.sh
  if (!p.endsWith("/")) p += "/";
  // The demo is built after these pages, by scripts/static_demo/build.sh; check_landing_render.mjs
  // holds each link to it to its page's language.
  if (p === "/demo/") return null;
  return { path: p };
}

const findings = [];
const note = (file, what) => findings.push({ file: relative(ROOT, file), what });
/** Remove every match, and again, until nothing changes: one pass over `<!<!-- -->--` leaves a
    fresh `<!--` behind, the incomplete-sanitization shape CodeQL flags (js/incomplete-multi-
    character-sanitization). Chromium's serializer never writes that shape, but the loop costs
    nothing and the claim "comments are not read" then holds for any input. */
const stripRepeatedly = (s, re) => {
  let prev;
  do { prev = s; s = s.replace(re, ""); } while (s !== prev);
  return s;
};

/* ── 1. The built pages ─────────────────────────────────────────────────────── */
/* A tag, tolerating `>` inside quoted attribute values (Chromium's serializer does not escape
   it); then its attributes, quoted or bare. */
const TAG = /<([a-zA-Z][\w:-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/g;
const ATTR = /([\w:-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
const attrsOf = (raw) => {
  const out = new Map();
  for (const m of raw.matchAll(ATTR)) out.set(m[1].toLowerCase(), m[2] ?? m[3] ?? m[4] ?? "");
  return out;
};
/** Every navigation target a tag carries, with whether it may claim the switcher exemption. */
function targetsOf(tag, attrs) {
  const out = [];
  for (const [k, v] of attrs) {
    if (k === "href" || k.endsWith(":href")) out.push({ href: v, mayDeclare: tag === "a" || tag === "area" });
    if (k === "action" || k === "formaction") out.push({ href: v, mayDeclare: false });
  }
  if (tag === "meta" && (attrs.get("http-equiv") ?? "").toLowerCase() === "refresh") {
    const m = /url\s*=\s*['"]?([^'";]+)/i.exec(attrs.get("content") ?? "");
    if (m) out.push({ href: m[1], mayDeclare: false });
  }
  return out;
}

function walk(dir, keep, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, keep, out);
    else if (keep(name)) out.push(full);
  }
  return out;
}

const hasDist = !SRC_ONLY && existsSync(DIST);
let pagesRead = 0;
let linksChecked = 0;
if (!SRC_ONLY && !hasDist) {
  note(DIST, "the built pages were asked for and dist does not exist — build first (cd landing && npm run build) or pass --src-only");
}
if (hasDist) {
  // A page the prerender wrote under a path this file does not know: its links would go unjudged.
  for (const file of walk(DIST, (n) => /^index\.html$/i.test(n))) {
    const rel = relative(DIST, dirname(file)).split("\\").join("/");
    const path = rel === "" ? "/" : `/${rel}/`;
    if (!PAGE_BY_PATH.has(path) && !(path in REDIRECTS)) note(file, `built page ${path} is not registered in FAMILIES, so its links are not judged — register the family and its per-locale URLs`);
  }
  for (const [path, home] of Object.entries(REDIRECTS)) {
    const file = distFile(path);
    const html = existsSync(file) ? readFileSync(file, "utf8") : "";
    if (!html.includes(`<meta http-equiv="refresh" content="0; url=${home}" />`)) note(file, `${path} does not forward to ${home}: an old link to the founding page ends there`);
  }
  for (const [path, page] of PAGE_BY_PATH) {
    const file = distFile(path);
    if (!existsSync(file)) {
      if (!SWITCHED_FAMILIES.has(page.family)) note(file, `page ${path} is missing from dist — not built, so not checked`);
      continue;
    }
    pagesRead++;
    const html = readFileSync(file, "utf8");
    const bodyStart = html.search(/<body[\s>]/i);
    const body = stripRepeatedly(bodyStart >= 0 ? html.slice(bodyStart) : html, /<!--[\s\S]*?-->/g);
    for (const m of body.matchAll(TAG)) {
      const tag = m[1].toLowerCase();
      const attrs = attrsOf(m[2]);
      for (const { href, mayDeclare } of targetsOf(tag, attrs)) {
        const r = resolveInternal(href, path);
        if (r === null) continue;
        if (r.invalid !== undefined) {
          note(file, `${path} carries an unparseable target "${href}"`);
          continue;
        }
        const known = PAGE_BY_PATH.get(r.path);
        if (!known) {
          note(file, `${path} links to ${href} (→ ${r.path}), a page this check does not know — register its family and per-locale URLs in FAMILIES, or fix the link`);
          continue;
        }
        linksChecked++;
        const declared = mayDeclare ? attrs.get("hreflang") : undefined;
        if (declared !== undefined) {
          if (known.family !== page.family)
            note(file, `${path} → ${href} carries hreflang="${declared}" but crosses into the ${known.family} family — a switcher stays in its own family; this is a locale drop wearing a badge`);
          else if (declared.toLowerCase().split("-")[0] !== known.locale)
            note(file, `${path} → ${href} declares hreflang="${declared}" but the URL is the ${known.locale} page`);
          continue; // a declared same-family cross-locale link: the language switcher
        }
        if (known.locale !== page.locale)
          note(file, `${path} (${page.locale}) → ${href} lands on the ${known.locale} ${known.family} page; the ${page.locale} one is ${FAMILIES[known.family][page.locale]}`);
      }
    }
    if (!/<h1\b/i.test(body)) note(file, `${path} has no <h1> in its body — was it prerendered? An empty SPA shell must not read as green`);
  }
}

/* ── 2. The source ──────────────────────────────────────────────────────────── */
/* A literal target: href="/x", href='/x', href={"/x"}, href={'/x'}, href={`/x`} (no ${}),
   and the same for action= / formaction=. */
const LITERAL_ATTR = /\b(?:href|action|formaction)\s*=\s*(?:"([^"]*)"|'([^']*)'|\{\s*(?:"([^"]*)"|'([^']*)'|`([^`$]*)`)\s*\})/gi;
/* A fixed locale key: HOME_URLS.en, PRIVACY_URLS['nl'] — an expression, but not over `locale`. */
const FIXED_KEY = /\b(HOME_URLS|PRIVACY_URLS|TERMS_URLS|IMPRESSUM_URLS)\s*(?:\.\s*(en|nl|de)\b|\[\s*["'](en|nl|de)["']\s*\])/g;
/* A literal path handed to JS navigation. */
const JS_NAV = /\blocation\.(?:href\s*=|assign\s*\(|replace\s*\()\s*(?:"([^"]*)"|'([^']*)'|`([^`$]*)`)/g;
const stripComments = (s) => stripRepeatedly(s, /\/\*[\s\S]*?\*\//g).replace(/(^|\s)\/\/.*$/gm, "$1");

/* The head's own redirect, which is source rather than a built page and is read whether or not
   `dist/` exists — it is the one link on this site that no reader ever clicks. */
checkHeadRedirect();

const sourceFiles = existsSync(SRC) ? walk(SRC, (n) => /\.[tj]sx?$/.test(n)) : [];
if (sourceFiles.length === 0) note(SRC, "no source files found — the source half measured nothing (wrong --src?)");
for (const file of sourceFiles) {
  stripComments(readFileSync(file, "utf8")).split("\n").forEach((line, i) => {
    for (const m of line.matchAll(LITERAL_ATTR)) {
      const value = m[1] ?? m[2] ?? m[3] ?? m[4] ?? m[5] ?? "";
      const r = resolveInternal(value, "/");
      if (r !== null)
        note(file, `line ${i + 1}: literal target "${value}" cannot follow the page's locale — use HOME_URLS[locale] or its siblings from landing/src/urls.ts`);
    }
    for (const m of line.matchAll(FIXED_KEY))
      note(file, `line ${i + 1}: ${m[0]} is a fixed locale key — the page's own locale is \`${m[1]}[locale]\``);
    for (const m of line.matchAll(JS_NAV)) {
      const value = m[1] ?? m[2] ?? m[3] ?? "";
      if (resolveInternal(value, "/") !== null)
        note(file, `line ${i + 1}: JS navigation to the literal path "${value}" cannot follow the page's locale`);
    }
  });
}

/* ── Verdict ────────────────────────────────────────────────────────────────── */
if (findings.length) {
  console.error(`[landing-links] ${findings.length} link(s) that drop the reader's language, or that this check cannot judge:\n`);
  for (const f of findings) console.error(`  - ${f.file}\n      ${f.what}`);
  console.error(
    "\nThe language lives in the URL path and nowhere else, so a cross-page link IS the language\n" +
      "handoff. Point it at the page's own-locale URL (landing/src/urls.ts); a deliberate\n" +
      "cross-locale link (the switcher) stays in its family and declares its target with hreflang.",
  );
  process.exit(1);
}

console.log(
  `[landing-links] ${pagesRead} built page(s), ${linksChecked} internal link(s), ` +
    `${sourceFiles.length} source file(s) — every link keeps its locale.`,
);
console.log(
  "  NIET GEDEKT: navigation whose target is computed at runtime (the source half sees literals\n" +
    "  only). The head's preferred-locale redirect IS read now, for the locales\n" +
    "  it names — never for whether it fires, which only a browser can say.",
);
if (SRC_ONLY) {
  console.log(
    "  NIET GEMETEN: --src-only — the BUILT pages were not read. The full gate runs this again\n" +
      "  right after the landing build.",
  );
} else {
  console.log(
    "  NIET GEMETEN: whether dist is CURRENT (run this right after a build), and what the box\n" +
      "  SERVES — that is scripts/smoke_public.sh against the live origin.",
  );
}
