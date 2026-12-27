"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowDown,
  ArrowLeftRight,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  FileText,
  Filter,
  Globe,
  Paperclip,
  Pencil,
  Plus,
  Save,
  Search,
  Upload,
  X,
} from "lucide-react";
import { MerchantLogo } from "@/components/ui/merchant-logo";
import {
  useTransactions,
  useTransactionSummary,
  useArchivedCategories,
  useCategories,
  usePatchTransaction,
  useAccounts,
  useTransactionSuggestions,
  useCategoryName,
  useDuplicateSuspects,
  useHiddenCount,
  useTransactionsDateRange,
  useBalanceCorrections,
} from "@/hooks/use-api";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { useInViewOnce } from "@/hooks/use-in-view";
import { api, isLoanInCredit } from "@/lib/api";
import { ImportTransactionsDialog } from "./import-transactions-dialog";
import { SelectionCategoryAction, SelectionTagsAction } from "./transaction-selection-actions";
import { TransactionDetailDrawer } from "./transaction-detail-drawer";
import { ManualTransactionDialog } from "./manual-transaction-dialog";
import { parseTxnDisplay, translateBadge } from "./transaction-parsing";
import { cn, formatCount, formatDate, formatEur } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { stroke16 } from "@/lib/icon-stroke";
import { categoryMarkColor } from "@/lib/category-family";
import { getCategoryIcon } from "@/lib/category-icons";
import { chosenByFamily, formatCategoryLabelWithParent } from "@/lib/category-labels";
import { useT } from "@/lib/i18n/context";
import { HelpLink } from "@/components/help/help-link";
import { CardHeader } from "@/components/ui/card-header";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useUndoToast } from "@/components/ui/undo-toast";
import {
  HIGH_VALUE_SIZE,
  type AccountRead,
  type DashboardPeriodFilter,
  type TransactionFilter,
  type TransactionRead,
} from "@/lib/types";
import { AccountMark, importSourceMeta, TagMark, WalletBadge } from "./transaction-cells";
import { RowContextMenu } from "./transaction-context-menu";
import { CategoryCell } from "./transaction-category-cell";
import { CategoryMultiPickerButton } from "./category-picker";
import { DuplicateSuspectsDialog } from "./duplicate-suspects-dialog";
import { ErrorState } from "./error-state";
import { readList } from "@/components/mobile/answer-shape";
import { CorrectionRow } from "./transaction-correction-row";
import { TagFilterButton } from "./transaction-tag-filter";
import { categorySortOrder } from "./transaction-sort";
import { vorm, vormWeg } from "@/lib/motion";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { writePreference } from "@/lib/reader-prefs";
import { parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

/** The screen's filter memory for the session — `initialParams` reads it, the URL writer stores it. */
const SESSION_FILTER_KEY = "balance:txn-filters";

/** The card's first pixel: the duplicates badge sits in its head (#1526). A constant, because
 *  `useInViewOnce` observes again whenever it is handed a new options object. */
const COUNTER_IN_VIEW: IntersectionObserverInit = { threshold: 0 };

type ParsedSearch = {
  search: string;
  accountIban?: string;
  minAmount?: number;
  maxAmount?: number;
  merchantTerms: string[];
};

/** The four columns a click on the head sorts (#1077, F45). */
type SortColumn = "booking_date" | "amount" | "description" | "category";

type SavedPreset = {
  id: string;
  label: string;
  searchInput: string;
  selectedAccountIds: string[];
  selectedCategoryIds: string[];
  direction: "" | "debit" | "credit";
  qbIban: string;
  qbMerchant: string;
  qbMinAmount: string;
  qbMaxAmount: string;
  /* THE THREE THAT WERE NOT SAVED. A preset that carried nine of twelve fields handed back a
     DIFFERENT selection than the one it stored, and said nothing: save "subscriptions over a
     hundred euro", restore it, and you are looking at everything over a hundred euro. Silently
     wrong, which is the class this week keeps turning up — the truncated tally, the counterparty
     key, the sort order: all three plausible and all three untrue.
     Optional, because a set written before they existed simply does not have them; applying such
     a set turns them OFF rather than leaving whatever happened to be on, which is the honest
     reading of a state that was recorded without them. No migration: a filter set is cheap to
     make again. */
  importSource?: "" | TransactionRead["import_source"];
  onlySubscriptions?: boolean;
  onlyFixedCosts?: boolean;
  /** High value by size (#2825, TXN-4); a set saved before it kept a signed minimum of 100. */
  highValue?: boolean;
  /** The kind and the tags (#1077); a set saved before them turns both off, as above. */
  kind?: "" | "transfers" | "corrections";
  tags?: string[];
};

const PRESET_STORAGE_KEY = "balance.txn.presets.v1";

function parseAdvancedSearch(input: string): ParsedSearch {
  const terms = input.trim().split(/\s+/).filter(Boolean);
  const plainTerms: string[] = [];
  const merchantTerms: string[] = [];

  let accountIban: string | undefined;
  let minAmount: number | undefined;
  let maxAmount: number | undefined;

  for (const term of terms) {
    const ibanMatch = term.match(/^iban:(.+)$/i);
    if (ibanMatch) {
      // regex group 1 present on match
      accountIban = ibanMatch[1]!.replace(/\s+/g, "").toUpperCase();
      continue;
    }

    const merchantMatch = term.match(/^merchant:(.+)$/i);
    if (merchantMatch) {
      // regex group 1 present on match
      merchantTerms.push(merchantMatch[1]!);
      continue;
    }

    /* THE READER'S OWN NOTATION here too (#1389): `amount>12,50` failed a points-only pattern and
       went to the server as a word, which matched nothing. The bound is read by `parseMoney`, like
       the two amount boxes; a bound it cannot read stays a plain word, as before. */
    const bound = term.match(/^amount([<>])(.+)$/i);
    // regex groups 1 and 2 present on match
    const boundValue = bound ? parseMoney(bound[2]!, getActiveBcp47()) : null;
    if (bound && boundValue !== null) {
      if (bound[1] === ">") minAmount = boundValue;
      else maxAmount = boundValue;
      continue;
    }

    plainTerms.push(term);
  }

  return {
    search: [...plainTerms, ...merchantTerms].join(" "),
    accountIban,
    minAmount,
    maxAmount,
    merchantTerms,
  };
}

/* THE READER'S OWN NOTATION, like every other amount field (#574). `Number("12,50")` is NaN, so a
   Dutch minimum silently fell out of the filter and the list showed everything. An empty box and an
   unreadable one both answer `undefined` here; the refusal under the box tells them apart. */
function parseNumberInput(raw: string): number | undefined {
  const trimmed = raw.trim();
  if (!trimmed) {
    return undefined;
  }
  return parseMoney(trimmed, getActiveBcp47()) ?? undefined;
}

/** A box holding something that is not a figure — as opposed to an empty one, which is no bound. */
function unreadableAmount(raw: string): boolean {
  return raw.trim() !== "" && parseNumberInput(raw) === undefined;
}

/** Her card tool: 28px on --r2, no fill, a 12px glyph at the weight her set paints. */
const TOOL_BUTTON =
  "inline-flex h-[26px] w-[26px] items-center justify-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg2 text-text-secondary transition-colors hover:bg-bg-elevated hover:text-text-primary";

function makePresetId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

/** Small digital-wallet badge shown in the transaction row for Apple Pay / Google Pay. */
function TransferFlag({ transaction }: { transaction: TransactionRead }) {
  const t = useT();
  const { mutate } = usePatchTransaction();
  /* This drew its OWN modal — a tenth scrim (black/30, blur 2), a tenth width, on z-200, above
     every real dialog in the app. What it asks is a plain yes/no, which is what `useConfirm` is,
     so it is that now. Marking a transfer is reversible with the same button, so no danger line. */
  const confirm = useConfirm();
  const showUndo = useUndoToast();

  const handleClick = useCallback(async () => {
    // A change the server refuses says why on the bar (#2120), as a hide or a delete does.
    const onRefused = {
      onError: (error: unknown) =>
        showUndo({
          message: isLoanInCredit(error)
            ? t("transactions.transferMarkLoanRefused")
            : t("common.actionFailed"),
        }),
    };
    if (transaction.is_internal_transfer) {
      mutate({ id: transaction.id, body: { is_internal_transfer: false } }, onRefused);
      return;
    }
    const ok = await confirm({
      title: t("transactions.markAsTransferConfirmTitle"),
      message: t("transactions.markAsTransferConfirmBody"),
      confirmLabel: t("transactions.markAsTransferConfirm"),
    });
    if (ok) {
      mutate({ id: transaction.id, body: { is_internal_transfer: true } }, onRefused);
    }
  }, [confirm, mutate, showUndo, t, transaction]);

  return (
    <button
      onClick={() => {
        void handleClick();
      }}
      aria-pressed={transaction.is_internal_transfer}
      aria-label={
        transaction.is_internal_transfer
          ? t("transactions.removeTransferMark")
          : t("transactions.markAsTransfer")
      }
      title={
        transaction.is_internal_transfer
          ? t("transactions.removeMark")
          : t("transactions.markAsTransfer")
      }
      className={cn(
        "w-7 h-7 flex items-center justify-center rounded-input transition-colors",
        transaction.is_internal_transfer
          ? "text-transfer bg-transfer-soft"
          : "text-text-subtle hover:text-text-secondary hover:bg-bg-tint",
      )}
    >
      <ArrowLeftRight size={13} />
    </button>
  );
}

/** The head's arrow: which way a sorted column runs, and a quiet pair on one that is not sorted. */
function SortArrow({ on, dir }: { on: boolean; dir: "asc" | "desc" }) {
  if (!on) {
    return <ArrowUpDown size={9} strokeWidth={stroke16(1.3)} className="text-text-muted" />;
  }
  return dir === "desc" ? (
    <ArrowDown size={9} strokeWidth={stroke16(1.3)} />
  ) : (
    <ArrowUp size={9} strokeWidth={stroke16(1.3)} />
  );
}

interface TransactionTableProps {
  period?: DashboardPeriodFilter;
  /**
   * NOT RENDERED, and deliberately still taken. It drew a chip printing the month a second time
   * under a header whose title is that month; the prop stays so the dashboard's call site does
   * not have to change and so the next reader finds this note rather than the chip.
   */
  periodLabel?: string;
  drilldownType?: "credit" | "debit";
  drilldownCategoryId?: string;
  drilldownSearch?: string;
  /**
   * ONE COUNTERPARTY'S ROWS (#2825, DRL-3): the counterparty page's list, by the stored name whole
   * as the page's figures count it, not the word search `drilldownSearch` runs.
   */
  drilldownCounterparty?: string;
  onClearDrilldown?: () => void;
}

export function TransactionTable({
  period,
  drilldownType,
  drilldownCategoryId,
  drilldownSearch,
  drilldownCounterparty,
  onClearDrilldown,
}: TransactionTableProps = {}) {
  const t = useT();
  const catName = useCategoryName();
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const searchParamsRef = useRef(searchParams);
  useEffect(() => {
    searchParamsRef.current = searchParams;
  }, [searchParams]);

  const isDrilldown = !!(
    drilldownType ||
    drilldownCategoryId ||
    drilldownSearch ||
    drilldownCounterparty
  );

  /**
   * WHAT THE FOURTEEN FILTERS START FROM: the URL when it carries an intent, otherwise what the
   * reader had — decided ONCE, at mount, and handed to every initialiser below.
   *
   * The memory of #773 (`SESSION_FILTER_KEY`, explained at the writer further down) used to be put
   * back by an effect that wrote the saved query INTO THE URL after mount, on the reasoning that the
   * initialisers are the one path that turns params into filters. But the initialisers had already
   * run, on the bare URL, and nothing read the URL again except the accounts/categories sync below.
   * So for thirteen days the return trip brought back `txn_accs` and `txn_cats` and dropped the
   * other twelve axes — and the writer, 400ms later, stored that reduced set over the memory.
   * Measured on the running build on 20 September 2026: store `txn_q=albert&txn_dir=debit&
   * txn_cats=cat_groceries`, a bare mount, and 300ms later the URL and the store both read
   * `txn_cats=cat_groceries` with an empty search field. The tester's "alle filters kwijt".
   *
   * Reading the memory HERE keeps the one-path property honestly: the saved string is a query
   * string, the initialisers decode it exactly as they decode the URL, and the writer puts it back
   * in the URL and the store on its next tick. `sessionStorage` is read synchronously and only on
   * the client — this table renders after the async auth check, never on the server.
   *
   * ONE MEMORY, BOTH MOUNTS. This table is also the dashboard's transactions card, and the memory
   * is the reader's, not the route's: a search typed into the card, a visit to Settings, and the
   * brand mark back to the dashboard must find the search still there — the owner's route of
   * 20 September 2026, which was what "alle filters kwijt" meant for him. For one afternoon the
   * card was shut out of the memory, because with the URL-writing restore it had WIPED the
   * screen's filters (it stored its own empty bar over them, 400ms after landing). With the memory
   * read into the initialisers that cannot happen: the card starts from what was remembered and
   * writes the same thing back.
   */
  const [initialParams] = useState(() => {
    if (isDrilldown) return searchParams; // drilldown manages URL/state directly
    const carriesIntent = Array.from(searchParams.keys()).some((k) => k.startsWith("txn_"));
    if (carriesIntent) return searchParams; // an explicit intent always wins over the memory
    try {
      const saved = window.sessionStorage.getItem(SESSION_FILTER_KEY);
      if (saved) return new URLSearchParams(saved);
    } catch {
      /* a private window, or site data blocked: no memory, and that is a fine outcome */
    }
    return searchParams;
  });

  const [filter, setFilter] = useState<TransactionFilter>({
    page: 1,
    /* SIX ROWS OF TWELVE THOUSAND IS NOT A PAGE — 2.146 of them, and paging stops being
       navigation. This is the one card whose CONTENT is the answer, so it shows enough of it to
       be one. Ten on the owner's ruling: a card on a board is not a table you work in, and the
       height it may take is his call rather than a number derived from the page count. */
    page_size: 10,
    exclude_internal: false,
  });
  const [drilldownAllTime, setDrilldownAllTime] = useState(false);
  const [overrideAllTime, setOverrideAllTime] = useState(
    () => !isDrilldown && initialParams.get("txn_all") === "1",
  );

  const [searchInput, setSearchInput] = useState(() =>
    !isDrilldown ? (initialParams.get("txn_q") ?? "") : "",
  );
  const [selectedAccountIds, setSelectedAccountIds] = useState<string[]>(() => {
    if (isDrilldown) return [];
    const v = initialParams.get("txn_accs");
    return v ? v.split(",").filter(Boolean) : [];
  });
  const [selectedCategoryIds, setSelectedCategoryIds] = useState<string[]>(() => {
    if (isDrilldown) return [];
    const v = initialParams.get("txn_cats");
    return v ? v.split(",").filter(Boolean) : [];
  });
  const [direction, setDirection] = useState<"" | "debit" | "credit">(() => {
    if (isDrilldown) return "";
    const v = initialParams.get("txn_dir");
    return v === "debit" || v === "credit" ? v : "";
  });
  /* SEVEN AXES HAD NO KEY AT ALL — the source, the four query-builder fields and the two quick
     filters. Leaving the screen and coming back dropped them silently while the six that DO have a
     key came back, which is worse than losing all of them: the reader sees a filtered list and a
     filter bar that disagree. They read from the URL the same way the six already did. */
  const [importSource, setImportSource] = useState<
    "" | "psd2" | "statement_import" | "legacy_sync" | "manual"
  >(() => {
    if (isDrilldown) return "";
    const v = initialParams.get("txn_src");
    return v === "psd2" || v === "statement_import" || v === "legacy_sync" || v === "manual"
      ? v
      : "";
  });
  const [sortBy, setSortBy] = useState<SortColumn | "best_match" | null>(() => {
    const v = initialParams.get("txn_sort");
    return v === "booking_date" ||
      v === "amount" ||
      v === "best_match" ||
      v === "description" ||
      v === "category"
      ? v
      : null;
  });
  const [sortDir, setSortDir] = useState<"asc" | "desc">(() =>
    initialParams.get("txn_sort_d") === "asc" ? "asc" : "desc",
  );

  const fromUrl = (key: string) => (isDrilldown ? "" : (initialParams.get(key) ?? ""));
  const [qbIban, setQbIban] = useState(() => fromUrl("txn_iban"));
  const [qbMerchant, setQbMerchant] = useState(() => fromUrl("txn_cp"));
  const [qbMinAmount, setQbMinAmount] = useState(() => fromUrl("txn_min"));
  const [qbMaxAmount, setQbMaxAmount] = useState(() => fromUrl("txn_max"));
  /* Her answer B1 of 24 September 2026: an amount the filter cannot read is refused under its box
     rather than silently left out of the query. Said on blur, gone on the next keystroke. */
  const [amountRefused, setAmountRefused] = useState({ min: false, max: false });
  // Read against what the box holds NOW: a preset, a chip or "clear" that rewrites the box takes
  // the refusal with it, instead of leaving the sentence under a box that no longer says "twaalf".
  const minRefused = amountRefused.min && unreadableAmount(qbMinAmount);
  const maxRefused = amountRefused.max && unreadableAmount(qbMaxAmount);
  const [onlySubscriptions, setOnlySubscriptions] = useState(() => fromUrl("txn_subs") === "1");
  const [onlyFixedCosts, setOnlyFixedCosts] = useState(() => fromUrl("txn_fixed") === "1");
  const [highValue, setHighValue] = useState(() => fromUrl("txn_big") === "1");
  /* THE BUDGET'S SCOPE (#2825, DRL-2): the line under the board opens its categories' month with
     `txn_scope=budget`, and the list then holds only the rows the board counted there, nothing on
     an account the reader hid, nothing left out of the totals and no move between own accounts,
     so its rows and its foot are the line's figure. The chip says so and takes it off. */
  const [budgetScope, setBudgetScope] = useState(() => fromUrl("txn_scope") === "budget");
  /* THE KIND (#1077, F44) — her answer of 20 September 2026 puts it in the filter row beside Income
     and Expenses. Those two stay `direction`, with their address key and their saved sets; the two
     kinds that are no direction live here. A balance correction is not a booking (the owner's
     decision of 25 September 2026), so that kind lists the corrections instead of the rows. */
  const [kind, setKind] = useState<"" | "transfers" | "corrections">(() => {
    const v = fromUrl("txn_kind");
    return v === "transfers" || v === "corrections" ? v : "";
  });
  /* THE TAGS (#1077, F43): one or more, and a row matches when it carries any of them. */
  const [selectedTags, setSelectedTags] = useState<string[]>(() =>
    fromUrl("txn_tags").split(",").filter(Boolean),
  );

  const [detailTxnId, setDetailTxnId] = useState<string | null>(null);
  const [savedPresets, setSavedPresets] = useState<SavedPreset[]>([]);
  /* Set by the reader saving or removing a preset, and only then are the presets written (#2673):
     the effect below wrote the list on every mount, a PUT on each dashboard load, and on a device
     whose mirror was empty it wrote the empty list the state starts with over the server's copy. */
  const presetsChosen = useRef(false);

  // ── URL-sync (M5) ──────────────────────────────────────────────────────────
  const urlSyncTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  /**
   * WHERE YOU WERE, FOR AS LONG AS THE APP IS OPEN (#773).
   *
   * All fourteen filter axes already live in the URL and survive a reload and the browser's own
   * Back button. What they do not survive is a click in the chrome: the header's Help, Reports and
   * Settings links, the four bottom-nav tabs and three command-palette entries all navigate to a
   * BARE `/transactions`, so the reader comes back to an empty filter bar having changed nothing.
   *
   * The owner's ruling of 7 September: remember it for the SESSION and no longer. Weg en terug
   * gives you your filters back; closing the app starts clean. A filter still standing a week
   * later surprises, which is the objection to remembering it durably.
   *
   * SESSION STORAGE, NOT LOCAL. That is the ruling expressed in the API rather than in a timer:
   * the browser drops it when the tab closes, so "as long as the app is open" is enforced by the
   * thing that knows, not by a date this code would have to keep.
   *
   * AN EXPLICIT INTENT ALWAYS WINS. The command palette and every drilldown arrive WITH
   * `txn_*` params; restoring over those would replace what the reader just asked for with what
   * they asked for earlier. So the memory is read only for a URL that carries none.
   *
   * The restore itself is `initialParams`, at the top of this component: the memory is read
   * before the fourteen initialisers run, not written into the URL after they have — and that is
   * also why the dashboard card can share it (the note there).
   */

  // URL→state sync: apply account/category params pushed by the command palette
  // (or any external navigation) even when the transactions page is already mounted.
  // Loop guard, two layers:
  //  1. Only react when the raw param *string* changes vs. the last value this effect
  //     saw — so the state→URL writer's own router.replace echo (and bare re-renders
  //     where the param is unchanged) never clobber locally-set filter state.
  //  2. Functional updaters compare the joined string, so an identical value produces
  //     no new array and does not re-trigger the writer below.
  const lastSyncedAccsParam = useRef<string | null>(searchParams.get("txn_accs"));
  const lastSyncedCatsParam = useRef<string | null>(searchParams.get("txn_cats"));
  useEffect(() => {
    if (isDrilldown) return; // drilldown manages URL/state directly
    const accs = searchParams.get("txn_accs");
    if (accs !== lastSyncedAccsParam.current) {
      lastSyncedAccsParam.current = accs;
      const nextAccs = accs ? accs.split(",").filter(Boolean) : [];
      setSelectedAccountIds((prev) => (prev.join(",") === nextAccs.join(",") ? prev : nextAccs));
    }
    const cats = searchParams.get("txn_cats");
    if (cats !== lastSyncedCatsParam.current) {
      lastSyncedCatsParam.current = cats;
      const nextCats = cats ? cats.split(",").filter(Boolean) : [];
      setSelectedCategoryIds((prev) => (prev.join(",") === nextCats.join(",") ? prev : nextCats));
    }
  }, [searchParams, isDrilldown]);

  useEffect(() => {
    if (isDrilldown) return; // drilldown manages URL directly
    if (urlSyncTimer.current) clearTimeout(urlSyncTimer.current);
    urlSyncTimer.current = setTimeout(() => {
      const next = new URLSearchParams(searchParamsRef.current.toString());
      if (searchInput) next.set("txn_q", searchInput);
      else next.delete("txn_q");
      if (selectedAccountIds.length) next.set("txn_accs", selectedAccountIds.join(","));
      else next.delete("txn_accs");
      if (selectedCategoryIds.length) next.set("txn_cats", selectedCategoryIds.join(","));
      else next.delete("txn_cats");
      if (direction) next.set("txn_dir", direction);
      else next.delete("txn_dir");
      if (sortBy) next.set("txn_sort", sortBy);
      else next.delete("txn_sort");
      if (sortDir !== "desc") next.set("txn_sort_d", sortDir);
      else next.delete("txn_sort_d");
      if (overrideAllTime) next.set("txn_all", "1");
      else next.delete("txn_all");
      if (importSource) next.set("txn_src", importSource);
      else next.delete("txn_src");
      if (qbIban) next.set("txn_iban", qbIban);
      else next.delete("txn_iban");
      if (qbMerchant) next.set("txn_cp", qbMerchant);
      else next.delete("txn_cp");
      if (qbMinAmount) next.set("txn_min", qbMinAmount);
      else next.delete("txn_min");
      if (qbMaxAmount) next.set("txn_max", qbMaxAmount);
      else next.delete("txn_max");
      if (onlySubscriptions) next.set("txn_subs", "1");
      else next.delete("txn_subs");
      if (onlyFixedCosts) next.set("txn_fixed", "1");
      else next.delete("txn_fixed");
      if (highValue) next.set("txn_big", "1");
      else next.delete("txn_big");
      if (budgetScope) next.set("txn_scope", "budget");
      else next.delete("txn_scope");
      if (kind) next.set("txn_kind", kind);
      else next.delete("txn_kind");
      if (selectedTags.length) next.set("txn_tags", selectedTags.join(","));
      else next.delete("txn_tags");
      const qs = next.toString();
      /* REMEMBERED HERE, where the query string is already assembled — a second assembler would be
         a second definition of the filter set. An EMPTY string is stored too, and deliberately:
         clearing your filters is an intent, and coming back to a clean screen is what it means. */
      try {
        window.sessionStorage.setItem(SESSION_FILTER_KEY, qs);
      } catch {
        /* No memory available. The URL still carries everything; only the return trip is lost. */
      }
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    }, 400);
    return () => {
      if (urlSyncTimer.current) clearTimeout(urlSyncTimer.current);
    };
  }, [
    searchInput,
    selectedAccountIds,
    selectedCategoryIds,
    direction,
    sortBy,
    sortDir,
    overrideAllTime,
    importSource,
    qbIban,
    qbMerchant,
    qbMinAmount,
    qbMaxAmount,
    onlySubscriptions,
    onlyFixedCosts,
    highValue,
    budgetScope,
    kind,
    selectedTags,
    isDrilldown,
    pathname,
    router,
  ]);

  const [importOpen, setImportOpen] = useState(false);
  const [manualTxnOpen, setManualTxnOpen] = useState(false);
  // Allow the command palette / keyboard shortcut to open the manual-transaction
  // dialog from anywhere once the transactions page is mounted.
  useEffect(() => {
    const open = () => setManualTxnOpen(true);
    window.addEventListener("kb:newTransaction", open);
    return () => window.removeEventListener("kb:newTransaction", open);
  }, []);
  // FIX 2 intent: the command palette navigates to /transactions?new=1 to open the
  // manual-transaction dialog (race-free vs. a timed window event). Consume the flag
  // on mount/navigation and strip it so it does not re-open on later renders.
  useEffect(() => {
    if (isDrilldown) return;
    if (searchParams.get("new") !== "1") return;
    setManualTxnOpen(true);
    const next = new URLSearchParams(searchParamsRef.current.toString());
    next.delete("new");
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [searchParams, isDrilldown, pathname, router]);
  // The same intent for the statement import (#1832): where no bank link reaches, the empty
  // net-worth card and the report builder send a first account here, as `?import=1`. Read from
  // the URL rather than copied into state by an effect: the flag holds the dialog open while it
  // stands there, and closing the dialog takes it out, so a later render cannot open it again.
  const importRequested = !isDrilldown && searchParams.get("import") === "1";
  const closeImport = useCallback(() => {
    setImportOpen(false);
    if (searchParamsRef.current.get("import") !== "1") return;
    const next = new URLSearchParams(searchParamsRef.current.toString());
    next.delete("import");
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [pathname, router]);
  const [duplicatesOpen, setDuplicatesOpen] = useState(false);
  // The dialog reads its first tab only when it mounts, so the press decides it (#2054).
  const [duplicatesView, setDuplicatesView] = useState<"suspects" | "hidden">("suspects");
  const [filtersOpen, setFiltersOpen] = useState(false);
  // The trigger names the surface it opens — `aria-expanded` alone says THAT something
  // opened, never WHAT.
  const filtersId = useId();

  // Native <details> don't close on an outside click; the account/category filter
  // dropdowns (marked data-autoclose) therefore stayed open. Close any open one when
  // the user clicks outside it or presses Escape — only while the filter panel is open.
  useEffect(() => {
    if (!filtersOpen) return;
    const closeOutside = (e: PointerEvent) => {
      document
        .querySelectorAll<HTMLDetailsElement>("details[data-autoclose][open]")
        .forEach((d) => {
          if (!d.contains(e.target as Node)) d.open = false;
        });
    };
    const closeOnEsc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      document
        .querySelectorAll<HTMLDetailsElement>("details[data-autoclose][open]")
        .forEach((d) => {
          d.open = false;
        });
    };
    document.addEventListener("pointerdown", closeOutside, true);
    document.addEventListener("keydown", closeOnEsc);
    return () => {
      document.removeEventListener("pointerdown", closeOutside, true);
      document.removeEventListener("keydown", closeOnEsc);
    };
  }, [filtersOpen]);

  const [suggestOpen, setSuggestOpen] = useState(false);
  const [suggestIndex, setSuggestIndex] = useState(-1);

  const parsedSearch = useMemo(() => parseAdvancedSearch(searchInput), [searchInput]);
  /* ONE REQUEST PER PAUSE, not one per keystroke (#1389): every letter sent a count and a page.
     What the list is asked for waits until the typing rests for 250ms; the box and its
     suggestions keep answering each letter. */
  const settledInput = useDebouncedValue(searchInput, 250);
  const settledMerchant = useDebouncedValue(qbMerchant, 250);
  const settledSearch = useMemo(() => parseAdvancedSearch(settledInput), [settledInput]);
  const rawSuggestionQuery = useMemo(
    () => (parsedSearch.search || searchInput || qbMerchant).trim(),
    [parsedSearch.search, searchInput, qbMerchant],
  );
  // P1: debounce the suggestion query to avoid firing on every keystroke
  const [suggestionQuery, setSuggestionQuery] = useState(rawSuggestionQuery);
  useEffect(() => {
    const timer = setTimeout(() => setSuggestionQuery(rawSuggestionQuery), 250);
    return () => clearTimeout(timer);
  }, [rawSuggestionQuery]);
  const { data: suggestions } = useTransactionSuggestions(suggestionQuery);
  const suggestionItems = suggestions?.suggestions ?? [];

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(PRESET_STORAGE_KEY);
      if (!raw) {
        return;
      }
      const parsed = JSON.parse(raw) as SavedPreset[];
      if (Array.isArray(parsed)) {
        setSavedPresets(parsed);
      }
    } catch {
      // Ignore corrupted local storage values.
    }
  }, []);

  useEffect(() => {
    if (!presetsChosen.current) return;
    try {
      // WORK, not a preference: these are filters the reader built and named, and losing them
      // on a new device is heavier than losing a layout. First on the list to travel.
      void writePreference("txn.presets", JSON.stringify(savedPresets));
    } catch {
      // Item 5.10 — don't let quota/availability errors on write crash the UI.
    }
  }, [savedPresets]);

  const effectiveIban = qbIban.trim()
    ? qbIban.trim().replace(/\s+/g, "").toUpperCase()
    : settledSearch.accountIban;
  const effectiveMinAmount = parseNumberInput(qbMinAmount) ?? settledSearch.minAmount;
  const effectiveMaxAmount = parseNumberInput(qbMaxAmount) ?? settledSearch.maxAmount;
  const effectiveSearch = [settledSearch.search, settledMerchant.trim()].filter(Boolean).join(" ");

  // Item 5.8 — a reversed amount range silently yields 0 results; validate client-side
  // and then don't send the filter, with explicit feedback for the user.
  const amountRangeInvalid =
    effectiveMinAmount !== undefined &&
    effectiveMaxAmount !== undefined &&
    effectiveMinAmount > effectiveMaxAmount;

  /* A CATEGORIES ANSWER THAT IS NOT A LIST IS NONE (#1792), under the error sentence: `.map` on
     it threw and took the page down. */
  const categoriesQuery = useCategories();
  const { rows: categories, failed: categoriesFailed } = readList(categoriesQuery);
  const categoryById = useMemo(
    () => new Map((categories ?? []).map((category) => [category.id, category])),
    [categories],
  );
  const categoryLabel = useCallback(
    (category: { id: string; name: string; parent_id?: string | null }) =>
      formatCategoryLabelWithParent(category, categoryById, catName),
    [categoryById, catName],
  );
  /* THE CATEGORY COLUMN'S ORDER (#1077, F45): the names it prints are this reader's, so the order
     travels with the sort instead of being guessed on the server. The archived ones too (#2825,
     TXN-7): the cell names a row kept under one, so the sort files it by that name, not with "-". */
  const { data: archivedAnswer } = useArchivedCategories(sortBy === "category");
  const categoryOrder = useMemo(
    () =>
      sortBy === "category"
        ? categorySortOrder(
            [...(categories ?? []), ...(Array.isArray(archivedAnswer) ? archivedAnswer : [])],
            categoryLabel,
            t("transactions.internalTransfer"),
            getActiveBcp47(),
          )
        : undefined,
    [sortBy, categories, archivedAnswer, categoryLabel, t],
  );
  /* WHAT THE KIND SENDS (#1077, F44). Income and Expenses keep their `direction` — its address key,
     the saved sets and the chip are as they were — and now also say which KIND they are: money in
     or out that is not a move between your own accounts, as the foot below has always counted it.
     A drill-down keeps its own scope and sends no kind. */
  const kindParam: TransactionFilter["kind"] =
    kind === "transfers"
      ? "transfers"
      : drilldownType || !direction
        ? undefined
        : direction === "credit"
          ? "income"
          : "spending";

  const allTime = isDrilldown ? drilldownAllTime : overrideAllTime;
  const activeFilter: TransactionFilter = {
    ...filter,
    // A drill-down lists its own period (#2866): the "All time" switch is hidden while one is on,
    // so a choice made before it must not widen it to every month; only the row menu's "Show all"
    // inside the drill-down does, and only for that drill-down.
    from_date: allTime ? undefined : period?.from_date,
    to_date: allTime ? undefined : period?.to_date,
    // The income/expense drilldown must match the KPI it came from: drop internal
    // transfers + cashflow-excluded categories (otherwise clicking "Income" shows
    // transfers/excluded rows the headline total never counted). And the rest of the
    // figure's scope (#1338): only active synced accounts, no own account as counterparty.
    exclude_internal: drilldownType ? true : (filter.exclude_internal ?? false),
    exclude_excluded_categories: drilldownType ? true : undefined,
    kpi_scope: drilldownType ? true : undefined,
    search: effectiveSearch || undefined,
    counterparty: drilldownCounterparty || undefined,
    account_ids: selectedAccountIds.length ? selectedAccountIds : undefined,
    category_ids: selectedCategoryIds.length ? selectedCategoryIds : undefined,
    account_iban: effectiveIban,
    direction: direction || undefined,
    kind: kindParam,
    tags: selectedTags.length ? selectedTags : undefined,
    import_source: importSource || undefined,
    min_amount: amountRangeInvalid ? undefined : effectiveMinAmount,
    max_amount: amountRangeInvalid ? undefined : effectiveMaxAmount,
    sort_by: sortBy ?? undefined,
    sort_dir: sortBy ? sortDir : undefined,
    category_order: categoryOrder,
    only_subscriptions: onlySubscriptions || undefined,
    only_fixed_costs: onlyFixedCosts || undefined,
    // HIGH VALUE IS A SIZE (#2825, TXN-4): money in and out of 100 or more. It set the signed
    // minimum box to 100, which found income only — never the rent or the mortgage.
    min_size: highValue ? HIGH_VALUE_SIZE : undefined,
    budget_scope: budgetScope || undefined,
  };

  const correctionsMode = kind === "corrections";
  const listQuery = useTransactions(activeFilter, !correctionsMode);
  /* Under the corrections kind nothing of the booking list may reach the page — a list cached
     under the same filter included, which a switched-off query still hands back. */
  const data = correctionsMode ? undefined : listQuery.data;
  const { isLoading, isError, refetch } = listQuery;
  /* THE PAGE IT ASKED FOR, and no more (#1787). An answer holding more rows than the page size was
     drawn whole: 10,000 of them took 15 to 36 seconds to reach the screen. */
  const pageItems = useMemo(
    () => (data?.items ?? []).slice(0, filter.page_size),
    [data?.items, filter.page_size],
  );
  /* THE FOURTH KIND (#1077, F44): balance corrections, which are not bookings (the owner's decision
     of 25 September 2026) and come from a list of their own. A correction is a balance stated anew
     on an account on a day, so a filter on text, tags, category, source, amount or the two quick
     filters cannot be about one: under any of those the list is empty rather than quietly wider. */
  const bookingOnlyFilter =
    !!effectiveSearch ||
    // A counterparty's page (#2825, DRL-3): a correction is paid to no one.
    !!drilldownCounterparty ||
    !!effectiveIban ||
    selectedCategoryIds.length > 0 ||
    selectedTags.length > 0 ||
    !!importSource ||
    effectiveMinAmount !== undefined ||
    effectiveMaxAmount !== undefined ||
    onlySubscriptions ||
    onlyFixedCosts ||
    highValue ||
    // A balance correction is no spending, so the budget counts none.
    budgetScope;
  const correctionsAsked = correctionsMode && !bookingOnlyFilter;
  const corrections = useBalanceCorrections(
    {
      from_date: activeFilter.from_date,
      to_date: activeFilter.to_date,
      account_ids: activeFilter.account_ids,
      sort_by: sortBy === "amount" ? "amount" : undefined,
      sort_dir: sortBy === "amount" || sortBy === "booking_date" ? sortDir : undefined,
      page: filter.page,
      page_size: filter.page_size,
    },
    correctionsAsked,
  );
  const correctionRows = correctionsAsked ? (corrections.data?.items ?? []) : [];
  /* What the head counts and pages through, and whether the rows are coming or failed: the
     bookings', or under that kind the corrections'. */
  const pager = correctionsMode ? (correctionsAsked ? corrections.data : undefined) : data;
  const listLoading = correctionsMode ? corrections.isLoading : isLoading;
  const listError = correctionsMode ? corrections.isError : isError;
  const retryList = correctionsMode ? corrections.refetch : refetch;
  const rowCount = correctionsMode ? correctionRows.length : pageItems.length;
  /* THE BALANCE AFTER EACH ROW (#1077, F19): her fifth column, which the filter gives a meaning or
     takes it away — exactly one account, and the date's order. The server decides both, walks the
     figure back from the balance the dashboard counts, and says it did by naming the currency. */
  const runningCurrency = data?.running_balance_currency ?? null;
  const { data: accounts } = useAccounts();
  /* NO LEDGER, NO ADVICE (#1538). With not one transaction in the database, the empty state's
     second sentence — adjust the period or the filters, or sync again — sends the reader to a
     period, filters and a sync with nothing behind them, on a screen where no filter is on. The
     title alone is what the phone says. Whether there is a ledger at all is read where the
     dashboard reads it (`hasTransactions`): the first booking date. Not known yet counts as none,
     so the sentence never flashes on and off an empty instance. */
  const { data: ledgerRange } = useTransactionsDateRange();
  const hasLedger = ledgerRange?.earliest != null;

  /* THE FOOT'S THREE FIGURES (#1077, F14) are over the whole filter, not the page: the same filter
     with its page and its order taken off, which change what is shown and not what is chosen. Each
     is the server's own `net_base` (per currency, converted, own-account transfers left out, #795),
     asked for the credits, the debits and the whole, so nothing is added up in this file. Under a
     KPI drill-down too (#2774): the summary takes the drill-down's conditions since #2762
     (`kpi_scope`, `exclude_excluded_categories`, `exclude_internal`), and this filter carries them
     as the list's does. */
  const footFilter: TransactionFilter = {
    ...activeFilter,
    page: undefined,
    page_size: undefined,
    sort_by: undefined,
    sort_dir: undefined,
    category_order: undefined,
  };
  /* Not under the corrections kind either: those are not bookings, and the foot sums bookings. */
  const footAsked = !correctionsMode;
  // ONE ANSWER FOR THE THREE (#2696): the whole, and each side as `direction=` would answer it.
  const footNetQuery = useTransactionSummary(footFilter, footAsked, true);
  // A side the direction filter already leaves out holds nothing and is not asked for. Undefined
  // is a figure not here yet: the foot waits for all three rather than print the dash that means
  // "not measured", which `null` (a currency without a rate) still prints.
  const footIn = direction === "debit" ? 0 : footNetQuery.data?.sides?.credit?.net_base;
  const footOut = direction === "credit" ? 0 : footNetQuery.data?.sides?.debit?.net_base;
  const footNet = footNetQuery.data?.net_base;
  /* The three are in the base the server names beside them (#1849); in and net were written in
     euros whatever the base. Not here yet, the formatter's own default, the installation's base. */
  const footBase = footNetQuery.data?.base_currency;
  const footInk = (value: number | null) =>
    value == null ? "text-text-primary" : value < 0 ? "text-expense" : "text-income";

  /* THE SELECTION (#1069, her ruling of 20 September 2026 on #1077): rows are ticked in the list
     and the action bar stands IN THE HEAD, not floating — *"een zwevende balk dekt de laatste rijen
     af — precies de rijen waar je net stond te vinken; de kop is waar de besturing van deze lijst
     al woont; en de telling hoort naast de filter waarbinnen de selectie is gemaakt."* So the
     selection belongs to the filter it was made within: a changed filter clears it, and a turned
     page keeps it — ids, not rows, so a tick on page 2 survives a look at page 3.
     THE TICK LIVES INSIDE THE IDENTITY CELL, not in a column of its own: her four columns and
     their measured track stay exactly as they are. */
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(() => new Set());
  // Sorting and paging re-order or re-window the same filter; they do not change what was chosen within.
  const selectionFilterKey = JSON.stringify({
    ...activeFilter,
    page: undefined,
    sort_by: undefined,
    sort_dir: undefined,
    category_order: undefined,
    list_kind: kind,
  });
  const selectionFilterRef = useRef(selectionFilterKey);
  useEffect(() => {
    if (selectionFilterRef.current === selectionFilterKey) return;
    selectionFilterRef.current = selectionFilterKey;
    setSelectedIds(new Set());
  }, [selectionFilterKey]);
  const pageIds = pageItems.map((row) => row.id);
  const pageSelected = pageIds.filter((id) => selectedIds.has(id)).length;
  const toggleRow = (id: string) =>
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const togglePage = () =>
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (pageSelected === pageIds.length) pageIds.forEach((id) => next.delete(id));
      else pageIds.forEach((id) => next.add(id));
      return next;
    });
  const clearSelection = () => setSelectedIds(new Set());
  /* A row left out of the totals on its own says so (F13, her answer of 24 September); a row whose
     whole category is out does not — the category says it already, and the same badge on a hundred
     rows is noise. */
  const excludedCategoryIds = useMemo(
    () => new Set((categories ?? []).filter((c) => c.is_excluded_from_cashflow).map((c) => c.id)),
    [categories],
  );
  /* THE BADGE SHOWS THE COUNT, and it used to show the length of the array it received —
     which was bounded by a cap inside the endpoint, so the number could never exceed it and
     nothing said so. */
  /* ASKED FOR ONCE THE CARD CAN BE SEEN (#1526). The pair search is a self-join over the whole
     ledger, 0.3–0.5 s cold on production, and on the dashboard this card sits under the KPI rows
     and the cashflow cards. Both requests, the pairs and the hidden-row count (#2054), feed
     nothing but the duplicates button in its head. */
  const { ref: cardRef, inView: cardInView } = useInViewOnce<HTMLDivElement>(COUNTER_IN_VIEW);
  const { data: duplicateSuspects } = useDuplicateSuspects(cardInView);
  const duplicateCount = duplicateSuspects?.total_groups ?? 0;
  const { data: hiddenCount = 0 } = useHiddenCount(cardInView);

  /* Changing the period drops the all-time override, and it no longer ANNOUNCES that.
     "Weergave teruggezet naar de huidige periode" stood in warn ink for 3.5 seconds every time
     the header moved a month — a sentence about our own internal state, in the colour reserved
     for something being wrong, describing a change the reader had just made themselves. The
     Periode/Alles control shows which of the two is on, which is the same fact without the
     announcement. Owner's ruling of 7 August 2026. */
  /* AND IT ALSO FIRED ON MOUNT, which threw away the `txn_all` the initializer above had just
     read out of the URL: the writer stored the key, the reader restored it, and this effect
     cleared it again a tick later. The ruling was about not ANNOUNCING the reset when the period
     moves; it was never about resetting a state nobody had changed yet. So the first run is
     skipped and every later period change behaves exactly as before. */
  const periodChangedOnce = useRef(false);
  useEffect(() => {
    if (!periodChangedOnce.current) {
      periodChangedOnce.current = true;
      return;
    }
    setOverrideAllTime(false);
    setDrilldownAllTime(false);
    setFilter((prev) => ({ ...prev, page: 1 }));
  }, [period?.from_date, period?.to_date]);

  /* A "Show all" inside a drill-down belongs to that drill-down (#2866): another one, or none,
     starts from its own period again. */
  const drilldownKey = JSON.stringify([drilldownType, drilldownCategoryId, drilldownSearch]);
  const [seenDrilldownKey, setSeenDrilldownKey] = useState(drilldownKey);
  if (seenDrilldownKey !== drilldownKey) {
    setSeenDrilldownKey(drilldownKey);
    setDrilldownAllTime(false);
  }

  /* THE WHOLE ACCOUNT, not just its name — the row draws a mark keyed on `manual_account_kind`
     since 12 September 2026, and a map of names cannot answer which kind. */
  const accountMap: Record<string, AccountRead> = {};
  (accounts ?? []).forEach((account: AccountRead) => {
    accountMap[account.id] = account;
  });

  const handleExport = () => {
    api.transactions.exportCsv(activeFilter);
  };
  const openDetails = (id: string) => {
    setDetailTxnId(id);
  };

  const activeTransaction = useMemo(
    () => pageItems.find((txn) => txn.id === detailTxnId) ?? null,
    [detailTxnId, pageItems],
  );

  useEffect(() => {
    if (detailTxnId && !activeTransaction) {
      setDetailTxnId(null);
    }
  }, [activeTransaction, detailTxnId]);

  /* A click on a head: that column, then the other way round, then back to the date's order. Date
     and Amount start latest or largest first; Description and Category start at A (#1077, F45). */
  const handleSortColumn = (col: SortColumn) => {
    const first = col === "description" || col === "category" ? "asc" : "desc";
    if (sortBy !== col) {
      setSortBy(col);
      setSortDir(first);
    } else if (sortDir === first) {
      setSortDir(first === "asc" ? "desc" : "asc");
    } else {
      setSortBy(null);
    }
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const toggleAccount = (id: string) => {
    setSelectedAccountIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const dropCategories = (ids: readonly string[]) => {
    setSelectedCategoryIds((prev) => prev.filter((x) => !ids.includes(x)));
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const accountChips = (accounts ?? []).filter((account) =>
    selectedAccountIds.includes(account.id),
  );
  /* PER FAMILY — her answer C7 of 25 September 2026: a family ticked whole is one label, named by
     its parent, and its cross takes the whole family off again. */
  const categoryChips = chosenByFamily(selectedCategoryIds, categories ?? []);

  /**
   * ONE LIST OF WHAT COUNTS AS A FILTER. Everything else derives from it.
   *
   * There were three, and they had drifted: the count knew about the import source, "only
   * subscriptions" and "only fixed costs"; the other two did not. Switch on one of those three and
   * the badge read 1 while the entire chip row stayed hidden — including the chip that would have
   * switched it back off — and, when the filter matched nothing, the card showed the there-are-no-
   * transactions-at-all copy instead of the filtered-empty copy with its way out. The one state
   * that says "something is hiding your rows" was the one state that denied it.
   *
   * `advanced` is a genuine subset and not a second opinion: it names the filters that live behind
   * the disclosure, so the panel can reopen itself on one that is set. Whether a filter is advanced
   * is now a property of its entry rather than a second list to keep in step.
   */
  const FILTERS: { on: boolean; advanced: boolean }[] = [
    { on: !!searchInput, advanced: false },
    { on: selectedAccountIds.length > 0, advanced: true },
    { on: selectedCategoryIds.length > 0, advanced: true },
    { on: !!direction, advanced: false },
    { on: !!importSource, advanced: true },
    { on: !!qbIban, advanced: true },
    { on: !!qbMerchant, advanced: true },
    { on: !!qbMinAmount, advanced: true },
    { on: !!qbMaxAmount, advanced: true },
    { on: !!parsedSearch.accountIban, advanced: true },
    { on: parsedSearch.minAmount !== undefined, advanced: true },
    { on: parsedSearch.maxAmount !== undefined, advanced: true },
    { on: onlySubscriptions, advanced: true },
    { on: onlyFixedCosts, advanced: true },
    { on: highValue, advanced: true },
    { on: budgetScope, advanced: false },
    { on: !!kind, advanced: false },
    { on: selectedTags.length > 0, advanced: false },
  ];
  const activeFilterCount = FILTERS.filter((f) => f.on).length;
  const hasAnyFilter = activeFilterCount > 0;
  const hasAdvancedFilter = FILTERS.some((f) => f.on && f.advanced);

  useEffect(() => {
    if (hasAdvancedFilter) {
      setFiltersOpen(true);
    }
  }, [hasAdvancedFilter]);

  const applyPreset = (preset: SavedPreset) => {
    setSearchInput(preset.searchInput);
    setSelectedAccountIds(preset.selectedAccountIds);
    setSelectedCategoryIds(preset.selectedCategoryIds);
    setDirection(preset.direction);
    setQbIban(preset.qbIban);
    setQbMerchant(preset.qbMerchant);
    setQbMinAmount(preset.qbMinAmount);
    setQbMaxAmount(preset.qbMaxAmount);
    setImportSource(preset.importSource ?? "");
    setOnlySubscriptions(preset.onlySubscriptions ?? false);
    setOnlyFixedCosts(preset.onlyFixedCosts ?? false);
    setHighValue(preset.highValue ?? false);
    // A set never records the budget's scope: it is the line's, and a set chosen ends it.
    setBudgetScope(false);
    setKind(preset.kind ?? "");
    setSelectedTags(preset.tags ?? []);
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const removePreset = (id: string) => {
    presetsChosen.current = true;
    setSavedPresets((prev) => prev.filter((item) => item.id !== id));
  };

  const applyQuickPreset = (preset: "income" | "expenses" | "high-value") => {
    if (preset === "income") {
      setDirection("credit");
      setSearchInput("");
      setQbMerchant("");
      setQbMinAmount("");
      setQbMaxAmount("");
    }
    if (preset === "expenses") {
      setDirection("debit");
      setSearchInput("");
      setQbMerchant("");
      setQbMinAmount("");
      setQbMaxAmount("");
    }
    if (preset === "high-value") {
      setDirection("");
      setHighValue(true);
    }
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const clearAllFilters = () => {
    setSearchInput("");
    setSelectedAccountIds([]);
    setSelectedCategoryIds([]);
    setDirection("");
    setImportSource("");
    setQbIban("");
    setQbMerchant("");
    setQbMinAmount("");
    setQbMaxAmount("");
    setOnlySubscriptions(false);
    setOnlyFixedCosts(false);
    setHighValue(false);
    setBudgetScope(false);
    setKind("");
    setSelectedTags([]);
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  const selectSuggestion = (value: string) => {
    setSearchInput(value);
    setSuggestOpen(false);
    setSuggestIndex(-1);
    setFilter((prev) => ({ ...prev, page: 1 }));
  };

  // Drilldown: sync external filter props to internal state
  useEffect(() => {
    if (drilldownType !== undefined) {
      setDirection(drilldownType);
      setFilter((prev) => ({ ...prev, page: 1 }));
    }
  }, [drilldownType]);

  useEffect(() => {
    if (drilldownCategoryId !== undefined) {
      setSelectedCategoryIds([drilldownCategoryId]);
      setFilter((prev) => ({ ...prev, page: 1 }));
    }
  }, [drilldownCategoryId]);

  useEffect(() => {
    if (drilldownSearch !== undefined) {
      setSearchInput(drilldownSearch);
      setFilter((prev) => ({ ...prev, page: 1 }));
    }
  }, [drilldownSearch]);

  const drilldownLabel = useMemo(() => {
    if (drilldownSearch) return drilldownSearch;
    if (drilldownCounterparty) return drilldownCounterparty;
    if (drilldownType === "credit") return t("kpi.income");
    if (drilldownType === "debit") return t("kpi.expenses");
    if (drilldownCategoryId) {
      const cat = (categories ?? []).find((c) => c.id === drilldownCategoryId);
      /* Never the raw id. While the categories are still loading this fell back to the `cat_*`
         string and printed it inside the sentence the banner shows. A dash says the same thing
         the reader can act on — the name arrives a moment later. */
      return cat ? catName(cat.id, cat.name) : "—";
    }
    return "";
  }, [
    drilldownSearch,
    drilldownCounterparty,
    drilldownType,
    drilldownCategoryId,
    categories,
    t,
    catName,
  ]);

  const handleClearDrilldown = () => {
    setDirection("");
    setSelectedCategoryIds([]);
    setSearchInput("");
    setFilter((prev) => ({ ...prev, page: 1 }));
    onClearDrilldown?.();
  };

  return (
    // Her card: padding 17/20/14 and a 12px gap between the head, the filter row, the controls
    // and the list — the stack was `p-6` with per-block margins, which is the same idea spelled
    // four different ways and 7px too generous on every edge.
    <div
      /* Her SECOND card measure (G4). The gap was 12 by hand where hers is 14 — the toolbar
        and the table sat two pixels tighter than the two cards beside them, on the one card
        where the rows ARE the answer. */
      /* `isolate`: this card's toolbar is `sticky z-20`, and without a stacking context of its
        own that 20 competes with the whole page. An open pattern-C drawer lifts its card to
        `z-10` and hangs BELOW it, straight over this card's top edge — so the toolbar painted
        over the bottom of the drawer and the last week row read as cut off. Isolating keeps the
        20 local, where it only ever needed to beat this card's own rows. Same shape anywhere a
        positioned child sits under a card that can open a drawer. */
      className="card card-wide isolate flex flex-col gap-[12px]"
      id="transactions"
      ref={cardRef}
    >
      {/* `px-1` gone: it started the banner four pixels inside the card's own content edge, so it
        lined up with nothing. What stays is `mb-4 pb-3 border-b`, which is the SAME shape the
        footer below uses (`mt-4 border-t pt-[11px]`) and blessed in its own note — a separator
        with air on both sides is not the 12px gap spelled a fifth way. */}
      {isDrilldown && (
        <div className="flex items-center gap-2 pb-3 border-b border-accent/20 mb-4">
          <Filter size={12} className="text-accent flex-shrink-0" />
          <span className="text-sm text-text-secondary flex-1">
            {t("transactions.drilldownActive", { label: drilldownLabel })}
          </span>
          {/* The counterparty page IS its filter: there is nothing to clear it to. */}
          {!drilldownCounterparty && (
            <button
              onClick={handleClearDrilldown}
              className="inline-flex items-center gap-1 text-xs text-text-muted hover:text-text-primary transition-colors px-1.5 py-0.5 rounded hover:bg-bg-tint"
            >
              <X size={11} />
              {t("transactions.drilldownClear")}
            </button>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <CardHeader
            icon={Search}
            title={t("transactions.title")}
            badge={
              pager && (
                /* Her count pill: a bordered control chip beside the title, not a figure in
                   the right-hand slot — it counts rows, it is not the card's answer. */
                <span className="tabular inline-flex items-center rounded-full border border-[color:var(--ctl-line)] bg-bg-elevated px-[8px] py-[2px] text-[11.5px] text-text-secondary dark:bg-ctl-bg2">
                  {formatCount(pager.total)}
                </span>
              )
            }
          />
        </div>

        <div className="flex flex-wrap items-center gap-[5px]">
          {/* THE WAY INTO THE LIST'S OWN HELP PAGE (#490): the same 24px box the tool buttons
              beside it take, in the slot the card head reserves on the right. */}
          <HelpLink page="the-transaction-list" />
          <button
            onClick={() => setManualTxnOpen(true)}
            className={TOOL_BUTTON}
            title={t("transactions.addManual")}
            aria-label={t("transactions.addManual")}
          >
            <Plus size={12} strokeWidth={stroke16(1.3)} />
          </button>

          {/* NO CSV UNDER THE CORRECTIONS KIND (#2825, TXN-13): the file is the booking export, and
              a correction is no booking, so under that kind it held every booking of the period
              beneath a screen that lists none — as the foot, the button stands down there. */}
          {!correctionsMode && (
            <button
              onClick={handleExport}
              className={TOOL_BUTTON}
              title={t("transactions.csv")}
              aria-label={t("transactions.csv")}
            >
              <Download size={12} strokeWidth={stroke16(1.3)} />
            </button>
          )}

          <button
            onClick={() => setImportOpen(true)}
            className={TOOL_BUTTON}
            title={t("transactions.import")}
            aria-label={t("transactions.import")}
          >
            <Upload size={12} strokeWidth={stroke16(1.3)} />
          </button>

          {/* While any row is hidden the way back stays, without a number and onto Hidden when
              no pair is open (#2054): the help promises a hidden row can always be put back. */}
          {(duplicateCount > 0 || hiddenCount > 0) && (
            <button
              onClick={() => {
                setDuplicatesView(duplicateCount > 0 ? "suspects" : "hidden");
                setDuplicatesOpen(true);
              }}
              className={cn(TOOL_BUTTON, "relative")}
              title={t("transactions.duplicatesTitle")}
              aria-label={t("transactions.duplicatesTitle")}
            >
              <Copy size={12} strokeWidth={stroke16(1.3)} />
              {duplicateCount > 0 && (
                <span className="absolute -right-1.5 -top-1.5 inline-flex items-center rounded-full bg-text-primary px-[4px] text-[10.5px] font-medium leading-[17px] text-bg-base">
                  {duplicateSuspects?.truncated ? `${duplicateCount}+` : duplicateCount}
                </span>
              )}
            </button>
          )}
        </div>
      </div>

      <div className="sticky top-0 z-20 -mx-3.5 flex flex-col gap-[12px] bg-[color:var(--card-ground)] px-3.5 pb-2 pt-2">
        {/* HER ACTION BAR (#1069): it REPLACES the filter row for as long as a selection exists —
          the count on the left, the actions on the right, *Clear selection* at the far right. It
          stands in the head because that is where this list's controls already live, and a bar
          that floated at the foot would cover the last rows, the ones just ticked. The filter row
          returns the moment the selection is gone. */}
        {selectedIds.size > 0 ? (
          <div
            data-selection-bar={selectedIds.size}
            className="flex min-h-[38px] flex-wrap items-center gap-[9px]"
          >
            <span className="text-[13px] font-semibold text-text-primary">
              {t("transactions.selection.count", { count: selectedIds.size })}
            </span>
            <span className="flex-1" />
            {/* THE ACTIONS, on the right, before *Clear selection* (#1070 and on). */}
            <SelectionCategoryAction ids={[...selectedIds]} onDone={clearSelection} />
            <SelectionTagsAction
              ids={[...selectedIds]}
              present={Array.from(
                new Set(
                  pageItems
                    .filter((row) => selectedIds.has(row.id))
                    .flatMap((row) => row.tags ?? []),
                ),
              )}
              onDone={clearSelection}
            />
            <button
              type="button"
              onClick={clearSelection}
              className="inline-flex items-center gap-[6px] whitespace-nowrap rounded-full border border-border bg-bg-surface px-[13px] py-[8px] text-[13px] text-text-secondary transition-colors hover:bg-bg-tint hover:text-text-primary"
            >
              <X size={11} strokeWidth={stroke16(1.3)} />
              {t("transactions.selection.clear")}
            </button>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-[9px]">
            {/* NO PERIOD CHIP. It printed the month a second time, twelve pixels under a header
          whose title IS that month (R29) and beside a Periode/Alles control that already says
          which of the two is on. Her own toolbar draws neither. Owner's ruling of 7 August 2026.
          `periodLabel` is still taken — the drilldown panel passes it and reads it elsewhere. */}
            <div className="relative basis-full min-w-0 sm:basis-auto sm:min-w-[240px] sm:flex-1">
              {/* THE RING GOES ON THE PILL, not on the text run inside it. Her `invoerveld` calls a field
                the thing that carries a ground and a 1px border, and that is this span — the input
                is transparent and borderless. Outlining the child would draw a square 28px in from
                the field's left edge, inside its own rounded border. `focus-within` rather than
                `has-[:focus-visible]` because the pill has exactly one focusable child and a text
                input always warrants the ring. */}
              <span className="flex items-center gap-[9px] rounded-full border border-[color:var(--ctl-line)] bg-bg-elevated px-[13px] py-[9px] text-[13px] focus-within:outline focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-[color:rgb(var(--focus-ring))] dark:bg-ctl-bg2">
                <Search
                  size={12}
                  strokeWidth={stroke16(1.3)}
                  className="pointer-events-none flex-shrink-0 text-text-muted"
                />
                <input
                  type="text"
                  data-search-input
                  placeholder={t("transactions.searchByPlaceholder")}
                  value={searchInput}
                  onFocus={() => {
                    if (suggestionItems.length) {
                      setSuggestOpen(true);
                    }
                  }}
                  onBlur={() => {
                    setTimeout(() => {
                      setSuggestOpen(false);
                      setSuggestIndex(-1);
                    }, 120);
                  }}
                  onChange={(event) => {
                    setSearchInput(event.target.value);
                    setSuggestOpen(true);
                    setSuggestIndex(-1);
                    setFilter((prev) => ({ ...prev, page: 1 }));
                  }}
                  onKeyDown={(event) => {
                    if (!suggestionItems.length) {
                      return;
                    }

                    if (event.key === "ArrowDown") {
                      event.preventDefault();
                      setSuggestOpen(true);
                      setSuggestIndex((prev) =>
                        prev + 1 >= suggestionItems.length ? 0 : prev + 1,
                      );
                      return;
                    }

                    if (event.key === "ArrowUp") {
                      event.preventDefault();
                      setSuggestOpen(true);
                      setSuggestIndex((prev) =>
                        prev <= 0 ? suggestionItems.length - 1 : prev - 1,
                      );
                      return;
                    }

                    if (
                      event.key === "Enter" &&
                      suggestOpen &&
                      suggestIndex >= 0 &&
                      suggestIndex < suggestionItems.length
                    ) {
                      event.preventDefault();
                      // suggestIndex bounds-checked above (>= 0 and < length)
                      selectSuggestion(suggestionItems[suggestIndex]!);
                      return;
                    }

                    if (event.key === "Escape") {
                      setSuggestOpen(false);
                      setSuggestIndex(-1);
                    }
                  }}
                  className="w-full min-w-0 border-0 bg-transparent p-0 text-[13px] leading-[17px] text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-0"
                />
              </span>

              {suggestOpen && suggestionItems.length > 0 && (
                <div className="absolute z-40 mt-1 w-full bg-bg-surface border border-border rounded-card shadow-lg overflow-hidden">
                  {suggestionItems.map((item, index) => (
                    <button
                      key={`${item}-${index}`}
                      onMouseDown={(event) => {
                        event.preventDefault();
                        selectSuggestion(item);
                      }}
                      className={cn(
                        "w-full text-left px-3 py-1.5 text-caption transition-colors",
                        suggestIndex === index
                          ? "bg-bg-tint text-text-primary"
                          : "text-text-secondary hover:bg-bg-tint",
                      )}
                    >
                      {item}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <button
              onClick={() => {
                setDirection((prev) => (prev === "credit" ? "" : "credit"));
                setKind("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className={cn(
                "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-[15px] py-[8px] text-[13px] transition-colors",
                direction === "credit"
                  ? "border-income/50 bg-income-soft text-income"
                  : "border-border bg-bg-surface text-text-secondary hover:border-income hover:text-income",
              )}
            >
              {t("transactions.filterIncome")}
            </button>

            <button
              onClick={() => {
                setDirection((prev) => (prev === "debit" ? "" : "debit"));
                setKind("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className={cn(
                "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-[15px] py-[8px] text-[13px] transition-colors",
                direction === "debit"
                  ? "border-expense/50 bg-expense-soft text-expense"
                  : "border-border bg-bg-surface text-text-secondary hover:border-expense hover:text-expense",
              )}
            >
              {t("transactions.filterExpenses")}
            </button>

            {/* THE OTHER TWO KINDS (#1077, F44) stand beside the two that were here — her answer of
              20 September 2026 keeps them in this row. One kind at a time: each pill clears the
              others, as Income and Expenses already cleared each other. */}
            <button
              onClick={() => {
                setKind((prev) => (prev === "transfers" ? "" : "transfers"));
                setDirection("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className={cn(
                "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-[15px] py-[8px] text-[13px] transition-colors",
                kind === "transfers"
                  ? "border-transfer/50 bg-transfer-soft text-transfer"
                  : "border-border bg-bg-surface text-text-secondary hover:border-transfer hover:text-transfer",
              )}
            >
              {t("transactions.filterTransfers")}
            </button>

            <button
              onClick={() => {
                setKind((prev) => (prev === "corrections" ? "" : "corrections"));
                setDirection("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className={cn(
                "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-[15px] py-[8px] text-[13px] transition-colors",
                kind === "corrections"
                  ? "border-accent bg-accent/10 text-accent"
                  : "border-border bg-bg-surface text-text-secondary hover:border-accent hover:text-accent",
              )}
            >
              {t("transactions.filterCorrections")}
            </button>

            <TagFilterButton
              value={selectedTags}
              onChange={(tags) => {
                setSelectedTags(tags);
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
            />

            <button
              onClick={() => setFiltersOpen((v) => !v)}
              className="inline-flex items-center gap-[6px] whitespace-nowrap rounded-full border border-border bg-bg-surface px-[13px] py-[8px] text-[13px] text-text-secondary transition-colors hover:bg-bg-tint hover:text-text-primary"
              title={t("transactions.searchByPlaceholder")}
              aria-label={t("transactions.searchByPlaceholder")}
              aria-expanded={filtersOpen}
              aria-controls={filtersId}
            >
              <Filter size={11} strokeWidth={stroke16(1.3)} />
              <span className="hidden sm:inline">{t("common.moreOptions")}</span>
              {activeFilterCount > 0 && (
                <span className="tabular inline-flex items-center rounded-full bg-text-primary px-[4px] text-[10.5px] font-medium leading-[17px] text-bg-base">
                  {activeFilterCount}
                </span>
              )}
              <ChevronDown
                size={8}
                strokeWidth={stroke16(1.3)}
                className={cn(
                  "transition-transform duration-[var(--t-kaart)]",
                  filtersOpen && "rotate-180",
                )}
              />
            </button>

            {!isDrilldown && period?.from_date && (
              <div className="flex flex-shrink-0 items-center gap-[2px] rounded-full border border-border bg-bg-elevated p-[3px]">
                <button
                  onClick={() => {
                    setOverrideAllTime(false);
                    setFilter((prev) => ({ ...prev, page: 1 }));
                  }}
                  className={cn(
                    "rounded-full px-[12px] py-[5px] text-[11.5px] leading-none transition-colors",
                    !overrideAllTime
                      ? "bg-text-primary font-semibold text-bg-surface"
                      : "text-text-muted hover:text-text-secondary",
                  )}
                >
                  {t("transactions.scopePeriod")}
                </button>
                <button
                  onClick={() => {
                    setOverrideAllTime(true);
                    setFilter((prev) => ({ ...prev, page: 1 }));
                  }}
                  className={cn(
                    "rounded-full px-[12px] py-[5px] text-[11.5px] leading-none transition-colors",
                    overrideAllTime
                      ? "bg-text-primary font-semibold text-bg-surface"
                      : "text-text-muted hover:text-text-secondary",
                  )}
                >
                  {t("transactions.scopeAll")}
                </button>
              </div>
            )}

            {/* NO "CLEAR ALL" HERE — her ruling of 11 August. The card had two, and they were not
            duplicates because they do the same thing but because one of them does it in the wrong
            place: among the controls that switch filters ON it reads as one more thing to choose,
            and the word stands without its subject. At the END of the chip row it stands behind
            the things it removes and closes the row it clears — five chips and then "Clear all"
            says which all. Same reasoning as the flagged-select control on the workbench: what
            undoes something belongs with what is there, not with what you can do. */}
          </div>
        )}

        <AnimatePresence initial={false}>
          {filtersOpen && (
            <motion.div
              id={filtersId}
              key="advanced-filters"
              initial={{ height: 0, opacity: 0, overflow: "hidden" }}
              animate={{ height: "auto", opacity: 1, overflow: "visible" }}
              exit={{ height: 0, opacity: 0, overflow: "hidden", transition: vormWeg }}
              transition={vorm}
            >
              <div className="rounded-card border border-border-soft/80 bg-bg-tint/40 p-3 mb-2">
                {/* Row 1: IBAN / Tegenpartij / Min bedrag / Max bedrag */}
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-2">
                  <input
                    value={qbIban}
                    onChange={(event) => {
                      setQbIban(event.target.value);
                      setFilter((prev) => ({ ...prev, page: 1 }));
                    }}
                    placeholder={t("transactions.iban")}
                    className="input-base"
                  />
                  <input
                    value={qbMerchant}
                    onChange={(event) => {
                      setQbMerchant(event.target.value);
                      setFilter((prev) => ({ ...prev, page: 1 }));
                    }}
                    placeholder={t("transactions.counterparty")}
                    className="input-base"
                  />
                  <div className="min-w-0">
                    <input
                      value={qbMinAmount}
                      onChange={(event) => {
                        setQbMinAmount(event.target.value);
                        setAmountRefused((r) => ({ ...r, min: false }));
                        setFilter((prev) => ({ ...prev, page: 1 }));
                      }}
                      onBlur={() =>
                        setAmountRefused((r) => ({ ...r, min: unreadableAmount(qbMinAmount) }))
                      }
                      placeholder={t("transactions.minAmount")}
                      aria-invalid={minRefused || undefined}
                      aria-describedby={minRefused ? `${filtersId}-min-refused` : undefined}
                      className={cn("input-base w-full", minRefused && REFUSED_RING)}
                    />
                    {minRefused && (
                      <FieldRefusal id={`${filtersId}-min-refused`}>
                        {t("common.amountUnreadable")}
                      </FieldRefusal>
                    )}
                  </div>
                  <div className="min-w-0">
                    <input
                      value={qbMaxAmount}
                      onChange={(event) => {
                        setQbMaxAmount(event.target.value);
                        setAmountRefused((r) => ({ ...r, max: false }));
                        setFilter((prev) => ({ ...prev, page: 1 }));
                      }}
                      onBlur={() =>
                        setAmountRefused((r) => ({ ...r, max: unreadableAmount(qbMaxAmount) }))
                      }
                      placeholder={t("transactions.maxAmount")}
                      aria-invalid={maxRefused || undefined}
                      aria-describedby={maxRefused ? `${filtersId}-max-refused` : undefined}
                      className={cn("input-base w-full", maxRefused && REFUSED_RING)}
                    />
                    {maxRefused && (
                      <FieldRefusal id={`${filtersId}-max-refused`}>
                        {t("common.amountUnreadable")}
                      </FieldRefusal>
                    )}
                  </div>
                </div>

                {/* Row 2: accounts / categories / source — uniform height matching the inputs */}
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-2 items-start">
                  <details data-autoclose className="group relative">
                    <summary className="list-none cursor-pointer input-base flex h-9 items-center justify-between text-text-secondary">
                      <span>
                        {t("transactions.accountsCount", { count: selectedAccountIds.length })}
                      </span>
                      <ChevronDown
                        size={13}
                        className="text-text-subtle group-open:rotate-180 transition-transform duration-[var(--t-kaart)]"
                      />
                    </summary>
                    <div className="absolute left-0 mt-1 z-30 min-w-[300px] max-h-72 overflow-auto bg-bg-surface border border-border rounded-card p-2 shadow-lg">
                      {(accounts ?? []).map((account) => (
                        <label
                          key={account.id}
                          className="flex items-start gap-2 px-2 py-1.5 text-caption text-text-secondary hover:bg-bg-tint rounded-input cursor-pointer"
                        >
                          <input
                            type="checkbox"
                            className="accent-accent"
                            checked={selectedAccountIds.includes(account.id)}
                            onChange={() => toggleAccount(account.id)}
                          />
                          <span>
                            {account.name} ·{" "}
                            <span className="font-mono text-text-subtle">{account.iban}</span>
                          </span>
                        </label>
                      ))}
                    </div>
                  </details>

                  {/* HER MULTI-SELECT — answer A2 of 24 September 2026: the one category picker with
                    ticks, where a native list of every category stood. A parent's tick is its
                    whole family, sent id by id, because the server matches ids exactly. */}
                  <CategoryMultiPickerButton
                    categories={categories ?? []}
                    value={selectedCategoryIds}
                    onChange={(ids) => {
                      setSelectedCategoryIds(ids);
                      setFilter((prev) => ({ ...prev, page: 1 }));
                    }}
                    placeholder={t("transactions.categoriesCount", { count: 0 })}
                    className="input-base flex h-9 w-full items-center justify-between text-text-secondary"
                  />

                  <div>
                    <Select
                      value={importSource || "all"}
                      onValueChange={(v) => {
                        setImportSource(v === "all" ? "" : (v as typeof importSource));
                        setFilter((prev) => ({ ...prev, page: 1 }));
                      }}
                    >
                      <SelectTrigger className="input-base w-full h-9">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">{t("transactions.sourceAll")}</SelectItem>
                        <SelectItem value="psd2">
                          <span className="flex items-center gap-1.5">
                            <Globe size={11} />
                            {t("transactions.sourceBankSync")}
                          </span>
                        </SelectItem>
                        <SelectItem value="statement_import">
                          <span className="flex items-center gap-1.5">
                            <FileText size={11} />
                            {t("transactions.sourceStatementImport")}
                          </span>
                        </SelectItem>
                        <SelectItem value="manual">
                          <span className="flex items-center gap-1.5">
                            <Pencil size={11} />
                            {t("transactions.sourceManual")}
                          </span>
                        </SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  {/* THE SORT, with best match among its choices — her answer of 25 September 2026
                    (#1389): "Standaard op datum; Beste match als keuze in de sortering." The column
                    heads still sort on date and amount; this is the same state, holding the third
                    choice the heads have no room for. */}
                  <Select
                    value={sortBy ?? "booking_date"}
                    onValueChange={(v) => {
                      const next = v as SortColumn | "best_match";
                      setSortBy(next);
                      setSortDir(next === "description" || next === "category" ? "asc" : "desc");
                      setFilter((prev) => ({ ...prev, page: 1 }));
                    }}
                  >
                    <SelectTrigger
                      className="input-base w-full h-9"
                      aria-label={t("transactions.sortLabel")}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="booking_date">{t("transactions.sortDate")}</SelectItem>
                      <SelectItem value="amount">{t("transactions.sortAmount")}</SelectItem>
                      <SelectItem value="description">
                        {t("transactions.sortDescription")}
                      </SelectItem>
                      <SelectItem value="category">{t("transactions.sortCategory")}</SelectItem>
                      <SelectItem value="best_match">{t("transactions.sortBestMatch")}</SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                {amountRangeInvalid && (
                  <div
                    role="alert"
                    className="rounded-card border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn mb-2"
                  >
                    {t("transactions.amountRangeInvalid")}
                  </div>
                )}

                {/* Saved presets row */}
                {savedPresets.length > 0 && (
                  <div className="flex items-center gap-2 flex-wrap mb-2">
                    {savedPresets.map((preset) => (
                      <div key={preset.id} className="chip">
                        <button
                          onClick={() => applyPreset(preset)}
                          className="text-text-primary hover:text-accent"
                        >
                          {preset.label}
                        </button>
                        <button
                          onClick={() => removePreset(preset.id)}
                          className="text-text-subtle hover:text-danger"
                          title={t("transactions.removePreset")}
                        >
                          <X size={10} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                {/* Divider + snelfilters + save preset */}
                <div className="border-t border-border-soft/60 pt-2 flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-[10.5px] font-medium text-text-muted/60 mr-0.5">
                      {t("transactions.quickFilters")}:
                    </span>
                    <button
                      onClick={() => applyQuickPreset("high-value")}
                      className={cn(
                        "chip transition-colors",
                        highValue
                          ? "border-accent text-accent bg-accent/10"
                          : "hover:border-accent hover:text-accent",
                      )}
                    >
                      {t("transactions.filterHighValue")}
                    </button>
                    <button
                      onClick={() => {
                        setOnlySubscriptions((v) => !v);
                        setFilter((prev) => ({ ...prev, page: 1 }));
                      }}
                      className={cn(
                        "chip transition-colors",
                        onlySubscriptions
                          ? "border-accent text-accent bg-accent/10"
                          : "hover:border-accent hover:text-accent",
                      )}
                    >
                      {t("transactions.filterSubscriptions")}
                    </button>
                    <button
                      onClick={() => {
                        setOnlyFixedCosts((v) => !v);
                        setFilter((prev) => ({ ...prev, page: 1 }));
                      }}
                      className={cn(
                        "chip transition-colors",
                        onlyFixedCosts
                          ? "border-accent text-accent bg-accent/10"
                          : "hover:border-accent hover:text-accent",
                      )}
                    >
                      {t("transactions.filterFixedCosts")}
                    </button>
                  </div>

                  {hasAnyFilter && (
                    <button
                      onClick={() => {
                        const label = window.prompt(
                          t("transactions.presetNamePrompt") ?? t("transactions.presetName"),
                        );
                        if (label?.trim()) {
                          const preset: SavedPreset = {
                            id: makePresetId(),
                            label: label.trim(),
                            searchInput,
                            selectedAccountIds,
                            selectedCategoryIds,
                            direction,
                            qbIban,
                            qbMerchant,
                            qbMinAmount,
                            qbMaxAmount,
                            importSource,
                            onlySubscriptions,
                            onlyFixedCosts,
                            highValue,
                          };
                          presetsChosen.current = true;
                          setSavedPresets((prev) => [preset, ...prev].slice(0, 12));
                        }
                      }}
                      className="inline-flex items-center gap-1.5 text-[11.5px] text-text-muted hover:text-text-secondary transition-colors"
                    >
                      <Save size={11} />
                      {t("transactions.saveCurrentFilters")}
                    </button>
                  )}
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      {/* /sticky toolbar */}

      {hasAnyFilter && (
        <div className="mb-4 flex items-center gap-2 flex-wrap">
          {accountChips.map((account) => (
            <button
              key={`acc-${account.id}`}
              onClick={() => toggleAccount(account.id)}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipAccount", { name: account.name })}
              <X size={10} />
            </button>
          ))}

          {categoryChips.map(({ head: category, ids }) => {
            const CategoryIcon = getCategoryIcon(category.icon);
            const iconColor = categoryMarkColor(category);
            return (
              <button
                key={`cat-${category.id}`}
                onClick={() => dropCategories(ids)}
                className="chip hover:border-danger hover:text-danger transition-colors"
              >
                <span
                  className="inline-flex h-4 w-4 items-center justify-center rounded-sm"
                  style={{ color: iconColor }}
                >
                  <CategoryIcon size={12} />
                </span>
                {t("transactions.chipCategory", { name: categoryLabel(category) })}
                <X size={10} />
              </button>
            );
          })}

          {direction && (
            <button
              onClick={() => setDirection("")}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {/* THE WORD, not the token. `direction` is the raw state — "debit" / "credit" — and
                it went straight into a translated sentence, so the chip read "Richting: debit"
                beside a button this same toolbar labels "Kosten". Same defect as the import-source
                labels, reached by interpolation instead of by a literal. */}
              {t("transactions.chipDirection", {
                direction: t(
                  direction === "debit"
                    ? "transactions.filterExpenses"
                    : "transactions.filterIncome",
                ),
              })}
              <X size={10} />
            </button>
          )}

          {kind && (
            <button
              onClick={() => {
                setKind("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {t(
                kind === "transfers"
                  ? "transactions.filterTransfers"
                  : "transactions.filterCorrections",
              )}
              <X size={10} />
            </button>
          )}

          {selectedTags.map((tag) => (
            <button
              key={`tag-${tag}`}
              onClick={() => {
                setSelectedTags((prev) => prev.filter((x) => x !== tag));
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipTag", { tag })}
              <X size={10} />
            </button>
          ))}

          {importSource && (
            <button
              onClick={() => {
                setImportSource("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {(() => {
                const meta = importSourceMeta(importSource);
                const Icon = meta.icon;
                return (
                  <span className="flex items-center gap-1">
                    <Icon size={10} />
                    {t(meta.labelKey)}
                  </span>
                );
              })()}
              <X size={10} />
            </button>
          )}

          {!!effectiveIban && (
            <button
              onClick={() => {
                setQbIban("");
                setSearchInput((prev) =>
                  prev
                    .replace(/\biban:[^\s]+\b/gi, "")
                    .replace(/\s+/g, " ")
                    .trim(),
                );
              }}
              className="chip font-mono hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipIban", { iban: effectiveIban })}
              <X size={10} />
            </button>
          )}

          {effectiveMinAmount !== undefined && (
            <button
              onClick={() => {
                setQbMinAmount("");
                setSearchInput((prev) =>
                  prev
                    .replace(/\bamount>\S+/gi, "")
                    .replace(/\s+/g, " ")
                    .trim(),
                );
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {/* MONEY GOES THROUGH THE FORMATTER, and this chip was the one place it did not:
                  the raw number reached the sentence, so the filter read "Bedrag > 1500" —
                  no currency, no separator, no cents. A number in a template that is money
                  needs more than grouping, which is why the interpolator cannot rescue it. */}
              {t("transactions.chipAmountMin", { value: formatEur(effectiveMinAmount, "exact") })}
              <X size={10} />
            </button>
          )}

          {effectiveMaxAmount !== undefined && (
            <button
              onClick={() => {
                setQbMaxAmount("");
                setSearchInput((prev) =>
                  prev
                    .replace(/\bamount<\S+/gi, "")
                    .replace(/\s+/g, " ")
                    .trim(),
                );
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipAmountMax", { value: formatEur(effectiveMaxAmount, "exact") })}
              <X size={10} />
            </button>
          )}

          {onlySubscriptions && (
            <button
              onClick={() => {
                setOnlySubscriptions(false);
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip border-accent text-accent hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipSubscriptions")}
              <X size={10} />
            </button>
          )}

          {onlyFixedCosts && (
            <button
              onClick={() => {
                setOnlyFixedCosts(false);
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip border-accent text-accent hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipFixedCosts")}
              <X size={10} />
            </button>
          )}

          {highValue && (
            <button
              onClick={() => {
                setHighValue(false);
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip border-accent text-accent hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.filterHighValue")}
              <X size={10} />
            </button>
          )}

          {budgetScope && (
            <button
              onClick={() => {
                setBudgetScope(false);
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip border-accent text-accent hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipBudgetScope")}
              <X size={10} />
            </button>
          )}

          {!!effectiveSearch && (
            <button
              onClick={() => {
                setSearchInput("");
                setQbMerchant("");
                setFilter((prev) => ({ ...prev, page: 1 }));
              }}
              className="chip hover:border-danger hover:text-danger transition-colors"
            >
              {t("transactions.chipSearch")}
              <X size={10} />
            </button>
          )}

          <button
            onClick={clearAllFilters}
            className="chip bg-danger-soft text-danger border-danger/30"
          >
            {t("transactions.clearAll")}
            <X size={10} />
          </button>
        </div>
      )}

      {categoriesFailed && !listError && (
        <ErrorState onRetry={() => void categoriesQuery.refetch()} className="mb-4" />
      )}

      {listError && (
        <div className="mb-4 rounded-card border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger flex items-center justify-between gap-3">
          {/* The translated sentence and nothing else: `error.message` is the backend's own
              English diagnostic, appended in front of a reader in all 22 locales (#646/#654). */}
          <span>{t("transactions.loadFailed")}</span>
          <button
            onClick={() => {
              void retryList();
            }}
            className="px-2 py-1 rounded-input border border-danger/40 hover:border-danger text-xs font-medium"
          >
            {t("common.retry")}
          </button>
        </div>
      )}

      {/* ABOVE THE ROWS, not below them — the owner's ruling of 12 September 2026: *"de
        paginering onderaan transacties moet verplaatst worden naar boven, dat is handiger."* The
        card does not scroll, it paginates, so at the foot the control sat past the ten rows the
        reader had just read and asked them to travel back up afterwards. At the head it is
        where the hand already is, beside the filters that set what is being paged through.
        THE RULE DOES NOT COME WITH IT. Her footer carried a border-top to cut the count off from
        the rows above it; at the head the column head's own rule already does that, and a second
        line 40px above it drew a box around three words.
        Everything else is hers — the count at 11.5px and two 28x26 buttons on the tools ground
        carrying REAL arrows. A "←" is a text glyph: it follows the type rather than the thing it
        stands for, the same objection her spec makes to a ⇅ on the sort headers. */}
      {pager && pager.pages > 1 && (
        <div className="mb-3 flex items-center justify-between text-[11.5px] text-text-muted">
          <span>
            {/* Grouped, like every other figure: this card's own note puts the real scale at 2.146
                pages, and "van 2146" is the one number on the screen spelled a different way. */}
            {t("transactions.pageOf", {
              page: formatCount(pager.page),
              pages: formatCount(pager.pages),
            })}
          </span>
          <div className="flex gap-2">
            <button
              disabled={pager.page <= 1}
              onClick={() => setFilter((prev) => ({ ...prev, page: (prev.page ?? 1) - 1 }))}
              aria-label={t("common.previous")}
              className="grid h-[26px] w-[28px] place-items-center rounded-[9px] bg-ctl-bg2 text-text-muted transition-colors hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
            >
              <ChevronLeft size={12} strokeWidth={stroke16(1.6)} />
            </button>
            <button
              disabled={pager.page >= pager.pages}
              onClick={() => setFilter((prev) => ({ ...prev, page: (prev.page ?? 1) + 1 }))}
              aria-label={t("common.next")}
              className="grid h-[26px] w-[28px] place-items-center rounded-[9px] bg-ctl-bg2 text-text-primary transition-colors hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
            >
              <ChevronRight size={12} strokeWidth={stroke16(1.6)} />
            </button>
          </div>
        </div>
      )}

      {/* NO SCROLL WINDOW. "Deze kaart scrollt niet, hij pagineert. Dat is de juiste vorm voor
        een werkvlak" — and a scroll container is what forced the toolbar and the column head to
        become sticky, two follow-ons that only existed because the rows ran on. */}
      <div className="overflow-x-hidden">
        <table className="text-table w-full table-fixed border-separate border-spacing-0 px-2">
          {/* Her column track, as ratios of the 1206px content she measured on:
              638 / 274 / 102 / 112 / 24. A table keeps the sort headers, the alignment and the
              keyboard behaviour; only the widths had to move. */}
          {/* THE AMOUNT KEEPS ITS 112px AT EVERY WIDTH (#2588). As 9.3% of the table it shrank
              with the screen: at 890 CSS px a four-figure amount stood 6px from the date and a
              five-figure one ran into it. The description takes the slack instead (no width of
              its own), so at her 1206px it is 638px as before, and with the running balance —
              112px too, out of the description's track (#1077, F19) — 526px as before. */}
          <colgroup>
            <col />
            <col className="hidden w-[22.7%] sm:table-column" />
            <col className="hidden w-[8.5%] sm:table-column" />
            <col className="w-[112px]" />
            {runningCurrency !== null && <col className="hidden w-[112px] sm:table-column" />}
            <col className="w-[6.6%]" />
          </colgroup>
          {/* Not sticky: the note above says why, and there is no scroll window left for a sticky
              head to stick inside. Left as a class it was a promise the layout can no longer keep. */}
          <thead className="bg-[color:var(--card-ground)]">
            <tr className="[&>th]:border-b [&>th]:border-border">
              <th className="label-micro px-[4px] pb-[8px] pt-0 text-left">
                <span className="inline-flex items-center gap-[9px]">
                  {/* THE PAGE'S TICK: every row on this page, or none of them. Indeterminate while
                    some are — the native state, so a screen reader hears it as such. */}
                  {pageIds.length > 0 && (
                    <input
                      type="checkbox"
                      className="h-[13px] w-[13px] cursor-pointer accent-[color:rgb(var(--c-text-primary))]"
                      aria-label={t("transactions.selection.selectPage")}
                      checked={pageSelected > 0 && pageSelected === pageIds.length}
                      ref={(el) => {
                        if (el)
                          el.indeterminate = pageSelected > 0 && pageSelected < pageIds.length;
                      }}
                      onChange={togglePage}
                    />
                  )}
                  <button
                    type="button"
                    onClick={() => handleSortColumn("description")}
                    className="inline-flex items-center gap-1 text-left label-micro hover:text-text-primary transition-colors"
                  >
                    {t("transactions.colDescription")}
                    <SortArrow on={sortBy === "description"} dir={sortDir} />
                  </button>
                </span>
              </th>
              <th className="label-micro hidden px-[4px] pb-[8px] pt-0 text-left sm:table-cell">
                <button
                  type="button"
                  onClick={() => handleSortColumn("category")}
                  className="inline-flex items-center gap-1 text-left label-micro hover:text-text-primary transition-colors"
                >
                  {t("transactions.colCategory")}
                  <SortArrow on={sortBy === "category"} dir={sortDir} />
                </button>
              </th>
              <th className="label-micro hidden px-[4px] pb-[8px] pt-0 text-right sm:table-cell">
                <button
                  onClick={() => handleSortColumn("booking_date")}
                  className="inline-flex w-full items-center justify-end gap-1 text-right label-micro hover:text-text-primary transition-colors"
                >
                  {t("transactions.colDate")}
                  <SortArrow on={sortBy === "booking_date"} dir={sortDir} />
                </button>
              </th>
              <th className="label-micro px-[4px] pb-[8px] pt-0 text-right">
                <button
                  onClick={() => handleSortColumn("amount")}
                  className="inline-flex w-full items-center justify-end gap-1 text-right label-micro hover:text-text-primary transition-colors"
                >
                  {t("transactions.colAmount")}
                  <SortArrow on={sortBy === "amount"} dir={sortDir} />
                </button>
              </th>
              {runningCurrency !== null && (
                <th className="label-micro hidden px-[4px] pb-[8px] pt-0 text-right sm:table-cell">
                  {t("transactions.colRunningBalance")}
                </th>
              )}
              <th className="pb-[8px] pr-1 pt-0" />
            </tr>
          </thead>

          <tbody>
            {listLoading
              ? Array.from({ length: filter.page_size ?? 10 }).map((_, i) => (
                  <tr key={i} className="border-b border-dashed border-border-soft/80">
                    {Array.from({ length: 5 }).map((__, j) => (
                      <td
                        key={j}
                        className={cn(
                          "py-3 px-3",
                          j === 4 && "pr-1",
                          (j === 1 || j === 2) && "hidden sm:table-cell",
                        )}
                      >
                        <div className="skeleton h-4" />
                      </td>
                    ))}
                  </tr>
                ))
              : pageItems.map((transaction) => {
                  return (
                    <tr
                      key={transaction.id}
                      onClick={() => openDetails(transaction.id)}
                      /* THE ROW TAKES THE FOCUS now that the chevron has gone (above). Enter and
                        Space are the two keys a button answers to, and `preventDefault` on Space
                        stops the page scrolling out from under the drawer that just opened.
                        NO `role="button"` AND NO `aria-label`, both of which were written here
                        first and both of which cost more than they bought: a role of button takes
                        the element out of the table, so a screen reader stops announcing "row 3
                        of 10" and the cells lose the columns they belong to, and an aria-label on
                        a row REPLACES the row's content as its accessible name — the reader would
                        hear "open this transaction" where the counterparty, the category, the date
                        and the amount used to be. A focusable row inside a table is the ordinary
                        grid pattern; it keeps everything it announces and gains a key. */
                      tabIndex={0}
                      onKeyDown={(event) => {
                        if (event.target !== event.currentTarget) return;
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          openDetails(transaction.id);
                        }
                      }}
                      className={cn(
                        /* 140ms, her row pace. `transition-colors` alone is Tailwind's 150ms
                           default, and the table is a recorded deviation for its STRUCTURE (a
                           real <table>, which cannot take `.row-actionable`'s negative inline
                           margin) — not for its timing. */
                        "group cursor-pointer transition-colors duration-[var(--t-vinger)] [&:hover>td]:bg-bg-tint",
                        "[&>td]:border-b [&>td]:border-border-soft",
                      )}
                    >
                      {/* Identity: logo + merchant name + payment badge + human description + account + tags */}
                      <td className="px-[4px] py-[13px] align-middle">
                        {(() => {
                          const { displayName, paymentBadge, secondaryLine, cardMethod } =
                            parseTxnDisplay(transaction);
                          /* THE NAME THE ROW SHOWS (#1234, her answer of 21 September): the
                             reader's own label when there is one, the bank's text otherwise. The
                             initials and the checkbox's accessible name follow it, so a row named
                             "Bakery on the corner" is not spelled "CS" beside it. */
                          const shownName = transaction.counterparty_label || displayName;
                          const srcAccount = transaction.account_id
                            ? (accountMap[transaction.account_id] ?? null)
                            : null;
                          /* RESOLVED BY THE SERVER, NOT BY THIS PAGE (#555). This used to be
                             looked up among the rows being rendered, so a counterpart one page
                             further along came back as nothing and the row drew an arrow at empty
                             space — with ten rows to a page, the ordinary case rather than an edge
                             one. `matched_transfer_account_id` is resolved per transaction, so the
                             page boundary cannot reach it.

                             `!= null` catches both shapes that mean "no answer": a null from a
                             leg whose partner is gone, and an undefined from a payload cached
                             before this field existed. */
                          const dstAccountId = transaction.matched_transfer_account_id;
                          const dstAccount = dstAccountId
                            ? (accountMap[dstAccountId] ?? null)
                            : null;
                          const isTransferWithPair =
                            transaction.is_internal_transfer && dstAccountId != null;
                          /* THE ACCOUNT STANDS AT THE FAR END OF THE DESCRIPTION AND WHISPERS —
                            the owner's ruling of 12 September 2026: *"de pills die je ziet van
                            bijv. Emergency fund en Checking account, die moeten rechts van de
                            beschrijving staan op een manier dat ze weinig aandacht trekken."*
                            It used to LEAD a second line, in a chip with a ground and a border,
                            which put the one value nearly every row shares at the left edge where
                            the eye starts a line — ten identical labels down the card, each drawn
                            as an object. `ml-auto` moves it to the end of the description and the
                            ground and the border go: it is there for the reader who looks for it
                            and gone for the reader who does not. `mr-3` is the gutter that keeps
                            it out of the `CATEGORIE` column: right-aligned with nothing beside it,
                            the two sat 8px apart and read as one phrase.
                            THE TRANSFER PAIR KEEPS ITS INK AND LOSES ITS BOXES. --c-transfer means
                            "this is a move" and the row's amount is already drawn in it; the two
                            soft fills were what shouted, not the colour.
                            AND IT IS A MARK RATHER THAN A WORD since his second pass the same day:
                            *"rekening pills moeten allemaal icons worden … dezelfde maat als de
                            categorie icons en dezelfde uitlijning verticaal."* `AccountMark` draws
                            it at the category cell's own 11 and 1.3 and keeps the name as the
                            title and the accessible name. The pair keeps its arrows, which he
                            asked for by name: two marks and the glyph between them are the whole
                            sentence "this moved from here to there". */
                          const accountChip =
                            isTransferWithPair && srcAccount ? (
                              <span className="ml-auto mr-3 hidden flex-shrink-0 items-center gap-1 text-transfer sm:inline-flex">
                                <AccountMark account={srcAccount} tone="text-transfer" />
                                <ArrowLeftRight size={9} strokeWidth={stroke16(1.3)} />
                                <AccountMark account={dstAccount} tone="text-transfer" />
                              </span>
                            ) : srcAccount ? (
                              <span className="ml-auto mr-3 hidden flex-shrink-0 items-center sm:inline-flex">
                                <AccountMark account={srcAccount} />
                              </span>
                            ) : null;
                          const ticked = selectedIds.has(transaction.id);
                          return (
                            <div className="flex items-center gap-2">
                              {/* THE ROW'S TICK (#1069), inside the identity cell so her four
                                columns keep their track. It is quiet until the pointer or the
                                keyboard reaches the row, and it stays once ticked or while any
                                selection exists — so a half-made selection never hides its own
                                ticks. Its click does not open the row: the tick is a second
                                thing to do here, not a second way to do the first. */}
                              <input
                                type="checkbox"
                                data-row-tick={transaction.id}
                                className={cn(
                                  "h-[13px] w-[13px] flex-none cursor-pointer accent-[color:rgb(var(--c-text-primary))] transition-opacity",
                                  ticked || selectedIds.size > 0
                                    ? "opacity-100"
                                    : "opacity-0 group-hover:opacity-100 focus-visible:opacity-100",
                                )}
                                aria-label={t("transactions.selection.selectRow", {
                                  name: shownName,
                                })}
                                checked={ticked}
                                onClick={(event) => event.stopPropagation()}
                                onKeyDown={(event) => event.stopPropagation()}
                                onChange={() => toggleRow(transaction.id)}
                              />
                              {/* No `fill`: the category colour is not this bubble's ground
                                (R3b), and the ring around the initials is a shape rather than a
                                per-counterparty identity (v4.2). The category is named in its
                                own cell two columns over. */}
                              <MerchantLogo name={shownName} size={26} />
                              {/* `flex-1`, and it is what makes the account chip above land at the
                                RIGHT of the description rather than snug against the name. This
                                block was shrink-to-fit, so `ml-auto` had no free space to push
                                into and the chip sat wherever the name happened to end — a
                                different x on every row, which is the ragged edge the ruling was
                                about. */}
                              <div className="min-w-0 flex-1">
                                {/* Line 1: name + badges — never wraps; the name truncates so every
                                      row keeps the same height (a wrapping name would push the badges to
                                      a new line and make the row taller than its neighbours). */}
                                {/* `pt-1 -mt-1` — ROOM FOR THE RAISED MARK, at no cost to the
                                      row. `overflow-hidden` here clips at the padding box, and the
                                      tag footnote is a superscript in a line box only 13px tall
                                      (the name carries `leading-none`), so its top sat 2.9px above
                                      the edge and a third of a 9px glyph was cut off — measured on
                                      the running board. Four pixels of padding covers it and the
                                      matching negative margin puts the line back where it was.
                                      TOP ONLY, deliberately: a bottom margin here would collapse
                                      with line 2's `mt-1` and quietly close that gap. */}
                                <div className="flex items-center gap-1.5 min-w-0 overflow-hidden pt-1 -mt-1">
                                  {/* 500, her K4 of 12 September: "regelbeschrijvingen in de lijst
                                      600 → 500 … de omschrijving in de transactielijst". It was the
                                      one row name still at 600, and beside a 400 amount that
                                      contrast read as the amount being smaller (the owner, 13
                                      September). */}
                                  {/* The reader's own name for the counterparty stands where the
                                      name stands, in row ink, and the bank's text becomes the
                                      micro beside it, on one line — her answer of 21 September on
                                      #1234 ("jouw naam in rij-inkt, de banktekst als micro
                                      ernaast"); the first build had the two the other way round.
                                      The bank's text is still what the rows and the rules match
                                      on, which is why it stays in the row at all. Without a label
                                      the row is as it always was. */}
                                  <span
                                    className="truncate text-text-primary font-medium text-[13px] leading-none min-w-0"
                                    data-testid="row-name"
                                  >
                                    {shownName}
                                  </span>
                                  {transaction.counterparty_label && (
                                    <span
                                      className="hidden sm:inline-flex flex-shrink-0 label-micro truncate max-w-[160px]"
                                      data-testid="counterparty-bank-text"
                                    >
                                      {displayName}
                                    </span>
                                  )}
                                  {paymentBadge && (
                                    <span className="hidden sm:inline-flex flex-shrink-0 text-[10.5px] px-2 py-0.5 rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg2 text-text-muted">
                                      {translateBadge(paymentBadge, t)}
                                    </span>
                                  )}
                                  {transaction.is_subscription && (
                                    <span className="hidden sm:inline-flex flex-shrink-0 text-[10.5px] font-medium leading-none px-[7px] py-0.5 rounded-[6px] bg-accent-soft text-accent">
                                      {t("subscriptions.sectionSubscriptions")}
                                    </span>
                                  )}
                                  {!transaction.is_subscription && transaction.is_fixed_cost && (
                                    <span className="hidden sm:inline-flex flex-shrink-0 text-[10.5px] font-medium leading-none px-[7px] py-0.5 rounded-[6px] bg-accent-soft text-accent">
                                      {t("subscriptions.sectionFixedCosts")}
                                    </span>
                                  )}
                                  {/* A state, not a severity: no colour, the amount untouched (her
                                      answer of 24 September). Second when a badge is already there. */}
                                  {transaction.excluded_from_reports === true &&
                                    !excludedCategoryIds.has(transaction.category_id ?? "") && (
                                      <span
                                        data-testid="left-out-badge"
                                        className="hidden sm:inline-flex flex-shrink-0 rounded-full bg-bg-elevated px-[7px] py-[2px] text-[10.5px] font-semibold leading-none text-text-secondary"
                                      >
                                        {t("transactions.leftOutBadge")}
                                      </span>
                                    )}
                                  {(transaction.attachment_count ?? 0) > 0 && (
                                    <span
                                      className="hidden sm:inline-flex flex-shrink-0 items-center gap-1 rounded-[6px] bg-text-primary/5 px-[7px] py-0.5 text-[10.5px] font-medium text-text-muted"
                                      title={t("txnDetail.attachments")}
                                      aria-label={t("txnDetail.attachments")}
                                    >
                                      <Paperclip size={9} />
                                      {transaction.attachment_count}
                                    </span>
                                  )}
                                  {cardMethod && (
                                    <span className="hidden sm:inline-flex flex-shrink-0">
                                      <WalletBadge method={cardMethod} />
                                    </span>
                                  )}
                                  {transaction.tags && transaction.tags.length > 0 && (
                                    <TagMark tags={transaction.tags} />
                                  )}
                                  {accountChip}
                                </div>
                                {/* Line 2 (desktop): the words only — the account left for the end
                                    of line 1 with the ruling above, and a line that would hold
                                    nothing is no longer drawn at all. Every row used to carry it,
                                    because nearly every row has an account, so the card was ten
                                    two-line rows whose second line was a label repeated ten times.
                                    4px, hers — `margin-top:4px` on the same second line of the same
                                    description cell, with the same `gap:6px`. The table-vs-grid
                                    deviation is at the ROW level, one and two elements up; it does
                                    not reach this one. */}
                                {secondaryLine && (
                                  <div className="hidden sm:flex items-center gap-1.5 mt-1 min-w-0 flex-wrap">
                                    <span className="truncate text-[11.5px] leading-none text-text-subtle">
                                      {secondaryLine}
                                    </span>
                                  </div>
                                )}
                                {/* Line 2 (mobile): only high-signal badges */}
                                <div className="mt-1.5 flex items-center gap-1.5 min-w-0 sm:hidden">
                                  {transaction.is_subscription && (
                                    <span className="inline-flex items-center rounded-full border border-accent/30 bg-accent/10 px-1.5 py-0 text-[10.5px] font-medium text-accent">
                                      {t("subscriptions.sectionSubscriptions")}
                                    </span>
                                  )}
                                  {!transaction.is_subscription && transaction.is_fixed_cost && (
                                    <span className="inline-flex items-center rounded-full border border-accent/30 bg-accent/10 px-1.5 py-0 text-[10.5px] font-medium text-accent">
                                      {t("subscriptions.sectionFixedCosts")}
                                    </span>
                                  )}
                                  {transaction.excluded_from_reports === true &&
                                    !excludedCategoryIds.has(transaction.category_id ?? "") && (
                                      <span className="inline-flex items-center rounded-full bg-bg-elevated px-[7px] py-[2px] text-[10.5px] font-semibold text-text-secondary">
                                        {t("transactions.leftOutBadge")}
                                      </span>
                                    )}
                                  {(transaction.attachment_count ?? 0) > 0 && (
                                    <span
                                      className="inline-flex items-center gap-1 rounded-full border border-border-soft bg-bg-elevated px-1.5 py-0 text-[10.5px] font-medium text-text-muted"
                                      title={t("txnDetail.attachments")}
                                      aria-label={t("txnDetail.attachments")}
                                    >
                                      <Paperclip size={10} />
                                      {transaction.attachment_count}
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>
                          );
                        })()}
                      </td>
                      {/* Category */}
                      <td
                        className="hidden px-[4px] py-[13px] align-middle sm:table-cell"
                        onClick={(event) => event.stopPropagation()}
                      >
                        <CategoryCell transaction={transaction} />
                      </td>
                      {/* Date */}
                      <td className="hidden px-[4px] py-[13px] text-right align-middle sm:table-cell">
                        {/* 13px, the description's own size — the owner's ruling of 12 September
                          2026: *"de font grootte onder categorie, datum en bedrag moeten zelfde
                          maat als beschrijving."* Three columns were reading a rung below the
                          fourth for no reason anyone could name, which made the row a hierarchy
                          where it is a record: four facts of equal standing. */}
                        <div className="tabular whitespace-nowrap text-[13px] text-text-secondary">
                          {formatDate(transaction.booking_date)}
                        </div>
                      </td>
                      {/* Amount */}
                      <td className="tabular-nums px-[4px] py-[13px] text-right align-middle">
                        <div
                          className={cn(
                            "font-amount whitespace-nowrap text-right text-[13px] font-normal tabular-nums",
                            // An INTERNAL TRANSFER has no direction in profit or loss — moving
                            // your own money between your own accounts is neither income nor an
                            // expense, and colouring it green or red says it is. It takes
                            // --c-transfer, the one colour that means "this is a move". The row
                            // already knows: its source → target line is drawn in that same ink,
                            // so only the amount column was disagreeing with the rest of the row.
                            transaction.is_internal_transfer
                              ? "text-transfer"
                              : transaction.amount >= 0
                                ? "text-income"
                                : "text-expense",
                          )}
                        >
                          {transaction.amount >= 0 ? "+" : ""}
                          {formatEur(transaction.amount, "exact", transaction.currency)}
                        </div>
                        {transaction.currency !== getBaseCurrency() && (
                          <div className="text-right text-[11.5px] text-text-muted tabular-nums mt-0.5">
                            {transaction.currency}
                          </div>
                        )}
                      </td>
                      {/* The balance the booking left (#1077, F19): a stand, not a change, so no
                        plus and no colour — the minus of an overdrawn account is its only mark. */}
                      {runningCurrency !== null && (
                        <td className="hidden px-[4px] py-[13px] text-right align-middle sm:table-cell">
                          <div
                            data-testid="running-balance"
                            className="font-amount whitespace-nowrap text-right text-[13px] font-normal tabular-nums text-text-secondary"
                          >
                            {formatEur(transaction.running_balance, "exact", runningCurrency)}
                          </div>
                        </td>
                      )}
                      {/* Actions: hover-revealed, and nothing that is always there */}
                      <td
                        className="px-[4px] py-[13px] align-middle"
                        onClick={(event) => event.stopPropagation()}
                      >
                        <div className="flex items-center justify-end gap-1">
                          <div className="hidden sm:flex items-center gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
                            <TransferFlag transaction={transaction} />
                            <RowContextMenu
                              transaction={transaction}
                              onShowAll={(name) => {
                                setSearchInput(name);
                                if (isDrilldown) setDrilldownAllTime(true);
                                else setOverrideAllTime(true);
                                setFilter((prev) => ({ ...prev, page: 1 }));
                              }}
                              onFilterCategory={(catId) => {
                                setSelectedCategoryIds([catId]);
                                setFilter((prev) => ({ ...prev, page: 1 }));
                              }}
                            />
                          </div>
                          {/* THE CHEVRON IS GONE — the owner's ruling of 12 September 2026:
                            *"die heeft geen enkel doel en dat geeft wat meer lucht aan de
                            markering icon die je krijgt als je er met de muis overheen gaat en de
                            … menu."* It said "this row opens" on a row where every pixel already
                            opens, so it spent a permanent 22px next to two controls that appear
                            only when you reach for them.
                            IT WAS ALSO THE ROW'S ONLY KEYBOARD PATH, and that does not leave with
                            it: a `<tr onClick>` is not focusable, so the row itself now takes the
                            focus and Enter or Space opens the drawer. Dropping the glyph without
                            that would have taken the drawer away from anyone not using a mouse. */}
                        </div>
                      </td>
                    </tr>
                  );
                })}
            {!listLoading &&
              correctionRows.map((correction) => (
                <CorrectionRow
                  key={`correction-${correction.id}`}
                  correction={correction}
                  account={accountMap[correction.account_id] ?? null}
                />
              ))}
          </tbody>
        </table>
      </div>

      {/* THE FOOT (#1077, F14), in her words of 20 September 2026: "In / uit / saldo van de hele
        filter, niet van wat er geladen is". Turning a page does not move it. Right-aligned under
        the amount column and in its notation: the plus of the credits, the minus of the debits,
        and the net signed either way. */}
      {footAsked &&
        pageItems.length > 0 &&
        footIn !== undefined &&
        footOut !== undefined &&
        footNet !== undefined && (
          <div
            data-testid="list-foot"
            className="flex flex-wrap items-baseline justify-end gap-x-[18px] gap-y-1 border-t border-border pt-[11px] text-[11.5px] text-text-muted"
          >
            <span>
              {t("transactions.footIn")}{" "}
              <span className={cn("font-amount text-[13px] tabular-nums", footInk(footIn))}>
                {formatEur(footIn, "exact", footBase, true)}
              </span>
            </span>
            <span>
              {t("transactions.footOut")}{" "}
              <span className={cn("font-amount text-[13px] tabular-nums", footInk(footOut))}>
                {formatEur(footOut, "exact", footBase)}
              </span>
            </span>
            <span>
              {t("transactions.footNet")}{" "}
              <span className={cn("font-amount text-[13px] tabular-nums", footInk(footNet))}>
                {formatEur(footNet, "exact", footBase, true)}
              </span>
            </span>
          </div>
        )}

      {!listLoading && !listError && rowCount === 0 && (
        <div /* The same ground as the search field above it — the owner's ruling of 12 September. It stood
                on `--c-bg-tint`, which is a third colour between the card and the field and read as a
                patch rather than as an empty version of the thing it replaces. */
          className="mt-6 flex flex-col items-center justify-center gap-2 rounded-card border-2 border-dashed border-border bg-bg-elevated px-4 py-12 text-center dark:bg-ctl-bg2"
        >
          {hasAnyFilter ? (
            <>
              <p className="text-[17px] font-semibold text-text-primary">
                {t("transactions.emptyFilterTitle")}
              </p>
              <p className="max-w-md text-caption text-text-muted">
                {t("transactions.emptyFilterBody")}
              </p>
              <button
                onClick={clearAllFilters}
                className="mt-2 btn-ghost text-accent border-accent/30"
              >
                {t("transactions.clearAll")}
              </button>
            </>
          ) : (
            <>
              <p className="text-[17px] font-semibold text-text-primary">
                {t("transactions.emptyTitle")}
              </p>
              {hasLedger && (
                <p className="max-w-md text-caption text-text-muted">
                  {t("transactions.emptyBody")}
                </p>
              )}
            </>
          )}
        </div>
      )}

      <ImportTransactionsDialog open={importOpen || importRequested} onClose={closeImport} />
      {duplicatesOpen && (
        <DuplicateSuspectsDialog
          initialView={duplicatesView}
          onClose={() => setDuplicatesOpen(false)}
        />
      )}
      {manualTxnOpen && <ManualTransactionDialog onClose={() => setManualTxnOpen(false)} />}
      <TransactionDetailDrawer
        open={!!activeTransaction}
        transaction={activeTransaction}
        accounts={accounts ?? []}
        onClose={() => setDetailTxnId(null)}
      />
    </div>
  );
}
