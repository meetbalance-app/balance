"use client";

import type { ReactNode } from "react";
import { useState } from "react";
import { AlertCircle } from "lucide-react";
import { useCreateAccount } from "@/hooks/use-api";
import { useInstallationRegion } from "@/hooks/queries/region";
import { useT } from "@/lib/i18n/context";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { ManualAccountCreate } from "@/lib/types";
import { cn, groupIban } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { bankFromIban, ibanCheckDigitsValid } from "@/lib/iban";
import { PanelPrimaryButton, PanelSecondaryButton, PanelSection } from "@/components/ui/side-panel";
import { useFxReady } from "@/hooks/use-fx-ready";
import { Emphasised } from "@/components/ui/emphasised";
import { formatBalanceInput, parseBalanceInput } from "@/lib/money-input";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";
import { CRYPTO_CURRENCY_CODES } from "@/lib/types";

import { type ManualAccountKind } from "@/lib/account-kinds";
import { KindPicker } from "./kind-picker";
import { DateInput } from "@/components/ui/date-input";
import { todayIso } from "@/lib/dates";
/**
 * The currencies this form may OFFER — the ones the app has a rate for, and no others.
 *
 * HER RULING OF 13 AUGUST: a dropdown is a promise. Someone picks CHF, makes a savings account,
 * and then sees a dash on their total — the app invited them to create something it cannot add
 * up. That is a different failure from a bank sending AED, which the reader never asked for and
 * which honestly becomes a dash. What a person CHOOSES has to work; what a machine delivers has
 * to be tolerated.
 *
 * IT WAS THREE HAND-WRITTEN VALUES — EUR, USD, GBP — while the rate table covered thirty-two.
 * A reader with a Swiss, Norwegian or Swedish savings account could not create one, and a
 * dropdown does not show what is missing from it, so nothing on screen could ever reveal that
 * the app was narrower than its own FX support. The list now comes from the rate table, so it
 * grows with the ECB feed instead of with a commit — the same reasoning as the bank register:
 * data, not a table.
 *
 * Crypto is excluded: a savings account is not held in bitcoin, and those two rates come from a
 * different source. `CRYPTO_CURRENCY_CODES` is the one list of which those are.
 *
 * ORDER, hers: EUR, USD and GBP first, the installation's base before them (#1851), then the rest
 * alphabetically — the shape of "recent" in the category picker. Thirty-two is long enough to scroll.
 */
const PREFERRED_FIRST = ["EUR", "USD", "GBP"];

function offerableCurrencies(
  rates: Record<string, number> | undefined,
  withoutAQuote: readonly string[] = [],
): string[] {
  const crypto = new Set<string>(CRYPTO_CURRENCY_CODES);
  const codes = Object.keys(rates ?? {}).filter(
    (c) => !crypto.has(c) && !withoutAQuote.includes(c),
  );
  // The base first (#1851), which needs no rate to be true, so the form offers it before they land.
  const preferred = [...new Set([getBaseCurrency(), ...PREFERRED_FIRST])];
  const known = [getBaseCurrency(), ...(codes.length > 0 ? codes : PREFERRED_FIRST)];
  const rest = [...new Set(known)].filter((c) => !preferred.includes(c)).sort();
  return [...preferred.filter((c) => known.includes(c)), ...rest];
}

function getDefaultNameByKind(kind: ManualAccountKind, t: (key: string) => string): string {
  if (kind === "savings") return t("accounts.defaultNameSavings");
  if (kind === "card") return t("accounts.defaultNameCard");
  if (kind === "broker") return t("accounts.defaultNameBroker");
  if (kind === "debt") return t("accounts.defaultNameDebt");
  return t("accounts.defaultNameChecking");
}

/**
 * HER D2, and the form did not have to change to become it.
 *
 * She draws "Rekening toevoegen" as a standalone 404px dialog — head with a serif title and a
 * round close, the six fields, then Annuleren / Toevoegen. We had built the same six fields as a
 * SECTION inside the accounts panel, which is the one structural difference the measurement kept
 * reporting and could not bridge: her form against our list panel, sharing one word.
 *
 * The owner ruled it goes her way. So the fields stay exactly as they are and only their chrome
 * moves: `chrome="dialog"` drops the PanelSection wrapper and its label, because the dialog's own
 * head already says "Rekening toevoegen" and saying it twice is worse than either.
 */
export function ManualAccountForm({
  onClose,
  chrome = "panel",
}: {
  onClose: () => void;
  chrome?: "panel" | "dialog";
}) {
  const t = useT();
  // The offerable list is the rate table, so it grows with the ECB feed. `useFxReady` with no
  // currencies asks for nothing and simply hands the rates over.
  const { rates: fxRates, withoutAQuote } = useFxReady([]);
  const { mutate, isPending, error } = useCreateAccount();
  const { data: region } = useInstallationRegion();
  const [form, setForm] = useState<ManualAccountCreate>({
    account_kind: "savings",
    iban: "",
    // EMPTY, because the hint under the field offers to name it and an offer you have to erase
    // first is not an offer. The kind's name is the placeholder, and the backend applies exactly
    // that default when the field arrives blank (`(body.name or "").strip() or default_name`).
    name: "",
    balance: 0,
    // TODAY, FILLED IN RATHER THAN ASSUMED (#634). The reader who is looking at their bank app
    // right now touches nothing; the one working from a statement that arrived late changes one
    // field. The old wording promised a fixed "today" and the anchor silently was one — which is
    // the bug this field closes, one layer up.
    balance_as_of: todayIso(),
    // UNSET until chosen: the account then starts in the installation's country's currency, the
    // one the backend applies when none is sent (#1799) — dollars in the US, euros in the euro area.
    is_own_account: true,
  });

  const [balanceText, setBalanceText] = useState(() => formatBalanceInput(0));

  const selectedKind: ManualAccountKind = (form.account_kind ?? "savings") as ManualAccountKind;
  /* EIGHT, NOT FIFTEEN, AND IT WAS NEVER A CHECK. Fifteen is the length of the shortest IBAN, so
     the gate passed "XXXXXXXXXXXXXXX" and refused "B77401964" — an ING sub-savings number, which
     is what a reader of this form actually holds: it offers "savings accounts or cash that does
     not run through Enable Banking", and neither of those comes with an IBAN. The column was
     built for that too — the sync writes a provider account-uid here when the bank sends no IBAN.
     Eight is the floor `transfer_matcher._resolve_from_text` already sets on its name fallback,
     for the same reason: this value is tested as a bare substring of a description, and a
     two-character key matches almost any sentence. The checksum line below still waits for
     fifteen, so a short account number draws no red. */
  /* A LOAN IS MONEY OWED (#1332). Net worth adds balances as they stand, so a loan typed as 15000
     added fifteen thousand. The form refuses it with a sentence instead of flipping the sign: the
     figure stored is the figure the reader typed. The backend refuses it too. */
  const positiveDebt = selectedKind === "debt" && (form.balance ?? 0) > 0.005;
  /* A BALANCE THAT CANNOT BE READ IS REFUSED, NOT ZEROED (her answer B1, and the owner's "a letter
     is an error", 24 September 2026). The blur used to rewrite it to 0,00, which then saved. */
  const unreadableBalance = balanceText.trim() !== "" && parseBalanceInput(balanceText) === null;
  const [balanceRefused, setBalanceRefused] = useState(false);
  const valid = form.iban.trim().length >= 8 && !positiveDebt && !unreadableBalance;

  const setAccountKind = (nextKind: ManualAccountKind) => {
    setForm((current) => {
      const currentKind: ManualAccountKind = (current.account_kind ??
        "savings") as ManualAccountKind;
      const currentDefaultName = getDefaultNameByKind(currentKind, t);
      const nextDefaultName = getDefaultNameByKind(nextKind, t);
      const currentName = current.name ?? "";
      const shouldReplaceName =
        currentName.trim().length === 0 || currentName === currentDefaultName;

      return {
        ...current,
        account_kind: nextKind,
        name: shouldReplaceName ? nextDefaultName : currentName,
        is_own_account: true,
      };
    });
  };

  /* Nothing is said until there is enough to judge — a red warning on the second character is a
     scold, not a check. Fifteen is the shortest IBAN in use. */
  const typedIban = form.iban.replace(/\s+/g, "");
  const ibanState =
    typedIban.length < 15
      ? null
      : { ok: ibanCheckDigitsValid(typedIban), bank: bankFromIban(typedIban) };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!valid) return;

    const trimmedName = (form.name ?? "").trim();

    mutate(
      {
        ...form,
        account_kind: selectedKind,
        iban: form.iban.trim().toUpperCase(),
        name: trimmedName || undefined,
      },
      { onSuccess: onClose },
    );
  };

  // The panel's own field vocabulary — a fully rounded control on --ctl-bg with the control
  // hairline, at the panel's 12.5px. Sizes from v3.5 componenten §1, same as every other block
  // in here; this form used to carry a set of its own (10px radius, 14px type, a filled block
  // button), which is what made it read as pasted in from somewhere else.
  const fieldClass =
    "w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[8px] text-[13px] text-text-primary transition-colors placeholder:text-text-muted focus:border-accent";

  /* One wrapper or none. A single field stack rendered into either chrome, so the dialog and the
     panel cannot drift into two different forms.

     A FUNCTION CALL, NOT A COMPONENT — and the difference destroyed keystrokes. This was
     `const Chrome = ({ children }) => ...`, a component type born fresh on every render: React
     reconciles by type identity, so each keystroke's setForm remounted the entire field stack,
     and the input under the reader's cursor was replaced mid-word with focus falling on the
     floor. Typing an IBAN meant re-clicking the field per character; pasting was the only way
     through, which is how it shipped unnoticed. `wrap(...)` returns plain elements whose types
     (div / PanelSection) are stable, so nothing remounts. */
  const wrap = (children: ReactNode) =>
    chrome === "dialog" ? (
      <div className="flex flex-col gap-[14px]">{children}</div>
    ) : (
      <PanelSection label={t("accountsPanel.addAccount")}>{children}</PanelSection>
    );

  return (
    <form onSubmit={submit}>
      {wrap(
        <>
          <div className="flex flex-col gap-[6px]">
            <span className="text-[10.5px] text-text-muted">{t("accountsPanel.accountType")}</span>
            {/* HER LIST, NOT A SEGMENT — `Balance - soortkiezer.dc.html` (ref nr. 20). The
            segment died on a measurement: at 384px inner width a pill gets 94px and
            "Brokerrekening" needs 99, and the Greek word for savings account (35 characters)
            truncates at any size. Both cases are in her drawing. One shared component renders
            the picker here, in settings (which renders this same form) and in the statement
            import, so the SET and the FORM can no longer drift apart. */}
            <KindPicker
              value={selectedKind}
              onChange={(kind) => setAccountKind(kind)}
              idPrefix="manual-account"
            />
          </div>

          <div className="flex flex-col gap-[6px]">
            {/* THE WORD, NOT AN ASTERISK — her note on the D2 sheet says exactly that: "verplicht —
            het woord staat er, niet een sterretje". An asterisk is a convention that has to be
            learned and is announced as "star" by a screen reader; the word is the same width of
            ink and says itself. She draws it right-aligned on the label's own row. */}
            <div className="flex items-baseline justify-between gap-2">
              <label className="text-[10.5px] text-text-muted" htmlFor="manual-iban">
                {t("accountsPanel.iban")}
              </label>
              {/* --ink3 and not --ink4: tokens.css marks subtle DECORATIVE, never load-bearing
              text (R3), and a word that decides whether the form can be submitted is carrying
              its own weight. */}
              <span className="text-[10.5px] text-text-muted">{t("common.required")}</span>
            </div>
            <input
              id="manual-iban"
              value={groupIban(form.iban)}
              onChange={(e) => setForm((f) => ({ ...f, iban: e.target.value.replace(/\s+/g, "") }))}
              placeholder={groupIban(t("accounts.ibanPlaceholder"))}
              className={cn(fieldClass, "font-mono tabular")}
            />
            {/* D2-2 · AN IBAN CHECKS ITSELF, and it says so while you type. A mistyped one used to
            be discovered after pressing Add, by a failure arriving from somewhere else. The bank
            name comes from the four letters after the check digits where those are known, and is
            simply absent where they are not — a wrong bank name would be worse than none. */}
            {ibanState && (
              <p
                className={cn(
                  "text-[10.5px] leading-[1.5]",
                  ibanState.ok ? "text-income" : "text-expense",
                )}
              >
                {ibanState.ok ? "✓ " : "⚠ "}
                {ibanState.bank ? `${ibanState.bank} · ` : ""}
                {ibanState.ok ? t("accountsPanel.ibanCheckOk") : t("accountsPanel.ibanCheckFailed")}
              </p>
            )}
          </div>

          <div className="flex flex-col gap-[6px]">
            <label className="text-[10.5px] text-text-muted" htmlFor="manual-name">
              {t("accountsPanel.name")}
            </label>
            <input
              id="manual-name"
              value={form.name ?? ""}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              placeholder={getDefaultNameByKind(selectedKind, t)}
              className={fieldClass}
            />
            {/* The hint NAMES the name it would give: "leave it empty and we'll call it X, after
            the kind". A sentence about "an automatic name based on the chosen type" describes a
            mechanism; this one shows the result, and it follows the segment above it. */}
            <Emphasised
              className="text-[10.5px] leading-[1.5] text-text-muted"
              text={t("accountsPanel.nameHint", { kind: getDefaultNameByKind(selectedKind, t) })}
            />
          </div>

          <div className="flex flex-col gap-[6px]">
            <label className="text-[10.5px] text-text-muted" htmlFor="manual-balance">
              {t("accountsPanel.currentBalance")}
            </label>
            <div className="flex items-center gap-2">
              {/* D2-5 · NO SPINNERS. A balance is typed from a statement, never stepped up by a
              cent, and the arrows invite exactly the wrong gesture on the one field where being
              off by one is the whole problem. The euro sign lives INSIDE the field, so the amount
              reads as money rather than as a number that happens to sit near a symbol. */}
              <span className="relative min-w-0 flex-1">
                {/* NO SIZE OF ITS OWN — it inherits the field's. See account-card.tsx. */}
                <span className="pointer-events-none absolute left-[13px] top-1/2 -translate-y-1/2 text-text-muted">
                  €
                </span>
                <input
                  id="manual-balance"
                  type="text"
                  inputMode="decimal"
                  /* TWO DECIMALS, ALSO ON ZERO: "0" is a count and this field only holds money.
                  The value is kept as TEXT while it is being typed — bound to the number it
                  rewrote "12,50" to "12.5" mid-keystroke, in a notation the reader does not
                  use. Same pair of helpers as the account card, now that they are one. */
                  value={balanceText}
                  onChange={(e) => {
                    setBalanceText(e.target.value);
                    setBalanceRefused(false);
                    setForm((f) => ({ ...f, balance: parseBalanceInput(e.target.value) ?? 0 }));
                  }}
                  onBlur={() => {
                    if (unreadableBalance) {
                      setBalanceRefused(true);
                      return;
                    }
                    setBalanceText(
                      formatBalanceInput(form.balance ?? 0, form.currency ?? region?.currency),
                    );
                  }}
                  aria-invalid={balanceRefused || undefined}
                  aria-describedby={balanceRefused ? "manual-balance-refused" : undefined}
                  className={cn(
                    fieldClass,
                    "num tabular pl-[28px] text-right font-serif",
                    balanceRefused && REFUSED_RING,
                  )}
                />
              </span>
              {/* The width lives on a wrapper, not on the trigger: SelectTrigger's own base class
                sets `w-full`, and a `w-[96px]` passed in loses that race — the currency box then
                took the whole row and squeezed the amount into a circle. */}
              <span className="w-[96px] flex-none">
                <Select
                  value={form.currency ?? region?.currency ?? getBaseCurrency()}
                  onValueChange={(value) => setForm((f) => ({ ...f, currency: value }))}
                >
                  <SelectTrigger className="h-[35px] rounded-full border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] text-[13px]">
                    <SelectValue placeholder={t("accounts.currencyPlaceholder")} />
                  </SelectTrigger>
                  <SelectContent>
                    {offerableCurrencies(fxRates, withoutAQuote).map((currency) => (
                      <SelectItem key={currency} value={currency}>
                        {currency}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </span>
            </div>
            {balanceRefused && (
              <FieldRefusal id="manual-balance-refused">
                {t("common.amountUnreadable")}
              </FieldRefusal>
            )}
            {/* THE PROMISE HAS TO FOLLOW THE KIND (#594). "Later transactions count from here" is
              true of a savings, current or broker account: a transfer from the bank moves the
              balance from the figure typed here. It is NOT true of a card, and the repair is why —
              a payment into a card settles a debt rather than arriving as money, so the transfer
              pass deliberately leaves a card's balance alone. Printing the general sentence over a
              card selection promises a mechanism that will never run. */}
            {/* THE DATE FOLLOWS THE KIND, for the same reason the sentence does (#594). A
              transfer from the bank moves a savings, current or broker balance from the figure
              typed here, so the day that figure is true for decides what counts. A card's balance
              is never moved by the pass at all, so a date field there would ask for something no
              mechanism reads. */}
            {selectedKind !== "card" && (
              <div className="mt-[9px] flex items-center gap-2">
                <label className="flex-none text-[10.5px] text-text-muted" htmlFor="manual-as-of">
                  {t("accountsPanel.balanceAsOf")}
                </label>
                <span className="min-w-0 flex-1">
                  <DateInput
                    value={form.balance_as_of ?? todayIso()}
                    onChange={(value) => setForm((f) => ({ ...f, balance_as_of: value }))}
                    max={todayIso()}
                    aria-label={t("accountsPanel.balanceAsOf")}
                  />
                </span>
              </div>
            )}
            <p className="text-[10.5px] leading-[1.5] text-text-muted">
              {t(
                selectedKind === "card"
                  ? "accountsPanel.balanceHintCard"
                  : selectedKind === "debt"
                    ? "accountsPanel.balanceHintDebt"
                    : "accountsPanel.balanceHint",
              )}
            </p>
            {positiveDebt && (
              <p className="flex items-center gap-1.5 text-[11.5px] text-expense" role="alert">
                <AlertCircle size={12} />
                {t("accountsPanel.debtMustBeNegative")}
              </p>
            )}
          </div>

          {/* D2-6 · THE WHOLE BLOCK IS THE TARGET, and the consequence stands under the label
          instead of in brackets behind it. A 13px checkbox with a sentence beside it made the
          sentence the reachable part and the box the aim. */}
          <label className="flex cursor-pointer select-none items-start gap-[10px] rounded-[11px] border border-border bg-bg-tint px-[13px] py-[11px] text-[11.5px] text-text-secondary">
            <input
              type="checkbox"
              checked={form.is_own_account ?? true}
              onChange={(e) => setForm((f) => ({ ...f, is_own_account: e.target.checked }))}
              className="mt-[1px] h-[15px] w-[15px] flex-none rounded-[4px] accent-accent"
            />
            <span className="flex flex-col gap-[3px]">
              <span className="text-text-primary">{t("accountsPanel.ownAccountForm")}</span>
              <span className="text-[10.5px] leading-[1.45] text-text-muted">
                {(form.is_own_account ?? true)
                  ? t("accountsPanel.ownAccountOn")
                  : t("accountsPanel.ownAccountOff")}
              </span>
            </span>
          </label>

          {error && (
            /* The reader gets the translated sentence, not the backend's own English one
               (#646/#654). The error object itself is untouched — only its text stops being
               what the reader is shown. */
            <p className="flex items-center gap-1.5 text-[11.5px] text-expense">
              <AlertCircle size={12} />
              {t("settings.manualAccounts.createFailed")}
            </p>
          )}

          {/* Primary right, secondary beside it — the panel's footer order, held to inside a
            block as well. This is not the panel's ONE save: the panel it sits in reads rather
            than edits and has no footer, so the block that creates something owns its own. */}
          <div className="flex items-center justify-end gap-2 pt-[2px]">
            <PanelSecondaryButton onClick={onClose}>{t("common.cancel")}</PanelSecondaryButton>
            <PanelPrimaryButton type="submit" disabled={!valid || isPending}>
              {isPending ? t("common.saving") : t("common.add")}
            </PanelPrimaryButton>
          </div>
        </>,
      )}
    </form>
  );
}
