#!/usr/bin/env node
/**
 * check-empty-sentences — a card that is waiting for data says WHEN, not just that it is empty.
 *
 * HER RULE, from `Balance - lege kaarten.dc.html`: twenty-one cards, each typed `wacht` (waiting —
 * one sentence naming the MECHANISM, no button), `doe` (asks for an action — one sentence, one
 * button) or `verberg` (the card removes itself). A waiting card's sentence names the threshold
 * that will end the wait: "Trends hebben drie maanden nodig — nog twee te gaan", "Na twee volle
 * weken", "De eerste vergelijking staat er op 1 augustus".
 *
 * WHY THIS GATE IS NARROWER THAN THAT RULE, and the narrowing is the point. The obvious gate —
 * "every empty sentence must contain a number" — FAILS HER OWN COPY. Measured against her table:
 * 13 of her 21 sentences carry a digit or a numeral, and 8 do not, because for those a number
 * would be wrong. "Deze kaart is leeg als het goed gaat" is the whole message; "Verschijnt zodra
 * je een beleggingsrekening koppelt" is a condition, not a count. She warned about exactly this
 * shape in her round-15 answer, about a different gate: "mijn eigen voorbeeld zou erdoor zakken —
 * een poort die op /\d/ toetst keurt de Nederlandse zin af en laat de Engelse door."
 *
 * So this does not judge quality. It catches ONE thing: a card-level empty sentence that says
 * only that something is absent, with no when and no what-to-do. `Nog geen portefeuille
 * gekoppeld.` is a full stop where her rule wants a next step.
 *
 * WHICH KEYS. Our own convention, not a guess: `CardEmpty` takes `emptyLine`, `emptyHint` and
 * `emptyMechanism`, which are the card-level sentences. A bare `empty` / `emptyTitle` /
 * `emptyBody` is a LIST that has nothing in it — "Er zijn geen regels gedefinieerd" is correct
 * and complete, and a threshold there would be an invention.
 *
 * ACCEPTED BY NAME. A sentence she chose to end at the absence itself is not a full stop where a
 * next step belongs, so `ACCEPTED` names it by key and by her words, citing her answer: today only
 * the notifications line, "Niets dat je aandacht vraagt." (her answer A13, #2181).
 *
 * NOT COVERED (printed as `NIET GEDEKT`), because a gate that does not name its reach goes blind:
 *  - it reads `nl.json` only. The other 21 locales come from the same key through the i18n
 *    workflow, so a bad sentence is bad in all of them and a good one is judged here once.
 *  - it cannot tell a TRUE threshold from a plausible-sounding one. "Zodra er gegevens zijn" and
 *    "Zodra er twee maanden zijn" both pass the shape test; only the second is what she asks for,
 *    and only a reader can tell them apart.
 *  - the `wacht` / `doe` / `verberg` typing itself is not checked — whether a card that should
 *    hide instead shows an empty state is a question for the card, not for its copy.
 *
 * Exit 1 on findings, 0 on pass. stdlib only.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

/** The card-level sentence keys — `CardEmpty`'s own three. */
const CARD_SENTENCE = /\.(emptyLine|emptyHint|emptyMechanism)$/;

/**
 * A sentence that carries a NEXT STEP: a threshold, a period, a condition or an instruction.
 *
 * Calibrated against her twenty-one, not invented: every one of them matches this, including the
 * eight that carry no number at all. A digit, a numeral written out, a unit of time, or a verb
 * that tells the reader what to do.
 */
const HAS_A_NEXT_STEP = new RegExp(
  [
    String.raw`\d`, // any digit, as in her own example "drie maanden nodig — nog 2 te gaan"
    String.raw`\b(?:één|een|twee|drie|vier|vijf|zes|zeven|acht|negen|tien|twaalf)\b`,
    String.raw`\b(?:eerste|tweede|derde|vierde|volle|volledige)\b`,
    String.raw`\b(?:maand|maanden|week|weken|dag|dagen|jaar)\b`,
    String.raw`\bzodra\b|\bvanaf\b|\bna\b|\bwanneer\b`, // a condition
    // An instruction, by STEM rather than by exact form: "toe te voegen" is every bit as much a
    // next step as "voeg toe", and the first version of this list missed it.
    String.raw`\b(?:koppel|voeg|stel|kies|begin|zet|maak|ga|open|selecteer|verdeel)\w*\b`,
  ].join("|"),
  "i",
);

function* walk(node, path = "") {
  for (const [k, v] of Object.entries(node)) {
    if (v && typeof v === "object") yield* walk(v, path + k + ".");
    else if (typeof v === "string") yield [path + k, v];
  }
}

/**
 * The sentences she chose to end at what is absent, each under its own key and in her words, with
 * her answer as the reason. A key here whose words change is judged again.
 */
export const ACCEPTED = {
  "alerts.emptyLine": {
    text: "Niets dat je aandacht vraagt.",
    why: "her answer A13 of 5 October 2026 (#1280, #2181): the card says only the first sentence; the second explained the design to the reader",
  },
};

/** Every card sentence in `messages` that names no next step and is not one of hers. */
export function findingsIn(messages) {
  const findings = [];
  for (const [key, text] of walk(messages)) {
    if (!CARD_SENTENCE.test(key)) continue;
    if (ACCEPTED[key]?.text === text) continue;
    if (!HAS_A_NEXT_STEP.test(text)) findings.push({ key, text });
  }
  return findings;
}

function main() {
  const nl = JSON.parse(readFileSync(join(ROOT, "src/lib/i18n/messages/nl.json"), "utf8"));
  const checked = [...walk(nl)].filter(([key]) => CARD_SENTENCE.test(key)).length;
  const findings = findingsIn(nl);
  if (findings.length) {
    console.error(
      `[empty-sentences] ${findings.length} card sentence(s) say only that something is absent:`,
    );
    for (const f of findings) console.error(`  - ${f.key}\n      ${JSON.stringify(f.text)}`);
    console.error(
      `\nHer rule for a waiting card is one sentence naming the MECHANISM — what has to happen\n` +
        `before the card can speak. "Nog geen portefeuille gekoppeld." is a full stop where she\n` +
        `wants a next step: name the threshold ("na twee volle weken"), the condition ("zodra er\n` +
        `twee maanden zijn om te vergelijken") or the action ("koppel een rekening").\n` +
        `A LIST that is simply empty is not this — those keys are not checked.`,
    );
    process.exit(1);
  }

  console.log(
    `[empty-sentences] ${checked} card sentence(s), each naming a threshold, a condition or an action,`,
  );
  for (const [key, { why }] of Object.entries(ACCEPTED))
    console.log(`  or accepted: ${key} — ${why}`);
  console.log(
    "  NIET GEDEKT: this reads nl.json only (the other 21 locales come from the same keys), and it\n" +
      '  cannot tell a TRUE threshold from a plausible one — "zodra er gegevens zijn" and "zodra er\n' +
      '  twee maanden zijn" both pass the shape test. Her wacht/doe/verberg typing is not checked.',
  );
}

if (process.argv[1] && /check-empty-sentences\.mjs$/.test(process.argv[1])) main();
