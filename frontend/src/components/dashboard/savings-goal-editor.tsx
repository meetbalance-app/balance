"use client";

import { useCallback, useId, useRef, useState, type ReactElement } from "react";

import { DateInput } from "@/components/ui/date-input";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";
import { MoneyInput } from "@/components/ui/money-input";
import { useOverlaySurfaceRef } from "@/components/ui/overlay-surface";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useUpdateAccount } from "@/hooks/use-api";
import { todayIso } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { formatBalanceInput, parseMoney } from "@/lib/money-input";
import { cn, currencyAffix } from "@/lib/utils";

interface SavingsGoalEditorProps {
  accountId: string;
  /** The account's name: the editor's head, and the name in the strip after a removal. */
  name: string;
  /** The goal in the base as stored, or null when there is none — the editor then opens empty. */
  goal: number | null;
  /** ISO "YYYY-MM-DD", or null for no date. */
  targetDate: string | null;
  /** From the trigger's left edge to the popover's, so the popover can line up with a name. */
  alignOffset?: number;
  /** What opens it: the goal row on the card, or the goal entry on the account card. */
  children: ReactElement;
}

/**
 * THE ONE PLACE A SAVINGS GOAL IS CHANGED — her answer A4 of 24 September 2026, with her drawing.
 *
 * A popover, not a drawer: two fields do not justify a panel. It hangs under whatever opened it,
 * left-aligned, and Radix turns it above when there is no room below, which is her "past hij niet,
 * dan erboven" without a line of our own.
 *
 * TWO ENTRANCES, ONE EDITOR. The goal row on the Savings goals card opens it filled — a row
 * without a goal does not exist there — and the account card in the accounts panel opens it
 * through "Set a goal", empty when there is none. The account card used to hold its own pair of
 * fields that saved on blur; two forms for one action is what her answer takes away.
 *
 * ON THE OVERLAY STACK, because the account card's entrance sits inside a side panel while this
 * content is portalled to <body>. Unregistered, the panel's focus trap would pull Tab back out of
 * the popover and one Escape would close both. The date picker inside registers above it, so an
 * Escape while its calendar is open closes the calendar and leaves the editor standing.
 */
export function SavingsGoalEditor({
  accountId,
  name,
  goal,
  targetDate,
  alignOffset = 0,
  children,
}: SavingsGoalEditorProps) {
  const [open, setOpen] = useState(false);
  const surface = useOverlaySurfaceRef<HTMLDivElement>("popover");
  // Attached through a callback, as the dialog shell does: the surface is read when the element
  // mounts, never while rendering.
  const attach = useCallback((el: HTMLDivElement | null) => surface.ref(el), [surface]);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent
        ref={attach}
        align="start"
        alignOffset={alignOffset}
        className="w-[300px]"
        // The dialog is named by the account it edits, the head her drawing puts at its top.
        aria-label={name}
        onEscapeKeyDown={(event) => {
          if (!surface.isTopmost()) event.preventDefault();
        }}
      >
        {/* Mounted only while open, so every opening starts again from what is stored. */}
        <GoalForm
          accountId={accountId}
          name={name}
          goal={goal}
          targetDate={targetDate}
          onDone={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  );
}

interface GoalFormProps {
  accountId: string;
  name: string;
  goal: number | null;
  targetDate: string | null;
  onDone: () => void;
}

function GoalForm({ accountId, name, goal, targetDate, onDone }: GoalFormProps) {
  const t = useT();
  const showUndo = useUndoToast();
  const { mutate: updateAccount, isPending } = useUpdateAccount();
  const hasGoal = goal != null && goal > 0;
  /* In the reader's own notation, so a Dutch reader meets a comma. No thousands point: an input
     carries none (R12), which is where this field and the "5.000,00" in her drawing differ. */
  const [amount, setAmount] = useState(goal != null && goal > 0 ? formatBalanceInput(goal) : "");
  const [date, setDate] = useState(targetDate ?? "");
  const [amountRefused, setAmountRefused] = useState<string | null>(null);
  const [dateRefused, setDateRefused] = useState(false);
  const [failed, setFailed] = useState(false);
  const amountRef = useRef<HTMLInputElement>(null);
  const dateRef = useRef<HTMLButtonElement>(null);
  const id = useId();
  const amountId = `${id}-amount`;
  const amountRefusalId = `${id}-amount-refused`;
  const dateRefusalId = `${id}-date-refused`;

  /* HER ERROR STATE: the refusal stands under the field, Save stays pressable, and a press puts
     the focus on the first field that is wrong. Both fields are checked on every press, so two
     mistakes are named at once rather than one round trip each.

     AN EMPTY AMOUNT IS REFUSED TOO. The endpoint reads a zero as "clear the goal", and clearing
     has its own link at the bottom; a Save that quietly removed the goal would be a second way to
     do it, and the one without the undo strip.

     THREE SENTENCES, her answer of 25 September 2026: an empty field asks for an amount, a
     figure of zero or less says what a goal is, and only text that is no figure at all gets
     the shared "I can't read that amount." */
  function save() {
    const parsed = parseMoney(amount, getActiveBcp47());
    const amountRefusal =
      amount.trim() === ""
        ? "savingsGoals.editor.amountEmpty"
        : parsed === null
          ? "common.amountUnreadable"
          : parsed > 0
            ? null
            : "savingsGoals.editor.amountNotPositive";
    // Both sides are ISO "YYYY-MM-DD", so the string order is the calendar order.
    const dateOk = date === "" || date >= todayIso();
    setAmountRefused(amountRefusal);
    setDateRefused(!dateOk);
    if (parsed === null || amountRefusal !== null || !dateOk) {
      (amountRefusal === null ? dateRef : amountRef).current?.focus();
      return;
    }
    setFailed(false);
    // HER SAVED STATE: the popover closes and the row is the confirmation — no strip, no toast.
    updateAccount(
      { id: accountId, body: { savings_goal: parsed, savings_target_date: date || null } },
      { onSuccess: onDone, onError: () => setFailed(true) },
    );
  }

  /* NO QUESTION FIRST, the way back instead: her removed state is the strip the board already
     knows from hiding a card. Zero is how the endpoint clears a goal (a JSON null there means
     "not sent"), and the date goes with it, so the undo puts both back. */
  function remove() {
    setFailed(false);
    updateAccount(
      { id: accountId, body: { savings_goal: 0, savings_target_date: null } },
      {
        onSuccess: () => {
          onDone();
          showUndo({
            message: t("savingsGoals.editor.removed", { account: name }),
            onUndo: () => {
              updateAccount({
                id: accountId,
                body: { savings_goal: goal ?? 0, savings_target_date: targetDate },
              });
            },
          });
        },
        onError: () => setFailed(true),
      },
    );
  }

  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
      className="flex flex-col gap-[12px]"
    >
      <p className="truncate text-[13px] font-semibold text-text-primary">{name}</p>

      <div>
        <label
          htmlFor={amountId}
          className="mb-[5px] block text-[11.5px] font-semibold text-text-secondary"
        >
          {t("savingsGoals.editor.amount")}
        </label>
        {/* The account card's amount field, as it stood there: 13px serif, the base's sign. */}
        <div
          className={cn(
            "flex items-center gap-[2px] rounded-[10px] border border-border bg-bg-elevated px-[11px]",
            amountRefused && REFUSED_RING,
          )}
        >
          <span className="text-text-muted">{currencyAffix().symbol}</span>
          <MoneyInput
            ref={amountRef}
            id={amountId}
            value={amount}
            onValueChange={(raw) => {
              setAmount(raw);
              setAmountRefused(null);
            }}
            placeholder="0"
            aria-invalid={amountRefused ? true : undefined}
            aria-describedby={amountRefused ? amountRefusalId : undefined}
            className="num w-full min-w-0 border-0 bg-transparent py-[9px] text-right font-serif text-[13px] tabular text-text-primary"
          />
        </div>
        {amountRefused && <FieldRefusal id={amountRefusalId}>{t(amountRefused)}</FieldRefusal>}
      </div>

      <div>
        <span className="mb-[5px] block text-[11.5px] font-semibold text-text-secondary">
          {t("settings.manualAccounts.targetDate")}
        </span>
        <DateInput
          value={date}
          onChange={(next) => {
            setDate(next);
            setDateRefused(false);
          }}
          emptyLabel={t("savingsGoals.editor.noDate")}
          focusRef={dateRef}
          aria-label={t("settings.manualAccounts.targetDate")}
          aria-describedby={dateRefused ? dateRefusalId : undefined}
          className={cn("w-full", dateRefused && REFUSED_RING)}
        />
        {dateRefused && (
          <FieldRefusal id={dateRefusalId}>{t("common.dateAlreadyPast")}</FieldRefusal>
        )}
      </div>

      <div className="flex items-center gap-[10px]">
        {/* Bottom left, a text link in the danger ink — and only where there is a goal to take
            away: the empty editor from "Set a goal" has nothing to remove. */}
        {hasGoal && (
          <button
            type="button"
            onClick={remove}
            disabled={isPending}
            className="text-[11.5px] text-danger underline-offset-2 hover:underline"
          >
            {t("savingsGoals.editor.remove")}
          </button>
        )}
        <button
          type="button"
          onClick={onDone}
          className="ml-auto text-[13px] text-text-secondary transition-colors hover:text-text-primary"
        >
          {t("common.cancel")}
        </button>
        <button type="submit" disabled={isPending} className="btn-primary">
          {t("common.save")}
        </button>
      </div>
      {failed && (
        <p role="alert" className="text-[11.5px] text-danger">
          {t("budgets.detail.failed")}
        </p>
      )}
    </form>
  );
}
