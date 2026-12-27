/**
 * The empty-sentences gate, held on fixtures (#2181): a card sentence that names no threshold, no
 * condition and no action is still refused, and the one sentence the designer chose to say
 * nothing more than that (her answer A13 of 5 October 2026: "Niets dat je aandacht vraagt.") is
 * accepted under its own key only, and only in her words.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { ACCEPTED, findingsIn } from "./check-empty-sentences.mjs";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("the empty-sentences gate", () => {
  it("accepts her one-sentence notifications line by name", () => {
    expect(findingsIn({ alerts: { emptyLine: "Niets dat je aandacht vraagt." } })).toEqual([]);
  });

  it("still refuses the same sentence under another key", () => {
    expect(findingsIn({ budget: { emptyLine: "Niets dat je aandacht vraagt." } })).toEqual([
      { key: "budget.emptyLine", text: "Niets dat je aandacht vraagt." },
    ]);
  });

  it("judges the notifications line again once its words change", () => {
    expect(findingsIn({ alerts: { emptyLine: "Nog geen meldingen." } })).toEqual([
      { key: "alerts.emptyLine", text: "Nog geen meldingen." },
    ]);
  });

  it("cites her answer for every sentence it accepts", () => {
    for (const { why } of Object.values(ACCEPTED)) expect(why).toMatch(/\bA\d+\b/);
  });

  it("passes the shipped Dutch messages", () => {
    const nl = JSON.parse(readFileSync(join(FRONTEND, "src/lib/i18n/messages/nl.json"), "utf8"));
    expect(findingsIn(nl)).toEqual([]);
  });
});
