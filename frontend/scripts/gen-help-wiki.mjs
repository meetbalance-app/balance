#!/usr/bin/env node
/**
 * The help, as a GitHub wiki — generated from the same `docs/help/*.md` the app reads.
 *
 * THE OWNER'S ASK (13 September 2026): the help exists once, in the app; a reader on GitHub should
 * be able to consult the same pages there. The source is already Markdown in the repository, but
 * GitHub renders it badly: the `:::note` / `:::warn` / `:::key` callouts show as bare text, the
 * `{#anchor}` markers print inside the headings, `:::figure <id>` lines show an id instead of a
 * drawing, and every link points at a `.md` file that the wiki does not know. So the source stays
 * the source, and this writes a wiki-shaped copy: callouts become GitHub alerts (`> [!NOTE]`),
 * anchors go — GitHub derives its own from the heading text and the links are rewritten to it —
 * the figures are rendered to SVG from the very components the app draws them with, and every
 * cross-page link points at a wiki page.
 *
 * WHAT IT READS: `docs/help/*.md` plus the pages `gen-help.mjs` ingests from elsewhere under
 * `docs/` (`INGESTED` there is the list; it is duplicated here rather than imported because that
 * module runs its build on import). The catalogue it writes — groups, order, summaries — is read
 * from `src/lib/help/catalogue.json`, so this and the app agree on the index by construction.
 *
 * WHAT IT WRITES, into the directory given as the first argument:
 *   Home.md                the index: one section per group, one line per page
 *   _Sidebar.md            the same index, short, on every page
 *   _Footer.md             where the source lives and how to change it
 *   <Page-Name>.md         one per page, named after its title — that is what the wiki shows
 *   figures/<id>.svg       the drawings
 *
 * It never touches the repository: the CI job (`.github/workflows/help-wiki.yml`) runs it on a
 * merge to `main` and pushes the output to the wiki's own git repository. The transform is pure
 * and exported, so `gen-help-wiki.test.mjs` can pin it without a browser or a wiki.
 *
 * Usage:
 *   node frontend/scripts/gen-help-wiki.mjs <out-dir>
 */

import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..");
const FRONTEND = join(REPO, "frontend");
const SOURCE_DIR = join(REPO, "docs", "help");
const CATALOGUE = join(FRONTEND, "src", "lib", "help", "catalogue.json");
const REPO_URL = "https://github.com/meetbalance-app/balance";
/** Where the wiki serves a file that is not a page. */
const WIKI_RAW = "https://raw.githubusercontent.com/wiki/meetbalance-app/balance";

/** Pages that live elsewhere under docs/ and join the corpus — the same list as gen-help.mjs. */
const INGESTED = [
  { id: "configuration", dir: join(REPO, "docs", "self-hosting"), file: "configuration.md" },
];

/** The callout kinds the source knows, and the GitHub alert each becomes. */
const ALERT = { note: "NOTE", warn: "WARNING", key: "IMPORTANT" };

// ── the pure parts ──────────────────────────────────────────────────────────

/** The app's own heading id — the same function as gen-help.mjs, so explicit and implicit ids agree. */
export function slug(value) {
  return value
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/**
 * GitHub's heading anchor: lower-cased, punctuation dropped, every space a hyphen — so
 * "1 · Link your banks" becomes `1--link-your-banks` (the dot goes, its two spaces stay). This is
 * what a `#…` link on the wiki has to name; the app's id above is not it.
 */
export function githubAnchor(text) {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .replace(/\s/g, "-");
}

/** A wiki page name from a title: what the wiki shows and what a link names. */
export function pageName(title) {
  return title
    .trim()
    .replace(/[<>:"/\\|?*#[\],]/g, "")
    .replace(/\s+/g, "-");
}

/** The `<!-- help … -->` header, as the app reads it. */
export function parseMetadata(body) {
  const match = /^<!--\s*help\s*([\s\S]*?)-->/.exec(body.trimStart());
  if (!match) return { meta: {}, rest: body };
  const meta = {};
  for (const line of match[1].split("\n")) {
    const kv = /^\s*([a-z]+)\s*:\s*(.*)$/.exec(line);
    if (kv) meta[kv[1]] = kv[2].trim();
  }
  return { meta, rest: body.trimStart().slice(match[0].length) };
}

/** Strip every HTML comment, to a fixpoint (see gen-help.mjs for why not one pass). */
function stripComments(text) {
  let out = text;
  for (let previous = null; out !== previous;) {
    previous = out;
    out = out.replace(/<!--[\s\S]*?-->/g, "");
  }
  return out;
}

/**
 * First pass over one page: its title, and every heading's app id mapped to the anchor GitHub
 * will give it. Explicit `{#id}` and implicit `slug(text)` both map, because links use either.
 */
export function headingIndex(markdown) {
  const lines = stripComments(parseMetadata(markdown).rest).split("\n");
  let title = null;
  const anchors = new Map();
  let inFence = false;
  for (const raw of lines) {
    if (/^```/.test(raw)) inFence = !inFence;
    if (inFence) continue;
    const h = /^(#{1,6})\s+(.*?)\s*(?:\{#([a-z0-9-]+)\})?\s*$/.exec(raw);
    if (!h) continue;
    const [, hashes, text, explicit] = h;
    if (hashes.length === 1 && title === null) {
      title = text;
      continue;
    }
    const gh = githubAnchor(text);
    anchors.set(slug(text), gh);
    if (explicit) anchors.set(explicit, gh);
  }
  if (!title) throw new Error('no "# Title" line');
  return { title, anchors };
}

/**
 * Second pass: the page as the wiki wants it.
 *
 * `pages` is the corpus index — page id → { name, anchors } — so a link to another page can be
 * rewritten, and a link to an id that no heading carries fails the build rather than becoming a
 * dead link on the wiki. `figureUrl(id)` returns the image address for a figure.
 */
export function toWiki(markdown, { pageId, sourceDir, pages, figureUrl, repoUrl = REPO_URL }) {
  const lines = stripComments(parseMetadata(markdown).rest).split("\n");
  const out = [];
  let titleDropped = false;
  let inFence = false;
  let callout = null; // { kind, title, lines }

  const rewriteLinks = (line) =>
    line.replace(/\]\(([^)\s]+)\)/g, (whole, href) => {
      if (/^(https?:|mailto:)/.test(href)) return whole;
      if (href.startsWith("#")) {
        const id = href.slice(1);
        const own = pages.get(pageId);
        const gh = own?.anchors.get(id);
        if (!gh) throw new Error(`${pageId}: link "${href}" names no heading on this page`);
        return `](#${gh})`;
      }
      const parsed = /^([./A-Za-z0-9_-]+\.md)(#[a-z0-9-]+)?$/.exec(href);
      if (!parsed) return whole;
      const [, path, anchor] = parsed;
      const target = resolve(sourceDir, path);
      const entry = [...pages.values()].find((p) => p.path === target);
      if (!entry) {
        // A doc outside the corpus stays readable: it lives in the repository.
        const rel = target.startsWith(REPO) ? target.slice(REPO.length + 1) : null;
        return rel ? `](${repoUrl}/blob/main/${rel}${anchor ?? ""})` : whole;
      }
      if (!anchor) return `](${entry.name})`;
      const gh = entry.anchors.get(anchor.slice(1));
      if (!gh) throw new Error(`${pageId}: link "${href}" names no heading on ${entry.id}`);
      return `](${entry.name}#${gh})`;
    });

  const flushCallout = () => {
    if (!callout) return;
    // Blank lines at either end would print as empty quoted lines; inside, they stay as ">".
    const body = [...callout.lines];
    while (body.length && !body[0].trim()) body.shift();
    while (body.length && !body[body.length - 1].trim()) body.pop();
    out.push(`> [!${ALERT[callout.kind]}]`);
    if (callout.title) out.push(`> **${callout.title}**`, ...(body.length ? [">"] : []));
    for (const l of body) out.push(l ? `> ${l}` : ">");
    out.push("");
    callout = null;
  };

  for (const raw of lines) {
    if (/^```/.test(raw)) {
      inFence = !inFence;
      (callout ? callout.lines : out).push(raw);
      continue;
    }
    if (inFence) {
      (callout ? callout.lines : out).push(raw);
      continue;
    }
    // The title becomes the page's name; the wiki prints it above the page itself.
    if (!titleDropped && /^#\s+/.test(raw)) {
      titleDropped = true;
      continue;
    }
    const figure = /^:::\s*figure\s+([a-z0-9-]+)\s*$/.exec(raw);
    if (figure) {
      flushCallout();
      out.push(`![${figure[1].replace(/-/g, " ")}](${figureUrl(figure[1])})`, "");
      continue;
    }
    const open = /^:::\s*(note|warn|key)?\s*(.*)$/.exec(raw);
    if (open && !callout && raw.trim() !== ":::") {
      callout = { kind: open[1] ?? "note", title: open[2].trim(), lines: [] };
      continue;
    }
    if (raw.trim() === ":::" && callout) {
      flushCallout();
      continue;
    }
    // Headings: the explicit id goes; GitHub makes its own from the text.
    const line = rewriteLinks(raw.replace(/^(#{1,6}\s+.*?)\s*\{#[a-z0-9-]+\}\s*$/, "$1"));
    (callout ? callout.lines : out).push(line);
  }
  if (callout) throw new Error(`${pageId}: a callout is never closed`);
  return (
    out
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim() + "\n"
  );
}

// ── the corpus ──────────────────────────────────────────────────────────────

function corpus() {
  const catalogue = JSON.parse(readFileSync(CATALOGUE, "utf8"));
  const sources = [
    ...readdirSync(SOURCE_DIR)
      .filter((f) => f.endsWith(".md"))
      .map((f) => ({ id: basename(f, ".md"), dir: SOURCE_DIR, file: f })),
    ...INGESTED,
  ];
  const pages = new Map();
  for (const src of sources) {
    const path = join(src.dir, src.file);
    const markdown = readFileSync(path, "utf8");
    const { title, anchors } = headingIndex(markdown);
    const entry = catalogue.pages.find((p) => p.id === src.id);
    pages.set(src.id, {
      id: src.id,
      path,
      dir: src.dir,
      markdown,
      title,
      name: pageName(title),
      anchors,
      group: entry?.group ?? "system",
      order: entry?.order ?? 999,
      summary: entry?.summary ?? "",
    });
  }
  return { pages, groups: catalogue.groups };
}

// ── the figures ─────────────────────────────────────────────────────────────

/**
 * The drawings, rendered from the components the app draws them with. Vite compiles the TSX
 * (it is already a dependency; nothing new), `react-dom/server` turns each into static markup,
 * and the colours resolve through the fallbacks every figure carries — `rgb(var(--c-…, r g b))`
 * — so the SVG stands on its own, in the light palette.
 */
async function renderFigures(outDir) {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({
    root: FRONTEND,
    configFile: false,
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null },
    resolve: { alias: { "@": join(FRONTEND, "src") } },
    /* NO DEPENDENCY OPTIMIZER. `ssrLoadModule` never reads its bundle, but a dev server starts it
       anyway: it scans every `.html` under the frontend and bundles what they import with
       rolldown. Measured 16 October 2026: 1194 MiB and 5.0 s with it, 231 MiB and 1.4 s without,
       the same pages and figures byte for byte. The test runs this script as a child beside
       the vitest workers, and that gigabyte took a CI slot's 3493 MiB cgroup over (#2431). */
    optimizeDeps: { noDiscovery: true },
  });
  try {
    const mod = await server.ssrLoadModule("/src/components/help/figures/index.ts");
    const registry = mod.FIGURES;
    mkdirSync(join(outDir, "figures"), { recursive: true });
    const ids = [];
    for (const [id, Component] of Object.entries(registry)) {
      let svg = renderToStaticMarkup(createElement(Component));
      if (!svg.startsWith("<svg")) throw new Error(`figure ${id} does not render an <svg> root`);
      svg = svg.replace(/^<svg/, '<svg xmlns="http://www.w3.org/2000/svg"');
      writeFileSync(join(outDir, "figures", `${id}.svg`), svg + "\n");
      ids.push(id);
    }
    return ids;
  } finally {
    await server.close();
  }
}

// ── the index pages ─────────────────────────────────────────────────────────

function indexPages(pages, groups) {
  const byGroup = (gid) =>
    [...pages.values()].filter((p) => p.group === gid).sort((a, b) => a.order - b.order);
  const home = [
    "# Balance help",
    "",
    "The same help the app shows under **Help**, page for page. Every page names where the figure it explains comes from; nothing here is written from memory.",
    "",
  ];
  const sidebar = ["**[Home](Home)**", ""];
  for (const g of groups) {
    const members = byGroup(g.id);
    if (!members.length) continue;
    home.push(`## ${g.label}`, "", `_${g.line}_`, "");
    sidebar.push(`**${g.label}**`, "");
    for (const p of members) {
      home.push(`- **[${p.title}](${p.name})** — ${p.summary}`);
      sidebar.push(`- [${p.title}](${p.name})`);
    }
    home.push("");
    sidebar.push("");
  }
  const footer = [
    `Generated from [\`docs/help\`](${REPO_URL}/tree/main/docs/help) on every merge to \`main\` — edit the source there, not this wiki. The app shows the same pages under **Help**.`,
    "",
  ];
  return { home: home.join("\n"), sidebar: sidebar.join("\n"), footer: footer.join("\n") };
}

// ── main ────────────────────────────────────────────────────────────────────

export async function generate(outDir) {
  const { pages, groups } = corpus();
  rmSync(outDir, { recursive: true, force: true });
  mkdirSync(outDir, { recursive: true });
  const figures = await renderFigures(outDir);
  const figureUrl = (id) => {
    if (!figures.includes(id)) throw new Error(`figure "${id}" is not in components/help/figures`);
    return `${WIKI_RAW}/figures/${id}.svg`;
  };
  let written = 0;
  for (const page of pages.values()) {
    const body = toWiki(page.markdown, { pageId: page.id, sourceDir: page.dir, pages, figureUrl });
    writeFileSync(join(outDir, `${page.name}.md`), body);
    written += 1;
  }
  const { home, sidebar, footer } = indexPages(pages, groups);
  writeFileSync(join(outDir, "Home.md"), home);
  writeFileSync(join(outDir, "_Sidebar.md"), sidebar);
  writeFileSync(join(outDir, "_Footer.md"), footer);
  return { pages: written, figures: figures.length };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const outDir = process.argv[2];
  if (!outDir) {
    console.error("usage: node scripts/gen-help-wiki.mjs <out-dir>");
    process.exit(2);
  }
  if (!existsSync(SOURCE_DIR)) {
    console.error(`[help-wiki] ${SOURCE_DIR} does not exist`);
    process.exit(1);
  }
  const { pages, figures } = await generate(resolve(outDir));
  console.log(`[help-wiki] wrote ${pages} page(s) and ${figures} figure(s) to ${resolve(outDir)}`);
}
