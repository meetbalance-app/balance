/**
 * EVERY SETTINGS INTRO FITS ITS ONE LINE, in English and in Dutch (#1893). The band holds the
 * sentence on one line and clips the rest (`card-intro-stays-one-line.test.ts`, her panel 28c), so
 * a sentence longer than the line loses its end: Region's read "…en wanneer een…" on the screen.
 * About 83 characters fit beside the help sign at the narrowest width the band is drawn; the
 * other thirteen intros measure 76 or less. (Fourteen in all since #1820 made Investments a part
 * of the Assets & liabilities list, and its intro went with its section.)
 *
 * The keys are read from the sections themselves, so an intro added later is held to the same line
 * without anyone listing it here — in every shape a section writes one (#2004): a key of any
 * namespace, a `tr(t, key, fallback)`, a ternary between two (Enable Banking's setup sentence ran
 * to 101 characters behind one), and the sentence a section puts in the band itself while it is
 * being set up (`useSettingsTopicIntro`).
 */
import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const ROOT = join(process.cwd(), "src/components/settings");
const LINE = 83;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return entry.name.endsWith(".tsx") && !entry.name.includes(".test.") ? [path] : [];
  });
}

/** The expression after each `opener`, up to its matching close. */
function expressions(source: string, opener: string, open: string, close: string): string[] {
  const found: string[] = [];
  for (let at = source.indexOf(opener); at !== -1; at = source.indexOf(opener, at + 1)) {
    let depth = 0;
    for (let i = at + opener.length - 1; i < source.length; i++) {
      if (source[i] === open) depth++;
      else if (source[i] === close && --depth === 0) {
        found.push(source.slice(at + opener.length, i));
        break;
      }
    }
  }
  return found;
}

/** Every message key a section hands its intro, whatever shape the expression takes. */
function introKeys(source: string): string[] {
  return [
    ...expressions(source, "description={", "{", "}"),
    ...expressions(source, "useSettingsTopicIntro(", "(", ")"),
  ].flatMap((expression) =>
    [...expression.matchAll(/["']([A-Za-z]\w*(?:\.\w+)+)["']/g)].map((m) => m[1]!),
  );
}

const KEYS = [
  ...new Set(sources(ROOT).flatMap((file) => introKeys(readFileSync(file, "utf8")))),
].sort();

function message(locale: string, key: string): string {
  const messages = JSON.parse(
    readFileSync(join(process.cwd(), `src/lib/i18n/messages/${locale}.json`), "utf8"),
  );
  return key.split(".").reduce((node, part) => node?.[part], messages) as string;
}

describe("the settings intros fit their one line", () => {
  it("finds the intros it measures, in every shape", () => {
    expect(KEYS.length).toBeGreaterThanOrEqual(24);
    for (const key of [
      "settings.region.description",
      "settings.eb.descriptionSetup",
      "settings.simplefin.descriptionSetup",
      "settings.notifications.description",
      "settingsSessions.description",
      "settingsAppLock.description",
    ]) {
      expect(KEYS).toContain(key);
    }
  });

  for (const locale of ["en", "nl"]) {
    it(`holds every intro in ${locale} to ${LINE} characters`, () => {
      const long = KEYS.map((key) => [key, message(locale, key)] as const).filter(
        ([, text]) => typeof text !== "string" || text.length > LINE,
      );
      expect(long).toEqual([]);
    });
  }
});
