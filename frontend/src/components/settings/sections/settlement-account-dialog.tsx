"use client";

import { useState } from "react";

import { DialogShell } from "@/components/ui/dialog-shell";
import { useSettlementCandidates, useUpdateAccount } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { cn, formatDate, formatEur } from "@/lib/utils";

/**
 * "Which payment settles this card?" — issue #413.
 *
 * ONE DIALOG, TWO DOORS. The notification brings the reader straight here, and so does the account
 * row in Settings; those are two ways into the same place, not two forms. The fact being captured
 * is the issuer's collection IBAN, which nobody can guess — Enable Banking never sends it, and
 * matching on the amount alone was measured to marry a card refund to an unrelated payment.
 *
 * THE LIST, NOT THE FIELD, and the reason is not that it is less typing. A reader recognises a
 * payment they made; they do not recognise an IBAN, so they cannot see a typo in one — and a wrong
 * IBAN fails silently, by never matching anything again. Choosing from their own transactions is
 * self-checking.
 *
 * THE FIELD STILL HAS TO EXIST, for exactly one case: a new card has never been paid, so there is
 * nothing to recognise. Then the dialog opens ON the field with the reason above it, rather than
 * showing an empty list and leaving the reader to work out that emptiness was the answer.
 */
export function SettlementAccountDialog({
  account,
  onClose,
}: {
  account: AccountRead;
  onClose: () => void;
}) {
  const t = useT();
  const update = useUpdateAccount();
  const { data: candidates, isLoading } = useSettlementCandidates(account.id);
  const [typed, setTyped] = useState("");
  // The typed field is opened deliberately, or by there being nothing to choose from. Loading is
  // not "nothing to choose from": deciding before the answer arrives would flash the second door
  // at every reader who has candidates.
  const [typingByChoice, setTypingByChoice] = useState(false);
  const empty = !isLoading && (candidates?.length ?? 0) === 0;
  const typing = typingByChoice || empty;
  const [payee, setPayee] = useState(account.settlement_payee ?? "");
  const payeeTrimmed = payee.trim();
  // The backend's rule, so the reader is told here rather than by a save that did nothing: a payee
  // is compared by its letters and digits, and fewer than four is no key that can match (#2507).
  const payeeTooShort =
    payeeTrimmed !== "" && payeeTrimmed.replace(/[^\p{L}\p{N}]/gu, "").length < 4;
  const payeeChanged = payeeTrimmed !== (account.settlement_payee ?? "");

  // "I don't know yet" — withdrawing the answer, not deleting anything (#413).
  //
  // WHY IT EXISTS, and it is not rarity. A reader who pointed at the WRONG payment and does not
  // know the right one leaves the app in the worst of the three states: no notification, no line
  // on the tile, and figures quietly too high. That is worse than unanswered, because unanswered
  // announces itself. Without a way out, the only repair is to point at some other payment —
  // replacing one wrong fact with another.
  //
  // Empty clears it on the backend, and the card returns to the state that speaks for itself.
  function withdraw() {
    update.mutate({ id: account.id, body: { settlement_iban: "" } });
    onClose();
  }

  // Empty clears it: the card goes back to what only its category can name (#2000).
  function savePayee() {
    if (!payeeChanged || payeeTooShort) return;
    update.mutate({ id: account.id, body: { settlement_payee: payeeTrimmed } });
    onClose();
  }

  function save(iban: string) {
    const trimmed = iban.trim();
    if (!trimmed) return;
    update.mutate({ id: account.id, body: { settlement_iban: trimmed } });
    onClose();
  }

  return (
    <DialogShell onClose={onClose} ariaLabel={t("settlement.title")} size="confirm">
      <div className="p-5">
        <h2 className="font-serif text-[17px] leading-[1.2] text-text-primary">
          {t("settlement.title")}
        </h2>

        {typing ? (
          <div className="mt-3">
            {/* The reason comes FIRST when the list is empty. An empty list explains nothing; the
                sentence is what tells the reader why they are being asked to type. */}
            <p className="mt-1 text-[13px] leading-snug text-text-muted">
              {empty ? t("settlement.noneFound") : t("settlement.typeHint")}
            </p>
            <input
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder={t("settlement.ibanPlaceholder")}
              aria-label={t("settlement.ibanLabel")}
              className="mt-2 h-9 w-full rounded-input border border-border bg-bg-surface px-3 text-sm"
            />
            {/* Only when there is an answer to take back: on an unanswered card there is nothing
                to withdraw, and an option to leave a field empty on an empty field is not an
                option. No bin, no red, no confirmation — nothing is destroyed, a question goes
                back to unanswered, and a confirmation would claim something was at stake.
                The control says what you choose; the line under it says what that means. */}
            {account.settlement_iban && (
              <div className="mt-3">
                <button
                  type="button"
                  onClick={withdraw}
                  className="text-[11.5px] text-text-muted underline-offset-2 hover:underline"
                >
                  {t("settlement.dontKnowYet")}
                </button>
                <p className="mt-[2px] text-[11.5px] leading-[1.4] text-text-muted">
                  {t("settlement.dontKnowYetConsequence")}
                </p>
              </div>
            )}
            <div className="mt-3 flex justify-end gap-2">
              <button type="button" onClick={onClose} className="btn-ghost h-8 px-3 text-sm">
                {t("settlement.cancel")}
              </button>
              <button
                type="button"
                onClick={() => save(typed)}
                disabled={!typed.trim()}
                className="btn-primary h-8 px-3 text-sm"
              >
                {t("settlement.save")}
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-3">
            <ul className="flex flex-col gap-1">
              {(candidates ?? []).map((c) => (
                <li key={c.counterparty_iban}>
                  {/* The WHOLE row is the target, not a control at its end: the reader is picking
                      the payment they recognise, so the payment is the thing to press. */}
                  <button
                    type="button"
                    onClick={() => save(c.counterparty_iban)}
                    className={cn(
                      "flex w-full items-center justify-between gap-3 rounded-input border",
                      "border-border bg-bg-elevated/40 px-3 py-2 text-left",
                      "hover:bg-bg-elevated",
                    )}
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-sm text-text-primary">
                        {c.counterparty_name ?? c.counterparty_iban}
                      </span>
                      <span className="block text-[11.5px] text-text-muted">
                        {formatDate(c.last_date)}
                      </span>
                    </span>
                    {/* EXACT, not "row". A row amount drops the cents, and recognition is the
                        whole mechanism here: the reader is matching this against a line on their
                        statement, where € 312,40 and € 312 are different payments. */}
                    <span className="num tabular flex-shrink-0 text-sm text-text-primary">
                      {formatEur(c.last_amount, "exact", c.currency)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {/* Quiet, and not a second button beside the first: it is the way out for one case,
                not an equal choice. */}
            <button
              type="button"
              onClick={() => setTypingByChoice(true)}
              className="mt-3 text-[11.5px] text-text-muted underline-offset-2 hover:underline"
            >
              {t("settlement.typeItMyself")}
            </button>
            {/* Only when there is an answer to take back: on an unanswered card there is nothing
                to withdraw, and an option to leave a field empty on an empty field is not an
                option. No bin, no red, no confirmation — nothing is destroyed, a question goes
                back to unanswered, and a confirmation would claim something was at stake.
                The control says what you choose; the line under it says what that means. */}
            {account.settlement_iban && (
              <div className="mt-3">
                <button
                  type="button"
                  onClick={withdraw}
                  className="text-[11.5px] text-text-muted underline-offset-2 hover:underline"
                >
                  {t("settlement.dontKnowYet")}
                </button>
                <p className="mt-[2px] text-[11.5px] leading-[1.4] text-text-muted">
                  {t("settlement.dontKnowYetConsequence")}
                </p>
              </div>
            )}
          </div>
        )}

        {/* THE PAYEE, FOR A PAYMENT NO IBAN NAMES (#2507). A card in the United States is paid to an
            issuer without an IBAN, so the list above has nothing to offer and the field above has
            nothing to take. What the payment does name is its payee, the line the reader sees on
            the paying account. Beside the IBAN, not instead of it: a reader with both can give both,
            and Safe to spend then keeps that payment out of the bills whatever its category. */}
        <div className="mt-4 border-t border-border pt-3">
          <p className="text-[11.5px] leading-[1.4] text-text-muted">{t("settlement.payeeHint")}</p>
          <div className="mt-2 flex gap-2">
            <input
              value={payee}
              onChange={(e) => setPayee(e.target.value)}
              placeholder={t("settlement.payeePlaceholder")}
              aria-label={t("settlement.payeeLabel")}
              maxLength={140}
              className="h-9 min-w-0 flex-1 rounded-input border border-border bg-bg-surface px-3 text-sm"
            />
            <button
              type="button"
              onClick={savePayee}
              disabled={!payeeChanged || payeeTooShort}
              className="btn-ghost h-9 px-3 text-sm"
            >
              {t("settlement.savePayee")}
            </button>
          </div>
          {payeeTooShort && (
            <p className="mt-[2px] text-[11.5px] leading-[1.4] text-text-muted">
              {t("settlement.payeeTooShort")}
            </p>
          )}
        </div>
      </div>
    </DialogShell>
  );
}
