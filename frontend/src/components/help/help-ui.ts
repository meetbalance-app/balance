/**
 * The chrome around the help — English, like the help itself.
 *
 * NOT i18n KEYS, AND THAT IS THE POINT. The help corpus is written in English and is not
 * translated; a search box labelled in Dutch above English prose would promise a Dutch answer.
 * One language for the whole surface, chrome included.
 *
 * A PLAIN OBJECT rather than literal JSX, because `eslint.config.mjs` errors on hardcoded JSX
 * text anywhere under `src/components/**` — deliberately, so nobody adds an untranslated string
 * to a translated screen by accident. Rendering these as expressions keeps that rule intact and
 * still says out loud, in one file, that this surface opted out.
 *
 * If the app ever grows a translation path for long-form content, this object and `docs/help/`
 * are the two places that change.
 */
export const HELP_UI = {
  /** Name of the surface — the header icon's label, the nav landmark and the page head's title. */
  title: "Help",
  /**
   * The page head's eyebrow: how many pages the help holds.
   *
   * IT LIVES HERE AND NOT IN `messages/`, which is a correction to the handoff rather than a
   * shortcut. Deel 1 asks for "a new translation key: the help's eyebrow, the article count", and
   * this surface has a settled decision against exactly that — the corpus is English and a Dutch
   * label above English prose promises a Dutch answer. One language for the whole surface, chrome
   * included. The title above it has been in this file since the help shipped, for the same
   * reason; the eyebrow joins it rather than opening a second convention.
   */
  articleCount: (n: number) => `${n} pages`,
  searchPlaceholder: "Search help",
  searchResults: "Results",
  onThisPage: "On this page",
  allTopics: "All topics",
  englishOnly: "The help is written in English, in every language the app runs in.",
  /** Shown above a widened result set, so the reader knows the search stopped being exact. */
  partialResults: "Nothing matches every word. These match some of it.",
  /**
   * Shown when more pages matched than the list holds. Names BOTH numbers on purpose: a list cut
   * to eight without saying so reads as "those are all of them", which is the same lie as an
   * empty state that does not say what it searched.
   */
  resultOverflow: (shown: number, total: number) =>
    `Showing ${shown} of ${total}. Add a word to narrow the search.`,
  /** The dead end, replaced: a search that finds nothing still has somewhere to send you. */
  noResultsLead: "No page mentions that.",
  noResultsHint:
    "Try one word rather than a sentence — an account type, a figure, or the name of a screen. Or open the full list of topics.",
  /** Offered beside an error that has a section written for it. Never shown otherwise. */
  whatThisMeans: "What this means",

  // ── The start page, deel 2 ────────────────────────────────────────────────────────────────
  /**
   * The three headings the index is built from, in the order a visit actually goes.
   *
   * QUESTIONS BEFORE GROUPS, which is the whole rearrangement in one decision. Most visits begin
   * with one concrete question, not with a wish to browse a taxonomy; somebody arriving for the
   * first time scrolls, and the route is waiting at the bottom for them.
   */
  askHeading: "What do you want to know?",
  groupsHeading: "All topics",
  routeHeading: "First time here?",

  /**
   * Five questions in the reader's own words, each opening the page that answers it.
   *
   * A LIST OF TOPICS IS SOMETHING YOU SEARCH; A QUESTION IS SOMETHING YOU RECOGNISE. That is the
   * entire reason these sit above the groups, and it is why they are phrased as a reader would
   * type them rather than as the app would name them — "my balance", not "account balances".
   * One from each group plus the one that brings most people here at all.
   */
  questions: [
    { q: "This figure is not what I expected.", page: "figure-not-right" },
    { q: "Why doesn't my balance match my bank app?", page: "balances" },
    { q: "How much can I actually spend?", page: "safe-to-spend" },
    { q: "Why does moving my own money count as spending?", page: "moving-money" },
    { q: "What happens to all this if the machine dies?", page: "backups" },
  ],

  /**
   * The route that "Getting started" became when it stopped being a group.
   *
   * THREE STEPS, POINTING AT ARTICLES THAT LIVE IN THE FOUR SUBJECT GROUPS. As a group it forced
   * every beginner's page to exist in two places at once — once under its subject and once under
   * "when you read it". As a route it points at them where they live, and stays out of the
   * taxonomy: the step's number is the sequence, not a category.
   */
  route: [
    { step: "Start with the map", page: "what-balance-does" },
    { step: "Link a bank and let it sync", page: "getting-started" },
    { step: "Teach it what your spending is", page: "categories-and-rules" },
  ],

  /**
   * Under an article. NOT a "see also" shelf — it is the question the reader has NEXT, which is
   * why it is two and not six: a list long enough to browse sends them back to browsing.
   */
  readNext: "Read next",
  /** How many topics a group holds, on its tile. */
  groupCount: (n: number) => `${n} topics`,
} as const;
