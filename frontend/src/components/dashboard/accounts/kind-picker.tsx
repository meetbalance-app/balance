"use client";

import { Check } from "lucide-react";

import { MANUAL_ACCOUNT_KINDS, type AccountKind } from "@/lib/account-kinds";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * The account-kind picker — her `Balance - soortkiezer.dc.html` (reference nr. 20), built once
 * and rendered by every surface that lets a reader choose a kind.
 *
 * A LIST, NOT A SEGMENT, and the reason is measured in her drawing rather than asserted: at
 * 384px inner width a pill gets 94px and "Brokerrekening" needs 99 — and the Greek word for
 * savings account (35 characters) truncates at any size. Both cases are drawn, so nobody has to
 * take anyone's word for it.
 *
 * Her decisions, carried here:
 * - NO GLYPHS. Same ruling as on the account tile: kind is a fact and lives in words; four
 *   glyphs here would invite four glyphs there.
 * - The mark is ROUND because the choice is exclusive — square means on/off in this system
 *   (the "own account" checkbox in the same dialog). 18px, ink-filled when chosen.
 * - THE CONSEQUENCE LINE LIVES IN THE CHOSEN ROW, not under the list: a qualification sits
 *   against the thing it qualifies — the settlement-line placement, one control up. It says
 *   what the kind does to the reader's money, never what the kind *is*: four definitions would
 *   tell the reader nothing they did not know; these are four rules of the app they cannot
 *   guess.
 * - Every chosen row reserves TWO lines, so the field height is constant and nothing below the
 *   picker ever shifts.
 * - The order is MANUAL_ACCOUNT_KINDS itself — savings, checking, card, broker, debt, the new kind
 *   last, so whoever knows the picker finds their old row in its old place. A linked account's
 *   card passes `kinds` with one row more at the end, the payment service (#1395); the create form
 *   and the statement import pass nothing, because on a hand-kept account that kind does nothing.
 */
export function KindPicker<K extends AccountKind>({
  value,
  onChange,
  idPrefix,
  kinds,
}: {
  value: K;
  onChange: (kind: K) => void;
  idPrefix: string;
  /** The rows, in order; the manual list when omitted. */
  kinds?: readonly K[];
}) {
  const t = useT();
  const rows: readonly AccountKind[] = kinds ?? MANUAL_ACCOUNT_KINDS;

  const label = (kind: AccountKind) =>
    kind === "savings"
      ? t("accountsPanel.savingsAccount")
      : kind === "checking"
        ? t("accountsPanel.checkingAccount")
        : kind === "card"
          ? t("accountsPanel.cardAccount")
          : kind === "broker"
            ? t("accountsPanel.brokerAccount")
            : kind === "debt"
              ? t("accountsPanel.debtAccount")
              : t("accountsPanel.paymentServiceAccount");

  const consequence = (kind: AccountKind) => kindConsequenceText(t, kind);

  return (
    // One field, not four blocks: the same shell as the IBAN and balance fields below it.
    <div
      role="radiogroup"
      aria-label={t("accountsPanel.accountType")}
      className="overflow-hidden rounded-[10px] border border-[color:var(--ctl-line)] bg-ctl-bg"
    >
      {rows.map((kind, index) => {
        const chosen = kind === value;
        return (
          <button
            key={kind}
            type="button"
            role="radio"
            aria-checked={chosen}
            id={`${idPrefix}-kind-${kind}`}
            onClick={() => onChange(kind as K)}
            className={cn(
              "flex w-full items-start gap-[10px] px-[13px] py-[10px] text-left transition-colors",
              index > 0 && "border-t border-border-soft",
              chosen ? "bg-bg-elevated" : "hover:bg-bg-elevated/40",
            )}
          >
            <span
              aria-hidden
              className={cn(
                "mt-[1px] flex h-[18px] w-[18px] flex-none items-center justify-center rounded-full border",
                chosen ? "border-text-primary bg-text-primary" : "border-border-strong",
              )}
            >
              {chosen && <Check size={12} strokeWidth={2.6} className="text-bg-surface" />}
            </span>
            <span className="min-w-0 flex-1">
              <span
                className={cn(
                  "block text-[13px] leading-[20px]",
                  chosen ? "font-semibold text-text-primary" : "text-text-secondary",
                )}
              >
                {label(kind)}
              </span>
              {/* Two lines reserved whenever chosen — the field's total height is a constant. */}
              {chosen && (
                <span className="block min-h-[31px] text-[11.5px] leading-[1.35] text-text-muted">
                  {consequence(kind)}
                </span>
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * The consequence line's text, one source for every surface that shows it. The retype row
 * renders the SAME sentence, word for word — her ruling: no second variant and no second
 * translation round.
 */
function kindConsequenceText(t: ReturnType<typeof useT>, kind: AccountKind): string {
  return kind === "savings"
    ? t("accountsPanel.kindConsequence.savings")
    : kind === "checking"
      ? t("accountsPanel.kindConsequence.checking")
      : kind === "card"
        ? t("accountsPanel.kindConsequence.card")
        : kind === "broker"
          ? t("accountsPanel.kindConsequence.broker")
          : kind === "debt"
            ? t("accountsPanel.kindConsequence.debt")
            : t("accountsPanel.kindConsequence.paymentService");
}
