/**
 * The brake, on the strings that made it necessary (#683).
 *
 * `i18n-translate.mjs` cannot be run end to end from a test: it writes to the real locale files, and
 * a test that rewrites `bg.json` to prove a point is a worse defect than the one it is proving. So
 * this pins the two halves separately — the RULES against the real strings that got through, and
 * the WIRING against the source, the same way `report-builder-errors.test.ts` does, because in both
 * cases the seam is which value reaches the sink.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { disagreesWithFile, foreignLetters, wordCounts } from "./lib/i18n-spelling.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const MESSAGES = join(HERE, "..", "src", "lib", "i18n", "messages");

/** The file's values, minus any that already carry `without` — the moment BEFORE a value is written. */
function valuesWithout(locale, without) {
  return values(locale).filter((v) => !v.toLowerCase().includes(without));
}

function values(locale) {
  const out = [];
  const walk = (o) => {
    for (const v of Object.values(o)) {
      if (v && typeof v === "object") walk(v);
      else if (typeof v === "string") out.push(v);
    }
  };
  walk(JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf8")));
  return out;
}

/** What each locale actually reached the reader with, before #566 and #684. */
const GOT_THROUGH = {
  bg: [
    ["Тези настройки не са были изпълнени — показаните цифри щяха да отговорят.", "ы"],
    ["Изберете шаблон за начало или стартирайте празно и добавьте свои блокове.", "ь"],
    ["Изпратена е команда за рестартиране. Бэкендът ще бъде недостъпен.", "э"],
    ["Появява се веднага щом има приходи от източник, който можете назвать.", "ь"],
  ],
};

describe("the letters a language does not have — refused", () => {
  it.each(GOT_THROUGH.bg)("catches %s", (value, letter) => {
    const found = foreignLetters(value, "bg");
    expect(found.length).toBeGreaterThan(0);
    expect(found.flatMap((f) => f.hits).join("")).toContain(letter);
  });

  it("says nothing about the repaired tree", () => {
    for (const value of values("bg")) expect(foreignLetters(value, "bg")).toEqual([]);
  });

  it("catches the Romanian cedilla — the same kind of fact, a different alphabet", () => {
    // #684: `ş` U+015F is Turkish. Romanian writes `ș` U+0219. The file carried 12 against 1,444.
    expect(foreignLetters("utilizarea obişnuită", "ro")[0].hits).toContain("ş");
    expect(foreignLetters("Prognoză de sfârşit de lună", "ro").length).toBeGreaterThan(0);
    expect(foreignLetters("utilizarea obișnuită și tranzacții", "ro")).toEqual([]);
  });

  it("does NOT refuse a diacritic difference in general", () => {
    // Measured across all 22 locales: in Latvian and Lithuanian an accent carries case
    // (`ataskaita` against `ataskaitą`), and 81 and 102 such pairs stand legitimately in those
    // files. Only an alphabet error is certain; a diacritic that inflects is not.
    expect(foreignLetters("ataskaita un ataskaitą", "lv")).toEqual([]);
    expect(foreignLetters("aploksnes un aploksnēs", "lv")).toEqual([]);
  });

  it("is silent for a locale whose alphabet nobody has measured", () => {
    // An entry in FOREIGN_LETTERS is a claim about an alphabet. An unlisted locale returns nothing
    // rather than guessing — a rule that fires on a language nobody checked is worse than no rule.
    expect(foreignLetters("Это по-русски", "ro")).toEqual([]);
  });
});

describe("the file disagreeing with itself — reported, never refused", () => {
  it("finds the Russian spelling against the Bulgarian one", () => {
    const counts = wordCounts(values("bg"));
    const found = disagreesWithFile("По состояние на", counts);
    expect(found.map((f) => f.rare)).toContain("состояние");
    expect(found[0].common).toBe("състояние");
    expect(found[0].commonCount).toBeGreaterThanOrEqual(3);
  });

  it("finds a lost diacritic — the second intake, and a different one", () => {
    // #684: four of eleven confirmed defects are not a wrong language but a flattened character set.
    // Built from the file as it was BEFORE that value existed: a word the file already contains is
    // not a new spelling, so the check skips it — right in the pipeline, and it would make this
    // assertion vacuous if the counts included the defect itself.
    const counts = wordCounts(valuesWithout("ro", "adaugare"));
    expect(disagreesWithFile("Adaugare canal", counts).map((f) => f.rare)).toContain("adaugare");
  });

  it("also fires on two perfectly good words, which is why it may not refuse", () => {
    // Dutch `uitgeven` (the verb) beside `uitgaven` (the noun, 59×). Refusing this would be worse
    // than the defect it is looking for — hence one rule that stops and one that speaks.
    const counts = wordCounts(valuesWithout("nl", "uitgeven"));
    expect(disagreesWithFile("Dat is veilig om uitgeven", counts).map((f) => f.common)).toContain(
      "uitgaven",
    );
    expect(foreignLetters("Dat is veilig om uitgeven", "nl")).toEqual([]);
  });
});

describe("the wiring: what reaches the file", () => {
  const CODE = readFileSync(join(HERE, "i18n-translate.mjs"), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
  const FLAT = CODE.replace(/\s+/g, " ");

  it("guards the write with the refusal set", () => {
    expect(FLAT).toMatch(
      /if \(refused\.has\(i\)\) return;\s*setByPath\(merged, k, translations\[i\]\)/,
    );
  });

  it("adds a wrong-alphabet translation to that set", () => {
    expect(FLAT).toMatch(/for \(const i of wrongForm\) \{ refused\.add\(i\)/);
    expect(FLAT).toContain("...foreignLetters(value, locale)");
  });

  it("adds a wrong-REGISTER translation to the same set (#829)", () => {
    // The certain set holds two rules now. Pinned separately from the alphabet one because they
    // were wired a month apart, and a spread that quietly loses one of its halves still reads
    // like a spread.
    expect(FLAT).toContain("...formalAddress(value, locale)");
  });

  it("asks the translator for the register before refusing it", () => {
    // A gate behind an instruction is the arrangement; a gate with no instruction in front of it
    // just fails every run.
    //
    // THIS USED TO PIN TWO ENGINES. DeepL takes no prompt, so it got a `formality=prefer_less`
    // knob instead, and this test held both halves. DeepL was removed entirely on 8 September 2026
    // and the knob went with it — so the assertion is one, not because the rule got weaker but
    // because there is one place left to ask.
    expect(FLAT).toContain(
      'Address the reader informally throughout, as "${addressRegister(locale)}"',
    );
    expect(FLAT).not.toContain("formality");
  });

  it("NEVER adds a self-disagreement to it", () => {
    // The load-bearing assertion of the two-strength design. If a later edit lets the suspect rule
    // refuse, a legitimate `uitgeven` stops being written and the key silently stays empty.
    const suspectBlock = FLAT.slice(FLAT.indexOf("spellingCheck(i).suspect"));
    expect(suspectBlock).not.toMatch(/suspect[\s\S]{0,400}refused\.add/);
  });

  it("retries once before refusing, like the placeholder rule beside it", () => {
    expect(FLAT).toContain("came back in a form ${locale} does not use — retrying");
  });
});
