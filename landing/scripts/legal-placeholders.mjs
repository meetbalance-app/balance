/**
 * The placeholders still open in one document of src/legal.ts (#487).
 *
 * vite.config.ts reads them before it builds the privacy page, and refuses the build while one is
 * open: a detail nobody has supplied, or a sentence the lawyer has not written, must not go live,
 * marked or not. The source is read as text, because the build config cannot load legal.ts itself
 * (it reads `import.meta.env`, which only exists inside the bundle). A placeholder is what legal.ts
 * calls one: capitals between square brackets, as in `[FULL NAME]`.
 */

const PLACEHOLDER = /\[[A-Z][A-Z0-9 ,:.\/-]*\]/g;

/** Each placeholder still open in the document `doc` (`PRIVACY`, `TERMS`, `IMPRESSUM`), once. */
export function openPlaceholders(source, doc) {
  const start = source.search(new RegExp(`^const ${doc}: LegalDoc = \\{$`, "m"));
  if (start < 0) throw new Error(`src/legal.ts has no \`const ${doc}: LegalDoc = {\` — the document the build reads`);
  const end = source.indexOf("\n};\n", start);
  if (end < 0) throw new Error(`src/legal.ts: the document ${doc} has no closing \`};\``);
  return [...new Set(source.slice(start, end).match(PLACEHOLDER) ?? [])];
}
