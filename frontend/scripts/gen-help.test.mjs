/**
 * A translated help page is read where it exists, and every other page stays English (#496).
 *
 * The generator runs as a process over a temporary tree (`GEN_HELP_REPO`), so what is tested is
 * the generator itself and not a copy of its rules. The tree holds only what it reads: two English
 * pages, the glossary and the ingested configuration page it always opens, and an empty `en.json`
 * for the figure strings it merges.
 */
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const ENGLISH = `<!-- help
group: accounts
order: 1
summary: Link a bank and let it sync.
-->

# Setting up

Start with [the other page](other.md).

## First step

Link your banks.

## Second step {#second}

Import older statements.
`;

const OTHER = `<!-- help
group: accounts
order: 2
summary: Only in English.
-->

# Other

## Only in English
`;

/* Its comment names another group and order on purpose: a translation is the same page, and its
   place in the index is the English page's. */
const GERMAN = `<!-- help
group: planning
order: 99
summary: Eine Bank verknüpfen und synchronisieren lassen.
keywords: einrichten
-->

# Einrichten

Lies zuerst [die andere Seite](../other.md), dann [den zweiten Schritt](../setting-up.md#second).

## Erster Schritt {#first-step}

Verknüpfe deine Banken.

## Zweiter Schritt {#second}

Importiere ältere Kontoauszüge.
`;

let root = "";

function write(path, text) {
  const file = join(root, path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, text);
}

function generate(...args) {
  return spawnSync("node", ["scripts/gen-help.mjs", ...args], {
    encoding: "utf8",
    env: { ...process.env, GEN_HELP_REPO: root },
  });
}

const read = (name) =>
  JSON.parse(readFileSync(join(root, "frontend", "src", "lib", "help", name), "utf8"));

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "gen-help-"));
  write("docs/help/setting-up.md", ENGLISH);
  write("docs/help/other.md", OTHER);
  write("docs/help/glossary.md", "# Glossary\n");
  write("docs/self-hosting/configuration.md", "# Configuration\n");
  write("frontend/src/lib/i18n/messages/en.json", "{}\n");
  mkdirSync(join(root, "frontend", "src", "lib", "help"), { recursive: true });
});

afterEach(() => rmSync(root, { recursive: true, force: true }));

describe("a page translated into German", () => {
  it("is written to the German overlay, and it is the only page there", () => {
    write("docs/help/de/setting-up.md", GERMAN);
    const run = generate();
    expect(run.status, run.stderr).toBe(0);
    const overlay = read("content.de.json");
    expect(overlay.locale).toBe("de");
    expect(overlay.pages.map((page) => page.id)).toEqual(["setting-up"]);
    const [page] = overlay.pages;
    expect(page.title).toBe("Einrichten");
    expect(page.summary).toBe("Eine Bank verknüpfen und synchronisieren lassen.");
    expect(page.headings.map((heading) => heading.id)).toEqual(["first-step", "second"]);
    expect(page.plain).toContain("verknüpfe deine banken");
    expect(page).not.toHaveProperty("group");
  });

  it("links to the page, not the file, and to the English page's anchor", () => {
    write("docs/help/de/setting-up.md", GERMAN);
    expect(generate().status).toBe(0);
    const hrefs = JSON.stringify(read("content.de.json")).match(/\/help\?p=[a-z#-]+/g);
    expect(hrefs).toEqual(["/help?p=other", "/help?p=setting-up#second"]);
  });

  it("leaves the English corpus and its index exactly as they were", () => {
    expect(generate().status).toBe(0);
    const before = [read("catalogue.json"), read("content.json")];
    write("docs/help/de/setting-up.md", GERMAN);
    expect(generate().status).toBe(0);
    expect([read("catalogue.json"), read("content.json")]).toEqual(before);
  });

  it("is held by --check, like the English corpus", () => {
    write("docs/help/de/setting-up.md", GERMAN);
    expect(generate().status).toBe(0);
    const fresh = generate("--check");
    expect(fresh.status, fresh.stderr).toBe(0);
    expect(fresh.stdout).toContain("de: 1");
    write("docs/help/de/setting-up.md", GERMAN.replace("# Einrichten", "# Einrichtung"));
    const stale = generate("--check");
    expect(stale.status).toBe(1);
    expect(stale.stderr).toContain("content.de.json is stale");
  });
});

describe("the fallback", () => {
  it("writes an empty overlay when nothing is translated, so every page stays English", () => {
    const run = generate();
    expect(run.status, run.stderr).toBe(0);
    expect(read("content.de.json").pages).toEqual([]);
    expect(run.stdout).toContain("de: 0");
  });
});

describe("what a translation may not do", () => {
  it("exist without an English page, which is how the app reaches it", () => {
    write("docs/help/de/nowhere.md", "# Nirgendwo\n");
    const run = generate();
    expect(run.status).not.toBe(0);
    expect(run.stderr).toContain('de/nowhere.md: no English page "nowhere"');
  });

  it("link to an anchor the page it names does not have", () => {
    write(
      "docs/help/de/setting-up.md",
      GERMAN.replace("setting-up.md#second", "setting-up.md#zweiter-schritt"),
    );
    const run = generate();
    expect(run.status).toBe(1);
    expect(run.stderr).toContain("de/setting-up.md: #zweiter-schritt is not a heading");
  });
});
