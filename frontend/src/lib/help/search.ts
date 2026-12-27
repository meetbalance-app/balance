/**
 * The one ranking over the help corpus — and the reason it lives apart from `index.ts`.
 *
 * TWO SURFACES SEARCH THESE PAGES: the help screen, which has the bodies, and the command palette,
 * which lives in the root layout and must never pull them in — `catalogue.ts` exists precisely so
 * a list of names does not download a 102-row table of environment variables onto the dashboard.
 * Before this file the palette therefore had a matcher of its own, `fuzzyMatch`, a subsequence
 * test that answers true when the query's letters appear IN ORDER anywhere in the haystack. Over
 * 28 pages of prose that is nearly always, so "settlement" returned 25 of 28 in corpus order with
 * the page it is about somewhere in the middle (#482). `searchHelp` had been repaired for exactly
 * that in #453 and the palette kept the old one, because sharing it would have cost the layout the
 * whole corpus.
 *
 * So the ranking moved here, where it imports a TYPE and nothing else. Both callers pass their own
 * pages: the help screen the full ones, the palette the catalogue's, whose `plain` is absent —
 * which is why the searchable shape below makes it optional rather than requiring a body nobody
 * has at that point.
 */
import type { HelpEntry } from "./catalogue";

/** What ranking needs: the four fields it scores. `plain` only exists where a body was parsed. */
export type Searchable = Pick<HelpEntry, "id" | "title" | "summary" | "keywords"> & {
  plain?: string;
};

/**
 * Words that carry no signal in a corpus this small, and that a natural question is full of.
 *
 * MEASURED, NOT GUESSED, against the corpus as it shipped: "why did my balance change" returned
 * NOTHING and "how do i add a savings account" returned NOTHING, because every word had to appear
 * in one page and "did" and "add" appear in none of them. Dropping the words that mean nothing
 * here leaves "balance change" and "savings account", which find the pages the reader wanted.
 *
 * A near miss worth recording, because it nearly went in as the example: "why is my balance wrong"
 * DID return two pages on the old search — the wrong two, `credit-cards` and
 * `brokers-and-investments`, with `getting-started` (which is the page about a figure looking
 * wrong) nowhere. Unranked results fail quietly where an empty result fails loudly.
 *
 * Kept deliberately short. A long stoplist starts removing words that DO carry meaning in a
 * finance app — "off", "own", "out" and "in" all matter here — so this holds only words that
 * cannot narrow a search: articles, pronouns, auxiliaries and question openers.
 */
const NOISE = new Set([
  "a",
  "an",
  "and",
  "are",
  "as",
  "at",
  "be",
  "but",
  "by",
  "can",
  "did",
  "do",
  "does",
  "for",
  "from",
  "has",
  "have",
  "how",
  "i",
  "if",
  "is",
  "it",
  "its",
  "me",
  "my",
  "not",
  "of",
  "on",
  "or",
  "should",
  "so",
  "that",
  "the",
  "then",
  "there",
  "these",
  "they",
  "this",
  "to",
  "was",
  "what",
  "when",
  "where",
  "which",
  "who",
  "why",
  "will",
  "with",
  "would",
  "you",
  "your",
]);

/**
 * Does this text hold this term — allowing for the reader having typed a plural.
 *
 * MEASURED, and it cost the corpus its best answer for a whole question. "my figures look wrong
 * after a sync" is the query `figure-not-right` exists for, and its title is "When a figure is not
 * what you expected" — singular. Matching by substring, "figures" does not occur in "figure", so
 * the eight points for a title hit never fired and the page scored 13 against `balances` at 15,
 * on nothing but the "s". It won until `balances` grew a few sections, and then it did not.
 *
 * Only this direction needs help. A singular query already finds a plural page, because "figure"
 * IS inside "figures". And only from four characters up, so "is"/"as"/"its" keep their own shape.
 */
function occurs(haystack: string, term: string): boolean {
  if (haystack.includes(term)) return true;
  return term.length > 3 && term.endsWith("s") && haystack.includes(term.slice(0, -1));
}

/** Where a term was found decides how much it counts. A title hit is not a body hit. */
function scoreTerm(page: Searchable, term: string): number {
  let score = 0;
  if (occurs(page.title.toLowerCase(), term)) score += 8;
  if (occurs(page.keywords.toLowerCase(), term)) score += 4;
  if (occurs(page.summary.toLowerCase(), term)) score += 2;
  if (page.plain && occurs(page.plain, term)) score += 1;
  return score;
}

/**
 * A page holding every meaningful term outranks one holding some of them. It does not get to be
 * the ONLY answer, and the difference between those two sentences is this whole constant.
 *
 * MEASURED against the corpus as it shipped. "push notification not arriving" returned eight
 * pages with `notifications` first, because no single page held all three words, so the search
 * widened. Add one page long enough to contain every word in the app — a glossary is exactly
 * that — and it becomes the only page holding all three. The rule it replaces,
 * `complete.length > 0 ? complete : ranked`, then DISCARDED the other seven: the reader asking
 * about push notifications got one result, and it was not the notifications page.
 *
 * Four points is half a title hit. Enough to lift a page that answers the whole question above
 * one that answers half of it; never enough to lift a page that merely CONTAINS the words above
 * the page the question is about.
 */
const COMPLETE_BONUS = 4;

/**
 * How many results are shown at once.
 *
 * NOT a display detail. `help-screen.tsx` renders this list into the nav column, and that column
 * was measured overflowing its own scrollport at 24 entries — an uncapped list grows until it
 * cannot be clicked. `total` travels beside it so the surface can say what it left out; a
 * truncated list that does not admit it is truncated reads as "that is everything".
 */
const MAX_RESULTS = 8;

export type HelpSearchResult<T extends Searchable = Searchable> = {
  /** Ranked, best first, at most `MAX_RESULTS` long. */
  pages: T[];
  /** `all` — some page held every meaningful word. `some` — none did, so this is wider. */
  matched: "all" | "some";
  /** How many pages matched before the cap. `pages.length` when nothing was cut. */
  total: number;
};

/**
 * Match a query against the corpus.
 *
 * THREE THINGS, and each replaces a way the old one failed a reader:
 *
 * 1. NOISE WORDS GO. Requiring every word of "why is my balance wrong" to appear in one page is
 *    how a reasonable question returned nothing at all.
 * 2. RESULTS ARE RANKED. Matching runs over `plain` — the text that actually shipped, so a page
 *    can never be found by words it does not contain — but a page whose TITLE holds the word is
 *    listed above one that mentions it in a table row.
 * 3. NARROW FIRST, THEN WIDE. Pages holding every term rank first and come back as `all`. When
 *    nothing holds every term the search still answers with the pages that hold some, and says so
 *    with `matched: "some"` so the surface can be honest about what it did.
 *
 *    Completeness is a BONUS, not a filter — see `COMPLETE_BONUS` for the measurement that made
 *    it one. Filtering worked only while every page was short enough to be about one thing.
 *
 * `pages` DEFAULTS TO THE CORPUS and exists so a test can hand this a corpus that does not ship
 * yet. The failure `COMPLETE_BONUS` fixes needs one page long enough to contain every word of a
 * query, and no page in today's 22 is — which is exactly why the filter shipped looking correct.
 *
 * A QUERY THAT IS NOTHING BUT NOISE FINDS NOTHING, deliberately. The first version searched on
 * the words as typed when every word was a noise word, and "how do i" then matched 10 of the 11
 * pages — because matching is by substring and "i" is inside half the words in the corpus. Ten
 * results for a query with no subject is a worse answer than none: the empty state says to try a
 * single word instead of a sentence, which is exactly the advice that query needs. Single
 * characters are dropped for the same reason, whatever they are.
 */
export function rankHelp<T extends Searchable>(query: string, pages: T[]): HelpSearchResult<T> {
  const raw = query
    .toLowerCase()
    .split(/[^a-z0-9.]+/)
    .filter(Boolean);
  const terms = raw.filter((term) => term.length > 1 && !NOISE.has(term));
  if (terms.length === 0) return { pages: [], matched: "all", total: 0 };

  // One pass decides both questions, so they cannot disagree. Asking "was this term found" of
  // `plain` alone — as this did — reports a page whose TITLE is the answer as an incomplete
  // match, because the title is drawn as the article heading and never enters `plain`.
  const ranked = pages
    .map((page) => {
      const scores = terms.map((term) => scoreTerm(page, term));
      const complete = scores.every((score) => score > 0);
      const total = scores.reduce((sum, score) => sum + score, 0);
      return { page, complete, score: complete ? total + COMPLETE_BONUS : total };
    })
    .filter((row) => row.score > 0);

  /* THE TIEBREAK IS NOT DECORATION. Sorting on score alone leaves ties to `sort`'s stability,
     which means to the order the pages happen to sit in the corpus — and that order is generated
     from a group name and a number in a comment at the top of a markdown file. Measured when four
     pages changed group and nothing else: "SYNC_INTERVAL_HOURS" had returned the configuration
     reference first, and afterwards returned `getting-started`, because the two score 7 apiece and
     one of them moved up the file list. Neither page had changed a word.

     So the rule `COMPLETE_BONUS` states out loud — a page holding every term outranks one holding
     some of them — was true only until two pages tied, and then it was decided by something with
     no opinion about the query at all. Four points buys a lead, not a tie-break; this is the
     tie-break. */
  const sorted = ranked.sort(
    (a, b) => b.score - a.score || Number(b.complete) - Number(a.complete),
  );
  return {
    pages: sorted.slice(0, MAX_RESULTS).map((row) => row.page),
    matched: sorted.some((row) => row.complete) ? "all" : "some",
    total: sorted.length,
  };
}
