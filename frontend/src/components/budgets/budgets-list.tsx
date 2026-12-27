"use client";

import { Fragment, useMemo, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

import { BudgetsAdd } from "@/components/budgets/budgets-add";
import { BudgetsAutoAssign } from "@/components/budgets/budgets-auto-assign";
import { BudgetsEnvelopeDetail } from "@/components/budgets/budgets-envelope-detail";
import { ErrorState } from "@/components/dashboard/error-state";
import { ExplainableAmount } from "@/components/dashboard/figure-explain";
import { NOT_MEASURED, cn, formatEur, measuredInk } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { sumAmounts } from "@/lib/money";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import {
  useBudgetEnvelopes,
  useCategories,
  useCategoryName,
  useUpdateCategory,
} from "@/hooks/use-api";
import { byReaderOrder } from "@/lib/category-order";
import { useT } from "@/lib/i18n/context";
import { HelpLink } from "@/components/help/help-link";
import type { BudgetEnvelopeBoard } from "@/lib/types";

type Row = BudgetEnvelopeBoard["items"][number];
type Filter = "all" | "red" | "belowTarget" | "withBalance";

/** Her columns, measured: `20px - envelope 2.2fr - budgeted - spent - available - target 1.2fr`. */
const COLUMNS = "20px minmax(0,2.2fr) 100px 100px 110px minmax(150px,1.2fr) 20px";

/**
 * *Enveloppen* - the designer's section 6, the list the whole screen exists to act on.
 *
 * WHAT REPLACED WHAT. Until this landed the bottom of the page was the old Settings board: a flat
 * table with an Opening column and a Status column she explicitly removes ("Geen statuskolom: rood
 * is het rode getal, op is EUR 0 in gedempte inkt"), under a card that repeated Ready to assign and
 * the three totals standing ten pixels above it. One screen said the same figures twice, in two
 * different designs.
 *
 * GROUPS ARE THE CATEGORY'S PARENT, one level deep, which is all `parent_id` allows and exactly
 * what her spec asks for. The board resolves the group's name so this does not have to hold the
 * category tree as a second answer about one screen; the tree is read for one thing only, where
 * each group's head stands in the reader's order (#2058).
 *
 * AN ENVELOPE WITH NO GROUP SITS UNDER *WITHOUT A GROUP*, and that is hers as of 11 September
 * 2026. Her drawing has no ungrouped case — every envelope in her fixture sits in one of four
 * groups — so this was filed as a question and answered with a rest bin, in the construction the
 * screen already had: *"Zonder envelop is het blok voor transacties die nergens bij horen.
 * Dezelfde constructie, dezelfde eerlijkheid — de restbak noemt wat er ontbreekt in plaats van te
 * doen alsof het een groep is."*
 *
 * IT IS AN ORDINARY GROUP ROW WITH FOUR DIFFERENCES, all four hers:
 *   · it is ALWAYS LAST, after the groups the reader ranked — "een restbak wint nooit van een
 *     echte groep"
 *   · it cannot be moved or renamed, because it is not a category and there is nothing to rename
 *   · it disappears the moment it is empty
 *   · it collapses, and that is the answer to a board with sixty ungrouped envelopes: one row the
 *     reader opens if they want it
 *
 * THIS WITHDREW HER OWN V7 of 9 September — no heading, loose rows at the top. Her reason for
 * withdrawing it is the measurement we sent with the question: *"bij zestig ouderloze enveloppen
 * zet bovenaan, zonder kop de rommeligste toestand op de meest zichtbare plek, zonder iets om op
 * te klikken. Een categorie zonder ouder is geen fout, en een stapel zonder kop is niet dicht te
 * klappen."*
 *
 * HER AMOUNTS ARE 14px AND THE LADDER HAS NO 14. Her section 6 sets the row's figures at 14/500
 * and a group's subtotals at 14/600, and R23's rungs go 13 then 17. Her own order of precedence
 * settles it -- "tokens.css wint op kleur, maat en tijden, altijd" -- so the figures sit on 13,
 * the rung the row's name already uses. What then separates a subtotal from a figure is the WEIGHT,
 * which is her R14 for exactly this case: two roles landing on one size, and the weight is the way
 * out.
 *
 * FILTERING HIDES ROWS AND A GROUP WITH NO VISIBLE ROW DISAPPEARS - hers. The group's count and its
 * subtotals keep describing the whole group rather than what survived the filter: a heading that
 * moved with the chips would report a different household every time one was pressed, and its
 * subtotal would disagree with the foot for the same envelopes.
 */
export function BudgetsList({ monthKey }: { monthKey: string }) {
  const t = useT();
  const catName = useCategoryName();
  const board = useBudgetEnvelopes(monthKey);
  const [filter, setFilter] = useState<Filter>("all");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  /* ONE ROW OPEN AT A TIME -- hers. Two detail panels on one list is two places a reader could be
     editing the same kind of thing, and neither is the one they are looking at. */
  const [openRow, setOpenRow] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const bringBack = useUpdateCategory();
  const hidden = board.data?.hidden ?? [];
  /* HER §8. The band above the column head appears the moment one box is ticked, and it runs the
     same five actions the menu does -- over the selection instead of over the month. */
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const items = useMemo(() => board.data?.items ?? [], [board.data]);
  const base = board.data?.base_currency ?? getBaseCurrency();
  const restBin = t("budgets.list.noGroup");
  /* THE GROUPS STAND WHERE THEIR HEADS STAND in Settings → Categories (#2058): the place of each
     category in the reader's order, which is the one that screen draws its heads in. */
  const categories = useCategories();
  const place = useMemo(
    () => new Map([...(categories.data ?? [])].sort(byReaderOrder).map((cat, at) => [cat.id, at])),
    [categories.data],
  );
  const groups = useMemo(
    () => group(items, filter, catName, restBin, base, place),
    [items, filter, catName, restBin, base, place],
  );
  const visibleCount = groups.reduce((n, g) => n + g.rows.length, 0);

  const totals = useMemo(() => figuresOf(items, base), [items, base]);
  /* NEVER A WITHHELD PANEL BESIDE A PRINTED SUM. The board withholds `total_spent` board-wide when
     a currency anywhere in the month has no rate, while every row may keep its figure; the foot then
     prints the rows' sum and opens nothing, rather than a panel saying it cannot be converted. */
  const spentTrace =
    board.data?.total_spent === null ? null : (board.data?.total_spent_trace ?? null);

  return (
    <section>
      <div className="mb-[14px] flex flex-wrap items-start justify-between gap-[12px]">
        {/* HER §6 OF 12 SEPTEMBER: "kop op één lijn met twee besturingen". The filter chips used
            to hang under this title; they are the card's first row now, below. */}
        {/* THE HELP MARK RIDES THIS TITLE since 12 September 2026. It was a paragraph under the
            page head; the owner struck the sub-text there, and a route into
            `budgets-and-envelopes` still has to exist on this screen (#489). Beside the board's
            own name is the closest the screen gets to the question the page answers. */}
        <h2 className="flex items-baseline gap-[10px] font-serif text-[23px] leading-none text-text-primary">
          {t("budgets.list.title")}
          <HelpLink page="budgets-and-envelopes" />
        </h2>
        {/* HER §6 HEADER, RIGHT: `+ Envelope ▾ · Auto-assign ▾`. It was three buttons until
            11 September 2026, when she put `+ Group` UNDER the first one — "+ Groep onder
            + Envelop ▾" — so the row is two controls and the second of them is the one the
            selection band shares. */}
        <div className="flex flex-wrap items-center gap-[10px]">
          <BudgetsAdd monthKey={monthKey} />
          <BudgetsAutoAssign monthKey={monthKey} />
        </div>
      </div>

      <div className="overflow-hidden rounded-[14px] border border-border bg-[color:rgb(var(--c-card-bg))]">
        {/* HER §6, THE CHIPS BAR, spelled out on 12 September: the first row INSIDE the card
            border, above the column headings.
              · no ground of its own — the card's `--c-bg-surface` runs straight through it, so
                the bar is a row rather than a panel
              · nothing above it: "de kaartrand is de bovenkant". One hairline BELOW, and the
                card's own radius clips the bar's corners, which is why it is inside `overflow-hidden`
              · padding 11px 22px 11px 16px — the same 16px left indent as every row under it, so
                the first chip stands on the line of the checkboxes
              · NOT sticky: "Het is een stand, geen besturing die je onderweg nodig hebt."
            It sits above the selection band deliberately: the band is a mode the reader entered,
            and a mode belongs under the thing it is a mode OF. */}
        <div className="flex flex-wrap gap-[5px] py-[11px] pl-[16px] pr-[22px]">
          {(["all", "red", "belowTarget", "withBalance"] as const).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setFilter(key)}
              aria-pressed={filter === key}
              className={cn(
                /* 11.5, NOT HER 11 — and her own order of precedence is what settles it:
                   "tokens.css wint op kleur, maat en tijden, altijd". R23's ladder has no 11, and
                   her rounding table (rank 1, and older than this drawing) maps 11 -> 11.5. The
                   same thing happened to her §6 row figures at 14px, which sit on 13 for the same
                   reason. Half a pixel, and the alternative is a ninth size that arrives
                   invisibly — which is the sentence `check-type-ladder.mjs` opens with. */
                "rounded-pill px-[11px] py-[5px] text-[11.5px] font-medium transition-colors",
                filter === key
                  ? "bg-text-primary text-bg-surface"
                  : "border border-border text-text-secondary hover:border-border-strong hover:text-text-primary",
              )}
            >
              {t(`budgets.list.filter.${key}`)}
            </button>
          ))}
        </div>
        {selected.size > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-[12px] border-b border-border-soft bg-bg-elevated px-[16px] py-[9px]">
            <span className="text-[11.5px] text-text-secondary">
              {t("budgets.auto.selected", { count: selected.size })}
            </span>
            <div className="flex items-center gap-[12px]">
              <BudgetsAutoAssign
                monthKey={monthKey}
                selection={[...selected]}
                onDone={() => setSelected(new Set())}
              />
              <button
                type="button"
                className="text-[11.5px] text-text-secondary underline-offset-2 hover:text-text-primary hover:underline"
                onClick={() => setSelected(new Set())}
              >
                {t("budgets.auto.clear")}
              </button>
            </div>
          </div>
        )}
        <div
          className="label-micro grid items-center gap-[14px] border-t border-border-soft px-[16px] py-[10px] pr-[22px]"
          style={{ gridTemplateColumns: COLUMNS }}
        >
          <span />
          <span>{t("budgets.list.envelope")}</span>
          <span className="text-right">{t("settingsEnvelopes.budgeted")}</span>
          <span className="text-right">{t("settingsEnvelopes.spent")}</span>
          <span className="text-right">{t("settingsEnvelopes.available")}</span>
          <span className="text-right">{t("settingsEnvelopes.target")}</span>
          <span />
        </div>

        {board.isLoading ? (
          <p className="border-t border-border-soft px-[16px] py-[18px] text-[13px] text-text-muted">
            {t("settingsEnvelopes.loadingEnvelopes")}
          </p>
        ) : board.isError && items.length === 0 ? (
          /* A READ THAT FAILED IS NOT AN EMPTY BOARD (#1787): it said "No envelopes yet." to a
             reader whose envelopes the server had simply not sent. */
          <ErrorState
            onRetry={() => void board.refetch()}
            className="border-t border-border-soft px-[16px] py-[18px]"
          />
        ) : items.length === 0 ? (
          <p className="border-t border-border-soft px-[16px] py-[18px] text-[13px] text-text-muted">
            {t("settingsEnvelopes.noEnvelopes")}
          </p>
        ) : visibleCount === 0 ? (
          <p className="border-t border-border-soft px-[16px] py-[18px] text-[13px] text-text-muted">
            {t("budgets.list.noneMatch")}
          </p>
        ) : (
          groups.map((g) => (
            <div key={g.key}>
              <div
                data-group-row
                className="grid items-center gap-[14px] border-t border-border-soft bg-bg-elevated px-[16px] py-[9px] pr-[22px]"
                style={{ gridTemplateColumns: COLUMNS }}
              >
                <button
                  type="button"
                  aria-label={t("budgets.list.toggleGroup")}
                  aria-expanded={!collapsed[g.key]}
                  onClick={() => setCollapsed((prev) => ({ ...prev, [g.key]: !prev[g.key] }))}
                  className="grid h-[20px] w-[20px] place-items-center text-text-secondary"
                >
                  <ChevronRight
                    size={13}
                    strokeWidth={1.6}
                    className={cn(
                      "transition-transform duration-[var(--t-tik)]",
                      !collapsed[g.key] && "rotate-90",
                    )}
                    aria-hidden
                  />
                </button>
                <div className="flex min-w-0 items-baseline gap-[8px]">
                  <span className="truncate text-[13px] font-semibold text-text-primary">
                    {g.name}
                  </span>
                  <span className="whitespace-nowrap text-[10.5px] text-text-muted">
                    {t("budgets.kicker.envelopes", { count: g.total })}
                  </span>
                </div>
                <span className="num text-right text-[13px] text-text-primary">
                  {formatEur(g.budgeted, "row")}
                </span>
                <span className="num text-right text-[13px] text-text-primary">
                  {formatEur(g.spent, "row")}
                </span>
                <span className="num text-right text-[13px] text-text-primary">
                  {formatEur(g.available, "row")}
                </span>
                <span className="text-right text-[11.5px] text-text-muted">
                  {g.needed > 0.005
                    ? t("budgets.list.needed", { amount: formatEur(g.needed, "row") })
                    : ""}
                </span>
                <span />
              </div>
              {!collapsed[g.key] &&
                g.rows.map((row) => (
                  <EnvelopeRow
                    key={row.envelope_id}
                    row={row}
                    name={catName(row.category_id, row.category_name)}
                    monthKey={monthKey}
                    selected={selected.has(row.category_id)}
                    onSelect={() =>
                      setSelected((prev) => {
                        const next = new Set(prev);
                        if (next.has(row.category_id)) next.delete(row.category_id);
                        else next.add(row.category_id);
                        return next;
                      })
                    }
                    open={openRow === row.envelope_id}
                    onToggle={() =>
                      setOpenRow((prev) => (prev === row.envelope_id ? null : row.envelope_id))
                    }
                  />
                ))}
            </div>
          ))
        )}

        {/* PUT ASIDE, UNDER A LINE OF THEIR OWN (her V5). They are in none of the figures above --
          no row exists for them this month -- and the sentence says so rather than leaving a
          reader to wonder why a total moved. The balance each one kept is on the row, because
          hiding writes nothing: it only stops new rows being made. */}
        {hidden.length > 0 && (
          <div className="border-t border-border-soft px-[16px] py-[10px]">
            <div className="flex flex-wrap items-baseline gap-[10px]">
              <button
                type="button"
                className="text-[11.5px] text-text-secondary underline-offset-2 hover:text-text-primary hover:underline"
                onClick={() => setShowHidden((v) => !v)}
              >
                {showHidden
                  ? t("budgets.hidden.hide")
                  : t("budgets.hidden.show", { count: hidden.length })}
              </button>
              <span className="text-[10.5px] text-text-muted">{t("budgets.hidden.said")}</span>
            </div>
            {showHidden &&
              hidden.map((row) => (
                <div
                  key={row.category_id}
                  className="mt-[8px] flex flex-wrap items-center justify-between gap-[12px]"
                >
                  <span className="text-[13px] text-text-muted">
                    {catName(row.category_id, row.category_name)}
                  </span>
                  <div className="flex items-center gap-[14px]">
                    <span className="num text-[13px] text-text-muted">
                      {formatEur(row.balance, "row")}
                    </span>
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={bringBack.isPending}
                      onClick={() =>
                        void bringBack.mutateAsync({
                          id: row.category_id,
                          body: { is_hidden_from_budgets: false },
                        })
                      }
                    >
                      {t("budgets.hidden.bringBack")}
                    </button>
                  </div>
                </div>
              ))}
          </div>
        )}

        {/* HER FOOT, ON TINT: how many envelopes, the sums, and what they still need. */}
        <div
          className="grid items-center gap-[14px] border-t border-border bg-bg-tint px-[16px] py-[11px] pr-[22px]"
          style={{ gridTemplateColumns: COLUMNS }}
        >
          <span />
          <span className="text-[11.5px] text-text-secondary">
            {t("budgets.kicker.envelopes", { count: items.length })}
          </span>
          <span className="num text-right text-[13px] text-text-primary">
            {formatEur(totals.budgeted, "row")}
          </span>
          <ExplainableAmount
            trace={spentTrace}
            figure={spentTrace ? "budget_spent.v1" : undefined}
            formatted={formatEur(totals.spent, "row")}
            label={t("figures.explain", { name: t("settingsEnvelopes.spent") })}
            panelId="budgets-foot-spent"
            className="num text-right text-[13px] text-text-primary"
          />
          <span className="num text-right text-[13px] text-text-primary">
            {formatEur(totals.available, "row")}
          </span>
          <span className="text-right text-[11.5px] text-text-secondary">
            {totals.needed > 0.005
              ? t("budgets.list.needed", { amount: formatEur(totals.needed, "row") })
              : ""}
          </span>
          <span />
        </div>
      </div>
    </section>
  );
}

/**
 * One envelope.
 *
 * NO STATUS COLUMN, HERS, AND IT IS NOT AN OMISSION: "rood is het rode getal, op is EUR 0 in
 * gedempte inkt". The state is carried by the ink of the figure that has it, so a column repeating
 * that fact in a word would be the screen saying it twice.
 */
function EnvelopeRow({
  row,
  name,
  monthKey,
  selected,
  onSelect,
  open,
  onToggle,
}: {
  row: Row;
  name: string;
  monthKey: string;
  selected: boolean;
  onSelect: () => void;
  open: boolean;
  onToggle: () => void;
}) {
  const t = useT();
  const over = row.available_amount !== null && row.available_amount < -0.005;
  /** "Op" - spent to exactly nothing. Half a cent is the floor, because amounts are floats. */
  const empty =
    !over &&
    row.available_amount !== null &&
    Math.abs(row.available_amount) < 0.005 &&
    row.spent_amount !== null &&
    row.spent_amount > 0.005;
  const ceiling =
    sumAmounts([row.budgeted_amount, row.opening_balance], getBaseCurrency()) ?? Number.NaN;
  /* THE SEGMENTS OF THE SUBLINE, in her order: what was carried in, what is still coming, what
     came back. Each only when it is a fact — never "from August EUR 0" (her V6), never "EUR 0
     planned", never "EUR 0 back". */
  const sublineSegments: { key: string; node: ReactNode }[] = [];
  if (row.opening_balance !== null && row.opening_balance > 0.005) {
    sublineSegments.push({
      key: "carried",
      node: (
        <span className="whitespace-nowrap">
          {t("budgets.gauge.carriedFrom", {
            amount: formatEur(row.opening_balance, "row"),
            month: previousMonthName(row.month_key),
          })}
        </span>
      ),
    });
  }
  /* WHAT IS STILL COMING — her §6 subline. IT IS NOT SUBTRACTED FROM ANYTHING: the money has not
     left the account, so `available_amount` may not know about it — spending it here and again when
     it books would be the same euro twice. WARN INK ONLY WHEN IT DOES NOT FIT, because a payment an
     envelope can cover is not news. A CHARGE WITH NO EURO PRICE MAKES THE SUM A PART (#1781): the
     figure is then the not-measured dash, and the segment stands even when that charge is the only
     one. The part alone past what is available still does not fit, so the ink reads it. */
  if (row.planned_amount > 0.005 || row.planned_unmeasured) {
    sublineSegments.push({
      key: "planned",
      node: (
        <span
          className={cn(
            "whitespace-nowrap",
            row.available_amount !== null && row.planned_amount > row.available_amount + 0.005
              ? "text-warn"
              : undefined,
          )}
        >
          {t("budgets.list.planned", {
            amount: formatEur(row.planned_unmeasured ? null : row.planned_amount, "row"),
          })}
        </span>
      ),
    });
  }
  /* WHAT CAME BACK — her third segment (20 September 2026, #1236), last, only in a month that has
     one. Spent is net, so the figure two columns over is already lower than the outflows; this is
     the sentence that says why. No colour: a fact about the month, not a warning. A sum, rounded
     like the two beside it — not a count. One it could not convert is a dash, never 0 (#1957). */
  if (row.refunded_amount === null || row.refunded_amount > 0.005) {
    sublineSegments.push({
      key: "refunded",
      node: (
        <span className="whitespace-nowrap">
          {t("budgets.list.refunded", { amount: formatEur(row.refunded_amount, "row") })}
        </span>
      ),
    });
  }
  /* NEVER BELOW ZERO. Spent is net since her ruling of 20 September 2026 (#1236): more back than
     out reads as a negative figure, and a meter has no width for that — it stands at 0. */
  const fill =
    row.spent_amount === null || Number.isNaN(ceiling)
      ? null
      : ceiling > 0.005
        ? Math.max(0, Math.min(100, (row.spent_amount / ceiling) * 100))
        : 0;

  return (
    <>
      <div
        /* The hook `e2e/budgets-overflow.spec.ts` counts. It measures that nothing on this page is
           clipped out of reach, and it has to know the list actually rendered before it believes a
           clean result — an absent list is not a list with nothing clipped in it. */
        data-envelope-row
        role="button"
        tabIndex={0}
        aria-expanded={open}
        aria-label={t("budgets.detail.toggleRow", { name })}
        onClick={onToggle}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onToggle();
          }
        }}
        className="row-interactive grid cursor-pointer items-center gap-[14px] border-t border-border-soft px-[16px] py-[10px] pr-[22px] text-left"
        style={{ gridTemplateColumns: COLUMNS }}
      >
        {/* THE WHOLE OF HER §8 INSTRUCTION: "klik op het vakje opent de rij niet — die
            stopPropagation is de hele opdracht". Ticking a box and opening the detail are two
            different intentions, and one swallowing the other is the defect. */}
        <input
          type="checkbox"
          checked={selected}
          aria-label={t("budgets.auto.select", { name })}
          onClick={(e) => e.stopPropagation()}
          onChange={(e) => {
            e.stopPropagation();
            onSelect();
          }}
          className="h-[14px] w-[14px]"
        />
        <div className="min-w-0">
          <div className="flex items-baseline gap-[8px]">
            <span className="truncate text-[13px] text-text-primary">{name}</span>
            {/* THE SUBLINE — her §6, and her answer of 20 September 2026: the segments stand with a
              muted `·` between two that are both there (never first, never last, never with one),
              5px on each side of it. The 8px that used to separate them was the whole separator;
              the sign does that work now, so the space shrinks. Same 10.5px and ink as the segments. */}
            {sublineSegments.length > 0 && (
              <span className="flex min-w-0 items-baseline gap-[5px] text-[10.5px] text-text-muted">
                {sublineSegments.map((segment, index) => (
                  <Fragment key={segment.key}>
                    {index > 0 && <span aria-hidden>·</span>}
                    {segment.node}
                  </Fragment>
                ))}
              </span>
            )}
          </div>
          {fill !== null && (
            <div className="mt-[7px] flex h-[3px] max-w-[160px] overflow-hidden rounded-[2px] bg-bg-elevated">
              <span
                className={cn("rounded-[2px]", over ? "bg-expense" : "bg-text-secondary")}
                style={{ width: `${fill.toFixed(1)}%` }}
                aria-hidden
              />
            </div>
          )}
        </div>
        <span className="num text-right text-[13px] text-text-primary">
          {formatEur(row.budgeted_amount, "row")}
        </span>
        {/* THE SIGN IN THE ORDINARY INK. Net spent below zero — more back than out — prints its
          minus in the display ink like any other figure, never in the expense ink: red is pinned
          to `available < 0` (R11). A net zero with movements is a zero and reads muted (§6). */}
        <span
          className={cn(
            "num text-right text-[13px]",
            row.spent_amount !== null && Math.abs(row.spent_amount) > 0.005
              ? "text-text-primary"
              : "text-text-muted",
          )}
        >
          {formatEur(row.spent_amount, "row")}
        </span>
        <span
          className={cn(
            "num text-right text-[13px]",
            measuredInk(
              row.available_amount,
              over ? "text-expense-text" : empty ? "text-text-muted" : "text-text-primary",
            ),
          )}
        >
          {formatEur(row.available_amount, "row")}
        </span>
        <TargetCell row={row} />
        <ChevronRight
          size={13}
          strokeWidth={1.6}
          className={cn(
            "text-text-muted transition-transform duration-[var(--t-tik)]",
            open && "rotate-90",
          )}
          aria-hidden
        />
      </div>
      {open && <BudgetsEnvelopeDetail row={row} name={name} monthKey={monthKey} />}
    </>
  );
}

/**
 * The target column: one line saying what the target IS, and a second only when there is news.
 *
 * "GEHAALD STAAT ER NIET" - hers, and it is the rule the whole cell is shaped by. A met monthly
 * target says nothing at all, because a second line under every row is a column of noise and the
 * reader is looking for the ones that are behind.
 *
 * WHAT COUNTS AS NEWS DIFFERS BY KIND, which is the same point `target_needed` makes on the server:
 * a `monthly`, `refill`, `weekly`, `weeklyRefill` or `yearlySetAside` target is behind or it is
 * silent; a `byDate` or `yearly` one is always saving toward something, so it reports the monthly
 * rate it is on; a `balance` target has no month to be behind in and reports how far along it is
 * instead.
 */
function TargetCell({ row }: { row: Row }) {
  const t = useT();
  const kind = row.target_type;
  const amount = row.target_amount;
  if (kind === null || amount === null) {
    return (
      <span className="num text-right text-[13px] font-normal text-text-secondary">
        {formatEur(null, "row")}
      </span>
    );
  }
  const money = formatEur(amount, "row");
  const due = row.target_date ? monthAndYear(row.target_date) : "";
  const line =
    kind === "monthly"
      ? t("budgets.target.monthly", { amount: money })
      : kind === "refill"
        ? t("budgets.target.refill", { amount: money })
        : kind === "weekly"
          ? t("budgets.target.weekly", { amount: money })
          : kind === "byDate"
            ? t("budgets.target.byDate", { amount: money, date: due })
            : kind === "yearly"
              ? t("budgets.target.yearly", { amount: money, date: due })
              : kind === "weeklyRefill"
                ? t("budgets.target.weeklyRefill", { amount: money })
                : kind === "yearlySetAside"
                  ? t("budgets.target.yearlySetAside", { amount: money })
                  : t("budgets.target.balance", { amount: money });

  const second = news();

  return (
    <div className="min-w-0 text-right">
      <div className="num whitespace-nowrap text-[13px] font-normal text-text-secondary">
        {line}
      </div>
      {second && (
        <div className={cn("mt-[2px] whitespace-nowrap text-[10.5px]", second.tone)}>
          {second.text}
        </div>
      )}
    </div>
  );

  function news(): { text: string; tone: string } | null {
    if (kind === "balance") {
      if (row.available_amount === null) return { text: NOT_MEASURED, tone: "text-text-muted" };
      const reached =
        amount !== null && amount > 0.005 ? Math.round((row.available_amount / amount) * 100) : 0;
      return {
        text: t("budgets.target.reached", { percent: reached }),
        tone: "text-text-secondary",
      };
    }
    if (row.target_needed === null) return { text: NOT_MEASURED, tone: "text-text-muted" };
    if (kind === "byDate" || kind === "yearly") {
      if (!row.target_date) return null;
      return {
        text: t("budgets.target.onTrack", { amount: formatEur(row.target_needed, "row") }),
        tone: "text-income-text",
      };
    }
    if (row.target_needed <= 0.005) return null;
    return {
      text: t("budgets.target.stillNeeded", { amount: formatEur(row.target_needed, "row") }),
      tone: "text-warn",
    };
  }
}

interface Group {
  key: string;
  name: string;
  /** The group's name as stored, which the order falls back on as the server's does. */
  storedName: string;
  /** The one bucket that is not a category: the envelopes with no group. Sorts last, always. */
  isRestBin: boolean;
  /** How many envelopes the group HAS, before any filter. */
  total: number;
  rows: Row[];
  budgeted: number;
  spent: number;
  available: number;
  needed: number;
}

/**
 * ONE WITHHELD ROW WITHHOLDS THE SUM (#1581): a row whose spend could not be converted arrives
 * with its derived figures as null, and the foot and the group heads print the dash (NaN) rather
 * than the other rows as the whole; a withheld need leaves the "needed" line out. Added in minor
 * units of the base the board names (#1850).
 */
function figuresOf(
  rows: readonly Row[],
  base: string,
): Pick<Group, "budgeted" | "spent" | "available" | "needed"> {
  const sum = (pick: (row: Row) => number | null) => sumAmounts(rows.map(pick), base) ?? Number.NaN;
  return {
    budgeted: sum((r) => r.budgeted_amount),
    spent: sum((r) => r.spent_amount),
    available: sum((r) => r.available_amount),
    needed: sum((r) => r.target_needed),
  };
}

/** Her four filters, and each is one question about one row: is it red, is it behind, has it money. */
function matches(row: Row, filter: Filter): boolean {
  if (filter === "red") return row.available_amount !== null && row.available_amount < -0.005;
  if (filter === "belowTarget") return row.target_needed !== null && row.target_needed > 0.005;
  if (filter === "withBalance")
    return row.available_amount !== null && row.available_amount > 0.005;
  return true;
}

function group(
  items: Row[],
  filter: Filter,
  name: (id: string, fallback: string) => string,
  restBin: string,
  base: string,
  place: ReadonlyMap<string, number>,
): Group[] {
  const byKey = new Map<string, Group>();
  const members = new Map<string, Row[]>();
  for (const row of items) {
    const key = row.parent_id ?? "";
    let bucket = byKey.get(key);
    if (!bucket) {
      bucket = {
        key: key || "ungrouped",
        name: row.parent_id ? name(row.parent_id, row.parent_name ?? row.parent_id) : restBin,
        storedName: row.parent_name ?? row.parent_id ?? "",
        isRestBin: !row.parent_id,
        total: 0,
        rows: [],
        budgeted: 0,
        spent: 0,
        available: 0,
        needed: 0,
      };
      byKey.set(key, bucket);
      members.set(key, []);
    }
    bucket.total += 1;
    members.get(key)!.push(row);
    if (matches(row, filter)) bucket.rows.push(row);
  }
  // A withheld row withholds the group's figures too, as it does the foot's (#1581).
  for (const [key, bucket] of byKey) Object.assign(bucket, figuresOf(members.get(key)!, base));
  /* THE REST BIN LAST, hers. The filter above is also her third difference: a group with nothing
     left in it is not drawn, and for this one that is "hij verdwijnt zodra hij leeg is" — the same
     line that hides a real group whose rows a filter took away. A head the categories do not hold
     yet (still loading) follows the ones they do, by the stored name `byReaderOrder` reads too. */
  return [...byKey.values()]
    .filter((g) => g.rows.length > 0)
    .sort((a, b) => {
      if (a.isRestBin !== b.isRestBin) return a.isRestBin ? 1 : -1;
      const x = place.get(a.key) ?? Number.POSITIVE_INFINITY;
      const y = place.get(b.key) ?? Number.POSITIVE_INFINITY;
      if (x !== y) return x - y;
      return a.storedName < b.storedName ? -1 : a.storedName > b.storedName ? 1 : 0;
    });
}

function previousMonthName(monthKey: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(
    new Date(Number(monthKey.slice(0, 4)), Number(monthKey.slice(5, 7)) - 2, 1),
  );
}

function monthAndYear(isoDate: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "short", year: "numeric" }).format(
    new Date(Number(isoDate.slice(0, 4)), Number(isoDate.slice(5, 7)) - 1, 1),
  );
}
