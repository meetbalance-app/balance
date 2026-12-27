/**
 * A verdict for every measured difference — the rule the owner set: *"elk resterend verschil
 * draagt een oordeel: data, bewuste afwijking, of vraag aan haar. Geen enkel verschil zonder
 * verklaring."*
 *
 * Three verdicts, and nothing else:
 *
 *  - **DATA** — the app and her mock are showing different numbers, and the difference is that.
 *    A text box that is 22px narrower because the figure has one digit fewer is not a design
 *    difference.
 *  - **BEWUST** — a deliberate deviation, either one already recorded (design-system.md /
 *    ADR-0017: the readable-ink tokens, the meaning-carrying icons, the table DOM) or one this
 *    file states and defends in place. The typeface used to head that list and no longer does:
 *    ADR-0018 swapped the body face to her Instrument Sans, which removed 1500 of the 6586
 *    differences this file had to judge — and took the premise out from under one of its own
 *    verdicts, which is now open rather than explained. A reason that lapses has to take its
 *    verdict with it.
 *  - **VRAAG** — her spec and our structure disagree, or her spec is silent, and the answer is
 *    hers to give. Never resolved here.
 *
 * A finding that matches no rule comes out **OPEN**, which is the whole point: the report can
 * only reach zero open findings by fixing them or by writing a verdict down. Rules are matched
 * top to bottom; the first match wins.
 */

/**
 * Is this element name a FIGURE — an amount, a percentage, a rate?
 *
 * `nameOf` renders a text run as its own quoted text, so the name IS the reading. A figure is
 * what a data verdict may be written about; prose is not, because two sentences that differ may
 * differ in WORDING, and that is a design difference wearing a data difference's clothes.
 */
const isFigure = (name) => /^"\s*[−+-]?\s*(€|\$|£|\d)/.test(String(name ?? ""));

/**
 * Her Vermogen breakdown, by the names the audit gives HER elements.
 *
 * Keyed on her side on purpose: her board is a still and these never move, where ours carry the
 * month ("Stand op 1 jun") and would need a new key every period. Taken from the run, not from
 * her markup, so a name that stops appearing shows up as a silent rule rather than as a verdict
 * quietly covering nothing.
 */
const VERMOGEN_SAMENSTELLING = new Set([
  '"Rekeningen"',
  '"Beleggingen & crypto"',
  '"Bezittingen − schulden"',
  '"€ 20.216"',
  '"€ 97.283"',
  '"€ 4.186"',
  '"80%"',
  '"zit in beleggingen en cryp"',
  '"+"',
  '"±"',
  '"↳"',
  "vlak 1x85",
  "doos 273x95",
  "doos 273x14",
]);

/** @type {{when: (f, s) => boolean, verdict: string, why: string}[]} */
const RULES = [
  // ── BEWUST · the probe reads a value that paints nothing ────────────────────
  {
    /* Keyed on HER value, not on a part name. `13.3333px` is Chrome's UA button default and
       nothing else produces it; her prototype resets no button fonts. Measured on the current
       run: 246 findings carry it, all 246 sit on the same element as an `Arial` finding — the
       other half of the same UA rule, judged three rules down — and ZERO of them sit on a text
       run, so the value paints nothing on either side. A text run inheriting it would carry its
       own `fs` finding, which is how this stays checkable rather than assumed. */
    when: (f) => f.key === "fs" && f.ref === "13.3333px",
    verdict: "BEWUST",
    why:
      "Her <button>s carry no font reset, so Chrome's UA hands them 13.3333px; ours inherit the " +
      "page's 16px. Neither paints: the elements holding this value contain an <svg> sized in px " +
      "or nothing at all, never a text run. Matching it would mean un-resetting a button's font. " +
      '(Until this re-key the rule read `part === "tile"` and covered one element of the sixteen ' +
      "cards; the audit stopped emitting part names and it silently covered none.)",
  },
  {
    when: (f) =>
      f.key === "gapStyle" &&
      /^\d+(\.\d+)?px \d/.test(String(f.app ?? "")) &&
      !/ /.test(String(f.ref ?? "")),
    verdict: "BEWUST",
    why:
      "Ours declares a row-gap as well as a column-gap because the row is allowed to wrap; hers " +
      "declares one value on a row that cannot. On a single line the row-gap paints nothing.",
  },

  {
    when: (f) => f.key === "ff" && f.ref === "Arial" && /Instrument Sans/.test(String(f.app ?? "")),
    verdict: "BEWUST",
    why:
      "Her <button>s carry no font reset, so Chrome hands them its own default and her prototype " +
      "renders those in Arial — a rendering artefact of her file, not a design decision. Ours " +
      "inherit the page face, which is what her own tokens ask for. (Until ADR-0018 this rule " +
      'read `app === "Hanken Grotesk"`, and the swap turned 268 explained findings back into ' +
      "unjudged ones overnight — a verdict keyed to a value rather than to the reason it held.)",
  },
  /* DROPPED — the probe now does this, and better. `audit.mjs` refuses to emit an unpaired
     element that paints nothing (`paints(r, cardGround)`) and COUNTS it into the scope line
     instead, so the case this judged never reaches the register. Measured: of 726 `exists`
     findings, four sit on a `doos` — all four in Inkomen, where the paint is a `::before` and the
     rule below covers them. A verdict that duplicates a filter is a rule that cannot fire.  */

  // ── BEWUST · her DOM is not our DOM ─────────────────────────────────────────
  /* DROPPED — the premise is measurably the other way round, and a real difference was sitting
     under it. Rendered side by side: both titles are BLOCK elements, both fill the head column,
     same face, same 17px, same 500, same -0.17px tracking. Ours is 7-8px WIDER on every card
     title, and the ink itself differs — "Prognose" measures 70.6px of ink here against 66.6px
     there, "Trends per categorie" 153.6 against 145.6. Same nominal Newsreader, different font
     RESOURCE: her page loads one variable face (weight axis 300-600), ours the static instances
     next/font generates, and at 17px with optical sizing on they do not set the same width. That
     is a difference in the serif our product renders, not in the layout — it stays OPEN. */
  /* DROPPED — nothing in the current vocabulary names a card head. The audit emits `doos 638x43`
     for it, indistinguishable from any other unpainted box, so the case cannot be pointed at
     without inventing a name for it. The general gap rule above (a row-gap declared on a row that
     cannot wrap) fires and covers the same class where it is decidable. */
  {
    /* The same deviation as the rule below, on the BOX rather than on the pseudo. An income cell
       whose only paint is its `::before` cannot pair with hers, whose divider is a sibling element
       — so the difference surfaces as "we have a box she does not" and the pseudo comparison that
       would have explained it never runs. `paintIsPseudo` is set by the audit so this does not
       have to be inferred from a part name. */
    when: (f, s) => s.title === "Inkomen" && f.key === "exists" && f.paintIsPseudo === true,
    verdict: "BEWUST",
    why:
      "The cell's only ink is its divider, and the divider is a `::before` here where hers is a " +
      "real sibling element — same 1px rule, same inset, same token. Ours is drawn ON the cell so " +
      "it cannot be left behind when a cell is hidden, which is why it is a pseudo. The two boxes " +
      "therefore cannot pair: ours paints and hers does not, and the pseudo comparison only runs " +
      "for a paired element. What a reader sees is one divider on each side, in the same place.",
  },
  /* DROPPED as a duplicate: every finding it judged is caught one rule earlier by
     `paintIsPseudo`, which is the same judgement keyed on what the element PAINTS rather than on
     the `::before` in its name. Two rules for one case make the register look wider than it is. */
  {
    when: (f, s) => s.title === "Transacties" && f.key === "exists",
    verdict: "BEWUST",
    why:
      "The transactions table is a real <table> — a recorded deliberate deviation " +
      "(design-system.md) — and hers is a CSS grid of <div>s. Nothing pairs across that: a <tr> " +
      "with seven <td>s and a grid row with seven divs are the same picture drawn from different " +
      "parts, so every row reports as unpaired on both sides. The card also carries a search " +
      "field and a toolbar her mock does not draw, which is functionality we have and she did " +
      "not need to. HER ROW COUNT COMES IN HERE TOO, from a rule that judged it separately until " +
      "the `count` key stopped being emitted: her mock draws four rows because four fitted the " +
      "picture, ours paginates at six per page and says which page it is on — a product decision, " +
      "not a drawing. What this verdict does NOT cover is type, ink and spacing inside the rows " +
      "— those pair and are compared.",
  },
  /* DROPPED — it keyed on `shape`, `rows` and `footer`, three part names the audit no longer
     emits, and the case is already carried by the `exists` rule above. What that rule does NOT
     cover — type, ink and spacing inside the rows, which do pair — stays OPEN on purpose. */
  /* DROPPED — the audit emits no `count` key at all any more (measured: zero findings carry
     one). A row her mock has and we do not now surfaces as an unpaired `exists`, which the rule
     above judges; the sentence moved there. */

  // ── BEWUST · two icon sets, one recorded deviation ──────────────────────────
  {
    when: (f) => f.key === "viewBox",
    verdict: "BEWUST",
    why:
      "Her icons are drawn on a 16-unit grid and Lucide's on 24. Both are rendered at the same " +
      "px size by the `size` prop, so the viewBox is the coordinate system the path is written " +
      "in and not a measure of anything on screen. The icon SET is a recorded deviation " +
      "(design-system.md: meaning-carrying icons come from one library); the grid comes with it.",
  },
  {
    when: (f) => f.key === "drawing" || f.key === "strokeLinecap",
    verdict: "BEWUST",
    why:
      "Different path data for the same meaning — the same recorded deviation as the viewBox " +
      "above. Her prototype draws its own glyphs; the app uses Lucide so that every icon in the " +
      "product comes from one hand. Which of the two is on screen is a settled decision, and a " +
      "path-by-path comparison can only ever restate it.",
  },

  {
    when: (f, s) =>
      s.title === "Trends per categorie" &&
      (f.key === "exists" || f.key === "count" || f.part === "rows" || f.part === "footer"),
    verdict: "BEWUST",
    why:
      "HER OWN REGISTER PUTS THIS CARD THE OTHER WAY ROUND — afwijkingen.json A7: 'Trends per " +
      "categorie volgt de gebouwde kaart, niet mijn ontwerp', because her flat list shows two " +
      "endpoints and two endpoints are not a trend. The reference for this card IS the built " +
      "version. So its row cap (five, then a button, with the reason that no card on this board " +
      "scrolls) and its 'see all' control are ours by her ruling, not differences from it. Her " +
      "ijkpunt still draws four rows and 'Alle 7 bekijken' with a right-pointing chevron; ours " +
      "expands in place. HER CONDITION STILL BINDS and is not covered here: one tint in varying " +
      "intensity per row, never four, because four hues collide with the four ranks.",
  },
  {
    /* Keyed on the 46x46 box the two techniques share. Verified on the current run: ours is
       `icoon 46x46` (a stroked SVG, three of them, at 25,199 / 25,273 / 25,347) and hers is
       `doos 46x46` carrying a conic-gradient, a ground and radius 999 — unpaired on both sides,
       because a disc with a hole punched out and a stroked circle have nothing to pair. */
    when: (f, s) =>
      s.title === "Spaardoelen" &&
      /^(icoon|doos|vlak) 46x46/.test(f.part ?? "") &&
      ["exists", "bg", "bgImage", "radius"].includes(f.key),
    verdict: "BEWUST",
    why:
      "Her ring is a conic-gradient disc with a 35px circle punched out; ours is a stroked SVG. " +
      "The GEOMETRY is now hers to the pixel — outer 46, band 5.5, hole 35 — but the technique " +
      "differs and always will, and the colour cannot be compared at all: her markup still reads " +
      "`var(--ring-70)`, and her own tokens.css retired --ring-70 and --ring-73 in v4.10 with the " +
      "reason (R24: a point of a curve is never a token; the ring colour is the oklab mix of " +
      "goal-start to goal-mid to goal-end at the standing value, and that formula is the source). " +
      "We implement the formula. Her drawing points at a colour she has withdrawn.",
  },

  // ── DATA ────────────────────────────────────────────────────────────────────
  {
    /* NARROWED, because the old form would now excuse copy. It read "the width of an answer or a
       reading line follows its text" — but a reading line is prose, and two prose lines that
       differ may differ in WORDING, which is a design difference and not data. Only a figure
       against a DIFFERENT figure is decidable, and only its width: measured, 54 findings, all
       merkbaar or subtiel. Height is deliberately excluded — 40 figure pairs differ in height
       (ours 19.5-20 against her 13-14) and a line box does not follow the digits. */
    when: (f) => f.key === "w" && isFigure(f.part) && isFigure(f.refIs) && f.part !== f.refIs,
    verdict: "DATA",
    why:
      "The width of a figure follows its digits, and her figures are not ours. Restricted to " +
      "width and to a figure paired with a DIFFERENT figure: prose that differs may differ in " +
      "wording, and a height difference on a one-line amount is a line box, not a number.",
  },
  /* DROPPED — measured false in the direction that matters. It judged a height difference on an
     answer or reading line as "one side wraps and the other does not". Of the figure pairs whose
     height differs, all 40 are one line on both sides: ours 19.5-20px against her 13-14px, in
     four fixed pairs. That is our line box, not her sentence, and it stays OPEN. */
  /* DROPPED — same two vanished keys as the Transacties row-count rule: no `rows` part, no
     `count` key. A row present on one side only now surfaces as an unpaired `exists`, and no rule
     claims it is data unless the card it belongs to says so (Trends, Transacties). */
  {
    /* Her tile is a 27x27 square and the audit names it `vlak 27x27` on both sides, so the
       element is nameable again. Measured on this run: exactly two cards differ here, and NOT the
       two the old text named — Terugkerend (her bronze #7A5F16 against our resting #F0ECE3) and
       Begrotingen (her clay #9A4834). Inkomstenbronnen no longer differs at all. This verdict
       says her mock hard-codes the signal and ours computes it; it does NOT certify that our
       threshold logic is right, which is a question for that card's own tests. */
    when: (f) => /^vlak 27x27/.test(f.part ?? "") && (f.key === "bg" || f.key === "color"),
    verdict: "DATA",
    why:
      "R16's filled tile is the card's ONE signal, and whether it fires is a fact about the " +
      "numbers. Her mock hard-codes it on Terugkerend (bronze) and Begrotingen (clay); on this " +
      "dataset neither rule fires, so both tiles rest. Valutarisico used to be the exception and " +
      "no longer is: she corrected her own markup, and both sides now paint the resting tile.",
  },

  /* DROPPED — the premise is false. It said this dataset has no previous-month snapshot, so the
     delta line is suppressed. Rendered: our card carries "-€ 1.527 / ten opzichte van vorige
     maand" exactly where hers carries "-€ 1.529 / minder dan in juli". Both lines are there; the
     WORDING differs, which is a copy difference and hers to settle. OPEN. */
  /* DROPPED — it keyed on a `shape` part that no longer exists, and what it actually said is a
     limit of the pairing, not a judgement on a finding: shapes are compared by hand with
     `card.mjs`. That limit belongs in the audit's notes, where it is already printed, not in a
     register of verdicts where it reads as coverage. */
  {
    /* THE SAME RECORDED DEVIATION, one element down — and it is where 50 of the loudest findings
       on the board were sitting. Her row is a single grid div:

         display:grid; grid-template-columns:minmax(0,1fr) 274px 102px 112px 24px;
         gap:12px; align-items:center; padding:13px 4px;
         border-bottom:1px solid var(--line-soft)

       so the rule, the padding and the gap belong to the ROW and her cells are bare divs, which
       is why the probe names them `doos` — a box that paints nothing. A real <table> cannot do
       that: a <tr> takes no padding, so ours live on each <td>, which therefore paints a border
       and gets named `lijn`. That one pairing — our `lijn` against her `doos` — is the whole
       class, and it carries six properties: the border itself, the cell height (64 against her
       40, the padding being inside ours), its width, its padding, its gap, and an inherited
       font-size on a box with no text of its own.

       Scoped so it cannot reach anything else: a text run is never a `lijn`, so type, ink and
       spacing INSIDE the rows still pair and are still compared, and the ROW-level boxes
       (1190 against 1206 wide) are not `lijn`/`doos` pairs either and stay open. */
    when: (f, s) =>
      s.title === "Transacties" &&
      /^lijn /.test(f.part ?? "") &&
      /^doos /.test(f.refIs ?? "") &&
      ["borderBottom", "h", "w", "pad", "gapStyle", "fs"].includes(f.key),
    verdict: "BEWUST",
    why:
      "Her transaction row is one grid <div> carrying `padding:13px 4px`, `gap:12px` and the " +
      "1px rule, with bare cells inside it. Ours is a real <table> — a recorded deliberate " +
      "deviation (design-system.md) — and a <tr> cannot take padding, so all three live on the " +
      "<td>s. So her cell paints nothing and ours paints a border, and the cell's height, width, " +
      "padding, gap and inherited font-size all follow from where the row's chrome is allowed to " +
      "sit. What a reader sees is one rule under each row on both sides, at the same inset.",
  },
  {
    /* The title is a text run again, so it can be named by its text. Verified: the finding is
       there, `lh app="20.4px" ref=null` on the run "Transacties" — null being a <span> that
       declares no line-height at all. */
    when: (f, s) => s.title === "Transacties" && f.key === "lh" && f.part === '"Transacties"',
    verdict: "BEWUST",
    why:
      "Her own prototype has two title elements: a <div> at line-height 1.2 on twelve cards and a " +
      "bare <span> with none on Transacties. Ours is one shared card head, and it takes her " +
      "twelve-card value. One leading for one title style.",
  },

  /* REMOVED BY ADR-0018, DELIBERATELY LEFT OPEN.
     This slot held a BEWUST verdict for Trends per categorie's legend gap: hers declares 10px and
     ours 5px, and the PAINTED result was the closer of the two because "Minder" was set in Hanken,
     which runs ~5px wider at 11.5px than her Instrument Sans. The gap absorbed the font.
     Both documents now render Instrument Sans, so that premise is gone — and a verdict whose
     reason has lapsed is worse than no verdict, because it keeps a difference explained after the
     explanation stopped being true. It reports OPEN until the swatch positions are re-measured
     side by side; if 10px now lands closer, her declared value is simply right. */

  // ── HAAR UITSPRAKEN VAN 31 JULI 2026 ────────────────────────────────────────
  // Both of these were VRAAG until she answered round 2. Neither is settled by our reading of her
  // markup — the markup on disk still says the opposite, because the four files she updated have
  // not been delivered. Her own new R0 SECOND EXCEPTION decides that: a dated decision with a
  // reason is not a description, so the rule wins and the markup is what lags.
  {
    /* THE FAMILIES ON GELDSTROOM — her zending of 14 September 2026, and her R0 second
       exception decides it the same way as the two rulings above: a dated decision with a reason
       beats the markup that lags. Her ijkpunt still paints every stem `--h3` and the named one
       `--h5`; her zending paints head and stem in the colour of the post's FAMILY ("Geldstroom
       voorop"), the head the token with the hairline, the stem the token mixed with 35% of the
       surface. The 3px stems and 8px heads are the only elements the zending reaches on this
       card; a size, a gap or a face that differs here is still open. Both themes: she delivered a
       dark value for each of the ten. */
    when: (f, s) =>
      s.title === "Geldstroom" &&
      (f.key === "bg" || f.key === "boxShadow") &&
      /^vlak (3x\d|8x8)/.test(f.part ?? ""),
    verdict: "BEWUST",
    why:
      "Her zending of 14 September 2026 gives every category a family colour and puts it on " +
      "Geldstroom first: head = the family's token with the hairline, stem = the token mixed with " +
      "35% surface. Her board on disk predates it and still draws the heat ramp. The ten tokens " +
      "are --cat-* in globals.css; the resolver is lib/category-family.ts.",
  },
  {
    /* THE STONE — the owner's decision of 13 September 2026, taken on the colour canvas
       ("Balance dashboard in kleur", direction B · Inktsteen) and taken for this one card: Vermogen
       stands on Papier's Ink Green with the linen as its ink, and everything inside it — label,
       figure, badge, chip, the line and its area — re-reads the card's tokens against that ground
       (`.card-stone`, globals.css). Her board draws the card on the same linen as its neighbours,
       so every colour finding on this card, in the light theme, is that decision and not a drift.
       Light only: the rule stops at the theme, because the card does — `html:not(.dark)`.
       Keyed on the colour keys alone; a size, a gap or a face that differs here is still open. */
    when: (f, s) =>
      s.title === "Vermogen" &&
      s.theme === "light" &&
      ["bg", "color", "border", "borderTop", "borderBottom", "borderLeft", "borderRight"].includes(
        f.key,
      ),
    verdict: "BEWUST",
    why:
      "Vermogen is the stone: the one dark card on the board, the owner's choice of 13 September " +
      "2026 for this card alone. Its ground is --c1 and its ink the linen; label, badge, chip and " +
      "line re-read the card's tokens against it (`.card-stone`). Her board keeps the card on the " +
      "linen. Light only — the dark theme is hers and the class stops at `html:not(.dark)`.",
  },
  {
    /* RE-ESTABLISHED BY RENDERING BOTH, and it turned out to be a different thing entirely.
       This rule used to say she had rewritten the closing sentence, that we had built it, and
       that her file on disk still carried the old one. Her file no longer does — the new package
       carries "het deel dat dagelijks beweegt" — and the difference on the board is not the
       sentence at all. Read side by side in the RUNNING month, our card renders her three columns
       and her sentence word for word:

         OURS (monthSteps=0)   "Rekeningen · Beleggingen & crypto · Bezittingen − schulden"
                               "35% zit in beleggingen en crypto — het deel dat dagelijks beweegt."
         HERS                  "Rekeningen · Beleggingen & crypto · Bezittingen − schulden\"
                               "80% zit in beleggingen en crypto — het deel dat dagelijks beweegt."

       The audit sits on `monthSteps: 2`, a CLOSED month, where the card switches to the other
       decomposition it is built for — "Stand op 1 jun" plus "Verandering in juni", and the
       first-measurement sentence. Her still is a month in progress. Her own R20: a card that can
       say less changes what it measures rather than leaving a gap. Two states of one card, and
       the period is the difference. Keyed on HER element names, which never move, rather than on
       ours, which carry the month. The wrappers around the column keep their own findings. */
    when: (f, s) => s.title === "Vermogen" && VERMOGEN_SAMENSTELLING.has(f.refIs ?? f.part),
    verdict: "DATA",
    why:
      "Her board stands in a month IN PROGRESS and the audit reads ours in a CLOSED one, where " +
      "this card is built to decompose net worth by time (opening stand plus change) instead of " +
      "by composition (accounts, investments, possessions minus debts). Measured in the running " +
      "month, our card draws her three columns and her closing sentence word for word. Her R20: a " +
      "card that can say less switches what it measures rather than leaving a gap.",
  },
  /* DROPPED — the difference it explained is gone from her side. She had card 12 carrying a warn
     tile in the markup while her prose never did; this package's markup gives it
     `background:var(--card2); color:var(--ink2)`, the resting tile, and the audit reports no
     ground or ink difference on that 27x27 square at all. Her correction landed; the verdict has
     nothing left to judge. (The reasoning it carried — that a SHARE of foreign currency is the
     wrong quantity to threshold, and the right one waits on the historical rate — lives on in
     design-system.md, where it belongs.) */
  {
    /* No `gap-above` any more: the difference surfaces as a WIDTH on the reading line, because
       the two lines are different sentences. Keyed on HER side, which is a still and never moves;
       ours carries the date and would need a new key every month. Measured: hers reads
       "≈ per dag · nog 6 dagen" at 172.3px, ours "tot 31 augustus · ≈ per dag …" at 265.6px. */
    when: (f, s) => s.title === "Veilig om uit te geven" && f.refIs === '"≈ per dag · nog 6 dagen"',

    verdict: "BEWUST",
    why:
      "Her reading line is short enough to sit BESIDE the 40px figure (measured: her x=227 against " +
      "a figure ending at 213); ours starts a line of its own because it carries one clause more. " +
      'That clause is her own R18 — "een kaart die de kop niet volgt zegt in zijn duidingsregel ' +
      'welke periode hij wél toont", and R18 names Veilig om uit te geven by name as one of the ' +
      "nine. Her markup omits it, R18 is starred new with a reason, and her R0 second exception " +
      "settles that direction: the rule wins, the markup lags. Whether it wraps is then data — the " +
      "date and the amount decide the width.",
  },
  /* DROPPED — it claimed the wiring is present and only the data is missing, and that can no
     longer be re-established from what the probe emits. Rendered side by side in the running
     month, our Prognose forecasts NET WORTH to 31 August where hers forecasts the CHECKING
     ACCOUNT to 31 July; ours omits her three axis labels (1 jul / vandaag / 31 jul) and paints a
     ground behind the chart where hers has none. Whatever the trend line is, "no transactions
     yet" does not cover it. The whole card goes back on the board. */
];

/**
 * How often each rule fired, so a rule that can no longer match says so.
 *
 * SIXTEEN OF THESE RULES WERE DEAD AND NOTHING SAID SO. They were written against an older probe
 * that emitted seven NAMED parts per card — tile, title, subtitle, answer, reading, shape, rows,
 * footer — and a `count` key. The audit moved to element-wise pairing and now emits `nameOf(row)`
 * instead: "doos 638x43", "vlak 392x55", a quoted text run. Measured on the current run: zero
 * findings carry any of those seven names, zero carry `count`, and sixteen rules key on exactly
 * them. The judgements were written, defended and then quietly stopped applying — 906 of 5026
 * findings judged where the register covers far more.
 *
 * This is the same shape as everything else this harness has been wrong about: a mechanism that
 * exists and is not connected. The difference is that a probe reports too much and a dead verdict
 * reports too little, so it reads as progress in the wrong direction — the OPEN count goes UP and
 * looks like honest measurement.
 */
const FIRED = new Array(RULES.length).fill(0);

/** First matching rule, or OPEN. */
export function judge(finding, surface) {
  for (let i = 0; i < RULES.length; i++) {
    const r = RULES[i];
    let hit = false;
    try {
      hit = r.when(finding, surface);
    } catch {
      hit = false;
    }
    if (hit) {
      FIRED[i] += 1;
      return { verdict: r.verdict, why: r.why };
    }
  }
  return { verdict: "OPEN", why: null };
}

/**
 * The rules that matched NOTHING in this run, named by their first line of reasoning.
 *
 * A rule may legitimately be silent — the condition it judges may not be on the board today. But
 * silence has to be visible, because the alternative is what happened here: sixteen judgements
 * that could not fire, and a report that called their findings unexplained.
 */
export function silentRules() {
  /* The INDEX is not decoration. Two rules in this file open with the same 72 characters — both
     Transacties table rules do — and a silent list that names them only by their reasoning cannot
     say which of the two went quiet. A register that reports its own gaps ambiguously is the same
     defect one level up. */
  return RULES.map((r, i) => ({
    rule: i,
    fired: FIRED[i],
    why: r.why.slice(0, 72),
    verdict: r.verdict,
  })).filter((r) => r.fired === 0);
}

/** Total rules, so a report can say "N of M". */
export const RULE_COUNT = RULES.length;
