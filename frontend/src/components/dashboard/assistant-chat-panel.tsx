"use client";

import {
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { CATEGORY_MUTED_PALETTE } from "@/lib/colors";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  X,
  Check,
  Sparkles,
  PenSquare,
  History,
  Trash2,
  Info,
  Square,
  AreaChart as AreaChartIcon,
  LineChart as LineChartIcon,
  BarChart3,
} from "lucide-react";

import {
  useAssistantAct,
  useAssistantChat,
  useAssistantChatStream,
  useAssistantConversations,
  useAssistantDigest,
  useDeleteConversation,
  useAssistantStatus,
  useAssistantSuggestions,
  useCategories,
} from "@/hooks/use-api";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { api } from "@/lib/api";
import { useChartColors } from "@/hooks/use-chart-colors";
import { useI18n, type useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { cn, formatDate, formatEur, NOT_MEASURED } from "@/lib/utils";
import type {
  AssistantAnswer,
  AssistantSuggestion,
  AssistantMessageRead,
  ChatMessage,
  ProposedAction,
} from "@/lib/types";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { BalanceOrb, type OrbState } from "./orb/balance-orb";
import { panelIn, panelUit } from "@/lib/motion";

type Turn =
  | { role: "user"; text: string }
  | {
      role: "assistant";
      source: string;
      reply: string | null;
      answer: AssistantAnswer | null;
      actions: ProposedAction[];
      followups?: string[];
      pending?: boolean;
      /**
       * What went wrong, in the backend's own words (#442, #475).
       *
       * Every failure used to land on `assistant.notUnderstood` — "I couldn't answer that" — which
       * is a statement about comprehension, not about a 429. A reader who had just been rate
       * limited was told the copilot did not understand them, and the sentence explaining the
       * limit was read off the wire and dropped one layer above the screen.
       */
      error?: string;
    };

type AssistantTurn = Extract<Turn, { role: "assistant" }>;

/** Apply a patch to the most recent assistant turn (the streaming placeholder). */
function patchLastAssistant(turns: Turn[], patch: (t: AssistantTurn) => AssistantTurn): Turn[] {
  const next = [...turns];
  for (let i = next.length - 1; i >= 0; i--) {
    const turn = next[i];
    if (turn?.role === "assistant") {
      next[i] = patch(turn);
      break;
    }
  }
  return next;
}

/** Turn persisted messages back into renderable turns. */
function hydrate(messages: AssistantMessageRead[]): Turn[] {
  return messages.map((m): Turn =>
    m.role === "user"
      ? { role: "user", text: m.content }
      : {
          role: "assistant",
          source: m.source ?? "llm",
          reply: m.content || null,
          answer: m.answer,
          actions: m.actions ?? [],
        },
  );
}

const PERIOD_KEYS = new Set([
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "this_month",
  "last_month",
  "this_year",
  "last_year",
  "last_3_months",
]);

type Tfn = ReturnType<typeof useI18n>["t"];

function periodPhrase(answer: AssistantAnswer, t: Tfn): string {
  const label = answer.period_label;
  if (label && PERIOD_KEYS.has(label)) return t(`assistant.period.${label}`);
  if (answer.date_from && answer.date_to) {
    return t("assistant.period.between", {
      from: formatDate(answer.date_from),
      to: formatDate(answer.date_to),
    });
  }
  return "";
}

const COMPOSITE = new Set([
  "top_categories",
  "top_merchants",
  "subscriptions_total",
  "recurring_cost",
  "financial_health",
  "forecast_month",
  "budget_status",
  "compare_spending",
  "safe_to_spend",
  "save_tips",
  "month_summary",
  "biggest_change",
  "upcoming_bills",
  "goal_progress",
  "net_worth_trend",
  "income_sources",
  "account_list",
  "largest_merchant_in_category",
  "time_to_goal",
  "explain_period",
]);

// Which intents have entity-named rows/headline we can deep-link to filtered transactions.
const MERCHANT_INTENTS = new Set([
  "top_merchants",
  "largest_merchant_in_category",
  "income_sources",
  "spend_at_merchant",
  "last_payment",
  "first_payment",
]);
const CATEGORY_INTENTS = new Set([
  "top_categories",
  "spend_by_category",
  "biggest_change",
  "category_share",
  "remaining_budget",
  "explain_period",
]);
function entityKind(intent: string | null | undefined): "category" | "merchant" | null {
  if (!intent) return null;
  if (MERCHANT_INTENTS.has(intent)) return "merchant";
  if (CATEGORY_INTENTS.has(intent)) return "category";
  return null;
}

type OpenTxns = (opts: { category?: string; merchant?: string }) => void;

const PERCENT_INTENTS = new Set([
  "savings_rate",
  "budget_status",
  "goal_progress",
  "category_share",
]);
const COUNT_INTENTS = new Set([
  "transaction_count",
  "payment_frequency",
  "merchant_count",
  "recurring_count",
  "recurring_expense_count",
]);
// Money answers that measure ONE thing keep their cents. Every other money answer is a
// rollup, an average or a forecast and reads in whole units — net worth and the "per month"
// subscription figures included, which are derived monthly equivalents, not booked amounts.
const EXACT_INTENTS = new Set([
  "account_balance",
  "safe_to_spend",
  "biggest_expense",
  "biggest_income",
  "last_payment",
  "first_payment",
]);

function headlineValue(intent: string, value: number | null): string {
  // `?? 0` AT THE CALL SITE turned every withheld figure into a confident zero before this
  // function ever saw it — `Math.round(null)` is 0 too, so the count and percent branches lied
  // just as fluently as the money one. The absence arrives here now and each branch says so.
  if (value === null) return NOT_MEASURED;
  if (COUNT_INTENTS.has(intent)) return String(Math.round(value));
  if (PERCENT_INTENTS.has(intent)) return `${Math.round(value)}%`;
  if (intent === "time_to_goal") return String(Math.max(0, Math.round(value)));
  return formatEur(value, EXACT_INTENTS.has(intent) ? "exact" : "sum");
}

function rowLabel(row: AssistantAnswer["rows"][number], t: Tfn): string {
  return row.key ? t(`assistant.metric.${row.key}`) : row.label;
}

function rowValue(row: AssistantAnswer["rows"][number], t: Tfn): string {
  // A row with no amount keeps its label and shows the dash — never a rounded null, which
  // Math.round would have made into a confident 0.
  if (row.amount === null) return NOT_MEASURED;
  if (row.unit === "percent") return `${Math.round(row.amount)}%`;
  if (row.unit === "months") return `${row.amount} ${t("common.monthsShort")}`;
  if (row.unit === "count") return String(Math.round(row.amount));
  return formatEur(row.amount, "row");
}

function answerText(answer: AssistantAnswer, t: Tfn): string {
  if (!answer.understood) return t("assistant.notUnderstood");
  // The figure could not be converted. Filling the sentence template with 0 produced a complete,
  // fluent, confident lie — "Your balance is EUR 0.00" — so the answer says why instead.
  /* THE TEST IS THE VALUE, not the reason. It used to be `value === null && codes.length > 0`,
     so a withheld figure with an EMPTY code list fell straight through to the template below and
     produced the exact sentence the comment above says this exists to prevent. The reason only
     decides WHICH message: with codes we can name them, without them the answer still may not be
     a number. */
  /* THE TEST IS THE VALUE, not the reason. It used to be `value === null && codes.length > 0`, so
     a withheld figure with an EMPTY code list fell through to the template below and produced the
     exact sentence the comment above says this exists to prevent. The codes only decide WHICH
     answer: when we can name them we do, and when we cannot the sentence still may not carry a
     number — it carries the em-dash. It does NOT carry an invented reason, because an empty state
     that names the wrong cause is worse than one that explains nothing. */
  const codes = answer.unconvertible_currencies ?? [];
  if (answer.value === null && codes.length > 0) {
    return t("common.rateUnknown", { codes: codes.join(", ") });
  }
  /* NO PACE, NO DATE (#1453). The goal card measures a pace from what reached the goal's account
     in the last six months; with nothing there the copilot answers null, because the card cannot
     tell either, and the sentence says so instead of "in about — months". A balance that could
     not be converted was answered above, with the currency that stopped it. */
  if (answer.intent === "time_to_goal" && answer.value === null) {
    return t("assistant.answer.time_to_goal_off");
  }
  // No whole month before this one, no changes (#2147): its heading alone stood over nothing (#2168).
  if (answer.intent === "biggest_change" && answer.value === null && answer.rows.length === 0) {
    return t("assistant.answer.biggest_change_off");
  }
  const key =
    answer.intent === "recurring_cost" && !answer.entity ? "recurring_cost_total" : answer.intent;
  const sentence = t(`assistant.answer.${key}`, {
    value: headlineValue(answer.intent ?? "", answer.value),
    period: periodPhrase(answer, t),
    entity: answer.entity ?? "",
    date: answer.date_from ? formatDate(answer.date_from) : "",
    // A count picks the sentence's singular or its `_plural` (#2147).
    ...(COUNT_INTENTS.has(answer.intent ?? "") && answer.value !== null
      ? { count: Math.round(answer.value) }
      : {}),
  });
  /* A FIGURE IN A SENTENCE CARRIES ITS DATE IN THAT SENTENCE — not beside it, not in a footnote.
     Prose is the one surface where a number gets quoted, copied and repeated, so it is the one
     surface where it loses its context the moment it travels a single step. The server sends
     `as_of` only when the period does not already imply it and only when it is not today, so a
     present-tense answer stays clean and a stand-in never passes for current. */
  return answer.as_of
    ? `${sentence} ${t("kpi.deltaSince", { date: formatDate(answer.as_of) })}`
    : sentence;
}

function answerPlain(answer: AssistantAnswer): string {
  if (!answer.understood) return "(not understood)";
  return `${answer.intent}: ${answer.value ?? ""} ${answer.entity ?? ""}`.trim();
}

/** A mini bar-chart is shown when every row shares one comparable scale (all EUR
 *  amounts, or all percentages). Mixed-unit composites (e.g. financial health) stay
 *  as plain rows. Returns the fractional width [0..1] per row, or null for no bars. */
function barWidths(rows: AssistantAnswer["rows"]): (number | null)[] | null {
  if (rows.length < 2) return null;
  const units = new Set(rows.map((r) => r.unit ?? "eur"));
  if (units.size !== 1) return null;
  const unit = [...units][0];
  // A row with no amount gets no bar at all. A zero-width bar is a drawn claim that the row is
  // the smallest of the set, and the scale is set by the rows that could be measured.
  if (unit === "percent")
    return rows.map((r) => (r.amount === null ? null : Math.max(0, Math.min(100, r.amount)) / 100));
  if (unit === "eur") {
    const known = rows.map((r) => r.amount).filter((a): a is number => a !== null);
    const max = Math.max(...known.map(Math.abs), 0);
    if (max <= 0) return null;
    return rows.map((r) => (r.amount === null ? null : Math.abs(r.amount) / max));
  }
  return null;
}

function StructuredAnswer({ answer, onOpen }: { answer: AssistantAnswer; onOpen?: OpenTxns }) {
  const { t } = useI18n();
  const showRows = COMPOSITE.has(answer.intent ?? "") && answer.rows.length > 0;
  const widths = showRows ? barWidths(answer.rows) : null;
  const kind = entityKind(answer.intent);
  const open = (name: string) =>
    onOpen?.(kind === "merchant" ? { merchant: name } : { category: name });
  // Single-entity answers (no rows): the headline itself drills into the data.
  const headlineClickable = !!onOpen && !!kind && !showRows && !!answer.entity;
  const provenance =
    answer.understood && typeof answer.txn_count === "number" && answer.txn_count > 0
      ? t("assistant.computedFrom", {
          count: answer.txn_count,
          period: periodPhrase(answer, t),
        }).trim()
      : null;
  return (
    <div className="flex flex-col gap-1.5">
      {headlineClickable ? (
        <button
          type="button"
          onClick={() => open(answer.entity as string)}
          className="text-left text-body text-text-primary underline-offset-2 hover:underline"
          title={t("assistant.viewInBalance")}
        >
          {answerText(answer, t)}
        </button>
      ) : (
        <p className="text-body text-text-primary">{answerText(answer, t)}</p>
      )}
      {showRows && (
        <ul className="flex flex-col gap-1.5 pt-0.5">
          {answer.rows.map((r, i) => {
            const clickable = !!onOpen && !!kind && !r.key;
            return (
              <li key={r.key ?? r.label} className="flex flex-col gap-0.5">
                <div className="flex items-center justify-between gap-3 text-caption">
                  {clickable ? (
                    <button
                      type="button"
                      onClick={() => open(r.label)}
                      title={t("assistant.viewInBalance")}
                      className="truncate text-left text-text-secondary underline-offset-2 hover:text-text-primary hover:underline"
                    >
                      {rowLabel(r, t)}
                    </button>
                  ) : (
                    <span className="truncate text-text-secondary">{rowLabel(r, t)}</span>
                  )}
                  <span className="tabular text-text-primary">{rowValue(r, t)}</span>
                </div>
                {widths && widths[i] !== null && (
                  // widths comes from barWidths(answer.rows) and mirrors rows length, so widths[i] is defined for this row index
                  <div
                    className="h-1 w-full overflow-hidden rounded-full bg-bg-elevated"
                    aria-hidden="true"
                  >
                    <div
                      className="h-full rounded-full bg-accent/70"
                      style={{ width: `${Math.max(2, Math.round(widths[i]! * 100))}%` }}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {provenance && <p className="text-[10.5px] text-text-muted">{provenance}</p>}
    </div>
  );
}

function ActionCard({ action }: { action: ProposedAction }) {
  const { t } = useI18n();
  const act = useAssistantAct();
  const [state, setState] = useState<"idle" | "done" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  async function confirm() {
    try {
      const res = await act.mutateAsync({ kind: action.kind, params: action.params });
      setState(res.ok ? "done" : "error");
      setMessage(res.message);
    } catch {
      setState("error");
    }
  }

  return (
    <div className="rounded-input border border-accent/30 bg-accent-soft/30 p-2.5 text-caption">
      <p className="text-text-primary">{action.summary}</p>
      {state === "idle" ? (
        <div className="mt-2 flex gap-2">
          <button
            onClick={confirm}
            disabled={act.isPending}
            className={cn(
              "btn-primary h-7 px-3 text-xs disabled:opacity-[var(--disabled-opacity)]",
              act.isPending && "is-waiting",
            )}
          >
            {<Check size={13} />}
            {t("assistant.action.confirm")}
          </button>
        </div>
      ) : (
        <p className={cn("mt-1.5", state === "done" ? "text-income" : "text-expense")}>
          {message ??
            (state === "done" ? t("assistant.action.applied") : t("assistant.action.failed"))}
        </p>
      )}
    </div>
  );
}

function WhatsSent({
  provider,
  shareTransactions,
}: {
  provider: string;
  shareTransactions: boolean;
}) {
  const { t } = useI18n();
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex shrink-0 items-center text-text-muted hover:text-text-secondary"
          aria-label={t("assistant.whatsSent")}
          title={t("assistant.whatsSent")}
        >
          <Info size={13} />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className="w-[min(92vw,320px)] p-3">
        <p className="text-xs font-semibold text-text-primary">
          {t("assistant.whatsSentTitle", { provider })}
        </p>
        <p className="mt-1 text-[11.5px] text-text-muted">{t("assistant.whatsSentIntro")}</p>
        <ul className="mt-1.5 space-y-1 text-[11.5px] text-text-secondary">
          <li>• {t("assistant.whatsSentQuestion")}</li>
          <li>• {t("assistant.whatsSentNamesAsked")}</li>
          <li>• {t("assistant.whatsSentAggregates")}</li>
          <li className={shareTransactions ? "" : "text-text-muted"}>
            •{" "}
            {shareTransactions
              ? t("assistant.whatsSentTxnsOn")
              : t("assistant.whatsSentNothingUnasked")}
          </li>
        </ul>
        <Link
          href="/settings/assistant"
          className="mt-2 inline-block text-[11.5px] font-medium text-accent hover:underline"
        >
          {t("assistant.whatsSentManage")} →
        </Link>
      </PopoverContent>
    </Popover>
  );
}

function ConnectAICTA({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  return (
    <Link
      href="/settings/assistant"
      onClick={onClose}
      className="flex items-center gap-2.5 rounded-input border border-accent/30 bg-accent-soft/40 p-2.5 text-caption transition-colors hover:border-accent/50"
    >
      <Sparkles size={15} className="shrink-0 text-accent" />
      <span className="flex-1 text-text-secondary">{t("assistant.connectBody")}</span>
      <span className="whitespace-nowrap font-medium text-accent">
        {t("assistant.connectCta")} →
      </span>
    </Link>
  );
}

// Monetary amounts (€1.234,56 / 1.234,56 € / 12,5%) and **bold** spans in the LLM's
// prose get a refined inline treatment so replies read premium instead of raw markdown.
const AMOUNT_RE = /(€\s?-?\d[\d.,]*|-?\d[\d.,]*\s?€|-?\d+(?:[.,]\d+)?\s?%)/g;

type RichTok = { bold: boolean; amount: boolean; value: string };

function tokenizeRich(text: string): RichTok[] {
  const toks: RichTok[] = [];
  const pushText = (s: string, bold: boolean) => {
    const re = new RegExp(AMOUNT_RE.source, "g");
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(s)) !== null) {
      if (m.index > last) toks.push({ bold, amount: false, value: s.slice(last, m.index) });
      toks.push({ bold, amount: true, value: m[0] });
      last = m.index + m[0].length;
    }
    if (last < s.length) toks.push({ bold, amount: false, value: s.slice(last) });
  };
  const boldRe = /\*\*([^*]+)\*\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = boldRe.exec(text)) !== null) {
    if (m.index > last) pushText(text.slice(last, m.index), false);
    // boldRe's sole capture group ([^*]+) matches one-or-more chars, so m[1] is defined on a match
    pushText(m[1]!, true);
    last = m.index + m[0].length;
  }
  if (last < text.length) pushText(text.slice(last), false);
  return toks;
}

/** Render assistant prose with **bold** and highlighted monetary amounts.
 *  The container keeps `whitespace-pre-wrap`, so newlines render naturally. */
function RichText({ text }: { text: string }) {
  return (
    <>
      {tokenizeRich(text).map((tk, i) => {
        const cls = cn(
          tk.amount && "font-semibold tabular-nums text-accent",
          tk.bold && !tk.amount && "font-semibold text-text-primary",
        );
        return cls ? (
          <span key={i} className={cls}>
            {tk.value}
          </span>
        ) : (
          <span key={i}>{tk.value}</span>
        );
      })}
    </>
  );
}

/** A lively, colourful "thinking" indicator — three rising dots + a shimmering
 *  gradient label. A deliberate special-state flourish (high "Claude" feel). */
// Warm Mistral-like oranges for the animated dots; the label stays plain/themed.
// A pulse, not a signal: three steps of the Papier ladder rather than the orange
// gradient that used to sit here, which matched nothing else in the product.
const THINKING_DOTS = CATEGORY_MUTED_PALETTE.slice(1);

function ThinkingIndicator() {
  const { t } = useI18n();
  return (
    <span className="inline-flex items-center gap-2 text-caption text-text-muted">
      <span className="flex items-end gap-1">
        {THINKING_DOTS.map((color, i) => (
          <motion.span
            key={i}
            className="h-1.5 w-1.5 rounded-full"
            style={{ background: color }}
            animate={{ y: [0, -5, 0], opacity: [0.5, 1, 0.5], scale: [0.85, 1.1, 0.85] }}
            transition={{ duration: 0.95, repeat: Infinity, delay: i * 0.15, ease: "easeInOut" }}
          />
        ))}
      </span>
      {t("assistant.thinking")}
    </span>
  );
}

/** Render a "YYYY-MM" key as a localized short month, adding the year for multi-year series
 *  (so yearly ticks don't all read the same month, e.g. "jul jul jul"). */
function shortMonthLabel(ym: string, withYear: boolean): string {
  const [y, m] = ym.split("-").map(Number);
  if (!y || !m) return ym;
  return new Intl.DateTimeFormat(
    getActiveBcp47(),
    withYear ? { month: "short", year: "2-digit" } : { month: "short" },
  ).format(new Date(y, m - 1, 1));
}

type ChatChartType = "area" | "line" | "bar";
const CHAT_CHART_TYPES = [
  { key: "area" as const, Icon: AreaChartIcon, label: "Area chart" },
  { key: "line" as const, Icon: LineChartIcon, label: "Line chart" },
  { key: "bar" as const, Icon: BarChart3, label: "Bar chart" },
];

/** An inline chart for a monthly series the copilot produced (chart answers). The reader can
 *  switch between area / line / bar — different shapes suit different data. currentColor
 *  (accent) so it follows the theme. */
function ChatChart({ series }: { series: { label: string; value: number | null }[] }) {
  // Keep the raw "YYYY-MM" as the data key (unique — formatting it would collapse every July
  // into one "jul" tick); format only for display so the axis shows the year across years.
  const multiYear = new Set(series.map((p) => p.label.slice(0, 4))).size > 1;
  const fmt = (ym: string) => shortMonthLabel(ym, multiYear);
  const data = series.map((p) => ({ ym: p.label, value: p.value }));
  const [type, setType] = useState<ChatChartType>("area");

  const axes = (
    <>
      <XAxis
        dataKey="ym"
        tickFormatter={fmt}
        tickLine={false}
        axisLine={false}
        interval="preserveStartEnd"
        minTickGap={24}
        tick={{ fontSize: 10, fill: "rgb(var(--c-text-muted))" }}
      />
      <YAxis hide domain={["auto", "auto"]} />
      <Tooltip
        cursor={{ stroke: "rgb(var(--c-border))" }}
        /* RECHARTS 3 WIDENED BOTH CALLBACKS. `labelFormatter` now receives the label as a
           `ReactNode` and `formatter` a `ValueType` with four more arguments — both were
           `string | number` in 2.x. The bodies are unchanged; only the boundary narrows, and it
           narrows the way the values actually arrive here: this chart's x is a `YYYY-MM` string
           and its y a number. */
        labelFormatter={(ym) => shortMonthLabel(String(ym), true)}
        formatter={(v) => [formatEur(Number(v), "sum"), ""]}
        contentStyle={{
          fontSize: 11,
          borderRadius: 8,
          border: "1px solid rgb(var(--c-border))",
          background: "rgb(var(--c-bg-surface))",
          color: "rgb(var(--c-text-primary))",
        }}
        labelStyle={{ color: "rgb(var(--c-text-muted))" }}
      />
    </>
  );
  const margin = { top: 6, right: 8, bottom: 0, left: 0 };

  return (
    <div className="mt-1.5 w-full text-accent">
      <div className="mb-0.5 flex justify-end gap-0.5">
        {CHAT_CHART_TYPES.map(({ key, Icon, label }) => (
          <button
            key={key}
            type="button"
            onClick={() => setType(key)}
            aria-label={label}
            aria-pressed={type === key}
            className={cn(
              "rounded p-1 transition-colors",
              type === key ? "text-accent" : "text-text-muted hover:text-text-primary",
            )}
          >
            <Icon size={13} />
          </button>
        ))}
      </div>
      <div className="h-36 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {type === "bar" ? (
            <BarChart data={data} margin={margin}>
              {axes}
              <Bar dataKey="value" fill="currentColor" radius={[3, 3, 0, 0]} />
            </BarChart>
          ) : type === "line" ? (
            <LineChart data={data} margin={margin}>
              {axes}
              <Line
                type="monotone"
                dataKey="value"
                stroke="currentColor"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          ) : (
            <AreaChart data={data} margin={margin}>
              <defs>
                <linearGradient id="chatChartGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="currentColor" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="currentColor" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              {axes}
              <Area
                type="monotone"
                dataKey="value"
                stroke="currentColor"
                strokeWidth={2}
                fill="url(#chatChartGrad)"
              />
            </AreaChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// A proportion chart for a breakdown answer (e.g. spend split per supermarket), drawn in the
// active theme's muted category palette so slices stay distinguishable in both themes.
//
// It used to lead with the theme accent as a quasi-fifth categorical hue. v4.0 makes the accent
// ink, which would have put slice 1 at dE 9.7 from slice 2 in light (from 17.3) and wrapped the
// tail round onto it in dark — but the accent never belonged here in the first place: it is the
// interaction colour, and a slice is not interactive.
function BreakdownChart({ series }: { series: { label: string; value: number | null }[] }) {
  const { CATEGORY_MUTED_PALETTE } = useChartColors();
  const BREAKDOWN_COLORS = CATEGORY_MUTED_PALETTE;
  // One unconvertible slice makes the WHOLE unknown, and every share is measured against it. So
  // the shares are withheld together — a percentage of a total nobody knows is not a percentage —
  // while the labels and the amounts that do exist stay. They come back the moment a rate does.
  const complete = series.every((s) => s.value !== null);
  const total = series.reduce((sum, s) => sum + (s.value ?? 0), 0) || 1;
  return (
    <div className="mt-1.5 w-full">
      {/* THE RING GOES WHEN THE WHOLE DOES. The shares were already withheld — a percentage of a
        total nobody knows is not a percentage — but the ring was still drawn, and Recharts simply
        omits a null slice: the remaining slices then close the gap and fill the circle. That is a
        ring whose segments visibly add up to everything, over a set that does not. It is the same
        error as the growth identity reconciling by construction, in a shape rather than in three
        numbers, and it is worse here because a reader checks a total by looking at a ring.
        The rows below keep their labels and every amount that exists — only the claim that they
        make up a whole is withdrawn. */}
      {complete && (
        <div className="h-40 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={series}
                dataKey="value"
                nameKey="label"
                cx="50%"
                cy="50%"
                innerRadius="56%"
                outerRadius="86%"
                paddingAngle={1}
                stroke="none"
              >
                {series.map((_, i) => (
                  <Cell key={i} fill={BREAKDOWN_COLORS[i % BREAKDOWN_COLORS.length]} />
                ))}
              </Pie>
              <Tooltip
                // The tooltip repeats its legend row verbatim, so it keeps the row notation. It is
                // only reachable when the set is complete, so the share below is a real share —
                // unguarded it printed `NaN%` on the very slice that had no value.
                formatter={(v, label) => [
                  `${formatEur(Number(v), "row")} · ${Math.round((Number(v) / total) * 100)}%`,
                  String(label),
                ]}
                contentStyle={{
                  fontSize: 11,
                  borderRadius: 8,
                  border: "1px solid rgb(var(--c-border))",
                  background: "rgb(var(--c-bg-surface))",
                  color: "rgb(var(--c-text-primary))",
                }}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>
      )}
      <div className="mt-1 flex flex-col gap-0.5">
        {series.map((s, i) => (
          <div key={s.label} className="flex items-center gap-1.5 text-[11.5px]">
            <span
              className="h-2 w-2 flex-shrink-0 rounded-full"
              style={{ background: BREAKDOWN_COLORS[i % BREAKDOWN_COLORS.length] }}
            />
            <span className="min-w-0 flex-1 truncate text-text-primary">{s.label}</span>
            <span className="flex-shrink-0 tabular-nums text-text-muted">
              {formatEur(s.value, "row")}
              {complete && s.value !== null ? ` · ${Math.round((s.value / total) * 100)}%` : ""}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * NO `level` here any more — her R25, and it closes this question rather than answering it.
 *
 * The prop existed to stop the panel computing the level a second time, because the two had
 * drifted onto different denominators and the same reader saw one figure on the page and another
 * in the panel. That was the right fix for "two meters must agree". Her ruling goes further:
 * there is no second meter at all. The orb in this head is the BRAND mark at a fixed stand, so
 * there is no level to keep in step, and the prop that carried it is gone with the problem.
 */
/**
 * A chip's label — hers names a figure, ours named an intent.
 *
 * "How am I doing financially?" fits every install of this app, which is exactly why it teaches
 * the reader nothing and gives them no reason to press it. The backend now sends the figures that
 * only this database has; the `_named` key is the sentence that has somewhere to put them, and
 * the plain key stays for a fresh install with nothing to name yet.
 *
 * An amount is FORMATTED here rather than on the wire: the chip is the only place it is read, and
 * the reader's own locale decides what a thousands separator looks like.
 */
function suggestionLabel(s: AssistantSuggestion, t: ReturnType<typeof useT>): string {
  const p = s.params;
  if (!p) return t(`assistant.suggest.${s.intent}`);
  const vars: Record<string, string> = {};
  for (const [k, v] of Object.entries(p)) {
    if (k !== "amount") vars[k] = String(v);
  }
  const named = t(`assistant.suggestNamed.${s.intent}`, {
    ...vars,
    ...(typeof p.amount === "number" ? { amount: formatEur(p.amount, "row") } : {}),
  });
  return named.startsWith("assistant.") ? t(`assistant.suggest.${s.intent}`) : named;
}

export function AssistantChatPanel({ onClose }: { onClose: () => void }) {
  const { t, locale } = useI18n();
  const { data: status } = useAssistantStatus();
  const { data: suggestions } = useAssistantSuggestions();
  const chat = useAssistantChat();
  const streamChat = useAssistantChatStream();
  const qc = useQueryClient();
  const { data: conversations } = useAssistantConversations();
  const { data: digest } = useAssistantDigest("week");
  const deleteConversation = useDeleteConversation();
  const confirm = useConfirm();
  const router = useRouter();
  const { data: allCategories } = useCategories();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  // Panel size is panel-local state → it resets to the default on every close/reopen.
  const [size, setSize] = useState({ w: 440, h: 560 });
  // On mobile the panel is a full-width sheet above the bottom nav (the desktop fixed
  // bottom-right corner with a pixel size would sit behind the nav + safe-area and clamp
  // off-centre). `md` matches the bottom nav's `md:hidden` breakpoint.
  const [isDesktop, setIsDesktop] = useState(true);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 768px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);
  const scrollRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  // Holds the in-flight stream so the user can stop a "thinking…" generation.
  const abortRef = useRef<AbortController | null>(null);

  // Drag the top-left corner to resize (the panel is anchored bottom-right, so it
  // grows up and to the left). Pointer capture keeps the drag smooth past the edges.
  function startResize(e: ReactPointerEvent) {
    e.preventDefault();
    const rightEdge = window.innerWidth - 20;
    const bottomEdge = window.innerHeight - 20;
    const onMove = (ev: PointerEvent) => {
      const w = Math.max(320, Math.min(rightEdge - ev.clientX, window.innerWidth - 32));
      const h = Math.max(320, Math.min(bottomEdge - ev.clientY, window.innerHeight - 32));
      setSize({ w, h });
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  // The panel opens FRESH every time (it unmounts on close, so this state resets).
  // Past chats stay one tap away in the history popover, but you always start clean.

  // Click a category/merchant in an answer → open the transactions list filtered to it.
  const openTransactions = useCallback<OpenTxns>(
    (opts) => {
      const params = new URLSearchParams();
      if (opts.category) {
        const cat = allCategories?.find(
          (c) => c.name.toLowerCase() === opts.category!.toLowerCase(),
        );
        if (cat) params.set("txn_cats", cat.id);
        else params.set("txn_q", opts.category);
      } else if (opts.merchant) {
        params.set("txn_q", opts.merchant);
      } else {
        return;
      }
      params.set("txn_all", "1");
      onClose();
      router.push(`/transactions?${params.toString()}`);
    },
    [router, allCategories, onClose],
  );

  function newChat() {
    setTurns([]);
    setConversationId(null);
    setHistoryOpen(false);
  }

  async function loadConversation(id: string) {
    setHistoryOpen(false);
    try {
      const detail = await api.assistant.conversation(id);
      setTurns(hydrate(detail.messages));
      setConversationId(id);
    } catch {
      /* ignore */
    }
  }

  const lastTurn = turns[turns.length - 1];
  const awaitingFirstToken =
    streaming &&
    lastTurn?.role === "assistant" &&
    lastTurn.pending &&
    !lastTurn.reply &&
    !lastTurn.answer;
  /* HER FOUR STATES, and the panel is the one surface that can genuinely be in `denkt`: it owns
     the request. Speaking and focused have no counterpart in her set and are not invented one —
     they fall to `rust`, because her rule is that the LEVEL is data and everything that reports
     a state happens on the surface, and there are only the four surfaces she drew. */
  const orbState: OrbState = awaitingFirstToken ? "denkt" : "rust";
  /* The SAME level the page orb carries — safe-to-spend over the buffer. Her line: "nooit twee
     meters tegelijk in beeld", so the one in this head is the one on the page, shrunk, and it
     has to read the same or it is a second meter wearing the first one's shape. */

  // Close on Escape only — never on an outside click, so a stray click can't make you
  // lose an in-progress chat. The ✕ button and Escape are the only ways to close.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    scrollRef.current?.scrollTo?.({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [turns, streaming]);

  const apiMessages = useMemo<ChatMessage[]>(
    () =>
      turns.flatMap((turn): ChatMessage[] => {
        if (turn.role === "user") return [{ role: "user", content: turn.text }];
        const content = turn.reply ?? (turn.answer ? answerPlain(turn.answer) : "");
        return content ? [{ role: "assistant", content }] : [];
      }),
    [turns],
  );

  // Stop an in-progress generation. Aborts the stream; whatever was already streamed
  // stays on screen.
  function stop() {
    abortRef.current?.abort();
  }

  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || streaming) return;
    setInput("");
    const controller = new AbortController();
    abortRef.current = controller;
    // Keep the conversation context bounded so follow-ups stay fast.
    const messages: ChatMessage[] = [
      ...apiMessages,
      { role: "user" as const, content: trimmed },
    ].slice(-16);
    setTurns((prev) => [
      ...prev,
      { role: "user", text: trimmed },
      { role: "assistant", source: "llm", reply: null, answer: null, actions: [], pending: true },
    ]);
    setStreaming(true);
    let received = false;
    const rememberConversation = (id: string) => {
      setConversationId(id);
      void qc.invalidateQueries({ queryKey: ["assistant", "conversations"] });
    };
    try {
      await streamChat(
        messages,
        locale,
        {
          onToken: (t) => {
            received = true;
            setTurns((prev) =>
              patchLastAssistant(prev, (a) => ({ ...a, reply: (a.reply ?? "") + t })),
            );
          },
          onAnswer: (ans) => {
            received = true;
            setTurns((prev) =>
              patchLastAssistant(prev, (a) => ({ ...a, answer: ans, source: "local" })),
            );
          },
          onActions: (acts) =>
            setTurns((prev) => patchLastAssistant(prev, (a) => ({ ...a, actions: acts }))),
          onFollowups: (fu) =>
            setTurns((prev) => patchLastAssistant(prev, (a) => ({ ...a, followups: fu }))),
          onDone: (source) =>
            setTurns((prev) => patchLastAssistant(prev, (a) => ({ ...a, source, pending: false }))),
          onConversation: rememberConversation,
        },
        conversationId,
        controller.signal,
      );
    } catch {
      // Streaming unavailable (e.g. a proxy buffering SSE) and nothing arrived yet →
      // fall back to the non-streaming endpoint so the user still gets an answer. But
      // if the user pressed Stop, respect that and don't quietly re-ask.
      if (!received && !controller.signal.aborted) {
        try {
          const res = await chat.mutateAsync({ messages, locale, conversationId });
          if (res.conversation_id) rememberConversation(res.conversation_id);
          setTurns((prev) =>
            patchLastAssistant(prev, (a) => ({
              ...a,
              source: res.source,
              reply: res.reply,
              answer: res.answer,
              actions: res.actions,
              followups: res.followups,
              pending: false,
            })),
          );
        } catch (err) {
          // The sentence STAYS. Unlike a renderer's stack trace, the assistant's error text is
          // the product's own message to the reader — "You have reached the daily limit of 50
          // questions. It resets at midnight." — and #442/#475 settled that it must reach them.
          // `assistant-chat-panel.test.tsx:99` asserts it, and caught the repair that removed it.
          const sentence = err instanceof Error ? err.message : null;
          console.error("[assistant] chat turn failed", err);
          setTurns((prev) =>
            patchLastAssistant(prev, (a) => ({
              ...a,
              pending: false,
              error: sentence ?? undefined,
            })),
          );
        }
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setTurns((prev) =>
        patchLastAssistant(prev, (a) => (a.pending ? { ...a, pending: false } : a)),
      );
    }
  }

  return (
    <motion.div
      ref={panelRef}
      /* SCALE AND OPACITY, and that is the whole list — `beweging.md`, the dialog row:
         "scale .96->1 + opacity". This carried four (fade, scale, travel, an expanding
         clip-path circle) on a spring, which is her rule 3 three times over plus the one
         curve she rules out by name. */
      initial={{ opacity: 0, scale: 0.96 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.96, transition: panelUit }}
      transition={panelIn}
      style={
        isDesktop
          ? {
              width: size.w,
              height: size.h,
              maxWidth: "calc(100vw - 1.5rem)",
              maxHeight: "calc(100vh - 1.5rem)",
              transformOrigin: "bottom right",
            }
          : {
              // Full-width sheet sitting above the bottom nav + iOS home indicator.
              height: "calc(100dvh - 9.5rem - env(safe-area-inset-bottom, 0px))",
              transformOrigin: "bottom center",
            }
      }
      /* R26 — the copilot is her fourth floating surface: it hangs over a board that keeps
         scrolling underneath, so it stands on the overlay ground and takes the overlay shadow.
         `shadow-soft` was a card's shadow, which in dark left the panel with neither a shadow
         that reads nor a ground that differs from the cards behind it. */
      className="op-overlay fixed z-50 flex flex-col overflow-hidden rounded-card border border-border bg-bg-overlay shadow-overlay inset-x-3 bottom-[calc(env(safe-area-inset-bottom,0px)+4.75rem)] md:inset-x-auto md:bottom-5 md:right-5"
    >
      {/* resize grip (top-left corner; pointer-only enhancement) */}
      <div
        onPointerDown={startResize}
        aria-hidden="true"
        className="group absolute left-0 top-0 z-20 hidden h-6 w-6 cursor-nwse-resize items-start justify-start p-1.5 md:flex"
      >
        <span className="h-2.5 w-2.5 rounded-tl-[4px] border-l-2 border-t-2 border-text-muted/40 transition-colors group-hover:border-accent/70" />
      </div>

      {/* header */}
      <div className="flex items-center gap-2.5 border-b border-border bg-gradient-to-b from-bg-elevated/40 to-transparent px-3.5 py-2.5">
        {/* THE BRAND, not a second meter — her R25.
          This carried `level`, so the page orb and the panel orb were two live meters on screen
          at once, which `toestanden.json:387` forbids in as many words. Her ijkpunt puts a bol at
          a FIXED stand here: a brand mark is read once, a meter is read repeatedly, and it is on
          that repeat that the eye starts reading the height of the gold. `role="merk"` makes the
          component ignore `level` outright rather than trusting this call site to keep passing a
          constant. */}
        {/* THE MARK IS 22, not 34 — her three sizes are 52 meter / 34 besturing / 22 merk
          (`Balance - orb Stand.dc.html`), and 34 is now the send button below. It carries a
          FIXED short shadow: a mark is a picture of the meter, never a measurement, and
          `toestanden.json` forbids two meters on screen. `role="merk"` makes the component
          ignore `level` outright rather than trusting this call site to keep passing a
          constant. */}
        <BalanceOrb size={22} role="merk" level={0} state={orbState} label={t("assistant.title")} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-body font-semibold text-text-primary">
            {t("assistant.title")}
          </p>
          {status?.llm_enabled ? (
            <div className="flex min-w-0 items-center gap-1.5">
              <span className="truncate text-[11.5px] text-text-muted">
                {t("assistant.poweredBy", { provider: status.provider ?? "" })}
              </span>
              <WhatsSent
                provider={status.provider ?? ""}
                /* `?? false`, matching `ASSISTANT_SHARE_TRANSACTIONS: bool = False` in config.py
                   and the settings toggle. It used to be `?? true`. Unreachable while the server
                   sends the field, which it always does — but the two surfaces that read this flag
                   must not disagree about what an absent value means, or Settings would show
                   sharing off while this popover told the reader their transactions were sent. */
                shareTransactions={status.share_transactions ?? false}
              />
            </div>
          ) : (
            <p className="truncate text-[11.5px] text-text-muted">{t("assistant.localMode")}</p>
          )}
        </div>
        {(conversations?.length ?? 0) > 0 && (
          <Popover open={historyOpen} onOpenChange={setHistoryOpen}>
            <PopoverTrigger asChild>
              <button
                aria-label={t("assistant.history")}
                title={t("assistant.history")}
                className="text-text-muted hover:text-text-primary"
              >
                <History size={16} />
              </button>
            </PopoverTrigger>
            <PopoverContent align="end" sideOffset={8} className="w-[min(92vw,300px)] p-1.5">
              <p className="px-2 py-1 label-micro">{t("assistant.history")}</p>
              <div className="max-h-64 overflow-y-auto">
                {(conversations ?? []).map((c) => (
                  <div
                    key={c.id}
                    className="group flex items-center gap-1 rounded-md hover:bg-bg-elevated"
                  >
                    <button
                      type="button"
                      onClick={() => void loadConversation(c.id)}
                      className={cn(
                        "min-w-0 flex-1 truncate px-2 py-1.5 text-left text-xs",
                        c.id === conversationId
                          ? "font-semibold text-text-primary"
                          : "text-text-secondary",
                      )}
                    >
                      {c.title || t("assistant.untitled")}
                    </button>
                    {/* R14, and this one CANNOT take an undo. It deleted silently before, but
                      there is no rollback to build first: the API creates a conversation only by
                      chatting into it, so nothing can restore this one with its messages. That
                      is exactly where the rule keeps a dialog. */}
                    <button
                      type="button"
                      aria-label={t("common.delete")}
                      onClick={async () => {
                        const ok = await confirm({
                          title: t("assistant.deleteConversation"),
                          message: t("assistant.deleteConversationConfirm", {
                            title: c.title || t("assistant.untitled"),
                          }),
                          confirmLabel: t("common.delete"),
                          tone: "danger",
                        });
                        if (!ok) return;
                        if (c.id === conversationId) newChat();
                        deleteConversation.mutate(c.id);
                      }}
                      className="mr-1 rounded p-1 text-text-muted opacity-0 transition-opacity hover:text-expense group-hover:opacity-100"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
              </div>
            </PopoverContent>
          </Popover>
        )}
        {turns.length > 0 && (
          <button
            onClick={newChat}
            aria-label={t("assistant.newChat")}
            title={t("assistant.newChat")}
            className="text-text-muted hover:text-text-primary"
          >
            <PenSquare size={16} />
          </button>
        )}
        <button
          onClick={onClose}
          aria-label={t("common.close")}
          className="text-text-muted hover:text-text-primary"
        >
          <X size={18} />
        </button>
      </div>

      {/* messages */}
      <div
        ref={scrollRef}
        className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto overflow-x-hidden px-3.5 py-3"
      >
        {turns.length === 0 && (
          <div className="flex flex-col gap-2">
            <p className="text-caption text-text-secondary">{t("assistant.greeting")}</p>
            {digest?.body && (
              <div className="rounded-input border border-accent/25 bg-accent-soft/30 p-2.5">
                <div className="mb-1 flex items-center gap-1.5">
                  <Sparkles size={13} className="shrink-0 text-accent" />
                  <p className="text-caption font-semibold text-text-primary">{digest.headline}</p>
                </div>
                <p className="text-caption leading-relaxed text-text-secondary">{digest.body}</p>
              </div>
            )}
            {!status?.llm_enabled && <ConnectAICTA onClose={onClose} />}
            <div className="flex flex-wrap gap-1.5">
              {(suggestions ?? []).slice(0, 5).map((s) => (
                <button
                  key={s.intent}
                  type="button"
                  onClick={() => void send(s.example)}
                  className="chip h-7 px-2.5 text-xs"
                >
                  {suggestionLabel(s, t)}
                </button>
              ))}
            </div>
          </div>
        )}

        {turns.map((turn, i) =>
          turn.role === "user" ? (
            <div
              key={i}
              className="self-end max-w-[85%] break-words [overflow-wrap:anywhere] rounded-2xl rounded-br-sm bg-accent px-3.5 py-2 text-caption text-bg-surface"
            >
              {turn.text}
            </div>
          ) : (
            <div key={i} className="flex min-w-0 flex-col gap-2 self-start max-w-[92%]">
              <div className="rounded-2xl rounded-bl-sm border border-border bg-bg-elevated/60 px-3.5 py-2.5">
                {turn.reply ? (
                  <p className="text-body text-text-primary whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
                    <RichText text={turn.reply} />
                    {turn.pending && <span className="ml-0.5 animate-pulse">▍</span>}
                  </p>
                ) : null}
                {turn.answer?.series && turn.answer.series.length > 0 ? (
                  turn.answer.kind === "breakdown" ? (
                    <BreakdownChart series={turn.answer.series} />
                  ) : (
                    <ChatChart series={turn.answer.series} />
                  )
                ) : turn.answer ? (
                  <StructuredAnswer answer={turn.answer} onOpen={openTransactions} />
                ) : !turn.reply && turn.pending ? (
                  <ThinkingIndicator />
                ) : turn.error ? (
                  <p className="text-body text-expense whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
                    {turn.error}
                  </p>
                ) : !turn.reply ? (
                  <p className="text-body text-text-secondary">{t("assistant.notUnderstood")}</p>
                ) : null}
              </div>
              {turn.actions.map((a) => (
                <ActionCard key={a.id} action={a} />
              ))}
              {!turn.pending &&
                turn.followups &&
                turn.followups.length > 0 &&
                i === turns.length - 1 && (
                  <div className="flex flex-wrap gap-1.5">
                    {turn.followups.map((q, qi) => (
                      <button
                        key={qi}
                        type="button"
                        onClick={() => void send(q)}
                        className="chip h-7 px-2.5 text-xs"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}
              {!status?.llm_enabled &&
                !turn.pending &&
                ((turn.answer && !turn.answer.understood) || (!turn.answer && !turn.reply)) && (
                  <ConnectAICTA onClose={onClose} />
                )}
            </div>
          ),
        )}
      </div>

      {/* input */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(input);
        }}
        className="flex items-end gap-2 border-t border-border p-2.5"
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onInput={(e) => {
            // Auto-grow up to ~5 lines, then scroll.
            const el = e.currentTarget;
            el.style.height = "auto";
            el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
          }}
          onKeyDown={(e) => {
            // Enter sends; Shift+Enter inserts a newline.
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (!streaming) void send(input);
            }
          }}
          rows={1}
          placeholder={t("assistant.placeholder")}
          className="input-base max-h-32 min-h-10 flex-1 resize-none overflow-y-auto !h-auto"
          aria-label={t("assistant.title")}
        />
        {streaming ? (
          <button
            type="button"
            onClick={stop}
            className="btn-primary h-9 w-9 shrink-0 justify-center !px-0"
            aria-label={t("common.cancel")}
          >
            <Square size={14} fill="currentColor" />
          </button>
        ) : (
          /* OPEN · 34 — the orb IS the send button, her ruling of 16 August. A needle on a
            plate and no shadow at all: a control has no reading to give, and a second shadow
            on screen would be a second meter (R25).
            NEVER `type="submit"`: R25's gate refuses orb material on a submit control, and her
            own ijkpunt draws this button as `type="button"` with a handler for the same reason.
            The form still submits on Enter from the field — that path is the field's, not this
            button's, so nothing is lost by taking the implicit submit away. */
          <BalanceOrb
            role="besturing"
            level={0}
            label={t("assistant.ask")}
            className={cn(
              "shrink-0",
              !input.trim() && "pointer-events-none opacity-[var(--disabled-opacity)]",
            )}
            onClick={() => void send(input)}
          />
        )}
      </form>
    </motion.div>
  );
}
