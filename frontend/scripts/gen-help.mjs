#!/usr/bin/env node
/**
 * Turn `docs/help/*.md` into the module the in-app help renders from.
 *
 * ONE SOURCE, MECHANICALLY. The help lives in the repo as markdown so it can be reviewed in a
 * diff, and it renders in the app so a reader never has to leave the box to read it. Those are
 * the same bytes, not a copy kept in step by discipline: this script is the only writer of
 * `src/lib/help/content.json`, and `--check` fails the build when the checked-in file is not what
 * a fresh generation produces. Without that mode "one source" is an agreement, and agreements
 * drift — which is the whole reason the help system exists.
 *
 * WHY A GENERATOR AND NOT A MARKDOWN IMPORT. Nothing in this build registers a `.md` loader, so
 * `import page from "./credit-cards.md"` fails at build time. JSON does work, and is already how
 * the 22 locale dictionaries reach the bundle. Generating JSON therefore costs no dependency, no
 * webpack config and no build-time AST pipeline — which matters on a host whose Node heap is
 * capped at 1536 MB during the frontend build.
 *
 * WHY A HAND-WRITTEN PARSER. The subset below is deliberately small: it is what the help pages
 * are allowed to use, so a page cannot quietly acquire a construct the renderer does not draw.
 * Anything unrecognised becomes a paragraph rather than being dropped, so a mistake shows up as
 * plain text on the page instead of as silence.
 *
 * THE SUBSET
 *   # Title              the page title (exactly one, first line of content)
 *   ## / ### heading     sections; each gets a slug id so a link can point at it
 *   ## Title {#anchor}   an explicit, stable id — for sections other code links AT
 *   paragraph            **bold** *italic* `code` [text](href)
 *   - / 1.               lists (a list is flat: nesting is not in the subset)
 *   > quote              used for text the APP itself shows, quoted verbatim
 *   | a | b |            tables
 *   :::note Title        callout; variants: note (default), warn, key
 *   ...
 *   :::
 *   :::figure <id>       a drawing, one line, no closing fence. The id must be a key of
 *                        `components/help/figures/index.ts`; an unknown one fails this build
 *                        rather than rendering a blank space.
 *
 * INGESTED PAGES. A doc that already exists elsewhere under `docs/` can join the corpus without
 * being copied: `INGESTED` names the file and supplies the metadata a help page would carry in its
 * own comment. The bytes stay where they are, so the page in the app is the same file the repo
 * ships and there is nothing to keep in step. It is read, not rewritten — a doc that is itself
 * generated (`configuration.md` comes out of `gen_env_example.py`) would lose any edit made here.
 *
 * METADATA sits in an HTML comment at the top, because no file under `docs/` uses YAML
 * front-matter and adding a second convention to the doc tree is worse than a comment:
 *
 *   <!-- help
 *   group: accounts
 *   order: 20
 *   summary: One sentence, shown on the index card.
 *   keywords: card, credit card, settlement
 *   -->
 *
 * Usage:
 *   node frontend/scripts/gen-help.mjs            # write src/lib/help/{catalogue,content,figure-definitions}.json
 *   node frontend/scripts/gen-help.mjs --check    # fail if the checked-in file is stale
 */

import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { basename, dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
/* A TEST POINTS THIS AT A TEMPORARY TREE (`gen-help.test.mjs`), so what it runs is this file and
   not a copy of its rules; nothing else sets it. `RAW_ERROR_ROOT` is the same seam in
   `check-raw-error-text.mjs`. */
const REPO = process.env.GEN_HELP_REPO || resolve(HERE, "..", "..");
const SOURCE_DIR = join(REPO, "docs", "help");
const HELP_LIB = join(REPO, "frontend", "src", "lib", "help");

/**
 * The drawings this corpus is allowed to name, read off the registry that actually renders them.
 *
 * READ AS TEXT, not imported: this is a .mjs build script and the registry is TSX, so there is no
 * loader for it here. A regex over one `Record` literal is a weaker instrument than an import and
 * it is the honest one — it can only ever be wrong in the direction of refusing a real drawing,
 * which fails loudly, not of accepting a missing one, which would not.
 */
const FIGURE_REGISTRY = join(REPO, "frontend", "src", "components", "help", "figures", "index.ts");
const KNOWN_FIGURES = new Set(
  existsSync(FIGURE_REGISTRY)
    ? [...readFileSync(FIGURE_REGISTRY, "utf8").matchAll(/^\s*"([a-z0-9-]+)":/gm)].map((m) => m[1])
    : [],
);

/**
 * TWO FILES, AND THE SPLIT IS A MEASUREMENT, not tidiness.
 *
 * The command palette lists every help page and lives in the root layout, so whatever it imports
 * is downloaded on the dashboard, on Settings, on every route. It needs a title, a summary and
 * some keywords per page — it does not need the parsed body. When `configuration.md` joined the
 * corpus, the single `content.json` grew from 56 KB to 130 KB minified and all of it landed in
 * the layout's chunk: a 102-row table of environment variables shipped to somebody opening the
 * dashboard.
 *
 * So the catalogue (what a list needs) and the bodies (what an article needs) are generated apart.
 * The catalogue is roughly a kilobyte and rides along everywhere; the bodies are imported only by
 * the help screen and load with the route that draws them.
 */
const CATALOGUE_FILE = join(HELP_LIB, "catalogue.json");
const CONTENT_FILE = join(HELP_LIB, "content.json");
/**
 * A THIRD FILE, FOR THE SAME REASON (#1378). The glossary's figure definitions are read by the
 * panel behind a dashboard figure, and that panel sits on seven dashboard cards. They rode in
 * `content.json`, so a card that wanted eighteen sentences imported every article of the help
 * with them. They are written apart now, and `figure-definitions.ts` is the one module that reads
 * them.
 */
const FIGURE_DEFINITIONS_FILE = join(HELP_LIB, "figure-definitions.json");
const EN_MESSAGES = join(REPO, "frontend", "src", "lib", "i18n", "messages", "en.json");

/**
 * Docs that live elsewhere in the tree and are read into the help as they are.
 *
 * WHY NOT COPY THEM INTO `docs/help/`. `configuration.md` is written by
 * `backend/scripts/gen_env_example.py` from `backend/app/core/config.py`, and the release
 * preflight fails when it goes stale. A copy would be a third spelling of the same table, and the
 * one that drifts silently. So the generator reads the generated file — the defaults an installer
 * can see in the app are the defaults the code actually has.
 *
 * The metadata a help page keeps in its own `<!-- help -->` comment is supplied here instead,
 * because the ingested file must stay editable only by whatever writes it.
 */
const INGESTED = [
  {
    id: "configuration",
    dir: join(REPO, "docs", "self-hosting"),
    file: "configuration.md",
    group: "system",
    order: 10,
    summary:
      "Every setting in backend/.env — what it does, what it defaults to, and which ones are managed in the app instead.",
    keywords:
      "configuration, env, settings, environment variable, default, restart, secret, port, timezone, backup, .env",
  },
];

/**
 * The languages a help page can be written in besides English (#496), each a folder under
 * `docs/help/`: `docs/help/de/getting-started.md` is `getting-started` in German.
 *
 * AN OVERLAY, NOT A SECOND CORPUS, and the difference is a measurement. `content.json` is ~1.9 MB
 * as written and every visit to the help loads it. A German corpus that repeated every page nobody
 * has translated yet would be that size again, in English, to say nothing new. So the file written
 * per language (`content.<locale>.json`) holds the translated pages and nothing else, and
 * `lib/help/index.ts` falls back to the English page, page by page. It is loaded only by a reader
 * in that language, the way a locale dictionary is, so `content.json` and an English reader's
 * download stay exactly what they were.
 *
 * A TRANSLATION IS THE SAME PAGE. Its group and order are the English page's, whatever its own
 * comment says, and a file with no English page beside it is refused: the app reaches a page by
 * its English id and by nothing else. Its title, summary, keywords and body are its own. Its
 * heading ids must be the English page's (`## Titel {#english-id}`), because a link into the help
 * names an anchor and not a language — `scripts/check_help_links.py` holds that. A link out of it
 * is written to the English file (`../balances.md`), which the offline link check can always
 * resolve; a translated sibling (`balances.md`, when `de/balances.md` exists) is the same page.
 */
const TRANSLATED = ["de"];
const HELP_DIRS = [SOURCE_DIR, ...TRANSLATED.map((locale) => join(SOURCE_DIR, locale))];

/**
 * The page being parsed right now.
 *
 * A MODULE-LEVEL VALUE, and it earns the ugliness: `resolveHref` is called from inside
 * `parseInline`, four call sites deep, and the only thing it needs from its caller is which
 * directory the link is relative to. Threading a context object through every span parser to
 * carry one string would be worse to read than a variable this file sets in exactly one place.
 * The generator is synchronous and parses one page at a time, so there is nothing to interleave.
 */
let CURRENT = { dir: SOURCE_DIR, file: "" };

/**
 * Every `page.md#anchor` link seen while parsing, checked once every page has been read.
 *
 * NOT CHECKED IN `resolveHref`, because it cannot be: the anchor names a heading on ANOTHER page,
 * and that page may not have been parsed yet. So the links are collected and the check runs after
 * the corpus is built.
 *
 * WHY IT MATTERS MORE THAN IT LOOKS. `resolveHref` throws on a missing FILE, which reads as if
 * links are checked — but the anchor was appended to the URL untouched, so
 * `[…](glossary.md#envelope)` with no such heading built green and landed the reader at the top
 * of the page with their question unanswered. A page whose whole shape is anchors, which is what
 * a glossary is, would have rotted from the first rename.
 */
const ANCHOR_LINKS = [];

/**
 * The groups the index is built from, in the order they are shown.
 *
 * FOUR, NOT FIVE, AND THE FIFTH WAS THE ODD ONE. `start` used to lead this list as the short path
 * for a fresh install. Her ruling of 22 August: five was not too many, it was UNLIKE — four groups
 * say what a page is ABOUT and the fifth said WHEN you read it, so every beginner's page had to
 * exist in two places at once. "Getting started" comes back on the index as a route of three
 * steps pointing at articles that live in the four subject groups, and a route is not a category.
 * A page naming a group that is not here is an error rather than a page that silently disappears
 * off the index.
 *
 * `line` IS THE QUESTION THE GROUP ANSWERS, and it replaced a subtitle that listed the group's
 * first two articles. A list of contents tells a reader what is inside; a question tells them
 * whether they are in the right place, which is the only thing they are deciding at that moment.
 * Same tile, same size — the words changed and nothing else did.
 */
const GROUPS = [
  {
    id: "accounts",
    label: "Accounts and balances",
    line: "What do I actually have, and why does that figure say what it says?",
  },
  {
    id: "transactions",
    label: "Transactions",
    line: "Where did the money go, and how does Balance decide what each row is?",
  },
  {
    id: "planning",
    label: "Budgets and planning",
    line: "What can I spend, and what is already spoken for?",
  },
  {
    id: "system",
    label: "Your data and this machine",
    line: "Where does all this live, who can see it, and what happens if the box dies?",
  },
];

// ── inline ──────────────────────────────────────────────────────────────────

/**
 * Turn a link between two help pages into the URL the app uses.
 *
 * ONE PAGE POINTS AT ANOTHER BY ITS FILENAME — `[…](property-and-debt.md)` — and this rewrites it
 * to `/help?p=property-and-debt`. Written that way on purpose: a relative link to a file that
 * exists is checked for free by the offline link check the docs workflow already runs over
 * `docs/**`, so renaming a page breaks CI instead of breaking a link in the app. An in-app URL
 * written literally would be invisible to that check, and lychee would try to resolve `/help` as
 * a file and fail.
 *
 * A missing target is an error here rather than a dead link at runtime.
 */
function resolveHref(href) {
  const parsed = /^([./A-Za-z0-9_-]+\.md)(#[a-z0-9-]+)?$/.exec(href);
  if (!parsed) {
    /* A `.md#…` LINK THAT DID NOT PARSE IS A DEAD LINK, not a foreign URL. Anchor ids are
       lowercase (`slug()` produces `[a-z0-9-]+`), so `glossary.md#Envelope` fails the pattern
       above, falls through as an unrecognised href, and renders as a literal link to a filename
       the browser cannot open. Naming it here costs one line and turns a silent dead link into a
       build error that says which character is wrong. */
    if (/\.md#/.test(href)) {
      throw new Error(
        `${CURRENT.file}: link "${href}" has an anchor that is not a heading id — ` +
          `ids are lowercase letters, digits and hyphens only`,
      );
    }
    return href;
  }
  const [, path, anchor] = parsed;

  /* RESOLVED AS A PATH, then looked up as a corpus member — not matched as a bare filename.
     The first version only understood `page.md` next to the page doing the linking, which meant
     a help page could not point at an INGESTED one at all: `configuration.md` lives under
     `docs/self-hosting/`, so `[…](configuration.md)` from `docs/help/` named a file that does not
     exist, and the generator refused it. Resolving the path first makes the two directions
     symmetric — whatever a link is written as, if it lands on a page in the corpus it becomes an
     in-app link, and if it lands somewhere else it does not. */
  const target = resolve(CURRENT.dir, path);

  const remember = (id) => {
    if (anchor) ANCHOR_LINKS.push({ from: CURRENT.file, page: id, anchor: anchor.slice(1) });
    return `/help?p=${id}${anchor ?? ""}`;
  };

  // A help page in any language: from `de/`, `../balances.md` is the English file and
  // `balances.md` a translated sibling, and both are the page `balances` in the app.
  if (HELP_DIRS.includes(dirname(target)) && existsSync(target)) {
    return remember(basename(target, ".md"));
  }
  const ingested = INGESTED.find((page) => resolve(page.dir, page.file) === target);
  if (ingested) {
    return remember(ingested.id);
  }

  /* A DOC THAT IS NOT IN THE CORPUS. `configuration.md` points at `expose.md`, a sibling under
     `docs/self-hosting/` that no help page ingests — so there is nothing in the app to navigate
     to. The path becomes literal text (see `parseInline`) rather than a link that would 404, or
     an external URL, which an install with no way out to the internet cannot open. */
  if (existsSync(target)) {
    return { literal: relative(REPO, target) };
  }
  throw new Error(
    `${CURRENT.file}: link points at ${path}, which resolves to ${relative(REPO, target)} and does not exist`,
  );
}

/**
 * Split one line of markdown into typed spans.
 *
 * Ordered longest-marker-first so `**` is claimed before `*`.
 *
 * ONE NESTING IS ALLOWED AND IT IS `code` INSIDE EMPHASIS. Everything else stays flat — a bold
 * link and a linked bold render the same, and supporting both means two ways to write one thing.
 * But **a `VARIABLE` in a bold lead-in** is ordinary prose, the ingested configuration reference
 * writes it twice, and treating it as literal put visible backticks on the page. The emphasis is
 * re-parsed and its code spans come out as their own spans: the code is set in the mono face and
 * the words around it stay bold, which is what the markdown means. It is not a `strong` wrapping
 * a `code`, because the span list is deliberately flat and a nested span type would have to be
 * drawn by the renderer as well.
 */
function emphasise(inner, tone) {
  if (!inner.includes("`")) return [{ t: tone, v: inner }];
  return parseInline(inner).map((span) => (span.t === "text" ? { t: tone, v: span.v } : span));
}

function parseInline(raw) {
  const spans = [];
  let text = "";
  const flush = () => {
    if (text) spans.push({ t: "text", v: text });
    text = "";
  };
  let i = 0;
  while (i < raw.length) {
    const rest = raw.slice(i);

    const link = /^\[([^\]]+)\]\(([^)\s]+)\)/.exec(rest);
    if (link) {
      flush();
      const target = resolveHref(link[2]);
      // A target that cannot be reached from inside the app is rendered as the path itself, in
      // code. It says what exists and where, and it does not offer a click that goes nowhere.
      spans.push(
        typeof target === "string"
          ? { t: "link", v: link[1], href: target }
          : { t: "code", v: target.literal },
      );
      i += link[0].length;
      continue;
    }
    // One or two backticks, closed by the same run — the doubled form is how markdown writes a
    // code span whose CONTENT holds a backtick, and the configuration reference uses it
    // (``Secure``). Matching only the single form left the outer pair as visible text.
    const code = /^(`{1,2})(.+?)\1/.exec(rest);
    if (code) {
      flush();
      spans.push({ t: "code", v: code[2] });
      i += code[0].length;
      continue;
    }
    const strong = /^\*\*([^*]+)\*\*/.exec(rest);
    if (strong) {
      flush();
      spans.push(...emphasise(strong[1], "strong"));
      i += strong[0].length;
      continue;
    }
    const em = /^\*([^*]+)\*/.exec(rest);
    if (em) {
      flush();
      spans.push(...emphasise(em[1], "em"));
      i += em[0].length;
      continue;
    }
    text += raw[i];
    i += 1;
  }
  flush();
  return spans;
}

const plainOf = (spans) => spans.map((s) => s.v).join("");

/** A heading's anchor. Stable across edits to the surrounding text, which a link needs. */
function slug(value) {
  return value
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

// ── blocks ──────────────────────────────────────────────────────────────────

const TABLE_DIVIDER = /^\|?[\s:|-]+\|[\s:|-]*$/;

const splitRow = (line) =>
  line
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((cell) => parseInline(cell.trim()));

/**
 * Parse a run of lines into blocks. Recursive only for callout bodies, which are the one nested
 * construct in the subset.
 */
function parseBlocks(lines, headings, ctx) {
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) {
      i += 1;
      continue;
    }

    /* figure — `:::figure <id>`, one line, no closing fence.
       BEFORE THE CALLOUT, and that ordering is the whole safety of it: the callout fence below
       matches `^:::\s*(note|warn|key)?\s*(.*)$`, so an unrecognised `:::figure x` does not fail —
       it silently becomes a note callout titled "figure x". Matched first, and matched strictly.
       The id must answer to a component in `components/help/figures/`; `FIGURES` there is the one
       list, and the check at the end of this file refuses an id that is not in it. */
    const figure = /^:::figure\s+([a-z0-9-]+)\s*$/.exec(line);
    if (figure) {
      blocks.push({ type: "figure", id: figure[1] });
      ctx.figures.add(figure[1]);
      i += 1;
      continue;
    }

    // callout — ::: note | warn | key, optional title on the fence
    const fence = /^:::\s*(note|warn|key)?\s*(.*)$/.exec(line);
    if (fence && line.startsWith(":::")) {
      const variant = fence[1] || "note";
      const title = fence[2].trim() || null;
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].startsWith(":::")) {
        body.push(lines[i]);
        i += 1;
      }
      i += 1; // closing fence
      blocks.push({
        type: "callout",
        variant,
        title,
        blocks: parseBlocks(body, headings, ctx),
      });
      continue;
    }

    /* heading, with an OPTIONAL explicit anchor: `## Title {#stable-id}`.
       WHY IT IS WORTH A SYNTAX. An id derived from the heading text moves when the wording moves,
       and some anchors are contracts: the errors page keys a section to each error code the
       backend can emit, and a screen links straight at it. Rewording a heading must not silently
       break the link an error message hands the reader. Written anchors are checked by the gate;
       an auto-slug stays the default everywhere it does not matter. */
    const heading = /^(#{2,4})\s+(.*?)(?:\s+\{#([a-z0-9-]+)\})?$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      const spans = parseInline(heading[2].trim());
      const text = plainOf(spans);
      const id = heading[3] ?? slug(text);
      /* `written` SEPARATES A PROMISE FROM A COINCIDENCE, and a gate needed it to exist.
         `check_help_surfaces.py` looks for anchors named `card-…` and `setting-…`. Two headings
         in this corpus auto-slug into that shape by accident — "Setting it up" and "Setting the
         settlement account" — and read to a prefix test as deliberate anchors naming settings
         sections that do not exist. An id somebody TYPED is a contract; one derived from prose is
         whatever the prose happens to say. Only emitted when true, so it costs nothing on the 152
         headings that do not have one. */
      headings.push(heading[3] ? { id, text, level, written: true } : { id, text, level });
      blocks.push({ type: "heading", level, id, text: spans });
      i += 1;
      continue;
    }

    // table — a header row followed by a divider row
    if (line.trim().startsWith("|") && TABLE_DIVIDER.test(lines[i + 1] ?? "")) {
      const head = splitRow(line.trim());
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(splitRow(lines[i].trim()));
        i += 1;
      }
      blocks.push({ type: "table", head, rows });
      continue;
    }

    // quote — consecutive `> ` lines are one quote
    if (line.startsWith(">")) {
      const parts = [];
      while (i < lines.length && lines[i].startsWith(">")) {
        parts.push(lines[i].replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push({ type: "quote", text: parseInline(parts.join(" ").trim()) });
      continue;
    }

    // list — bullets or numbers, flat
    const bullet = /^[-*]\s+(.*)$/.exec(line);
    const numbered = /^\d+\.\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      const ordered = Boolean(numbered);
      const items = [];
      while (i < lines.length) {
        const m = ordered ? /^\d+\.\s+(.*)$/.exec(lines[i]) : /^[-*]\s+(.*)$/.exec(lines[i]);
        if (!m) break;
        // A continuation line is indented; fold it into the item it belongs to.
        let value = m[1];
        i += 1;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i])) {
          value += ` ${lines[i].trim()}`;
          i += 1;
        }
        items.push(parseInline(value));
      }
      blocks.push({ type: "list", ordered, items });
      continue;
    }

    // paragraph — everything else, joined until a blank line
    const parts = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{2,4}\s|[-*]\s|\d+\.\s|>|\||:::)/.test(lines[i])
    ) {
      parts.push(lines[i].trim());
      i += 1;
    }
    const spans = parseInline(parts.join(" "));
    // The first paragraph of a page is its lede and is set larger; the flag lives here so the
    // renderer does not have to know it is looking at the first block.
    const lede = !ctx.ledeTaken;
    if (lede) ctx.ledeTaken = true;
    blocks.push({ type: "paragraph", lede, text: spans });
  }

  return blocks;
}

// ── page ────────────────────────────────────────────────────────────────────

function parseMetadata(body) {
  const match = /^<!--\s*help\s*([\s\S]*?)-->/.exec(body.trimStart());
  if (!match) return { meta: {}, rest: body };
  const meta = {};
  for (const line of match[1].split("\n")) {
    const kv = /^\s*([a-z]+)\s*:\s*(.*)$/.exec(line);
    if (kv) meta[kv[1]] = kv[2].trim();
  }
  return { meta, rest: body.trimStart().slice(match[0].length) };
}

function parsePage({ id, dir, file, ...overrides }) {
  // The directory of the FILE, which is not always `dir`: a translation is `de/<page>.md` under
  // `docs/help/`, and its links are relative to where it sits.
  CURRENT = { dir: dirname(join(dir, file)), file };
  const source = readFileSync(join(dir, file), "utf8");
  const parsed = parseMetadata(source);
  const meta = { ...parsed.meta, ...overrides };

  // Any OTHER html comment is a note to whoever maintains the file — `configuration.md` opens with
  // the marker its generator writes. It has no rendered meaning in markdown, and the parser's
  // "anything unrecognised becomes a paragraph" rule would otherwise print it on the page.
  //
  // TO A FIXPOINT, NOT ONE PASS. A single `.replace()` of a multi-character token can leave that
  // token behind by stitching the halves either side of what it removed: `<!-<!-- -->->` becomes
  // `<!-->` on the first pass. CodeQL flags exactly this shape and it is right to. Nothing in this
  // corpus can currently reach a renderer as HTML — every span is drawn as text, and there is no
  // `dangerouslySetInnerHTML` anywhere in the help — so the impact today is nil; the loop costs
  // three lines, which is cheaper than an argument about how safe it happens to be right now.
  let rest = parsed.rest;
  for (let previous = null; rest !== previous;) {
    previous = rest;
    rest = rest.replace(/<!--[\s\S]*?-->/g, "");
  }

  const lines = rest.split("\n");
  const titleIndex = lines.findIndex((l) => /^#\s+/.test(l));
  if (titleIndex === -1) throw new Error(`${file}: no "# Title" line`);
  const title = lines[titleIndex].replace(/^#\s+/, "").trim();

  const group = meta.group ?? "system";
  if (!GROUPS.some((g) => g.id === group)) {
    throw new Error(
      `${file}: group "${group}" is not one of ${GROUPS.map((g) => g.id).join(", ")}`,
    );
  }

  const headings = [];
  const figures = new Set();
  const blocks = parseBlocks(lines.slice(titleIndex + 1), headings, { ledeTaken: false, figures });

  /* A NAMED DRAWING THAT NOBODY DRAWS IS A BLANK SPACE, and a blank space is exactly the kind of
     defect nothing reports. The registry in `components/help/figures/index.ts` is the one list of
     what exists; read as text rather than imported, because this is a .mjs build script and that
     file is TSX. A typo in a `:::figure` line fails the build here, next to the line that caused
     it, instead of rendering nothing three layers away. */
  for (const wanted of figures) {
    if (!KNOWN_FIGURES.has(wanted)) {
      throw new Error(
        `${file}: ":::figure ${wanted}" names no drawing. Known: ${[...KNOWN_FIGURES].join(", ") || "(none)"}`,
      );
    }
  }

  // What the search box matches against. Built here so the client does no indexing work and the
  // matched text is exactly the text that shipped.
  const plain = [
    title,
    meta.summary ?? "",
    meta.keywords ?? "",
    ...headings.map((h) => h.text),
    ...blocks.flatMap(function collect(b) {
      if (b.type === "paragraph" || b.type === "quote") return [plainOf(b.text)];
      if (b.type === "heading") return [plainOf(b.text)];
      if (b.type === "list") return b.items.map(plainOf);
      if (b.type === "callout") return [b.title ?? "", ...b.blocks.flatMap(collect)];
      if (b.type === "table")
        return [...b.head.map(plainOf), ...b.rows.flatMap((r) => r.map(plainOf))];
      /* A FIGURE CONTRIBUTES NOTHING TO SEARCH, deliberately. Its words live in the component and
         the generator cannot read them; folding the id in instead ("the-card-settlement") would
         index a filename rather than a sentence. Every drawing stands beside prose that already
         says what it says, and that prose IS indexed — a reader searching "settlement" finds the
         credit-card page through its text. If a drawing ever carries a word the page does not,
         that is a fault in the page. */
      return [];
    }),
  ]
    .join(" ")
    .toLowerCase();

  return {
    id,
    title,
    group,
    order: Number(meta.order ?? 999),
    summary: meta.summary ?? "",
    keywords: meta.keywords ?? "",
    headings,
    blocks,
    plain,
  };
}

// ── main ────────────────────────────────────────────────────────────────────

const sources = [
  ...readdirSync(SOURCE_DIR)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((file) => ({ id: file.replace(/\.md$/, ""), dir: SOURCE_DIR, file })),
  ...INGESTED,
];

const pages = sources
  .map(parsePage)
  .sort((a, b) => a.order - b.order || a.title.localeCompare(b.title));

/* THE TRANSLATIONS, parsed after the corpus they overlay and BEFORE the anchor check below, so a
   link out of a translated page is held to the same headings as a link out of an English one. */
const translations = TRANSLATED.map((locale) => {
  const dir = join(SOURCE_DIR, locale);
  const files = existsSync(dir)
    ? readdirSync(dir)
        .filter((f) => f.endsWith(".md"))
        .sort()
    : [];
  return {
    locale,
    pages: files.map((file) => {
      const id = file.replace(/\.md$/, "");
      const english = pages.find((page) => page.id === id);
      if (!english) {
        throw new Error(
          `${locale}/${file}: no English page "${id}" — a translation is reached through its English page's id`,
        );
      }
      const { title, summary, keywords, headings, blocks, plain } = parsePage({
        id,
        dir: SOURCE_DIR,
        file: `${locale}/${file}`,
        group: english.group,
        order: english.order,
      });
      return { id, title, summary, keywords, headings, blocks, plain };
    }),
  };
});
const translatedNote = translations
  .map(({ locale, pages: translated }) => `${locale}: ${translated.length}`)
  .join(", ");

/* EVERY `#anchor` MUST NAME A HEADING THAT EXISTS. See `ANCHOR_LINKS` for why this runs here and
   not at the link itself. Reported all at once rather than one throw at a time: a rename breaks
   every link that pointed at the old id, and fixing them one build at a time is how somebody
   gives up and deletes the anchors instead. */
const anchorErrors = ANCHOR_LINKS.flatMap((link) => {
  const target = pages.find((page) => page.id === link.page);
  const ids = (target?.headings ?? []).map((heading) => heading.id);
  if (ids.includes(link.anchor)) return [];
  /* Ranked by how much of the id the two share from the front, because the two ways an anchor
     goes wrong both preserve a prefix: a heading reworded at the end, and a typo. Substring
     matching alone found nothing for `#sync-provider-eror` — one missing letter and neither
     string contains the other, which is exactly when a reader most needs the list. */
  const shared = (id) => {
    let i = 0;
    while (i < id.length && i < link.anchor.length && id[i] === link.anchor[i]) i += 1;
    return i;
  };
  const near = ids
    .filter((id) => shared(id) >= 3 || id.includes(link.anchor) || link.anchor.includes(id))
    .sort((a, b) => shared(b) - shared(a))
    .slice(0, 3);
  return [
    `  ${link.from}: #${link.anchor} is not a heading on "${link.page}"` +
      (near.length
        ? `\n      did you mean: ${near.map((id) => `#${id}`).join(", ")}`
        : `\n      "${link.page}" has no headings with ids` +
          (ids.length ? `: ${ids.map((id) => `#${id}`).join(", ")}` : "")),
  ];
});
if (anchorErrors.length) {
  console.error(
    `gen-help: ${anchorErrors.length} link(s) point at an anchor that does not exist:\n` +
      `${anchorErrors.join("\n")}\n\n` +
      `A heading gets an id from its own words, so rewording one moves it. Give a heading a\n` +
      `stable id with "## Title {#id}" when other pages point at it.`,
  );
  process.exit(1);
}

// Named so a reader of either generated file knows it is not hand-editable.
const GENERATED_BY = "frontend/scripts/gen-help.mjs";

/* THE ERROR ANCHORS RIDE IN THE CATALOGUE, not in the bodies.
   Any surface showing an error may want to ask "is this code documented?" — and those surfaces
   are everywhere, including the root layout. Asking that question must not pull the whole corpus
   into their chunk, which is the split this file exists to keep. Seven short strings do not.
   `scripts/check_help_ids.py` holds the other end: it fails the build when a code the backend can
   raise has no anchor here, and when an anchor here names a code nobody raises. */
const errorAnchors = (pages.find((page) => page.id === "errors")?.headings ?? [])
  .map((heading) => heading.id)
  .filter((id) => id.startsWith("sync-"))
  .sort();

const catalogue = {
  generatedBy: GENERATED_BY,
  groups: GROUPS,
  errorAnchors,
  pages: pages.map(({ id, title, group, order, summary, keywords }) => ({
    id,
    title,
    group,
    order,
    summary,
    keywords,
  })),
};

/**
 * The glossary's `fig:` markers, as a map a screen can read.
 *
 * WHY THIS EXISTS. Twenty figures carry a computation trace the reader could open, and the sentence
 * that says what each one MEANS lives in the glossary, tied to it by `fig: <id>` inside the
 * entry's `<!-- src: … -->` comment. That comment is stripped before the page is rendered — rightly,
 * it is a note to whoever maintains the file — so the join existed in the repository and nowhere a
 * screen could reach it.
 *
 * Emitted from the glossary rather than hand-kept beside the cards: `check_glossary_sources.py`
 * already watches these markers against the code they name, so one list stays measured. A second
 * copy in a component would be a list nothing checks.
 *
 * READ BEFORE THE COMMENTS ARE STRIPPED, from the file itself, because by the time a page is built
 * the marker is gone.
 */
function glossaryFigures() {
  const source = readFileSync(join(SOURCE_DIR, "glossary.md"), "utf8");
  const entry =
    /^###\s+(?<term>.+?)\s*\{#(?<anchor>[^}]+)\}\s*\n<!--(?<meta>[\s\S]*?)-->\s*\n+(?<body>[^\n]+)/gm;
  const figures = {};
  for (const match of source.matchAll(entry)) {
    const { term, anchor, meta, body } = match.groups;
    const fig = /\bfig:\s*([\w.]+)/.exec(meta);
    if (!fig) continue;
    // The entry ends in a pointer to the page that explains it in full: "… → [Title](page.md)".
    const pointer = /→\s*\[[^\]]*\]\(([^)#]+)\.md[^)]*\)\s*$/.exec(body);
    figures[fig[1]] = {
      term,
      anchor,
      definition: body.replace(/\s*→.*$/, "").trim(),
      page: pointer ? pointer[1] : "glossary",
    };
  }
  return figures;
}

const content = {
  generatedBy: GENERATED_BY,
  pages: pages.map(({ id, headings, blocks, plain }) => ({ id, headings, blocks, plain })),
};

const figureDefinitions = {
  generatedBy: GENERATED_BY,
  figures: glossaryFigures(),
};

/**
 * The English a reader sees for a figure, written into `en.json` from the glossary.
 *
 * WHY THE GENERATOR OWNS THESE KEYS. The panel behind a figure has to speak the reader's language —
 * the maintainer's rule, and the panel was English while everything around it was not. The sentence
 * itself lives in the glossary and must keep living there: `check_glossary_sources.py` watches those
 * entries against the code they describe, and a second hand-kept copy beside the cards would be a
 * copy nothing checks and everything drifts from.
 *
 * So the English is GENERATED here and the other twenty-one languages come from the ordinary
 * translate route, which is where every other string in this app gets its translations. Dutch stays
 * hand-written, as it is everywhere else.
 *
 * MERGED, NEVER REPLACED. `en.json` is hand-maintained for ~3400 other keys; this touches exactly
 * the `figures.def` subtree and leaves the file byte-identical elsewhere — which is why it goes
 * through the same `--check` as the other generated files rather than being written blind.
 */
function englishFigureStrings(figures) {
  const current = JSON.parse(readFileSync(EN_MESSAGES, "utf8"));
  const def = {};
  for (const [spec, entry] of Object.entries(figures)) {
    /* A spec version carries a dot and i18n keys nest on dots, so `net_worth.v1` would become a
       `v1` inside a `net_worth` — a shape the parity checks would read as two keys. */
    def[spec.replace(/\./g, "_")] = { term: entry.term, definition: entry.definition };
  }
  current.figures = { ...(current.figures ?? {}), def };
  return `${JSON.stringify(current, null, 2)}\n`;
}

const outputs = [
  { file: CATALOGUE_FILE, name: "catalogue.json", next: `${JSON.stringify(catalogue, null, 2)}\n` },
  { file: CONTENT_FILE, name: "content.json", next: `${JSON.stringify(content, null, 2)}\n` },
  {
    file: FIGURE_DEFINITIONS_FILE,
    name: "figure-definitions.json",
    next: `${JSON.stringify(figureDefinitions, null, 2)}\n`,
  },
  {
    file: EN_MESSAGES,
    name: "i18n/en.json (figures.def)",
    next: englishFigureStrings(figureDefinitions.figures),
  },
  /* One overlay per language, holding the translated pages and nothing else — see `TRANSLATED`. */
  ...translations.map(({ locale, pages: translated }) => ({
    file: join(HELP_LIB, `content.${locale}.json`),
    name: `content.${locale}.json`,
    next: `${JSON.stringify({ generatedBy: GENERATED_BY, locale, pages: translated }, null, 2)}\n`,
  })),
];

if (process.argv.includes("--check")) {
  for (const { file, name, next } of outputs) {
    let current = "";
    try {
      current = readFileSync(file, "utf8");
    } catch {
      current = "";
    }
    if (current !== next) {
      console.error(
        `[help] src/lib/help/${name} is stale — run \`npm run help:gen\` in frontend/ and commit the result.`,
      );
      process.exit(1);
    }
  }
  console.log(
    `[help] catalogue.json + content.json + figure-definitions.json match ${pages.length} page(s) (${INGESTED.length} ingested from elsewhere in docs/); translated pages — ${translatedNote}`,
  );
  process.exit(0);
}

for (const { file, next } of outputs) {
  writeFileSync(file, next);
}
console.log(
  `[help] wrote ${pages.length} page(s) to src/lib/help/{catalogue,content,figure-definitions}.json (${INGESTED.length} ingested); translated pages — ${translatedNote}`,
);
