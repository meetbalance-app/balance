"use client";

import { TrendingUp } from "lucide-react";
import { useIncomeSources } from "@/hooks/use-api";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { useT } from "@/lib/i18n/context";
import { CardEmpty, CardSkeleton, CardStale } from "@/components/dashboard/card-states";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { CardDetail } from "@/components/ui/card-detail";
import type { DashboardPeriodFilter, IncomeSource } from "@/lib/types";
import { cn, formatEur, formatPercent, NOT_MEASURED } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { deel } from "@/lib/vorm";
import { useCardRest } from "@/hooks/use-rest-mode";

interface IncomeSourcesProps {
  period: DashboardPeriodFilter;
  /**
   * The period IN WORDS, for the reading line. R18: a card names the window its figure is for,
   * and now that this card follows the header that window is the header's — "binnengekomen in
   * maart 2026", not a bare year.
   *
   * Was documented here as unused. Owner's ruling of 7 August 2026 brings it back.
   * Old note: this card DOES follow the header's period, and the page header carries
   * it (R18). Still accepted so the dashboard grid keeps compiling until the prop is dropped
   * at the call site.
   */
  periodLabel?: string;
}

/**
 * Her tint ladder, read straight off the reference: one categorical slot, seven steps down.
 * A generated curve would be tidier and would not be hers — the steps are hand-set so the
 * second source still reads as a source and the tail still reads as a tail.
 */
/**
 * HER LADDER for this card, and it is the NEUTRAL one — h5 · h3 · h2, darkest first. The
 * categorical series says "which category"; here every segment is an income source and the only
 * thing the tone encodes is how big it is. The two lighter steps carry a hairline, because they
 * cannot hold their own edge against the card.
 */
const SHARE_STEPS = ["rgb(var(--h5))", "rgb(var(--h3))", "rgb(var(--h2))"] as const;
const stepFor = (i: number) => SHARE_STEPS[Math.min(i, SHARE_STEPS.length - 1)]!;
const stepHair = (i: number) =>
  i === 0 ? undefined : "inset 0 0 0 1px rgb(var(--alloc-hairline))";

const RE_PAYMENT_PREFIX = /^(?:CCV|BCK|TMC|ADYEN|MOLLIE|IPAYMENT)\*/i;
const RE_TRAILING_PAS = /,?\s*PAS\s*\d+.*$/i;
const RE_TRAILING_META = /,\s*(?:NR|KNR|REF|IBAN)\s*\d[\w\s]*$/i;
const RE_MULTI_SPACE = /\s{2,}/g;
const LEGAL_SUFFIXES = new Set(["BV", "NV", "VOF", "CV", "VZW", "LLC", "LTD"]);

function titleCaseToken(token: string): string {
  const upper = token.toUpperCase();
  if (LEGAL_SUFFIXES.has(upper)) return upper;
  if (token.length <= 2) return upper;
  return token.charAt(0).toUpperCase() + token.slice(1).toLowerCase();
}

function normalizeIncomeSourceName(raw: string): string {
  let value = raw.trim();
  const upper = value.toUpperCase();

  if (upper.includes("ABN AMRO INZAKE GELDMAAT")) {
    return "Geldmaat (ABN Amro)";
  }
  if (upper.includes("PICNIC BY BUCKAROO")) {
    return "Picnic";
  }
  if (upper.includes("ONLINE PAYMENT STICHTING")) {
    return "Online Payment Stichting";
  }
  if (upper.includes("ZALANDO PAYMENTS GMBH")) {
    return "Zalando";
  }

  value = value.replace(RE_PAYMENT_PREFIX, "");
  value = value.replace(RE_TRAILING_PAS, "");
  value = value.replace(RE_TRAILING_META, "");
  value = value.replace(RE_MULTI_SPACE, " ").trim();

  if (value.includes("|")) {
    const segments = value
      .split("|")
      .map((segment) => segment.trim())
      .filter(Boolean);
    const best = segments.find((segment) => /[A-Za-zÀ-ÖØ-öø-ÿ]{3,}/.test(segment));
    if (best) value = best;
  }

  if (!value) return raw.trim();

  return value
    .split(" ")
    .map((token) => titleCaseToken(token))
    .join(" ")
    .trim();
}

/** Exported for the phone's card (#2825, MOB-4): one list of income sources, drawn the same on both. */
export function normalizeIncomeSources(sources: IncomeSource[]): IncomeSource[] {
  const grouped = new Map<string, IncomeSource>();

  for (const source of sources) {
    const name = normalizeIncomeSourceName(source.name);
    const key = name.toLowerCase();
    const entry = grouped.get(key) ?? {
      base_currency: source.base_currency,
      name,
      total: 0,
      count: 0,
    };
    // Two spellings of one employer merge into one row. If either side could not be converted,
    // the merged total cannot be either — it is not the sum of the half that happened to work.
    entry.total = entry.total === null || source.total === null ? null : entry.total + source.total;
    entry.count += source.count;
    grouped.set(key, entry);
  }

  // An unknown total is not a small one: it sorts last on an explicit key, never interleaved.
  return Array.from(grouped.values()).sort(
    (a, b) => (b.total ?? -Infinity) - (a.total ?? -Infinity),
  );
}

export function IncomeSources({ period, periodLabel }: IncomeSourcesProps) {
  /* Per CARD, not per board — and named `cardRest` rather than `rest`, which already means
     something else in at least one of these files. */
  const cardRest = useCardRest();
  const t = useT();
  /**
   * THIS CARD FOLLOWS THE HEADER — owner's ruling of 7 August 2026, and it overrides her
   * `volgtPeriode: false` in `kaarten.json`.
   *
   * Her reason for the calendar year was the CONCENTRATION figure: "54% uit één bron" over a
   * single month is close to noise, because one salary plus one refund reads as near-total
   * concentration. That argument is real and it is why the deviation is written down here rather
   * than quietly made. What outweighed it: the header says a month, and a card that silently
   * answers about a different twelve is the failure R18 exists against — the reader has no way
   * to see that this one card is not listening.
   *
   * What holds the honesty is the reading line, which names the window it is actually showing.
   * If the concentration figure turns out to mislead on short periods, the fix is in the SIGNAL
   * (a floor under it), not in secretly widening the window.
   */
  const { data, isFetching, isError, refetch, dataUpdatedAt } = useIncomeSources(period);

  const sources = normalizeIncomeSources(data ?? []);
  // Gated on the NORMALISED sources: the raw response is grouped and re-summed above, so what
  // the card can draw is this list, not the payload it came from.
  /* `isFetching`, NOT `isLoading`. TanStack holds `isLoading` true only while there is nothing
     yet, so `dimmed` — which is `loading AND has figures` — was a term that could never be true
     on this card: the refresh state her table describes ("bij een VERVERS blijven de oude
     cijfers op 60% opacity") was written here, wired here, and unreachable here. A refresh
     redrew the card at full strength with no sign that anything was happening. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, sources.length > 0);
  const { errored, showStale } = useStaleFallback(isError, sources.length > 0);
  // One unconvertible source makes the whole unanswerable, and every share on this card is
  // measured against that whole. formatEur prints the dash for a null; the shares below withhold
  // themselves rather than quoting a percentage of a total nobody knows.
  const sumOrNull = (rows: IncomeSource[]) =>
    sumAmounts(
      rows.map((b) => b.total),
      rows[0]?.base_currency ?? getBaseCurrency(),
    );
  const total = sumOrNull(sources);
  const top = sources.slice(0, 6);
  const restCount = sources.length - top.length;
  const restTotal = sumOrNull(sources.slice(top.length));
  /**
   * THE CONCENTRATION, and it is the share of the LARGEST SINGLE source.
   *
   * Her sentence is blunt about why: "three sources says nothing; 83% from one source is the
   * risk". The question the card answers is how exposed you are when one thing stops, and that
   * is a property of one source, not of a pair. Measuring the top TWO also made the figure vanish
   * on the one profile it matters most for — a single-source income scored no concentration at
   * all, because the guard needed two.
   */
  /** Payments from one counterparty before it counts as a SOURCE rather than an arrival.
   *  Two, because that is the number the card's own empty state has always promised, and because
   *  at one the concentration figure is an identity (measured: identical sentence at 1, 2 and 3
   *  payments from a single counterparty). */
  const MIN_PAYMENTS_FOR_A_SOURCE = 2;
  /* ONE PAYMENT IS NOT A SOURCE — measured on a fresh install, 30 August 2026 (#750).
   *
   * A single 75 euro peer-to-peer repayment produced "100% of your income depends on one source"
   * with the tile lit amber. Rendering the card against a rising ledger showed why no amount of
   * money fixes it: at one, two and three payments from the same counterparty the sentence is
   * WORD FOR WORD the same, because with one source the share is 100% by construction. It is an
   * identity, not a measurement, and an identity dressed as a risk warning is the day-one class.
   *
   * NOT `sources.length >= 2`, and the rule above says why: a reader whose income really does come
   * from one employer is exactly who this warning is for. Rendered, two sources give "56% from one
   * source" and three give "43%" — so a distinct-source floor would silence the one profile that
   * needs it. What day one lacks is not a second SOURCE but a second PAYMENT.
   *
   * Which is what the card already promises in its own empty state (`income.emptyHint`: "a source
   * appears here as soon as money comes in from a counterparty more than once") and never
   * enforced. The threshold is that promise, made true.
   *
   * THE SUM STAYS. `total` and the rows below are money that really did arrive; only the share
   * and the amber signal wait. Same shape as the withheld health score: the figure is not the
   * claim. */
  const topSourcePaidTwice = (sources[0]?.count ?? 0) >= MIN_PAYMENTS_FOR_A_SOURCE;
  const topShare =
    topSourcePaidTwice && total !== null && total > 0 && sources[0] && sources[0].total !== null
      ? Math.round((sources[0].total / total) * 100)
      : null;
  /**
   * HER THRESHOLD: 75%, not 60. A 60/40 split is not a concentration risk — that is two sources.
   * At 75% the loss of one source can no longer be absorbed by the others, and that is precisely
   * what the signal is saying.
   */
  const CONCENTRATION_SIGNAL = 75;
  const concentrated = topShare != null && topShare >= CONCENTRATION_SIGNAL;
  const stacked =
    restCount > 0
      ? [
          ...top.map((source) => ({ ...source, isOther: false })),
          {
            /* The translator picks the plural off `count` on its own. Branching here as well was
               a second mechanism for one decision, and it is how the singular came to exist in
               two keys — one of which said "1" in a language that may not spell it that way. */
            name: t("income.otherSources", { count: restCount }),
            total: restTotal,
            count: restCount,
            isOther: true,
          },
        ]
      : top.map((source) => ({ ...source, isOther: false }));

  /* ONE VALUE, read by the tile and by the reading line — and the reading line puts it first,
     which is where a signal's reason may never be shed from.

     ITS OWN SENTENCE, and the difference is the verb. "{pct}% uit één bron" says where the money
     came FROM; it served both states, so at 34% and at 100% the words were identical and only the
     colour told them apart — and once the reason has to survive the trim as plain text, colour is
     not available to do that. "hangt aan één bron" says what happens if that source stops, which
     is what the tile means. Same figure, different claim, and the second carries the risk in the
     words rather than in the formatting. Her wording, 12 August. */
  /* A TILE THAT CANNOT EXPLAIN ITSELF DOES NOT LIGHT. The head renders in every state so the card
     keeps its height; the reading line lives inside the non-error branch. So in the error state
     the tile stayed filled — the signal is computed from CACHED data, which is exactly what
     survives a failed refetch — with its reason nowhere on the card. And nowhere for a screen
     reader either: the tile's spoken copy was removed on the reasoning that the reading line now
     always carries the sentence, and that reasoning did not survive this state. My defect, from
     11 August. One token, on the value both siblings already share. */
  const signalValue =
    concentrated && topShare != null
      ? {
          kind: "attention" as const,
          reason: t("income.answerConcentrationRisk", { pct: topShare }),
        }
      : undefined;
  const signal = errored ? undefined : signalValue;

  return (
    <section className="card flex flex-col gap-[15px]">
      {/* R16: this is one of her four signalling cards, and the reason is the concentration —
        so the tile only lights when there IS one. The window is the header's now, and the
        reading line under the figure is what names it. */}
      <CardHeader icon={TrendingUp} title={t("income.title")} signal={signal} />

      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        // The head above renders in every state, so the card keeps its height and its place in
        // the grid while a retry is in flight.
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        <CardSkeleton />
      ) : top.length === 0 ? (
        // No action beside it: what brings a source in is a payment arriving, and the period it
        // arrives in belongs to the page header, not to this card.
        <CardEmpty>{t("income.emptyHint")}</CardEmpty>
      ) : (
        // A refresh keeps the figures on screen at 60% instead of swapping them for a skeleton.
        // The 17px the card gave answer and list as siblings moves onto this wrapper.
        <div className={cn("flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}>
          {/* The card's ANSWER. This total used to sit at the top right of the head, under its own
            "Totaal" label — a figure in a head, competing with the very list that explains it. */}
          {total !== null && total > 0 && (
            <CardAnswer
              value={formatEur(total, "sum")}
              // Her line: "came in · 83% from one source", with the concentration set in the
              // bronze it signals with. The number of sources is NOT the reading — three sources
              // says nothing about your exposure, and the list underneath already counts them.
              /* THE CONCENTRATION IS THE REASON, and it stood at the BACK of this line — the
                 shed-first place. `CardAnswer` puts it in front now, so the sentence the tile
                 signals with is the sentence the line opens with. The bronze it used to be set in
                 goes with the move: a reason is a plain clause, and a clause that carries its own
                 emphasis cannot survive the trim as a string. Reported to the designer. */
              signal={signal}
              note={
                <>
                  {/* R18's period statement lives HERE, not in the subtitle. Her reason is our
                    own rest state: a subtitle carries `data-detail` and leaves in Zen, so a card
                    that puts its period there says it only in the mode where the reader can see
                    everything anyway, and goes silent in the one made for scanning. The reading
                    line has no `data-detail` and stands in both. */}
                  {t("income.answerReceived", { period: periodLabel ?? "" })}
                  {topShare != null && !concentrated && (
                    <>
                      {" \u00B7 "}
                      <b className="font-semibold text-text-secondary">
                        {t("income.answerConcentration", { pct: topShare })}
                      </b>
                    </>
                  )}
                </>
              }
            />
          )}

          <div className="flex flex-col gap-2.5">
            {/* Her share bar: 6px, fully rounded, its segments SEPARATED by 2px and set in one
              categorical slot with a tint ladder. Ours was an 8px block at radius 5 in the accent
              with no gaps at all, so seven sources read as one bar. */}
            {/* R17's shape class "4px · deel". `cardRest`, not `rest` — this file already
              uses `rest` for the REMAINDER of the sources list, and shadowing it here would put
              two unrelated meanings on one name in one component. */}
            <div
              className={cn(deel(cardRest).className, "overflow-hidden rounded-[4px]")}
              data-vorm="deel onder"
            >
              {stacked.map((src, i) => {
                const measurable = total !== null && total > 0 && src.total !== null;
                const ratio = measurable ? (src.total! / total) * 100 : 0;
                const width = measurable && src.total! > 0 ? Math.max(ratio, 2) : 0;
                return (
                  <div
                    key={`seg-${i}`}
                    className="h-full"
                    style={{ width: `${width}%`, background: stepFor(i), boxShadow: stepHair(i) }}
                    /* The width was BOTH here and animated from 0 with a per-segment delay — a
                       staggered grow-in on load, which `beweging.md` rules out along with cards
                       falling into view. The style width is the one that was always true. */
                    /* No `title` on a share of a bar: "een meter is geen besturing", and a
                      native tooltip announces one. The name and the figure are on the row. */
                  />
                );
              })}
            </div>

            {/* R17: DETAIL. The share bar above IS the shape the answer rests on, so it stays;
              this list is the bar's legend, and a legend beside a row list is detail — "€ 6.480
              from five sources, 76% of it from two" is what you would read out, the five names
              with their percentages and amounts are not. The block carries the marker itself and
              takes the plain <div> it replaces: wrapping it would make the wrapper the flex item
              and the 2.5 gap would land under the bar instead of between bar and list. */}
            <CardDetail>
              {stacked.map((src, i) => {
                // ONE decimal, as hers. Rounded to whole percent the third and fourth sources
                // both read "7%" while the list is sorted by a difference the reader can no
                // longer see — the number contradicts the order it is printed in.
                // R12: one decimal below 10%, none above. Every row printing a tenth made
                // "100,0%" out of a single source, where the tenth is noise on a figure that is
                // exactly one hundred.
                const sharePct =
                  total !== null && total > 0 && src.total !== null
                    ? formatPercent((src.total / total) * 100)
                    : NOT_MEASURED;

                return (
                  <div
                    key={`row-${i}`}
                    className="flex items-center gap-[10px] py-[9px] border-b border-border-soft last:border-0"
                  >
                    {/* A 7px SQUARE at radius 2, in the same step as this source's segment
                      above — her mark, and the reason it is not a dot: a round dot is the
                      categorical vocabulary, and nothing here is a category. */}
                    <span
                      className="h-[7px] w-[7px] flex-shrink-0 rounded-[2px]"
                      style={{ background: stepFor(i), boxShadow: stepHair(i) }}
                      aria-hidden="true"
                    />

                    <p
                      className="min-w-0 flex-1 truncate text-[13px] leading-[16px] text-text-primary"
                      title={src.name}
                    >
                      {src.name}
                    </p>

                    {/* The share gets its OWN 34px column on EVERY row, rather than a second
                      line under the two biggest ones. As a meta line it made exactly two rows
                      taller than the rest, which is the single biggest source of unrest in a
                      list — and it hid the figure on precisely the rows you compare against. */}
                    <span
                      className="w-[34px] flex-shrink-0 text-right text-[11.5px] leading-[16px] tabular text-text-muted"
                      title={t("income.shareOfIncome", { pct: sharePct })}
                    >
                      {sharePct}
                    </span>

                    <span className="num tabular whitespace-nowrap leading-[17px] text-[13px] text-text-primary min-w-[64px] text-right">
                      {formatEur(src.total, "row")}
                    </span>
                  </div>
                );
              })}
            </CardDetail>
          </div>
        </div>
      )}
    </section>
  );
}
