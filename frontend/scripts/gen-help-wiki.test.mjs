/**
 * The wiki copy of the help says what the source says, in GitHub's grammar.
 *
 * The transform is pinned on a fixture that carries every construct the source uses — the header
 * comment, an explicit anchor, a callout with a title, a figure line, and the four link shapes —
 * and then once on the real corpus, into a temporary directory, so that a page added tomorrow with
 * a link to a heading that does not exist fails here rather than on the wiki.
 */
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { afterAll, describe, expect, it } from "vitest";

import { githubAnchor, headingIndex, pageName, toWiki } from "./gen-help-wiki.mjs";

/* The fixture pretends to live where the real corpus lives, so a link out of it resolves to a
   repository path the way a real page's does. Nothing is read from there. */
const DOCS_HELP = resolve(process.cwd(), "..", "docs", "help");

const SOURCE = `<!-- help
group: accounts
order: 1
summary: A fixture.
-->

# Setting up

Read [the map](what-balance-does.md) first, then [salary](safe-to-spend.md#setting-salary), or
jump to [the second step](#2-add-what-the-banks-do-not-report). The operator guide is
[elsewhere](../self-hosting/expose.md).

:::key The short version

1. Link your banks.

:::

## 1 · Link your banks

:::figure the-internal-transfer

## 2 · Add what the banks do not report {#add-the-rest}

:::warn
Plain warning, no title.
:::
`;

const OTHER = `# What Balance does with your money\n\n## Command palette\n`;
const SAFE = `# Safe to spend\n\n## Setting your salary {#setting-salary}\n`;

function corpus(dir) {
  const pages = new Map();
  for (const [id, md] of [
    ["getting-started", SOURCE],
    ["what-balance-does", OTHER],
    ["safe-to-spend", SAFE],
  ]) {
    const { title, anchors } = headingIndex(md);
    pages.set(id, { id, path: join(dir, `${id}.md`), name: pageName(title), anchors });
  }
  return pages;
}

describe("GitHub's grammar", () => {
  it("derives the anchor GitHub will give a heading", () => {
    expect(githubAnchor("1 · Link your banks")).toBe("1--link-your-banks");
    expect(githubAnchor("Setting your salary")).toBe("setting-your-salary");
  });

  it("names a page after its title, without the characters a page name cannot carry", () => {
    expect(pageName("A house, a car, a mortgage, a loan")).toBe("A-house-a-car-a-mortgage-a-loan");
    expect(pageName("What is coming?")).toBe("What-is-coming");
  });
});

describe("one page", () => {
  const dir = DOCS_HELP;
  const pages = corpus(dir);
  const out = toWiki(SOURCE, {
    pageId: "getting-started",
    sourceDir: dir,
    pages,
    figureUrl: (id) => `https://wiki.example/figures/${id}.svg`,
    repoUrl: "https://github.com/example/balance",
  });

  it("drops the header comment and the title — the wiki prints the name itself", () => {
    expect(out).not.toContain("<!--");
    expect(out).not.toMatch(/^# /m);
    expect(out).toContain("## 1 · Link your banks");
  });

  it("turns a callout into a GitHub alert, title in bold, and leaves nothing of the fence", () => {
    expect(out).toContain("> [!IMPORTANT]\n> **The short version**\n>\n> 1. Link your banks.");
    expect(out).toContain("> [!WARNING]\n> Plain warning, no title.");
    expect(out).not.toContain(":::");
  });

  it("strips the explicit anchor and rewrites every link shape", () => {
    expect(out).toContain("## 2 · Add what the banks do not report\n");
    expect(out).not.toContain("{#");
    expect(out).toContain("[the map](What-Balance-does-with-your-money)");
    expect(out).toContain("[salary](Safe-to-spend#setting-your-salary)");
    expect(out).toContain("[the second step](#2--add-what-the-banks-do-not-report)");
    expect(out).toContain(
      "[elsewhere](https://github.com/example/balance/blob/main/docs/self-hosting/expose.md)",
    );
  });

  it("puts the figure where the drawing was", () => {
    expect(out).toContain(
      "![the internal transfer](https://wiki.example/figures/the-internal-transfer.svg)",
    );
  });

  it("refuses a link to a heading that does not exist rather than publishing a dead one", () => {
    expect(() =>
      toWiki("# T\n\nSee [x](safe-to-spend.md#no-such-heading).\n", {
        pageId: "t",
        sourceDir: dir,
        pages,
        figureUrl: () => "",
      }),
    ).toThrow(/names no heading/);
  });
});

describe("the real corpus", () => {
  const out = mkdtempSync(join(tmpdir(), "help-wiki-"));
  afterAll(() => rmSync(out, { recursive: true, force: true }));

  it("writes every page and every figure, and leaves no source grammar behind", () => {
    /* As a process, not an import: the figures are rendered through Vite's own compiler, which
       will not start a second time inside the Vite that runs this test. */
    const log = execFileSync("node", ["scripts/gen-help-wiki.mjs", out], { encoding: "utf8" });
    const m = /wrote (\d+) page\(s\) and (\d+) figure\(s\)/.exec(log);
    expect(m, log).not.toBeNull();
    expect(Number(m[1])).toBeGreaterThanOrEqual(27);
    expect(Number(m[2])).toBe(readdirSync(join(out, "figures")).length);
    expect(Number(m[2])).toBeGreaterThanOrEqual(18);
    for (const f of readdirSync(out).filter((f) => f.endsWith(".md"))) {
      const text = readFileSync(join(out, f), "utf8");
      expect(text, f).not.toMatch(/^:::/m);
      expect(text, f).not.toContain("{#");
      // A relative `.md` link is one the wiki cannot follow; a repository URL may end in .md.
      expect(text, f).not.toMatch(/\]\((?!https?:)[^)]*\.md(#[^)]*)?\)/);
    }
    for (const f of readdirSync(join(out, "figures"))) {
      expect(readFileSync(join(out, "figures", f), "utf8")).toMatch(/^<svg xmlns=/);
    }
    expect(existsSync(join(out, "Home.md"))).toBe(true);
    expect(existsSync(join(out, "_Sidebar.md"))).toBe(true);
  }, 60_000);
});
