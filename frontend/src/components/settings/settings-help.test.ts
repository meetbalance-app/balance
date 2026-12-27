/**
 * Every topic's help mark lands on a section that exists, on the page that holds it.
 *
 * WHY THIS AND NOT THE PYTHON GATE. `scripts/check_help_surfaces.py` asks the other question: that
 * every settings surface HAS a section written for it somewhere in the corpus. It never reads the
 * app, so it cannot see a mark pointing at the wrong page — and on 18 September 2026 four topics
 * carried a mark and all four were wrong: Sync & matching opened "When Balance shows an error", a
 * topic of its own, and three landed at the top of a long article instead of on their own section.
 * A dead anchor is worse than no anchor, because the reader gets a page that looks like an answer.
 *
 * `HelpLink` already throws in dev on a page id the catalogue does not have. The SECTION had no
 * such net, and a fragment that matches nothing scrolls nowhere and says nothing.
 */
import { describe, expect, it } from "vitest";

import content from "@/lib/help/content.json";
import contentDe from "@/lib/help/content.de.json";
import en from "@/lib/i18n/messages/en.json";
import de from "@/lib/i18n/messages/de.json";
import { HELP_CATALOGUE } from "@/lib/help/catalogue";
import { SETTINGS_TOPIC_HELP, SETTINGS_TOPIC_LIST } from "./registry";

type Heading = { id: string };
type Page = { id: string; headings?: Heading[] };

const pages = (content as unknown as { pages: Page[] }).pages;

function headingsOf(pageId: string): string[] {
  return (pages.find((p) => p.id === pageId)?.headings ?? []).map((h) => h.id);
}

describe("the help mark of every settings topic", () => {
  it("covers all twenty topics — a new one cannot arrive without a section", () => {
    expect(Object.keys(SETTINGS_TOPIC_HELP).sort()).toEqual(
      SETTINGS_TOPIC_LIST.map((t) => t.id).sort(),
    );
  });

  for (const topic of SETTINGS_TOPIC_LIST) {
    const pair = SETTINGS_TOPIC_HELP[topic.id as keyof typeof SETTINGS_TOPIC_HELP];

    it(`${topic.id} names a page the catalogue has`, () => {
      expect(
        HELP_CATALOGUE.some((e) => e.id === pair.page),
        `${topic.id} points at help page "${pair.page}", which is not in the catalogue`,
      ).toBe(true);
    });

    it(`${topic.id} lands on a section that exists on that page`, () => {
      const ids = headingsOf(pair.page);
      expect(
        ids,
        `${topic.id} points at "${pair.page}#${pair.section}". That page's sections are: ${ids.join(", ")}`,
      ).toContain(pair.section);
    });
  }
});

/**
 * #1820: INVESTMENTS LEFT THE MENU. Its list stands on Assets & liabilities now, so a help page
 * that still says "Settings → Investments" sends the reader to a menu item that is not there. Each
 * corpus is read in its own language, against the label its reader saw — the German pages named
 * "Einstellungen → Anlagen", which the English check alone would never have found.
 */
describe("the help's way to the investments list", () => {
  type Plain = { pages: { id: string; plain: string }[] };
  it.each([
    ["en", content as unknown as Plain, en.settings.investments.title, "Settings"],
    ["de", contentDe as unknown as Plain, de.settings.investments.title, "Einstellungen"],
  ])("names no Investments menu item in %s", (_locale, corpus, label, settings) => {
    const retired = `${settings} → ${label}`.toLocaleLowerCase();
    const offenders = corpus.pages.filter((page) => page.plain.includes(retired));
    expect(offenders.map((page) => page.id)).toEqual([]);
  });
});
