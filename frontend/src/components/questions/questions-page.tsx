"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { CategoryCommandPicker } from "@/components/dashboard/category-command-picker";
import { PageHead } from "@/components/ui/page-head";
import {
  useAnswerQuestion,
  useCategories,
  useCategoryName,
  useCloseQuestion,
  useLabelTrip,
  useLinkCardPayment,
  useQuestions,
  useReopenQuestion,
  useStartRound,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { QuestionRead } from "@/lib/types";
import { cn, formatDate, formatMoney, formatPercent, formatWholeCurrency } from "@/lib/utils";

import { countryName, factsLine, monthYear, tripLine } from "./question-text";

const pct = (share: number) => formatPercent(Math.round(share * 100));

/** Where the single payments were left, in this browser: a convenience, so a failing store only
 *  means the list opens at its first question again. */
const SINGLE_AT_KEY = "balance.questions.singleAt";

function readSingleAt(): string | null {
  try {
    return window.localStorage.getItem(SINGLE_AT_KEY);
  } catch {
    return null;
  }
}

function writeSingleAt(id: string) {
  try {
    window.localStorage.setItem(SINGLE_AT_KEY, id);
  } catch {
    // A private window opens at the first one next time.
  }
}

/**
 * Questions (#1310) — ONE COLUMN, her option 1a (the designer's brief of 25 September 2026).
 *
 * ONE OPEN QUESTION AT A TIME, the rest visible under it: confirming has to be the fast path, so
 * the answers are always in the same place. The list under it, "Next", exists to make the ranking
 * readable; clicking a row makes it the open question, and nothing is answered there.
 *
 * WHAT THE COLUMN HOLDS, and nothing else: the title with its line under it and Stop beside it, one
 * 3px bar with the round's position and the share under it; the card with the party's name once,
 * one line of facts, its last three payments and three chips plus "Something else…"; then Next,
 * name and number only. The explanation left of the title, the thick bar with its tick, the name as
 * an eyebrow, the block on the card's right and the bars in Next are gone (her brief, §1).
 *
 * THREE CHIPS ON A QUESTION ANYTHING KNOWS: the server offers three (the model's proposal first,
 * then the engine's guess, then what the reader files most for money that way). They are equal; a
 * certain proposal is simply the first one. A party nothing knows has none (#1890): the category
 * picker stands open in the chips' place, "Balance doesn't know … yet" above it and "I don't know"
 * under it (her A1 of 5 October 2026).
 *
 * THE SINGLE PAYMENTS COME AFTER THE ROUNDS (the owner's decision of 25 September 2026: no bulk
 * modal). A question that files one row is in no round, so once none with impact is left the end
 * card offers them, and they open one by one in the same card, largest amount first, without the
 * bar and its promise: under the head a counter says how many are left (her answer of 25
 * September, evening). Stop keeps the place: coming back, the end card shows the new number and
 * its link opens the question that was on screen.
 */
export function QuestionsPage() {
  const overview = useQuestions();
  const startRound = useStartRound();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [justClosed, setJustClosed] = useState<{
    id: string;
    party: string;
    kind: QuestionRead["kind"];
  } | null>(null);
  const [singles, setSingles] = useState(false);
  const started = useRef(false);

  const data = overview.data;
  const round = data?.round ?? null;

  // Arriving without a round (from Filing, from the drawer) starts one: the promise and the
  // progress need its snapshot. Once per visit — a finished round shows its end instead.
  useEffect(() => {
    if (!data || round || started.current) return;
    if (data.questions.some((q) => q.rows >= 2)) {
      started.current = true;
      startRound.mutate();
    }
  }, [data, round, startRound]);

  // "I don't know" holds its line for five seconds on the question's place (her answer).
  useEffect(() => {
    if (!justClosed) return;
    const timer = window.setTimeout(() => setJustClosed(null), 5000);
    return () => window.clearTimeout(timer);
  }, [justClosed]);

  const inRound = useMemo(() => new Set(round?.ids ?? []), [round]);
  const questions = data?.questions ?? [];
  const roundQuestions = questions.filter((q) => inRound.has(q.id));
  // A question that files one row, under the server's impact threshold of two: in no round, and
  // opened one by one from the end card.
  const singleQuestions = questions.filter((q) => q.rows < 2);
  const current =
    questions.find((q) => q.id === selectedId) ??
    (singles ? singleQuestions[0] : undefined) ??
    (round && !round.finished ? roundQuestions[0] : undefined) ??
    (round ? undefined : questions[0]);
  const pool = singles ? singleQuestions : round && !round.finished ? roundQuestions : questions;

  // Where the single payments were left: the question on screen, for this browser only.
  useEffect(() => {
    if (singles && current) writeSingleAt(current.id);
  }, [singles, current]);

  return (
    <div className="mx-auto flex w-full max-w-[720px] flex-col gap-[28px]">
      <Head
        singlesLeft={data && singles && current ? Math.max(0, data.remaining_single - 1) : null}
        share={data?.share ?? 0}
        progress={
          data && round && !singles
            ? {
                position: Math.min(round.answered + 1, round.size),
                answered: round.answered,
                size: round.size,
                share: data.share,
              }
            : null
        }
      />

      {!data ? (
        <div className="card h-48 animate-pulse" />
      ) : justClosed ? (
        <ClosedLine
          party={justClosed.party}
          id={justClosed.id}
          cardPayment={justClosed.kind === "card_payment"}
          onUndone={() => setJustClosed(null)}
        />
      ) : current && !(round?.finished && !selectedId && !singles) ? (
        <QuestionCard
          key={current.id}
          question={current}
          onClosed={(q) => {
            setSelectedId(null);
            setJustClosed({ id: q.id, party: q.party, kind: q.kind });
          }}
          onAnswered={() => setSelectedId(null)}
        />
      ) : round?.finished || questions.length === 0 ? (
        /* With the single payments open, this card means the list ran out of them. It offers none:
           the count may still hold one an answer on its way has filed, and past 200 the next read
           brings the rest, which open without a click. */
        <EndCard
          share={data.share}
          totalRows={data.total_rows}
          remaining={data.remaining_with_impact}
          single={singles ? 0 : data.remaining_single}
          onMore={() => {
            setSingles(false);
            startRound.mutate();
          }}
          onSingle={() => {
            const at = readSingleAt();
            if (at && singleQuestions.some((q) => q.id === at)) setSelectedId(at);
            setSingles(true);
          }}
        />
      ) : null}

      {data && current && !justClosed ? (
        <NextList questions={pool.filter((q) => q.id !== current.id)} onPick={setSelectedId} />
      ) : null}
    </div>
  );
}

/** A thumb's 44 px over a link of one line: what it answers to, not what it shows. */
const THUMB_LINK = "relative after:absolute after:-inset-x-2 after:-inset-y-3";

/** The title, its line under it and Stop on the title's baseline; under them one 3px bar with the
 *  round's position on the left and the share on the right (her brief, §2). The bar fills with the
 *  round, as her drawing does at "Question 10 of 20"; the share is the words beside it. With the
 *  single payments open there is no bar: the counter of what is left takes the position's place. */
function Head({
  progress,
  singlesLeft,
  share,
}: {
  progress: { position: number; answered: number; size: number; share: number } | null;
  singlesLeft: number | null;
  share: number;
}) {
  const t = useT();
  return (
    <div className="flex flex-col">
      <PageHead
        className="pb-[14px]"
        title={t("questions.title")}
        sub={t("questions.lead")}
        actionOnTitle
        action={
          /* A text link, not a cross: stopping is an ordinary act, and it loses nothing — what is
             answered is on the server (her answer of 23 September). */
          <Link
            href="/"
            className={`${THUMB_LINK} flex-none border-b border-border-strong text-[13px] text-text-secondary`}
          >
            {t("questions.stop")}
          </Link>
        }
      />
      {progress ? (
        <div className="flex flex-col gap-2">
          <span
            className="relative block h-[3px] rounded-[2px] bg-border"
            role="img"
            aria-label={t("questions.progressOf", { i: progress.position, n: progress.size })}
          >
            <span
              className="absolute inset-y-0 left-0 rounded-[2px] bg-text-primary"
              style={{
                width: `${Math.min(100, (progress.answered / Math.max(1, progress.size)) * 100)}%`,
              }}
            />
          </span>
          <div className="flex items-baseline justify-between gap-4 text-[11.5px] tabular-nums text-text-muted">
            <span>{t("questions.progressOf", { i: progress.position, n: progress.size })}</span>
            <span>{t("questions.progressShare", { share: pct(progress.share) })}</span>
          </div>
        </div>
      ) : singlesLeft !== null ? (
        <div className="flex items-baseline justify-between gap-4 text-[11.5px] tabular-nums text-text-muted">
          <span>{t("questions.singlesCounter", { count: singlesLeft })}</span>
          <span>{t("questions.progressShare", { share: pct(share) })}</span>
        </div>
      ) : null}
    </div>
  );
}

function QuestionCard({
  question: q,
  onClosed,
  onAnswered,
}: {
  question: QuestionRead;
  onClosed: (q: QuestionRead) => void;
  onAnswered: () => void;
}) {
  const t = useT();
  const nameOf = useCategoryName();
  const categories = useCategories();
  const answer = useAnswerQuestion();
  const close = useCloseQuestion();
  const labelTrip = useLabelTrip();
  const link = useLinkCardPayment();
  // Nothing knows the party (#1890, the owner's decision A): no chips, so the picker stands open in
  // their place from the start, with "I don't know" under it, and without focus: the reader may
  // want that link (her A1). The search field takes focus only when Something else… asked for it.
  const noChips = (q.kind === "category" || q.kind === "pattern") && q.candidates.length === 0;
  const [picking, setPicking] = useState<boolean | "asked">(noChips);
  const [label, setLabel] = useState(() =>
    q.trip ? `${q.party}, ${monthYear(q.trip.start)}` : "",
  );
  const busy = answer.isPending || close.isPending || labelTrip.isPending || link.isPending;

  const catName = (id: string) => nameOf(id, categories.data?.find((c) => c.id === id)?.name ?? id);
  const file = (categoryId: string) =>
    answer.mutate({ id: q.id, rowIds: q.row_ids, categoryId }, { onSuccess: onAnswered });
  const dontKnow = () =>
    close.mutate(
      { id: q.id, kind: q.kind === "trip" ? "no_trip" : "dont_know" },
      { onSuccess: () => (q.kind === "trip" ? onAnswered() : onClosed(q)) },
    );

  // 1, 2, 3 choose a chip, and Enter the first when the model is certain. Never while typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target instanceof HTMLElement ? e.target : null;
      if (picking || busy || target?.closest("input, textarea, [contenteditable]")) return;
      if (q.kind === "trip") return;
      if (e.key === "Enter" && q.certain && q.candidates[0]) {
        e.preventDefault();
        file(q.candidates[0]);
      }
      const n = Number(e.key);
      if (n >= 1 && n <= q.candidates.length) {
        e.preventDefault();
        const pick = q.candidates[n - 1];
        if (pick) file(pick);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, picking, busy]);

  const trip = q.kind === "trip" && q.trip;
  const recent = q.recent ?? [];
  const dontKnowLink = (
    <div className="flex justify-end">
      <button
        type="button"
        className={`${THUMB_LINK} border-b border-border-strong text-[13px] text-text-secondary`}
        disabled={busy}
        onClick={dontKnow}
      >
        {t("questions.dontKnow")}
      </button>
    </div>
  );
  // Without this line a card with no chips looks broken (her A1).
  const unknownLine = noChips ? (
    <p className="text-[13px] text-text-secondary">
      {t("questions.unknownParty", { party: q.party })}
    </p>
  ) : null;
  // A series is filed whole by a chip or by the picker, so the promise stands under either.
  const appliesLine =
    q.kind === "pattern" && q.pattern ? (
      <span className="text-[11.5px] text-text-muted">
        {t("questions.pattern.applies", { count: q.pattern.count })}
      </span>
    ) : null;
  const legs = q.kind === "card_payment" ? (q.legs ?? []) : [];

  return (
    <section className="card flex flex-col gap-5 px-[30px] pb-[24px] pt-[28px]" aria-live="polite">
      <div className="flex min-w-0 flex-col gap-2">
        <span className="text-[13px] text-text-secondary">
          {trip
            ? countryName(q.trip!.country)
            : q.kind === "card_payment"
              ? q.party
              : t("questions.whichCategory")}
        </span>
        {/* The name once, as the bank writes it; a long one breaks rather than being cut (her §3).
            A card repayment asks the owner's own sentence there, its card's name above it (#1843). */}
        <p className="font-serif text-[30px] leading-[1.15] text-text-primary [overflow-wrap:anywhere]">
          {trip
            ? tripLine(q, t)
            : q.kind === "card_payment"
              ? q.on_card === false && legs.length === 2
                ? /* Two other own accounts (#1873): her sentence, with the names the accounts
                     panel shows, money leaving the first and arriving on the second. */
                  t("questions.cardPayment.askTransfer", {
                    from: legs[0]!.account_name,
                    to: legs[1]!.account_name,
                  })
                : t("questions.cardPayment.ask")
              : q.party}
        </p>
        {q.kind === "card_payment" ? null : (
          <p className="text-[13px] tabular-nums text-text-muted">
            {trip ? factsLine(q, t, countryName(q.trip!.country)) : factsLine(q, t)}
          </p>
        )}
        {q.kind === "pattern" && q.pattern ? (
          <div className="flex flex-col gap-2 pt-1">
            <div className="flex gap-[6px]" aria-hidden>
              {q.pattern.months.map((paid, i) => (
                <span
                  key={i}
                  className={cn(
                    "h-2.5 w-2.5 rounded-full border border-text-secondary",
                    paid && "bg-text-secondary",
                  )}
                />
              ))}
            </div>
            <span className="text-[11.5px] text-text-muted">
              {t("questions.pattern.span", {
                since: monthYear(q.pattern.since),
                count: q.pattern.count,
              })}
            </span>
          </div>
        ) : null}
      </div>

      {recent.length > 0 ? (
        /* Her last three payments: an unknown party is easier to answer once you see what it paid;
           the bank's text often says enough. 17 where she drew 15: her rounding table (15 → 17). */
        <ul className="flex flex-col border-t border-border">
          {recent.map((p, i) => (
            <li
              key={p.id}
              className={cn(
                "flex items-baseline justify-between gap-3 py-[9px] text-[13px] leading-[1.2]",
                i < recent.length - 1 && "border-b border-border-soft",
              )}
            >
              <span className="w-[70px] flex-none text-text-muted">
                {formatDate(p.booking_date, "row")}
              </span>
              <span className="min-w-0 flex-1 truncate text-text-secondary">
                {p.description.trim() || "—"}
              </span>
              <span className="flex-none font-serif text-[17px] tabular-nums text-text-primary">
                {p.amount > 0 ? "+" : "\u2212"} {formatMoney(Math.abs(p.amount), p.currency)}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {legs.length > 0 ? (
        /* Both rows, the payment and the card's row of it: account, date, the bank's text, amount. */
        <ul className="flex flex-col border-t border-border">
          {legs.map((leg, i) => (
            <li
              key={leg.id}
              className={cn(
                "flex items-baseline justify-between gap-3 py-[9px] text-[13px] leading-[1.2]",
                i < legs.length - 1 && "border-b border-border-soft",
              )}
            >
              <span className="w-[70px] flex-none text-text-muted">
                {formatDate(leg.booking_date, "row")}
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="truncate text-text-primary">{leg.account_name}</span>
                <span className="truncate text-text-secondary">
                  {leg.description.trim() || "—"}
                </span>
              </span>
              <span className="flex-none font-serif text-[17px] tabular-nums text-text-primary">
                {leg.amount > 0 ? "+" : "\u2212"} {formatMoney(Math.abs(leg.amount), leg.currency)}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {q.kind === "trip" ? (
        <label className="flex flex-col gap-1.5">
          <span className="text-[11.5px] text-text-muted">{t("questions.trip.labelName")}</span>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            className="w-full max-w-[360px] rounded-input border border-border bg-bg-elevated px-3 py-2 text-[13px] focus:border-brand"
          />
        </label>
      ) : null}

      {picking ? (
        <div className="flex flex-col gap-3">
          {unknownLine}
          <div className="rounded-input border border-border-soft">
            <CategoryCommandPicker
              categories={categories.data ?? []}
              onPick={(id) => {
                setPicking(false);
                file(id);
              }}
              onClose={() => setPicking(false)}
              suggestedId={q.candidates[0]}
              autoFocus={picking === "asked"}
            />
          </div>
          {appliesLine}
          {noChips ? dontKnowLink : null}
        </div>
      ) : q.kind === "card_payment" ? (
        /* One click links the two through the manual link; "No" is remembered, with an undo. */
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn-primary text-[13px]"
            disabled={busy || legs.length !== 2}
            onClick={() =>
              link.mutate(
                { debitId: legs[0]!.id, creditId: legs[1]!.id },
                { onSuccess: onAnswered },
              )
            }
          >
            {t("questions.cardPayment.yes")}
          </button>
          <button
            type="button"
            className="btn-ghost text-[13px]"
            disabled={busy}
            onClick={() =>
              close.mutate({ id: q.id, kind: "no_card_payment" }, { onSuccess: () => onClosed(q) })
            }
          >
            {t("questions.cardPayment.no")}
          </button>
        </div>
      ) : q.kind === "trip" ? (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="btn-primary text-[13px]"
              disabled={busy || !label.trim()}
              onClick={() =>
                labelTrip.mutate(
                  { id: q.id, rowIds: q.row_ids, label: label.trim() },
                  { onSuccess: onAnswered },
                )
              }
            >
              {t("questions.trip.label")}
            </button>
            <button
              type="button"
              className="btn-ghost text-[13px]"
              disabled={busy}
              onClick={dontKnow}
            >
              {t("questions.trip.no")}
            </button>
          </div>
          {/* Needed: whoever reads "trip" expects the hotel and the tapas to become one category. */}
          <span className="text-[11.5px] text-text-muted">{t("questions.trip.note")}</span>
        </div>
      ) : (
        <div className="flex flex-col gap-3 max-sm:gap-4">
          {unknownLine}
          <div className="flex flex-wrap gap-2">
            {/* A tile inside the card, so her panel-34 ground for one (`bg-bg-postcard`): her chip
                #FCFAF6 is lighter than the card and has no token, and the brief touches none. */}
            {q.candidates.map((id) => (
              <button
                key={id}
                type="button"
                className="relative after:absolute after:inset-x-0 after:-inset-y-1 inline-flex h-[38px] items-center rounded-full border border-border-strong bg-bg-postcard px-4 text-[13px] text-text-primary transition-colors hover:border-text-secondary disabled:opacity-60"
                disabled={busy}
                onClick={() => file(id)}
              >
                {catName(id)}
              </button>
            ))}
            <button
              type="button"
              className="relative after:absolute after:inset-x-0 after:-inset-y-1 inline-flex h-[38px] items-center rounded-full border border-dashed border-border-strong px-4 text-[13px] text-text-secondary transition-colors hover:text-text-primary disabled:opacity-60"
              disabled={busy}
              onClick={() => setPicking("asked")}
            >
              {t("questions.somethingElse")}
            </button>
          </div>
          {appliesLine}
          {dontKnowLink}
        </div>
      )}
    </section>
  );
}

function ClosedLine({
  party,
  id,
  cardPayment,
  onUndone,
}: {
  party: string;
  id: string;
  /** "No" to a card repayment: its own line, the same undo. */
  cardPayment: boolean;
  onUndone: () => void;
}) {
  const t = useT();
  const reopen = useReopenQuestion();
  return (
    <section className="card flex items-center justify-between gap-4 px-[26px] py-5" role="status">
      <span className="text-[13px] text-text-secondary">
        {cardPayment ? t("questions.cardPayment.noDone") : t("questions.dontKnowDone", { party })}
      </span>
      <button
        type="button"
        className="text-[13px] font-medium text-text-primary underline underline-offset-4"
        onClick={() => reopen.mutate(id, { onSuccess: onUndone })}
      >
        {t("questions.undo")}
      </button>
    </section>
  );
}

function NextList({
  questions,
  onPick,
}: {
  questions: QuestionRead[];
  onPick: (id: string) => void;
}) {
  const t = useT();
  if (questions.length === 0) return null;
  const shown = questions.slice(0, 3);
  const more = questions.length - shown.length;
  const nameOf = (q: QuestionRead) =>
    q.kind === "pattern" && q.pattern
      ? t("questions.pattern.question", {
          amount: formatWholeCurrency(q.pattern.amount, q.currency ?? undefined),
        })
      : q.party;
  return (
    /* Name and number, no bars (her brief, §4). 13 where she drew 12.5 for "and 7 more": her
       rounding table (12.5 → 13). */
    <div className="flex flex-col gap-[6px]">
      <span className="label-micro">{t("questions.next")}</span>
      <div className="flex flex-col">
        {shown.map((q) => (
          <button
            key={q.id}
            type="button"
            onClick={() => onPick(q.id)}
            className="flex items-baseline justify-between gap-4 border-b border-border py-[9px] text-left text-[13px] hover:bg-bg-elevated/40 max-sm:min-h-[44px] max-sm:py-3"
          >
            <span className="min-w-0 break-words text-text-primary">{nameOf(q)}</span>
            <span className="flex-none tabular-nums text-text-muted">{q.rows}</span>
          </button>
        ))}
      </div>
      {more > 0 ? (
        <span className="text-[13px] text-text-muted">
          {t("questions.andMoreBare", { count: more })}
        </span>
      ) : null}
    </div>
  );
}

function EndCard({
  share,
  totalRows,
  remaining,
  single,
  onMore,
  onSingle,
}: {
  share: number;
  /** The rows Balance was asked to file. With none, the share is the server's zero guard. */
  totalRows: number;
  remaining: number;
  single: number;
  onMore: () => void;
  onSingle: () => void;
}) {
  const t = useT();
  return (
    <section className="card flex flex-col gap-4 px-[26px] py-6">
      {/* The measured number, never the promise: an "I don't know" makes it lower, and then it
          says the lower number, with no "but" after it (her answer, §1 and §2). WITH NOTHING TO
          FILE THERE IS NO NUMBER (#1538): the share is then 0 by the server's own zero guard, and
          a percentage would measure an instance that holds no transaction. "Done." stays until
          the designer has the words for a round that never ran. */}
      <p className="font-serif text-[30px] leading-[1.2] text-text-primary">
        <em>{t("questions.done")}</em>
        {totalRows > 0 ? ` ${t("questions.doneLine", { share: pct(share) })}` : null}
      </p>
      <div className="flex flex-wrap items-center gap-4">
        <Link href="/" className="btn-primary text-[13px]">
          {t("questions.toDashboard")}
        </Link>
        {remaining > 0 ? (
          <button
            type="button"
            className="text-[13px] text-text-secondary underline underline-offset-4"
            onClick={onMore}
          >
            {t("questions.moreQuestions", { count: remaining })}
          </button>
        ) : single > 0 ? (
          /* The single payments, once no question with impact is left: they are ranked last and
             the list stops at 200, so only then does it hold them. No round and no promise; the
             designer has the words. */
          <button
            type="button"
            className="text-[13px] text-text-secondary underline underline-offset-4"
            onClick={onSingle}
          >
            {t("questions.singlesLeft", { count: single })}
          </button>
        ) : null}
      </div>
    </section>
  );
}
