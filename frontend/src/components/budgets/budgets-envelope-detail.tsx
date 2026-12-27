"use client";

import { useId, useState } from "react";

import { BudgetsEnvelopeActions } from "@/components/budgets/budgets-envelope-actions";
import { DateInput } from "@/components/ui/date-input";
import { Emphasised } from "@/components/ui/emphasised";
import { Sparkline } from "@/components/ui/sparkline";
import { NOT_MEASURED, cn, formatEur, measuredExtent, measuredInk } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import {
  useCategoryName,
  useEnvelopeMovements,
  useEnvelopeTrend,
  useUpdateCategory,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { useNewestOnCategories } from "@/lib/newest-on-categories";
import type {
  BudgetEnvelopeBoard,
  EnvelopeMovement,
  EnvelopeTrendMonth,
  PlannedCharge,
} from "@/lib/types";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

type Row = BudgetEnvelopeBoard["items"][number];
type Kind = NonNullable<Row["target_type"]>;

/* EIGHT, AND THE ROW GOES BY PAIRS RATHER THAN BY WHEN EACH ONE ARRIVED -- hers, 10 September
   2026: *"Acht chips zijn er veel; ze zijn alleen leesbaar als de paren zichtbaar zijn. Niet op
   volgorde van toevoeging, maar per paar."* Each of the first three pairs is one cadence read two
   ways -- set aside X again, or top the balance up TO X -- and the last is the balance target with
   a deadline and without one. Reading along the row is then reading the choice rather than a list
   of eight unrelated words. `yearlySetAside` is the one that closes the third pair, and it sits
   where her own analogy puts it: *"net als `wekelijks aanvullen` naast `wekelijks`"* -- the bare
   cadence first, the label derived from it second, which is the order a reader sees in the words
   themselves. */
const KINDS: Kind[] = [
  "monthly",
  "refill",
  "weekly",
  "weeklyRefill",
  "yearly",
  "yearlySetAside",
  "byDate",
  "balance",
];
/** The two kinds whose amount cannot be read without a date. */
const DATED: Kind[] = ["byDate", "yearly"];
/* THE MONTHLY PAIR, and only it, carries a day of the month. A weekly target falls due every week,
   so the 23rd says nothing about it; the two dated kinds already carry a calendar date; a yearly
   set-aside and a balance have no month they land in. `DUE_DAY_TARGET_TYPES` on the server holds
   the same two names, and `test_the_target_block_writes_back` is where they are held together. */
const WITH_DUE_DAY: Kind[] = ["monthly", "refill"];
/** Her figure: a month is 4.35 weeks, the same constant the server divides by. */
const WEEKS_PER_MONTH = 4.35;
/** And a month is a twelfth of a year, the same constant again one cadence up. */
const MONTHS_PER_YEAR = 12;

/**
 * The envelope detail - the designer's section 7, opened under its row.
 *
 * WHAT THIS BLOCK IS FOR. Setting a target left the screen when her list replaced the flat table,
 * and this is where it comes back: not as the one number the old inline field wrote, but as the six
 * kinds that make the number readable at all. A target amount without a kind asks for nothing, and
 * until this existed there was no way to give one a kind.
 *
 * THREE BANDS, TWO OF THEM. Hers are a figure strip, two columns, and an action row. The action
 * row is complete since her five actions each got what they needed, and it lives next door in
 * `budgets-envelope-actions.tsx`. THE STRIP IS STILL ABSENT, for two of its three figures: it
 * wants last month's spend, a three-month average and an end-of-month projection - the first is a
 * second month's board, the second is not the trailing MEDIAN the board publishes. The third
 * exists since #1044 (her answer of 20 September 2026: one line in the detail, from the planned
 * charges, never on the row) and stands at the head of the right column, where the terms it sums
 * are read - a strip of one figure would promise the other two.
 *
 * A DATE FIELD SHE DID NOT DRAW. Her detail has one input, the amount - and `byDate` and `yearly`
 * are unusable without a date: the server returns 0 for a dated target that has none, so the
 * envelope silently asks for nothing. The field appears only for those two kinds, and it is the
 * app's own month picker, which is what the owner ruled for the head's picker. Filed as a question.
 */
export function BudgetsEnvelopeDetail({
  row,
  name,
  monthKey,
}: {
  row: Row;
  name: string;
  monthKey: string;
}) {
  const t = useT();
  const update = useUpdateCategory();
  const [amountDraft, setAmountDraft] = useState<string | null>(null);
  const [dueDayDraft, setDueDayDraft] = useState<string | null>(null);
  const [noteDraft, setNoteDraft] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [amountRefused, setAmountRefused] = useState<string | null>(null);
  const amountRefusalId = useId();
  /* THE SKIP IS SPENT WHEN THE MONTH TURNS, so this compares a stored month key to the month on
     screen rather than reading a flag. Paging back to August shows August's answer, which is the
     whole reason the column holds a month instead of a boolean. */
  const snoozed = row.target_snoozed_month === monthKey;

  const [from, to] = monthBounds(monthKey);
  /* THE BRANCH ITS SPENT FOLDS (#2825, TXN-8): a booking on a subcategory counts in this
     envelope, so the list under it asks for every category of the branch, not the envelope's own
     alone, which read "Transactions (0)" under the subcategories' Spent. */
  const branch = [row.category_id, ...(row.branch_category_ids ?? [])];
  /* A branch of more than a hundred categories is asked for in groups (#2904): the list's id cap
     answered 422 and the detail read "Transactions (0)" under a real Spent. */
  const transactions = useNewestOnCategories({
    category_ids: branch,
    from_date: from,
    to_date: to,
    /* THE ROWS ITS SPENT COUNTS (#2825, DRL-1): not a hidden account's, not one left out of the
       totals, not a transfer — the board's own scope, as the KPI's list asks the KPI's. */
    budget_scope: true,
    page_size: 50,
    sort_by: "booking_date",
    sort_dir: "desc",
  });
  const rows = transactions.data?.items ?? [];
  /* HER RULING OF 10 SEPTEMBER 2026: a spend and a move are both answers to *what happened to this
     envelope*, so they share one column in date order rather than sitting in two stacks. */
  const movements = useEnvelopeMovements(monthKey, row.category_id);
  const catName = useCategoryName();
  const entries = timeline(rows, movements.data ?? [], row.planned_charges ?? [], t, (move) =>
    movementLabel(move, {
      /* A BUILT-IN CATEGORY IS NAMED IN THE READER'S LANGUAGE, not in the column the server sends
         — the same pair every other name on this board travels as. */
      where:
        move.counterpart_category_id && move.counterpart_name
          ? catName(move.counterpart_category_id, move.counterpart_name)
          : t("settingsEnvelopes.readyToAssign"),
      t,
    }),
  );

  /* THE ENVELOPE'S MONTHS (#1079, F60), the twelve up to the one on screen. The server walks
     them — each is the Spent the board printed for that month — and this only draws them. */
  const trend = trendOf(useEnvelopeTrend(monthKey, row.category_id).data ?? []);

  return (
    <div className="border-b border-border-soft bg-bg-tint pl-[50px] pr-[22px]">
      <div className="grid gap-[32px] py-[18px] lg:grid-cols-[minmax(0,1fr)_minmax(370px,1fr)]">
        <div className="min-w-0">
          <div className="flex items-baseline justify-between gap-[12px]">
            <span className="label-micro">
              {/* A LIST THAT DID NOT LOAD HAS NO COUNT (#2924): it read "Transactions (0)" under a real Spent. */}
              {transactions.isError
                ? t("transactions.title")
                : t("budgets.detail.transactions", { count: rows.length })}
            </span>
            {/* THE KEYS THE LIST READS (`txn_cats`, `from`, `to`), as the line under the board sends
                them: a `category=` it never read opened the whole list, or the reader's last filter,
                under a link that named this envelope. The month is the one on screen, as above. */}
            <a
              href={`/transactions?${new URLSearchParams({ txn_cats: branch.join(","), from, to }).toString()}`}
              className="text-[11.5px] text-text-primary underline-offset-2 hover:underline"
            >
              {t("budgets.detail.allOf", { name })}
            </a>
          </div>
          <div className="mt-[6px] flex flex-col">
            {transactions.isError ? (
              <p role="alert" className="py-[10px] text-[13px] text-text-muted">
                {t("common.loadErrorBody")}
              </p>
            ) : entries.length === 0 ? (
              <p className="py-[10px] text-[13px] text-text-muted">
                {t("budgets.detail.nothingYet")}
              </p>
            ) : (
              entries.map((entry) => (
                <div
                  key={entry.key}
                  className="grid grid-cols-[48px_minmax(0,1fr)_auto] items-center gap-[14px] border-b border-border-soft py-[8px]"
                >
                  <span className="text-[11.5px] text-text-muted">{dayAndMonth(entry.on)}</span>
                  {/* A MOVEMENT IS QUIETER THAN A TRANSACTION, and her sentence is the reason
                      rather than a taste: *"hij is geen geld dat het huis verliet, hij is geld dat
                      van kamer wisselde."* Same row, same sizes, muted ink — which is exactly what
                      her own sketch does (#8B8578 against #241E16). */}
                  <span
                    className={cn(
                      "truncate text-[13px]",
                      entry.kind === "booked" ? "text-text-primary" : "text-text-muted",
                    )}
                  >
                    {entry.label}
                  </span>
                  {/* WITH CENTS, R12: a transaction is a thing that happened, and the cents are part
                      of what happened. The rounded figures elsewhere are sums. */}
                  <span
                    className={cn(
                      "num text-[13px]",
                      entry.kind === "booked" ? "font-medium text-text-primary" : "text-text-muted",
                    )}
                  >
                    {/* A change carries its sign (R12): a spend its minus, a refund and a move
                      into the envelope their plus. A planned charge is negative by construction. */}
                    {formatEur(entry.amount, "exact", undefined, entry.kind !== "planned")}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="flex min-w-0 flex-col gap-[18px]">
          {/* THE SUM OF TWO FIGURES THE ROW ALREADY PRINTS (#1044): "verwacht over eind september
              EUR 90 - beschikbaar EUR 300 - EUR 210 gepland". The server computes it and sends null
              when nothing is planned, and then there is no line: a projection is an addition of
              known charges, and with none there is nothing to add. Not on the row - a fourth
              figure there makes the row a table (her words). */}
          {row.expected_end_of_month !== null && (
            <div data-expected-end-of-month="">
              {/* Her two lines: the sentence and the figure on one, the terms under it - at the
                  board's own 13px, since this is a sum of the row's figures and not a headline. */}
              <div className="flex items-baseline justify-between gap-[12px]">
                <span className="text-[13px] text-text-primary">
                  {t("budgets.detail.expected", { month: thisMonthName(monthKey) })}
                </span>
                <span className="num text-[13px] font-medium text-text-primary">
                  {formatEur(row.expected_end_of_month, "row")}
                </span>
              </div>
              <div className="mt-[2px] text-[11.5px] leading-[1.45] text-text-muted">
                {t("budgets.detail.expectedTerms", {
                  available: formatEur(row.available_amount, "row"),
                  planned: formatEur(row.planned_amount, "row"),
                })}
              </div>
            </div>
          )}
          {/* F60 (#1079): the envelope's months, in the trend form the account card already
              draws. Her answer of 20 September 2026 reuses the twelve-month chart instead of
              drawing a new one. One series and no axis: the window says WHEN, the lowest and the
              highest month say HOW MUCH, both read off the series the line is drawn from. */}
          {trend && (
            <div data-envelope-trend="">
              <div className="label-micro">{t("budgets.detail.trend")}</div>
              <div className="mt-[8px] flex flex-col gap-[5px]">
                <div className="text-text-muted">
                  <Sparkline points={trend.points} height={44} strokeWidth={1.4} zeroLine />
                </div>
                <div className="flex items-baseline justify-between gap-[10px] text-[10.5px] text-text-muted">
                  <span>
                    {t("budgets.detail.trendWindow", {
                      from: monthAndYear(trend.from),
                      to: monthAndYear(trend.to),
                    })}
                  </span>
                  <Emphasised
                    className="tabular text-right"
                    text={t("accountsPanel.trendLowHigh", {
                      low: formatEur(trend.extent.min, "row"),
                      high: formatEur(trend.extent.max, "row"),
                    })}
                    strongClassName="font-semibold text-text-secondary"
                  />
                </div>
              </div>
            </div>
          )}
          <div>
            <div className="label-micro">{t("budgets.detail.target")}</div>
            <div className="mt-[8px] flex flex-wrap gap-[5px]">
              {KINDS.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  aria-pressed={row.target_type === kind}
                  disabled={update.isPending}
                  onClick={() => void pickKind(kind)}
                  className={cn(
                    "rounded-pill border px-[8px] py-[3px] text-[10.5px] font-medium tracking-[.02em] transition-colors",
                    row.target_type === kind
                      ? "border-border-strong bg-bg-elevated text-text-primary"
                      : "border-border bg-transparent text-text-secondary hover:border-border-strong hover:text-text-primary",
                  )}
                >
                  {t(`budgets.detail.chip.${kind}`)}
                </button>
              ))}
            </div>

            <div className="mt-[10px] flex flex-wrap items-center gap-[12px]">
              <input
                inputMode="decimal"
                aria-label={t("budgets.detail.amountLabel")}
                placeholder={formatEur(null, "row")}
                aria-invalid={amountRefused ? true : undefined}
                aria-describedby={amountRefused ? amountRefusalId : undefined}
                className={cn(
                  "input-base h-9 w-[104px] text-[13px]",
                  amountRefused && REFUSED_RING,
                )}
                value={amountDraft ?? formatNumberInput(row.target_amount)}
                onChange={(e) => {
                  setAmountDraft(e.target.value);
                  setAmountRefused(null);
                }}
                onBlur={() => void commitAmount()}
              />
              {row.target_type !== null && DATED.includes(row.target_type) && (
                <DateInput
                  mode="month"
                  value={row.target_date ? row.target_date.slice(0, 7) : ""}
                  onChange={(value) => void commitDate(value)}
                  aria-label={t("budgets.detail.dueLabel")}
                />
              )}
              {/* HER DECISION 4 OF 10 SEPTEMBER, and it is the field that makes her decision 6
                  work: without a day, the auto-assign pill can never say "Rent falls due this
                  month and is still empty" for the two kinds a household uses most. It changes no
                  figure on this row — naming a day is how the reader says "this one is a bill". */}
              {row.target_type !== null && WITH_DUE_DAY.includes(row.target_type) && (
                <input
                  inputMode="numeric"
                  aria-label={t("budgets.detail.dueDayLabel")}
                  placeholder={t("budgets.detail.dueDayPlaceholder")}
                  className="input-base h-9 w-[76px] text-[13px]"
                  value={
                    dueDayDraft ?? (row.target_due_day === null ? "" : String(row.target_due_day))
                  }
                  onChange={(e) => setDueDayDraft(e.target.value)}
                  onBlur={() => void commitDueDay()}
                />
              )}
              <div className={cn("text-[11.5px] leading-[1.5]", statusTone())}>{status()}</div>
            </div>
            {amountRefused && <FieldRefusal id={amountRefusalId}>{t(amountRefused)}</FieldRefusal>}

            <p className="mt-[8px] text-[11.5px] leading-[1.5] text-text-muted [text-wrap:pretty]">
              {why()}
            </p>
            {/* UNDER THE SENTENCE, NOT IN THE ACTION ROW — hers: *"Het is een handeling op het
                streefbedrag en niet op de envelop, en de actieregel draagt er al vijf. Als stille
                tekstactie onder de streefbedragzin, waar staat wat er van je verwacht wordt. Dan
                staat de uitzondering naast de regel waarop ze geldt."* A target that has not
                finished being set has no rule to make an exception to, so the action is not there
                either. */}
            {row.target_type !== null && row.target_amount !== null && (
              <button
                type="button"
                disabled={update.isPending}
                onClick={() => void toggleSnooze()}
                className="mt-[6px] text-[11.5px] leading-[1.5] text-text-muted underline decoration-border underline-offset-[3px] transition-colors hover:text-text-primary"
              >
                {snoozed ? t("budgets.detail.unsnooze") : t("budgets.detail.snooze")}
              </button>
            )}
            {failed && (
              <p role="alert" className="mt-[6px] text-[11.5px] text-expense-text">
                {t("budgets.detail.failed")}
              </p>
            )}
          </div>

          {/* HER ACTION ROW, all five of them now. It lives in its own file: three of the five
              open a panel above the row, and folding those into this one would put a second form
              inside the block whose subject is the target. */}
          <BudgetsEnvelopeActions row={row} name={name} monthKey={monthKey} />

          <div>
            <div className="label-micro">{t("budgets.detail.note")}</div>
            {/* PER ENVELOPE, NOT PER MONTH - hers. It survives every close, so it is the same text
                in September as in October, and it lives on the category rather than the envelope. */}
            <textarea
              rows={2}
              aria-label={t("budgets.detail.note")}
              placeholder={t("budgets.detail.noNote")}
              className="input-base mt-[8px] h-auto w-full resize-y py-[8px] text-[13px]"
              value={noteDraft ?? row.note ?? ""}
              onChange={(e) => setNoteDraft(e.target.value)}
              onBlur={() => void commitNote()}
            />
          </div>
        </div>
      </div>
    </div>
  );

  async function save(body: Parameters<typeof update.mutateAsync>[0]["body"]) {
    setFailed(false);
    try {
      await update.mutateAsync({ id: row.category_id, body });
    } catch {
      setFailed(true);
    }
  }

  /** Pressing the kind an envelope already has takes the target off it altogether. */
  async function pickKind(kind: Kind) {
    if (update.isPending) return;
    if (row.target_type === kind) {
      setAmountDraft(null);
      setAmountRefused(null);
      await save({ clear_target: true });
      return;
    }
    await save({ target_type: kind });
  }

  async function commitAmount() {
    const draft = amountDraft;
    if (draft === null || update.isPending) return;
    const typed = draft.trim();
    /* AN EMPTY FIELD CLEARS THE TARGET; A TYPED 0 SETS ONE. They are different answers - "no
       opinion" against "this should hold nothing" - and collapsing them is what made
       `monthly_budget` unusable as a target in the first place (#408). */
    if (typed === "") {
      setAmountDraft(null);
      if (row.target_amount !== null) await save({ clear_target: true });
      return;
    }
    const next = parseMoney(typed, getActiveBcp47());
    /* NOT THE SERVER'S SENTENCE. An unreadable figure never reached the server, so "that did not
       save" named the wrong cause; her answer B1 of 24 September 2026 gives it the refusal, under
       the field. */
    if (next === null) {
      setAmountRefused("common.amountUnreadable");
      return;
    }
    if (next < 0) {
      setAmountRefused("common.targetNegative");
      return;
    }
    setAmountDraft(null);
    // Money is Float by design (ADR-0003), so compare with tolerance rather than `===`.
    if (row.target_amount !== null && Math.abs(row.target_amount - next) < 0.005) return;
    await save({ target_amount: next });
  }

  /** 1-31 or empty, and empty is a real answer: this envelope is not a dated charge. */
  async function commitDueDay() {
    const draft = dueDayDraft;
    if (draft === null || update.isPending) return;
    const typed = draft.trim();
    setDueDayDraft(null);
    if (typed === "") {
      // AN EXPLICIT NULL, not an omitted field: null means "unchanged" on every field of this
      // payload, so leaving it out is how a day gets set once and never removed again.
      if (row.target_due_day !== null) await save({ target_due_day: null });
      return;
    }
    const day = Number(typed);
    if (!Number.isInteger(day) || day < 1 || day > 31) {
      setFailed(true);
      return;
    }
    if (row.target_due_day === day) return;
    await save({ target_due_day: day });
  }

  /* HER QUIET TEXT ACTION, and it writes a MONTH rather than a flag. The skip is then spent as
     soon as the month turns, so nobody has to remember to switch it back on — and pressing it
     again in the same month undoes it, which a reader who mis-clicked needs before then. */
  async function toggleSnooze() {
    if (update.isPending) return;
    await save({ target_snoozed_month: snoozed ? null : monthKey });
  }

  async function commitDate(month: string) {
    if (!month || update.isPending) return;
    // The picker answers in months; the column holds a date, and the first is the month itself.
    await save({ target_date: `${month}-01` });
  }

  async function commitNote() {
    const draft = noteDraft;
    if (draft === null || update.isPending) return;
    setNoteDraft(null);
    if ((row.note ?? "") === draft) return;
    await save({ note: draft });
  }

  /** The same sentence the list's target column prints, in the place that can change it. */
  function status(): string {
    if (row.target_type === null || row.target_amount === null) return t("budgets.detail.noTarget");
    /* BEFORE EVERY OTHER READING, because a skipped month really does need nothing and the
       server agrees: `target_needed` is 0 for it. Left below the reached/short branches, a
       snoozed envelope would report "reached" — met rather than skipped, which is a different
       sentence about a different month. */
    if (snoozed) return t("budgets.detail.snoozedStatus");
    if (DATED.includes(row.target_type) && !row.target_date) return t("budgets.detail.needsDate");
    if (row.target_type === "balance") {
      if (row.available_amount === null) return NOT_MEASURED;
      const reached =
        row.target_amount > 0.005
          ? Math.round((row.available_amount / row.target_amount) * 100)
          : 0;
      return t("budgets.target.reached", { percent: reached });
    }
    if (row.target_needed === null) return NOT_MEASURED;
    if (DATED.includes(row.target_type))
      return t("budgets.target.onTrack", { amount: formatEur(row.target_needed, "row") });
    if (row.target_needed <= 0.005) return t("budgets.detail.reached");
    return t("budgets.target.stillNeeded", { amount: formatEur(row.target_needed, "row") });
  }

  function statusTone(): string {
    if (row.target_type === null || row.target_amount === null) return "text-text-muted";
    if (snoozed) return "text-text-muted";
    if (DATED.includes(row.target_type) && !row.target_date) return "text-warn";
    if (row.target_type === "balance")
      return measuredInk(row.available_amount, "text-text-secondary");
    if (row.target_needed === null) return "text-text-muted";
    if (DATED.includes(row.target_type)) return "text-income-text";
    return row.target_needed <= 0.005 ? "text-income-text" : "text-warn";
  }

  /** Her one explanatory sentence, per kind: what this target means for THIS envelope's figures. */
  function why(): string {
    const kind = row.target_type;
    const amount = row.target_amount;
    if (kind === null || amount === null) return t("budgets.detail.why.none");
    /* A SKIPPED MONTH REPLACES THE SENTENCE INSTEAD OF ANNOTATING IT. The sentence says what is
       expected of the reader this month, and this month nothing is — naming the rule as well
       would leave two claims side by side, one of which does not hold. */
    if (snoozed) return t("budgets.detail.why.snoozed", { next: nextMonthName(monthKey) });
    /* THE FIGURES GO STRAIGHT INTO `t()` RATHER THAN THROUGH A LOCAL. They land inside a sentence,
       where tabular digits are actively wrong -- padded to a common width mid-prose -- and
       `check-amount-tabular.mjs` grants that exemption SYNTACTICALLY, to an amount that is an
       argument to a translation call. Held in a `const` first, it could not see what these are. */
    if (kind === "monthly")
      return row.target_needed === null || row.target_needed > 0.005
        ? t("budgets.detail.why.monthly", {
            budgeted: formatEur(row.budgeted_amount, "row"),
            needed: formatEur(row.target_needed, "row"),
          })
        : t("budgets.detail.why.monthlyMet", { next: nextMonthName(monthKey) });
    if (kind === "refill")
      return t("budgets.detail.why.refill", {
        amount: formatEur(amount, "row"),
        available: formatEur(row.available_amount, "row"),
      });
    if (kind === "weekly")
      return t("budgets.detail.why.weekly", {
        amount: formatEur(amount, "row"),
        perMonth: formatEur(WEEKS_PER_MONTH * amount, "row"),
        budgeted: formatEur(row.budgeted_amount, "row"),
      });
    /* The same week, read the other way -- so the sentence names what is ALREADY in the envelope
       rather than what was assigned this month. That is the whole difference between the two, and
       a reader choosing between them should be able to see it in the words. */
    if (kind === "weeklyRefill")
      return t("budgets.detail.why.weeklyRefill", {
        amount: formatEur(amount, "row"),
        perMonth: formatEur(WEEKS_PER_MONTH * amount, "row"),
        available: formatEur(row.available_amount, "row"),
      });
    /* The third pair's set-aside half, and the sentence has to name the twelfth: 600 a year is
       the figure the reader typed, 50 a month is the figure the board asks of them, and only the
       second one appears anywhere else on this screen. */
    if (kind === "yearlySetAside")
      return t("budgets.detail.why.yearlySetAside", {
        amount: formatEur(amount, "row"),
        perMonth: formatEur(amount / MONTHS_PER_YEAR, "row"),
      });
    if (kind === "balance")
      return t("budgets.detail.why.balance", {
        balance: formatEur(row.available_amount, "row"),
        amount: formatEur(amount, "row"),
      });
    if (!row.target_date) return t("budgets.detail.why.needsDate");
    /* EVERY FIGURE HERE COMES FROM THE SERVER. Her sentence also names the number of months left,
       which only `target_needed` knows about on this side; saying the rate without restating the
       count keeps one definition of it rather than two. */
    const rest = row.available_amount === null ? null : Math.max(0, amount - row.available_amount);
    return kind === "yearly"
      ? t("budgets.detail.why.yearly", {
          balance: formatEur(row.available_amount, "row"),
          amount: formatEur(amount, "row"),
          date: monthAndYear(row.target_date),
        })
      : t("budgets.detail.why.byDate", {
          balance: formatEur(row.available_amount, "row"),
          amount: formatEur(amount, "row"),
          rest: formatEur(rest, "row"),
          perMonth: formatEur(row.target_needed, "row"),
        });
  }
}

/** One row of the left-hand column, whichever of the two kinds it came from. */
interface Entry {
  key: string;
  on: string;
  label: string;
  amount: number | null;
  kind: "booked" | "moved" | "planned";
}

/**
 * ONE TIMELINE, TWO KINDS, and her ruling is the whole of the design.
 *
 * *"Een uitgave en een verplaatsing zijn allebei een antwoord daarop. Ze horen in dezelfde kolom,
 * op tijdvolgorde door elkaar, niet in twee stapeltjes. Dat de kolom drie soorten draagt is geen
 * bezwaar zolang het één tijdlijn is — het wordt er pas een als je drie lijstjes onder elkaar
 * zet."*
 *
 * NEWEST FIRST, which is the order the transactions already arrive in and the order a reader
 * opening a detail expects: what happened most recently, first.
 *
 * THE SENTENCE IS BUILT HERE AND TRANSLATED THERE. Her example row reads
 * `€ 40 uit Boodschappen · "vakantie komt eraan"`, and the two variable parts — where it came from
 * and what the reader wrote — are the only things this function knows. The date is NOT in it: her
 * sketch has no date column and ours does, so repeating it would put the same fact twice on one
 * row.
 */
function timeline(
  booked: {
    id: string;
    booking_date: string;
    counterparty_name?: string | null;
    description?: string | null;
    amount: number;
  }[],
  moved: EnvelopeMovement[],
  planned: PlannedCharge[],
  t: (key: string, vars?: Record<string, string | number>) => string,
  label: (move: EnvelopeMovement) => string,
): Entry[] {
  const entries: Entry[] = booked.map((tx) => ({
    key: `tx_${tx.id}`,
    on: tx.booking_date,
    label: tx.counterparty_name ?? tx.description ?? "",
    amount: tx.amount,
    kind: "booked",
  }));
  for (const [index, move] of moved.entries()) {
    entries.push({
      // Postings carry no id on the wire — the row is identified by what it is, and two moves on
      // one day between the same pair are still two rows.
      key: `mv_${move.on}_${index}`,
      on: move.on,
      label: label(move),
      amount: move.amount,
      kind: "moved",
    });
  }
  for (const [index, charge] of planned.entries()) {
    entries.push({
      key: `pl_${charge.on}_${index}`,
      on: charge.on,
      label: t("budgets.detail.plannedRow", { name: charge.name }),
      /* NEGATIVE, because it is money about to LEAVE. The detector keeps its figures positive
         (they are costs), and this column reads a sign the way the transactions beside it do.
         A charge with no euro price stays null, a dash (#1581): `-null` is 0, printed €0.00. */
      amount: charge.amount === null ? null : -charge.amount,
      kind: "planned",
    });
  }
  return entries.sort((a, b) => (a.on < b.on ? 1 : a.on > b.on ? -1 : 0));
}

/**
 * Her row, in up to two clauses: `€ 40 uit Boodschappen · “vakantie komt eraan”`.
 *
 * THE SIGN CHOOSES THE VERB and the counterpart is the same field either way — money arriving came
 * FROM an envelope, money leaving went TO one. With no counterpart the other side is Ready to
 * assign, which is what an allocation or an adjustment is by definition.
 *
 * THE AMOUNT APPEARS TWICE ON THE ROW, here and in the figure column, and that is hers: her sketch
 * reads `18 aug · € 40 uit Boodschappen · “vakantie komt eraan”` beside `+ € 40`. The sentence has
 * to stand on its own, and a row that said only "uit Boodschappen" would not.
 */
function movementLabel(
  move: EnvelopeMovement,
  words: { where: string; t: (key: string, vars?: Record<string, string | number>) => string },
): string {
  const { where, t } = words;
  /* THE FORMATTER IS CALLED INSIDE `t(...)` RATHER THAN HOISTED INTO A SHARED `vars`, and
     `check-amount-tabular.mjs` is why: an amount handed to a translation function lands in a
     sentence and is exempt from the digit-width rule, but the gate reads that syntactically.
     Through an object it sees an unprotected figure and says so — correctly, since it cannot know
     where that object goes. */
  const size = move.amount === null ? null : Math.abs(move.amount);
  const head =
    move.amount === null || move.amount >= 0
      ? t("budgets.detail.movedIn", { amount: formatEur(size, "row"), where })
      : t("budgets.detail.movedOut", { amount: formatEur(size, "row"), where });
  const note = move.notes?.trim();
  return note ? `${head} · ${t("budgets.detail.movedNote", { note })}` : head;
}

/**
 * The server's months as the sparkline takes them, and the lowest and highest for the caption.
 *
 * A WITHHELD MONTH IS NaN, AND NaN BREAKS THE LINE. Left out, the sparkline would join the months
 * either side of it — one missing month is narrower than twice the series' own cadence, so no gap
 * is read there — and as zero it would be a month in which nothing was spent. `measuredExtent`
 * reads the caption off the measured months only. Null below two measured months: one value is
 * not a trend.
 */
function trendOf(months: EnvelopeTrendMonth[]) {
  const points = months.map((month) => ({
    date: `${month.month_key}-01`,
    value: month.spent_amount ?? Number.NaN,
  }));
  const extent = measuredExtent(points.map((point) => point.value));
  const first = months[0];
  const last = months[months.length - 1];
  if (!extent || !first || !last) return null;
  if (points.filter((point) => Number.isFinite(point.value)).length < 2) return null;
  return { points, extent, from: first.month_key, to: last.month_key };
}

/** First and last day of the month, as the transactions filter wants them. */
function monthBounds(monthKey: string): [string, string] {
  const year = Number(monthKey.slice(0, 4));
  const month = Number(monthKey.slice(5, 7));
  const last = new Date(year, month, 0).getDate();
  return [`${monthKey}-01`, `${monthKey}-${String(last).padStart(2, "0")}`];
}

function dayAndMonth(iso: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { day: "2-digit", month: "short" }).format(
    new Date(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10))),
  );
}

function monthAndYear(iso: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "short", year: "numeric" }).format(
    new Date(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, 1),
  );
}

/** The month on screen, long, in the reader's language - "september" in her line. */
function thisMonthName(monthKey: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 1, 1),
  );
}

function nextMonthName(monthKey: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)), 1),
  );
}
