import { describe, expect, it } from "vitest";

import { searchHelp, type HelpPage } from "@/lib/help";

/** A corpus page with only the fields the search reads. The rest is what the renderer needs. */
function page(fields: Partial<HelpPage> & { id: string }): HelpPage {
  return {
    title: fields.id,
    group: "accounts",
    order: 0,
    summary: "",
    keywords: "",
    headings: [],
    blocks: [],
    plain: "",
    ...fields,
  };
}

/**
 * What a reader can actually find.
 *
 * The old search required every word of the query to appear literally in one page, unranked. A
 * reasonable question returned nothing, and a match in a table row outranked nothing at all.
 * These pin the three behaviours that replaced it — and the first one is the case that was
 * measured as broken.
 */

describe("a question, not a keyword", () => {
  // Both of these returned an EMPTY list against the corpus as it shipped, measured before the
  // rewrite: every word had to appear in one page, and "did" and "add" appear in none of them.
  it.each(["why did my balance change", "how do i add a savings account"])(
    "answers %j, which used to find nothing at all",
    (query) => {
      const result = searchHelp(query);
      expect(result.pages.length).toBeGreaterThan(0);
      expect(result.matched).toBe("all");
    },
  );

  it("puts the triage page first when asked about a figure looking wrong", () => {
    // The old search DID answer this one — with `credit-cards` and `brokers-and-investments`,
    // and without the page that covers it anywhere in the list. Unranked results fail quietly,
    // which is worse than failing loudly.
    //
    // This assertion moved once, and the move was the point: it used to name `getting-started`,
    // because that was the closest thing the corpus had. `figure-not-right` is now the page for
    // exactly this question, and it ranks first — so the test asserts the right answer rather
    // than the best available one.
    const result = searchHelp("my figures look wrong after a sync");
    expect(result.pages[0]?.id).toBe("figure-not-right");
  });

  it("still returns nothing for a word the corpus does not contain", () => {
    expect(searchHelp("zzzznotaword").pages).toHaveLength(0);
  });

  it("treats an empty query as no search rather than as a match-all", () => {
    expect(searchHelp("").pages).toHaveLength(0);
    expect(searchHelp("   ").pages).toHaveLength(0);
  });

  it("finds nothing for a query that is nothing but noise", () => {
    // Measured: searching on the words as typed matched 10 of the 11 pages, because matching is
    // by substring and "i" is inside half the words in the corpus. Ten results for a query with
    // no subject is a worse answer than none — the empty state tells the reader what to do next.
    expect(searchHelp("how do i").pages).toHaveLength(0);
    expect(searchHelp("what is the").pages).toHaveLength(0);
  });

  it("ignores a single character rather than letting it match everything", () => {
    expect(searchHelp("x").pages).toHaveLength(0);
  });
});

describe("ranking", () => {
  it("puts a title match above a body mention", () => {
    const result = searchHelp("credit card");
    expect(result.pages[0]?.id).toBe("credit-cards");
  });

  it("ranks the configuration reference first for a setting name", () => {
    const result = searchHelp("SYNC_INTERVAL_HOURS");
    expect(result.pages[0]?.id).toBe("configuration");
  });

  it("counts a title hit when the reader typed the plural", () => {
    // The "s" was worth eight points and nobody had noticed. `figure-not-right` is titled "When a
    // figure is not what you expected"; a reader asking about "figures" got no title hit at all,
    // so the triage page ranked on body text alone. It stayed first only until another page grew
    // — which is how this surfaced: a corpus change, not a search change, moved the answer.
    const corpus: HelpPage[] = [
      page({ id: "titled", title: "When a figure is not what you expected", plain: "nothing" }),
      page({ id: "mentions", title: "Something else", plain: "figures figures figures" }),
    ];
    expect(searchHelp("figures", corpus).pages[0]?.id).toBe("titled");
  });

  it("does not stem a short word into something else", () => {
    // "is", "as", "its" must keep their own shape — four characters is the floor.
    const corpus: HelpPage[] = [
      page({ id: "gas", title: "Gas", plain: "gas" }),
      page({ id: "ga", title: "Ga", plain: "ga" }),
    ];
    expect(searchHelp("gas", corpus).pages.map((p) => p.id)).toEqual(["gas"]);
  });
});

describe("narrow first, then wide", () => {
  it("reports an exact match as `all` and ranks the complete page first", () => {
    // This assertion used to read `pages.every(p => p.plain.includes("credit"))` — it pinned the
    // rule below as a FILTER, which is the bug the next describe block is about. Completeness
    // decides the ORDER now, so that is what this asserts.
    const result = searchHelp("credit card");
    expect(result.matched).toBe("all");
    expect(result.pages[0]?.plain).toContain("credit");
    expect(result.pages[0]?.plain).toContain("card");
  });

  it("widens rather than saying nothing, and admits it did", () => {
    // ONE REAL WORD AND ONE THAT CANNOT EXIST, and the second half is deliberate.
    //
    // This used to read `searchHelp("mortgage SYNC_INTERVAL_HOURS")` — "two real words from the
    // corpus that do not share a page". The glossary then arrived holding 190 terms, both words
    // landed on it, and the assertion failed because the premise had stopped being true rather
    // than because anything broke. Any pair of real words is one page away from the same fate.
    //
    // A word no page can ever contain keeps `complete` empty by construction, so this pins the
    // widening itself instead of a fact about today's corpus.
    const result = searchHelp("mortgage zzzznotaword");
    expect(result.matched).toBe("some");
    expect(result.pages.length).toBeGreaterThan(0);
    expect(result.pages.map((page) => page.id)).toContain("property-and-debt");
  });
});

describe("one long page does not swallow the search", () => {
  /**
   * THE FAILURE THIS EXISTS FOR, measured before it was fixed.
   *
   * The rule was `complete.length > 0 ? complete : ranked` — pages holding every term REPLACED
   * the result set. That is invisible while every page is short enough to be about one thing:
   * across the 22 pages that shipped, no page holds all the words of a natural question, so the
   * search always widened and always looked right.
   *
   * Add ONE page long enough to contain every word in the app — a glossary is exactly that — and
   * it becomes the only complete match. Simulated against the real corpus with a glossary whose
   * text is the whole corpus: "push notification not arriving" went from 8 results with
   * `notifications` first to **1 result, the glossary**, with `notifications` not in the list.
   *
   * These use a synthetic corpus because the page that breaks it does not exist yet. That is the
   * point of building this before it does.
   */
  const corpus: HelpPage[] = [
    page({
      id: "notifications",
      title: "Notifications",
      keywords: "push, notification, alert, channel",
      summary: "Which events reach you, and by which channel.",
      plain: "a push notification is sent when the event fires",
    }),
    page({
      id: "glossary",
      title: "Words this app uses",
      keywords: "glossary, terms, meaning",
      summary: "Every word Balance uses that does not explain itself.",
      // The defining property of a glossary: it contains every word in the app, once.
      plain: "push notification arriving envelope rollover buffer kruispost settled counterparty",
    }),
  ];

  it("keeps the page the question is about above the page that merely contains the words", () => {
    const result = searchHelp("push notification not arriving", corpus);
    expect(result.pages.map((p) => p.id)).toContain("notifications");
    expect(result.pages[0]?.id).toBe("notifications");
  });

  it("does not let a complete match evict the incomplete ones", () => {
    // `arriving` appears only in the glossary, so the glossary is the sole complete match and the
    // old rule returned it alone.
    const result = searchHelp("push notification not arriving", corpus);
    expect(result.matched).toBe("all");
    expect(result.pages).toHaveLength(2);
  });

  it("still puts a complete match above an equally-scored partial one", () => {
    const both: HelpPage[] = [
      page({ id: "half", title: "Envelope", plain: "envelope" }),
      page({ id: "whole", title: "Envelope", plain: "envelope rollover" }),
    ];
    const result = searchHelp("envelope rollover", both);
    expect(result.pages[0]?.id).toBe("whole");
  });
});

describe("the list is bounded, and says when it was cut", () => {
  // `help-screen.tsx` renders this straight into the nav column, which the project measured
  // overflowing its own scrollport at 24 entries. A search that can return every page in a
  // growing corpus is a column that stops being clickable.
  const many: HelpPage[] = Array.from({ length: 30 }, (_, i) =>
    page({ id: `p${i}`, title: `Page ${i}`, plain: "envelope" }),
  );

  it("caps what it shows", () => {
    expect(searchHelp("envelope", many).pages.length).toBeLessThanOrEqual(8);
  });

  it("reports how many matched, so the surface can admit the tail exists", () => {
    const result = searchHelp("envelope", many);
    expect(result.total).toBe(30);
    expect(result.total).toBeGreaterThan(result.pages.length);
  });

  it("reports total === shown when nothing was cut", () => {
    const result = searchHelp("zzzznotaword");
    expect(result.total).toBe(0);
    expect(result.pages).toHaveLength(0);
  });

  /**
   * THE ANSWER MAY NOT DEPEND ON THE ORDER OF THE CORPUS. That order is generated from a group
   * name and a number in a comment at the top of a markdown file, and it changed under this
   * search once already: four pages moved group, nothing else changed, and "SYNC_INTERVAL_HOURS"
   * started answering with a different page. Same corpus reversed is the cheapest way to say
   * that the ranking, and not the file list, decided.
   */
  it("gives the same answer whichever way round the corpus is", () => {
    // Tuned to TIE at six points, because a tie is the only state where corpus order was ever
    // load-bearing: `whole` scores 1 + 1 for two body hits plus the four for holding both terms,
    // `half` scores 4 + 2 for one term in its keywords and its summary and never completes.
    const whole = page({ id: "whole", plain: "alpha beta" });
    const half = page({ id: "half", keywords: "alpha", summary: "alpha" });
    const forwards = searchHelp("alpha beta", [whole, half]);
    const backwards = searchHelp("alpha beta", [half, whole]);
    expect(forwards.pages[0]?.id, "the page holding both terms leads").toBe("whole");
    expect(backwards.pages[0]?.id, "and still leads when it is listed last").toBe("whole");
  });
});
