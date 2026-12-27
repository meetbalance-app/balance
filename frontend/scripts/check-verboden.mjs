#!/usr/bin/env node
/**
 * WAT ZIJ VERBIEDT — the gate that runs the other way round.
 *
 * The twelve design gates that came before this one all ask the same question: does the build
 * arrive at HER value? Palette, sign, tabular figures, phone scale, token literals, shadowed CSS —
 * every one of them measures our output against her specification and reports the distance.
 *
 * None of them can see what we do that she never asked for. A comparison that takes her markup as
 * the target is blind by construction to anything extra: there is nothing on her side to line the
 * extra thing up against, so it produces no difference and no gate fires. Twelve gates checking
 * that we arrive, and zero checking that we do not overshoot, is half a system.
 *
 * This is the other half. Her `toestanden.json` writes prohibitions down explicitly and in three
 * machine-readable shapes:
 *
 *   {bestaat: false, waarom: "…"}   a state that must not exist       (24 cells)
 *   "nooit": [ … ] | "…"            things a state must never do       (7 cells)
 *   "enDitVervalt": "…"             behaviour her new version retires  (1 cell)
 *
 * The gate reads all of them from her file — not from a list copied into this script — and runs
 * one assertion per cell we have taught it about. Adding a prohibition on her side adds a row
 * here automatically, and an unrecognised one is reported rather than skipped, because a gate
 * that quietly ignores what it does not understand is a gate that reads as coverage it does not
 * have.
 *
 * ── THE BOUNDARY, and it is the reason to state it here rather than in a commit message ───────
 *
 * This is COMPLETE over what she WRITES and, by definition, INCOMPLETE over what she FINDS.
 *
 * Every check below exists because a cell in her specification says "this must not happen". That
 * makes the set finite, enumerable and verifiable — and it makes it exactly as large as her
 * prose. Everything she would reject on sight but never wrote down is outside it: the report
 * builder, the settings sections, the 47 form files, every surface she has never been shown. No
 * amount of scripting reaches those; only her eyes do.
 *
 * So a green run here means one thing precisely: "we break none of the prohibitions she has
 * stated." It does not mean "she would approve of this build", and it must never be quoted as if
 * it did.
 */

import { readFileSync, existsSync } from "node:fs";
import { execSync } from "node:child_process";
import { join } from "node:path";

const ROOT = join(import.meta.dirname, "..", "..");
const SRC = join(ROOT, "frontend", "src");
const SPEC = join(ROOT, "private", "SPEC", "toestanden.json");

// ── reading her file ─────────────────────────────────────────────────────────────────────────

/** The value at a dotted path in her spec, or undefined. Used by checks that hang off a cell
 *  which states its rule in prose rather than in one of the three prohibition shapes. */
function at(spec, path) {
  return path.split(".").reduce((node, key) => (node == null ? node : node[key]), spec);
}

/** Every prohibition in her states file, as `{ path, kind, detail }`. */
function prohibitions(node, path = []) {
  const found = [];
  if (node && typeof node === "object" && !Array.isArray(node)) {
    if (node.bestaat === false) {
      found.push({ path: path.join("."), kind: "bestaat:false", detail: node.waarom ?? "" });
    }
    for (const [key, value] of Object.entries(node)) {
      if (key === "nooit" || key === "enDitVervalt") {
        found.push({
          path: [...path, key].join("."),
          kind: key,
          detail: Array.isArray(value) ? value.join(" · ") : String(value),
        });
      }
      found.push(...prohibitions(value, [...path, key]));
    }
  } else if (Array.isArray(node)) {
    node.forEach((v, i) => found.push(...prohibitions(v, [...path, String(i)])));
  }
  return found;
}

// ── looking at our tree ──────────────────────────────────────────────────────────────────────

/**
 * `git grep -n` over the frontend source, minus tests. A test file naming a forbidden pattern is
 * usually the test that PINS its absence, so counting it would make the gate fire on its own
 * proof — the same flaw that once made `check_scripts_reachable.py` pass on the very gap it was
 * built for.
 */
function hits(pattern, { include = "*.tsx", extra = "" } = {}) {
  try {
    const out = execSync(
      `git grep -nE ${JSON.stringify(pattern)} -- ${JSON.stringify(`frontend/src/**/${include}`)} ${extra}`,
      { cwd: ROOT, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] },
    );
    return out
      .split("\n")
      .filter(Boolean)
      .filter((line) => !/\.test\.tsx?:/.test(line))
      .map((line) => line.replace(/^frontend\//, ""));
  } catch {
    return []; // git grep exits 1 when nothing matches
  }
}

/**
 * COMMENTS ARE NOT CODE, and this gate learned that the hard way: its first green run was a red
 * one, because the comment explaining why `.card-interactive` had been DELETED contained the
 * words `.card-interactive` and `hover:-translate-y-px`. A probe that fires on the documentation
 * of its own fix teaches everyone to stop reading it. So the sheet is stripped of comments before
 * anything is matched — line numbers are preserved by blanking rather than removing.
 */
function cssHits(pattern) {
  const raw = readFileSync(join(SRC, "app", "globals.css"), "utf8");
  const stripped = raw.replace(/\/\*[\s\S]*?\*\//g, (block) => block.replace(/[^\n]/g, " "));
  const re = new RegExp(pattern);
  return stripped
    .split("\n")
    .map((line, i) => ({ line, n: i + 1 }))
    .filter(({ line }) => re.test(line))
    .map(({ line, n }) => `src/app/globals.css:${n}:${line.trim()}`);
}

// ── M2 · a gate runs against HER source before it judges ours ────────────────────────────────

const IJKPUNT = join(ROOT, "private", "SPEC", "ijkpunt", "BalanceDash.dc.html");
const REGELS = join(ROOT, "private", "SPEC", "regels.json");

/**
 * HER M2, and the reason it exists is this gate.
 *
 * R25 was written while she repaired a defect in her own board. She marked the two shapes she
 * changed — `merk` and `besturing` — and not the one that was already right, so the rule's own
 * count came out 0/1/1 and her ijkpunt failed the rule she had just written. Her note on the
 * pattern is the general form: whoever writes a rule while fixing a defect marks the defect and
 * forgets the healthy case, which is exactly the half a gate exists for.
 *
 * So: before this gate says anything about our tree, it runs the count against her source. A
 * failure here is a finding about the SPEC, not about the build, and it is reported that way —
 * otherwise it arrives as a phantom defect on our side and costs a round to trace back.
 */
function checkM2() {
  if (!existsSync(IJKPUNT) || !existsSync(REGELS)) return [];
  const html = readFileSync(IJKPUNT, "utf8");
  const found = [...html.matchAll(/data-orb="(\w+)"/g)].map((m) => m[1]);
  const spec = JSON.parse(readFileSync(REGELS, "utf8"));
  const rules = [];
  (function walk(n) {
    if (Array.isArray(n)) n.forEach(walk);
    else if (n && typeof n === "object") {
      if (n.id === "R25") rules.push(n);
      Object.values(n).forEach(walk);
    }
  })(spec);
  const wanted = rules[0]?.telling;
  if (!wanted) return [];
  const bad = [];
  for (const [role, n] of Object.entries(wanted)) {
    const got = found.filter((r) => r === role).length;
    if (got !== n) bad.push(`her ijkpunt carries ${got} × data-orb="${role}", R25 counts ${n}`);
  }
  return bad;
}

// ── the checks, one per cell of hers that we can test mechanically ────────────────────────────

/**
 * R25 lives here rather than in a gate of its own, because its operative half is a PROHIBITION:
 * "goud is van de meter en van het merk, NOOIT van een besturing." It is read from `regels.json`
 * instead of `toestanden.json`, so it is checked separately from the cell loop below.
 *
 * She found this in her own board: the ijkpunt drew three orb shapes and the two small ones both
 * sat at 65% gold — a brand mark and a SEND BUTTON, each showing a stand. Three golds on one
 * screen, one of them data. Her own "nooit twee meters tegelijk" was already broken in her own
 * drawing, and she changed the drawing.
 */
function checkR25() {
  const orbs = hits("data-orb=", { include: "*" });
  const roles = orbs.flatMap((line) => [...line.matchAll(/data-orb=\{?"?(\w+)/g)].map((m) => m[1]));
  const bad = [];
  // A control must never render orb material. Our send button is a `.btn-primary`, which carries
  // no gold at all — the compliant shape, and this asserts it stays that way.
  const gilded = hits('type="submit"[^>]*bal-orb|bal-orb[^>]*type="submit"', { include: "*" });
  if (gilded.length) bad.push(...gilded.map((l) => `a control made of orb material: ${l}`));
  const meters = roles.filter((r) => r === "meter" || r === "role").length;
  if (roles.length && !roles.includes("merk") && meters > 1) {
    bad.push(`${meters} elements marked "meter" — her count is exactly one`);
  }
  return bad;
}

const CHECKS = [
  {
    cell: "kaart.hover.nooit",
    says: "de kaart tilt niet op en beweegt niet — hij is geen knop",
    find: () => {
      // Declared-but-unused still counts: the name invites the next caller, and CSS that exists
      // is CSS that ships. `.card-interactive` is exactly that case.
      const declared = cssHits("\\.card-interactive");
      if (!declared.length) return [];
      const lifts = cssHits("hover:-translate-y|hover:scale|hover:.*translateY");
      return lifts.length ? [...declared, ...lifts] : [];
    },
  },
  {
    cell: "kaart.actief",
    says: "een kaart is geen knop; er is geen ingedrukte staat",
    find: () => hits("className=[^>]*\\bcard\\b[^>]*active:(scale|shadow|translate)"),
  },
  {
    cell: "knop.actief.nooit",
    says: "geen scale() — druk verlaagt, verkleint niet",
    find: () => [
      ...hits("active:scale-", { include: "*" }),
      ...cssHits("active:scale-|:active[^}]*scale\\("),
    ],
  },
  {
    cell: "kaart.laden.nooit",
    says: "spinner, percentage",
    // A spinner INSIDE a card body. Buttons are a separate cell (`knop.laden`) and a separate
    // question that is open with her, so this deliberately does not count them.
    find: () => hits("<(Loader2|Spinner)[^>]*/>\\s*\\n?\\s*</(CardBody|section)>"),
  },
  {
    cell: "kaart.geselecteerd",
    says: "kaarten worden niet geselecteerd — alleen gesleept",
    find: () => hits("data-kaart[^>]*aria-selected|\\bcard\\b[^>]*aria-selected"),
  },
  {
    cell: "rij.actief",
    says: "een rij navigeert; er is geen ingedrukte staat gemeten",
    find: () => hits("<(li|tr)[^>]*active:(bg-|scale|shadow)"),
  },
  {
    cell: "meter.hover",
    says: "een meter is geen besturing",
    // A native tooltip on a bar or a segment: the browser announcing a control where there is
    // none. Her whole ijkpunt carries five `title=` attributes and all five are on controls.
    find: () => hits('<(i|span)[^>]*(role="presentation"|aria-hidden)[^>]*title='),
  },
  {
    cell: "lade.fout.nooit",
    says: "een score van 0/100, een lege meter of € 0 — dat zijn metingen, en er is niet gemeten",
    // The shape that produced the defect: a hook answering a failed fetch with a number.
    find: () => hits("return \\{[^}]*total: 0[^}]*\\}", { include: "*.ts" }),
  },
  {
    // The cell moved from a `{bestaat:false}` GAP to a stated rule in v4.11 — and this gate found
    // that itself, by reporting that a check had outlived the cell it enforced. What it asserts
    // now is the half that is still a prohibition: never a stack.
    cell: "toast.stapelen.regel",
    says: "één toast tegelijk",
    find: () => hits("toasts?: *[A-Za-z]+\\[\\]|setToasts", { include: "*.tsx" }),
  },
];

// ── run ──────────────────────────────────────────────────────────────────────────────────────

function main() {
  if (!existsSync(SPEC)) {
    // Her specification is not in the public tree. Without it this gate has nothing to read, and
    // saying so is the only honest outcome — a silent pass would be indistinguishable from a
    // clean run, which is the failure mode this whole file exists to argue against. It said
    // SKIPPED and exited 0, and design-check.mjs printed that as PASS; 66 is NOT RUN there (#1592).
    console.log("NOT RUN — her toestanden.json is not present in this checkout.");
    console.log("  The gate reads her prohibitions from the spec rather than from a copy in the");
    console.log("  script, so without the file there is nothing to check and nothing to claim.");
    return 66;
  }

  const spec = JSON.parse(readFileSync(SPEC, "utf8"));
  const cells = prohibitions(spec);
  const known = new Set(CHECKS.map((c) => c.cell));
  const untested = cells.filter((c) => !known.has(c.path));

  let failed = 0;

  const m2 = checkM2();
  if (m2.length) {
    console.log("[verboden] ✗ M2 — a gate must pass against HER source before it judges ours");
    for (const line of m2) console.log(`      ${line}`);
    console.log("      This is a finding about the SPEC, not about the build. Send it back.");
    failed += 1;
  } else {
    console.log("[verboden] M2 — R25's count holds against her ijkpunt before we check ours");
  }

  const r25 = checkR25();
  if (r25.length) {
    console.log(
      '[verboden] ✗ R25 — "goud is van de meter en van het merk, nooit van een besturing"',
    );
    for (const line of r25) console.log(`      ${line}`);
    failed += 1;
  }

  for (const check of CHECKS) {
    const stated = at(spec, check.cell);
    const cell =
      cells.find((c) => c.path === check.cell) ??
      // A cell can state its rule as prose instead of a `nooit` list — `toast.stapelen.regel` is
      // one, promoted from a measured gap to a stated rule in v4.11. Still anchored to her file,
      // so the staleness check below still fires if she moves or removes it.
      (typeof stated === "string" ? { path: check.cell, kind: "regel", detail: stated } : null);
    if (!cell) {
      console.log(`[verboden] ✗ ${check.cell} — this cell is GONE from her spec.`);
      console.log("    A check outlives the rule it enforces and then enforces our memory of it.");
      console.log("    Re-read the cell before deleting the check: she may have moved it.");
      failed += 1;
      continue;
    }
    const found = check.find();
    if (found.length) {
      console.log(`[verboden] ✗ ${check.cell} — "${cell.detail || check.says}"`);
      for (const line of found.slice(0, 8)) console.log(`      ${line}`);
      if (found.length > 8) console.log(`      … and ${found.length - 8} more`);
      failed += 1;
    }
  }

  console.log(
    `[verboden] ${cells.length} prohibitions in her spec · ${CHECKS.length} mechanically checked · ` +
      `${failed} broken`,
  );

  if (untested.length) {
    // Reported every run, on purpose. The number is the gate's own coverage, and a gate that
    // hides its coverage reads as more than it is.
    console.log(
      `\n  ${untested.length} prohibition(s) her spec states that this gate does NOT check:`,
    );
    for (const c of untested) console.log(`    · ${c.path} — ${String(c.detail).slice(0, 84)}`);
    console.log(
      '\n  Most are not mechanically decidable ("niet ontworpen", "n.v.t.", a measured gap she\n' +
        "  has not filled). They are listed rather than filtered so the coverage is visible.",
    );
  }

  console.log(
    "\n  WHAT A GREEN RUN MEANS, exactly: we break none of the prohibitions she has WRITTEN.\n" +
      "  It is complete over her spec and, by definition, incomplete over her judgement — the\n" +
      "  report builder, the settings sections and every surface she has never been shown are\n" +
      "  full of choices no script can weigh. Green here is not her approval.",
  );

  return failed ? 1 : 0;
}

process.exit(main());
