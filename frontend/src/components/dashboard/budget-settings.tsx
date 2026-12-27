"use client";

import { useEffect, useMemo, useState, useCallback } from "react";
import { cn } from "@/lib/utils";
import { useWaiting } from "@/hooks/use-waiting";
import { Target, Sparkles } from "lucide-react";
import {
  useCategories,
  useUpdateCategory,
  useCategoryName,
  usePlanSuggestions,
} from "@/hooks/use-api";
import { currencyAffix, formatEur } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { getCategoryIcon } from "@/lib/category-icons";
import { planCategories } from "@/lib/budget-plan";
import {
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSummary,
  SidePanel,
} from "@/components/ui/side-panel";
import { stroke16 } from "@/lib/icon-stroke";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { MoneyInput } from "@/components/ui/money-input";
import { formatNumberInput, parseMoney } from "@/lib/money-input";

interface BudgetSettingsProps {
  open: boolean;
  onClose: () => void;
}

export function BudgetSettings({ open, onClose }: BudgetSettingsProps) {
  const t = useT();
  const catName = useCategoryName();
  const { data: categories, isLoading } = useCategories();
  const updateCategory = useUpdateCategory();

  /* THE BOARD'S SUGGESTION, NOT ONE OF OUR OWN (#1977). This divided a category's own outflows on
     synced accounts by its closed months, where the envelope counts net, with its subcategories:
     Home with 400 a month on Rent under it was offered 20. The server serves the board's figure
     for every top-level category, budgeted or not, its whole-month rule (#1622) included. Asked
     for when the panel opens (#1526): it stays mounted under the Budgets card so its exit can play. */
  const { data: planSuggestions } = usePlanSuggestions(open);
  const suggestions = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of planSuggestions?.items ?? []) {
      if (item.suggested_allocation > 0) map.set(item.category_id, item.suggested_allocation);
    }
    return map;
  }, [planSuggestions]);

  // The plan's set lives in `lib/budget-plan.ts`, shared with the board's reference line (#909).
  const expenseCategories = useMemo(() => {
    return planCategories(categories).sort((a, b) =>
      a.name.localeCompare(b.name, getActiveBcp47()),
    );
  }, [categories]);

  const canSuggest = expenseCategories.some((c) => suggestions.has(c.id));
  // Until the server answers it says what Suggest does; with nothing to fill in, why not.
  const suggestHint =
    planSuggestions === undefined || canSuggest
      ? t("budgetSettings.suggestHint")
      : t("budgetSettings.suggestHintNone");

  // Local draft state — only committed on Save.
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  const handleSuggest = useCallback(() => {
    const suggested: Record<string, string> = { ...drafts };
    for (const [categoryId, amount] of suggestions) {
      if (categoryId in suggested) suggested[categoryId] = formatNumberInput(amount);
    }
    setDrafts(suggested);
  }, [suggestions, drafts]);

  useEffect(() => {
    if (!open) return;
    const initial: Record<string, string> = {};
    for (const c of expenseCategories) {
      initial[c.id] =
        c.monthly_budget !== null && c.monthly_budget > 0
          ? formatNumberInput(c.monthly_budget)
          : "";
    }
    setDrafts(initial);
  }, [open, expenseCategories]);

  const totalDraft = useMemo(() => {
    return expenseCategories.reduce((sum, c) => {
      const v = parseMoney(drafts[c.id] ?? "", getActiveBcp47());
      return sum + (v !== null && v > 0 ? v : 0);
    }, 0);
  }, [drafts, expenseCategories]);

  const dirtyIds = useMemo(() => {
    const ids: string[] = [];
    for (const c of expenseCategories) {
      const draftRaw = drafts[c.id] ?? "";
      const draftNum = draftRaw.trim() === "" ? 0 : parseMoney(draftRaw, getActiveBcp47());
      if (draftNum === null || draftNum < 0) continue;
      if (
        c.monthly_budget === null ? draftNum !== 0 : Math.abs(draftNum - c.monthly_budget) > 0.005
      )
        ids.push(c.id);
    }
    return ids;
  }, [drafts, expenseCategories]);

  const [error, setError] = useState<string | null>(null);
  const saving = updateCategory.isPending;
  const waiting = useWaiting(saving);

  const handleSave = async () => {
    setError(null);
    /* An amount that cannot be read is refused out loud (#1331). It used to be skipped: the draft
       stayed in the box, the save closed the panel, and the budget kept its old figure. */
    const unreadable = expenseCategories.some((c) => {
      const raw = drafts[c.id] ?? "";
      return raw.trim() !== "" && parseMoney(raw, getActiveBcp47()) === null;
    });
    if (unreadable) {
      setError(t("transactions.manualErrorAmount"));
      return;
    }
    try {
      for (const id of dirtyIds) {
        const raw = drafts[id] ?? "";
        const num = raw.trim() === "" ? 0 : parseMoney(raw, getActiveBcp47());
        if (num === null) continue;
        await updateCategory.mutateAsync({ id, body: { monthly_budget: num } });
      }
      onClose();
    } catch (err) {
      // The reader gets the translated sentence; the diagnostic stays for whoever has to fix
      // it. `err.message` is the backend's own English string (#646/#654).
      console.error("[budgets] save failed", err);
      setError(t("budgetSettings.saveFailed"));
    }
  };

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      title={t("budgetSettings.title")}
      /* THE OTHER KIND OF BUDGET, NAMED FROM THE SIDE THAT DOES NOT KNOW ABOUT IT.
         This panel and the Budgets SCREEN are two different systems wearing one word: here a
         category gets a monthly ceiling and the card reports against it; there you assign what
         you actually have into envelopes and carry the remainder. A reader who only ever opens
         this menu entry had nothing telling them the screen exists. `meta` is where SidePanel
         puts "the consequence, the period, the cadence" — one line under the head — and which
         of two systems you are standing in is exactly that kind of line.
         The sentence on the other screen points back here, so neither is a dead end. */
      meta={t("budgetSettings.twoKinds")}
      closeDisabled={saving}
      // Category B: budget amounts are typed in here, and `closeDisabled` only covers the
      // moment a save is already in flight — not the minutes of editing before it.
      closeOnOutside={false}
      action={
        <button
          type="button"
          onClick={handleSuggest}
          disabled={!canSuggest}
          title={suggestHint}
          className="inline-flex flex-none items-center gap-[6px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[12px] py-[6px] text-[11.5px] font-medium text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
        >
          <Sparkles size={12} strokeWidth={stroke16(1.3)} />
          {t("budgetSettings.suggest")}
        </button>
      }
      footer={
        <PanelFooter
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={saving}>
              {t("common.cancel")}
            </PanelSecondaryButton>
          }
          primary={
            <PanelPrimaryButton
              onClick={() => void handleSave()}
              disabled={saving || dirtyIds.length === 0}
              className={cn(waiting && "is-waiting")}
            >
              {dirtyIds.length > 0
                ? t("budgetSettings.saveWithCount", { count: dirtyIds.length })
                : t("common.save")}
            </PanelPrimaryButton>
          }
        />
      }
    >
      {isLoading ? (
        <div className="space-y-2">
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton h-10 w-full" />
          ))}
        </div>
      ) : expenseCategories.length === 0 ? (
        <p className="py-8 text-center text-caption text-text-muted">
          {t("budgetSettings.noCategories")}
        </p>
      ) : (
        <>
          <PanelSummary
            icon={<Target size={14} strokeWidth={stroke16(1.3)} />}
            label={t("budgetSettings.totalPerMonth")}
            value={formatEur(totalDraft, "exact")}
            note={t("budgetSettings.intro")}
          />

          {/* One card, one row per category. The rows carry their own hairline, so the card
              takes a thin vertical padding rather than the section's usual 15px. */}
          <div className="rounded-card border border-border-card bg-[color:rgb(var(--c-card-bg))] px-[14px] py-[4px]">
            {expenseCategories.map((cat) => {
              const CategoryIcon = getCategoryIcon(cat.icon);
              const draft = drafts[cat.id] ?? "";
              const suggested = suggestions.get(cat.id);
              return (
                <div
                  key={cat.id}
                  className="flex min-h-[52px] items-center gap-[11px] border-b border-border-soft py-[9px] last:border-b-0"
                >
                  {/* NEUTRAL, AND THAT IS THE COLOUR DISCIPLINE RATHER THAN HER DRAWING WINNING.
                    Her tile carries one ground down the whole list; ours carried six, a tint per
                    category at 12%. The category's colour already does its work in the donut and
                    the charts, where a mark has no name beside it. In a list where the name is
                    right there, the tint only repeats what you have already read — and every
                    repetition costs the colour some of its meaning elsewhere. */}
                  <span className="grid h-[27px] w-[27px] flex-none place-items-center rounded-pill bg-bg-elevated text-text-muted">
                    <CategoryIcon size={14} strokeWidth={stroke16(1.3)} />
                  </span>
                  <div className="flex min-w-0 flex-1 flex-col gap-px">
                    <span className="truncate text-[13px] text-text-primary">
                      {catName(cat.id, cat.name)}
                    </span>
                    {suggested !== undefined && (
                      <button
                        onClick={() =>
                          setDrafts((prev) => ({ ...prev, [cat.id]: formatNumberInput(suggested) }))
                        }
                        /* IT IS A SHORTCUT, SO IT HAS TO LOOK LIKE ONE. Click the figure and it
                          drops into the field — a real convenience while filling budgets, and the
                          owner keeps it. But eight invisible buttons are worse than eight visible
                          ones: it read as the same quiet caption her drawing has, so nobody would
                          ever discover it. A dotted underline is the lightest mark that says
                          "this does something" without turning a caption into a control. */
                        className="tabular self-start text-[10.5px] text-text-muted underline decoration-dotted decoration-from-font underline-offset-[3px] transition-colors hover:text-accent"
                        title={suggestHint}
                      >
                        {/* Not "avg." since #1977: the board's figure is a median, or the top-up
                          to a target, and an average is a different figure under that name. */}
                        {t("budgetSettings.suggestedShort")} {formatEur(suggested, "row")}
                      </button>
                    )}
                  </div>
                  <span className="relative flex-none">
                    {/* No size of its own — it inherits the field's. A currency symbol is read
                      WITH the amount beside it, so giving it a size lets the two drift apart at
                      the next edit. This one sat at 11.5px, which is ON the ladder, so no gate
                      ever looked at it (designer, 9 September). */}
                    <span className="pointer-events-none absolute left-[9px] top-1/2 -translate-y-1/2 text-text-muted">
                      {currencyAffix().symbol}
                    </span>
                    <MoneyInput
                      value={draft}
                      placeholder="0"
                      aria-label={catName(cat.id, cat.name)}
                      onValueChange={(raw) => setDrafts((prev) => ({ ...prev, [cat.id]: raw }))}
                      className="num tabular w-[104px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg py-[6px] pl-[22px] pr-[9px] text-right text-[13px] text-text-primary transition-colors focus:border-accent"
                    />
                  </span>
                </div>
              );
            })}
          </div>
        </>
      )}

      {error && <p className="state-error">{error}</p>}
    </SidePanel>
  );
}
