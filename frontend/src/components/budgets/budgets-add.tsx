"use client";

import { ChevronDown, X } from "lucide-react";
import { useMemo, useState } from "react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { CategoryCommandPicker } from "@/components/dashboard/category-command-picker";
import { SYSTEM_CATEGORY_IDS } from "@/lib/category-labels";
import {
  useBudgetEnvelopes,
  useCategories,
  useCategoryName,
  useCreateCategory,
  useUpdateCategory,
} from "@/hooks/use-api";
import { cn, formatEur } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

/**
 * *+ Envelope ▾* — one button that is a PICKER FIRST, a maker second, and a group maker third.
 *
 * HER REASONING IS THE WHOLE DESIGN. "Een kiezer alleen laat iemand die midden in zijn begroting zit
 * vastlopen op een ontbrekende categorie, en stuurt hem naar Instellingen. Aanmaken alleen levert
 * dubbele categorieën op, want niemand onthoudt wat er al bestaat." So: the one category picker over
 * the categories that carry no budget yet, and its own bottom row for a name that does not exist —
 * her answer A1 of 24 September 2026, "het aanbod dat de kiezer al heeft". The order says which of
 * the two we expect.
 *
 * THE AMOUNT COMES AFTER THE CHOICE, her decision of 11 September 2026 and a change from what this
 * file used to do. It carried a second field BESIDE the search box, ours rather than hers, because
 * an envelope IS a category with `monthly_budget > 0` (`ensure_month_envelopes`) and "kiezen zet er
 * een begroting op" therefore has to put a number on it. She took the box and moved it:
 *
 *     "Niet een tweede veld naast het zoekveld, en de motor blijft zoals hij is. De knop heeft één
 *      taak en die staat in mijn eigen zin: eerst kiezen. Twee velden naast elkaar vragen de lezer
 *      te kiezen tussen twee velden voordat hij weet welke envelop het wordt, en een bedrag is pas
 *      een vraag als de envelop bekend is — het antwoord op hoeveel hangt af van wat."
 *
 * WHY NOT LET AN ENVELOPE EXIST AT ZERO, which was the third option we offered and she refused:
 * "Een envelop op € 0 is een vraag over de motor met een staart eraan: welke categorieën krijgen er
 * dan één, en wat betekent een lege maandrij in de sommen. Die vraag is van de eigenaar en hoeft nu
 * niet beslist te worden, want deze vorm overleeft beide antwoorden — mag een envelop later op € 0
 * bestaan, dan verdwijnt alleen het bedragveld uit die regel."
 *
 * `+ GROUP` IS THE SECOND ITEM UNDER THE SAME BUTTON, her §6, and it is the same form shorter: a
 * name, and that makes a parent category. No amount, because a group carries no money of its own —
 * one budget per branch, and putting one on the group would refuse every envelope that later tries
 * to move into it.
 */
export function BudgetsAdd({ monthKey }: { monthKey: string }) {
  return <AddEnvelope monthKey={monthKey} />;
}

/**
 * WHERE THE PANEL IS. `pick` is her *"Open · eerst kiezen"*, `amount` her *"Ná het kiezen · één
 * regel"*, and `group` the second item. A union rather than three booleans: the three are mutually
 * exclusive by construction, and a boolean pair can hold a state the screen has no drawing for.
 *
 * In `amount`, `id` is null when the reader is making a category that does not exist yet — the two
 * paths differ only in which request goes out, so they share a step instead of a second panel.
 */
type Step =
  | { kind: "pick" }
  | { kind: "amount"; id: string | null; label: string; suggestion: number }
  | { kind: "group" };

function AddEnvelope({ monthKey }: { monthKey: string }) {
  const t = useT();
  const catName = useCategoryName();
  const showUndo = useUndoToast();
  const board = useBudgetEnvelopes(monthKey);
  const categories = useCategories();
  const update = useUpdateCategory();
  const create = useCreateCategory();

  const [open, setOpen] = useState(false);
  const [step, setStep] = useState<Step>({ kind: "pick" });
  const [amount, setAmount] = useState("");
  const [groupName, setGroupName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const busy = update.isPending || create.isPending;

  /* WHAT THE SUGGESTION IS WORTH PER CATEGORY, from the board rather than from a second request:
     the row carries it, and a category with no row has no suggestion by definition. */
  const suggested = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of board.data?.items ?? [])
      map.set(item.category_id, item.suggested_allocation);
    return map;
  }, [board.data?.items]);

  /* HER LIST: the categories that carry NO budget yet, handed to the picker as what it may not
     offer. A budgeted one is already an envelope, and offering it would be a second way to reach a
     row that is on the screen behind this panel. The picker drops the archived itself. */
  const notCandidates = useMemo(
    () =>
      (categories.data ?? [])
        .filter(
          (candidate) =>
            // Uncategorised and the internal transfer are no envelope, as the picker says elsewhere.
            (SYSTEM_CATEGORY_IDS as readonly string[]).includes(candidate.id) ||
            // Nor is income: Spent is net, so a salary would read as a negative spend (#1955).
            candidate.kind === "income" ||
            (candidate.monthly_budget !== null && candidate.monthly_budget > 0) ||
            // A group is not an envelope: it is where envelopes go, and it carries no money.
            (categories.data ?? []).some((child) => child.parent_id === candidate.id),
        )
        .map((candidate) => candidate.id),
    [categories.data],
  );

  /* WHETHER THERE IS ANYTHING TO CONFIRM WITH, which is her rule read as a boolean: a typed
     number, or a proposal standing in the field as grey text. Neither, and the button is off —
     "een leeg veld mag niet stil EUR 0 betekenen". The parse is `budgetFor`'s so the button and
     the request can never disagree about what counts as an amount. */
  const hasAmount = step.kind === "amount" && budgetFor(step.suggestion) !== null;

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) reset();
      }}
    >
      <PopoverTrigger asChild>
        <button type="button" className="btn-ghost flex items-center gap-[5px]" disabled={busy}>
          {t("budgets.add.envelope")}
          {/* HER `▾`. The button opens a panel rather than doing a thing, and since her §6 put
              `+ Group` underneath it, it opens a panel with more than one road out of it. */}
          <ChevronDown size={13} strokeWidth={1.6} aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent
        className={step.kind === "pick" ? "w-[300px] p-0" : "w-[340px] p-[10px]"}
        align="end"
      >
        {step.kind === "pick" && (
          <>
            {/* HER ANSWER A1 OF 24 SEPTEMBER 2026: the one category picker, over the categories
                with no budget yet. A typed name is her bottom row, the picker's own "Nieuwe
                categorie '…'", and like a choice it moves the panel on to the amount — nothing is
                made before there is a number to make it with. */}
            <CategoryCommandPicker
              categories={categories.data ?? []}
              exclude={notCandidates}
              onPick={(id) =>
                choose(
                  id,
                  catName(id, categories.data?.find((c) => c.id === id)?.name ?? id),
                  suggested.get(id) ?? 0,
                )
              }
              onCreate={(name) => choose(null, name, 0)}
              onClose={() => {
                setOpen(false);
                reset();
              }}
            />

            {/* THE SECOND ITEM UNDER THE SAME BUTTON, her §6. Under a rule of its own, because it
                answers a different question from every row above it: those choose an envelope,
                this makes the place envelopes go. */}
            <div className="px-[10px] pb-[10px]">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setProblem(null);
                  setStep({ kind: "group" });
                }}
                className="mt-[6px] w-full rounded-[8px] border-t border-border-soft px-[8px] pb-[3px] pt-[9px] text-left text-[13px] text-text-secondary transition-colors hover:text-text-primary"
              >
                {t("budgets.add.group")}
              </button>
            </div>
          </>
        )}

        {step.kind === "amount" && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void confirm();
            }}
            className="flex items-center gap-[8px]"
          >
            {/* THE CHOICE, AS A CHIP THAT CAN BE PUT BACK. Her drawing writes it `Kinderopvang ×`:
                the panel remembers what you picked, and the cross is the way to a different one
                without closing and reopening the whole thing. */}
            <span className="flex min-w-0 flex-1 items-center gap-[6px] rounded-[8px] bg-bg-elevated px-[9px] py-[6px] text-[13px] text-text-primary">
              <span className="truncate">{step.label}</span>
              <button
                type="button"
                aria-label={t("common.clear")}
                onClick={() => {
                  setAmount("");
                  setProblem(null);
                  setStep({ kind: "pick" });
                }}
                className="flex-none text-text-muted transition-colors hover:text-text-primary"
              >
                <X size={12} strokeWidth={1.8} aria-hidden />
              </button>
            </span>
            {/* HER MEASURES: 32 by 120, Enter confirms. The euro sign carries NO size of its
                own — her rule of 11 September, "stiller mag (kleur), kleiner niet" — so it is a
                plain span that inherits the field's 13 and keeps only its muted ink.

                AND HER V6, WHICH SHE SPELLED OUT ON 12 SEPTEMBER after we had already built it
                from her rule for the row fields: *"is er een voorstel, dan staat dat bedrag als
                grijze tekst ín het veld, zodat één klik genoeg blijft; typ je zelf iets, dan wint
                dat; is er geen voorstel, dan staat er bedrag."* Her sentence "leeg bij openen" was
                rewritten in the same answer, because it read as "no proposal": the field has no
                pre-filled VALUE, and the proposal stands in it as grey text.

                THE TAIL OF THAT RULE IS THE PART WE DID NOT HAVE: *"Staat er bedrag, dan is er
                geen voorstel, en dan blijft Envelop maken uit tot er een getal staat. Een leeg
                veld mag niet stil EUR 0 betekenen."* So the placeholder is the word only when
                there is nothing to propose, and in exactly that case the button is disabled. */}
            <span className="relative h-[32px] w-[120px] flex-none">
              <span className="pointer-events-none absolute left-[9px] top-1/2 -translate-y-1/2 text-text-muted">
                €
              </span>
              <input
                autoFocus
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                inputMode="decimal"
                placeholder={
                  step.suggestion > 0
                    ? formatEur(step.suggestion, "row")
                    : t("settingsEnvelopes.amount")
                }
                aria-label={t("settingsEnvelopes.amount")}
                className="input-base num h-[32px] w-[120px] pl-[22px] text-[13px]"
              />
            </span>
            <button
              type="submit"
              disabled={busy || !hasAmount}
              className={cn(
                "btn-primary h-[32px] flex-none px-[12px] text-xs",
                busy && "is-waiting",
              )}
            >
              {t("budgets.add.confirm")}
            </button>
          </form>
        )}

        {step.kind === "group" && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void makeGroup();
            }}
            className="flex items-center gap-[8px]"
          >
            <input
              autoFocus
              value={groupName}
              onChange={(event) => setGroupName(event.target.value)}
              placeholder={t("budgets.add.groupName")}
              aria-label={t("budgets.add.group")}
              maxLength={100}
              className="input-base h-9 min-w-0 flex-1 text-[13px]"
            />
            <button
              type="submit"
              disabled={busy}
              className={cn("btn-primary h-9 flex-none px-[14px] text-xs", busy && "is-waiting")}
            >
              {t("common.add")}
            </button>
          </form>
        )}

        {problem && (
          <p role="alert" className="mt-[6px] px-[8px] text-[11.5px] text-expense-text">
            {problem}
          </p>
        )}
      </PopoverContent>
    </Popover>
  );

  function reset() {
    setStep({ kind: "pick" });
    setAmount("");
    setGroupName("");
    setProblem(null);
  }

  /** Her "eerst kiezen": the choice moves the panel on, and asks nothing on the way. */
  function choose(id: string | null, label: string, suggestion: number) {
    if (busy) return;
    setProblem(null);
    setAmount("");
    setStep({ kind: "amount", id, label, suggestion });
  }

  /** The typed box wins over the suggestion: a reader who filled it in meant it. */
  function budgetFor(suggestion: number): number | null {
    const typedAmount = amount.trim();
    if (typedAmount !== "") {
      const parsed = parseMoney(typedAmount, getActiveBcp47()) ?? Number.NaN;
      // A HALF CENT, not `> 0`: amounts are Float (ADR-0003), and a budget of 0.001 is a category
      // that looks budgeted and gets no envelope row.
      return Number.isFinite(parsed) && parsed >= 0.005 ? parsed : null;
    }
    return suggestion >= 0.005 ? suggestion : null;
  }

  async function confirm() {
    if (busy || step.kind !== "amount") return;
    setProblem(null);
    const budget = budgetFor(step.suggestion);
    if (budget === null) return setProblem(t("budgets.add.needsAmount"));

    const { id, label } = step;
    try {
      if (id === null) {
        const made = await create.mutateAsync({ name: label, monthly_budget: budget });
        setOpen(false);
        reset();
        showUndo({
          message: t("budgets.add.pillMade", { name: label, amount: formatEur(budget, "row") }),
          // The category was made by this press, so the way back is to take it away again — an
          // archive, which is what deleting a category is here.
          onUndo: () => {
            void update.mutateAsync({ id: made.id, body: { is_archived: true } });
          },
        });
        return;
      }
      await update.mutateAsync({ id, body: { monthly_budget: budget } });
      setOpen(false);
      reset();
      showUndo({
        message: t("budgets.add.pillAdded", { name: label, amount: formatEur(budget, "row") }),
        // Back to no budget is back to no envelope, which is exactly what pressing undid.
        onUndo: () => {
          void update.mutateAsync({ id, body: { monthly_budget: 0 } });
        },
      });
    } catch (err) {
      console.error("[budgets] add envelope failed", err);
      setProblem(t("budgets.add.failed"));
    }
  }

  async function makeGroup() {
    if (busy) return;
    const typedGroup = groupName.trim();
    if (!typedGroup) return setProblem(t("budgets.add.needsName"));
    try {
      // No `monthly_budget`: a group that carried one would refuse every envelope moved into it,
      // because a budget sits at one level of a branch and never at two.
      const made = await create.mutateAsync({ name: typedGroup });
      setOpen(false);
      reset();
      showUndo({
        message: t("budgets.add.pillGroup", { name: typedGroup }),
        onUndo: () => {
          void update.mutateAsync({ id: made.id, body: { is_archived: true } });
        },
      });
    } catch (err) {
      console.error("[budgets] make group failed", err);
      setProblem(t("budgets.add.failed"));
    }
  }
}
