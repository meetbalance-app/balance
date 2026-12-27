"use client";

import { useMemo, useState } from "react";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  useAdjustEnvelopeBudget,
  useAllocateEnvelopeBudget,
  useBudgetEnvelopes,
  useCategories,
  useCategoryName,
  useMoveEnvelopeBudget,
} from "@/hooks/use-api";
import { CategoryPickerButton, FIELD_TRIGGER } from "@/components/dashboard/category-picker";
import { cn, currencyAffix, formatEur } from "@/lib/utils";
import { useWorksThrough } from "@/components/budgets/budgets-works-through";
import { refusalKey } from "@/components/budgets/budgets-refusal";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

/** Her three verbs, and the order she wrote them in. */
type What = "assign" | "takeBack" | "moveTo";

/**
 * *Toewijsbalk* — her §5: one card, one line, `Envelop ▾ · Wat ▾ · Bedrag · Notitie · Toepassen`.
 *
 * THE VERB CARRIES THE SIGN, which is the whole difference between this and the board it replaces.
 * That board offered `Allocate (+)` / `Adjust (+/-)` / `Move (→)` and asked the reader to type the
 * minus themselves — so "take €40 back out of Clothing" was an adjustment of minus forty, and a
 * mistyped sign silently did the opposite of what was meant. Her three verbs each name a direction,
 * the amount is always a positive number, and there is no sign to get wrong. `Terughalen` is still
 * an `adjust` posting underneath; the reader never sees one.
 *
 * R14, AND IT IS A REAL UNDO RATHER THAN A RECEIPT. Every one of the three has an exact inverse —
 * an assign is undone by an adjustment of the same size the other way, a move by the move back — so
 * the pill offers it. Nothing here asks for a confirmation, which is what having the way back makes
 * allowable.
 *
 * HER FORM, THE APP'S CONTROLS, and the split is the owner's ruling of 8 September rather than a
 * shortcut: "ook de datum pickers moeten de standaard datum pickers zijn van Balance [...] zelfde
 * design language." So the card, the labels, the four tracks and their flex bases are hers to the
 * pixel; the pickers, the fields and the button are the app's own `SelectTrigger`, `input-base` and
 * `btn-primary`. Her drawing sets each control at 36px and a 9px radius, the app's are 40px and a
 * pill — and the app's `input-base` also carries a deliberate 16px type on phones, which is what
 * stops iOS zooming the page on focus. Taking her 36px would have meant re-typing that behaviour
 * into a fourth place. The measurement stands and is stated; the ruling decides it.
 *
 * GONE IN A CLOSED MONTH, hers. The board would have shown the row and let the reader fill it in,
 * and the endpoint would have refused with a 422 — a control that is a door onto an error. The
 * month is closed when it has envelopes and none of them is open; a month with no envelopes at all
 * is not closed, it is empty.
 */
export function BudgetsAssignBar({ monthKey }: { monthKey: string }) {
  const t = useT();
  /* A BUILT-IN CATEGORY IS NAMED IN THE READER'S LANGUAGE. The pickers below and the sentence in
     the pill both print envelope names, and the API sends them as they are stored. */
  const catName = useCategoryName();
  const showUndo = useUndoToast();
  /* A CHANGE TO A MONTH THAT HAS BEEN SAYS HOW FAR IT REACHES — her §9, point 4, in the pill. */
  const worksThrough = useWorksThrough(monthKey);
  const board = useBudgetEnvelopes(monthKey);
  const categories = useCategories();
  const allocate = useAllocateEnvelopeBudget();
  const adjust = useAdjustEnvelopeBudget();
  const move = useMoveEnvelopeBudget();

  const [chosen, setChosen] = useState("");
  /* THE RECEIVING ENVELOPE STARTS EMPTY on purpose. Seeding it the way the giving one is seeded
     would put a move between two envelopes the reader never chose one press away. */
  const [chosenTo, setChosenTo] = useState("");
  const [what, setWhat] = useState<What>("assign");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const items = useMemo(() => board.data?.items ?? [], [board.data?.items]);
  const busy = allocate.isPending || adjust.isPending || move.isPending;
  /* THE BOARD'S ROWS ARE THE ENVELOPES, so the picker is handed everything else as what it may
     not offer. */
  const notEnvelopes = useMemo(() => {
    const envelopes = new Set(items.map((item) => item.category_id));
    return (categories.data ?? []).filter((c) => !envelopes.has(c.id)).map((c) => c.id);
  }, [categories.data, items]);

  /* WHICH ENVELOPE IS SELECTED IS DERIVED, not stored twice. Paging to another month replaces the
     rows under the picker, and a stored id then points at an envelope that is not in the list —
     Radix renders that as an empty trigger and `Apply` posts to a month the category has no row in.
     Reading it back through the rows every render is what makes those two impossible; it also
     keeps a `setState` out of an effect, which is the cascading render `react-hooks` reports. */
  const categoryId = useMemo(
    () =>
      chosen && items.some((item) => item.category_id === chosen)
        ? chosen
        : (items[0]?.category_id ?? ""),
    [chosen, items],
  );
  const toCategoryId = useMemo(
    () =>
      chosenTo && chosenTo !== categoryId && items.some((item) => item.category_id === chosenTo)
        ? chosenTo
        : "",
    [chosenTo, categoryId, items],
  );

  /* WHICH SIDE THE SYMBOL SITS ON COMES FROM THE READER'S LOCALE, not from the drawing. Her field
     puts it in front, which is right for Dutch and wrong for German. */
  const { symbol, leads: symbolLeads } = currencyAffix();

  /* IT STAYS ON A PAST MONTH, and that is her section 9 of 9 September. It used to take itself off
     a month whose envelopes were all closed, on the reasoning that a closed envelope refuses a
     change and a form that could only fail is worse than no form. A past month is fully editable
     now — *"je bladert terug, je past een bedrag aan, en dat werkt door in elke maand erna"* — so
     the form is the point rather than the problem. */

  return (
    /* `data-assign-bar` is the hook e2e/budgets-overflow.spec.ts measures inside. It used to find
       this row's pickers by counting every combobox on the page, which held only while the page
       had no other picker — the envelope inbox, since removed, drew one per uncategorised row. */
    <div
      data-assign-bar
      className="flex flex-wrap items-end gap-[14px] rounded-[14px] border border-border bg-[color:rgb(var(--c-card-bg))] px-[20px] py-[16px]"
    >
      {/* HER ANSWER A1 OF 24 SEPTEMBER 2026: the envelope is chosen in the one category picker,
          which offers only the envelopes here and makes none — a new envelope is `+ Envelope`'s. */}
      <Field className="flex-[1_1_180px]" label={t("budgets.list.envelope")}>
        <CategoryPickerButton
          categories={categories.data ?? []}
          value={categoryId}
          onChange={setChosen}
          placeholder={t("budgets.inbox.pick")}
          exclude={notEnvelopes}
          creatable={false}
          ariaLabel={t("budgets.list.envelope")}
          className={FIELD_TRIGGER}
        />
      </Field>

      <Field className="flex-[0_1_150px]" label={t("budgets.assign.what")}>
        <Select value={what} onValueChange={(value) => setWhat(value as What)}>
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="assign">{t("budgets.assign.assign")}</SelectItem>
            <SelectItem value="takeBack">{t("budgets.assign.takeBack")}</SelectItem>
            <SelectItem value="moveTo">{t("budgets.assign.moveTo")}</SelectItem>
          </SelectContent>
        </Select>
      </Field>

      {/* THE SECOND PICKER IS ONLY ON THE SCREEN IN MOVE MODE. Standing greyed out beside an assign
          it would be a control that does nothing on two verbs out of three. */}
      {what === "moveTo" && (
        <Field className="flex-[1_1_180px]" label={t("settingsEnvelopes.moveTo")}>
          {/* The giving envelope is not offered: the endpoint refuses a move onto itself, and
              offering it here would be a door onto a 422. */}
          <CategoryPickerButton
            categories={categories.data ?? []}
            value={toCategoryId}
            onChange={setChosenTo}
            placeholder={t("budgets.inbox.pick")}
            exclude={[...notEnvelopes, categoryId]}
            creatable={false}
            ariaLabel={t("settingsEnvelopes.moveTo")}
            className={FIELD_TRIGGER}
          />
        </Field>
      )}

      <Field className="flex-[0_1_120px]" label={t("settingsEnvelopes.amount")}>
        <div className="input-base flex h-10 items-center gap-[6px]">
          {symbolLeads && symbol && <span className="text-text-muted">{symbol}</span>}
          <input
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            inputMode="decimal"
            placeholder="100"
            aria-label={t("settingsEnvelopes.amount")}
            className="num w-full min-w-0 bg-transparent outline-none placeholder:text-text-subtle"
          />
          {!symbolLeads && symbol && <span className="text-text-muted">{symbol}</span>}
        </div>
      </Field>

      <Field className="flex-[1_1_160px]" label={t("budgets.assign.note")}>
        <input
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder={t("budgets.assign.notePlaceholder")}
          aria-label={t("budgets.assign.note")}
          className="input-base h-10"
        />
      </Field>

      <button
        type="button"
        onClick={() => void apply()}
        disabled={busy || !items.length}
        className={cn("btn-primary h-10 px-[18px] text-xs", busy && "is-waiting")}
      >
        {t("settingsEnvelopes.apply")}
      </button>

      {problem && (
        <span role="alert" className="text-[11.5px] text-expense-text">
          {problem}
        </span>
      )}
    </div>
  );

  async function apply() {
    if (busy) return;
    setProblem(null);
    const parsed = parseMoney(amount, getActiveBcp47()) ?? Number.NaN;
    if (!categoryId) return setProblem(t("budgets.assign.needsEnvelope"));
    // A HALF CENT, not `> 0`: amounts are Float (ADR-0003), so a typed "0.001" is not a sum the
    // month can show and an exact comparison would let it through.
    if (!Number.isFinite(parsed) || parsed < 0.005)
      return setProblem(t("budgets.assign.needsAmount"));
    if (what === "moveTo" && (!toCategoryId || toCategoryId === categoryId)) {
      return setProblem(t("budgets.assign.needsTwo"));
    }

    const name = envelopeName(categoryId);
    const notes = note.trim() || null;
    try {
      if (what === "moveTo") {
        await move.mutateAsync({
          month_key: monthKey,
          from_category_id: categoryId,
          to_category_id: toCategoryId,
          amount: parsed,
          notes,
        });
        showUndo({
          message: worksThrough(
            t("budgets.assign.pillMoved", {
              amount: formatEur(parsed, "row"),
              name,
              toName: envelopeName(toCategoryId),
            }),
            parsed,
          ),
          onUndo: () => {
            void move
              .mutateAsync({
                month_key: monthKey,
                from_category_id: toCategoryId,
                to_category_id: categoryId,
                amount: parsed,
                notes,
              })
              .catch(refused);
          },
        });
      } else if (what === "assign") {
        await allocate.mutateAsync({
          month_key: monthKey,
          category_id: categoryId,
          amount: parsed,
          notes,
        });
        showUndo({
          message: worksThrough(
            t("budgets.assign.pillAssigned", { amount: formatEur(parsed, "row"), name }),
            parsed,
          ),
          onUndo: () => {
            void adjust
              .mutateAsync({
                month_key: monthKey,
                category_id: categoryId,
                amount: -parsed,
                notes,
              })
              .catch(refused);
          },
        });
      } else {
        await adjust.mutateAsync({
          month_key: monthKey,
          category_id: categoryId,
          amount: -parsed,
          notes,
        });
        showUndo({
          message: worksThrough(
            t("budgets.assign.pillTakenBack", { amount: formatEur(parsed, "row"), name }),
            parsed,
          ),
          onUndo: () => {
            void allocate
              .mutateAsync({
                month_key: monthKey,
                category_id: categoryId,
                amount: parsed,
                notes,
              })
              .catch(refused);
          },
        });
      }
      setAmount("");
      setNote("");
    } catch (err) {
      refused(err);
    }
  }

  function refused(err: unknown) {
    // The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.
    console.error("[budgets] assign bar failed", err);
    setProblem(t(refusalKey(err) ?? "budgets.assign.failed"));
  }

  /** The envelope's name in the reader's language; the stored column is only the fallback. */
  function envelopeName(id: string): string {
    const stored = items.find((item) => item.category_id === id)?.category_name ?? id;
    return catName(id, stored);
  }
}

/** Her field: a 10.5px uppercase label 7px above a 36px control, in a track that may shrink. */
function Field({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <label className={cn("min-w-0", className)}>
      <div className="label-micro mb-[7px]">{label}</div>
      {children}
    </label>
  );
}
