#!/usr/bin/env node
/**
 * HER RADIUS LADDER ON THE BUILDER — 14 / 9 / 3, as a gate (NALOOPLIJST §13.2, AUDIT A2).
 *
 * Her audit of 3 September found the builder drawing carrying a ladder of its own — `--r: 12px`
 * and `--r2: 8px` against `--r: 14px` and `--r2: 9px` in `tokens.css` — and ruled it a fault, not
 * a choice: "Kleur en maat zijn rang 1 en dit document overrijdt dat nooit." The drawing moved to
 * 14 and 9. The code kept both ladders side by side: four builder surfaces still sat on the
 * rejected 12 and 8 on 14 September 2026, and the status readers marked the rule GEBOUWD with no
 * gate, on the strength of the tokens alone.
 *
 * WHAT THIS READS. The ladder OUT of `globals.css` (`--r`, `--r2`, `--r3`), so it cannot drift
 * from the tokens; and every radius the builder spells on a surface — `rounded-[Npx]` in a class
 * string, `borderRadius: N` in a style — and refuses the two values of the rejected ladder, 12 and
 * 8. Every other literal is a shape decision measured off a drawing (chips at 6, marks at 2 and 3)
 * and is not this gate's question; `check-type-ladder.mjs` asks about size the same way.
 *
 * Run from `frontend/`:  node scripts/check-radius-ladder.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

export const ROOT = "src/components/reports/builder";
export const TOKENS = "src/app/globals.css";
/** Her three rungs, read from the tokens; the gate refuses to run on any other ladder. */
export const LADDER = { "--r": 14, "--r2": 9, "--r3": 3 };
/** The rejected ladder of AUDIT A2: a builder surface on either value is the fault she named. */
export const REJECTED = new Set([12, 8]);

const CLASS_RADIUS = /\brounded(?:-[trbl]{1,2})?-\[\s*(\d+(?:\.\d+)?)px\s*\]/g;
const STYLE_RADIUS = /\bborderRadius\s*:\s*(?:"(\d+(?:\.\d+)?)px"|(\d+(?:\.\d+)?)\b)/g;

export function ladderIn(css) {
  const found = {};
  for (const m of css.matchAll(/^\s*(--r[23]?)\s*:\s*(\d+)px\s*;/gm)) found[m[1]] = Number(m[2]);
  return found;
}

/** Comments blanked, never removed, so a line number in a finding still names the line. */
function decomment(src) {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/^(\s*)\/\/.*$/gm, "$1");
}

export function sitesIn(source) {
  const out = [];
  const lines = decomment(source).split("\n");
  for (let i = 0; i < lines.length; i++) {
    for (const re of [CLASS_RADIUS, STYLE_RADIUS]) {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(lines[i])) !== null) {
        const px = Number(m[1] ?? m[2]);
        if (REJECTED.has(px)) out.push({ line: i + 1, token: m[0], px });
      }
    }
  }
  return out;
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(p);
  }
  return out;
}

function main() {
  const rungs = ladderIn(readFileSync(TOKENS, "utf8"));
  const findings = [];
  for (const [name, px] of Object.entries(LADDER)) {
    if (rungs[name] !== px) {
      findings.push({
        file: TOKENS,
        line: 0,
        token: `${name}: ${rungs[name] ?? "absent"}px`,
        why: `her ladder says ${px}px`,
      });
    }
  }
  let sites = 0;
  for (const file of walk(ROOT)) {
    for (const s of sitesIn(readFileSync(file, "utf8"))) {
      findings.push({
        file,
        line: s.line,
        token: s.token,
        why: `${s.px}px is the rejected ladder`,
      });
    }
    sites += 1;
  }
  if (findings.length === 0) {
    console.log(
      `[radius-ladder] ${sites} builder file(s), none on the rejected 12/8; ${TOKENS} carries 14 / 9 / 3.`,
    );
    return 0;
  }
  console.error(`[radius-ladder] ${findings.length} radius value(s) off her ladder:\n`);
  for (const f of findings) console.error(`  - ${f.file}:${f.line}  ${f.token}   (${f.why})`);
  console.error(`
Fix: a surface takes --r (14, \`rounded-card\`), a control takes --r2 (9, \`rounded-[9px]\`), a mark
takes --r3 (3). 12 and 8 were the builder drawing's own ladder and she withdrew it (AUDIT A2).`);
  return 1;
}

if (process.argv[1] && /check-radius-ladder\.mjs$/.test(process.argv[1])) {
  process.exit(main());
}
