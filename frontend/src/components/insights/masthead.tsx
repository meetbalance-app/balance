"use client";

import { useFirstWholeMonth } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import { isWholeMonth } from "@/lib/ledger-bounds";
import type { InsightsCompare, InsightsCompareMode, InsightsMonth } from "@/lib/types";
import { cn, formatEur, formatMonthLabel, formatWholeCurrency, monthLabel } from "@/lib/utils";

import { boundDay } from "./same-days";

const MODES: readonly InsightsCompareMode[] = ["prev", "yoy", "norm"];

const MODE_KEY = {
  prev: "insightsPage.compare.prev",
  yoy: "insightsPage.compare.yoy",
  norm: "insightsPage.compare.norm",
} as const;

const TONE_KEY = {
  frugal: "insightsPage.tone.frugal",
  expensive: "insightsPage.tone.expensive",
  ordinary: "insightsPage.tone.ordinary",
  shortfall: "insightsPage.tone.shortfall",
} as const;

/* Her stepper button (brief §4): 36 round, a ring at 22%, at 30% at the end of the range. The
   focus ring is the field's own ink: the page's ring measured 2.02:1 on the light field. */
const STEP =
  "grid h-9 w-9 place-items-center rounded-full border border-masthead-text/[.22] text-[17px] leading-none focus-visible:outline-masthead-text disabled:opacity-30";

/**
 * THE MASTHEAD (brief §4): the month stepper and the comparison, one sentence in the serif, and
 * the three figures under a hairline. The sums, the differences, the tone and "the same" are the
 * server's; this only picks the words.
 */
export function Masthead({
  data,
  compare,
  onCompare,
  month,
  onMonth,
}: {
  data: InsightsMonth;
  compare: InsightsCompareMode;
  onCompare: (mode: InsightsCompareMode) => void;
  month: string;
  onMonth: (month: string) => void;
}) {
  const t = useT();
  // A month is whole only when the ledger reaches back to its 1st (#1538); which month is the first
  // whole one is the server's answer for the cashflow filter this page counts on (#1744).
  const firstWhole = useFirstWholeMonth().data?.cashflow;
  const at = data.months.indexOf(month);
  const first = data.months.indexOf(data.first_steppable);
  // Before the first month with three months before it there is nothing to step back to (§14).
  const floor = first >= 0 ? first : data.months.length - 1;
  const prev = at > floor ? data.months[at - 1] : undefined;
  const next = at >= 0 ? data.months[at + 1] : undefined;

  // A comparison without a base (no last year yet, no normal yet) cannot be chosen; the sentence
  // takes the first one that can.
  const mode = data.compare[compare] ? compare : MODES.find((m) => data.compare[m]);
  const cmp: InsightsCompare | null = mode ? data.compare[mode] : null;
  // Last month by its name alone, as she writes it: "than in August", "than in September 2025".
  const base = cmp?.base_month ?? null;
  const named = !base ? null : mode === "prev" ? monthLabel(base, false) : formatMonthLabel(base);
  const than = named
    ? t("insightsPage.base.thanMonth", { month: named })
    : t("insightsPage.base.thanNormal");
  const same = named
    ? t("insightsPage.base.sameMonth", { month: named })
    : t("insightsPage.base.sameNormal");
  // THE SENTENCE NAMES THE BOUND (#1568, her answer of 26 September 2026). In the running month a
  // base month counts from the 1st to today's day, so the sentence says "than in August up to the
  // 15th"; the normal gets none, and a past month is whole. The figures under the hairline keep
  // the month's name alone.
  const day = base ? boundDay(data.through_day, base) : null;
  const thanUpTo =
    named && day ? t("insightsPage.base.thanMonthUpTo", { month: named, day }) : than;
  const asBase = !named
    ? t("insightsPage.base.asNormal")
    : day
      ? t("insightsPage.base.asMonthUpTo", { month: named, day })
      : t("insightsPage.base.asMonth", { month: named });

  // Null without a ledger (#1538): a dash under each label, and no sentence about nothing.
  const shown = data.figures;
  /* NOR ABOUT A MONTH WHOSE DIFFERENCE A MISSING RATE WITHHELD (#1581). `null < 0` is false, and
     the sentence said "kept" about a month nobody measured. The figures under the hairline still
     print what was measured, and the dash for the rest. */
  const f = shown && shown.over !== null ? { ...shown, over: shown.over } : null;
  // With a comparison the server's tone says kept or short: its tolerance is the one that counts.
  const short = cmp ? cmp.tone === "shortfall" : f !== null && f.over < 0;
  // Without one, the tone word only of a month the ledger saw from its 1st (#1538): three days are
  // no month to judge. The sentence after it still says what came short.
  const whole = isWholeMonth(firstWhole, month);
  const tone = cmp?.tone ?? (short && whole ? "shortfall" : null);
  // The words carry every sign here: "less", "more", "came € 495 short".
  const sentence = !f
    ? null
    : !cmp
      ? t(short ? "insightsPage.head.plainShort" : "insightsPage.head.plainKept", {
          spent: formatWholeCurrency(f.spent),
          over: formatWholeCurrency(short ? -f.over : f.over),
        })
      : // Under € 15 apart the sentence says it too (her answer of 25 September, evening).
        cmp.same_spent
        ? t(short ? "insightsPage.head.sameShort" : "insightsPage.head.sameKept", {
            base: asBase,
            over: formatWholeCurrency(short ? -f.over : f.over),
          })
        : cmp.d_spent < 0
          ? t(short ? "insightsPage.head.lessShort" : "insightsPage.head.lessKept", {
              amount: formatWholeCurrency(Math.abs(cmp.d_spent)),
              base: thanUpTo,
              over: formatWholeCurrency(short ? -f.over : f.over),
            })
          : t(short ? "insightsPage.head.moreShort" : "insightsPage.head.moreKept", {
              amount: formatWholeCurrency(cmp.d_spent),
              base: thanUpTo,
              over: formatWholeCurrency(short ? -f.over : f.over),
            });

  // Under € 15 apart is "the same" (brief §4); the server decides it.
  const delta = (d: number, isSame: boolean) =>
    isSame
      ? same
      : d < 0
        ? t("insightsPage.figures.less", { amount: formatWholeCurrency(Math.abs(d)), base: than })
        : t("insightsPage.figures.more", { amount: formatWholeCurrency(d), base: than });
  // Received before spent (the owner, 25 September 2026): money in, then money out, then what is
  // left of it. Her brief §4 lists Spent first.
  const figures = [
    {
      id: "income",
      label: t("insightsPage.figures.income"),
      value: formatWholeCurrency(shown?.income),
      delta: cmp ? delta(cmp.d_income, cmp.same_income) : null,
    },
    {
      id: "spent",
      label: t("insightsPage.figures.spent"),
      value: formatWholeCurrency(shown?.spent),
      delta: cmp ? delta(cmp.d_spent, cmp.same_spent) : null,
    },
    {
      id: "over",
      label: t(short ? "insightsPage.figures.short" : "insightsPage.figures.over"),
      // Signed, as she draws it: "+€ 909", "−€ 495".
      value: formatEur(shown?.over, "sum", getBaseCurrency(), true),
      delta: cmp ? delta(cmp.d_over, cmp.same_over) : null,
    },
  ];

  return (
    <section
      data-insights="kop"
      className="flex flex-col gap-[40px] rounded-[28px] bg-masthead px-[56px] pb-[48px] pt-[44px] text-masthead-text"
    >
      <div className="flex flex-wrap items-center justify-between gap-[20px]">
        <div className="flex items-center gap-[6px]">
          <button
            type="button"
            className={STEP}
            aria-label={t("insightsPage.prevMonth")}
            disabled={!prev}
            onClick={() => prev && onMonth(prev)}
          >
            ‹
          </button>
          <span
            aria-live="polite"
            className="min-w-[170px] text-center text-[13px] font-semibold uppercase tracking-[.14em]"
          >
            {formatMonthLabel(month)}
          </span>
          <button
            type="button"
            className={STEP}
            aria-label={t("insightsPage.nextMonth")}
            disabled={!next}
            onClick={() => next && onMonth(next)}
          >
            ›
          </button>
        </div>
        {/* 11.5 and 13 where she drew 12 and 12.5: her rounding table. */}
        <div className="flex items-center gap-1 rounded-full bg-masthead-text/[.08] p-1">
          <span className="pl-[10px] pr-2 text-[11.5px] text-masthead-muted">
            {t("insightsPage.compareWith")}
          </span>
          {MODES.map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={m === mode}
              disabled={!data.compare[m]}
              onClick={() => onCompare(m)}
              className={cn(
                "h-8 rounded-full px-[14px] text-[13px] font-semibold focus-visible:outline-masthead-text",
                m === mode ? "bg-masthead-text text-masthead" : "disabled:opacity-30",
              )}
            >
              {t(MODE_KEY[m])}
            </button>
          ))}
        </div>
      </div>

      {sentence ? (
        <h1 className="max-w-[880px] font-serif text-[52px] font-light leading-[1.12] tracking-[-0.015em] [text-wrap:pretty]">
          {tone ? (
            <>
              <em className="italic text-masthead-accent">{t(TONE_KEY[tone])}</em>{" "}
            </>
          ) : null}
          {sentence}
        </h1>
      ) : null}

      <div className="grid grid-cols-3 border-t border-[color:var(--c-masthead-line)] pt-[26px]">
        {figures.map((fig) => (
          <div key={fig.id} className="flex flex-col gap-2 pr-6">
            {/* The one micro-label class (R28), in the masthead's own muted ink. */}
            <span className="label-micro text-masthead-muted">{fig.label}</span>
            <span className="font-serif text-[32px] leading-none tabular-nums">{fig.value}</span>
            {fig.delta ? (
              <span className="text-[13px] leading-[normal] text-masthead-muted">{fig.delta}</span>
            ) : null}
          </div>
        ))}
      </div>
    </section>
  );
}
