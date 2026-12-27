/**
 * Every file the bundler gathers from the given entries by STATIC imports, the way it builds a
 * route's first chunk. A dynamic `import()` is a chunk of its own and an `import type` is erased,
 * so neither is followed; a package is not this repository's code and is not followed either.
 * `unresolved` lists the imports of our own code the walk could not find, so a test can prove it
 * walked the tree whole before it trusts what is missing from it.
 */
import { readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";

export const SRC = join(process.cwd(), "src");
const SUFFIXES = ["", ".ts", ".tsx", ".js", ".mjs", "/index.ts", "/index.tsx"];
const IMPORT = /^\s*import\s+(type\s+)?(?:[^'";]*?\bfrom\s*)?["']([^"']+)["']/gm;
const REEXPORT =
  /^\s*export\s+(type\s+)?(?:\*(?:\s+as\s+\w+)?|\{[^}]*\})\s*from\s*["']([^"']+)["']/gm;

function isFile(path: string): boolean {
  try {
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

// Comments out first, so a sentence that names an import cannot read as one.
function code(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

export function walk(entries: string[]): { files: Set<string>; unresolved: string[] } {
  const files = new Set<string>();
  const unresolved: string[] = [];
  const pending = [...entries];
  for (let file = pending.pop(); file !== undefined; file = pending.pop()) {
    if (files.has(file)) continue;
    files.add(file);
    if (!/\.(ts|tsx|js|mjs)$/.test(file)) continue;
    const text = code(file);
    for (const pattern of [IMPORT, REEXPORT]) {
      for (const [, typeOnly, spec] of text.matchAll(pattern)) {
        // A package is not this repository's code, and an `import type` never reaches a bundle.
        if (typeOnly || !spec || !(spec.startsWith("@/") || spec.startsWith("."))) continue;
        const base = spec.startsWith("@/") ? join(SRC, spec.slice(2)) : join(dirname(file), spec);
        const found = SUFFIXES.map((suffix) => base + suffix).find(isFile);
        if (found) pending.push(found);
        else unresolved.push(`${relative(SRC, file)} imports ${spec}`);
      }
    }
  }
  return { files, unresolved };
}
