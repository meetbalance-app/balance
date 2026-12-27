import { describe, expect, it } from "vitest";

import german from "./content.de.json";
import {
  SELF_HOST_ONLY,
  helpPage,
  helpPages,
  pagesInGroup,
  searchHelp,
  selfHostOnly,
  type HelpBlock,
  type HelpSpan,
} from "./index";
import {
  SETTINGS_TOPIC_HELP,
  SETTINGS_TOPIC_LIST,
  type SettingsTopicId,
} from "@/components/settings/registry";

/**
 * A HOSTED BALANCE'S HELP LEAVES OUT WHAT IS ABOUT A SERVER (#2874), and a self-hosted one keeps
 * every word. The lists in `index.ts` name pages and headings by id, so the first block holds them
 * to the corpus: an id that no longer exists would hide nothing and say nothing.
 */

const GERMAN = (german as unknown as { pages: { id: string; headings: { id: string }[] }[] }).pages;

function spansOf(blocks: HelpBlock[]): HelpSpan[] {
  return blocks.flatMap((b): HelpSpan[] => {
    if (b.type === "heading" || b.type === "paragraph" || b.type === "quote") return b.text;
    if (b.type === "list") return b.items.flat();
    if (b.type === "table") return [...b.head.flat(), ...b.rows.flat(2)];
    if (b.type === "callout") return spansOf(b.blocks);
    return [];
  });
}

/** Every link in the page that points at something a hosted reader is not shown. */
function linksIntoSelfHosting(pageId: string, blocks: HelpBlock[]): string[] {
  return spansOf(blocks)
    .filter((s): s is Extract<HelpSpan, { t: "link" }> => s.t === "link")
    .map((s) => s.href)
    .filter((href) => {
      if (href.startsWith("#")) return selfHostOnly(pageId, href.slice(1));
      const m = /^\/help\?p=([a-z0-9-]+)(?:#(.+))?$/.exec(href);
      return !!m && selfHostOnly(m[1]!, m[2] ?? null);
    });
}

describe("the self-hosting lists name what exists", () => {
  it("every page is in the corpus", () => {
    expect([...SELF_HOST_ONLY.pages].sort()).toEqual([
      "configuration",
      "giving-balance-a-name",
      "trust-on-your-phone",
    ]);
    for (const id of SELF_HOST_ONLY.pages) expect(helpPage(id), id).not.toBeNull();
  });

  it("every section is a heading of its page, in English and in each translation", () => {
    for (const [pageId, ids] of Object.entries(SELF_HOST_ONLY.sections)) {
      const english = helpPage(pageId);
      expect(english, pageId).not.toBeNull();
      const headings = new Set(english!.headings.map((h) => h.id));
      const translated = GERMAN.find((page) => page.id === pageId);
      for (const id of ids) {
        expect(headings.has(id), `${pageId}#${id}`).toBe(true);
        if (translated)
          expect(
            translated.headings.map((h) => h.id),
            `de ${pageId}#${id}`,
          ).toContain(id);
      }
    }
  });

  it("no settings topic a hosted Balance offers sends its reader to a section it is not shown", () => {
    for (const topic of SETTINGS_TOPIC_LIST) {
      if (topic.selfHostOnly) continue;
      const { page, section } = SETTINGS_TOPIC_HELP[topic.id as SettingsTopicId];
      expect(selfHostOnly(page, section), `${topic.id} → ${page}#${section}`).toBe(false);
    }
  });
});

describe("a self-hosted Balance's help is whole", () => {
  it("has every page, every section and every link", () => {
    const pages = helpPages("en");
    for (const id of SELF_HOST_ONLY.pages) expect(pages.map((p) => p.id)).toContain(id);
    const backups = helpPage("backups", "en", false)!;
    expect(backups.headings.map((h) => h.id)).toContain("the-one-you-have-to-arrange-yourself");
    expect(backups.plain).toContain("rclone");
    // Not vacuous: the corpus does link into the self-hosting pages and sections.
    expect(pages.flatMap((p) => linksIntoSelfHosting(p.id, p.blocks)).length).toBeGreaterThan(0);
  });
});

describe("a hosted Balance's help", () => {
  it("has no self-hosting page, by id, in the list, in a group or in search", () => {
    const pages = helpPages("en", true);
    for (const id of SELF_HOST_ONLY.pages) {
      expect(helpPage(id, "en", true), id).toBeNull();
      expect(pages.map((p) => p.id)).not.toContain(id);
    }
    expect(pagesInGroup("system", "en", true).map((p) => p.id)).not.toContain("configuration");
    expect(pagesInGroup("system", "en", false).map((p) => p.id)).toContain("configuration");
    const found = searchHelp("reverse proxy certificate", pages).pages.map((p) => p.id);
    expect(found).not.toContain("giving-balance-a-name");
  });

  it("leaves a section out with everything under it, and keeps the next one", () => {
    const page = helpPage("what-balance-does", "en", true)!;
    const ids = page.headings.map((h) => h.id);
    expect(ids).not.toContain("demo-mode");
    // A level-3 heading under the hidden level-2 one goes with it.
    expect(ids).not.toContain("the-pill-in-the-header");
    expect(ids).toContain("where-to-go-next");
    const blockIds = page.blocks.flatMap((b) => (b.type === "heading" ? [b.id] : []));
    expect(blockIds).toEqual(ids);
    expect(spansOf(page.blocks).some((s) => s.v.includes("there is no account with us"))).toBe(
      false,
    );
  });

  it("keeps the sections a hosted reader can use", () => {
    const backups = helpPage("backups", "en", true)!;
    const ids = backups.headings.map((h) => h.id);
    for (const id of SELF_HOST_ONLY.sections.backups!) expect(ids).not.toContain(id);
    expect(ids).toContain("setting-system");
    expect(ids).toContain("restoring");
    // What a hosted reader has instead: the Cloud's backups and its erase button.
    expect(ids).toContain("in-balance-cloud");
    expect(spansOf(backups.blocks).some((s) => s.v.includes("Erase my account"))).toBe(true);
    // The header's cover-amounts switch is everyone's, not demo mode's.
    expect(helpPage("what-balance-does", "en", true)!.headings.map((h) => h.id)).toContain(
      "cover-amounts",
    );
    expect(backups.plain).not.toContain("rclone");
  });

  it("links into nothing it does not show, and keeps the words of such a link", () => {
    for (const page of helpPages("en", true))
      expect(linksIntoSelfHosting(page.id, page.blocks), page.id).toEqual([]);
    const security = helpPage("security", "en", false)!;
    const hostedSecurity = helpPage("security", "en", true)!;
    const linked = spansOf(security.blocks).find(
      (s) => s.t === "link" && s.href === "/help?p=configuration",
    );
    expect(linked).toBeDefined();
    expect(spansOf(hostedSecurity.blocks)).toContainEqual({ t: "text", v: linked!.v });
  });
});
