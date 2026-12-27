"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { BookOpen } from "lucide-react";

import { useCategoryName } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";

import { KNOWN_LIMIT_BY_ID, type KnownLimitId } from "./known-limits";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { figureDefinition } from "@/lib/help/figure-definitions";
import type { CalcStep, DerivationInput, DerivationTrace, FigureTrace } from "@/lib/types";
import { stepMessage } from "@/lib/figure-steps";
import {
  cn,
  formatCount,
  formatDecimal,
  formatEur,
  formatPercent,
  splitCurrencySymbol,
} from "@/lib/utils";

/**
 * A FIGURE THAT EXPLAINS ITSELF, opened from the figure and closed by default.
 *
 * THE MEASUREMENT BEHIND IT. Twenty figures carry a machine-checkable trace of how they were
 * computed, and before this nothing showed one to a reader: four components touch a `_trace` field
 * and all four use it as data — counts, chart legs — never as an answer to "what is this number".
 * The sentence that says what each figure MEANS sits in the glossary, tied to the trace by the
 * `fig:` marker in its own source comment, and that comment is stripped before the page renders.
 * So the join existed in the repository and nowhere a screen could reach it.
 *
 * IT COSTS NO PERMANENT TEXT, which is the constraint this was built under. The maintainer's words:
 * "ik wil niet nog meer teksten op het scherm". So this adds no line, no sentence and no control —
 * it goes INSIDE a drawer the card already has, behind a chevron a reader already knows, and is
 * seen only by someone who asked. The established `CardDrawerTrigger` was the obvious host and is
 * the wrong one: it carries a sentence of its own, and fifteen of those is the outcome this exists
 * to avoid.
 *
 * A FIGURE WITH NO DEFINITION RENDERS NOTHING, rather than opening onto a hole (her v4.8 ruling,
 * the same reason `CardDrawerTrigger` takes an `empty` prop). The rule outlives its count: a figure
 * the glossary does not name renders nothing. It once read "ten of the twenty" — every one of the
 * sixteen spec versions in the registry is named in `docs/help/glossary.md` today, so nothing stays
 * quiet for that reason any more, and the sentence was describing a tree that had moved on.
 */

/**
 * The panel: a name, one sentence, and the ledger that adds up to the figure.
 *
 * NO WALL OF TEXT, which is the maintainer's standing constraint and was the first draft's failing.
 * The glossary entry runs to three or four sentences; only the FIRST one is a definition and the
 * rest is detail, so the rest stays behind the Help link where a reader who wants it will look. A
 * popover that has to be read is a popover nobody opens twice.
 *
 * AND A DASH IS NEVER LEFT BARE. When the trace declares a degraded condition the panel says what
 * it is, because "a dash on a total with no reason is a puzzle; 'rate for CHF unknown' is a
 * message" — her rule of 13 August, which is also why `CardCaveat` exists.
 */
/**
 * One step's line, in the reader's language when we have phrased it and in English when we have not.
 *
 * The fallback is not a stopgap to be tidied away later: 37 steps are constructed across the
 * backend and the ones a reader can actually open are a subset, so a step arriving with no phrasing
 * is the normal case for the rest of them — and an English sentence that is TRUE beats a key, a
 * blank, or a guessed translation.
 */
/** A figure's explanation is one of two records: steps that sum, or inputs that derive. */
type AnyTrace = FigureTrace | DerivationTrace;

function isDerivation(trace: AnyTrace): trace is DerivationTrace {
  return "inputs" in trace && !("steps" in trace);
}

/* A DERIVATION'S VALUES ARE NOT ALL MONEY, so each is written in its own unit — the one thing
   `formatEur` cannot do for the steps of a sum. A score on a 0–1 scale reads as a percentage (the
   forecast's reliability factors); a score on the health's 0–25 parts reads as the figure it is;
   days are counted; months take one decimal; everything with a currency code is money. */
function formatDerived(value: number, unit: string, trace: DerivationTrace): string {
  if (/^[A-Z]{3}$/.test(unit)) return formatEur(value, "exact", unit);
  if (unit === "days") return formatCount(value);
  if (unit === "months") return formatDecimal(value, 1);
  if (unit === "score" && trace.max_result === 1) return formatPercent(value * 100);
  return formatDecimal(value, trace.result_precision ?? 0);
}

function useStepLabel() {
  const t = useT();
  /* THE RESOLVER IS HANDED DOWN, because `figure-steps.ts` is a plain module and cannot call a
     hook. A budget step's `op` carries the category id, and until now the ledger printed the
     DATABASE name beside it — English on every install, under Dutch chrome. Imported from
     `@/hooks/queries/categories` rather than the barrel: six sibling tests blanket-mock
     `@/hooks/use-api` and would hand back a query object where a function is expected. */
  const catName = useCategoryName();
  return (trace: FigureTrace, step: CalcStep): string => {
    const message = stepMessage(trace, step, catName);
    if (!message) return step.label;
    const rendered = t(message.key as never, message.vars as never);
    // `t` returns the key itself when nothing is behind it. That is a locale gap, not a sentence.
    return rendered === message.key ? step.label : rendered;
  };
}

/** The input's name in the reader's language, where a sentence exists; its English label otherwise. */
function inputLabel(t: ReturnType<typeof useT>, input: DerivationInput): string {
  const key = `figures.input.${input.name}`;
  const rendered = t(key as never);
  return rendered === key ? input.label : rendered;
}

/** What follows the result on the panel's last line — the grip the card shows, or nothing. */
function resultUnitSuffix(t: ReturnType<typeof useT>, trace: DerivationTrace): string {
  if (trace.unit === "months") return ` ${t("common.monthsShort")}`;
  if (trace.unit === "score" && trace.max_result !== 1) return "/100";
  return "";
}

/** @internal Test seam (#1560): tests draw the panel without the wrappers below. */
export function FigureExplain({
  trace,
  figure,
  id,
  className,
  caveat,
  polarity = 1,
  comparison,
  untraced,
}: {
  trace: AnyTrace | null | undefined;
  /**
   * The figure's `spec_version`, for the case where there is no trace to read it from.
   *
   * A HISTORICAL FIGURE HAS NO DERIVATION, and that is not a gap — `_net_worth_at_traced` says so
   * in its own docstring: only the live headline is traced. A past date inside the stored series
   * is read from a stored reading, so there are no steps to show; one before the first reading is
   * calculated from bookings and dated values (#1559), which `untraced` then says instead. Without
   * this the whole affordance vanished the moment a reader picked another period, which is worse
   * than saying so: a control that is there for one period and gone for the next reads as the app
   * being broken.
   */
  figure?: string;
  id: string;
  className?: string;
  /**
   * A known limitation of THIS figure (#550), if one applies right now.
   *
   * It used to sit under the net-worth chart, and it moved here when that drawer was cleared: a
   * limitation belongs with the figure it qualifies, and the one surface that is only ever open
   * because somebody asked about the figure is this one. It costs the board nothing, which is why
   * it could move at all rather than being dropped — `loanPaymentIsWholeAmount` is carried by no
   * other surface in the product, so removing it would have removed the warning outright.
   */
  caveat?: KnownLimitId;
  /**
   * -1 where the surface above renders this figure with the opposite sign to the trace.
   *
   * A trace records a COMPUTATION, and some of them count a magnitude: `expense_trace.result` is
   * positive because `cashflow.py` sums with `absolute=True`, so income minus expenses stays a
   * subtraction rather than becoming a double negative. The tile above it renders the same figure
   * as money leaving, with a minus. Two surfaces showing one figure with opposite polarity
   * contradict each other, and this design system's rule is that the sign glyph is what carries
   * polarity — so the panel adopts the surface's sign, and its steps with it. Every other figure
   * already agrees with its surface, which is why the default is 1 (#892).
   */
  polarity?: 1 | -1;
  /**
   * The comparison the tile's pill made, in full (her answer of 21 September 2026 on F18): the pill
   * says "€ 214 more than to 20 Sep" and this panel says "expenses 1 – 20 Sep against 1 – 20 Aug".
   * One line, quiet, above the reservations; absent when the pill compares last period as always.
   */
  comparison?: string;
  /**
   * What the panel says when there is no trace, in place of `figures.recordedNotComputed`.
   *
   * That sentence is written for a figure read from a stored reading, and it is false of one
   * calculated for a day before the first reading (#1559), so the caller that knows passes the
   * caption its card already shows for that figure. The same sentence is only half true of a
   * stored reading that a later entry completed, and there the caller passes the designer's
   * sentence for that case (her answer 1c of 26 September 2026).
   */
  untraced?: string | null;
}) {
  const t = useT();
  const stepLabel = useStepLabel();
  const spec = trace?.spec_version ?? figure;
  /* THE PAGE COMES FROM THE GLOSSARY, THE WORDS COME FROM i18n. `figure-definitions.json` holds the
     join — which figure points at which help page — because that is not language. The name and the
     sentence a reader reads are keys like every other string in this app: the generator writes the
     English out of the glossary, the translate route fills the other twenty, and Dutch is written
     by hand. A panel that explains a figure in a language the reader did not choose explains
     nothing. */
  const definition = figureDefinition(spec);
  const slug = (spec ?? "").replace(/\./g, "_");
  /* EVERY RESERVATION IS ONE LINE, hers: a 4px dot and a sentence, never two lines and never an
     inline link trailing off the end of one.

     THE KNOWN LIMIT JOINS THE FLAGS HERE rather than arriving as its own block. `CardCaveat` sets
     its sentence and a Help link in ONE wrapping paragraph, which is right on a card — and inside
     this panel, where the sentence runs to three lines, it put the link hard under the last one
     with nothing but the leading between them. The owner, 12 September: "de help staat te dicht op
     de content in de pop-up. Ziet er lelijk uit." In her form that link is not there at all: a
     reservation is a line, and the panel has one foot.

     THE FOOT THEN TAKES THE CAVEAT'S PAGE, which keeps what the old rule was protecting. That rule
     existed because a caveat's own link and the figure's foot both read "Help" and pointed at
     different pages; the caveat's is the more specific, so it wins — and now it wins as the one
     foot instead of as a second link. */
  const flagLines = (trace?.flags ?? [])
    .filter((flag): flag is keyof typeof FLAG_KEYS => flag in FLAG_KEYS)
    .map((flag) => ({ line: t(FLAG_KEYS[flag]), tone: FLAG_TONE[flag] as "warn" | "quiet" }));
  const reservations = caveat
    ? [...flagLines, { line: t(KNOWN_LIMIT_BY_ID[caveat].key), tone: "quiet" as const }]
    : flagLines;
  if (!definition) return null;

  /* The caveat's page is the more specific of the two, so the one foot points there — and its
     SECTION too where it has one, so the foot lands where `CardCaveat` lands rather than at the
     top of the same article. */
  const footPage = caveat ? KNOWN_LIMIT_BY_ID[caveat].page : definition.page;
  const footSection = caveat ? KNOWN_LIMIT_BY_ID[caveat].section : undefined;

  /* THE DEFINITION IS THE CLAUSE BEFORE THE DETAIL, and a colon opens detail as surely as a full
     stop closes a sentence. Splitting on the period alone left "Everything you hold minus
     everything you owe: your active accounts, investments, crypto and the possessions you entered,
     less the debts you entered." — one sentence by grammar, three lines on screen. The enumeration
     after the colon is exactly what the Help page is for. */
  const term = t(`figures.def.${slug}.term` as Parameters<typeof t>[0]);
  const full = t(`figures.def.${slug}.definition` as Parameters<typeof t>[0]);
  const opening = (full.split(/(?<=\.)\s+|:\s+/)[0] ?? full).replace(/[.:]\s*$/, "").concat(".");

  return (
    <div
      id={id}
      data-testid="figure-panel-body"
      /* HER BOX, 12 September 2026: padding 15 17 13, gap 11, and the panel draws its own ground
         rather than taking the shared popover's. `relative` is for the arrow below. */
      /* THE BOX ITSELF IS HERE, not on the popover element around it: that one is transparent and
         only carries the eight pixels of the hover bridge. Radius `--r`, the overlay ground and its
         shadow, and no border — "geen rand". */
      className={cn(
        "relative flex flex-col gap-[11px] px-[17px] pb-[13px] pt-[15px]",
        "rounded-[var(--r)] bg-bg-overlay shadow-overlay",
        className,
      )}
    >
      {/* THE ARROW, 8x8 turned 45 degrees on the same ground — top -4 / left 9, so it sits under
          the panel's left edge where the euro sign is. `aria-hidden` and no border: it is the
          box's own corner, not an object. */}
      <span
        aria-hidden
        className="absolute -top-[4px] left-[9px] h-[8px] w-[8px] rotate-45 bg-bg-overlay"
      />

      <div className="flex flex-col gap-[4px]">
        <p className="label-group text-text-secondary">{term}</p>
        <p className="text-[11.5px] leading-[1.55] text-text-secondary">{opening}</p>
      </div>

      {!trace && (
        /* Said, rather than left as an absence. */
        <p className="border-t border-[color:rgb(var(--c-border-soft))] pt-[9px] text-[10.5px] leading-[1.5] text-text-muted">
          {untraced ?? t("figures.recordedNotComputed")}
        </p>
      )}

      {trace && isDerivation(trace) && (
        /* A DERIVATION, NOT A SUM (#893, her rule of 20 September 2026: the unit is the grip, so
           runway, the daily allowance, the reliability and the well-being score open the same
           panel as the money figures). There is no sign column here — a ratio's inputs do not add
           — so the row is the name and the value in its own unit; a weighted input shows its
           weight after the value, muted. The formula the server records is English by design and
           stays off the screen; the inputs and the result are what a reader checks the number
           against. */
        <div className="grid grid-cols-[1fr_auto] items-baseline gap-x-[8px] gap-y-[8px] border-t border-[color:rgb(var(--c-border-soft))] pt-[11px]">
          {trace.inputs.map((input: DerivationInput) => (
            <Fragment key={input.name}>
              <span className="min-w-0 text-[13px] leading-[21px] text-text-secondary">
                {inputLabel(t, input)}
              </span>
              <span className="num whitespace-nowrap font-serif text-[13px] leading-[21px] text-text-primary">
                {formatDerived(input.value, input.unit, trace)}
                {typeof input.weight === "number" && (
                  <span className="ml-[6px] text-[10.5px] text-text-muted">{`× ${formatDecimal(input.weight, 2)}`}</span>
                )}
              </span>
            </Fragment>
          ))}
        </div>
      )}

      {trace && !isDerivation(trace) && trace.steps.length > 0 && (
        /* THE SUM, ON HER THREE COLUMNS: a 13px sign column, the name, the amount. The sign is a
           column of its own and not a prefix on the number, which is what lets the amounts line up
           on their own edge — the way a column of figures is set on paper.

           THE SIGN IS READ OFF THE STEP'S OWN NUMBER and nothing is recomputed: `result` is the
           signed contribution (the schema says liabilities are negative), so the column shows what
           the arithmetic already did and the amount beside it is its size. The minus is U+2212, her
           F1, not a hyphen. The first row carries no sign, because the first term of a sum is not
           an operation. */
        <div className="grid grid-cols-[13px_1fr_auto] items-baseline gap-x-[8px] gap-y-[8px] border-t border-[color:rgb(var(--c-border-soft))] pt-[11px]">
          {trace.steps.map((step, index) => {
            // A withheld step has neither sign nor size: the dash, never 0.00 (#1954).
            const value = step.result === null ? null : step.result * polarity;
            return (
              <Fragment key={`${step.op}-${index}`}>
                {/* THE CELL SHOWS THE TERM'S OWN SIGN; WHAT STAYS AWAY IS ONLY A LEADING PLUS.
                    That is her sentence, 12 September evening, and it replaces both her original
                    rule and my clause with one that covers both cases. Hers was "eerste rij leeg",
                    which holds while the first term is something to start from — 79.984 + 48.930 …
                    − 243.500 — and stops holding on a panel whose every step is a negative
                    contribution: the expenses breakdown is two steps of 3.000 and 1.200 against a
                    figure of −4.200, and a blank first sign reads 3.000 − 1.200 = 1.800. */}
                <span className="text-center text-[13px] leading-[21px] text-text-subtle">
                  {value === null ? "" : value < 0 ? "\u2212" : index === 0 ? "" : "+"}
                </span>
                {/* THE LEDGER SPEAKS THE READER'S LANGUAGE. `step.label` is English by design —
                    the schema calls it "rendered as data until trace labels are localized" — and
                    `step.op` is the stable code it always said was for exactly this. A step with no
                    phrasing yet keeps its English line rather than showing a key. */}
                <span className="min-w-0 text-[13px] leading-[21px] text-text-secondary">
                  {stepLabel(trace, step)}
                </span>
                <span className="num whitespace-nowrap font-serif text-[13px] leading-[21px] text-text-primary">
                  {formatEur(value === null ? null : Math.abs(value))}
                </span>
              </Fragment>
            );
          })}
        </div>
      )}

      {trace && (
        /* AND THE HEAVIER LINE SITS UNDER THE SUM, as on paper: --c-border-soft opens the column,
           --c-border closes it. A derivation's result is written in its own unit, with the unit
           beside it the way the card writes it; a derivation with no result (runway when nothing
           is spent) says so with the dash every withheld figure uses. */
        <div className="grid grid-cols-[13px_1fr_auto] items-baseline gap-x-[8px] border-t border-[color:rgb(var(--c-border))] pt-[9px]">
          <span aria-hidden />
          <span className="text-[13px] font-semibold leading-[21px] text-text-primary">{term}</span>
          <span className="num whitespace-nowrap font-serif text-[17px] leading-[21px] text-text-primary">
            {isDerivation(trace)
              ? trace.result === null
                ? "\u2014"
                : `${formatDerived(trace.result, trace.unit, trace)}${resultUnitSuffix(t, trace)}`
              : formatEur(trace.result === null ? null : trace.result * polarity)}
          </span>
        </div>
      )}

      {comparison && (
        <p data-figure-comparison className="text-[10.5px] leading-[1.5] text-text-muted">
          {comparison}
        </p>
      )}

      {reservations.length > 0 && (
        /* WHY A PART IS UNDER A CONDITION, in the reader's own language.
           These arrive as identifiers — `crypto_value_frozen`, `stale_fx_rate` — and the first
           draft printed them, which put a backend token on a reader's screen. The vocabulary is
           closed and lives in `figure_trace.py`, so it maps like any other server enum: the server
           sends the key, the screen says the sentence. A flag with no sentence says nothing rather
           than showing its own name.

           TWO TONES, HERS: a rate that is older than allowed is a warning and takes --c-warn with
           --c-warn-text; everything else is a plain reservation and takes the quiet dot. One line
           per reservation, never two. */
        <div className="flex flex-col gap-[6px]">
          {reservations.map(({ line, tone }) => (
            <p key={line} className="flex items-start gap-[7px] text-[10.5px] leading-[1.5]">
              <span
                aria-hidden
                className={cn(
                  "mt-[5px] h-[4px] w-[4px] flex-none rounded-full",
                  tone === "warn" ? "bg-warn" : "bg-[color:rgb(var(--c-border-strong))]",
                )}
              />
              <span className={tone === "warn" ? "text-warn" : "text-text-muted"}>{line}</span>
            </p>
          ))}
        </div>
      )}

      {/* NEVER TWO LINKS READING "HELP" IN ONE PANEL. `CardCaveat` carries its own — that is its
          design, the limitation and the way to the explanation together — and stacking a second
          one beneath it gave the reader two identical words pointing at different pages, with
          nothing to choose between them. The caveat's is the more specific of the two, so it wins
          when both apply; the figure's page stays reachable from the glossary either way.

          HER FOOT IS NOT `HelpLink`, and that is the one place this panel leaves the shared
          component. Hers says what it opens — "more about this figure" rather than "Help", which
          also retires the collision above — and it is set at --fs-micro/600 on --c-accent-text with
          an underline, because "interactie draagt gewicht, geen tint". `cn` here joins rather than
          merges, so passing those as an override onto HelpLink's own `text-xs text-text-muted`
          would leave the winner to stylesheet order. */}
      {
        <div className="flex justify-end">
          <Link
            href={footSection ? `/help?p=${footPage}#${footSection}` : `/help?p=${footPage}`}
            className="inline-flex items-center gap-[6px] text-[10.5px] font-semibold leading-[1.5] text-accent-text underline decoration-1 underline-offset-[3px] transition-colors hover:text-text-primary"
          >
            <BookOpen size={12} strokeWidth={stroke16(1.3)} aria-hidden />
            {t("figures.moreAboutThis")}
          </Link>
        </div>
      }
    </div>
  );
}

/* Hover is a hint, not a click: long enough that sweeping the pointer across a row of figures
   opens nothing, short enough that pointing at one feels immediate. Closing waits longer than
   opening so the pointer can travel from the symbol into the card without it vanishing. */
/** The closed flag vocabulary from `backend/app/schemas/figure_trace.py`, as sentences. */
const FLAG_KEYS = {
  crypto_value_frozen: "figures.flag.cryptoValueFrozen",
  crypto_never_valued: "figures.flag.cryptoNeverValued",
  stale_fx_rate: "figures.flag.staleFxRate",
  uncategorized_residual: "figures.flag.uncategorizedResidual",
} as const;

/* HER TWO TONES, and the split is about the rate rather than about severity: an exchange rate that
   is older than allowed is the one reservation whose figure could be wrong BY AN AMOUNT, so it
   takes the warning colour. The others say what a number is made of — crypto valued at the last
   sync, a residual that may hold reconciliation — and take the quiet dot. A flag added later
   without an entry here reads as quiet, which is the safe way round. */
const FLAG_TONE: Record<keyof typeof FLAG_KEYS, "warn" | "quiet"> = {
  stale_fx_rate: "warn",
  crypto_value_frozen: "quiet",
  // A wallet that never synced is in the figure at 0: wrong by an amount, so the warning tone (#1346).
  crypto_never_valued: "warn",
  uncategorized_residual: "quiet",
};

const OPEN_AFTER_MS = 140;
/**
 * NOT AN INTENT DELAY ANY MORE — one frame, and that is a race rather than a hesitation.
 *
 * It was 220ms, and it existed to bridge the eight pixels between the symbol and the panel: without
 * it the pointer left the trigger, nothing was under it, and the card closed on the way to its own
 * link. Her answer of 12 September removes the gap instead — the panel covers it — so the bridge
 * has nothing left to carry: "Er is geen gat om te overbruggen, en dan hoort er ook geen duur bij
 * die niet op de ladder staat."
 *
 * What is left is the ordinary leave/enter race: the pointer leaves the trigger and enters the
 * panel in that order, and a zero delay would close and immediately reopen — one frame of flicker
 * on every crossing. 16ms is long enough that the enter lands first and short enough that nobody
 * waits for it.
 */
const CLOSE_AFTER_MS = 16;

/**
 * An amount whose CURRENCY SYMBOL explains the whole figure.
 *
 * WHY THE SYMBOL. It is the one part of a money figure that is always present, never carries the
 * answer, and costs no space to point at. The first version of this put the explanation in the
 * net-worth drawer; the maintainer's verdict was that the drawer already holds a trend, a movement
 * breakdown and a milestone list, and one more block there is too much. Hanging it on the symbol
 * costs the board nothing at all and reads the same on every card that gets it later.
 *
 * NOT HOVER ALONE. A hover-only affordance does not exist for a keyboard or a finger, so the
 * symbol is a real button: pointer opens it, focus opens it, tap toggles it, Escape closes it.
 * That also makes it announce itself, which a `title` attribute never does.
 *
 * The amount keeps its own formatting exactly — `splitCurrencySymbol` cuts the finished string, so
 * abbreviation, sign placement and the locale's symbol side are still the formatter's decisions and
 * the three pieces re-join to what it returned.
 */
export function ExplainableAmount({
  trace,
  formatted,
  label,
  className,
  panelId,
  caveat,
  figure,
  polarity = 1,
  comparison,
  untraced,
}: {
  trace: FigureTrace | null | undefined;
  /** The figure's `spec_version`, so a period with no trace still explains itself. */
  figure?: string;
  /** The amount as the caller already formatted it. */
  formatted: string;
  /** What the control announces — the figure's own name reads better than "explain". */
  label: string;
  className?: string;
  panelId: string;
  caveat?: KnownLimitId;
  /** Passed straight through to the panel — see `FigureExplain`. */
  polarity?: 1 | -1;
  /** Passed straight through to the panel — the comparison the tile's pill made, in full. */
  comparison?: string;
  /** Passed straight through to the panel — see `FigureExplain`. */
  untraced?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const definition = figureDefinition(trace?.spec_version ?? figure);

  const schedule = useCallback((next: boolean, delay: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setOpen(next), delay);
  }, []);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  const { before, symbol, after } = splitCurrencySymbol(formatted);
  /* Nothing to explain, or nothing to point at: the amount stays exactly the text it was, rather
     than becoming a control that opens onto a hole (her v4.8 ruling). */
  if (!definition || !symbol) return <span className={className}>{formatted}</span>;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <span className={className}>
        {before}
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={label}
            /* HER ONE ADDITION TO THE SYMBOL ITSELF (getalherkomst, 12 September): nothing about
               the glyph changes — no size, no ink, no hover — only the handholds. `aria-label` and
               opening on hover AND focus were already here; this is the third. */
            aria-expanded={open}
            aria-controls={panelId}
            /* THE CLICK STOPS HERE. This control is mounted inside whatever draws the figure, and
               some of those are themselves clickable — the Safe-to-spend card's `Collapsed` is a
               real <button> whenever the reader has an upcoming bill, so pressing the euro sign
               both opened this panel and toggled that drawer, in one gesture. A control nested in
               a control is the caller's shape to fix, but a control that lets its own click travel
               on is this component's, and it is the half that is fixed everywhere at once. */
            onClick={(event) => event.stopPropagation()}
            onPointerEnter={(event) => {
              if (event.pointerType === "mouse") schedule(true, OPEN_AFTER_MS);
            }}
            onPointerLeave={(event) => {
              if (event.pointerType === "mouse") schedule(false, CLOSE_AFTER_MS);
            }}
            onFocus={() => schedule(true, 0)}
            onBlur={() => schedule(false, CLOSE_AFTER_MS)}
            className={cn(
              /* THE GLYPH LIGHTS UP, and nothing else moves. A ground behind the symbol was the
                 first answer to "how does a reader know this is here"; the maintainer's verdict on
                 seeing it was that the block behind the character is not attractive, and the sign
                 itself should GLOW — and the glyph's own colour stays exactly as the figure gives it,
                 which was his first ruling and still stands. Only the halo carries the tone.
                 IT IS THE BRAND'S OWN WARM TONE and not a money colour, which is the whole of the
                 choice. `--c-accent` was the obvious pick and measured useless: in this palette it
                 is `36 30 22`, the same near-black as the digits, so a glow of it on paper reads as
                 a slightly bolder character and nothing more. The only saturated colours in the set
                 are income, expense, warn and danger — every one of them carries meaning that a
                 hover affordance must not borrow. `--c-brand-dot` is the logo's own sand, identical
                 in both themes, and it means nothing about money.
                 It stays lit while the card is open, because a control whose panel is open and
                 which looks untouched is a control the reader has lost track of. */
              "cursor-pointer rounded-[0.22em] transition-[color,text-shadow]",
              "duration-[var(--t-vinger)] ease-[var(--ease)]",
              "hover:[text-shadow:0_0_0.30em_rgb(var(--c-brand-dot)/0.75)]",
              "focus-visible:outline-none",
              "focus-visible:ring-2",
              "focus-visible:ring-focus-ring",
              open && "[text-shadow:0_0_0.30em_rgb(var(--c-brand-dot)/0.75)]",
            )}
          >
            {symbol}
          </button>
        </PopoverTrigger>
        {after}
      </span>
      <PopoverContent
        align="start"
        bare
        /* SIDE OFFSET ZERO, AND THE EIGHT PIXELS ARE INSIDE — her answer of 12 September, evening:
           "Teken, pijlbrug en doos zijn één zweefgebied. De 8px tussen de kaartrand en de doos
           horen erbij, dus je kunt van het teken naar de voetlink bewegen zonder er tussenuit te
           vallen." The gap is drawn by `pt-[8px]` on this transparent outer element, so the box
           still stands 8px below the card edge and the pointer never crosses anything that is not
           part of the panel. */
        sideOffset={0}
        className={cn("figure-panel w-[320px] max-w-[calc(100vw-32px)] pt-[8px]")}
        onPointerEnter={() => schedule(true, 0)}
        onPointerLeave={() => schedule(false, CLOSE_AFTER_MS)}
        /* Pointing at a figure must not steal the caret from whatever the reader was doing. */
        onOpenAutoFocus={(event) => event.preventDefault()}
        /* AND CLOSING MUST NOT LEAVE A RING BEHIND. Radix returns focus to the trigger when the
           card closes, and a programmatic focus counts as focus-visible — so moving the pointer
           away left a ring drawn around the symbol until the reader clicked elsewhere. Measured
           by the maintainer, in his words: "een lelijke dikke border om het euroteken". A
           keyboard reader still gets the ring, because they never left the trigger to begin
           with. */
        onCloseAutoFocus={(event) => event.preventDefault()}
      >
        <FigureExplain
          trace={trace}
          figure={figure}
          id={panelId}
          caveat={caveat}
          polarity={polarity}
          comparison={comparison}
          untraced={untraced}
        />
      </PopoverContent>
    </Popover>
  );
}

/**
 * THE UNIT IS THE GRIP — #893, her rule of 20 September 2026, and it has no exceptions: the
 * non-digit part of a number is the grip. For an amount that is the currency symbol
 * (`ExplainableAmount` above); for any other figure it is its unit, and a figure without a unit is
 * given one — the score becomes `72/100`. Not the whole figure: a card's answer is set at 40px and
 * whoever reads across it must not open a panel by looking. And no small mark beside it.
 *
 * The caller hands the two parts as the card already writes them; the unit becomes the button
 * with the same handholds, the same halo and the same ink as the euro sign, and nothing about its
 * size changes.
 */
export function ExplainableUnit({
  trace,
  figure,
  value,
  unit,
  label,
  className,
  valueClassName,
  unitClassName,
  panelId,
  caveat,
}: {
  trace: DerivationTrace | null | undefined;
  figure?: string;
  /** The digits, as the card formats them — "2,1", "48", "72", "€ 76". */
  value: string;
  /** The grip — "mnd", "%", "/100", "per dag". */
  unit: string;
  label: string;
  className?: string;
  /** Where the card sets the digits and the unit differently — a 13px serif figure in an
   *  11.5px sentence — each part keeps its own classes; the wrapper takes `className`. */
  valueClassName?: string;
  unitClassName?: string;
  panelId: string;
  caveat?: KnownLimitId;
}) {
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const definition = figureDefinition(trace?.spec_version ?? figure);

  const schedule = useCallback((next: boolean, delay: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setOpen(next), delay);
  }, []);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  if (!definition) {
    return (
      <span className={className}>
        <span className={valueClassName}>{value}</span>
        <span className={unitClassName}>{unit}</span>
      </span>
    );
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <span className={className}>
        <span className={valueClassName}>{value}</span>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={label}
            aria-expanded={open}
            aria-controls={panelId}
            onClick={(event) => event.stopPropagation()}
            onPointerEnter={(event) => {
              if (event.pointerType === "mouse") schedule(true, OPEN_AFTER_MS);
            }}
            onPointerLeave={(event) => {
              if (event.pointerType === "mouse") schedule(false, CLOSE_AFTER_MS);
            }}
            onFocus={() => schedule(true, 0)}
            onBlur={() => schedule(false, CLOSE_AFTER_MS)}
            className={cn(
              "cursor-pointer rounded-[0.22em] transition-[color,text-shadow]",
              "duration-[var(--t-vinger)] ease-[var(--ease)]",
              "hover:[text-shadow:0_0_0.30em_rgb(var(--c-brand-dot)/0.75)]",
              "focus-visible:outline-none",
              "focus-visible:ring-2",
              "focus-visible:ring-focus-ring",
              open && "[text-shadow:0_0_0.30em_rgb(var(--c-brand-dot)/0.75)]",
              unitClassName,
            )}
          >
            {unit}
          </button>
        </PopoverTrigger>
      </span>
      <PopoverContent
        align="start"
        bare
        sideOffset={0}
        className={cn("figure-panel w-[320px] max-w-[calc(100vw-32px)] pt-[8px]")}
        onPointerEnter={() => schedule(true, 0)}
        onPointerLeave={() => schedule(false, CLOSE_AFTER_MS)}
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
      >
        <FigureExplain trace={trace} figure={figure} id={panelId} caveat={caveat} />
      </PopoverContent>
    </Popover>
  );
}
