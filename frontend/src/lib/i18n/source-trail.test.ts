/**
 * `source-hashes.json` — what a translation was filled FROM (#464).
 *
 * `buildFromSource` fills a key only when the existing value is null, so repairing an English
 * string reaches no other file and no rerun of `i18n:translate` ever will. Twenty locales kept a
 * translation of an English wording that no longer existed, and nothing in the tree could tell a
 * translation of today's source from a translation of a sentence three revisions old. The trail is
 * that difference, recorded at the moment a value is filled: per key, `sha256(english).slice(0,12)`.
 *
 * WHAT THIS TEST DOES NOT DO, deliberately. It does not compare a recorded hash against today's
 * English. That comparison is the DETECTOR — the thing that says "this translation is stale" — and
 * #464 leaves it to separate work on purpose: wired here it would go red the moment anybody edits
 * an English string, on a branch that has nothing to do with translations, and the first person to
 * meet it would switch it off. This asserts only that the record is well-formed and that the pass
 * which wrote it left no key of its own unrecorded.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

// NOT in `messages/`: there, every `.json` means "this is a language", and two readers made that
// mistake on the same day. It lives one level up, where it is the only JSON file.
const I18N = join(process.cwd(), "src/lib/i18n");

const trail = JSON.parse(readFileSync(join(I18N, "source-hashes.json"), "utf8")) as {
  began?: string;
  entries?: Record<string, string>;
};

/** The four this pass rewrote in twenty locales. None of them may be on the trail by accident. */
const CORRECTED = [
  "transactions.manualAccount",
  "transactions.manualNoAccounts",
  "transactions.manualCounterparty",
  "transactions.manualAmount",
];

describe("the provenance trail", () => {
  it("carries the date it began, so an empty trail and a lost one are different pictures", () => {
    expect(trail.began, "no `began` — an empty file would then be unreadable afterwards").toMatch(
      /^\d{4}-\d{2}-\d{2}$/,
    );
  });

  it("records a twelve-character hash and nothing else", () => {
    const entries = Object.entries(trail.entries ?? {});
    expect(entries.length, "the trail is empty").toBeGreaterThan(0);
    for (const [key, hash] of entries) {
      expect(hash, `${key} carries "${hash}", which is not a 12-char hash`).toMatch(
        /^[0-9a-f]{12}$/,
      );
    }
  });

  it("leaves no key this pass corrected without a hash", () => {
    for (const key of CORRECTED) {
      expect(
        trail.entries?.[key],
        `${key} was rewritten in twenty locales and recorded nothing — a value with no provenance is exactly what this file exists to stop`,
      ).toBeTruthy();
    }
  });
});
