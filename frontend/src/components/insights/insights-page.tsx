"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ErrorState } from "@/components/dashboard/error-state";
import { HelpLink } from "@/components/help/help-link";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import { useAssistantStatus, useInsightsMonth, useInsightsSlope } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { formatMonthLabel } from "@/lib/utils";
import { onReaderPrefChange, readLocal, writePreference } from "@/lib/reader-prefs";
import type { InsightsCompareMode, InsightsMonth } from "@/lib/types";

import { BuilderFooter } from "./builder-footer";
import { Findings } from "./findings";
import { Masthead } from "./masthead";
import { NetWorth } from "./net-worth";
import { Ribbon } from "./ribbon";
import { Slope } from "./slope";
import { WhereMoneyGoes } from "./where-money-goes";
import { Years } from "./years";

/** Her row of six (brief §6). */
const ROW_SIZE = 6;

const isMode = (value: string | undefined): value is InsightsCompareMode =>
  value === "prev" || value === "yoy" || value === "norm";

/** The reader's stored row, or null when there is none or it is not a list of ids. */
function parseRow(raw: string | null): string[] | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    return Array.isArray(value) && value.every((id) => typeof id === "string")
      ? value.slice(0, ROW_SIZE)
      : null;
  } catch {
    return null;
  }
}

/**
 * THE ROW ON SCREEN: the reader's own, else the six largest of the running month (brief §6). A
 * stored category that no longer exists keeps its PLACE and takes the largest one not yet in the
 * row, so the other five stay where the reader put them.
 */
function rowFor(stored: string[] | null, data: InsightsMonth): string[] {
  const known = new Set(data.categories.map((c) => c.id));
  const size = Math.min(ROW_SIZE, known.size);
  const row: (string | null)[] = [];
  for (const id of (stored ?? data.default_row).slice(0, size)) {
    row.push(known.has(id) && !row.includes(id) ? id : null);
  }
  while (row.length < size) row.push(null);
  const spare = [
    ...data.default_row,
    ...[...data.categories]
      .sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity) || 0)
      .map((c) => c.id),
  ].filter((id) => known.has(id));
  for (let i = 0; i < row.length; i++) {
    if (row[i] === null) row[i] = spare.find((id) => !row.includes(id)) ?? null;
  }
  return row.filter((id): id is string => id !== null);
}

/**
 * INSIGHTS — one page without tabs, in her order (her answer to #1662 v2, §1): the masthead, what
 * stood out, the years, where the money goes across the full width, how it shifts beside in and
 * out, net worth, and the way to the builder.
 *
 * THE MONTH AND THE COMPARISON ARE THE URL'S (`?m=2026-09&cmp=yoy`), silent until the first
 * change as Reports was: a bare /insights stays bare until the reader steps or compares. THE ROW
 * OF SIX IS THE READER'S, a reader preference, so it follows them to another device (brief §6).
 */
export function InsightsPage({
  initialMonth,
  initialCompare,
}: {
  initialMonth?: string;
  initialCompare?: string;
}) {
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const [month, setMonth] = useState(() =>
    initialMonth && /^\d{4}-\d{2}$/.test(initialMonth) ? initialMonth : undefined,
  );
  const [compare, setCompare] = useState<InsightsCompareMode>(
    isMode(initialCompare) ? initialCompare : "prev",
  );
  const [stored, setStored] = useState(() => parseRow(readLocal("insights.row")));
  const [picked, setPicked] = useState<string | null>(null);
  const [view, setView] = useState<"years" | "all">("years");
  const yearsRef = useRef<HTMLDivElement>(null);
  // 03 as the share kept: chosen for one month, and it opens In and out's tooltip each time.
  const [savingsFor, setSavingsFor] = useState<string | null>(null);
  const [ribbonAsked, setRibbonAsked] = useState(0);
  const ribbonRef = useRef<HTMLDivElement>(null);
  const query = useInsightsMonth(month);
  const data = query.data;
  /* HOW IT SHIFTS (#1664): the two years, picked at the table's year heads — null is the server's
     default pair — and the category pointed at in either the table or the slope. */
  const [ends, setEnds] = useState<[number, number] | null>(null);
  const [pointed, setPointed] = useState<string | null>(null);
  const slope = useInsightsSlope(ends?.[0], ends?.[1]).data ?? null;
  const shown: [number, number] | null = slope ? [slope.previous_year, slope.year] : null;
  // Her §5: a click replaces the nearer end; before the left or after the right it moves that side.
  const pickYear = (year: number) => {
    if (!shown) return;
    const [from, to] = shown;
    if (year === from || year === to) return;
    if (year < from) setEnds([year, to]);
    else if (year > to) setEnds([from, year]);
    else setEnds(year - from <= to - year ? [year, to] : [from, year]);
  };
  const aiEnabled = useAssistantStatus().data?.insights_enabled === true;

  // Another device's row can arrive after this has mounted.
  useEffect(
    () =>
      onReaderPrefChange((key, value) => {
        if (key === "insights.row") setStored(parseRow(value));
      }),
    [],
  );

  const wroteOnce = useRef(false);
  useEffect(() => {
    if (!wroteOnce.current) {
      wroteOnce.current = true;
      return;
    }
    const params = new URLSearchParams();
    if (month) params.set("m", month);
    if (compare !== "prev") params.set("cmp", compare);
    const qs = params.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [month, compare, pathname, router]);

  const row = data ? rowFor(stored, data) : [];
  const selected =
    picked && data?.categories.some((c) => c.id === picked) ? picked : (row[0] ?? null);

  /* REPLACED IN PLACE (brief §6): a category outside the row takes the chosen one's slot, or the
     last slot when the chosen one is not in the row — from the picker, a finding, the slope and
     the grid alike — and every replacement is remembered. */
  const choose = (id: string) => {
    if (row.length > 0 && !row.includes(id)) {
      const next = [...row];
      const at = selected ? next.indexOf(selected) : -1;
      next[at >= 0 ? at : next.length - 1] = id;
      setStored(next);
      void writePreference("insights.row", JSON.stringify(next));
    }
    setPicked(id);
    setView("years");
    setSavingsFor(null);
  };

  // A cell in the grid opens that category AND that month, never before the stepper's first.
  // Years chooses the category itself (onSelect) before it hands over the month of a grid cell.
  const pickMonth = (next: string) => {
    if (data) setMonth(next < data.first_steppable ? data.first_steppable : next);
  };

  return (
    <div className="flex flex-col gap-[72px]">
      {/* The head and the masthead are ONE child, so the page's 72 does not come between them:
          AFTER_PAGE_HEAD does, and the first card lands where it does on every page. */}
      <div>
        <PageHead
          /* THE LINE ABOVE THE TITLE, as every page head has one (the owner, 25 September 2026: Help
             says how many pages it holds). Here: how many months the page can show, and since when. */
          eyebrow={
            data && data.months.length > 0
              ? t("insightsPage.eyebrow", {
                  count: data.months.length,
                  since: formatMonthLabel(data.months[0]!),
                })
              : null
          }
          /* Her brief §2: `HelpLink page="insights"`. It rides the title, as on Budgets: the head's
             action slot holds "Zelf een rapport bouwen →". */
          title={
            <span className="flex items-baseline gap-[10px]">
              {t("header.insights")}
              <HelpLink page="insights" />
            </span>
          }
          action={
            <Link
              href="/insights/builder"
              className="flex items-center gap-2 px-1 py-[10px] text-[13px] font-semibold text-text-primary hover:text-text-secondary"
            >
              {t("insightsPage.buildOwn")}
              <span aria-hidden>→</span>
            </Link>
          }
        />
        <div className={AFTER_PAGE_HEAD}>
          {data ? (
            <Masthead
              data={data}
              compare={compare}
              onCompare={setCompare}
              month={data.month}
              onMonth={setMonth}
            />
          ) : query.isError ? (
            <ErrorState onRetry={() => void query.refetch()} />
          ) : (
            <div className="h-[420px] animate-pulse rounded-[28px] bg-bg-elevated" />
          )}
        </div>
      </div>

      {data ? (
        <>
          {data.history === "none" ? (
            /* Under three months there is no normal to compare with (brief §10). */
            <p className="font-serif text-[19px] leading-[1.3] text-text-secondary">
              {t("insightsPage.emptyLine")}
            </p>
          ) : (
            <>
              {data.findings.length > 0 ? (
                <Findings
                  data={data}
                  selected={view === "years" && savingsFor !== data.month ? selected : null}
                  savingsChosen={savingsFor === data.month}
                  onSelect={(id) => {
                    choose(id);
                    yearsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                  onSavings={() => {
                    setSavingsFor(data.month);
                    setRibbonAsked((n) => n + 1);
                    ribbonRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                  aiEnabled={aiEnabled}
                />
              ) : null}
              {/* Her 24 above the section, under the sticky header: Help's headings' margin. */}
              <div ref={yearsRef} className="scroll-mt-24">
                <Years
                  data={data}
                  row={row}
                  selected={selected}
                  view={view}
                  onView={setView}
                  onSelect={choose}
                  onPickMonth={pickMonth}
                  compare={compare}
                />
              </div>
              {/* Her §1: the table across the full width, under the years. It works in years and
                  does not follow the month stepper. */}
              <WhereMoneyGoes
                /* Her answer of 28 September, §7: the whole page shares one category, the one
                   chosen in Over the years, in either of its views. */
                selected={selected}
                onOpen={(id) => {
                  choose(id);
                  yearsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                ends={shown}
                onPickYear={pickYear}
                pointed={pointed}
                onPoint={setPointed}
              />
            </>
          )}
          {/* auto-fill where she wrote auto-fit: without a previous year the slope is not drawn
              (brief §10), and the ribbon keeps its half instead of stretching across the page. */}
          <div className="grid grid-cols-[repeat(auto-fill,minmax(420px,1fr))] gap-[56px]">
            {/* Under three months the table whose year heads choose its years is not drawn (brief
                §10), so neither is the chart that points to them. */}
            {slope && data.history !== "none" ? (
              <Slope
                data={data}
                slope={slope}
                selected={selected}
                onSelect={choose}
                pointed={pointed}
                onPoint={setPointed}
              />
            ) : null}
            <div ref={ribbonRef} className="scroll-mt-24">
              <Ribbon data={data} opened={ribbonAsked} />
            </div>
          </div>
          <NetWorth data={data} />
        </>
      ) : null}

      <BuilderFooter />
    </div>
  );
}
