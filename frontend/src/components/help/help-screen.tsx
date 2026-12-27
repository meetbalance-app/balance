"use client";

import { BookOpen, Search } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { HelpBlocks } from "@/components/help/help-blocks";
import { HELP_UI } from "@/components/help/help-ui";
import {
  HELP_GROUPS,
  helpPage,
  helpPages,
  loadHelpTranslation,
  pagesInGroup,
  searchHelp,
  type HelpPage,
} from "@/lib/help";
import { HELP_CATALOGUE } from "@/lib/help/catalogue";
import { useSystemConfig } from "@/hooks/queries/system";
import { useI18n } from "@/lib/i18n/context";
import { SOURCE_LOCALE, type Locale } from "@/lib/i18n/locales";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import { cn } from "@/lib/utils";

/**
 * The help surface: a start page, and one article at a time.
 *
 * ADDRESSED BY QUERY PARAM, not by route segment, and the reason is the one already written down
 * for the transactions page: the intent travels in the URL so the surface reads it on mount
 * rather than through a timed event. `/help` is the start page, `/help?p=<id>` is an article, and
 * a `#` fragment lands on a section — which is what lets a screen or a message link straight at
 * the paragraph that answers it.
 *
 * THREE NAVIGATIONS, THREE PLACES — deel 2, and the diagnosis is worth keeping. A 1207px column
 * of links in an 1100px window was not too much LIST, it was too much KIND: all topics, this
 * group and this page were stacked in one column and competed because they looked alike. So each
 * got its own place. Everything: a start page, where the full index stands once and not beside an
 * article. This group: the sidebar, four to six lines instead of twenty-two, with the way back
 * above it. This page: the other side of the article. Navigation BETWEEN documents on the left,
 * navigation WITHIN this one on the right — they cannot compete from opposite margins.
 */
export function HelpScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const [query, setQuery] = useState("");
  const { locale } = useI18n();

  /**
   * The language the help is read in — the reader's, once its pages have arrived (#496).
   *
   * English until then, and English for good in a language nobody has written a page in. The
   * translated pages load on demand, the way a locale dictionary does, so an English reader
   * downloads none of them; which page is shown in which language is decided page by page in
   * `lib/help`.
   */
  const [lang, setLang] = useState<Locale>(SOURCE_LOCALE);
  useEffect(() => {
    let cancelled = false;
    void loadHelpTranslation(locale).then(() => {
      if (!cancelled) setLang(locale);
    });
    return () => {
      cancelled = true;
    };
  }, [locale]);

  /* A HOSTED BALANCE'S READER RUNS NO SERVER (#2874): its help leaves out the pages and sections
     that are about one (`lib/help`), read from the deployment the way Settings reads it. Until the
     config has answered, and wherever it does not, the help is the self-hosted one, whole. */
  const cloud = useSystemConfig().data?.deployment === "cloud";
  const active = helpPage(params.get("p"), lang, cloud);
  const results = useMemo(
    () => (query.trim() ? searchHelp(query, helpPages(lang, cloud)) : null),
    [query, lang, cloud],
  );

  /**
   * Land on the section a `#fragment` names. The browser cannot do this one.
   *
   * IT RESOLVES A FRAGMENT WHEN THE DOCUMENT LOADS, and this article does not exist then: the
   * page is drawn on the client from `?p=`, so the heading appears a moment later and the browser
   * has already given up. Measured on a page whose only difference was timing — a target present
   * at load scrolls to 1924px, the same target inserted 300ms later leaves the page at 0.
   *
   * So the promise three paragraphs up was one the code did not keep, and `HelpForError` — the
   * one surface in the app that links at a section rather than a page — had been landing every
   * reader at the top of `errors` since it shipped.
   *
   * `hashchange` TOO, not just the render: a link from one help page to another page's anchor is
   * a client navigation, so the fragment changes with no load for the browser to act on. Two
   * frames because the article renders in this commit and `scroll-mt` needs layout to settle.
   *
   * AND AGAIN WHEN THE PAGE CHANGES LANGUAGE under the same fragment (#496): a German reader's
   * page arrives a moment after the English one, with the same anchors in a different layout.
   */
  useEffect(() => {
    const land = () => {
      const id = window.location.hash.slice(1);
      if (!id) return;
      requestAnimationFrame(() =>
        requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView()),
      );
    };
    land();
    window.addEventListener("hashchange", land);
    return () => window.removeEventListener("hashchange", land);
  }, [active?.id, active?.lang]);

  /**
   * Open a page — and end the search, because a live query is what draws the result list.
   *
   * CLEARING IS THE FIX FOR #516, not a nicety. While `query` held anything the body rendered
   * results and nothing else, so a click pushed `/help?p=<id>`, the address bar changed, and the
   * screen went on showing the same list: the reader clicked and the page did not move. Every
   * route was right; the surface simply never got out of the way.
   *
   * IT CLEARS RATHER THAN LETTING THE ARTICLE WIN, which is the other way to fix it. The box holds
   * the state of the search, and a box still full of "credit card" above an article says a search
   * is running when one is not. Emptying it says what happened: you stopped searching and started
   * reading.
   *
   * Every other way in — a start-page question, a group tile, the sidebar, "Read next" — comes
   * through here too, where the query is already empty and this costs nothing.
   */
  function open(id: string) {
    setQuery("");
    router.push(`/help?p=${id}`);
  }

  return (
    /* Same column as the dashboard and Insights: the app wrapper in `auth-gate.tsx`, which
       `masthead-invariants.test.ts` holds the pages to. Its own
       `px-4 md:px-6` went with the 1180: on the desktop it doubled the wrapper's padding, and on
       the phone it doubled the mobile shell's `px-4`, because this screen falls through to the
       mobile shell rather than having a phone twin. */
    <div className="w-full pb-24">
      {/* THE SEARCH BOX LEFT THE SIDEBAR for the head's single action slot. It was the first thing
        in a column of topics, which made it read as a filter on that list; it searches every page,
        and in the head it says so by standing beside the title of the surface rather than on top
        of one of its lists. The eyebrow counts what the search is searching. */}
      <PageHead
        eyebrow={HELP_UI.articleCount(cloud ? helpPages(lang, true).length : HELP_CATALOGUE.length)}
        title={HELP_UI.title}
        action={<HelpSearch query={query} onQuery={setQuery} />}
      />

      {results ? (
        <SearchResults results={results} onOpen={open} onClear={() => setQuery("")} />
      ) : active ? (
        <ArticleLayout page={active} lang={lang} cloud={cloud} onOpen={open} />
      ) : (
        <StartPage cloud={cloud} onOpen={open} />
      )}
    </div>
  );
}

/* ── the start page ──────────────────────────────────────────────────────────────────────── */

/**
 * Everything, once, on its own page — and it opens with questions rather than with a taxonomy.
 *
 * NO SIDEBAR HERE AT ALL. The full index used to be drawn beside whatever you were reading, which
 * is what made it compete with the article's own sections. Standing alone it can be wide, and
 * a reader who came here to browse gets the whole corpus in one screen.
 */
function StartPage({ cloud, onOpen }: { cloud: boolean; onOpen: (id: string) => void }) {
  return (
    <div className="min-w-0">
      {/* NO LEDE, and the rule under it went with the sentence — the owner's ruling of 12
        September 2026: *"ik wil alle sub teksten weg hebben onder Help, rapporten en
        Enveloppen."* A border whose only job was to separate a paragraph from the questions
        below has nothing left to separate, so it leaves too rather than hanging over the first
        section as a lid. `HELP_UI.lede` had no second caller and is gone with it. */}
      {/* 1 · THE QUESTIONS. A list of topics is something you search; a question is something you
          recognise. They sit above the groups because most visits start with one concrete
          question — the reader who came to browse scrolls past them in a second.
          ITS TOP MARGIN IS NOW THE GAP UNDER THE PAGE HEAD. The 34 it carried was the distance
          from the lede, and with the lede struck on 12 September it became the only thing between
          the head and the first thing on the page — 34 where the dashboard has 16. */}
      <section className={cn(AFTER_PAGE_HEAD)}>
        <h2 className="label-micro border-b border-border-soft pb-[8px]">{HELP_UI.askHeading}</h2>
        <ul className="mt-[6px]">
          {HELP_UI.questions.map((item) => {
            const page = HELP_CATALOGUE.find((candidate) => candidate.id === item.page);
            if (!page) return null;
            return (
              <li key={item.page}>
                <button
                  type="button"
                  onClick={() => onOpen(item.page)}
                  className="group flex w-full items-baseline justify-between gap-[18px] border-b border-border-soft py-[13px] text-left"
                >
                  <span className="font-serif text-[19px] leading-[1.3] text-text-primary">
                    {item.q}
                  </span>
                  {/* The article's own name, quiet and to the right: it answers "where will this
                      take me" without competing with the question for the first read. */}
                  <span className="hidden flex-none text-[13px] leading-[1.4] text-text-muted transition-colors group-hover:text-text-primary sm:block">
                    {page.title}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      {/* 2 · THE GROUPS, two by two. Four tiles, each with its count and the question it answers —
          the subtitle used to list the group's first two articles, which told a reader what was
          inside rather than whether they were in the right place. */}
      <section className="mt-[34px]">
        <h2 className="label-micro border-b border-border-soft pb-[8px]">
          {HELP_UI.groupsHeading}
        </h2>
        <div className="mt-[14px] grid gap-[10px] sm:grid-cols-2">
          {HELP_GROUPS.map((group) => {
            const pages = pagesInGroup(group.id, SOURCE_LOCALE, cloud);
            return (
              <button
                key={group.id}
                type="button"
                onClick={() => onOpen(pages[0]?.id ?? "")}
                disabled={pages.length === 0}
                className="rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] px-[16px] py-[14px] text-left transition-colors hover:border-border-strong"
              >
                <span className="flex items-baseline justify-between gap-[10px]">
                  <span className="font-serif text-[17px] leading-[1.25] text-text-primary">
                    {group.label}
                  </span>
                  <span className="label-micro flex-none">{HELP_UI.groupCount(pages.length)}</span>
                </span>
                <span className="mt-[6px] block text-[13px] leading-[1.5] text-text-muted">
                  {group.line}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* 3 · THE ROUTE. What "Getting started" became when it stopped being a group: three steps
          pointing at articles that live in the four subject groups. Last, because somebody
          arriving for the first time scrolls and somebody with a question does not. */}
      <section className="mt-[34px]">
        <h2 className="label-micro border-b border-border-soft pb-[8px]">{HELP_UI.routeHeading}</h2>
        <ol className="mt-[10px] flex flex-col gap-[2px]">
          {HELP_UI.route.map((item, index) => {
            const page = HELP_CATALOGUE.find((candidate) => candidate.id === item.page);
            if (!page) return null;
            return (
              <li key={item.page}>
                <button
                  type="button"
                  onClick={() => onOpen(item.page)}
                  className="group flex w-full items-baseline gap-[12px] rounded-input px-[9px] py-[9px] text-left transition-colors hover:bg-bg-elevated"
                >
                  {/* The number IS the sequence here — this is the one list on the surface where
                      the order carries information the reader needs. */}
                  <span className="label-micro flex-none tabular-nums">{index + 1}</span>
                  <span className="text-[17px] leading-[1.4] text-text-primary">{item.step}</span>
                  <span className="ml-auto hidden flex-none text-[13px] leading-[1.4] text-text-muted transition-colors group-hover:text-text-primary sm:block">
                    {page.title}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}

/* ── an article ──────────────────────────────────────────────────────────────────────────── */

/**
 * Which `##` the reader is in front of right now.
 *
 * THE LAST HEADING THAT HAS PASSED THE TOP, not the one nearest the middle: a reader stopping
 * between two sections is reading the one they scrolled INTO. `rootMargin` pulls the line down to
 * just under the sticky column's own top, so the highlight changes when the heading reaches the
 * place a reader would call the top of the page rather than when it leaves the screen entirely.
 */
function useCurrentSection(ids: string[]): string | null {
  const [current, setCurrent] = useState<string | null>(null);
  const key = ids.join("|");

  useEffect(() => {
    const headings = key ? key.split("|") : [];
    if (headings.length === 0) {
      setCurrent(null);
      return;
    }
    const seen = new Map<string, boolean>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          // `boundingClientRect` is guarded rather than assumed: it is in the spec and every
          // browser sends it, but jsdom has no IntersectionObserver at all and the shared test
          // mock hands back `{ isIntersecting, target }`. Reading `.top` off that threw inside
          // the observer callback — which surfaces as a component crash, not as a failed
          // assertion, and points at whatever test happened to render an article.
          const rect = entry.boundingClientRect;
          seen.set(entry.target.id, entry.isIntersecting || (rect ? rect.top < 0 : false));
        }
        // Walk the document order and take the last one at or above the line. Reading the map
        // rather than the entries is what makes a fast scroll — which fires one callback for
        // several headings — land on the same answer as a slow one.
        let found: string | null = null;
        for (const id of headings) {
          if (seen.get(id)) found = id;
        }
        setCurrent(found ?? headings[0] ?? null);
      },
      { rootMargin: "-90px 0px -70% 0px", threshold: 0 },
    );
    for (const id of headings) {
      const element = document.getElementById(id);
      if (element) observer.observe(element);
    }
    return () => observer.disconnect();
  }, [key]);

  return current;
}

function ArticleLayout({
  page,
  lang,
  cloud,
  onOpen,
}: {
  page: HelpPage;
  lang: Locale;
  cloud: boolean;
  onOpen: (id: string) => void;
}) {
  const group = HELP_GROUPS.find((candidate) => candidate.id === page.group);
  const siblings = pagesInGroup(page.group, lang, cloud);
  const sections = page.headings.filter((heading) => heading.level === 2);
  const current = useCurrentSection(sections.map((heading) => heading.id));

  /**
   * The two articles after this one in its own group, wrapping round at the end.
   *
   * DERIVED, NOT DECLARED, and that is deliberate: a hand-written "see also" in a page's
   * front-matter is a second place to keep in step, and it rots the first time an article is
   * renamed. The group's order is already an editorial sequence — what the writer thought came
   * next — so the next two in it are the reader's next question by construction.
   */
  const readNext = (() => {
    if (siblings.length < 2) return [];
    const here = siblings.findIndex((candidate) => candidate.id === page.id);
    return [1, 2]
      .map((step) => siblings[(here + step) % siblings.length])
      .filter(
        (candidate): candidate is HelpPage => Boolean(candidate) && candidate!.id !== page.id,
      );
  })();

  return (
    <div className="flex flex-col gap-8 lg:flex-row lg:gap-12">
      {/* LEFT — where else you could be. Only this group now: twenty-two links beside an article
          was a second table of contents competing with the article's own, and the group a reader
          is in is the only part of the index that is about where they already are. */}
      {/* THE 93 IS MEASURED ON THE RUNNING APP, and every earlier version of this number was
          computed and wrong. A sticky column is pinned, so anything past the bottom of its
          scrollport is unreachable — it is simply gone — which is what happened at 1207px of nav
          in an 1100px window. The scrollport is `main`, not the window: it begins under the brand
          bar, so the sum is the bar's height plus the 12px above this box and the 12px below it.
          The bar was 57 while it had `h-14` and a rule; deel 1 replaced both with padding and the
          comment here said 81 for a week. Computing it from her figures gives 22 + 22 + 15 = 59,
          and that is wrong too: the tallest thing in the bar is the 32px avatar, not the 22px
          mark, so the row draws 69. Measured at 1600x1000 on the review instance: header 69,
          `main` starts at 69. 69 + 12 + 12 = 93. A change to the BAR needs this number again; a
          change to the page head does not — the head scrolls inside `main` like the rest. */}
      <nav
        aria-label={group?.label ?? HELP_UI.title}
        className="hidden w-full flex-none lg:sticky lg:top-[12px] lg:block lg:h-fit lg:max-h-[calc(100vh-93px)] lg:w-[236px] lg:overflow-y-auto lg:overscroll-contain"
      >
        {/* THE WAY BACK, above the group and not inside it. It is the only link in this column
            that leaves the group, so it stands apart from the list rather than at the end of it. */}
        <Link
          href="/help"
          className="label-micro inline-flex items-center gap-[6px] px-[9px] text-text-muted transition-colors hover:text-text-primary"
        >
          <BookOpen size={12} aria-hidden="true" />
          {HELP_UI.allTopics}
        </Link>

        <div className="mt-[14px] flex flex-col">
          {group ? <p className="label-micro px-[9px] pb-[6px]">{group.label}</p> : null}
          {siblings.map((sibling) => (
            <SidebarLink
              key={sibling.id}
              page={sibling}
              active={sibling.id === page.id}
              onOpen={onOpen}
            />
          ))}
        </div>

        {/* SAID ONCE, QUIETLY, AT THE FOOT OF THE NAV. The app runs in 22 languages and the
            help does not, so a reader arriving from a Dutch dashboard deserves to be told
            rather than left to work it out. ONLY UNDER AN ENGLISH PAGE (#496): under a page
            written in the reader's language it would be false, and under an English page shown to
            a German reader because no German one exists yet it is still the sentence they need —
            the fallback says what it is rather than being silent. */}
        {page.lang ? null : (
          <p className="mt-6 border-t border-border-soft px-[9px] pt-4 text-[11.5px] leading-[1.5] text-text-muted">
            {HELP_UI.englishOnly}
          </p>
        )}
      </nav>

      {/* `lang` names the language the article is in, which since #496 is not always the app's:
          a German reader is shown the English page where no German one exists. */}
      <article lang={page.lang ?? SOURCE_LOCALE} className="min-w-0 flex-1">
        {/* On the phone there is no left column, so the way back rides above the title instead —
            the start page is where the search box and the whole index live. */}
        <Link
          href="/help"
          className="label-micro inline-flex items-center gap-[6px] text-text-muted transition-colors hover:text-text-primary lg:hidden"
        >
          <BookOpen size={12} aria-hidden="true" />
          {HELP_UI.allTopics}
        </Link>

        <header className="mt-[14px] border-b border-border pb-[18px] lg:mt-0">
          {group ? <p className="label-micro">{group.label}</p> : null}
          {/* 23, AND IT IS A TASK RATHER THAN A ROUNDING. This stood at 36 and her rounding table
              sends 36 to 34 — but 34 belongs to `PageHead` alone, one per screen, and this screen
              has already spent its one on *Help*. So the two rules met and the gate caught it in
              the same run; it went to her as a question rather than being rounded either way.
              She answered on 10 September 2026: 23, and no new rung. Her sport-test says a rung is
              added for a task that fits nowhere, and this one fits: 23 already carries modal
              titles — the title of something opened INSIDE a screen, under a page head that is
              already taken. A help article is exactly that. 30 was the other candidate and it is
              not: *"30 is een antwoord — een bedrag, een uitkomst. Een titel is geen antwoord."* */}
          <h1 className="mt-[8px] font-serif text-[23px] leading-[1.08] text-text-primary [text-wrap:balance]">
            {page.title}
          </h1>
        </header>

        <HelpBlocks blocks={page.blocks} />

        {readNext.length > 0 ? (
          <section className="mt-[40px] border-t border-border-soft pt-[18px]">
            <h2 className="label-micro">{HELP_UI.readNext}</h2>
            <div className="mt-[10px] grid gap-[10px] sm:grid-cols-2">
              {readNext.map((next) => (
                <button
                  key={next.id}
                  type="button"
                  onClick={() => onOpen(next.id)}
                  className="rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] px-[16px] py-[14px] text-left transition-colors hover:border-border-strong"
                >
                  <span className="block font-serif text-[17px] leading-[1.25] text-text-primary">
                    {next.title}
                  </span>
                  {next.summary ? (
                    <span className="mt-[6px] block text-[13px] leading-[1.5] text-text-muted">
                      {next.summary}
                    </span>
                  ) : null}
                </button>
              ))}
            </div>
          </section>
        ) : null}
      </article>

      {/* RIGHT — where you are INSIDE this document. Opposite margin from the group list, which is
          the whole point: the two lists no longer look like alternatives to each other.

          NOT ON THE PHONE. Above a long page a second list before the text begins is a wall
          between the reader and what they opened; `xl` rather than `lg` because at `lg` the three
          columns leave the article too narrow to read. */}
      {sections.length > 1 ? (
        <nav
          aria-label={HELP_UI.onThisPage}
          className="hidden xl:sticky xl:top-[12px] xl:block xl:h-fit xl:max-h-[calc(100vh-93px)] xl:w-[200px] xl:flex-none xl:overflow-y-auto xl:overscroll-contain"
        >
          <p className="label-micro px-[9px] pb-[6px]">{HELP_UI.onThisPage}</p>
          {sections.map((heading) => (
            <a
              key={heading.id}
              href={`#${heading.id}`}
              aria-current={current === heading.id ? "true" : undefined}
              className={cn(
                "block rounded-input px-[9px] py-[5px] text-[13px] leading-[1.4] transition-colors",
                /* THE SECTION YOU ARE IN, AND IT IS NOT GREEN — reported rather than invented.
                   Deel 2 asks for one green on one place per page, "the green the app already
                   has". Measured, the app has none available here. `--c-accent-text` is 36 30 22
                   in light and 220 216 204 in dark: the accent moved to ink, so this is the page's
                   own darkest/lightest ink and reads as weight, which is the thing she is
                   replacing. The one green left is `--c-chrome`, and the token's own rule (R17b,
                   written beside it in globals.css) confines sage to the header — "never below the
                   header, not a border, not an icon, not a chip" — because below it there are
                   amounts to confuse it with. Building it anyway failed `check-palette.mjs` on a
                   second count: chrome has no `-text` variant, since it was never type.
                   `--c-brand-dot` is ochre, not green. HER RULING, 23 August: leave it. Not a
                   deferral — she chose the third of three, over lifting R17b and over inventing a
                   token, because the rule that keeps sage in the chrome is worth more than one
                   coloured line in a table of contents. So ink plus weight is the answer rather
                   than a placeholder, and this note is here so the next reader does not reopen
                   it. Contrast of sage, had it been allowed: 5.09:1 light, 6.10:1 dark. */
                current === heading.id
                  ? "font-medium text-accent-text"
                  : "text-text-muted hover:bg-bg-elevated hover:text-text-primary",
              )}
            >
              {heading.text}
            </a>
          ))}
        </nav>
      ) : null}
    </div>
  );
}

/* ── search ──────────────────────────────────────────────────────────────────────────────── */

/**
 * What the one search box finds, in the main column.
 *
 * IT USED TO BE DRAWN IN THE SIDEBAR, which is where it was born as a filter over the topic list.
 * The sidebar is now the group you are in and nothing else, and a result set is not that: it
 * crosses every group by definition. So it stands where an answer stands.
 */
function SearchResults({
  results,
  onOpen,
  onClear,
}: {
  results: NonNullable<ReturnType<typeof searchHelp>>;
  onOpen: (id: string) => void;
  onClear: () => void;
}) {
  if (results.pages.length === 0) {
    /* NOT A DEAD END. "Nothing found." with no way on is where a reader gives up and goes looking
       for a person. Two sentences: what happened, and the one thing that most often works — a
       single word instead of a question. */
    return (
      <div className="min-w-0 max-w-[68ch]">
        <p className="text-[17px] leading-[1.65] text-text-primary">{HELP_UI.noResultsLead}</p>
        <p className="mt-[8px] text-[13px] leading-[1.5] text-text-muted">
          {HELP_UI.noResultsHint}
        </p>
        <button
          type="button"
          onClick={onClear}
          className="mt-[12px] text-[13px] font-medium text-accent-text underline decoration-border-strong underline-offset-2 hover:decoration-current"
        >
          {HELP_UI.allTopics}
        </button>
      </div>
    );
  }

  return (
    <div className="min-w-0">
      <h2 className="label-micro border-b border-border-soft pb-[8px]">{HELP_UI.searchResults}</h2>
      {results.matched === "some" ? (
        <p className="mt-[8px] text-[13px] leading-[1.45] text-text-muted">
          {HELP_UI.partialResults}
        </p>
      ) : null}
      {results.total > results.pages.length ? (
        <p className="mt-[8px] text-[13px] leading-[1.45] text-text-muted">
          {HELP_UI.resultOverflow(results.pages.length, results.total)}
        </p>
      ) : null}
      <div className="mt-[14px] grid gap-[10px] sm:grid-cols-2">
        {results.pages.map((page) => (
          <button
            key={page.id}
            type="button"
            onClick={() => onOpen(page.id)}
            className="rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] px-[16px] py-[14px] text-left transition-colors hover:border-border-strong"
          >
            <span className="block font-serif text-[17px] leading-[1.25] text-text-primary">
              {page.title}
            </span>
            {page.summary ? (
              <span className="mt-[6px] block text-[13px] leading-[1.5] text-text-muted">
                {page.summary}
              </span>
            ) : null}
          </button>
        ))}
      </div>
    </div>
  );
}

/* ── shared bits ─────────────────────────────────────────────────────────────────────────── */

/** The one search over every page — same component, drawn in the page head since deel 1. */
function HelpSearch({ query, onQuery }: { query: string; onQuery: (value: string) => void }) {
  return (
    <div className="relative w-full sm:w-[236px]">
      <Search
        size={14}
        aria-hidden="true"
        className="pointer-events-none absolute left-[11px] top-1/2 -translate-y-1/2 text-text-subtle"
      />
      <input
        type="search"
        value={query}
        onChange={(event) => onQuery(event.target.value)}
        placeholder={HELP_UI.searchPlaceholder}
        aria-label={HELP_UI.searchPlaceholder}
        className="head-control w-full rounded-input border border-border bg-bg-surface pl-[32px] pr-[10px] text-[13px] text-text-primary placeholder:text-text-subtle focus:border-border-strong focus:outline-none"
      />
    </div>
  );
}

function SidebarLink({
  page,
  active,
  onOpen,
}: {
  page: HelpPage;
  active: boolean;
  onOpen: (id: string) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onOpen(page.id)}
      className={cn(
        "rounded-input px-[9px] py-[6px] text-left text-[13px] leading-[1.4] transition-colors",
        active
          ? "bg-selected-bg font-medium text-selected-text"
          : "text-text-secondary hover:bg-bg-elevated hover:text-text-primary",
      )}
    >
      {page.title}
    </button>
  );
}
