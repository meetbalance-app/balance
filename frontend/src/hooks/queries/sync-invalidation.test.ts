/**
 * Every key an invalidation names is a key something queries (#525), and unlinking refreshes the
 * accounts list (#526).
 *
 * AN INVALIDATION OF A KEY NOBODY USES IS SILENT BY CONSTRUCTION. `invalidateQueries` does not
 * report a miss — there is nothing to report, the cache simply has no entry under that name — so
 * four call sites asked for a refresh that never happened and nothing anywhere said so. The key was
 * `["sessions"]`; the one the hooks actually query is `["sync-sessions"]`.
 *
 * SOURCE-READ, and that is the only instrument that can see this class: a rendered test asserts
 * what one component does with one key, while the defect is a name that matches nothing across the
 * whole tree. Comments are stripped before matching, so a note explaining a key cannot stand in for
 * a call that uses it.
 */
import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const SRC = join(process.cwd(), "src");

function sources(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) sources(path, out);
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(path);
  }
  return out;
}

const FILES = sources(SRC);
const TEXT = new Map(
  FILES.map((path) => [
    path,
    readFileSync(path, "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/^\s*\/\/.*$/gm, ""),
  ]),
);

/** Collect the first element of every queryKey array literal a pattern reaches — the name the
 * cache is partitioned by — with the files each was found in. */
function heads(pattern: RegExp): Map<string, string[]> {
  const found = new Map<string, string[]>();
  for (const [path, text] of TEXT) {
    for (const match of text.matchAll(pattern)) {
      const key = match[1]!;
      found.set(key, [...(found.get(key) ?? []), path.replace(`${SRC}/`, "")]);
    }
  }
  return found;
}

describe("query keys", () => {
  it("has sources to read at all", () => {
    // The whole file is worthless if the walk came back short.
    expect(FILES.length, "no source files walked").toBeGreaterThan(100);
  });

  it("invalidates only keys something queries", () => {
    // `useQuery`/`useInfiniteQuery` name the keys that exist; `invalidateQueries`/`removeQueries`
    // name the keys somebody asks to refresh. The second set must be a subset of the first.
    const queried = new Set([
      ...heads(/use(?:Infinite)?Query\(\{[\s\S]{0,200}?queryKey:\s*\[\s*"([^"]+)"/g).keys(),
    ]);
    const invalidated = heads(
      /(?:invalidateQueries|removeQueries|refetchQueries)\(\{\s*queryKey:\s*\[\s*"([^"]+)"/g,
    );

    const orphans = [...invalidated.entries()].filter(([key]) => !queried.has(key));
    expect(
      orphans.map(([key, where]) => `${key} (${where.join(", ")})`),
      "these invalidations name a key no hook queries, so the refresh they ask for never happens",
    ).toEqual([]);
  });

  it("refreshes the accounts list when a consent is unlinked", () => {
    // A reader has just confirmed a dialog naming those accounts (#474); seeing them still listed
    // reads as the unlink having failed.
    const sync = TEXT.get(join(SRC, "hooks/queries/sync.ts")) ?? "";
    const hook = sync.slice(sync.indexOf("export function useDisconnectSession"));
    const body = hook.slice(0, hook.indexOf("\n}"));
    for (const key of ["sync-sessions", "sync-status", "accounts"]) {
      expect(body, `useDisconnectSession does not invalidate ${key}`).toContain(`"${key}"`);
    }
  });
});
