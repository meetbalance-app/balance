"use client";

import React, { useState, useRef, useId } from "react";
import { Trash2, History } from "lucide-react";
import {
  useUpdateInvestment,
  useDeleteInvestment,
  useUpoImport,
  useInvestmentSnapshots,
  useAddInvestmentSnapshot,
} from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { valueAge } from "@/lib/freshness";
import { writePreference } from "@/lib/reader-prefs";
import { ValueHistoryList } from "../value-history-list";
import { DateInput } from "@/components/ui/date-input";
import { HoldingReadRow } from "../holding-read-row";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useT } from "@/lib/i18n/context";
import { cn, formatDateTime, formatEur } from "@/lib/utils";
import { todayIso } from "@/lib/dates";
import type { Investment, InvestmentKind, PensionType } from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { MoneyInput } from "@/components/ui/money-input";
import { CostBasisField } from "./cost-basis-field";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

/* THE ROWS AND THE RULES OF ONE KIND OF ITEM, a holding. The page around them — the one list of
   Assets & liabilities, its Add, its figure and its bar — is `assets-and-investments.tsx` since
   #1820 put the holdings and the assets in one list; what is here is what a holding is on its own.

   NO CRYPTO, and that is the point of this list (#1221). Coins have one home, a wallet under Crypto
   wallets read from its address, and a holding typed here was a second entry for the same coins:
   both counted in net worth, and nothing on either screen said which one was meant.

   NO REAL ESTATE EITHER, and for the same reason (#1820, the owner's of 30 September 2026). A house
   has one home, Property on Assets & liabilities, beside the mortgage on it — and since this list
   moved onto that page the two doors stood one screen apart. A holding that already carries the
   kind keeps it: nothing converts it, and its own picker still shows it (`kindsFor`). */
export const INVESTMENT_KINDS: InvestmentKind[] = ["stock", "etf", "fund", "pension", "other"];

/** The kinds a holding's own picker offers: the offered ones, after the kind it already has when
 *  that is one no longer offered — a Radix select whose value is in none of its items draws an
 *  empty trigger, and the holding would read as having no kind at all. */
function kindsFor(current: InvestmentKind): InvestmentKind[] {
  return INVESTMENT_KINDS.includes(current) ? INVESTMENT_KINDS : [current, ...INVESTMENT_KINDS];
}

const PENSION_TYPES: PensionType[] = [
  "ouderdomspensioen",
  "lijfrente",
  "orv",
  "werkgeverspensioen",
];
const SELECT_NONE = "__none__";

/* WHY THE PENSION IMPORT REFUSED A FILE, in the reader's words (#1641). The server names the
   reason with a code beside its own English sentence, and each code has a sentence here; a failure
   that names none (the holding gone, the server down) keeps the general line. */
const UPO_REFUSALS: Record<string, string> = {
  "upo.too_large": "settings.investments.upoRefused.tooLarge",
  "upo.unreadable": "settings.investments.upoRefused.unreadable",
  "upo.empty": "settings.investments.upoRefused.empty",
  "upo.columns_missing": "settings.investments.upoRefused.columnsMissing",
  "upo.date_invalid": "settings.investments.upoRefused.dateInvalid",
  "upo.amount_ambiguous": "settings.investments.upoRefused.amountAmbiguous",
  "upo.amount_invalid": "settings.investments.upoRefused.amountInvalid",
  "upo.payout_invalid": "settings.investments.upoRefused.payoutInvalid",
  "upo.amount_off_grid": "settings.investments.upoRefused.amountOffGrid",
  "upo.payout_off_grid": "settings.investments.upoRefused.payoutOffGrid",
};

/** The kinds that carry an ISIN and a number of units — her nota names this list by name. It is
 *  module-scope now because the drawer has to know it too, not just the row. */
const TRADEABLE_KINDS: InvestmentKind[] = ["stock", "etf", "fund"];

/**
 * SIX MONTHS, AND IT IS THE ONE NUMBER THIS SCREEN IS ABOUT — her ruling of 16 September, panel 22.
 *
 * Since #557 nobody but the reader writes an investment's value, so an untouched figure is exactly
 * as old as the day it was typed. `valueAge` already holds the one definition of how old a stamp
 * is — its own threshold is thirty days, which is a different question about the same field — so
 * this takes its DAYS and lays her threshold over them rather than starting a second way to read a
 * date.
 *
 * WHOLE MONTHS, because the marker says how many: a pill reading "behind" and nothing else makes
 * the reader open the row to find out how far behind.
 */
const STALE_MONTHS = 6;
const DAYS_PER_MONTH = 365.25 / 12;

/** Whole months this value has been standing, or null while it is still current. */
export function staleMonths(iso: string | null | undefined): number | null {
  const { days } = valueAge(iso);
  if (days == null) return null;
  const months = Math.floor(days / DAYS_PER_MONTH);
  return months >= STALE_MONTHS ? months : null;
}

/**
 * HER MARKER: warn ink on warn-soft, and the WORDS carry it. The clock in the row only tints
 * along — that is one colour on one icon, and it answers the thing the marker was asked for: a
 * holding that is behind has to be findable without opening anything.
 */
function StaleMarker({ months, className }: { months: number; className?: string }) {
  const t = useT();
  return (
    <span
      className={cn(
        "label-micro shrink-0 rounded-full bg-warn-soft px-2.5 py-1 text-warn",
        className,
      )}
    >
      {t("settings.investments.stale", { count: months })}
    </span>
  );
}

/**
 * The dated series a holding's value actually is, and the one place to add to it.
 *
 * SINCE #557 NOBODY ELSE WRITES THIS NUMBER. A price service used to fill it in, so an untouched
 * figure was still a current one; now an untouched figure is exactly as old as the day it was
 * typed. The help page has said for weeks that "the largest class on this card can be the least
 * current thing on it" — about a staleness the app gave nobody the means to see. The list of dates
 * is that means: one number cannot tell you how old it is, and a series can.
 *
 * THE DELTA SITS BESIDE THE AMOUNT, NOT UNDER IT, and it is the movement since the observation
 * BELOW it in the list — the list is newest-first, so each row says what changed since the one
 * before. It is a history line rather than an answer, so both figures take the `row` notation.
 *
 * The query is the one the row above already runs for its delete count, under the same key, so
 * opening this costs no request.
 */
function SnapshotPanel({
  investment,
  marker,
}: {
  investment: Investment;
  marker?: React.ReactNode;
}) {
  const t = useT();
  const { data: snapshots = [], isLoading } = useInvestmentSnapshots(investment.id);
  const add = useAddInvestmentSnapshot();
  // The installation's day (#1799). A value written down after midnight defaulted to the day
  // before, which is the one date a reader would never have chosen.
  const [asOf, setAsOf] = useState(() => todayIso());
  const [value, setValue] = useState("");
  // Her answer B1 of 24 September 2026: an unreadable figure is refused under the field.
  const [refused, setRefused] = useState(false);
  const refusalId = useId();

  const submit = () => {
    const parsed = parseMoney(value, getActiveBcp47());
    if (parsed === null) {
      setRefused(true);
      return;
    }
    if (!asOf) return;
    add.mutate({ id: investment.id, body: { snapshot_date: asOf, value: parsed } });
    setValue("");
  };

  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <span className="label-micro">{t("settings.investments.asOf")}</span>
          <DateInput
            value={asOf}
            onChange={setAsOf}
            aria-label={t("settings.investments.asOf")}
            className="w-40"
          />
        </div>
        <label className="flex flex-col gap-1">
          <span className="label-micro">{t("settings.investments.valueLabel")}</span>
          <MoneyInput
            value={value}
            onValueChange={(raw) => {
              setValue(raw);
              setRefused(false);
            }}
            aria-invalid={refused || undefined}
            aria-describedby={refused ? refusalId : undefined}
            className={cn(
              "w-32 rounded-input border border-border bg-bg-surface px-2 py-1.5 text-right text-sm",
              refused && REFUSED_RING,
            )}
          />
        </label>
        <button
          onClick={submit}
          disabled={add.isPending || !value}
          className="rounded-input bg-brand px-3 py-1.5 text-sm font-medium text-white disabled:opacity-[var(--disabled-opacity)]"
        >
          {t("settings.investments.addValuation")}
        </button>
        {/* THE LADE IS WHERE IT WAITS for the kinds with no date in the row, and it lands beside
          the one control that ends the staleness rather than above the list of old ones. */}
        {marker ? <span className="ml-auto self-center">{marker}</span> : null}
      </div>
      {refused && <FieldRefusal id={refusalId}>{t("common.amountUnreadable")}</FieldRefusal>}

      {isLoading ? null : snapshots.length === 0 ? (
        <p className="mt-3 text-xs text-text-muted">{t("settings.investments.noHistory")}</p>
      ) : (
        /* ONE SNAPSHOT AT A TIME (#1089, the owner's decision of 20 September 2026): the rows
           are the shared list — date, figure, difference, `upo_import` named where a row came
           from a pension overview — with a pencil and a cross per row; the writes are the
           list's own. The backend keeps the holding's value on the newest snapshot that remains. */
        <ValueHistoryList
          kind="investment"
          itemId={investment.id}
          currency={investment.currency}
          rows={snapshots.map((s) => ({
            id: s.id,
            date: s.snapshot_date,
            value: s.value,
            source: s.source,
          }))}
        />
      )}
    </div>
  );
}

/**
 * ONE LINE PER HOLDING, AND THE ONE YOU CLICK OPENS — her panel 35, and it replaces a row that was
 * a permanently open form. Her diagnosis in her own words: *"Een lijst waarin je niet kunt zien wat
 * groot is, is geen overzicht maar een archief."* Nine holdings used to be nine forms, five fields
 * and five labels each, and € 100.000 was exactly as hard to find as € 4.850.
 *
 * WHAT CARRIES THE SIZE IS THE BAR, not the amount. The share of your wealth is the thing the list
 * could not show, so it is drawn rather than written: 44x3 on `--c-border-soft`, filled with `--c1`,
 * one colour for every row. Her own note on why it is not a colour per kind: the bar measures SIZE,
 * and the kind already stands beside it as a word.
 *
 * THE SHARE IS CONVERTED BEFORE IT IS DIVIDED: the holding's `value_base` over the page's total,
 * both the server's in the base (#1850). A withheld one draws no bar and no percentage.
 */
export function InvestmentRow({
  investment,
  share,
  grouped = false,
  isOpen,
  onOpen,
  onClose,
}: {
  investment: Investment;
  /** This holding's part of the page's own total, 0–1, or null when a rate is missing. */
  share: number | null;
  /** In a grouped list (her 35b) the group head says the kind, so the row does not. */
  grouped?: boolean;
  isOpen: boolean;
  onOpen: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const update = useUpdateInvestment();
  const del = useDeleteInvestment();
  const upoImport = useUpoImport();
  const [showHistory, setShowHistory] = useState(false);
  const { data: snapshots } = useInvestmentSnapshots(
    investment.kind === "pension" ? investment.id : "",
  );
  const [name, setName] = useState(investment.name);
  // IN THE READER'S OWN NOTATION (#1576): `String(n)` wrote a point, and in Dutch `parseMoney`
  // read "1.234" back as a thousand, so every save of the row made a quantity of 1,234 into 1234.
  const [value, setValue] = useState(formatNumberInput(investment.current_value));
  // Her answer B1 of 24 September 2026: which of this row's amounts could not be read.
  const [refused, setRefused] = useState({
    value: false,
    costBasis: false,
    payout: false,
    quantity: false,
  });
  const refusalId = useId();
  const [quantity, setQuantity] = useState(formatNumberInput(investment.quantity));
  const [isin, setIsin] = useState(investment.isin ?? "");
  // THE PURCHASE PRICE (#1088, owner's decision of 19 September 2026, form A): money, drafted and
  // parsed like the value; empty clears it. No purchase date, deliberately.
  const [costBasis, setCostBasis] = useState(formatNumberInput(investment.cost_basis));
  const [upoMsg, setUpoMsg] = useState<string | null>(null);
  const confirm = useConfirm();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const showTickerFields = TRADEABLE_KINDS.includes(investment.kind);
  const months = staleMonths(investment.last_valued);

  /* ESCAPE CLOSES WITHOUT SAVING — hers, in as many words. The draft state above is seeded from the
     holding and thrown away on close, so nothing typed since the row opened is written. That is why
     this row commits on a button and no longer on blur: with a discard, save has to be a moment the
     reader can point at. */
  const closeWithoutSaving = () => {
    setName(investment.name);
    setValue(formatNumberInput(investment.current_value));
    setQuantity(formatNumberInput(investment.quantity));
    setIsin(investment.isin ?? "");
    setCostBasis(formatNumberInput(investment.cost_basis));
    setRefused({ value: false, costBasis: false, payout: false, quantity: false });
    setShowHistory(false);
    onClose();
  };

  /* ONE SAVE FOR THE ROW, and it sends only what the reader actually changed. `current_value` is
     money: it is parsed with the reader's own separators and refused when it is not a number,
     rather than defaulting to zero — a holding silently worth €0 is the defect #565 closed.
     REFUSED OUT LOUD, her answer B1 of 24 September 2026: the figure used to be dropped and the row
     closed, which reads as saved. Now nothing is sent, the row stays open, and the field says so. */
  const saveRow = () => {
    const unreadable = (raw: string) =>
      raw.trim() !== "" && parseMoney(raw, getActiveBcp47()) === null;
    // The payout saves on its own blur, which a click on Save fires first: a payout it could not
    // read keeps the row open too, or the row would close over the refusal and read as saved.
    // A quantity it cannot read is refused the same way (#1576): it used to be dropped.
    const quantityUnreadable = showTickerFields && unreadable(quantity);
    if (refused.payout || unreadable(value) || unreadable(costBasis) || quantityUnreadable) {
      setRefused((r) => ({
        ...r,
        value: unreadable(value),
        costBasis: unreadable(costBasis),
        quantity: quantityUnreadable,
      }));
      return;
    }
    const body: Record<string, unknown> = {};
    const trimmedName = name.trim();
    if (trimmedName && trimmedName !== investment.name) body.name = trimmedName;

    const parsedValue = parseMoney(value, getActiveBcp47());
    if (parsedValue != null && parsedValue !== investment.current_value) {
      body.current_value = parsedValue;
    }

    if (showTickerFields) {
      const nextIsin = isin.trim() || null;
      if (nextIsin !== (investment.isin ?? null)) body.isin = nextIsin;

      const rawQuantity = quantity.trim();
      if (rawQuantity === "") {
        if (investment.quantity != null) body.quantity = null;
      } else {
        const parsedQuantity = parseMoney(rawQuantity, getActiveBcp47());
        if (parsedQuantity !== null && parsedQuantity !== investment.quantity) {
          body.quantity = parsedQuantity;
        }
      }
    }

    const rawCostBasis = costBasis.trim();
    if (rawCostBasis === "") {
      if (investment.cost_basis != null) body.cost_basis = null;
    } else {
      const parsedCostBasis = parseMoney(rawCostBasis, getActiveBcp47());
      if (parsedCostBasis != null && parsedCostBasis !== investment.cost_basis) {
        body.cost_basis = parsedCostBasis;
      }
    }
    if (Object.keys(body).length > 0) update.mutate({ id: investment.id, body });
    setShowHistory(false);
    onClose();
  };

  const handleUpoFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUpoMsg(null);
    upoImport.mutate(
      { id: investment.id, file },
      {
        // The answer is the snapshots the file wrote (#1641). This added `imported` and `updated`,
        // which the answer never held, and the line read "NaN snapshots imported".
        onSuccess: (written) => {
          setUpoMsg(t("settings.investments.upoSuccess", { count: written.length }));
        },
        onError: (err) => {
          const key = err instanceof ApiError && err.code ? UPO_REFUSALS[err.code] : undefined;
          setUpoMsg(key ? t(key) : t("settings.investments.upoError"));
        },
      },
    );
    e.target.value = "";
  };

  // R14 — dialog, not undo: DELETE /investments/{id} takes the whole dated snapshot history with
  // it, and re-creating the investment starts an empty one, so there is no honest rollback to
  // offer. Name what goes; use the snapshot count when the row already knows it (pension rows).
  const handleDelete = async () => {
    const snapshotCount = snapshots?.length ?? 0;
    const ok = await confirm({
      title: t("settings.investments.deleteTitle", { name: investment.name }),
      message: snapshotCount
        ? t("settings.investments.deleteConfirmCount", { count: snapshotCount })
        : t("settings.investments.deleteConfirm"),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    if (!ok) return;
    del.mutate(investment.id);
  };

  /* THE SECOND LINE OF THE READ ROW: the kind as a word, then what identifies the holding. Her
     drawing puts an ISIN there for a tradeable one and the wallet address for a crypto holding;
     since #1221 there is no crypto holding here — a wallet lives under Crypto wallets, address and
     all — so the ISIN is the one identifier, and a row without one simply shows nothing. The
     separator only exists when both sides do. */
  const identifier = investment.isin?.trim() || null;

  if (!isOpen) {
    return (
      <HoldingReadRow
        name={investment.name}
        kindLabel={grouped ? undefined : t(`settings.investments.kind.${investment.kind}`)}
        identifier={identifier}
        amount={
          <span className="num">
            {formatEur(investment.current_value, "sum", investment.currency)}
          </span>
        }
        share={share}
        /* HER PILL, AND IT IS THE ONE THAT WAS ALREADY BUILT. Her first brief asked for a new one
          reading "4 weken oud"; her correction of 18 September withdrew it — under a six-month
          threshold a four-week pill never appears, and the words exist already. */
        pill={months != null ? <StaleMarker months={months} /> : null}
        onOpen={onOpen}
      />
    );
  }

  return (
    /* THE OPEN ROW IS FULL-BLEED INSIDE THE CARD — hers: `margin: 0 -24px; padding: 0 24px`, so the
      tint runs edge to edge and the open row reads as a state of the card rather than a box inside
      it. `--cp` is the card's own padding, so this stays right if that ever moves. It is written
      `calc(var(--cp-x)*-1)`, and BOTH halves of that were measured rather than assumed. The
      leading-dash form `-mx-[var(--cp)]` does not generate a rule for an arbitrary value that is a
      variable. And `--cp` is not a length: it is `22px var(--cp-x) 20px`, the padding SHORTHAND,
      so `px-[var(--cp)]` and `calc(var(--cp)*-1)` are both invalid and compute to 0 — measured on
      the running build as `margin-left: 0px` and `padding-left: 0px`, with the row 914px wide
      inside a 964px card. `--cp-x` is the horizontal component on its own, and it is 24px, which
      is her number exactly.

      HER TINT IS A RELATIONSHIP, NOT A NUMBER, and here the number does not survive the move. She
      says "grond een tint donkerder" and gives #F7F4EF, which is a step down from the #FCFAF6 card
      her light column assumes. Our card is #F8F5EE, so measured on the running build her value came
      out at #F7F4EF against #F8F5EE — one unit per channel, which is not a step, it is nothing. So
      the row takes `--c-bg-elevated` (#F0ECE3), which IS a step off this card, and the fields go
      back up to `--c-bg-field` — her own arrangement, where a field is a tile lying on the tint. */
    <div className="mx-[calc(var(--cp-x)*-1)] border-b border-border-soft bg-bg-elevated px-[var(--cp-x)] py-[14px] last:border-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-text-primary">{investment.name}</p>
          <p className="mt-[3px] text-[11.5px] text-text-subtle">{t("common.openHint")}</p>
        </div>
        {/* WHERE THE ICON COLUMN WENT. It used to stand on every read row; her panel takes it off
          the quiet list and puts both actions here, with words beside the glyphs. */}
        <div className="flex flex-none items-center gap-2">
          <button
            type="button"
            onClick={() => setShowHistory((s) => !s)}
            aria-expanded={showHistory}
            className="btn-ghost text-xs"
          >
            <History size={14} />
            {t("settings.investments.history")}
          </button>
          <button
            type="button"
            onClick={handleDelete}
            className="btn-ghost text-xs text-text-expense hover:text-expense"
          >
            <Trash2 size={14} />
            {t("common.delete")}
          </button>
        </div>
      </div>

      {/* HER GRID: four columns, name and ISIN spanning two, gap 14px 16px. */}
      <div className="mt-[14px] grid grid-cols-1 gap-x-4 gap-y-[14px] sm:grid-cols-4">
        <label className="space-y-1 sm:col-span-2">
          <p className="label-micro">{t("settings.investments.namePlaceholder")}</p>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px] text-text-primary"
          />
        </label>
        <label className="space-y-1">
          <p className="label-micro">{t("common.investmentType")}</p>
          <Select
            value={investment.kind}
            onValueChange={(next) =>
              update.mutate({ id: investment.id, body: { kind: next as InvestmentKind } })
            }
          >
            <SelectTrigger
              className="h-9 w-full bg-bg-field text-[13px] text-text-secondary"
              aria-label={t("common.investmentType")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {kindsFor(investment.kind).map((k) => (
                <SelectItem key={k} value={k}>
                  {t(`settings.investments.kind.${k}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <div>
          <label className="block space-y-1">
            <p className="label-micro">{t("settings.investments.valuePlaceholder")}</p>
            <MoneyInput
              value={value}
              onValueChange={(raw) => {
                setValue(raw);
                setRefused((r) => ({ ...r, value: false }));
              }}
              aria-invalid={refused.value || undefined}
              aria-describedby={refused.value ? `${refusalId}-value` : undefined}
              className={cn(
                "w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-left text-[13px] sm:text-right",
                refused.value && REFUSED_RING,
              )}
            />
          </label>
          {refused.value && (
            <FieldRefusal id={`${refusalId}-value`}>{t("common.amountUnreadable")}</FieldRefusal>
          )}
        </div>
        <CostBasisField
          value={costBasis}
          onValueChange={(raw) => {
            setCostBasis(raw);
            setRefused((r) => ({ ...r, costBasis: false }));
          }}
          refusalId={refused.costBasis ? `${refusalId}-cost` : undefined}
          className="w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-left text-[13px] sm:text-right"
        />
        {showTickerFields ? (
          <>
            <label className="space-y-1 sm:col-span-2">
              <p className="label-micro">{t("settings.investments.isin")}</p>
              <input
                value={isin}
                onChange={(e) => setIsin(e.target.value.toUpperCase())}
                placeholder="IE00B3RBWM25"
                maxLength={12}
                className="w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 font-mono text-[13px] uppercase"
              />
            </label>
            <div>
              <label className="block space-y-1">
                <p className="label-micro">{t("settings.investments.quantity")}</p>
                {/* TEXT, like the value beside it (#1576): a number field hands over "1.234"
                  whatever the reader typed, and in Dutch that is read back as a thousand. */}
                <MoneyInput
                  value={quantity}
                  onValueChange={(raw) => {
                    setQuantity(raw);
                    setRefused((r) => ({ ...r, quantity: false }));
                  }}
                  placeholder="0"
                  aria-invalid={refused.quantity || undefined}
                  aria-describedby={refused.quantity ? `${refusalId}-quantity` : undefined}
                  className={cn(
                    "w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-left text-[13px] sm:text-right",
                    refused.quantity && REFUSED_RING,
                  )}
                />
              </label>
              {refused.quantity && (
                <FieldRefusal id={`${refusalId}-quantity`}>
                  {t("common.numberUnreadable")}
                </FieldRefusal>
              )}
            </div>
          </>
        ) : null}
        <div className="flex items-end justify-end gap-2 sm:col-span-4">
          <button type="button" onClick={closeWithoutSaving} className="btn-ghost text-xs">
            {t("settings.manualAccounts.cancel")}
          </button>
          <button
            type="button"
            onClick={saveRow}
            disabled={update.isPending}
            className={cn("btn-primary text-xs", update.isPending && "is-waiting")}
          >
            {t("common.save")}
          </button>
        </div>
      </div>

      {/* HER ONDERREGEL: the exact time this value was set. It used to stand on every read row; on
        a quiet list it is noise, and here it is the thing you need to decide whether to overwrite
        the figure by hand. The key is still called `lastSynced` because it exists in twenty-two
        languages; since #557 nobody but the reader writes this number. `last_valued` is LOCAL wall
        time, so it is parsed here: `formatDateTime` reads a string as UTC (#1379). */}
      {investment.last_valued && (
        <p className="mt-[14px] text-[11.5px] text-text-subtle">
          {t("settings.investments.lastSynced")}: {formatDateTime(new Date(investment.last_valued))}
        </p>
      )}

      {/* THE PENSION BLOCK IS NOT IN HER PANEL AND IT DOES NOT GO. A pension holding carries five
        more fields and a UPO import; her open row draws five fields for every kind. Dropping them
        would take editable data off the screen, so they keep the shape they had — below her grid,
        behind the same hairline — and the question goes back to her. */}
      {investment.kind === "pension" && (
        <div className="mt-[14px] space-y-2.5 border-t border-border pt-[14px]">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              placeholder={t("settings.investments.pensionProvider")}
              defaultValue={investment.pension_provider ?? ""}
              onBlur={(e) => {
                const v = e.target.value.trim() || null;
                if (v !== (investment.pension_provider ?? null)) {
                  update.mutate({ id: investment.id, body: { pension_provider: v } });
                }
              }}
              className="rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px]"
            />
            <Select
              value={investment.pension_type ?? SELECT_NONE}
              onValueChange={(next) =>
                update.mutate({
                  id: investment.id,
                  body: {
                    pension_type: (next === SELECT_NONE ? null : next) as PensionType | null,
                  },
                })
              }
            >
              <SelectTrigger
                className="h-9 w-full bg-bg-field text-[13px] text-text-muted"
                aria-label={t("settings.investments.pensionTypePlaceholder")}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={SELECT_NONE}>
                  {t("settings.investments.pensionTypePlaceholder")}
                </SelectItem>
                {PENSION_TYPES.map((pt) => (
                  <SelectItem key={pt} value={pt}>
                    {t(`settings.investments.pensionType.${pt}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              type="number"
              placeholder={t("settings.investments.retirementAge")}
              defaultValue={investment.retirement_age ?? ""}
              onBlur={(e) => {
                const v = Number(e.target.value) || null;
                if (v !== (investment.retirement_age ?? null)) {
                  update.mutate({ id: investment.id, body: { retirement_age: v } });
                }
              }}
              className="rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px]"
            />
            {/* TEXT, not a number field (#574): this is money, and a comma never reached the
              handler. It stays uncontrolled — `defaultValue` and a read at blur — because there is
              nothing to keep in step while it is being typed. */}
            <div>
              <input
                type="text"
                inputMode="decimal"
                placeholder={t("settings.investments.expectedPayout")}
                defaultValue={formatNumberInput(investment.expected_monthly_payout)}
                onChange={() => setRefused((r) => ({ ...r, payout: false }))}
                onBlur={(e) => {
                  const raw = e.target.value.trim();
                  const v = raw === "" ? null : parseMoney(raw, getActiveBcp47());
                  /* UNREADABLE IS NOT EMPTY — her answer B1 of 24 September 2026. It parsed to
                     null, differed from the stored payout and was sent as "no payout", clearing it
                     without a word. Empty still clears it; unreadable is refused. */
                  if (raw !== "" && v === null) {
                    setRefused((r) => ({ ...r, payout: true }));
                    return;
                  }
                  if (v !== (investment.expected_monthly_payout ?? null)) {
                    update.mutate({ id: investment.id, body: { expected_monthly_payout: v } });
                  }
                }}
                aria-invalid={refused.payout || undefined}
                aria-describedby={refused.payout ? `${refusalId}-payout` : undefined}
                className={cn(
                  "w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px]",
                  refused.payout && REFUSED_RING,
                )}
              />
              {refused.payout && (
                <FieldRefusal id={`${refusalId}-payout`}>
                  {t("common.amountUnreadable")}
                </FieldRefusal>
              )}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv"
              onChange={handleUpoFile}
              className="hidden"
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={upoImport.isPending}
              className={cn(
                "btn-ghost text-xs flex items-center gap-1",
                upoImport.isPending && "is-waiting",
              )}
            >
              {/* Her house rule B of 17 September: a settings button row carries words. */}
              {t("settings.investments.upoImport")}
              {investment.upo_year ? ` (${investment.upo_year})` : ""}
            </button>
            {upoMsg && <span className="text-xs text-text-muted">{upoMsg}</span>}
            {snapshots && snapshots.length > 0 && (
              <span className="text-xs text-text-muted">
                {t("settings.investments.snapshotCount", { count: snapshots.length })}
              </span>
            )}
          </div>
        </div>
      )}

      {showHistory && <SnapshotPanel investment={investment} />}
    </div>
  );
}

/* WHAT MAKES "ONCE" TRUE IS NOT THIS KEY. The notice can only fire on a save whose pre-save list
   was EMPTY, and that emptiness is server truth in SQLite — not browser state. Once one holding
   exists, `length === 0` is false on every device and after every restart, forever. This flag only
   guards a repeat within one browser: delete everything, add again, same session. Written the way
   the app-lock onboarding writes its own, failures ignored. */
const FIRST_VALUE_NOTICE_KEY = "balance.investments.first-value-notice.v1";

export function noticeAlreadyShown(): boolean {
  try {
    return window.localStorage.getItem(FIRST_VALUE_NOTICE_KEY) === "1";
  } catch {
    return false;
  }
}

export function rememberNotice(): void {
  /* A DISMISSAL IS THE READER'S, and this one used to be the browser's. The comment above this
     flag said it "only guards a repeat within one browser" — written as an accepted limit rather
     than a decision. Since 30 August 2026 it is a decision, and it runs the other way: thirty
     rows of "I dismissed that" already travelled between devices and this was one of the two that
     did not. `writePreference` keeps the local mirror and hands the same fact to the server. */
  void writePreference("investments.first-value-notice", "1");
}
