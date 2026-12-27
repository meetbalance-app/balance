"use client";

import { useState } from "react";
import { AlertTriangle, Check, Copy, Info, RotateCcw, X } from "lucide-react";
import { cn, formatDate, formatEur, utcStamp } from "@/lib/utils";
import { instantIsoDate } from "@/lib/dates";
import { Emphasised } from "@/components/ui/emphasised";
import { cleanDescription, differenceIn, rowDiffers, shortIban } from "./duplicate-difference";
import { DoubleImportNotice } from "./double-import-notice";
import { useT } from "@/lib/i18n/context";
import { DialogShell, DialogHead } from "@/components/ui/dialog-shell";
import { DateInput } from "@/components/ui/date-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useDuplicateSuspects, useAccounts, useCategories, useCategoryName } from "@/hooks/use-api";
import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, isLoanInCredit } from "@/lib/api";
import { stroke16 } from "@/lib/icon-stroke";
import { useUndoToast } from "@/components/ui/undo-toast";
import type { AccountRead, CategoryRead, TransactionFilter, TransactionRead } from "@/lib/types";
import { HelpLink } from "@/components/help/help-link";
import { hideAgain, hiddenRowsFor, putBack } from "./hidden-rows";
import { OldImportKeys } from "./old-import-keys";

interface Props {
  onClose: () => void;
  /** The tab it opens on. The import's done panel opens it on Hidden (#1546). */
  initialView?: "suspects" | "hidden";
  /** Hidden, filtered on these imports: the done panel's way to what the import hid (#1546). */
  importRunIds?: string[];
}

export function DuplicateSuspectsDialog({
  onClose,
  initialView = "suspects",
  importRunIds,
}: Props) {
  const t = useT();
  const showUndo = useUndoToast();
  const qc = useQueryClient();
  const { data: suspects, isLoading } = useDuplicateSuspects();
  const groups = suspects?.groups ?? [];
  const { data: accounts = [] } = useAccounts();
  const { data: categories = [] } = useCategories();
  const [view, setView] = useState<"suspects" | "hidden">(initialView);
  /* The hidden tab's own tally, for the label. Read here rather than inside the tab, because a
     count on a tab has to be true before you open it — that is the whole reason it is there. */
  const { data: hiddenPage } = useQuery({
    queryKey: ["transactions", "merged-only"],
    queryFn: () =>
      api.transactions.list({ merged_only: true, exclude_internal: false, page_size: 200 }),
  });
  /* THE SAME DEFECT AS THE OTHER TAB, one tab over: this was `items.length` off a 200-row page,
     so a reader with more than 200 hidden rows was shown the page size and read it as a total.
     `total` is what the endpoint counts. */
  const hiddenCount = hiddenPage?.total ?? 0;
  const [dismissing, setDismissing] = useState<Record<number, boolean>>({});
  const [merging, setMerging] = useState<Record<number, boolean>>({});
  // Locally removed group indices (dismissed or merged) — hidden immediately without a refetch.
  const [removedIndices, setRemovedIndices] = useState<Set<number>>(new Set());

  const visibleGroups = groups.filter((_, i) => !removedIndices.has(i));
  /* The tab's number is the TOTAL the scan found, less whatever this session has just dealt with
     — never the length of the array that arrived, which is bounded by the payload cap. It cannot
     drop below what is actually on screen. */
  const suspectCount = Math.max(
    (suspects?.total_groups ?? 0) - removedIndices.size,
    visibleGroups.length,
  );
  const carriedSome = Boolean(suspects && suspects.returned_groups < suspects.total_groups);

  const accountMap: Record<string, string> = {};
  (accounts as AccountRead[]).forEach((a) => {
    accountMap[a.id] = a.name;
  });

  const categoryMap: Record<string, CategoryRead> = {};
  (categories as CategoryRead[]).forEach((c) => {
    categoryMap[c.id] = c;
  });

  async function invalidateAll() {
    // Merged duplicates leave every figure/listing, so refresh broadly.
    await qc.invalidateQueries();
  }

  async function dismissGroup(group: TransactionRead[], i: number) {
    setDismissing((prev) => ({ ...prev, [i]: true }));
    setRemovedIndices((prev) => new Set([...prev, i]));
    try {
      for (const txn of group) {
        const existing = txn.tags ?? [];
        if (existing.includes("duplicate-reviewed")) continue;
        await api.transactions.patch(txn.id, { tags: [...existing, "duplicate-reviewed"] });
      }
      await qc.invalidateQueries({ queryKey: ["transactions", "duplicate-suspects"] });
    } catch {
      setRemovedIndices((prev) => {
        const s = new Set(prev);
        s.delete(i);
        return s;
      });
    } finally {
      setDismissing((prev) => ({ ...prev, [i]: false }));
    }
  }

  /* WHICH ROWS, not which group. With three or more the reader picks the pair, so the ids come
     from the selection rather than from "everything except the one we kept". */
  async function mergeGroup(i: number, keepId: string, hideIds: string[]) {
    if (hideIds.length === 0) return;
    setMerging((prev) => ({ ...prev, [i]: true }));
    setRemovedIndices((prev) => new Set([...prev, i]));
    try {
      await api.transactions.mergeDuplicates(keepId, hideIds);
      // R14: the undo lives in the shared bar, not pinned inside this dialog. Same rollback
      // that was already here — it gains the eight-second window, the pause on hover, and the
      // one-at-a-time rule, and it stops being a control only this one dialog knows about.
      showUndo({
        message: t("transactions.duplicatesMerged"),
        onUndo: () => void undoMerge(hideIds),
      });
      await invalidateAll();
    } catch (error) {
      setRemovedIndices((prev) => {
        const s = new Set(prev);
        s.delete(i);
        return s;
      });
      /* A MERGE THE SERVER REFUSES SAYS SO (#1574): the group comes back, and the bar says why
         rather than leave the reader to guess whether the press landed. */
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.duplicatesMergeLoanRefused")
          : t("common.actionFailed"),
      });
    } finally {
      setMerging((prev) => ({ ...prev, [i]: false }));
    }
  }

  async function undoMerge(ids: string[]) {
    try {
      await api.transactions.unmergeDuplicates(ids);
      await invalidateAll();
    } catch (error) {
      // If the undo fails the row stays hidden; it's still recoverable from the Hidden tab, and the
      // bar says why: a put-back that would take a hand-kept loan above zero is refused (#1574).
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.duplicatesRestoreLoanRefused")
          : t("common.actionFailed"),
      });
    }
  }

  return (
    /* Her D1, and the one dialog in the app that does NOT close on a click beside it: it holds a
       selection, and a selection must not be lost to a misclick. Escape still closes it.

       AT HER 596 NOW, and the header is why it could not be before: it carried a count that the
       rows already answer. With that off it is chevron, name, chip, amount, two buttons — one
       element fewer than the arrangement that collided. The width follows the header, not the
       other way round, so this is the measurement rather than a preference. */
    <DialogShell
      onClose={onClose}
      ariaLabel={t("transactions.duplicatesTitle")}
      size="review"
      closeOnBackdrop={false}
    >
      {/* D1-2 · THE CLOSE BUTTON IS ITS OWN COLUMN. It sat over the subtitle, so the sentence
        that answers the reader's fear ran underneath a control. A flex row of [text, flex-1] and
        [button, flex-none] with 16 between them, and the button is a real 28x28 target rather
        than an 18px glyph with padding. */}
      {/* NO RULE UNDER THE HEAD. Her D1-10 measures the three bands — kop 20/22/16, tabrij
        0/22/14, lijst 0/22/20 — and draws no line between them: the 16 below the title is what
        separates them, and a hairline on top of that separates it twice. It also cut straight
        through the tab row's own reading, since the active pill sits directly under it. */}
      <DialogHead className="flex flex-shrink-0 items-start gap-[16px] pb-[16px]">
        <div className="min-w-0 flex-1">
          <h2 className="flex items-baseline gap-[10px] text-[23px] leading-[1.2] text-text-primary">
            {t("transactions.duplicatesTitle")}
            {/* The mark rides the title (#490), as it does on the envelope board: the one
                screen-level way into `duplicates`, beside the word the page is about. */}
            <HelpLink page="duplicates" />
          </h2>
          {/* D1-1 · THE FIRST THING SAID IS THAT NOTHING IS LOST. What stood here described the
            algorithm and then handed the reader the work ("bekijk de beschrijvingen en datums om
            te bepalen of…"). The fear at this dialog is losing data, so that goes first and in
            the ink; the mechanism is a clause, not a paragraph. */}
          {/* One subtitle, both tabs: it describes the dialog, not the tab. What the hidden side
            promises — that restoring is always possible — is a strip at the foot of that tab
            (D1-9), where the buttons that need the promise are. */}
          <p className="mt-[6px] text-[11.5px] leading-[1.5] text-text-muted">
            <Emphasised text={t("transactions.duplicatesHint")} />
          </p>
          {/* A LIST THAT IS NOT ALL OF IT SAYS SO. The screen used to show what fitted and count
            what it showed, so a bound looked like a measurement. */}
          {view === "suspects" && carriedSome && suspects && (
            <p className="mt-[4px] text-[11.5px] leading-[1.5] text-text-muted">
              {suspects.truncated
                ? t("transactions.duplicatesMoreThan", {
                    total: suspects.total_groups,
                    shown: suspects.returned_groups,
                  })
                : t("transactions.duplicatesShownOf", {
                    total: suspects.total_groups,
                    shown: suspects.returned_groups,
                  })}
            </p>
          )}
        </div>
        <button
          onClick={onClose}
          className="grid h-[28px] w-[28px] flex-none place-items-center rounded-full border border-border bg-bg-surface text-text-muted transition-colors hover:text-text-primary"
          aria-label={t("common.close")}
        >
          <X size={13} strokeWidth={stroke16(1.3)} />
        </button>
      </DialogHead>

      {/* D1-3 · THE TABS CARRY THEIR COUNT, and the second one no longer says "dubbele" too.
        "Mogelijke dubbele" beside "Verborgen dubbele" reads as two KINDS of duplicate; the second
        holds what you have already dealt with. The number rides inside the same label at .7 so it
        is a measure of the tab rather than a badge on it. */}
      <div className="flex flex-shrink-0 gap-[6px] px-[22px] pb-[14px]">
        {(["suspects", "hidden"] as const).map((tab) => {
          const count = tab === "suspects" ? suspectCount : hiddenCount;
          // "493+" rather than "493" when even the total is a floor.
          const shownCount =
            tab === "suspects" && suspects?.truncated ? `${count}+` : String(count);
          return (
            <button
              key={tab}
              onClick={() => setView(tab)}
              className={cn(
                "rounded-full px-[14px] py-[7px] text-[11.5px] transition-colors",
                view === tab
                  ? // --on-accent, not --bg-surface: the two are the same paper in light and part
                    // company in dark, where the ink's counterpart is the page and not the card.
                    "bg-text-primary text-on-accent"
                  : "text-text-secondary hover:text-text-primary",
              )}
            >
              {tab === "suspects"
                ? t("transactions.duplicatesTabSuspects")
                : t("transactions.duplicatesTabHidden")}
              {count > 0 && (
                <span className="ml-[6px] font-normal tabular-nums opacity-70">{shownCount}</span>
              )}
            </button>
          );
        })}
      </div>

      {/* Body */}
      {/* D1-10 · the list runs 0/22/20 with 12 between the groups: it hangs from the tab row and
        stands on the same 22 as the head, so the cards line up with the title above them. */}
      <div className="flex-1 space-y-[12px] overflow-y-auto px-[22px] pb-[20px] pt-0">
        {view === "suspects" ? (
          <div className="space-y-[12px]">
            {/* A STATEMENT IMPORTED TWICE, said first (#847): one band above the pairs with the one
              button that resolves them all — 1,520 presses of Merge is not a decision anybody
              completes. Absent on a clean ledger and after the repair. */}
            <DoubleImportNotice onChanged={invalidateAll} />
            {isLoading && (
              <p className="text-sm text-text-muted text-center py-8">{t("common.loading")}</p>
            )}
            {!isLoading && visibleGroups.length === 0 && (
              <div className="text-center py-12">
                <Copy size={32} className="mx-auto text-text-muted/40 mb-3" />
                <p className="text-sm text-text-muted">{t("transactions.noDuplicates")}</p>
              </div>
            )}
            {visibleGroups.map((group, i) => (
              <DuplicateGroup
                key={i}
                group={group}
                isBusy={(dismissing[i] ?? false) || (merging[i] ?? false)}
                onDismissGroup={() => dismissGroup(group, i)}
                onMergeGroup={(keepId, hideIds) => mergeGroup(i, keepId, hideIds)}
                accountMap={accountMap}
                categoryMap={categoryMap}
              />
            ))}
            {/* D1-8 · WHERE IT GOES AFTERWARDS, said before you press anything. The undo toast
              appears after the fact and then leaves; this is the sentence that makes the button
              safe to press in the first place. */}
            {visibleGroups.length > 0 && (
              <div className="flex items-start gap-[9px] rounded-[11px] bg-bg-elevated px-[13px] py-[11px]">
                <Info size={13} aria-hidden className="mt-[2px] flex-none text-text-muted" />
                <Emphasised
                  className="text-[11.5px] leading-[1.5] text-text-secondary"
                  text={t("transactions.duplicatesFootnote")}
                />
              </div>
            )}
            {/* OLD IMPORTS, RECOGNISED HERE (#1546): the owner's place for it, closed to one line
              because most ledgers never need it. */}
            <OldImportKeys accounts={accounts as AccountRead[]} />
          </div>
        ) : (
          <HiddenDuplicates
            accounts={accounts as AccountRead[]}
            accountMap={accountMap}
            onRestored={invalidateAll}
            importRunIds={importRunIds}
          />
        )}
      </div>

      <div className="border-t border-border-soft px-4 py-3 pb-[max(env(safe-area-inset-bottom),0.75rem)] sm:hidden">
        <button
          onClick={onClose}
          className="w-full rounded-input bg-bg-elevated py-2.5 text-sm font-medium text-text-secondary transition-colors hover:text-text-primary"
        >
          {t("common.close")}
        </button>
      </div>
    </DialogShell>
  );
}

function DuplicateGroup({
  group,
  isBusy,
  onDismissGroup,
  onMergeGroup,
  accountMap,
  categoryMap,
}: {
  group: TransactionRead[];
  isBusy: boolean;
  onDismissGroup: () => void;
  onMergeGroup: (keepId: string, hideIds: string[]) => void;
  accountMap: Record<string, string>;
  categoryMap: Record<string, CategoryRead>;
}) {
  const t = useT();
  const catName = useCategoryName();
  void categoryMap; // the labels below resolve through catName; the map stays for the call shape
  const first = group[0];
  const many = group.length > 2;
  /* D1-7 · WITH THREE OR MORE, WHICH TWO IS A QUESTION — and the old dialog did not ask it: three
     transactions, one "Samenvoegen" button, and nothing saying which pair it meant. With exactly
     two there is nothing to choose, so there are no boxes and the button says what it does. */
  const [picked, setPicked] = useState<Set<string>>(new Set());

  const labels = {
    account: (id: string | null) =>
      id ? (accountMap[id] ?? t("common.unknown")) : t("common.unknown"),
    category: (id: string | null) =>
      id ? catName(id, t("transactions.noCategory")) : t("transactions.noCategory"),
  };
  const difference = differenceIn(group, labels);

  if (!first) return null;

  const fieldName = (field: string) =>
    t(`transactions.duplicatesField${field.charAt(0).toUpperCase()}${field.slice(1)}`);

  /* D1-4 · THE SECOND LINE IS THE GROUP'S ANSWER, and it did not exist. Identical on every field
     is the alarming case and carries the glyph; anything else names the field and lists what it
     holds, so the reader decides from this line and opens nothing. */
  const differenceLine =
    difference.kind === "identical"
      ? t("transactions.duplicatesIdentical")
      : difference.kind === "single"
        ? t("transactions.duplicatesDiffersValues", {
            field: fieldName(difference.field),
            values: difference.values
              .map((v) => (difference.field === "date" ? formatDate(v) : v))
              .join(", "),
          })
        : t("transactions.duplicatesDiffers", {
            field: difference.fields.map(fieldName).join(" · "),
          });

  const canMerge = many ? picked.size >= 2 : true;
  const mergeLabel = !many
    ? t("transactions.duplicatesMergeAction")
    : picked.size >= 2
      ? t("transactions.duplicatesMergeN", { count: picked.size })
      : t("transactions.duplicatesPickTwo");

  function merge() {
    const chosen = many ? group.filter((tx) => picked.has(tx.id)) : group;
    const keep = chosen[0];
    if (!keep || chosen.length < 2) return;
    onMergeGroup(
      keep.id,
      chosen.slice(1).map((tx) => tx.id),
    );
  }

  return (
    <div className="overflow-hidden rounded-[12px] border border-border bg-bg-surface">
      {/* D1-4 · ONE ROW: the amount and the counterparty, then what tells them apart.
        D1-5 · and no truncated description standing in for a name — "Zalando Paym…" is a cut
        string, not a party. The name is beside the amount, where it has room. */}
      <div className="flex items-start gap-[12px] px-[14px] pb-[12px] pt-[13px]">
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-[9px]">
            <span className="font-serif text-[17px] tabular-nums text-text-primary">
              {formatEur(first.amount, "exact", first.currency)}
            </span>
            <span className="min-w-0 truncate text-[13px] text-text-secondary">
              {first.counterparty_name ?? cleanDescription(first.description) ?? "—"}
            </span>
          </div>
          <p className="mt-[3px] flex items-center gap-[5px] text-[11.5px] leading-[1.45]">
            {difference.kind === "identical" && (
              <AlertTriangle size={11} aria-hidden className="flex-none text-warn" />
            )}
            <span className={difference.kind === "identical" ? "text-warn" : "text-text-muted"}>
              {t("transactions.duplicatesCount", { count: group.length })}
              {" · "}
              {/* The emphasis stops at the field name: "**datum verschilt** (24 nov, 25 nov)".
                The values are the evidence, not the claim, and bolding them made the whole line
                shout. On the identical line the strong inherits the warn ink rather than the
                reading ink — that line is a warning from its first character. */}
              <Emphasised
                text={differenceLine}
                strongClassName={
                  difference.kind === "identical"
                    ? "font-semibold"
                    : "font-semibold text-text-primary"
                }
              />
            </span>
          </p>
        </div>
        {/* Two pills, and no tooltips: the old ones repeated their own label. */}
        <div className="flex flex-none items-center gap-[8px]">
          <button
            onClick={merge}
            disabled={isBusy || !canMerge}
            className={cn(
              "rounded-full px-[14px] py-[8px] text-[11.5px] font-semibold transition-transform active:scale-[.97]",
              canMerge
                ? "bg-text-primary text-on-accent"
                : "cursor-not-allowed bg-bg-elevated text-text-muted opacity-55",
            )}
          >
            {mergeLabel}
          </button>
          <button
            onClick={onDismissGroup}
            disabled={isBusy}
            className="rounded-full border border-border-strong bg-bg-surface px-[12px] py-[8px] text-[11.5px] text-text-secondary transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
          >
            {t("transactions.duplicatesKeepAction")}
          </button>
        </div>
      </div>

      {/* D1-6 · ONE LINE PER TRANSACTION. It was three — date·category·subcategory, then the type,
        then the full IBAN — so a pair became a block of six lines in which the one difference was
        invisible. The row that differs on the field the header names carries it in the ink, so the
        block points at what the sentence above is about. There is no chevron: the rows ARE the
        evidence you decide on, and there is nothing to hide. */}
      <div className="border-t border-border-soft bg-bg-tint">
        {group.map((tx, i) => {
          const differs = rowDiffers(tx, difference, labels, group);
          const type = cleanDescription(tx.description) || t("transactions.noDescription");
          return (
            <div
              key={tx.id}
              onClick={many ? () => togglePick(tx.id) : undefined}
              className={cn(
                "grid items-baseline gap-[12px] px-[14px] py-[10px] text-[11.5px]",
                many
                  ? "grid-cols-[22px_74px_1fr_auto] cursor-pointer"
                  : "grid-cols-[74px_1fr_auto]",
                i > 0 && "border-t border-dotted border-border",
              )}
            >
              {many && (
                /* `accent-color` paints the FILL and leaves the EMPTY box to the user agent: a
                  #767676 hairline on pure white, which is neither our line nor our paper — the
                  one element on this surface the browser drew itself. So the box is ours now:
                  appearance:none for the frame, and the tick as a sibling that inherits
                  --on-accent, because a colour inside a data-URI cannot read our tokens. */
                <span className="relative flex h-[15px] w-[15px] flex-none self-center">
                  <input
                    type="checkbox"
                    checked={picked.has(tx.id)}
                    onChange={() => togglePick(tx.id)}
                    onClick={(e) => e.stopPropagation()}
                    className="peer h-full w-full cursor-pointer appearance-none rounded-[4px] border border-border-strong bg-bg-surface transition-colors checked:border-text-primary checked:bg-text-primary"
                    aria-label={formatDate(tx.booking_date)}
                  />
                  <Check
                    size={11}
                    strokeWidth={2.6}
                    aria-hidden
                    className="pointer-events-none absolute inset-0 m-auto text-on-accent opacity-0 peer-checked:opacity-100"
                  />
                </span>
              )}
              <span
                className={cn(
                  "tabular-nums",
                  differs && difference.kind === "single" && difference.field === "date"
                    ? "font-semibold text-text-primary"
                    : "text-text-muted",
                )}
              >
                {formatDate(tx.booking_date)}
              </span>
              <span className="min-w-0 truncate text-text-muted">
                {type}
                {tx.counterparty_iban && (
                  <>
                    {" · "}
                    <span className="font-mono">{shortIban(tx.counterparty_iban)}</span>
                  </>
                )}
              </span>
              <span className="text-right font-serif text-[13px] tabular-nums text-text-primary">
                {formatEur(tx.amount, "exact", tx.currency)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );

  function togglePick(id: string) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
}

/** What the Hidden tab is asked to show (#1546): an account, a period, the imports it came from. */
interface HiddenFilter {
  account_id?: string;
  from_date?: string;
  to_date?: string;
  import_run_ids?: string[];
}

/* A PAGE AT A TIME, AND EVERY PAGE REACHABLE (#1546). The tab read one page of 200 while its
   number counted them all, so a reader with more hidden rows than that saw a count they could not
   reach. */
const HIDDEN_PAGE_SIZE = 200;
/* The account picker's "every account": Radix takes no empty value, so it needs a name. */
const ALL_ACCOUNTS = "__all__";

/** The installation's day of a server stamp (#1973): the stamp is naive UTC, and its first ten
 *  characters named the day before for anything done after midnight. */
function stampDay(stamp: string): string {
  return instantIsoDate(new Date(utcStamp(stamp)));
}

function addTo(map: Map<string, TransactionRead[]>, key: string, txn: TransactionRead) {
  const bucket = map.get(key);
  if (bucket) bucket.push(txn);
  else map.set(key, [txn]);
}

function HiddenDuplicates({
  accounts,
  accountMap,
  onRestored,
  importRunIds,
}: {
  accounts: AccountRead[];
  accountMap: Record<string, string>;
  onRestored: () => Promise<void> | void;
  importRunIds?: string[];
}) {
  const t = useT();
  const qc = useQueryClient();
  const showUndo = useUndoToast();
  const [restoring, setRestoring] = useState<Record<string, boolean>>({});
  /* Which group action runs: `run-<id>` for an import's head, `filter` for the filtered set. */
  const [bulk, setBulk] = useState<string | null>(null);
  const [filter, setFilter] = useState<HiddenFilter>({ import_run_ids: importRunIds });
  const { account_id, from_date, to_date } = filter;
  const importIds = filter.import_run_ids ?? [];
  /* A HIDDEN TRANSFER IS HIDDEN TOO. The list leaves transfers out unless asked
     (`exclude_internal` defaults to true), and a row hidden or merged keeps its transfer flag, so
     without this the tab, its count and its "put back all" never showed a transfer hidden by hand
     or merged as a duplicate, while its other leg had already been freed. */
  const listFilter: TransactionFilter = {
    merged_only: true,
    exclude_internal: false,
    account_id,
    from_date,
    to_date,
    import_run_ids: importIds.length > 0 ? importIds : undefined,
  };
  const filtered = Boolean(account_id || from_date || to_date || importIds.length > 0);
  const pages = useInfiniteQuery({
    queryKey: ["transactions", "merged-only", "pages", listFilter],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      api.transactions.list({
        ...listFilter,
        page: Number(pageParam),
        page_size: HIDDEN_PAGE_SIZE,
      }),
    getNextPageParam: (lastPage, allPages) =>
      allPages.length < lastPage.pages ? allPages.length + 1 : undefined,
    // A new filter keeps the rows on screen until its own arrive, so the filter bar never blinks.
    placeholderData: keepPreviousData,
  });
  const rows = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const total = pages.data?.pages[0]?.total ?? 0;
  /* The imports, for their names and dates (#1041, #1546): a hidden row names its run; the run says
     whether an undo hid it, when it ran, and how many of its rows stand behind another row. */
  const { data: runs } = useQuery({
    queryKey: ["transactions", "import-runs"],
    queryFn: () => api.transactions.importRuns(200),
  });
  const runById = new Map((runs ?? []).map((run) => [run.id, run]));
  const undoneRuns = new Map(
    (runs ?? []).filter((run) => run.undone_at).map((run) => [run.id, run]),
  );
  const runName = (id: string | undefined) =>
    (id && runById.get(id)?.filename) || t("transactions.duplicatesUndoneImportUnnamed");

  async function restore(id: string) {
    setRestoring((prev) => ({ ...prev, [id]: true }));
    try {
      await api.transactions.unmergeDuplicates([id]);
      await qc.invalidateQueries({ queryKey: ["transactions", "merged-only"] });
      await onRestored();
    } catch (error) {
      /* A PUT-BACK THE SERVER REFUSES SAYS SO (#1574): the row stays under Hidden, and the bar
         says why rather than the button simply coming back. */
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.duplicatesRestoreLoanRefused")
          : t("common.actionFailed"),
      });
    } finally {
      setRestoring((prev) => ({ ...prev, [id]: false }));
    }
  }

  async function hideAgainAndRefresh(putBackRows: TransactionRead[]) {
    await hideAgain(putBackRows);
    await qc.invalidateQueries({ queryKey: ["transactions", "merged-only"] });
    await onRestored();
  }

  /* A GROUP PUT BACK AT ONCE (#1546): what it restores is gathered from the server by the group's
     own filter, never read off the rows that happen to be loaded, and the shared bar offers the
     Undo a merge gets: every row hidden again the way it was. */
  async function putBackAll(key: string, scope: TransactionFilter, onlyBehindAnother: boolean) {
    setBulk(key);
    try {
      const gathered = await hiddenRowsFor(scope);
      const chosen = onlyBehindAnother
        ? gathered.filter((txn) => txn.duplicate_of_id && txn.duplicate_of_id !== txn.id)
        : gathered;
      const restored = await putBack(chosen.map((txn) => txn.id));
      showUndo({
        message: t("transactions.duplicatesRestoredAll", { count: restored }),
        onUndo: () => void hideAgainAndRefresh(chosen),
      });
      await qc.invalidateQueries({ queryKey: ["transactions", "merged-only"] });
      await onRestored();
    } catch (error) {
      // What went back before the failure stays back; every other row keeps its own Put back. The
      // bar says why the rest did not go back: one would take a hand-kept loan above zero (#1574).
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.duplicatesRestoreLoanRefused")
          : t("common.actionFailed"),
      });
    } finally {
      setBulk(null);
    }
  }

  if (pages.isLoading) {
    return <p className="text-sm text-text-muted text-center py-8">{t("common.loading")}</p>;
  }
  if (!filtered && rows.length === 0) {
    return (
      <div className="text-center py-12">
        <Copy size={32} className="mx-auto text-text-muted/40 mb-3" />
        <p className="text-sm text-text-muted">{t("transactions.duplicatesNoHidden")}</p>
      </div>
    );
  }

  /* D1-9 · ONE CARD PER MERGE, not one row per hidden transaction. The tab used to be a flat
    list that repeated the counterparty and said nothing about what had happened: the reader could
    see a name and an amount but not that TWO rows had become one, when, or what restoring would
    bring back. A merge is the unit here, so the merge is the card — and everything in it is on
    --ink3, because this side of the dialog is what you have already dealt with. */
  const merges = new Map<string, TransactionRead[]>();
  /* #1546 · WHAT AN IMPORT HID BEHIND ANOTHER ROW STANDS UNDER THAT IMPORT: one head per run with
    the file's name and the day it ran, and "put back all" for the whole import — the rows the
    import marked as already there from another source (#1455), and any row of it merged since. The
    rows under it keep their own Put back and carry no reason line: the head said it. */
  const byImport = new Map<string, TransactionRead[]>();
  /* #1041 · WHAT AN IMPORT UNDO HID STANDS UNDER THE IMPORT, her rule of 21 September 2026: one
    head per run — the file's name as the done panel showed it, and the date of the undo — and the
    rows under it unchanged in form, their reason said once on the head and not again per row. The
    head is not a control: undoing the undo is the bar in the import dialog, in the same moment;
    after that a row is a row, so each keeps its own Put back. Everything else in the tab stays
    ungrouped, and comes FIRST: an undo moves hundreds of rows in here at once, and the handful of
    merges the tab was built for would otherwise sit under that wall. A row that is its own
    survivor and names an undone run is the undo's; a row of that import behind another row
    stands under the import's own head (#1546). */
  const undone = new Map<string, TransactionRead[]>();
  for (const txn of rows) {
    const runId = txn.import_run_id;
    if (txn.duplicate_of_id === txn.id && runId && undoneRuns.has(runId)) {
      addTo(undone, runId, txn);
      continue;
    }
    if (runId && runById.has(runId) && txn.duplicate_of_id && txn.duplicate_of_id !== txn.id) {
      addTo(byImport, runId, txn);
      continue;
    }
    // Rows hidden before duplicate_of_id existed have no survivor to group under; each stands
    // alone rather than being silently dropped from a tab that is meant to be recoverable.
    addTo(merges, txn.duplicate_of_id ?? txn.id, txn);
  }

  return (
    <div className="space-y-[12px]">
      {/* #1546 · WHICH HIDDEN ROWS: an account, a period, and the imports the done panel came from.
        In the forms the app already has — the account picker, the date field, a chip. */}
      <div className="flex flex-wrap items-center gap-[8px]" data-testid="hidden-filter">
        <Select
          value={filter.account_id ?? ALL_ACCOUNTS}
          onValueChange={(value) =>
            setFilter((prev) => ({
              ...prev,
              account_id: value === ALL_ACCOUNTS ? undefined : value,
            }))
          }
        >
          <SelectTrigger
            className="h-8 w-[180px] bg-bg-surface text-[11.5px]"
            aria-label={t("transactions.duplicatesFilterAccount")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL_ACCOUNTS}>
              {t("transactions.duplicatesFilterAllAccounts")}
            </SelectItem>
            {accounts.map((account) => (
              <SelectItem key={account.id} value={account.id}>
                {account.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="text-[11.5px] text-text-muted">
          {t("transactions.duplicatesFilterFrom")}
        </span>
        <DateInput
          value={filter.from_date ?? ""}
          onChange={(value) => setFilter((prev) => ({ ...prev, from_date: value || undefined }))}
          max={filter.to_date}
          emptyLabel={t("transactions.duplicatesFilterAnyDate")}
          aria-label={t("transactions.duplicatesFilterFrom")}
          className="rounded-full border border-border bg-bg-surface px-[10px] py-[5px] text-[11.5px] text-text-secondary"
        />
        <span className="text-[11.5px] text-text-muted">
          {t("transactions.duplicatesFilterTo")}
        </span>
        <DateInput
          value={filter.to_date ?? ""}
          onChange={(value) => setFilter((prev) => ({ ...prev, to_date: value || undefined }))}
          min={filter.from_date}
          emptyLabel={t("transactions.duplicatesFilterAnyDate")}
          aria-label={t("transactions.duplicatesFilterTo")}
          className="rounded-full border border-border bg-bg-surface px-[10px] py-[5px] text-[11.5px] text-text-secondary"
        />
        {importIds.length > 0 && (
          <span
            className="inline-flex items-center gap-[6px] rounded-full border border-border bg-bg-surface py-[5px] pl-[10px] pr-[6px] text-[11.5px] text-text-secondary"
            data-testid="hidden-import-filter"
          >
            {importIds.length === 1
              ? t("transactions.duplicatesFilterImport", { filename: runName(importIds[0]) })
              : t("transactions.duplicatesFilterImports", { files: importIds.length })}
            <button
              type="button"
              onClick={() => setFilter((prev) => ({ ...prev, import_run_ids: undefined }))}
              aria-label={t("transactions.duplicatesFilterClearImport")}
              className="grid h-[18px] w-[18px] place-items-center rounded-full text-text-muted transition-colors hover:text-text-primary"
            >
              <X size={11} aria-hidden />
            </button>
          </span>
        )}
      </div>
      {filtered && total > 0 && (
        <div
          className="flex items-center justify-between gap-[10px] rounded-[11px] bg-bg-elevated px-[13px] py-[9px]"
          data-testid="hidden-filter-count"
        >
          <span className="text-[11.5px] leading-[1.45] text-text-secondary">
            {t("transactions.duplicatesFilterCount", { count: total })}
          </span>
          <PutBackAll
            count={total}
            busy={bulk === "filter" || pages.isPlaceholderData}
            onClick={() => void putBackAll("filter", listFilter, false)}
          />
        </div>
      )}
      {rows.length === 0 && (
        <p className="py-8 text-center text-sm text-text-muted">
          {t("transactions.duplicatesFilterEmpty")}
        </p>
      )}
      {[...merges.entries()].map(([key, group]) => {
        const head = group[0]!;
        /* The merge has no timestamp of its own; hiding a row IS the write that stamps
          updated_at, and a hidden row is not editable afterwards, so this is the date the
          reader is asking about. A row that is its own survivor was hidden by the reader, not
          merged (#1234), unless its payload says the sync hid it: the bank stopped listing a
          payment it never booked (#1606). */
        const syncContext = head.raw_payload?._balance_sync_context;
        const lapsed =
          typeof syncContext === "object" &&
          syncContext !== null &&
          "hidden_by_sync" in syncContext &&
          syncContext.hidden_by_sync === "lapsed";
        const hiddenKey = lapsed
          ? "transactions.duplicatesLapsedAtBankOn"
          : "transactions.duplicatesHiddenByYouOn";
        const reason =
          head.duplicate_of_id === head.id
            ? t(hiddenKey, {
                date: formatDate(stampDay(head.updated_at)),
              })
            : t("transactions.duplicatesMergedOn", {
                date: formatDate(stampDay(head.updated_at)),
                count: group.length,
              });
        return (
          <HiddenCard
            key={key}
            group={group}
            reason={reason}
            busy={group.some((txn) => restoring[txn.id] ?? false)}
            accountMap={accountMap}
            onRestore={() => group.forEach((txn) => restore(txn.id))}
          />
        );
      })}
      {[...byImport.entries()]
        .map(([runId, group]) => ({ run: runById.get(runId)!, group }))
        .sort((a, b) => b.run.created_at.localeCompare(a.run.created_at))
        .map(({ run, group }) => (
          <section
            key={`import-${run.id}`}
            className="space-y-[8px]"
            data-testid="hidden-by-import"
          >
            <div className="flex items-center gap-[10px] px-[2px]">
              <h3 className="min-w-0 flex-1 text-[11.5px] font-semibold leading-[1.45] text-text-muted">
                {t("transactions.duplicatesImportHead", {
                  filename: run.filename ?? t("transactions.duplicatesUndoneImportUnnamed"),
                  date: formatDate(stampDay(run.created_at)),
                })}
              </h3>
              <PutBackAll
                count={Math.max(run.marked_duplicate ?? 0, group.length)}
                busy={bulk === `run-${run.id}`}
                onClick={() =>
                  void putBackAll(
                    `run-${run.id}`,
                    { import_run_ids: [run.id], exclude_internal: false },
                    true,
                  )
                }
              />
            </div>
            {group.map((txn) => (
              <HiddenCard
                key={txn.id}
                group={[txn]}
                busy={restoring[txn.id] ?? false}
                accountMap={accountMap}
                onRestore={() => restore(txn.id)}
              />
            ))}
          </section>
        ))}
      {[...undone.entries()]
        .map(([runId, group]) => ({ run: undoneRuns.get(runId)!, group }))
        .sort((a, b) => (b.run.undone_at ?? "").localeCompare(a.run.undone_at ?? ""))
        .map(({ run, group }) => (
          <section
            key={`run-${run.id}`}
            className="space-y-[8px]"
            data-testid="hidden-undone-import"
          >
            {/* A heading, not a button: there is nothing to do to the group as a whole. */}
            <h3 className="px-[2px] text-[11.5px] font-semibold leading-[1.45] text-text-muted">
              {t("transactions.duplicatesUndoneImportHead", {
                filename: run.filename ?? t("transactions.duplicatesUndoneImportUnnamed"),
                date: formatDate(run.undone_at ? stampDay(run.undone_at) : null),
              })}
            </h3>
            {group.map((txn) => (
              <HiddenCard
                key={txn.id}
                group={[txn]}
                busy={restoring[txn.id] ?? false}
                accountMap={accountMap}
                onRestore={() => restore(txn.id)}
              />
            ))}
          </section>
        ))}
      {pages.hasNextPage && (
        <button
          type="button"
          onClick={() => void pages.fetchNextPage()}
          disabled={pages.isFetchingNextPage}
          className="mx-auto block rounded-full border border-border-strong bg-bg-surface px-[14px] py-[7px] text-[11.5px] text-text-secondary transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
        >
          {t("transactions.duplicatesHiddenMore", { count: Math.max(total - rows.length, 0) })}
        </button>
      )}
      {/* The same promise the other tab's foot makes, made where the undoing happens. */}
      <div className="rounded-[11px] bg-bg-elevated px-[13px] py-[11px]">
        <Emphasised
          className="text-[11.5px] leading-[1.5] text-text-secondary"
          text={t("transactions.duplicatesHiddenFootnote")}
        />
      </div>
    </div>
  );
}

/* "Put back all" for a group (#1546): an import's rows on its head, or the filtered set. The same
   pill as a card's Put back, since it is the same act for more rows. */
function PutBackAll({
  count,
  busy,
  onClick,
}: {
  count: number;
  busy: boolean;
  onClick: () => void;
}) {
  const t = useT();
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      className="inline-flex flex-none items-center gap-[6px] rounded-full border border-border-strong bg-bg-surface px-[12px] py-[6px] text-[11.5px] font-semibold text-text-primary transition-colors hover:bg-bg-elevated disabled:opacity-[var(--disabled-opacity)]"
    >
      <RotateCcw size={12} strokeWidth={1.5} aria-hidden />
      {t("transactions.duplicatesRestoreAll", { count })}
    </button>
  );
}

/* One hidden thing as the tab draws it: the head line — amount, name, why it is here, Put back —
   over the rows it hid. Under an undone import's head the card passes no reason: the head said it. */
function HiddenCard({
  group,
  reason,
  busy,
  accountMap,
  onRestore,
}: {
  group: TransactionRead[];
  reason?: string;
  busy: boolean;
  accountMap: Record<string, string>;
  onRestore: () => void;
}) {
  const t = useT();
  const head = group[0]!;
  const name = head.counterparty_name ?? cleanDescription(head.description) ?? "—";
  return (
    <div className="overflow-hidden rounded-[12px] border border-border bg-bg-surface">
      <div className="flex items-start gap-[12px] px-[14px] pb-[12px] pt-[13px]">
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-[9px]">
            <span className="font-serif text-[17px] tabular-nums text-text-muted">
              {formatEur(head.amount, "exact", head.currency)}
            </span>
            <span className="min-w-0 truncate text-[13px] text-text-muted">{name}</span>
          </div>
          {reason && (
            <p className="mt-[3px] text-[11.5px] leading-[1.45] text-text-muted">{reason}</p>
          )}
        </div>
        <button
          onClick={onRestore}
          disabled={busy}
          className="inline-flex flex-none items-center gap-[6px] rounded-full border border-border-strong bg-bg-surface px-[12px] py-[8px] text-[11.5px] font-semibold text-text-primary transition-colors hover:bg-bg-elevated disabled:opacity-[var(--disabled-opacity)]"
        >
          <RotateCcw size={12} strokeWidth={1.5} aria-hidden />
          {t("transactions.duplicatesRestore")}
        </button>
      </div>
      {/* The same grid as a suspect row, at .6 — it is the transaction, set back. */}
      <div className="border-t border-border-soft bg-bg-tint opacity-60">
        {group.map((txn, i) => (
          <div
            key={txn.id}
            className={cn(
              "grid grid-cols-[74px_1fr_auto] items-baseline gap-[12px] px-[14px] py-[10px] text-[11.5px]",
              i > 0 && "border-t border-dotted border-border",
            )}
          >
            <span className="tabular-nums text-text-muted">{formatDate(txn.booking_date)}</span>
            <span className="min-w-0 truncate text-text-secondary">
              {cleanDescription(txn.description) || t("transactions.noDescription")}
              {txn.account_id && accountMap[txn.account_id]
                ? ` · ${accountMap[txn.account_id]}`
                : ""}
            </span>
            <span className="tabular-nums text-text-secondary">
              {formatEur(txn.amount, "exact", txn.currency)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
