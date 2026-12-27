/**
 * One lone quote must not hide every i18n key after it in the same file (#721).
 *
 * `scripts/check_i18n_key_usage.py` decides which keys in `en.json` nothing renders. Its first
 * version paired `"…"` with a regex over the whole file text — no notion of a comment or a regex
 * literal — so one `"` in a character class such as `/[\\/:*?"<>|]+/g`, or in a comment that
 * names the glyph, flipped the parity of every quote after it. Every `t("…")` further down the
 * file then read as rendered by nothing: fourteen keys in one file, the day three identical
 * `.replace()` blocks became one. The quiet side of the same instrument: a key quoted only in a
 * comment, or only inside a regex, counted as rendered while nothing drew it.
 *
 * This runs the REAL scanner — the script itself, copied into a throwaway repo layout with one
 * fixture source and a dictionary of a few keys — through its own `--list`, and reads which keys
 * it calls dead. Nothing here re-implements the scan.
 */
import { describe, expect, it } from "vitest";
import { spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SCANNER = join(__dirname, "..", "..", "..", "scripts", "check_i18n_key_usage.py");

/** `en.json`'s shape for a few dotted keys: one namespace deep, the text is the key itself. */
function dictionary(...keys: string[]): Record<string, Record<string, string>> {
  const en: Record<string, Record<string, string>> = {};
  for (const key of keys) {
    const dot = key.indexOf(".");
    (en[key.slice(0, dot)] ??= {})[key.slice(dot + 1)] = `text of ${key}`;
  }
  return en;
}

/** The keys the real scanner reports dead for one fixture source over one dictionary. */
function deadKeys(source: string, en: Record<string, Record<string, string>>): string[] {
  const root = mkdtempSync(join(tmpdir(), "i18n-key-scan-"));
  try {
    // The script locates the repo from its own path: `<repo>/scripts/<script>` reads
    // `<repo>/frontend/src` and the dictionary under it, so the copy gets that layout.
    mkdirSync(join(root, "scripts"));
    copyFileSync(SCANNER, join(root, "scripts", "check_i18n_key_usage.py"));
    const messages = join(root, "frontend", "src", "lib", "i18n", "messages");
    mkdirSync(messages, { recursive: true });
    writeFileSync(join(messages, "en.json"), JSON.stringify(en));
    writeFileSync(join(root, "frontend", "src", "fixture.tsx"), source);
    const run = spawnSync("python3", [join(root, "scripts", "check_i18n_key_usage.py"), "--list"], {
      encoding: "utf8",
    });
    expect(run.status, `${run.stdout}\n${run.stderr}`).toBe(0);
    // `--list` prints each dead key on its own line, indented by two spaces, then a summary.
    return run.stdout.split("\n").flatMap((line) => {
      const dead = /^ {2}(\S+)$/.exec(line)?.[1];
      return dead === undefined ? [] : [dead];
    });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

// The two shapes from the issue, each a perfectly ordinary line of TypeScript.
const QUOTE_IN_REGEX_CLASS = '  const clean = raw.replace(/[\\\\/:*?"<>|]+/g, " ").trim();';
const QUOTE_IN_COMMENT = '  // A file name may not carry a " glyph, so strip it before use.';

// `ghost.never` is quoted nowhere in any fixture: it is the control that proves the scanner is
// still reporting dead keys at all, so an empty list can never pass as "everything rendered".
const CONTROL = "ghost.never";

describe("the i18n key scan reads code, not quotes", () => {
  it("finds a key that follows a quote inside a regex character class", () => {
    const source = [
      "export function fileName(raw: string, t: (key: string) => string): string {",
      QUOTE_IN_REGEX_CLASS,
      '  return clean || t("namespace.key");',
      "}",
    ].join("\n");
    expect(deadKeys(source, dictionary("namespace.key", CONTROL))).toEqual([CONTROL]);
  });

  it("finds a key that follows a quote inside a comment line", () => {
    const source = [
      "export function fileName(raw: string, t: (key: string) => string): string {",
      QUOTE_IN_COMMENT,
      '  return raw.trim() || t("namespace.key");',
      "}",
    ].join("\n");
    expect(deadKeys(source, dictionary("namespace.key", CONTROL))).toEqual([CONTROL]);
  });

  it("finds a key between the two, and one that follows both", () => {
    // Two stray quotes flip the parity twice, so a key AFTER both was found even by the quote
    // pairer — measured: this case passed against the old scanner with only the last key. The
    // key between the two strays is the one that shows the fault, and it is required as well.
    const source = [
      "export function fileName(raw: string, t: (key: string) => string): string {",
      QUOTE_IN_COMMENT,
      '  const fallback = t("between.key");',
      QUOTE_IN_REGEX_CLASS,
      '  return clean || fallback || t("namespace.key");',
      "}",
    ].join("\n");
    expect(deadKeys(source, dictionary("between.key", "namespace.key", CONTROL))).toEqual([
      CONTROL,
    ]);
  });

  it("does not count a key as rendered when it is quoted only in a comment, a regex or another string", () => {
    const source = [
      '// The label used to be t("ghost.comment") before the rename.',
      'const pattern = /"ghost.regex"/;',
      "const quoted = '\"ghost.nested\"';",
      'export const label = t("namespace.key");',
    ].join("\n");
    expect(
      deadKeys(
        source,
        dictionary("namespace.key", "ghost.comment", "ghost.regex", "ghost.nested", CONTROL),
      ),
    ).toEqual(["ghost.comment", "ghost.nested", CONTROL, "ghost.regex"]);
  });

  it("still reads single quotes, backticks and an interpolated namespace", () => {
    const source = [
      "const a = t('single.key');",
      "const b = t(`tick.key`);",
      "const c = t(`held.${suffix}`);",
      'const d = `${flag ? "nested.key" : ""}`;',
    ].join("\n");
    expect(
      deadKeys(
        source,
        dictionary("single.key", "tick.key", "held.anything", "nested.key", CONTROL),
      ),
    ).toEqual([CONTROL]);
  });
});
