#!/usr/bin/env node
/**
 * check-phone-scale — the phone shell uses her eight rungs and no ninth.
 *
 * THE DESKTOP LADDER WENT TO TEN ON 9 SEPTEMBER AND THIS ONE DID NOT, deliberately. `34` and `19`
 * are PageHead and the sentence under it, and the designer will not put a size on the phone she
 * has not drawn: "de telefoonschil raak ik niet aan ... check-phone-scale.mjs moet voor die twee
 * sporten dus niets afdwingen in plaats van iets te verzinnen". The phone is its own delivery and
 * will be its own source. So this ladder is not derived from the desktop one and must not be.
 *
 * R23: the phone reads the same eight sizes as the dashboard, one rung up for everything that is
 * READ — micro 10.5, label/tab 11.5, meta 13, row 17 — and the answer sizes 23 / 30 / 40 do not
 * move, because the rung exists for the legibility of small text and 30 → 40 would wrap a figure
 * on a 390px screen.
 *
 *     9 · 10.5 · 11.5 · 13 · 17 · 23 · 30 · 40
 *
 * 9 is the DESKTOP floor and has no place on the phone: the bottom rung there is 10.5. Everything
 * else on the ladder is allowed in the shell, because a shared component may legitimately render
 * at a desktop rung.
 *
 * WHY A GATE. "One step above the desktop" was read as an increment rather than as a rung by both
 * sides of this conversation — the designer proposed 12/13/15 and we reasoned our way to
 * 11.5/13/15, and the answer was 11.5/13/17, which the shell already had. A ninth size is easy to
 * add and impossible to see: it arrives as 11px on a weekday label or as `fontSize="8.5"` on an
 * SVG axis, and no class scan reads an SVG attribute at all. All three of those were live in the
 * shell when R23 landed.
 *
 * WHAT IT READS. `text-[Npx]` classes AND `fontSize="N"` attributes under src/components/mobile.
 * What it cannot see: a size coming from a shared class, a value computed at runtime, and
 * anything the phone inherits from a component that lives outside the shell.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = "src/components/mobile";
/** Her eight, minus the 9px desktop floor which the phone does not have. */
const LADDER = new Set([10.5, 11.5, 13, 17, 23, 30, 40]);
const SIZE = /text-\[(\d+(?:\.\d+)?)px\]|fontSize=["'](\d+(?:\.\d+)?)["']/g;

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(name)) out.push(p);
  }
  return out;
}

const findings = [];
const seen = new Map();

for (const file of walk(ROOT)) {
  readFileSync(file, "utf8")
    .split("\n")
    .forEach((line, i) => {
      for (const m of line.matchAll(SIZE)) {
        const v = parseFloat(m[1] ?? m[2]);
        seen.set(v, (seen.get(v) ?? 0) + 1);
        if (!LADDER.has(v)) {
          findings.push({
            file: relative(".", file),
            line: i + 1,
            size: v,
            text: line.trim().slice(0, 88),
          });
        }
      }
    });
}

if (findings.length) {
  console.error(`[phone-scale] ${findings.length} size(s) off her ladder in the phone shell:`);
  for (const f of findings) console.error(`  - ${f.file}:${f.line}  ${f.size}px\n      ${f.text}`);
  console.error(
    `\nThe ladder is ${[...LADDER].sort((a, b) => a - b).join(" · ")} (R23; 9px is the desktop\n` +
      "floor and the phone's bottom rung is 10.5). Move to the nearest rung — equal distance\n" +
      "rounds UP, since the whole point of the shift is legibility in the hand. If a surface\n" +
      "genuinely needs a ninth size, that is a question for the designer, not a class.",
  );
  process.exit(1);
}

console.log(
  `[phone-scale] ${[...seen.keys()].sort((a, b) => a - b).join(" · ")}px in the shell; all on her ladder`,
);
console.log(
  "  why this gate exists: a ninth size is invisible — it arrives as 11px on a weekday label or\n" +
    '  as fontSize="8.5" on an SVG axis, which no class scan reads at all. Three were live when\n' +
    "  R23 landed.",
);
