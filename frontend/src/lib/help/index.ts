/**
 * The in-app help corpus, as the app sees it.
 *
 * The JSON beside this file is GENERATED from `docs/help/*.md` by `frontend/scripts/gen-help.mjs`
 * and must never be hand-edited — `npm run help:check` fails the build when it does not match a
 * fresh generation. Importing JSON is how the 22 locale dictionaries already reach the bundle, so
 * the help ships inside the build: no fetch, nothing to block, and it works with the machine
 * offline. That is a requirement rather than a nicety on a self-hosted, privacy-first app.
 *
 * THIS MODULE CARRIES THE BODIES, so importing it downloads the whole corpus. Only the help route
 * should. A surface that just LISTS the pages — the command palette does, from the root layout —
 * imports `./catalogue` instead, which is a kilobyte and holds no article text. What a figure
 * on the dashboard means is in `./figure-definitions`, for the same reason (#1378).
 *
 * The corpus is written in ENGLISH and deliberately does not live in `lib/i18n/messages/`. Putting
 * it there would make `i18n:check` demand a non-null value in all 22 files for every sentence of
 * help, which means either machine-translating the whole corpus or filling 21 files with copied
 * English. A page is translated instead as a whole file, by hand, one page at a time
 * (`docs/help/<locale>/<page>.md`, #496), and reaches its reader through `loadHelpTranslation`
 * below. Every page without one stays English.
 */

import bodies from "./content.json";
import { rankHelp } from "./search";
import { HELP_CATALOGUE, selfHostOnlyPage, type HelpEntry } from "./catalogue";
import { HOSTED_WORDING, type HostedRewording } from "./hosted-wording";
import { SOURCE_LOCALE, type Locale } from "@/lib/i18n/locales";

export { HELP_GROUPS } from "./catalogue";

export type HelpSpan =
  | { t: "text"; v: string }
  | { t: "strong"; v: string }
  | { t: "em"; v: string }
  | { t: "code"; v: string }
  | { t: "link"; v: string; href: string };

export type HelpBlock =
  | { type: "heading"; level: number; id: string; text: HelpSpan[] }
  | { type: "paragraph"; lede: boolean; text: HelpSpan[] }
  | { type: "list"; ordered: boolean; items: HelpSpan[][] }
  | { type: "quote"; text: HelpSpan[] }
  | { type: "table"; head: HelpSpan[][]; rows: HelpSpan[][][] }
  /**
   * A drawing, named rather than carried. The SVG lives in a component
   * (`components/help/figures/`) and this block holds only which one — because the drawing has to
   * be INLINE to follow the theme (`var(--c-fig-…)` does not resolve inside an `<img>`, which is
   * the one requirement the designer calls non-negotiable), and inline means React, not a string
   * in a JSON corpus. `gen-help.mjs` refuses an id that no component answers to, so a typo here
   * is a build failure rather than a blank space on the page.
   */
  | { type: "figure"; id: string }
  | {
      type: "callout";
      variant: "note" | "warn" | "key";
      title: string | null;
      blocks: HelpBlock[];
    };

/**
 * One `##`/`###` in a page. Internal on purpose: it is reached as `page.headings`, never on its
 * own, so exporting it would widen the module's surface without giving anyone anything.
 */
type HelpHeading = {
  id: string;
  text: string;
  level: number;
  /** The id was typed as `{#id}` rather than derived from the words. Absent means derived —
   *  see `gen-help.mjs`, where a gate needed to tell a promise from a coincidence. */
  written?: true;
};

type HelpBody = {
  id: string;
  headings: HelpHeading[];
  blocks: HelpBlock[];
  /** Title, summary, keywords and every rendered sentence, lowercased — what search matches. */
  plain: string;
  /** Set by `inLanguage` below when the page is shown translated (#496). Absent means English,
   *  the source — the way `written` on a heading is there only when true. */
  lang?: Locale;
};

export type HelpPage = HelpEntry & Omit<HelpBody, "id">;

const BODIES = new Map(
  (bodies as unknown as { pages: HelpBody[] }).pages.map((body) => [body.id, body]),
);

/**
 * Catalogue and bodies stitched back together, in the catalogue's order.
 *
 * The two files come out of one generator run, so a missing body is a generator bug rather than
 * a state to design around — hence the throw. Silently rendering a page with no text would be a
 * blank article that looks like a writing gap.
 */
const HELP_PAGES: HelpPage[] = HELP_CATALOGUE.map((entry) => {
  const body = BODIES.get(entry.id);
  if (!body) throw new Error(`help: no body generated for "${entry.id}"`);
  return { ...entry, headings: body.headings, blocks: body.blocks, plain: body.plain };
});

/**
 * The translated pages, per language — an overlay on the English corpus, not a corpus of its own
 * (#496). `content.<locale>.json` holds only the pages written in that language and is loaded on
 * demand the way a locale dictionary is (`lib/i18n/messages/index.ts`): a German reader downloads
 * the German pages and nobody else does, and `content.json` does not grow when one is added.
 */
const TRANSLATION_LOADERS: Partial<Record<Locale, () => Promise<{ default: unknown }>>> = {
  de: () => import("./content.de.json"),
};

/** A page in another language: its own words, and the English page's place in the index. */
type HelpTranslation = Omit<HelpEntry, "group" | "order"> & HelpBody;

const TRANSLATIONS: Partial<Record<Locale, Map<string, HelpTranslation>>> = {};

/** Load a language's translated pages, once. A language with none resolves at once. */
export async function loadHelpTranslation(locale: Locale): Promise<void> {
  if (TRANSLATIONS[locale]) return;
  const loader = TRANSLATION_LOADERS[locale];
  if (!loader) return;
  const { pages } = (await loader()).default as { pages: HelpTranslation[] };
  TRANSLATIONS[locale] = new Map(pages.map((page) => [page.id, page]));
}

/**
 * This page in `locale` where it has been written in it, the English page where it has not.
 *
 * THE FALLBACK IS PER PAGE, and that is the design rather than a gap in it: a language arrives
 * one reviewed page at a time, so a reader has a few pages in their own language and the rest in
 * English for a long while. Before the translated pages have loaded, this is English too.
 */
function inLanguage(page: HelpPage, locale: Locale): HelpPage {
  const translation = TRANSLATIONS[locale]?.get(page.id);
  return translation ? { ...page, ...translation, lang: locale } : page;
}

/**
 * WHAT A HOSTED READER IS NOT SHOWN (#2874). A Balance Cloud reader runs no server: no `.env`, no
 * systemd, no reverse proxy, no off-host copy of their own. The pages (`selfHostOnlyPage` in
 * `./catalogue`, which the palette reads too) and the sections below are about that machine and
 * nothing else, so on a hosted Balance (`deployment` "cloud" in the system config,
 * the flag Settings hides its `selfHostOnly` topics by) they are left out, and a self-hosted reader
 * keeps every word. Data rather than a marker in the markdown, because a marker is words and the
 * pages are held to their word caps; `index-self-host.test.ts` holds every id here to a page and a
 * heading that exist, in English and in each translation.
 *
 * A SECTION is a heading and everything under it, down to the next heading of its level or above.
 * A link elsewhere that points into what is left out stays as its words, without the link.
 */
const SELF_HOST_ONLY_SECTIONS: Readonly<Record<string, readonly string[]>> = {
  backups: [
    "what-runs-on-its-own",
    "why-those-other-two",
    "the-one-you-have-to-arrange-yourself",
    "erase",
    "if-backups-are-switched-off",
  ],
  errors: ["config-env-not-writable"],
  security: ["setting-trusted-proxies"],
  "what-balance-does": ["where-your-data-is", "demo-mode"],
};

/** @internal Test seam (#2874): the test holds the lists above to the corpus. */
export const SELF_HOST_ONLY = {
  pages: HELP_CATALOGUE.map((entry) => entry.id).filter(selfHostOnlyPage),
  sections: SELF_HOST_ONLY_SECTIONS,
};

/** @internal Test seam (#2874), and the rule `withoutSelfHosting` applies to a link: whether a
 *  hosted reader is left without this page, or this section of it. */
export function selfHostOnly(pageId: string, anchor?: string | null): boolean {
  if (selfHostOnlyPage(pageId)) return true;
  return !!anchor && (SELF_HOST_ONLY_SECTIONS[pageId]?.includes(anchor) ?? false);
}

/** A link's target as a page and an anchor; null for a link that leaves the help. */
function helpTarget(href: string, pageId: string): { page: string; anchor: string | null } | null {
  if (href.startsWith("#")) return { page: pageId, anchor: href.slice(1) || null };
  const match = /^\/help\?p=([a-z0-9-]+)(?:#(.+))?$/.exec(href);
  return match ? { page: match[1]!, anchor: match[2] ?? null } : null;
}

const plainOf = (spans: HelpSpan[]) => spans.map((span) => span.v).join("");

/** Each page as a hosted reader sees it, made once per page and language. */
const HOSTED_PAGES = new Map<string, HelpPage>();

function hostedPage(page: HelpPage): HelpPage {
  const key = `${page.id}:${page.lang ?? SOURCE_LOCALE}`;
  let hosted = HOSTED_PAGES.get(key);
  if (!hosted) HOSTED_PAGES.set(key, (hosted = withoutSelfHosting(page)));
  return hosted;
}

/** `text` with each passage of `wording` it holds replaced by its hosted words (#2903): the spans
 *  before and after the passage keep their kind, the hosted words are plain text. */
function reworded(text: HelpSpan[], wording: readonly HostedRewording[]): HelpSpan[] {
  for (const [said, hosted] of wording) {
    const start = plainOf(text).indexOf(said);
    if (start < 0) continue;
    const end = start + said.length;
    const out: HelpSpan[] = [];
    let at = 0;
    for (const span of text) {
      const from = at;
      at += span.v.length;
      if (at <= start || from >= end) {
        out.push(span);
        continue;
      }
      if (from < start) out.push({ ...span, v: span.v.slice(0, start - from) });
      if (from <= start && hosted) out.push({ t: "text", v: hosted });
      if (at > end) out.push({ ...span, v: span.v.slice(end - from) });
    }
    text = out;
  }
  return text;
}

/** The page as a hosted reader sees it: its self-hosting sections out, links into them unlinked,
 *  and its passages about the server's files in their hosted words (`./hosted-wording`). */
function withoutSelfHosting(page: HelpPage): HelpPage {
  const hidden = new Set(SELF_HOST_ONLY_SECTIONS[page.id] ?? []);
  const wording = HOSTED_WORDING[page.lang ?? SOURCE_LOCALE]?.[page.id] ?? [];
  const spans = (text: HelpSpan[]): HelpSpan[] =>
    reworded(text, wording).map((span) => {
      if (span.t !== "link") return span;
      const target = helpTarget(span.href, page.id);
      return target && selfHostOnly(target.page, target.anchor) ? { t: "text", v: span.v } : span;
    });
  const block = (b: HelpBlock): HelpBlock => {
    switch (b.type) {
      case "heading":
      case "paragraph":
      case "quote":
        return { ...b, text: spans(b.text) };
      case "list":
        return { ...b, items: b.items.map(spans) };
      case "table":
        return { ...b, head: b.head.map(spans), rows: b.rows.map((row) => row.map(spans)) };
      case "callout":
        return { ...b, blocks: b.blocks.map(block) };
      default:
        return b;
    }
  };
  // One walk serves both lists: an item is out from a hidden heading until a heading of its level
  // or above.
  function visible<T>(items: T[], heading: (item: T) => { id: string; level: number } | null): T[] {
    let outBelow: number | null = null;
    return items.filter((item) => {
      const h = heading(item);
      if (h && outBelow !== null && h.level <= outBelow) outBelow = null;
      if (h && outBelow === null && hidden.has(h.id)) outBelow = h.level;
      return outBelow === null;
    });
  }
  const headings = visible(page.headings, (h) => h);
  const blocks = visible(page.blocks, (b) => (b.type === "heading" ? b : null)).map(block);
  /* SEARCH MATCHES WHAT IS SHOWN. `plain` is generated over the whole page; rebuilt here in the
     generator's order (`gen-help.mjs`), so a hosted reader's search does not rank a page by the
     words of a section they are not shown. */
  const collect = (b: HelpBlock): string[] => {
    if (b.type === "paragraph" || b.type === "quote" || b.type === "heading")
      return [plainOf(b.text)];
    if (b.type === "list") return b.items.map(plainOf);
    if (b.type === "callout") return [b.title ?? "", ...b.blocks.flatMap(collect)];
    if (b.type === "table")
      return [...b.head.map(plainOf), ...b.rows.flatMap((r) => r.map(plainOf))];
    return [];
  };
  const plain = [
    page.title,
    page.summary,
    page.keywords,
    ...headings.map((h) => h.text),
    ...blocks.flatMap(collect),
  ]
    .join(" ")
    .toLowerCase();
  return { ...page, headings, blocks, plain };
}

/** `cloud`: the reader's Balance is hosted, and the self-hosting pages and sections stay out. */
export function helpPage(
  id: string | null | undefined,
  locale: Locale = SOURCE_LOCALE,
  cloud = false,
): HelpPage | null {
  if (!id || (cloud && selfHostOnlyPage(id))) return null;
  const page = HELP_PAGES.find((candidate) => candidate.id === id);
  if (!page) return null;
  return cloud ? hostedPage(inLanguage(page, locale)) : inLanguage(page, locale);
}

/** Every page, each in `locale` where it has been written in it and in English where not. */
export function helpPages(locale: Locale, cloud = false): HelpPage[] {
  if (!cloud) return HELP_PAGES.map((page) => inLanguage(page, locale));
  return HELP_PAGES.filter((page) => !selfHostOnlyPage(page.id)).map((page) =>
    hostedPage(inLanguage(page, locale)),
  );
}

export function pagesInGroup(
  groupId: string,
  locale: Locale = SOURCE_LOCALE,
  cloud = false,
): HelpPage[] {
  return helpPages(locale, cloud).filter((page) => page.group === groupId);
}

/**
 * The corpus search the help screen uses — `rankHelp` bound to the parsed pages.
 *
 * The ranking itself lives in `./search`, which imports a type and nothing else, so the command
 * palette can share it without the bodies coming along. See the note there.
 */
export function searchHelp(query: string, pages: HelpPage[] = HELP_PAGES) {
  return rankHelp(query, pages);
}
