/**
 * Is a translation spelled the way the file it is joining spells things? (#566, #683)
 *
 * Shared deliberately between two callers that ask the same question at different moments:
 *
 *   · `src/lib/i18n/i18n-cyrillic-spelling.test.ts` asks it of a whole file, after the fact. That
 *     is the gate — it CATCHES.
 *   · `scripts/i18n-translate.mjs` asks it of one value that just came back from a translator,
 *     before it is written. That is the brake — it STOPS.
 *
 * The brake exists because the pipeline works blind: it hands a translator one English sentence and
 * a language name while the entire target file sits beside it unread. Two Bulgarian strings came
 * back in Russian orthography that way, in a batch of ONE key, and every gate beside it was green.
 * Passing the file as context was measured and costs almost nothing (#683) — but its effect could
 * not be measured at all: the defect's base rate is about 0.2%, so twenty trials distinguish
 * nothing. A brake that depends on how a model behaves on the day is not a brake. This one does not.
 *
 * TWO RULES, AND THEY ARE DELIBERATELY NOT EQUALLY STRICT.
 *
 *   CERTAIN — a letter the language does not have. Bulgarian has no `ы`, `э` or `ё`, and its `ь`
 *   occurs only in `ьо`. That is a fact about an alphabet, not a judgement about a word, so a value
 *   carrying one is refused outright.
 *
 *   SUSPECT — the file disagreeing with itself: a word one character away from a word the file
 *   already uses several times. It found seven Russian strings in Bulgarian and eleven misspellings
 *   across five other languages, and it also fires on perfectly good pairs — Dutch `uitgeven`
 *   against `uitgaven` (59×) is a verb against a noun, and refusing that would be worse than the
 *   defect. So this one WARNS in the pipeline and is only a hard failure in the gate, where a human
 *   reads it and an allowlist can carry the exceptions with their reasons.
 */

/**
 * A word, in any script this app ships.
 *
 * `\p{L}\p{M}` and NOT `[^\W\d_]`: JavaScript's `\w` is ASCII-only even under the `u` flag, so the
 * obvious spelling matches Latin letters and nothing else. Measured while writing this — it counted
 * zero Bulgarian words and reported a clean file. `\p{M}` keeps combining marks attached, so a
 * decomposed `ă` stays one word rather than two.
 */
const WORD = /[\p{L}\p{M}]+/gu;

/** Long enough that a minimal pair is unlikely to be a coincidence. */
const MIN_LENGTH = 8;
/** The last two characters are inflection, not spelling. */
const TAIL = 2;
/** How often the other spelling must occur before a singleton counts as the odd one out. */
const MIN_COMMON = 3;

/**
 * Letters a language does not have. Only bg is listed, because only bg has been measured — and an
 * entry here is a claim about an alphabet, which is exactly the kind of claim that must not be
 * guessed. An unlisted locale is not checked by this rule, and `foreignLetters` says so by
 * returning nothing rather than by pretending.
 */
const FOREIGN_LETTERS = {
  // ROMANIAN DOES NOT HAVE A CEDILLA (#684). `ş` U+015F and `ţ` U+0163 are Turkish letters;
  // Romanian writes `ș` U+0219 and `ț` U+021B, with a comma below. The pair is one of the oldest
  // encoding traps there is, and the file itself settles it: 1,444 comma-below against 12 cedilla.
  //
  // It belongs in THIS list rather than in the self-disagreement rule because it is the same kind
  // of fact as `ы` in Bulgarian — a letter the alphabet does not contain — and not a judgement.
  // Measured on the other side too: a diacritic difference is NOT generally safe to refuse. In
  // Latvian and Lithuanian an accent carries case (`ataskaita` against `ataskaitą`), so 81 and 102
  // such pairs stand in those files legitimately. Only the cedilla is an alphabet error.
  ro: [
    {
      pattern: /[şţŞŢ]/g,
      what: "ş and ţ are Turkish cedilla letters; Romanian writes ș and ț with a comma below",
    },
  ],
  bg: [
    { pattern: /[ыэё]/gi, what: "ы, э and ё are not Bulgarian letters" },
    { pattern: /ь(?!о)/gi, what: "Bulgarian ь occurs only in ьо; anything else is Russian" },
  ],
};

/**
 * HOW A LANGUAGE ADDRESSES THE READER, where that has been decided (#829, #505).
 *
 * The same CERTAIN/SUSPECT split as above, and this one is CERTAIN: a register is not a judgement
 * about a word but a decision about the product, and once it is made a value carrying the other
 * form is simply wrong. `de.json` stood at 213 formal against 90 informal — `Verbinden Sie Ihr
 * Konto` on one screen and `Verbinde dein Konto` on the next, which reads as two products. Dutch
 * had the same shape at 7 against 245.
 *
 * A LOCALE IS LISTED ONLY WHERE THE OWNER HAS DECIDED, and both decisions are his own words:
 * German `du` is what the landing page says in his German, Dutch `je` is what his hand-written
 * `nl.json` says 245 times. The other twenty locales have no decided register, so they are not
 * listed and this rule says nothing about them — it returns nothing rather than pretending, the
 * same way `foreignLetters` does for an unmeasured alphabet.
 *
 * IT REFUSES THE AMBIGUOUS CASE TOO, deliberately. German capitalises `Sie`/`Ihr` at the start of
 * a sentence whether it means the formal YOU or an ordinary "they"/"their", so `Ihre gespeicherten
 * PDFs werden entfernt` is grammatically "their PDFs" and reads to a German eye as "your PDFs".
 * Three such values stood in this file. They were REWRITTEN rather than exempted — `Die
 * gespeicherten PDFs …` — because a sentence a reader cannot tell apart from formal address is a
 * register defect regardless of what its grammar intended. That is why this rule carries no
 * allowlist: after the repair nothing legitimate matches it, and an allowlist with nothing in it
 * is a mechanism nobody steers.
 */
const ADDRESS_FORMS = {
  de: {
    register: "du",
    formal: /\b(?:Sie|Ihnen|Ihr|Ihre|Ihren|Ihrem|Ihrer|Ihres)\b/g,
    what: "this app addresses the reader as du; Sie/Ihnen/Ihr… is the formal form",
  },
  nl: {
    register: "je",
    formal: /\b(?:[Uu]|[Uu]w)\b/g,
    what: "this app addresses the reader as je; u/uw is the formal form",
  },
};

/** Every locale whose register has actually been decided. An unlisted one is not checked. */
export function addressRuledLocales() {
  return Object.keys(ADDRESS_FORMS);
}

/** The word this locale addresses the reader with, or null where that was never decided. */
export function addressRegister(locale) {
  return ADDRESS_FORMS[locale]?.register ?? null;
}

/** The CERTAIN rule: the reader addressed in the register this locale does not use. */
export function formalAddress(value, locale) {
  const rule = ADDRESS_FORMS[locale];
  if (!rule) return [];
  const hits = value.match(new RegExp(rule.formal.source, rule.formal.flags));
  return hits ? [{ hits: [...new Set(hits)], what: rule.what }] : [];
}

/** Every word in these values, lowercased, with how often each occurs. */
export function wordCounts(values) {
  const counts = new Map();
  for (const value of values) {
    if (typeof value !== "string") continue;
    for (const word of value.match(WORD) ?? []) {
      const w = word.toLowerCase();
      counts.set(w, (counts.get(w) ?? 0) + 1);
    }
  }
  return counts;
}

/** Every locale whose alphabet has actually been measured. An unlisted one is not checked. */
export function lettersRuledLocales() {
  return Object.keys(FOREIGN_LETTERS);
}

/** The CERTAIN rule: letters this language does not have. */
export function foreignLetters(value, locale) {
  const out = [];
  for (const { pattern, what } of FOREIGN_LETTERS[locale] ?? []) {
    const hits = value.match(new RegExp(pattern.source, pattern.flags));
    if (hits) out.push({ hits: [...new Set(hits)], what });
  }
  return out;
}

/** True when `a` and `b` are one non-final character apart — the shape of a misspelling. */
function oneApart(a, b) {
  if (a.length !== b.length) return false;
  let diffs = 0;
  let at = -1;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) {
      diffs++;
      at = i;
    }
  }
  return diffs === 1 && at < a.length - TAIL;
}

/**
 * The SUSPECT rule over one value: words in it that are one character from a word the file already
 * uses, and that the file does not otherwise know.
 */
export function disagreesWithFile(value, counts) {
  const out = [];
  const seen = new Set();
  for (const word of value.match(WORD) ?? []) {
    const w = word.toLowerCase();
    if (w.length < MIN_LENGTH || seen.has(w)) continue;
    seen.add(w);
    if ((counts.get(w) ?? 0) > 0) continue; // the file already uses this spelling
    for (const [other, n] of counts) {
      if (n < MIN_COMMON || !oneApart(w, other)) continue;
      out.push({ rare: w, common: other, commonCount: n });
    }
  }
  return out;
}

/** The SUSPECT rule over a whole file: singletons standing against an established spelling. */
export function selfDisagreements(counts) {
  const words = [...counts.keys()].filter((w) => w.length >= MIN_LENGTH);
  const out = [];
  for (let i = 0; i < words.length; i++) {
    const a = words[i];
    if (a === undefined) continue;
    for (let j = i + 1; j < words.length; j++) {
      const b = words[j];
      if (b === undefined || !oneApart(a, b)) continue;
      const ca = counts.get(a) ?? 0;
      const cb = counts.get(b) ?? 0;
      if (ca === 1 && cb >= MIN_COMMON) out.push({ rare: a, common: b, commonCount: cb });
      else if (cb === 1 && ca >= MIN_COMMON) out.push({ rare: b, common: a, commonCount: ca });
    }
  }
  return out;
}
