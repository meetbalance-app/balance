import { beforeAll, describe, expect, it } from "vitest";

import { HOSTED_WORDING } from "./hosted-wording";
import { helpPage, helpPages, loadHelpTranslation, type HelpBlock, type HelpSpan } from "./index";

/**
 * A HOSTED READER IS NOT SENT TO THE SERVER'S FILES (#2903). The passages in `hosted-wording.ts`
 * are found in the page a hosted reader is shown and read in their hosted words there; a
 * self-hosted reader keeps every word. The first block holds each passage to its page, so a page
 * edited under it fails here rather than showing the server's file again; the second holds every
 * page a hosted reader is shown, in English and in German, to naming none of them.
 */

/** What names a server's file: its `.env`, a folder under `backend/data`, the key in that `.env`. */
const SERVER_FILES = /backend\/|\.env\b|data\/(?:backups|logs|certs|attachments)|SECRET_KEY/;

const plainOf = (spans: HelpSpan[]) => spans.map((s) => s.v).join("");

/** Every paragraph, list item, table cell and heading of a page, as plain text. */
function runsOf(blocks: HelpBlock[]): string[] {
  return blocks.flatMap((b): string[] => {
    if (b.type === "heading" || b.type === "paragraph" || b.type === "quote")
      return [plainOf(b.text)];
    if (b.type === "list") return b.items.map(plainOf);
    if (b.type === "table") return [...b.head.map(plainOf), ...b.rows.flat().map(plainOf)];
    if (b.type === "callout") return runsOf(b.blocks);
    return [];
  });
}

const words = (runs: string[]) => runs.join(" ").split(/\s+/).filter(Boolean).length;

beforeAll(async () => {
  await loadHelpTranslation("de");
});

describe("each hosted passage stands where it says", () => {
  for (const [locale, pages] of Object.entries(HOSTED_WORDING)) {
    for (const [pageId, wording] of Object.entries(pages)) {
      it(`${locale} ${pageId}`, () => {
        const lang = locale as "en" | "de";
        const own = helpPage(pageId, lang, false)!;
        expect(own.lang ?? "en", `${pageId} has a ${locale} page`).toBe(locale);
        const ownRuns = runsOf(own.blocks);
        const hostedRuns = runsOf(helpPage(pageId, lang, true)!.blocks);
        for (const [said, hosted] of wording) {
          expect(
            ownRuns.filter((run) => run.includes(said)),
            `${locale} ${pageId}: "${said}"`,
          ).toHaveLength(1);
          expect(SERVER_FILES.test(hosted), `${locale} ${pageId}: "${hosted}"`).toBe(false);
        }
        // Each run that holds a passage reads, for a hosted reader, as that run with its hosted
        // words: so the passage is in a part a hosted reader is shown, and only it changed.
        for (const run of ownRuns.filter((r) => wording.some(([said]) => r.includes(said)))) {
          const expected = wording.reduce((r, [said, hosted]) => r.replace(said, hosted), run);
          expect(hostedRuns, `${locale} ${pageId}`).toContain(expected);
        }
      });
    }
  }
});

describe("a hosted Balance's help names no server file", () => {
  for (const locale of ["en", "de"] as const) {
    it(`in ${locale}`, () => {
      const naming = helpPages(locale, true).flatMap((page) =>
        runsOf(page.blocks)
          .filter((run) => SERVER_FILES.test(run))
          .map((run) => `${page.id}: ${run.slice(0, 80)}`),
      );
      expect(naming).toEqual([]);
    });
  }

  it("and searches only the hosted words", () => {
    const errors = helpPage("errors", "en", true)!;
    expect(errors.plain).not.toContain("activity_log_retention_days");
    expect(helpPage("errors", "en", false)!.plain).toContain("activity_log_retention_days");
  });

  it("no hosted page is longer than its self-hosted one", () => {
    for (const locale of ["en", "de"] as const) {
      for (const page of helpPages(locale, true)) {
        const own = helpPage(page.id, locale, false)!;
        expect(words(runsOf(page.blocks)), `${locale} ${page.id}`).toBeLessThanOrEqual(
          words(runsOf(own.blocks)),
        );
      }
    }
  });
});

describe("the backups page's recovery list", () => {
  const list = (cloud: boolean) => {
    const callout = helpPage("backups", "en", cloud)!.blocks.find((b) => b.type === "callout");
    expect(callout?.type).toBe("callout");
    if (callout?.type !== "callout") return [];
    const items = callout.blocks.find((b) => b.type === "list");
    return items?.type === "list" ? items.items : [];
  };

  it("keeps its three items and their bold words for a hosted reader", () => {
    const hosted = list(true);
    expect(hosted.map((item) => item[0])).toEqual(list(false).map((item) => item[0]));
    expect(hosted.map(plainOf)).toEqual([
      "The newest snapshot",
      expect.stringMatching(
        /^Your recovery key — .* It opens every snapshot, on a new machine too\. Keep it in a password manager$/,
      ),
      "The attachments directory, if you have ever attached a receipt",
    ]);
  });

  it("keeps the self-hosted words, files and all", () => {
    const own = list(false).map(plainOf);
    expect(own[0]).toContain("backend/data/backups/auto/");
    expect(own[2]).toContain("backend/data/attachments/");
  });
});
