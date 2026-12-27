"use client";

import { useId, useState } from "react";

import { useCategoryName, useInsightWhy } from "@/hooks/use-api";
import { useI18n, useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import type { InsightsFinding, InsightsMonth } from "@/lib/types";
import { cn, formatEur, formatPercent, formatWholeCurrency } from "@/lib/utils";

import { tripPlace } from "./trip-place";

type T = ReturnType<typeof useT>;

/** Her sparkline (brief §5): twelve months in a 240 × 48 box, the line in the top 44 so the dot on
 *  the shown month keeps its radius inside. Positions only; the values are the server's. A month a
 *  missing rate withheld is no zero (#1581): the line breaks over it, as the ribbon's does. */
function sparkLine(values: readonly (number | null)[]): { d: string; last: number | null } | null {
  const known = values.filter((v): v is number => v !== null && Number.isFinite(v));
  if (values.length < 2 || known.length === 0) return null;
  const lo = Math.min(...known);
  const span = Math.max(...known) - lo || 1;
  const step = 240 / (values.length - 1);
  const ys = values.map((v) =>
    v === null || !Number.isFinite(v) ? null : 44 - ((v - lo) / span) * 40,
  );
  const d = ys
    .map((y, i) => (y === null ? "" : `${i && ys[i - 1] !== null ? "L" : "M"}${i * step} ${y}`))
    .join(" ")
    .trim();
  return { d, last: ys[ys.length - 1] ?? null };
}

/** The big figure: the difference in the installation's base, as every amount of the month answer
 *  is (#1850), the months of a streak, or the share kept. */
function figure(f: InsightsFinding, t: T): string {
  switch (f.kind) {
    case "category_streak":
      return t("insightsPage.findings.streakFigure", { count: f.months });
    case "savings_rate":
      return formatPercent(f.pct);
    default:
      return formatEur(f.difference, "sum", getBaseCurrency(), true);
  }
}

/** Her sentence and the note under it. An amount in them is a size: "more" and "less" carry its
 *  sign. Since her answer of 25 September (evening) 01 and 02 speak as the masthead does — you,
 *  spent, more or less — and the note says the normal without a percentage, which the big figure
 *  already says; a trip follows it as a second sentence (brief §5). */
function texts(f: InsightsFinding, name: string, t: T): { title: string; sub: string | null } {
  switch (f.kind) {
    case "category_above_normal":
    case "category_below_normal": {
      // "A month": the whole-month normal, not the same-days one the difference is taken from.
      const normal = t("insightsPage.findings.normalSub", {
        amount: formatWholeCurrency(f.normal_month ?? f.normal),
      });
      return {
        title:
          // Under half a cent is nothing spent: a tolerance, never an exact zero (ADR-0003).
          Math.abs(f.value) < 0.005
            ? t("insightsPage.findings.nothingTitle", { name })
            : f.difference < 0
              ? t("insightsPage.findings.belowTitle", {
                  name,
                  amount: formatWholeCurrency(Math.abs(f.difference)),
                })
              : t("insightsPage.findings.aboveTitle", {
                  name,
                  amount: formatWholeCurrency(f.difference),
                }),
        sub: f.trip
          ? `${normal} ${t("insightsPage.findings.tripSub", {
              count: f.trip.days,
              country: tripPlace(f.trip),
              payments: f.trip.payments,
            })}`
          : normal,
      };
    }
    case "category_streak":
      return {
        title: t("insightsPage.findings.streakTitle", { name, count: f.months }),
        sub: t("insightsPage.findings.streakSub", {
          mean: formatWholeCurrency(f.mean),
          normal: formatWholeCurrency(f.normal_before),
        }),
      };
    case "savings_rate":
      return {
        title:
          f.pct < 0
            ? t("insightsPage.findings.savingsShort", { pct: formatPercent(Math.abs(f.pct)) })
            : t("insightsPage.findings.savingsKept", { pct: formatPercent(f.pct) }),
        sub:
          f.normal_pct === null
            ? null
            : t("insightsPage.findings.savingsSub", { pct: formatPercent(f.normal_pct) }),
      };
  }
}

/**
 * WHAT STOOD OUT (brief §5): three columns under a hairline, no card. The three are the server's,
 * numbered 01 to 03 in the order shown; with fewer, they are renumbered and fill the first columns,
 * and the grid of three stays (her answer of 28 September, §12). Clicking one (or "View in the
 * chart") chooses its category for the years.
 * The share of income kept has no category: it leads to In and out instead, with the shown
 * month's tooltip open, and the years keep their row (her answer of 25 September, evening).
 * "Why?" exists only with Insights with AI on (brief §12), and one explanation is open at a time.
 */
export function Findings({
  data,
  selected,
  savingsChosen,
  onSelect,
  onSavings,
  aiEnabled,
}: {
  data: InsightsMonth;
  selected: string | null;
  savingsChosen: boolean;
  onSelect: (categoryId: string) => void;
  onSavings: () => void;
  aiEnabled: boolean;
}) {
  const t = useT();
  const nameOf = useCategoryName();
  // Keyed on the month as well: stepping to another month closes it.
  const [why, setWhy] = useState<{ month: string; number: number } | null>(null);
  const catName = (id: string) => nameOf(id, data.categories.find((c) => c.id === id)?.name ?? id);

  return (
    <section data-insights="opviel" className="flex flex-col gap-[28px]">
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <h2 className="font-serif text-[30px] font-normal leading-[normal] text-text-primary">
          {t("insightsPage.findings.title")}
        </h2>
        {/* 13 where she drew 12.5: her rounding table. */}
        <span className="text-[13px] text-text-muted">
          {t(aiEnabled ? "insightsPage.findings.captionAi" : "insightsPage.findings.caption")}
        </span>
      </div>
      <div className="grid grid-cols-3 border-t border-border-strong">
        {data.findings.map((f, i) => {
          const categoryId = f.kind === "savings_rate" ? null : f.category_id;
          const open = why?.month === data.month && why.number === f.number;
          return (
            <Finding
              key={f.number}
              finding={f}
              position={i + 1}
              name={categoryId ? catName(categoryId) : ""}
              month={data.month}
              divided={i < data.findings.length - 1}
              selected={categoryId === null ? savingsChosen : categoryId === selected}
              aiEnabled={aiEnabled}
              whyOpen={open}
              onSelect={categoryId === null ? onSavings : () => onSelect(categoryId)}
              onWhy={() => setWhy(open ? null : { month: data.month, number: f.number })}
            />
          );
        })}
      </div>
    </section>
  );
}

function Finding({
  finding: f,
  position,
  name,
  month,
  divided,
  selected,
  aiEnabled,
  whyOpen,
  onSelect,
  onWhy,
}: {
  finding: InsightsFinding;
  /** Where it stands among those shown: numbered 01, 02 in order, never with a gap (her answer of
   *  28 September, §12). The server's `number` is the slot it came from. */
  position: number;
  name: string;
  month: string;
  divided: boolean;
  selected: boolean;
  aiEnabled: boolean;
  whyOpen: boolean;
  onSelect: () => void;
  onWhy: () => void;
}) {
  const t = useT();
  const whyId = useId();
  const { title, sub } = texts(f, name, t);
  const spark = sparkLine(f.spark);

  const body = (
    <>
      {/* 11.5 where she drew 11: her rounding table. */}
      <span className="text-[11.5px] font-semibold leading-[normal] tracking-[.14em] text-insight-mark tabular-nums">
        {String(position).padStart(2, "0")}
      </span>
      <span className="font-serif text-[46px] leading-none tracking-[-0.01em] text-text-primary tabular-nums">
        {figure(f, t)}
      </span>
      <span className="min-h-[2.6em] font-serif text-[19px] leading-[1.3] text-text-primary [text-wrap:pretty]">
        {title}
      </span>
      {sub ? (
        <span className="text-[13px] leading-[1.55] text-text-secondary [text-wrap:pretty]">
          {sub}
        </span>
      ) : null}
      {spark ? (
        <svg
          viewBox="0 0 240 48"
          aria-hidden
          className="mt-auto block h-auto w-full overflow-visible pt-[6px] text-text-primary"
        >
          <path
            d={spark.d}
            fill="none"
            stroke="currentColor"
            strokeOpacity={0.5}
            strokeWidth={1.4}
            strokeLinejoin="round"
          />
          {spark.last !== null && (
            <circle cx={240} cy={spark.last} r={3.5} fill="rgb(var(--c-insight-mark))" />
          )}
        </svg>
      ) : null}
    </>
  );

  return (
    <div
      className={cn(
        "flex flex-col gap-[14px] px-[28px] pb-[24px] pt-[26px] transition-colors",
        divided && "border-r border-border",
        // The chosen finding stands on the elevated ground (brief §5).
        selected && "bg-bg-elevated",
      )}
    >
      <button
        type="button"
        onClick={onSelect}
        className="flex flex-1 flex-col gap-[14px] text-left"
      >
        {body}
      </button>
      <div className="flex items-center justify-between gap-[10px] pt-1 text-[13px] leading-[normal]">
        <button
          type="button"
          onClick={onSelect}
          className="border-b border-border-strong text-text-secondary hover:text-text-primary"
        >
          {t("insightsPage.findings.show")}
        </button>
        {aiEnabled ? (
          <button
            type="button"
            aria-expanded={whyOpen}
            aria-controls={whyId}
            onClick={onWhy}
            className="ml-auto flex items-center gap-1.5 text-text-muted hover:text-text-primary"
          >
            {/* The link text's own colour, not the ochre her drawing had: R25 wins (her answer
                  of 25 September, evening). */}
            <svg
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth={1.6}
              aria-hidden
            >
              <path d="M12 3l1.9 5.6L19.5 10.5 13.9 12.4 12 18l-1.9-5.6L4.5 10.5l5.6-1.9z" />
            </svg>
            {t("insightsPage.findings.why")}
          </button>
        ) : null}
      </div>
      {aiEnabled && whyOpen ? <WhyText id={whyId} month={month} number={f.number} /> : null}
    </div>
  );
}

/** The copilot's words for one finding, asked when its panel first opens (brief §12). */
function WhyText({ id, month, number }: { id: string; month: string; number: 1 | 2 | 3 }) {
  const t = useT();
  const { locale } = useI18n();
  const why = useInsightWhy(month, number, locale);
  return (
    <p
      id={id}
      aria-live="polite"
      className={cn(
        "rounded-card bg-bg-elevated px-[14px] py-3 text-[13px] leading-[1.6] [text-wrap:pretty]",
        why.data ? "text-text-primary" : "text-text-muted",
      )}
    >
      {why.data?.text ??
        t(why.isError ? "insightsPage.findings.whyFailed" : "insightsPage.findings.whyLoading")}
    </p>
  );
}
