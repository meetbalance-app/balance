"use client";

import { Globe } from "lucide-react";
import { useCurrencyExposure, useFxRates } from "@/hooks/use-api";
import { cn, formatDate, formatDecimal, formatWholeCurrency } from "@/lib/utils";
import { CRYPTO_CURRENCY_CODES } from "@/lib/types";
import { useT } from "@/lib/i18n/context";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardAnswer, CardHeader } from "@/components/ui/card-header";
import { SourceNote } from "@/components/ui/source-note";
import { CardDetail } from "@/components/ui/card-detail";
import { useSkeletonGate } from "@/hooks/use-skeleton-gate";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { CardStale } from "@/components/dashboard/card-states";
import { baan } from "@/lib/vorm";
import { useCardRest } from "@/hooks/use-rest-mode";

/** A rate older than this makes the euro figure misleading, not merely stale (v3.6 spec). */
const STALE_AFTER_HOURS = 24;

function hoursSince(updatedAt: string | undefined): number | null {
  if (!updatedAt) return null;
  return Math.floor((Date.now() - new Date(updatedAt).getTime()) / (1000 * 60 * 60));
}

/**
 * Valutarisico — v3.6 `valutarisico.md`.
 *
 * The card's ANSWER is how much money is exposed, in the installation's base (the euro until
 * #1851 let an installation choose). Not the rate, not the percentage:
 * the rate is meta, the amount that can move is the question. What it used to show was a stack
 * of bordered boxes, one per currency, each repeating the code, the euro value, the share and a
 * bar — a list with no answer at the top of it, in a card whose head carried a 32px tile and a
 * 18px glyph from before the v3.5 anatomy existed.
 *
 * TWO figures she specifies are NOT built, because the data does not exist: the realised change
 * since the start of the period (her `EUR -412`) and the per-currency move (`-2,4%`). Both need
 * a rate as at a past date, and `exchange_rates` holds exactly one row per currency — the
 * current one. Adding history means a new table, a migration and work inside the FX service,
 * which is a STOP area. The SHARE of the total stands in for them — not in the reading line any
 * more, which is where this note used to say it was: it has its own block with the figure, its
 * ground and a bar, further down.
 */
export function CurrencyExposureCard() {
  /* Per CARD, not per board: a card the reader kept full ignores the switch. */
  const rest = useCardRest();
  const t = useT();
  const { data, isLoading, isFetching, isError, refetch, dataUpdatedAt } = useCurrencyExposure();
  const { data: fxData } = useFxRates();

  /* FOREIGN IS NOT THE BASE, whichever the base is (#1849). This was `!== "EUR"`: on a dollar
     installation the dollars were 100% exposed and the euro savings were not exposed at all. Each
     row names the base its `balance_base` is in. */
  const rows = (data ?? []).filter((row) => row.currency !== row.base_currency);
  // Only exists when foreign money is in play. One of two cards that hide themselves; the
  // cards modal is where that is explained (v3.6 kaarttoestanden, exception row).
  /* THE REFRESH STATE, from her states table: "bij een VERVERS blijven de oude cijfers op 60%
     opacity". This card only distinguished the FIRST fill, so a refresh threw away figures the
     reader was in the middle of using in order to say "hold on". Same gate nine other cards use. */
  const { skeleton, dimmed } = useSkeletonGate(isFetching, rows.length > 0);
  const { errored, showStale } = useStaleFallback(isError, rows.length > 0);

  /* A CARD THAT HIDES ITSELF MUST NOT APPEAR BEFORE IT KNOWS. The skeleton below was drawn on
     frame one, ungated, and this line removes the card entirely when there is nothing to show —
     so a reader holding only euros got a card that appeared and vanished inside a blink, which
     is the exact flash the 200ms threshold exists to prevent. Under the threshold there is no
     card; past it, `skeleton` stays true for the gate's 400ms floor, so one that did appear is
     not pulled out from under the reader two frames later. */
  if (isLoading && !skeleton) return null;
  if (!isError && !skeleton && rows.length === 0) return null;

  /* THE CARD ABOUT UNCONVERTIBLE CURRENCY, summing converted amounts — so this is the one place
     the hole is guaranteed to appear. `balance_base` is `float | None` server-side; `sum + null`
     is `sum + 0`, which understated the foreign total and therefore the SHARE, on the very card a
     reader opens to find out how exposed they are. Both sides of the ratio refuse together. */
  const complete =
    rows.every((row) => Number.isFinite(row.balance_base)) &&
    (data ?? []).every((row) => Number.isFinite(row.balance_base));
  // `complete` above proved every row is finite; `Number.isFinite` is not a narrowing predicate
  // TypeScript can follow, so the assertion restates what the guard already established.
  const foreignEur = complete ? rows.reduce((sum, row) => sum + row.balance_base!, 0) : null;
  const totalEur = complete ? (data ?? []).reduce((sum, row) => sum + row.balance_base!, 0) : null;
  const sharePct =
    foreignEur == null || totalEur == null || totalEur <= 0
      ? null
      : Math.round((foreignEur / totalEur) * 100);
  /* `sort` on a null comparand yields NaN, and a NaN comparator leaves the order undefined —
     the rows would shuffle between renders. Unmeasured rows sort last, in their original order. */
  const ordered = [...rows].sort((a, b) => {
    const av = Number.isFinite(a.balance_base) ? a.balance_base! : -Infinity;
    const bv = Number.isFinite(b.balance_base) ? b.balance_base! : -Infinity;
    return bv - av;
  });

  /* A ROW IS CONVERTED WITH TWO RATES on a base that is not the euro (#1849): its own, and the
     base's. Reading only the row's left the base's own rate undated and never stale-checked, and
     a euro row, which has no entry of its own, read none at all. The euro base has no entry
     either, so on it this is the row's rate alone, as before. */
  const rateCodes = [...new Set(ordered.flatMap((row) => [row.currency, row.base_currency]))];
  const rateDates = rateCodes
    .map((code) => fxData?.updated_at?.[code])
    .filter((v): v is string => !!v)
    .sort();
  // The subtitle's provenance is when rates were last fetched, so it takes the newest. The
  // WARNING is about the one rate that is too old to decide on, and staleness is decided by the
  // oldest — it used to print the newest beside it, naming a rate that was fine while the one
  // it was about went unnamed.
  const newestRate = rateDates.at(-1);
  const oldestRate = rateDates[0];
  const oldestAge = rateCodes
    .map((code) => hoursSince(fxData?.updated_at?.[code]))
    .filter((v): v is number => v != null)
    .sort((a, b) => b - a)[0];

  // The one case on this card where danger is allowed: a rate old enough that the base figure
  // is misleading, or missing entirely (the base figure is then withheld, not converted).
  const hasFallback = ordered.some((row) => row.rate_is_fallback);
  const isStale = hasFallback || (oldestAge != null && oldestAge >= STALE_AFTER_HOURS);
  const hasCrypto = ordered.some((row) =>
    (CRYPTO_CURRENCY_CODES as readonly string[]).includes(row.currency),
  );

  return (
    <section
      className={cn("card flex flex-col gap-[17px]", dimmed && "opacity-60 transition-opacity")}
    >
      <CardHeader
        icon={Globe}
        title={t("currency.title")}
        subtitle={
          rows.length > 0 ? (
            /* R17: DETAIL — a count and the date the rate was fetched. Not the R18 anchor,
              which the reading line carries ("as it stands now"); this is provenance, and
              provenance is the first thing rest takes. The marker sits inside the subtitle
              slot, so the head keeps its 27px tile height either way. */
            <CardDetail className="truncate">
              {[
                t("currency.subtitleCount", { count: ordered.length }),
                newestRate ? t("currency.subtitleRate", { date: formatDate(newestRate) }) : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </CardDetail>
          ) : undefined
        }
      />

      {/* Figures a failed refresh kept, and when they were last true (#2087). */}
      {showStale && <CardStale lastSuccessAt={dataUpdatedAt} onRetry={() => void refetch()} />}
      {errored ? (
        /* `lastSuccessAt` is her SECOND line, and the one that matters: it says how long the
           card has gone without an answer. Without it the card says only that something failed. */
        <ErrorState lastSuccessAt={dataUpdatedAt} onRetry={() => refetch()} />
      ) : skeleton ? (
        <div className="flex flex-col gap-[17px]">
          <div className="skeleton h-[26px] w-32 rounded" />
          <div className="skeleton h-[11px] w-full rounded" />
        </div>
      ) : (
        <>
          {/* The answer, and the one place this card may use danger: when the rate is too old
            the euro figure is not merely stale, it is wrong to decide on. */}
          <CardAnswer
            // THE FIGURE dims, not the warning. Her line is "answer at 40% opacity PLUS 'rate of
            // 26 jul — may be out of date'": the amount is what you may no longer decide on, and
            // the sentence is what tells you so. Dimming the wrapper put the one danger-coloured
            // sentence in the whole design at 40% as well — the warning apologising for itself.
            valueClassName={cn(isStale && "opacity-40")}
            value={formatWholeCurrency(foreignEur)}
            note={
              /* R18 — anchor: /dashboard/currency-exposure takes no date at all, it sums
                `Account.balance` over active accounts, so this is the balance as it stands now
                and not the period the header shows. And her word is PLUS: a stale rate ADDS the
                warning, it does not replace what the card was saying. */
              <>
                {/* HER ORDER, and it is the other way round from what this said. Her advice for
                  the degraded form is "staat in vreemde valuta · stand van nu": the FACT first,
                  the period second. Ours led with "saldo van vandaag", so the clause that
                  qualifies the figure arrived before the figure had been described. */}
                {[t("currency.answerNote"), t("currency.answerAnchor")].join(" · ")}
                {" · "}
                {/* The provenance, on a word instead of in a box — and before the stale warning
                  below, which is a different thing entirely: that one is about THIS reader's
                  rates being too old to decide on, and it stays in the line where it can be
                  seen without asking. */}
                <SourceNote word={t("currency.ratesWord")}>
                  {hasCrypto ? t("currency.rateSourceMixed") : t("currency.rateSourceEcb")}
                </SourceNote>
                {isStale && (
                  <>
                    {" · "}
                    <span className="text-danger">
                      {hasFallback
                        ? t("currency.fallbackRate")
                        : t("currency.rateStale", {
                            date: oldestRate ? formatDate(oldestRate) : "—",
                          })}
                    </span>
                  </>
                )}
              </>
            }
          />

          {/* V1 — THE WHOLE ROW LIST LEAVES, codes included. Each row's amounts were already
            detail while the CODE was kept, on the defence that it labels the bar below "like an
            axis, not a legend". In rest that left two bare currency codes with nothing behind
            them, which is worse than no row at all: a label without a value says the figure
            belongs there and was not measured.
            R17 settles it — "een vorm die uit rijen bestaat is geen vorm maar een rijlijst, die
            valt onder detail". The card at rest is its answer, its reading line and its baan.
            The axis defence held for the label of the ONE shared bar; it never held for a
            per-row code, because the bar is not per row. */}
          <CardDetail className="flex flex-col gap-[11px]">
            {ordered.map((row) => {
              // Per unit of EUR — the ECB's own quoting direction, and the number a reader
              // recognises. The stored rate is its reciprocal (EUR per unit).
              const perEur = row.rate > 0 ? 1 / row.rate : null;
              return (
                <div key={row.currency} className="flex flex-col gap-[6px]">
                  <div className="flex items-baseline gap-[9px]">
                    {/* STAYS: the code is what the bar below is a bar OF — the label the shape
                      rests on, like an axis, not a legend beside a list. That defence was hollow
                      while the bar itself was removed at rest and the codes were left labelling
                      nothing; it holds again now the share bar survives. */}
                    <span className="text-[13px] font-semibold text-text-primary">
                      {row.currency}
                    </span>
                    {/* R17: DETAIL — the holding in its own currency and the rate it was
                      converted at. The rate is meta (the card's own docstring says so) and the
                      native amount is a second figure for a card that already has its answer.
                      Each marker REPLACES its span and carries that span's classes, so the row
                      stays one baseline-aligned line and nothing re-wraps. */}
                    <CardDetail className="text-[11.5px] tabular-nums text-text-muted">
                      {formatWholeCurrency(row.balance, row.currency)}
                      {/* Four decimals through the shared formatter. This pasted a Dutch comma
                        in by hand — right in one language and wrong in the other twenty-one,
                        including the ones that use a point. */}
                      {perEur != null && ` · ${formatDecimal(perEur, 4)}`}
                    </CardDetail>
                    <span className="flex-1" />
                    {/* R17: DETAIL — the per-currency euro column. The card's answer is the
                      total exposed; how it splits is what the bar shows, and reading the split
                      back out as four amounts is the same measurement twice. */}
                    <CardDetail className="font-serif tabular text-[13px] text-text-primary">
                      {formatWholeCurrency(row.balance_base)}
                    </CardDetail>
                  </div>
                  {/* No bar per currency. Her card draws exactly ONE — the share of your
                    accounts, below — and a second set repeating the same split per row made the
                    card say the same thing twice at two sizes. The comment that used to defend
                    the ladder here rested on a false premise anyway: --c-transfer is warm
                    graphite (#6B6357) in this palette, not blue. */}
                </div>
              );
            })}
          </CardDetail>

          {/* HER SHARE BLOCK. The percentage used to be a third clause in the reading line, with
            no total beside it — "24% of your total" leaves you to guess of what. Here it is a
            figure with its ground stated and a bar under it, and the bar is in --c-transfer:
            currency is MOVEMENT, not profit or loss, which is why this card carries no green or
            red anywhere else either. */}
          {/* THE BAR SURVIVES REST, the figures around it do not. Her zen row for this card is
            "antwoord + twee deelbalken" and her statentabel puts it generally: "detail valt weg,
            de VORM blijft". This whole block sat inside one CardDetail, so the only shape the
            card draws was removed at rest and what stayed was the answer over a column of bare
            currency codes labelling nothing. The rule and the percentage are detail; the bar is
            the shape. */}
          {/* V2 — THE RULE GOES WITH THE ROWS. It separated the currency list from the foot, and
            with the list gone in rest it separates nothing: a full-width hairline twenty pixels
            above a full-width baan, two horizontals with no content between them. That is the
            same fault as the false card edge on Vermogen — two full-width lines close together
            read as a crack rather than as a division. */}
          {totalEur != null && totalEur > 0 && sharePct != null && (
            <div
              className={cn(
                "flex flex-col gap-[6px]",
                !rest && "border-t border-border-soft pt-[11px]",
              )}
            >
              <CardDetail className="flex items-baseline justify-between gap-3 text-[11.5px] leading-[normal] text-text-muted">
                <span>{t("currency.shareLabel")}</span>
                <span>
                  {/* Sans at 700, measured on her own share line — "24%" is Instrument 700 there, not the
                    serif. Her 11.5px is genuinely mixed between the two faces, so this is taken from
                    the element itself rather than from a rule. */}
                  <b className="tabular font-bold text-text-secondary">{sharePct}%</b>{" "}
                  {t("currency.shareOf", { total: formatWholeCurrency(totalEur) })}
                </span>
              </CardDetail>
              {/* R17's shape class "baan" — and since 11 September 2026 it no longer thins at
                rest, so this comment's own history has turned round: it used to record that the
                card carried its FULL bar in both states as a fault, and that is now the rule.
                The owner's ruling, reported on Veilig and applied to all four cards that draw a
                `baan`, because they share this class precisely so they cannot drift apart. */}
              <span
                data-vorm="baan onder"
                className={cn("block overflow-hidden", baan().className)}
                style={baan().style}
              >
                <i
                  className="block h-full"
                  style={{
                    width: `${Math.min(100, sharePct)}%`,
                    background: "rgb(var(--c-transfer))",
                  }}
                />
              </span>
            </div>
          )}
        </>
      )}
    </section>
  );
}
