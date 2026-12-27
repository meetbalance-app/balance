"use client";

import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n/context";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import type { TemplateScope } from "./template-presets";

import { BulkSelectBar, BulkTick, useBulkSelection } from "./bulk-select";
import { TemplatePortrait } from "./template-portrait";

export interface LibraryTemplateItem {
  id: string;
  name: string;
  description: string;
  source?: "local" | "saved" | "system";
  /** Which act the row performs: a template is ADDED behind the report, a report is OPENED (§25). */
  kind?: "template" | "report";
  /** A template the reader saved themselves — her §10's `Opslaan als sjabloon`. */
  own?: boolean;
  /** One of the fourteen Balance ships, as against one of the reader's own. */
  builtin?: boolean;
  /** How many blocks the template holds. The row draws ONE of them, and says so. */
  blocks?: number;
  /** How many sheets those blocks fill — the second half of her `n blokken · m pagina's`. */
  pages?: number;
  /** The block the row draws — the template's leading one, as the layout orders it. */
  leadWidget?: ReportTemplateWidget;
  /** Which of her three the row answers to. Derived in `scopeOfConfig`, never typed by hand. */
  scope?: TemplateScope;
}

/** Her four, in her order. `null` is Alles, which is not a scope but the absence of one. */
const SCOPE_CHIPS: Array<{ value: TemplateScope | null; key: string }> = [
  { value: null, key: "all" },
  { value: "cashflow", key: "cashflow" },
  { value: "wealth", key: "wealth" },
  { value: "spending", key: "spending" },
];

export function TemplateLibrary({
  flat,
  items,
  activeId,
  onSelect,
  onHoverTemplate,
  onStartBlank,
  onQueryChange,
  leadAnswers,
  leadKeyOf,
  onVersions,
  onDeleteMany,
  open = true,
  onToggle,
  blockMatches = 0,
}: {
  /** Drawn inside the one panel, so it brings no card of its own (her form answer, §4). */
  flat?: boolean;
  items: LibraryTemplateItem[];
  activeId: string;
  onSelect: (id: string) => void;
  /** Which row the pointer or focus is on, so the canvas can draw her §25 insert line. */
  onHoverTemplate?: (id: string | null) => void;
  onStartBlank: () => void;
  /** Her section 8: the one field searches templates AND loose blocks, so the term goes up. */
  onQueryChange?: (query: string) => void;
  /** The resolved leading block per QUESTION — not per template, so two templates that lead with
   *  the same block share one answer and a forked draft inherits it. Absent until the probe
   *  answers, and a row with no answer shows no picture at all rather than a shape reading as
   *  data. */
  leadAnswers?: Map<string, ReportResolvedWidget>;
  leadKeyOf?: (widget: ReportTemplateWidget) => string;
  /** Her §16, on the list we actually have: "Op hover verschijnen de acties als knoppen, niet een
   *  `···`-menu: Openen op elk rapport, Versies alleen op je eigen." Her archive row is a REPORT
   *  row and ours lists rendered runs, so this row — a saved report — is the nearest thing to it.
   *  Where it finally belongs is a question for her; that it must be reachable is not. */
  onVersions?: (templateId: string) => void;
  /**
   * CLEARING OUT WHAT YOU NEVER MEANT TO KEEP — the owner, 2 September, on a shelf that had come
   * to hold 47 reports under six names. Only the reader's own list gets this: Balance's fourteen
   * are not the reader's to delete, and a tick in front of them would say otherwise.
   */
  onDeleteMany?: (templateIds: string[]) => void;
  /** THE RAIL HOLDS TWO LISTS AND ONE OF THEM IS 2.520px LONG. Her section 8 names both groups and
   *  their counts; it does not say both stand open, and fourteen rows at 180px put the second
   *  heading two and a half screens below the first — measured on the running builder, the block
   *  called "Tabel" sat 4.134px down the rail, behind twenty-one report rows. So the two headings
   *  stay, always, with their counts, and one list at a time is open under them. Searching opens
   *  both, because that is the moment her `SJABLONEN · 0` sentence is about. */
  open?: boolean;
  onToggle?: () => void;
  /** How many loose blocks answer the same term (her §8: the field searches both lists, and the
   *  "Niets gevonden" line is for zero hits in BOTH). Absent when the list stands alone. */
  blockMatches?: number;
}) {
  const t = useT();
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<TemplateScope | null>(null);

  /* SCOPE FIRST, THEN THE TERM — her order, and her reason: "Filteren en zoeken zijn twee dingen:
     het filter beperkt waar je in kijkt, het zoekveld vindt binnen die verzameling"
     (`besluiten/ANTWOORD-plek-en-filter.md` §2). Composed the other way round the chips would
     narrow a result set instead of choosing the shelf, which is a different promise. Her own
     source does exactly this: `byScope` then `filtered`. */
  const filteredItems = useMemo(() => {
    const byScope = scope ? items.filter((item) => item.scope === scope) : items;
    const normalized = query.trim().toLowerCase();
    if (!normalized) return byScope;
    return byScope.filter((item) => {
      const haystack = `${item.name} ${item.description} ${item.source ?? ""}`.toLowerCase();
      return haystack.includes(normalized);
    });
  }, [items, query, scope]);

  /* HER SHELF IS FOURTEEN TEMPLATES. OURS SHOWED TWENTY-ONE, AND FOUR OF THE FIRST FIVE WERE THE
     SAME REPORT.

     Seen beside her drawing rather than counted: her five rows are five different reports with five
     different pictures, and you can tell them apart without reading a word. Ours opened with four
     rows called `Huishoudelijke cashflow`, each drawing the same two lines of the same ledger,
     because saved reports were mixed into the shipped list and sorted to the top — so the rail's
     first screen was one report, four times, under a caption that called all of them templates.

     A SAVED REPORT IS NOT A TEMPLATE, and the shelf now says which is which. Her §8 is the library
     of templates and her §16 is the archive of what you made; ours is the only place a saved report
     is reachable, so they share a rail — under two captions instead of one, with the fourteen
     first. The duplicate NAMES are the reader's own doing and stay: five reports may honestly be
     called the same thing, and a shelf that renames them would be lying about what was saved. */
  /* HER FOURTEEN ARE BALANCE'S FOURTEEN. This split on "has it been saved yet", so the moment a
     reader typed one character into a Balance report — which forks it into a draft of their own —
     the draft joined the fourteen and the caption read `SJABLONEN · 15`, with two rows carrying the
     same name, the same picture and the same description. What separates the two lists is whose
     report it is, and `builtin` is the field that says so; `source` says how far along it is. */
  const shelfItems = filteredItems.filter((item) => item.builtin);
  /* THREE LISTS, BECAUSE THERE ARE THREE KINDS. Balance's fourteen and your own templates both
     ADD; a report you saved OPENS. Keeping your templates in the saved pile would have put two
     different acts under one caption, which is the confusion §25 exists to remove. */
  const ownItems = filteredItems.filter((item) => !item.builtin && item.own);
  const savedItems = filteredItems.filter((item) => !item.builtin && !item.own);

  /* SELECTABLE, ON THE READER'S OWN LIST ONLY. The ids come from the FILTERED list on purpose: a
     selection made under a search term applies to the rows that term is showing, which is the only
     reading of "select all" that cannot delete something the reader never saw. */
  /* AND YOUR OWN TEMPLATES ARE ON IT. Her §10 draws the line at whose it is, not at what it is:
     "Hetzelfde geldt voor de veertien meegeleverde sjablonen; eigen sjablonen zijn wél te
     verwijderen." A tick that appeared on a row nothing could delete would be the opposite of the
     rule this pass is enforcing. */
  const savedIds = useMemo(
    () => [...ownItems, ...savedItems].map((item) => item.id),
    [ownItems, savedItems],
  );
  const bulk = useBulkSelection(savedIds);

  /* NO CAP. This kept five rows and captioned them "Sjablonen · 5 van 14", which read as her
     drawing and is not: her section 8 says "veertien sjabloonrijen", her caption is the COUNT and
     nothing else, and her own markup scrolls the list inside a rail pinned to the window. The rail
     already does that (max-h + overflow-y-auto one level up), so the cap only hid nine reports
     behind a search box. */

  /* ONE ROW, RENDERED TWICE — once for her fourteen and once for the reader's own reports.
     Extracted rather than copied: two lists drawn by two blocks of markup is exactly how a
     shelf ends up with two row shapes, which is the thing this whole pass is undoing. */
  const renderRow = (item: LibraryTemplateItem, selectable = false) => {
    const active = item.id === activeId;
    const ticking = selectable && bulk.active;
    const answer =
      item.leadWidget && leadKeyOf ? leadAnswers?.get(leadKeyOf(item.leadWidget)) : undefined;
    return (
      <article
        key={item.id}
        /* HER ROW IS A ROW: transparent, no radius, no card border, separated from the next
               by a single hairline and nothing else. Fourteen cards stacked with 8px between them
               turned a list into a pile. */
        className={[
          /* HER ROW IS `padding: 10px 0` — full content width, no horizontal inset. Ours
                 had `px-1`, which put the row's own box 4px outside the text in it and gave the
                 rail a second left edge (49 beside 53) down its whole length. */
          "group relative py-[10px] transition-[opacity,background-color]",
          /* TWO SHADES FEWER IN THIS RAIL, AND BOTH OF THEM WERE ALPHA.
             The owner counted the grounds in this column before I did: "de achtergrondkleuren van
             de containers in het sjablonenmenu links kloppen niet overal". Measured on :3010 —
             six painted grounds in the rail, of which two existed nowhere else in the app because
             they were tokens with an opacity on them: `bg-accent-soft/20` on the open row
             (rgba(237,231,220,.2)) and a 65% border on the ghost button below the list.
             A token with an alpha is a new colour; it just does not look like one in the source.

             HER ROW IS THE ANSWER AND IT PAINTS NOTHING: `padding:10px 0; border-bottom:1px solid
             var(--c-border-soft)`, and on hover `opacity:.75` — no fill at all. So hover becomes
             her fade, and the one row that IS painted is the open one, in `--c-bg-tint`, which is
             the ground the fourteen crops above it already stand on. Four grounds, all tokens. */
          active ? "bg-bg-tint" : "hover:opacity-75",
          /* THE ROW MOVES OVER FOR THE TICK RATHER THAN UNDER IT. An overlaid checkbox would sit
             on the picture, which is the one part of the row that carries the reader's figures. */
          ticking ? "pl-6" : "",
        ].join(" ")}
      >
        {ticking ? (
          <div className="absolute left-0 top-[14px]">
            <BulkTick
              on={bulk.selected.has(item.id)}
              onToggle={() => bulk.toggle(item.id)}
              label={item.name}
            />
          </div>
        ) : null}
        {/* THE TEMPLATE'S LEADING BLOCK, WITH THE READER'S OWN FIGURES (#688, her `3f`).
                Drawn by the same component the canvas and the printed page use, so it inherits
                the refusal, the empty state and the "+N more" rather than reimplementing any of
                them. It sits OUTSIDE the button: a table is not phrasing content and nesting one
                in a button is invalid, and the name below stays the single control.

                No answer, no picture. The placeholder shapes this section removed from the canvas
                are not coming back through the gallery. */}
        {answer && item.leadWidget ? (
          /* A PORTRAIT DRAWN TO THE TILE, not the real block shrunk until it breaks. What
                 stood here mounted the page's own renderer at 74px and let the box crop whatever
                 did not fit: an amount ending as "€ 1", a table row sliced through the middle, a
                 header cut at "Bedrag" — and four tiles that looked the same, because four of our
                 templates lead with the same kind of block. Her five tiles are five shapes you
                 can tell apart without reading a word. The reader's own figures stay (her `3f`);
                 only the way they are drawn changed. */
          <TemplatePortrait widget={item.leadWidget} resolved={answer} previewId={item.id} />
        ) : null}
        {onVersions && item.source === "saved" && active ? (
          /* ON HOVER, AS A BUTTON — her §16 is explicit that two actions need no menu. And
                 only on your own: a bundled template has no history to look at.

                 ON THE OPEN ROW ONLY, which is one step short of her drawing and deliberately so:
                 the version query follows the report on the canvas, so offering the action on a
                 row that is not open would show one report's history under another one's name.
                 Hers hangs off an archive row and our archive lists rendered runs; where this
                 finally belongs is a question for her. */
          <button
            type="button"
            data-template-versions={item.id}
            onClick={(event) => {
              event.stopPropagation();
              onVersions(item.id);
            }}
            className="absolute right-2 top-2 rounded-full px-2 py-1 text-[10.5px] text-text-muted opacity-0 transition-opacity hover:bg-bg-tint hover:text-text-primary focus-visible:opacity-100 group-hover:opacity-100"
          >
            {t("reports.builderUi.versions.title")}
          </button>
        ) : null}
        <button
          type="button"
          data-template-select={item.id}
          onClick={() => onSelect(item.id)}
          /* HER §25 MAKES THE PROMISE BEFORE THE CLICK: hovering one of Balance's fourteen draws
             the insert line after the last sheet with `Hier komen 3 pagina's` on it. The row does
             not decide whether that line appears — it reports the hover and the studio, which
             knows what is on the canvas, decides. Focus counts as hover: the same promise has to
             reach a reader who is on the row with a keyboard. */
          onMouseEnter={() => onHoverTemplate?.(item.id)}
          onMouseLeave={() => onHoverTemplate?.(null)}
          onFocus={() => onHoverTemplate?.(item.id)}
          onBlur={() => onHoverTemplate?.(null)}
          className="w-full text-left"
        >
          {/* NAME LEFT, SCOPE RIGHT, ON ONE BASELINE — and the scope is a bare micro-label,
                  not a chip. Measured against her row: 13px semibold beside a 9px uppercase word
                  in the muted ink, `white-space:nowrap;flex-shrink:0`. What stood here was the
                  template's SOURCE in a filled pill plus a version badge, neither of which is in
                  her drawing or in her section 8, and the scope — the one thing she puts there —
                  sat a line lower among the counts. */}
          <div className="flex items-start justify-between gap-2">
            <p className="text-sm font-medium text-text-primary">{item.name}</p>
            {/* THE TEMPLATE'S OWN SCOPE, WHICH IS THE WORD ON HER ROW — `Kasstroom`, `Vermogen`,
                `Uitgaven`. This carried the LEADING BLOCK's transaction scope instead, and on the
                one report that leads with a net-worth line that reads `Geen transactiecijfer`: a
                four-word label longer than the name beside it, which pushed `Jaaroverzicht
                vermogen` onto two lines and made one row of the five a different shape.

                It is also the wrong claim in the right words. On a BLOCK the sentence "this figure
                reads no transactions" is exactly what a reader needs, and the chip stays there. On
                a shelf row it answers a question nobody asked: the row is not a figure, and the
                thing a reader is choosing between is which of her three subjects the report is
                about — the same three the four chips above filter on, off the same
                `scopeOfConfig`. `Uitgavenpatroon` said `Kasstroom` for the same reason and now
                says `Uitgaven`, like hers. */}
            {item.scope ? (
              <span className="label-group shrink-0 whitespace-nowrap">
                {t(`reports.builderUi.libraryScope.${item.scope}` as never)}
              </span>
            ) : null}
          </div>
          {/* CLAMPED, as she draws it. Hers is `-webkit-line-clamp: 2` in the secondary ink;
                  ours ran on in the muted one, so a long description made its own row taller and
                  broke the rhythm of every row under it. */}
          {/* HER 3px, NOT THE LADDER'S 4. Measured against her markup on 2 September: the row's
              own rhythm is `margin:3px 0 0` under the name and `margin-top:5px` on the counts, and
              ours ran a pixel wider on both. Two pixels per row over sixteen rows is 32px of drift
              in a column whose whole job is the rows. */}
          <p className="mt-[3px] line-clamp-2 text-caption text-text-secondary">
            {item.description}
          </p>
          {/* WHAT THE PICTURE IS ONE OF, in her own words: `n blokken · m pagina's`. The row
                  draws the leading block, so without the count a reader could take that one
                  picture for the whole report. Ours printed the blocks and dropped the pages. */}
          {item.blocks ? (
            <p className="mt-[5px] text-[10.5px] text-text-muted">
              {/* TWO COUNTS, TWO PLURALS. `templateSize` held both in one sentence, and the
                      runtime selects a plural from ONE `count` — so a four-block, one-page
                      template printed "4 blokken · 1 pagina's" in the language whose own spec
                      writes "1 pagina" in the same table. Two keys, each with its own `count`,
                      is the only shape that can be right in both halves at once. */}
              {t("reports.builderUi.templateBlocks", { count: item.blocks })}
              {item.pages
                ? ` · ${t("reports.builderUi.templatePages", { count: item.pages })}`
                : ""}
            </p>
          ) : null}
        </button>
        {/* NO DELETE ON THE ROW. Her drawing has none and her section 10 gives deleting a
                report its own place — the `···` menu, with the standard reports refusing it by
                name. A red 28px square floating over the picture of every saved row was ours. */}
      </article>
    );
  };

  return (
    <section className={flat ? "space-y-3" : "card space-y-3"}>
      {/* HER RAIL OPENS ON THE SEARCH FIELD, and the count is part of the caption rather than a
          line of its own. Measured against her drawing: she gives this column a 9px uppercase
          micro-caption reading "Sjablonen · 5 van 14" and nothing else — no 13px heading, no
          explanatory sentence. Ours spent 55px on a heading, a subtitle and a separate count line
          before the first row, in a column whose whole job is the rows. */}
      {/* HER TWO MEASUREMENTS FOR THIS HEADER, taken from the drawing on 31 August: the field is
          33px tall (`padding:8px 10px` over a 12.5px line, not the taller line ours inherited,
          which made it 36.8) and the caption stands 16px under it, not 8. Both are rhythm rather
          than decoration: the rail's first row sits 4px lower for every pixel spent here. */}
      <header className="space-y-4">
        <label className="block">
          <span className="sr-only">{t("reports.builderUi.templateSearchTemplates")}</span>
          <input
            /* HER `cmd-F` LANDS HERE (§25). The shortcut has been wired since the shortcut table
               was built and focused NOTHING: `onFindInLibrary` queries `[data-library-search]`, and
               that attribute was on no element in the app. Measured on :3010 — after `cmd-F` the
               active element was `body`. The handler was right; its target did not exist. */
            data-library-search
            className="w-full rounded-input border border-border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[1.2] text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-focus-ring"
            placeholder={t("reports.builderUi.templateSearchTemplates")}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              onQueryChange?.(event.target.value);
            }}
          />
        </label>

        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          data-library-section="templates"
          className="label-micro-9 block w-full text-left"
        >
          {t("reports.builderUi.templateShowing", { count: shelfItems.length })}
        </button>

        {/* HER FOUR CHIPS, under the caption and above the rows — the order in her markup, where
            `Sjablonen · N` stands at line 128 and the chip row at 129. Measured from her `chip()`:
            11.5px, 4px 10px, a full pill radius, a 1px border that goes transparent when the chip
            is on, and the selected pair for ground and ink at weight 600.

            FOURTEEN ROWS WITHOUT ONE IS A LIST, NOT A LIBRARY — her sentence for why this exists.
            The scopes are the ones the templates already carry, so nothing new is being classified
            here; `scopeOfConfig` reads them off the datasources. */}
        {open ? (
          <div className="flex flex-wrap gap-[5px]">
            {SCOPE_CHIPS.map(({ value, key }) => {
              const on = scope === value;
              return (
                <button
                  key={key}
                  type="button"
                  data-library-scope={key}
                  aria-pressed={on}
                  onClick={() => setScope(value)}
                  className={[
                    /* HER CHIP IS 24px TALL, and the three pixels came from the LEADING rather than from any
                     padding: same 4px/10px, same 11.5px, same 1px rule — her document sets a 1.2
                     line-height and this app's body sets 1.5, so ours measured 27.3 against her 24.
                     The same three pixels the search field above it gave back. */
                    "whitespace-nowrap rounded-full px-2.5 py-1 text-[11.5px] leading-[1.2] transition-colors",
                    on
                      ? "border border-transparent bg-selected font-medium text-selected-text"
                      : "border border-border text-text-secondary hover:bg-bg-tint",
                  ].join(" ")}
                >
                  {t(`reports.builderUi.libraryScope.${key}`)}
                </button>
              );
            })}
          </div>
        ) : null}
      </header>

      {/* NO WINDOW INSIDE A WINDOW. This list carried `max-h-60 overflow-auto`, so fourteen rows of
          187px lived in a 240px box — one row and a sliver — inside a rail that already scrolls.
          Her column has no inner scroller at all; the rail is the scroller. */}
      {open ? (
        <>
          <div className="divide-y divide-border-soft">
            {shelfItems.map((item) => renderRow(item))}

            {/* HER B3 (3 September): "De plank toont wat je kunt bouwen, dus SJABLONEN · 12, en
                onder de lijst één regel" — the two of her fourteen that wait for a data model the
                app does not have (several goals per account; a deductibility classification).
                "Die regel is er niet om aardig te zijn: zonder hem wordt over drie maanden
                opnieuw gevraagd waarom er twaalf staan waar mijn tabel veertien zegt." The two
                presets that used to fill the shelf out to fourteen were not hers and went with
                this line (the owner's decision, 13 September). Under the full shelf only: a
                filtered list is answering a search, not the question this sentence answers. */}
            {shelfItems.length > 0 && !query.trim() && scope === null ? (
              <p
                data-library-waiting
                className="pt-[8px] text-[11.5px] leading-[1.5] text-text-muted"
              >
                {t("reports.builderUi.templateWaitingForData")}
              </p>
            ) : null}

            {shelfItems.length === 0 &&
              ownItems.length === 0 &&
              savedItems.length === 0 &&
              blockMatches === 0 && (
                /* HER EMPTY STATE IS TWO LINES, and the second is the one that earns its place: it says
             what the field accepts. Ours was a single sentence restating that nothing matched,
             which the empty list already says. */
                <div className="py-3">
                  <p className="text-[12.5px] text-text-primary">
                    {t("reports.builderUi.templateNoMatch", { query: query.trim() })}
                  </p>
                  <p className="mt-[5px] text-[11.5px] leading-[1.5] text-text-muted">
                    {t("reports.builderUi.templateNoMatchHint")}
                  </p>
                </div>
              )}
          </div>

          {/* YOUR OWN TEMPLATES — the third concept her §10's first menu item needed. Between the
              fourteen and the saved reports on purpose: it belongs with what it behaves like. */}
          {ownItems.length > 0 ? (
            <>
              <p className="label-micro-9 pt-[6px]">
                {`${t("reports.builderUi.ownTemplates")} \u00b7 ${ownItems.length}`}
              </p>
              <div className="divide-y divide-border-soft">
                {ownItems.map((item) => renderRow(item, true))}
              </div>
            </>
          ) : null}

          {/* THE READER'S OWN REPORTS, UNDER THEIR OWN CAPTION. Same row, same picture rule, second
          list — so the fourteen above are fourteen and a saved report is not counted as one of
          them. The caption is built from the source word the app already translates in all
          twenty-two locales rather than from a new key, and `.label-micro-9` sets the case. */}
          {savedItems.length > 0 ? (
            <>
              {/* THE CAPTION AND THE ONE THING YOU CAN DO TO THE LIST UNDER IT, on one line. The
                  count keeps saying how many reports are yours \u2014 the half of her \u00a78 that makes
                  "veertien sjablonen" a true sentence rather than a caption over a mixed pile. */}
              <div className="flex items-center justify-between gap-2 pt-[6px]">
                {/* ONE COUNT AT A TIME. While a selection is running the bar's own `3 gekozen` is
                    the number that matters, and the shelf count beside it would be a second
                    number about the same list \u2014 the "twee manieren om hetzelfde te zeggen" this
                    whole pass is undoing. The bar takes the line; the caption comes back after. */}
                {bulk.active ? null : (
                  <p className="label-micro-9">
                    {`${t("reports.builderUi.source.saved")} \u00b7 ${savedItems.length}`}
                  </p>
                )}
                {onDeleteMany ? (
                  <BulkSelectBar
                    active={bulk.active}
                    count={bulk.selected.size}
                    total={savedIds.length}
                    onStart={() => bulk.setActive(true)}
                    onStop={bulk.stop}
                    onAll={bulk.all}
                    onDelete={() => {
                      onDeleteMany([...bulk.selected]);
                      bulk.clear();
                    }}
                  />
                ) : null}
              </div>
              <div className="divide-y divide-border-soft">
                {savedItems.map((item) => renderRow(item, Boolean(onDeleteMany)))}
              </div>
            </>
          ) : null}

          {/* "OF BEGIN LEEG" — below the list, not above it (her `3f`). Starting blank stays possible
          and stops being the front door: the first thing offered is a report that already has the
          reader's own figures in it. */}
          <button
            type="button"
            onClick={onStartBlank}
            className="btn-ghost w-full justify-center text-caption"
          >
            {t("reports.builderUi.templateOrStartBlank")}
          </button>
        </>
      ) : null}
    </section>
  );
}
