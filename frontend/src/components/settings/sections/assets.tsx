"use client";

import { useId, useState, type ReactNode } from "react";
import { History, Trash2 } from "lucide-react";
import {
  useUpdateManualAsset,
  useDeleteManualAsset,
  useAssetValuations,
  useAddAssetValuation,
} from "@/hooks/use-api";
import { HoldingReadRow } from "../holding-read-row";
import { ValueHistoryList } from "../value-history-list";
import { DateInput } from "@/components/ui/date-input";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useT } from "@/lib/i18n/context";
import { cn, formatEur } from "@/lib/utils";
import { installationToday, todayIso } from "@/lib/dates";
import type { ManualAsset, ManualAssetKind } from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectGroup,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { MoneyInput } from "@/components/ui/money-input";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

/* THE ROWS AND THE RULES OF ONE KIND OF ITEM. The page around them — the one list, its Add, its
   figure and its bar — is `assets-and-investments.tsx` since #1820 put the holdings in the same
   list; what is here is what an asset is on its own. */
export const ASSET_KINDS: ManualAssetKind[] = [
  "property",
  "vehicle",
  "valuable",
  "cash",
  "receivable",
  "other_asset",
];
export const LIABILITY_KINDS: ManualAssetKind[] = ["mortgage", "loan", "credit", "other_liability"];

/**
 * WHEN A VALUE OF THIS KIND HAS GONE STALE — her panel 22, confirmed by the owner on 16 September:
 * property and valuables 12 months, a vehicle 6, cash and money owed 1, and every liability 1.
 *
 * A FULL `Record` rather than a lookup with a default, so a kind added to `ManualAssetKind` fails
 * the type-check here instead of quietly never ageing. `other_asset` is the one kind her list does
 * not name; it sits with the slow-moving group until she says otherwise.
 */
export const AGING_MONTHS: Record<ManualAssetKind, number> = {
  property: 12,
  valuable: 12,
  other_asset: 12,
  vehicle: 6,
  cash: 1,
  receivable: 1,
  mortgage: 1,
  loan: 1,
  credit: 1,
  other_liability: 1,
};

/**
 * The age of a value in her words: months up to 24, whole years above it, rounded down.
 *
 * HER PANEL 35d, AND SHE GIVES THE REASON: *"Waarom niet alles in maanden: een WOZ van 2019 wordt
 * dan '84 maanden', en dat is een rekensom in plaats van een mededeling."* The boundary is 24 and
 * it is inclusive of the month form below it — 23 months stays 23 months, 24 becomes 2 years.
 * The month form is the key panel 6 already uses for the same marker; the year form is the one
 * new key, opening on the same words so the two do not read as two different markers.
 */
export function ageLabel(months: number, t: ReturnType<typeof useT>): string {
  return months < 24
    ? t("settings.assets.outOfDate", { count: months })
    : t("settings.assets.outOfDateYears", { count: Math.floor(months / 12) });
}

/**
 * Whole months between a dated observation and today, on the LOCAL calendar.
 *
 * The parts are read off the ISO string rather than through `new Date(asOf)`, which parses a bare
 * date as UTC midnight and is a day early for the first hours of every local day here. Whole
 * months only: a value dated the 20th turns one month old on the 20th, not on the 1st.
 */
export function wholeMonthsSince(asOf: string, today: Date = installationToday()): number | null {
  const [year, month, day] = asOf.split("-").map(Number);
  if (!year || !month || !day) return null;
  const months = (today.getFullYear() - year) * 12 + (today.getMonth() + 1 - month);
  return today.getDate() < day ? months - 1 : months;
}

/**
 * TEN EQUAL CHOICES OF WHICH FOUR SUBTRACT — the thing you had to know instead of read.
 *
 * `LIABILITY_KINDS` is the backend's single source of truth for asset-vs-liability, and it never
 * reached the reader: the picker listed all ten flat, in one run, with nothing to say that
 * choosing "Mortgage" turns the number negative. Somebody entering a house and a mortgage has to
 * already understand the model to use it, which is the opposite of what a picker is for.
 *
 * The group headings name what each group HOLDS — Assets, Investments, Debts — her A12 of 5 October
 * 2026: with the holdings as a third group, a heading naming the consequence no longer told them
 * apart, since a holding adds too.
 *
 * `middle` is a group between the two, and only the one Add of the page passes it: the holdings'
 * kinds (#1820). A row's own picker leaves it out, because an asset cannot become a holding — the
 * two are different records on the server.
 */
export function KindOptions({ t, middle }: { t: ReturnType<typeof useT>; middle?: ReactNode }) {
  return (
    <>
      <SelectGroup>
        <SelectLabel>{t("settings.assets.groupAdds")}</SelectLabel>
        {ASSET_KINDS.map((k) => (
          <SelectItem key={k} value={k}>
            {t(`settings.assets.kind.${k}`)}
          </SelectItem>
        ))}
      </SelectGroup>
      {middle}
      <SelectGroup>
        <SelectLabel>{t("settings.assets.groupSubtracts")}</SelectLabel>
        {LIABILITY_KINDS.map((k) => (
          <SelectItem key={k} value={k}>
            {t(`settings.assets.kind.${k}`)}
          </SelectItem>
        ))}
      </SelectGroup>
    </>
  );
}

/** Dated-value history + "add this year's value" entry for one asset. The backend records a dated
 *  ManualAssetValuation and promotes it to current_value when it is the newest — so this doubles as
 *  the yearly WOZ tracker for a property (no new table). */
function ValuationPanel({ asset }: { asset: ManualAsset }) {
  const t = useT();
  const { data: valuations = [], isLoading } = useAssetValuations(asset.id);
  const add = useAddAssetValuation();
  // The installation's day (#1799) — a valuation entered after midnight defaulted to the day before.
  const [asOf, setAsOf] = useState(() => todayIso());
  const [val, setVal] = useState("");
  // Her answer B1 of 24 September 2026: an unreadable figure is refused under the field.
  const [refused, setRefused] = useState(false);
  const refusalId = useId();

  const submit = () => {
    const parsed = parseMoney(val, getActiveBcp47());
    if (parsed === null) {
      setRefused(true);
      return;
    }
    if (!asOf) return;
    add.mutate({ id: asset.id, body: { as_of: asOf, value: parsed } });
    setVal("");
  };

  /* HER AGING MARKER (panel 7, thresholds settled in panel 22), AND IT STAYS IN THE DRAWER — her
     answer 35d of 18 September 2026: *"De pil in de lade — Blijft"*, the block says that you must
     act and the drawer is where you do it; and *"de lade zegt hoe oud"* (her answer on the pill in
     the drawer, the same day). The newest `as_of` is the only figure that says how old a value is
     (`last_valued` is stamped today on every write), and the endpoint orders the list newest-first,
     so that is index 0. Months, never money: no amount is read here, rounded or compared. */
  const threshold = AGING_MONTHS[asset.kind];
  const age = valuations[0] ? wholeMonthsSince(valuations[0].as_of) : null;
  const behindBy = threshold !== undefined && age !== null && age >= threshold ? age : null;

  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <span className="label-micro">{t("settings.assets.asOf")}</span>
          <DateInput
            value={asOf}
            onChange={setAsOf}
            aria-label={t("settings.assets.asOf")}
            className="w-40"
          />
        </div>
        <label className="flex flex-col gap-1">
          <span className="label-micro">{t("settings.assets.valueLabel")}</span>
          <MoneyInput
            value={val}
            onValueChange={(raw) => {
              setVal(raw);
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
          disabled={add.isPending || !val}
          className="rounded-input bg-brand px-3 py-1.5 text-sm font-medium text-white disabled:opacity-[var(--disabled-opacity)]"
        >
          {t("settings.assets.addValuation")}
        </button>
        {behindBy !== null ? (
          /* HER PILL, on the line of the button that answers it, pushed to the far end. It carries
            the REAL AGE, her rule of 35d — months up to 24, whole years from there (`ageLabel`) —
            so a mortgage three months behind reads "Behind · 3 months", as the block under the
            list does, and never the one month its kind is judged on (#2064). Warn ink on
            warn-soft, the pill the rest of settings uses for a state that must stay up.

            NO KIND IN THE WORDS — her answer 14: the kind is already in the row, and ten new words
            to repeat it there is too expensive. */
          <span className="label-micro ml-auto shrink-0 rounded-full bg-warn-soft px-2.5 py-1 text-warn">
            {ageLabel(behindBy, t)}
          </span>
        ) : null}
      </div>
      {refused && <FieldRefusal id={refusalId}>{t("common.amountUnreadable")}</FieldRefusal>}

      {isLoading ? null : valuations.length === 0 ? (
        <p className="mt-3 text-xs text-text-muted">{t("settings.assets.noHistory")}</p>
      ) : (
        /* ONE OBSERVATION AT A TIME (#1089, the owner's decision of 20 September 2026): the
           rows are the shared list — date, figure, difference, the source where it says
           something — with a pencil and a cross per row; the writes are the list's own. The
           backend keeps the item's current value on the newest observation that remains. */
        <ValueHistoryList
          kind="asset"
          itemId={asset.id}
          currency={asset.currency}
          rows={valuations.map((v) => ({
            id: v.id,
            date: v.as_of,
            value: v.value,
            source: v.source,
          }))}
        />
      )}
    </div>
  );
}

/**
 * ONE LINE PER THING YOU OWN OR OWE — her panel 35, step 6: *"Bezittingen en Crypto volgen.
 * Dezelfde familie, dezelfde vorm."* The read line is the shared one; what this topic adds is a
 * direction, and her answers of 18 September settle both halves of it.
 *
 * THE MINUS IS REQUIRED HERE AND FORBIDDEN ELSEWHERE, and the rule is hers (17 August, recorded at
 * design-system.md:964): a sign exists to distinguish direction in a column where both directions
 * occur. On a card of credit-card balances it does not — there the noun does the work. Panel 35
 * puts assets and liabilities in ONE 132px column, so both directions occur in it, so the glyph
 * carries information and the sign is obligatory. Her words: *"Zonder teken is een bedrag daar een
 * blokkade, geen detail."*
 *
 * AND NOT IN RED. *"Een schuld is hier geen uitzondering maar een soort, en in een kolom waar dat
 * gewoon voorkomt is kleur ruis. Het teken doet het werk."* So the amount stays ink and the kind
 * word stays beside it — the sign says which way, the word says what it is.
 *
 * THE STORED VALUE IS NEVER NEGATIVE. `current_value` is `ge=0` at the schema and the ORM says so
 * in a sentence ("always stored as a positive number ... whether it adds to or subtracts from net
 * worth follows from `kind`"). The minus is a presentation negation at this one call site, and
 * `formatEur` already owns the glyph: it forces U+2212 and puts the sign in front of the symbol —
 * "−€ 1.902", never "€ −1.902" — which is her F1 exactly, and `check-amount-sign.mjs` holds it.
 */
export function ManualAssetRow({
  asset,
  share,
  grouped = false,
  isOpen,
  onOpen,
  onClose,
}: {
  asset: ManualAsset;
  /** Its size as a part of everything on this page, 0–1, or null when no rate can say. */
  share: number | null;
  /** In a grouped list (her 35b, step 4) the group head says the kind, so the row does not. */
  grouped?: boolean;
  isOpen: boolean;
  onOpen: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const update = useUpdateManualAsset();
  const del = useDeleteManualAsset();
  const [name, setName] = useState(asset.name);
  const [value, setValue] = useState(formatNumberInput(asset.current_value));
  const [refused, setRefused] = useState(false);
  const refusalId = useId();
  const [showHistory, setShowHistory] = useState(false);
  const confirm = useConfirm();
  const { data: valuations } = useAssetValuations(asset.id, showHistory);

  /* ESCAPE CLOSES WITHOUT SAVING, so the draft is seeded from the asset and thrown away on close.
     That is why this row commits on a button and no longer on blur. */
  const closeWithoutSaving = () => {
    setName(asset.name);
    setValue(formatNumberInput(asset.current_value));
    setRefused(false);
    setShowHistory(false);
    onClose();
  };

  /* ONE SAVE FOR THE ROW, sending only what changed. The value is money: parsed with the reader's
     own separators and refused when it is not a number, never defaulted to zero.
     REFUSED OUT LOUD, her answer B1 of 24 September 2026: the figure used to be dropped and the row
     closed, which reads as saved. Now nothing is sent, the row stays open, and the field says so. */
  const saveRow = () => {
    const body: Record<string, unknown> = {};
    const trimmedName = name.trim();
    if (trimmedName && trimmedName !== asset.name) body.name = trimmedName;

    const parsedValue = parseMoney(value, getActiveBcp47());
    if (value.trim() !== "" && parsedValue === null) {
      setRefused(true);
      return;
    }
    if (parsedValue != null && parsedValue !== asset.current_value) {
      body.current_value = parsedValue;
    }

    if (Object.keys(body).length > 0) update.mutate({ id: asset.id, body });
    setShowHistory(false);
    onClose();
  };

  // Deleting takes the dated history with it and there is no endpoint that can put it back, so
  // this one keeps a real confirmation and names the loss.
  const handleDelete = async () => {
    const historyCount = valuations?.length ?? 0;
    const ok = await confirm({
      title: t("settings.assets.deleteTitle", { name: asset.name }),
      message: historyCount
        ? t("settings.assets.deleteConfirmCount", { count: historyCount })
        : t("settings.assets.deleteConfirm"),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    if (!ok) return;
    del.mutate(asset.id);
  };

  if (!isOpen) {
    return (
      <HoldingReadRow
        name={asset.name}
        kindLabel={grouped ? undefined : t(`settings.assets.kind.${asset.kind}`)}
        amount={
          <span className="num">
            {formatEur(
              asset.is_liability && asset.current_value !== null
                ? -asset.current_value
                : asset.current_value,
              "sum",
              asset.currency,
            )}
          </span>
        }
        share={share}
        owed={asset.is_liability}
        /* NO PILL ON A QUIET ROW, and it is her decision, not a missing date: the row has
          `latest_as_of` since #1218, and her answer 35d of 18 September 2026, written knowing that
          field is cheap, reads *"Een pil per rij — Blijft weg. Dezelfde klasse feit N keer
          afdrukken, en het blok doet het al één keer."* The block under the list counts and names
          what is behind; the pill with the real age is in `ValuationPanel`. */
        onOpen={onOpen}
      />
    );
  }

  return (
    <div className="mx-[calc(var(--cp-x)*-1)] border-b border-border-soft bg-bg-elevated px-[var(--cp-x)] py-[14px] last:border-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-text-primary">{asset.name}</p>
          <p className="mt-[3px] text-[11.5px] text-text-subtle">{t("common.openHint")}</p>
        </div>
        <div className="flex flex-none items-center gap-2">
          <button
            type="button"
            onClick={() => setShowHistory((s) => !s)}
            aria-expanded={showHistory}
            className="btn-ghost text-xs"
          >
            <History size={14} />
            {t("settings.assets.history")}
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

      <div className="mt-[14px] grid grid-cols-1 gap-x-4 gap-y-[14px] sm:grid-cols-4">
        <label className="space-y-1 sm:col-span-2">
          <p className="label-micro">{t("settings.assets.nameLabel")}</p>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("settings.assets.namePlaceholder")}
            className="w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px] text-text-primary"
          />
        </label>
        <label className="space-y-1">
          <p className="label-micro">{t("settings.assets.kindLabel")}</p>
          <Select
            value={asset.kind}
            onValueChange={(v) =>
              update.mutate({ id: asset.id, body: { kind: v as ManualAssetKind } })
            }
          >
            <SelectTrigger
              className="h-9 w-full bg-bg-field text-[13px] text-text-secondary"
              aria-label={t("settings.assets.kindLabel")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <KindOptions t={t} />
            </SelectContent>
          </Select>
        </label>
        <div>
          <label className="block space-y-1">
            <p className="label-micro">{t("settings.assets.valueLabel")}</p>
            <MoneyInput
              value={value}
              onValueChange={(raw) => {
                setValue(raw);
                setRefused(false);
              }}
              aria-invalid={refused || undefined}
              aria-describedby={refused ? refusalId : undefined}
              className={cn(
                "w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-left text-[13px] sm:text-right",
                refused && REFUSED_RING,
              )}
            />
          </label>
          {refused && <FieldRefusal id={refusalId}>{t("common.amountUnreadable")}</FieldRefusal>}
        </div>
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

      {/* THE VALUATION PANEL IS WHERE THE AGE IS SAID, with her per-kind ageing pill: "de lade
        zegt hoe oud" (her answer of 18 September 2026); the block says that you must act. */}
      {showHistory && <ValuationPanel asset={asset} />}
    </div>
  );
}
