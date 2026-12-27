/**
 * The INVENTORY: her SPEC's artefacts against what this harness measures.
 *
 * WHY THIS EXISTS, stated plainly because the reason is a repeated failure. Four times a report
 * said a surface was done and the owner found something the measurement never looked at — by
 * opening the folder himself. Every one of those reports was accurate about what the probe
 * compared. That is the problem: the probe's reach was the denominator, so growing the numerator
 * looked like progress. This module moves the denominator out of the tool and into her delivery.
 *
 * AND THE DENOMINATOR MOVED AGAIN, which is the whole reason this file was rewritten. It used to
 * read the old `BRONNEN.md` and report "ten of nineteen loose design files unmeasured". Her v4.3
 * specification retired that list outright: the forty loose files now sit in `studies/`, each
 * with a header that says "STUDIE — GEEN REFERENTIE", and `SPEC.md`'s source order names them at
 * rank four with "GEEN BRON". Measuring against them would be measuring against documents she has
 * marked as trailing the ijkpunt — the exact mistake R22 exists to stop.
 *
 * So the source set is now her five artefacts and the ijkpunt they describe:
 *
 *   ijkpunt/BalanceDash.dc.html   what the board draws — rank 2, and rank 1 for anything visible
 *   waarden.json                  a READING of the ijkpunt; where they differ, the reading is wrong
 *   regels.json                   R0-R23, with `tellingBron` saying which carry a countable test
 *   kaarten.json                  the fifteen cards, the five without a reference, the states table
 *   toestanden.json               thirteen components x every state, with {bestaat:false} where none
 *   afwijkingen.json              her register of deliberate deviations (v4.4, A1–A36), the one
 *                                 source the gates cite by number; anything else that differs is a defect
 *
 * WHAT IT REPORTS. For each artefact, whether anything in this harness measures against it, and
 * by what. A "no" here is not a failure — several are prose that no probe can read — but an
 * UNSTATED no is, because that is how a gap becomes invisible.
 *
 * WHAT IT CANNOT SEE, so a green run is not read as more than it is:
 *  - whether an artefact is measured WHOLE. `toestanden.json` holds thirteen components and this
 *    counts it as covered when one of them is checked.
 *  - whether the measurement is right. It reads names, not results.
 *  - whether an artefact was WHOLE at the moment it was read. Her SPEC directory is outside this
 *    repo and is replaced wholesale when she delivers, so a run inside that window sees a file
 *    mid-write. That is reported as unreadable, never as uncovered.
 *  - her fourteen React files, which have no rendered counter-surface — listed, never counted.
 */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { loadConfig } from "./config.mjs";

/** Artefacts, and what in this harness measures against each. */
const ARTEFACTS = [
  {
    file: "ijkpunt/BalanceDash.dc.html",
    measuredBy: ["audit.mjs (the board, both themes)", "component.mjs (eight surfaces)"],
  },
  {
    file: "waarden.json",
    measuredBy: ["check-palette.mjs (R5, R5b — the ladders)", "check-token-literals.mjs"],
  },
  {
    file: "regels.json",
    measuredBy: [
      "check-palette.mjs (R5, R5b)",
      "check-caption-figures.mjs (R21, the 10.5 rung)",
      "check-phone-scale.mjs (R23)",
      "check-amount-sign.mjs (R11)",
      "utils-axis.test.ts (R18b, the reading-line budget)",
    ],
  },
  { file: "kaarten.json", measuredBy: [] },
  { file: "toestanden.json", measuredBy: [] },
  { file: "afwijkingen.json", measuredBy: ["verdicts.mjs (the deliberate-deviation table)"] },
];

/** Her working React, which has no rendered surface to compare against. */
const CODE_WITHOUT_A_SURFACE = [
  "code/react/{Kaart,KaartKop,Antwoord}.jsx — reconstructed; reference for sizes and behaviour",
  "code/{meters,Orb,Lade,Veld}.jsx — the four she says prose catches badly",
];

/** The JSON error a spec artefact carries, or null when it reads. Her files are rank-1 sources;
 *  one that cannot be parsed is a delivery problem, not a coverage gap. */
function parseError(path) {
  try {
    JSON.parse(readFileSync(path, "utf8"));
    return null;
  } catch (err) {
    return err.message;
  }
}

function main() {
  /* HER DELIVERY IS ON ONE BOX (#1592). `loadConfig()` throws without local.config.json, which is
     gitignored, so on a runner or a contributor's clone this gate crashed and took `design:check`
     red with it — the moment CI began to run that. It says NOT RUN instead, the status
     design-check.mjs lists as not measured rather than as a pass. */
  if (!existsSync(new URL("local.config.json", import.meta.url))) {
    console.log(
      "NOT RUN — no harness/design/local.config.json on this box, so her delivery is not here to take inventory of.",
    );
    process.exit(66);
  }
  const cfg = loadConfig();
  const specRoot = dirname(dirname(cfg.refHtml));

  console.log("== SPEC v4.3 — her artefacts against what this harness measures ==\n");

  /* TWO COUNTERS, BECAUSE THERE ARE TWO FACTS.
     `notMeasured` is OUR backlog: her artefact is there and it reads, and we have not wired a
     probe to it yet. That is coverage, it ratchets, and it is what BASELINE floors.
     `undeliverable` is HERS: the file is absent, or it does not parse. That is not coverage at
     all -- there is nothing to measure against -- so counting it toward a coverage floor says
     something untrue about our work and blocks the build on a fact we cannot act on.

     They used to share one list, and the comment below has said "reported, not fatal" about the
     broken case since it was written. It never was: BASELINE sits AT the count of genuinely
     unmeasured artefacts, so any missing or unparseable file made it three against a floor of
     two and exited 1. The comment described the intent and the code did the opposite.

     It is not hypothetical either. Her SPEC directory lives outside this repo and is replaced
     wholesale when she delivers -- on 20 August 2026 that rewrite took about four seconds, and
     two pushes inside that window failed here on a file that was mid-write. Reading a moving
     directory is the harness's job; failing the build over the moment it moved is not. */
  const notMeasured = [];
  const undeliverable = [];
  for (const { file, measuredBy } of ARTEFACTS) {
    const there = existsSync(join(specRoot, file));
    /* DOES IT EVEN PARSE. `kaarten.json` -- her canonical spec for all fifteen cards, their
       answers, their reading lines and the whole card x state table -- has been sitting here
       marked NOT MEASURED for weeks, and we read that as "no gate wired up yet". It was a
       missing comma on line 203: the file has never been valid JSON, so no gate COULD read it.
       A broken artefact and an unwired one looked identical in this output, and the difference
       is the whole point: one is our backlog, the other is a delivery to send back. */
    const broken = there && file.endsWith(".json") && parseError(join(specRoot, file));
    const mark = !there
      ? "MISSING"
      : broken
        ? "BROKEN"
        : measuredBy.length
          ? "measured"
          : "NOT MEASURED";
    console.log(`  ${mark.padEnd(12)} ${file}`);
    if (broken) console.log(`               !! not valid JSON: ${broken}`);
    for (const by of measuredBy) console.log(`               <- ${by}`);
    if (!there) undeliverable.push(`${file} — absent from the delivery`);
    else if (broken) undeliverable.push(`${file} — not valid JSON: ${broken}`);
    else if (!measuredBy.length) notMeasured.push(file);
  }

  /* HER SEVENTEEN REFERENCES, and what measures each.
     This block used to say `studies/` is NOT A SOURCE, on a premise she RETRACTED: her own
     referenties.md now reads "Met 'GEEN BRON' op alle 40 hadden de panelen, de modal, de menus,
     de dialogen en de assistent geen enkele visuele bron — terwijl ze gewoon gebouwd zijn, en
     gebouwd naar precies die bestanden." Seventeen of those files now carry a REFERENTIE header
     with an explicit range, and the gate that exists to count unopened sources was telling itself
     they were not sources. Twelve had no comparison at all and nothing said so.

     The disposition per reference lives in `referenties.json`, which is TRACKED — the case list
     itself is in `local.config.json` and gitignored, so which surfaces are compared was a
     per-machine fact nobody could review. A reference that quietly loses its case shows up here. */
  const manifest = new URL("referenties.json", import.meta.url).pathname;
  if (!existsSync(manifest)) {
    console.log("\n  HER REFERENCES: referenties.json is missing — the disposition is unknown.");
  } else {
    const refs = JSON.parse(readFileSync(manifest, "utf8"));
    const rows = Object.entries(refs).filter(([k]) => !k.startsWith("_"));
    const by = {};
    for (const [, v] of rows) by[v.disposition] = (by[v.disposition] ?? 0) + 1;
    console.log(
      `\n  HER REFERENCES: ${rows.length} named, ` +
        Object.entries(by)
          .map(([k, n]) => `${n} ${k}`)
          .join(" · "),
    );
    for (const [name, v] of rows) {
      if (v.disposition === "case") continue;
      const who = v.by ? ` <- ${v.by}` : "";
      console.log(`    ${v.disposition.padEnd(13)} ${name}${who}`);
      if (v.disposition === "incomparable")
        console.log(`                  ${String(v.why).slice(0, 96)}…`);
    }
    const naked = rows.filter(
      ([, v]) =>
        (v.disposition === "case" && !v.case) ||
        ((v.disposition === "covered" || v.disposition === "gate") && !v.by) ||
        (v.disposition === "incomparable" && !v.why),
    );
    if (naked.length) {
      console.error(
        `\n[bronnen] ${naked.length} reference(s) claim a disposition without naming what backs ` +
          `it: ${naked.map(([k]) => k).join(", ")}. A "covered" with nothing named is a gap ` +
          "wearing a verdict.",
      );
      process.exitCode = 1;
    }
  }

  console.log("\n  NO RENDERED COUNTERPART:");
  for (const line of CODE_WITHOUT_A_SURFACE) console.log(`               ${line}`);

  /* SAID OUT LOUD AND NOT COUNTED. An artefact we cannot read is a delivery to send back, and it
     stays visible on every run until it is -- but it does not fail this gate, because nothing
     here can fix it and a build blocked on someone else's file is a build people learn to skip
     with --no-verify. */
  if (undeliverable.length) {
    console.log(`\n  !! ${undeliverable.length} artefact(s) COULD NOT BE READ:`);
    for (const u of undeliverable) console.log(`     - ${u}`);
    console.log(
      "     Not counted against the coverage floor: there is nothing there to measure against.\n" +
        "     If this appears once and then clears, her SPEC directory was being replaced while\n" +
        "     this ran. If it persists, the delivery is broken and goes back to her.",
    );
  }

  if (notMeasured.length > BASELINE) {
    console.error(
      `\n[bronnen] ${notMeasured.length} artefact(s) unmeasured, above the floor of ${BASELINE}:\n` +
        notMeasured.map((u) => `  - ${u}`).join("\n") +
        "\n\nLower the floor as coverage lands; never raise it to make a run pass.",
    );
    process.exit(1);
  }

  console.log(
    `\n[bronnen] ${notMeasured.length} of ${ARTEFACTS.length} artefact(s) unmeasured (floor ${BASELINE})` +
      (undeliverable.length ? `, ${undeliverable.length} unreadable (not counted)` : "") +
      ".",
  );
  if (notMeasured.length) {
    for (const u of notMeasured) console.log(`  still unmeasured: ${u}`);
  }
}

/**
 * Unmeasured artefacts at the last measurement — the ratchet's floor.
 *
 * Two: `kaarten.json` and `toestanden.json`. Lower it as coverage lands; never raise it.
 *
 * WHAT IT DOES NOT COUNT, said here because a floor that quietly covers two different things is
 * how this gate came to fail on a file being written: an artefact that is ABSENT or UNPARSEABLE
 * is not unmeasured, it is unreadable. Those are listed above the summary and never reach this
 * number. The floor is a statement about OUR coverage and nothing else.
 */
const BASELINE = 2;

if (import.meta.url === `file://${process.argv[1]}`) main();
