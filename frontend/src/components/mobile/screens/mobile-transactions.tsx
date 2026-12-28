"use client";

import { useId, useMemo, useState } from "react";
import {
  Search,
  Plus,
  Upload,
  Download,
  MoreHorizontal,
  SlidersHorizontal,
  ChevronDown,
  ChevronRight,
  ArrowDownUp,
} from "lucide-react";
import {
  useTransactionPages,
  useTransactionSummary,
  useCategoryName,
  useAccounts,
  useCategories,
} from "@/hooks/use-api";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import { NOT_MEASURED, cn, formatEur, formatSmartDate } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { parseMoney } from "@/lib/money-input";
import { HIGH_VALUE_SIZE, type TransactionFilter, type TransactionRead } from "@/lib/types";
import { readList } from "@/components/mobile/answer-shape";
import { Card, Amount, Chip, BottomSheet, THUMB_HEIGHT } from "@/components/mobile/mobile-ui";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";
import { TransactionDetailDrawer } from "@/components/dashboard/transaction-detail-drawer";
import { parseTxnDisplay } from "@/components/dashboard/transaction-parsing";
import { ManualTransactionDialog } from "@/components/dashboard/manual-transaction-dialog";
import { ImportTransactionsDialog } from "@/components/dashboard/import-transactions-dialog";
import { useSearchParams } from "next/navigation";

type Dir = "all" | "credit" | "debit";
type SortBy = "booking_date" | "amount" | "best_match";

function initials(name: string): string {
  return (
    name
      .replace(/[^A-Za-z0-9 ].*/, "")
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((w) => w[0])
      .join("")
      .toUpperCase() || "?"
  );
}

export function MobileTransactions() {
  const t = useT();
  const catName = useCategoryName();
  const accounts = useAccounts().data ?? [];
  const categories = readList(useCategories()).rows.filter((c) => !c.is_archived);

  /* THE URL IS THE INTENT (#477). This screen read it nowhere, so a shared or bookmarked
     filtered link opened unfiltered on a phone and `?new=1` opened the tab with no form. The five
     states were already here; only the reading was missing. Same parameter names as the desktop
     table, because a link has to mean the same thing on both. */
  const initialParams = useSearchParams();
  const [search, setSearch] = useState(() => initialParams.get("txn_q") ?? "");
  const [dir, setDir] = useState<Dir>(() => {
    const asked = initialParams.get("txn_dir");
    return asked === "debit" || asked === "credit" ? asked : "all";
  });
  /* PAGES, NOT A GROWING PAGE (#795). This screen used to ask for page 1 with a page size equal to
     everything already on screen plus fifty — every tap re-downloaded what was shown, and the
     server's 1,000-row ceiling was a wall (before that, the 21st tap was a 422 and an empty
     screen). `useTransactionPages` asks for page N of 50 and keeps the pages it has, so every row
     is reachable and no request is larger than one page. A changed filter is a new query key,
     which is what resets the list. */
  const [selected, setSelected] = useState<TransactionRead | null>(null);
  const [adding, setAdding] = useState(() => initialParams.get("new") === "1");
  // `?import=1` is the way in where no bank link reaches (#1832), as on the desktop table.
  const [importing, setImporting] = useState(() => initialParams.get("import") === "1");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  // Advanced filters
  const [accountIds, setAccountIds] = useState<string[]>(
    () => initialParams.get("txn_accs")?.split(",").filter(Boolean) ?? [],
  );
  const [categoryIds, setCategoryIds] = useState<string[]>(
    () => initialParams.get("txn_cats")?.split(",").filter(Boolean) ?? [],
  );
  /* The rest of the axes this screen offers, read from the same keys (#2825, MOB-8): the amount
     range, the quick filters and the sort with its direction. A desktop link for "subscriptions of
     50 or more, largest first" opened every row by date here. A sort the phone does not offer
     (description, category) stays the phone's date order, newest first. */
  const [minAmount, setMinAmount] = useState(() => initialParams.get("txn_min") ?? "");
  const [maxAmount, setMaxAmount] = useState(() => initialParams.get("txn_max") ?? "");
  const [onlySubs, setOnlySubs] = useState(() => initialParams.get("txn_subs") === "1");
  const [onlyFixed, setOnlyFixed] = useState(() => initialParams.get("txn_fixed") === "1");
  /* "High value" (`txn_big`, #2825 TXN-4) is a size, in or out, as on the desktop. A desktop link
     to it opened every row here. */
  const [highValue, setHighValue] = useState(() => initialParams.get("txn_big") === "1");
  const [sortBy, setSortBy] = useState<SortBy>(() => {
    const asked = initialParams.get("txn_sort");
    return asked === "amount" || asked === "best_match" ? asked : "booking_date";
  });
  /* THE DIRECTION (`txn_sort_d`): "amount, lowest first" opened highest first here. It belongs to
     the sort the link names, so it is read only with a date or amount sort the phone has. With no
     sort, or one the phone falls back from, the desktop's order is the date's newest first, and
     best match has no direction to turn. */
  const [sortDir, setSortDir] = useState<"asc" | "desc">(() => {
    const asked = initialParams.get("txn_sort");
    return (asked === "booking_date" || asked === "amount") &&
      initialParams.get("txn_sort_d") === "asc"
      ? "asc"
      : "desc";
  });
  /* Her answer B1 of 24 September 2026, on the phone too: an amount the range cannot read is
     refused under its box — said on blur, gone on the next keystroke. */
  const [amountRefused, setAmountRefused] = useState({ min: false, max: false });
  const refusalId = useId();

  /* ONE REQUEST PER PAUSE IN TYPING (#1389): every letter sent a page and a summary. */
  const settledSearch = useDebouncedValue(search, 250);
  /* THE READER'S OWN NOTATION (#1389, #1331): `Number("12,50")` is NaN, and NaN went to the server
     as text. An amount the range cannot read is not sent. */
  const minValue = parseMoney(minAmount, getActiveBcp47());
  const maxValue = parseMoney(maxAmount, getActiveBcp47());
  const minRefused = amountRefused.min && minAmount.trim() !== "" && minValue === null;
  const maxRefused = amountRefused.max && maxAmount.trim() !== "" && maxValue === null;

  const filter: TransactionFilter = useMemo(
    () => ({
      exclude_internal: false,
      sort_by: sortBy,
      sort_dir: sortBy === "best_match" ? "desc" : sortDir,
      ...(settledSearch.trim() ? { search: settledSearch.trim() } : {}),
      /* THE KIND GOES WITH THE DIRECTION, as on the desktop list: Income and Expenses are
         money in or out that is not a move between your own accounts. The direction alone listed
         every transfer to savings as an expense under a net line that leaves them out. */
      ...(dir === "all"
        ? {}
        : { direction: dir, kind: dir === "credit" ? ("income" as const) : ("spending" as const) }),
      ...(accountIds.length ? { account_ids: accountIds } : {}),
      ...(categoryIds.length ? { category_ids: categoryIds } : {}),
      ...(minValue !== null ? { min_amount: minValue } : {}),
      ...(maxValue !== null ? { max_amount: maxValue } : {}),
      ...(onlySubs ? { only_subscriptions: true } : {}),
      ...(onlyFixed ? { only_fixed_costs: true } : {}),
      ...(highValue ? { min_size: HIGH_VALUE_SIZE } : {}),
    }),
    [
      sortBy,
      sortDir,
      settledSearch,
      dir,
      accountIds,
      categoryIds,
      minValue,
      maxValue,
      onlySubs,
      onlyFixed,
      highValue,
    ],
  );

  const query = useTransactionPages(filter);
  /* A PAGE WITHOUT ITS ROWS IS A FAILED READ (#1788). `flatMap((page) => page.items)` took a page
     answered without an `items` list as a row of `undefined`, and the grouping below read
     `booking_date` off it: the app-wide error screen replaced the shell. Such an answer reads as
     no rows, under the sentence a failed read gets, and the pill has no count to state. */
  const unreadable = query.data?.pages.some((page) => !Array.isArray(page?.items)) ?? false;
  const failed = query.isError || unreadable;
  const items = useMemo(
    () => (unreadable ? [] : (query.data?.pages.flatMap((page) => page.items) ?? [])),
    [query.data, unreadable],
  );
  const total = failed ? null : (query.data?.pages[0]?.total ?? 0);
  /* THE HEADER IS THE SERVER'S FIGURE, over the whole filter — never a sum over the loaded rows,
     which moved with every tap and raw-added currencies. `net_base` is signed, summed per currency
     and converted, and always leaves own-account transfers out; `null` means a currency in the
     selection has no rate, and the line says so with a dash rather than a smaller number. */
  const summary = useTransactionSummary(filter);
  const advCount =
    accountIds.length +
    categoryIds.length +
    (minAmount ? 1 : 0) +
    (maxAmount ? 1 : 0) +
    (onlySubs ? 1 : 0) +
    (onlyFixed ? 1 : 0) +
    (highValue ? 1 : 0) +
    (sortBy !== "booking_date" ? 1 : 0) +
    (sortBy !== "best_match" && sortDir === "asc" ? 1 : 0);

  /* THE PANEL READS THE ROW AS THE LIST NOW HAS IT, looked up by id, as the desktop's drawer does.
     The tapped copy never changed, so a category picked in the panel snapped back to the old one
     while the list behind it already read the new one. The copy stands in only while the row is
     not on a loaded page. */
  const shown = useMemo(
    () => (selected ? (items.find((tx) => tx.id === selected.id) ?? selected) : null),
    [items, selected],
  );

  const groups = useMemo(() => {
    // R13's ladder, shared with every other surface. This used to roll its own today/yesterday
    // and then jump straight to a dated label — no 2-7 day band at all — and it kept the year on
    // every one of them. Three date behaviours in one app is three chances to disagree.
    /* A HEADING PER RUN OF ONE DATE, in the server's order, never one per date. Under "amount" or
       "best match" a day comes back more than once, and collecting each day's rows under its first
       heading drew 450 of the 24th above 500 of the 3rd under "largest first", and put a page from
       "Load more" into groups above the reader. Under the date's own order the runs are the days,
       as before; the desktop table keeps the server's order the same way. */
    const out: { key: string; label: string; items: TransactionRead[] }[] = [];
    for (const tx of items) {
      const last = out[out.length - 1];
      if (last && last.items[0]!.booking_date === tx.booking_date) {
        last.items.push(tx);
        continue;
      }
      out.push({
        key: `${tx.booking_date}#${out.length}`,
        label: formatSmartDate(tx.booking_date),
        items: [tx],
      });
    }
    return out;
  }, [items]);

  const net = summary.data?.net_base ?? null;

  const toggle = (arr: string[], set: (v: string[]) => void, id: string) =>
    set(arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]);
  const resetFilters = () => {
    setAccountIds([]);
    setCategoryIds([]);
    setMinAmount("");
    setMaxAmount("");
    setOnlySubs(false);
    setOnlyFixed(false);
    setHighValue(false);
    setSortBy("booking_date");
    setSortDir("desc");
  };

  return (
    <div className="flex flex-col gap-3.5">
      {/* title + count */}
      <div className="flex items-center gap-2.5">
        <h1 className="font-display text-[23px] leading-none">{t("transactions.title")}</h1>
        <span className="text-[11.5px] font-semibold text-text-muted bg-bg-segment px-2.5 py-1 rounded-full tabular-nums">
          {total === null ? NOT_MEASURED : total.toLocaleString(getActiveBcp47())}
        </span>
        <button
          type="button"
          aria-label={t("mobile.moreActions")}
          onClick={() => setMenuOpen(true)}
          className="relative after:absolute after:-inset-1 ml-auto -mr-1 w-9 h-9 flex items-center justify-center rounded-full text-text-secondary"
        >
          <MoreHorizontal size={20} strokeWidth={2} />
        </button>
      </div>

      {/* search — the ring goes on the PILL, which is what carries the ground and the border and
        is therefore the field in her sense. The input inside is a ~22px transparent text run in a
        48px box, so ringing it would float a square rectangle with 13px of bare pill above and
        below. */}
      <div className="flex items-center gap-2.5 bg-bg-surface border border-border rounded-[16px] h-12 px-3.5 shadow-soft focus-within:outline focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-[color:rgb(var(--focus-ring))]">
        <Search size={18} strokeWidth={1.9} className="text-text-subtle" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="flex-1 h-full bg-transparent outline-none text-[17px] text-text-primary placeholder:text-text-subtle min-w-0"
          placeholder={t("transactions.searchByPlaceholder")}
        />
      </div>

      {/* filters */}
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-3 min-[380px]:gap-x-2.5">
        <Chip active={dir === "all"} onClick={() => setDir("all")}>
          {t("mobile.txAll")}
        </Chip>
        <Chip active={dir === "credit"} onClick={() => setDir("credit")}>
          {t("transactions.filterIncome")}
        </Chip>
        <Chip active={dir === "debit"} onClick={() => setDir("debit")}>
          {t("transactions.filterExpenses")}
        </Chip>
        <button
          type="button"
          onClick={() => setFiltersOpen(true)}
          aria-label={t("mobile.txFilters")}
          className={`${THUMB_HEIGHT} ml-auto shrink-0 inline-flex items-center gap-1.5 h-9 px-3 rounded-full border border-border bg-bg-surface text-text-secondary text-[13px] font-semibold`}
        >
          <SlidersHorizontal size={15} strokeWidth={1.9} />
          {advCount > 0 && <span className="text-[11.5px] font-bold text-accent">{advCount}</span>}
          <ChevronDown size={12} strokeWidth={2.4} className="text-text-muted" />
        </button>
      </div>

      <div className="flex items-center justify-between px-0.5 -mt-1">
        <span className="text-[11.5px] text-text-muted">
          {t("mobile.txCount", { count: items.length })}
        </span>
        {/* NO ROWS, NO NET (#1538): "net +€ 0" under an empty list is the sum of nothing, and the
          desktop foot has never printed one either. The count stays: "0 shown" is a fact. */}
        {items.length > 0 && (
          <span className="text-[11.5px] text-text-muted">
            {t("mobile.txNet")}{" "}
            {net === null ? (
              <Amount className="font-medium">—</Amount>
            ) : (
              <Amount className={`font-medium ${net < 0 ? "text-expense" : "text-income"}`}>
                {net < 0 ? "−" : "+"}
                {formatEur(Math.abs(net), "row")}
              </Amount>
            )}
          </span>
        )}
      </div>

      {/* grouped list */}
      {/* FOUR FAILURES WERE SILENT HERE — the 422 above, a reversed amount range, an over-long
        search, and any network fault — because this file had no error branch at all while the
        desktop table has had one for months. An empty screen that will not say why is what the
        tester read as "tapping does nothing". */}
      {failed ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">
          <p>{t("transactions.loadFailed")}</p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="mt-3 h-9 rounded-2xl border border-border bg-bg-surface px-4 text-[13px] font-semibold text-text-secondary"
          >
            {t("common.retry")}
          </button>
        </Card>
      ) : query.isLoading ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">{t("common.loading")}</Card>
      ) : groups.length === 0 ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">
          {t("transactions.emptyTitle")}
        </Card>
      ) : (
        groups.map((group) => (
          <div key={group.key}>
            <div className="label-micro mb-2 ml-1">{group.label}</div>
            <Card className="px-4 py-0.5">
              {group.items.map((tx) => {
                /* THE ROW'S NAME IS THE DESKTOP ROW'S: the reader's own name for the
                   counterparty when there is one, the bank's text otherwise (the cleaned merchant,
                   the counterparty, then the description). The phone skipped the reader's name,
                   and named a row without a counterparty "Uncategorized", a category word, where
                   the desktop names it by its description. */
                const name = tx.counterparty_label || parseTxnDisplay(tx).displayName;
                const cat = tx.category_id ? catName(tx.category_id, "") : "";
                return (
                  <button
                    key={tx.id}
                    type="button"
                    onClick={() => setSelected(tx)}
                    className="w-full flex items-center gap-3 py-3 border-t border-border-soft first:border-t-0 text-left"
                  >
                    <span className="w-[38px] h-[38px] rounded-full bg-bg-elevated text-text-secondary flex items-center justify-center font-semibold text-[11.5px] shrink-0">
                      {initials(name)}
                    </span>
                    <div className="flex-1 min-w-0">
                      <div className="font-semibold text-[17px] truncate">{name}</div>
                      {cat && (
                        <span className="inline-block mt-[3px] text-[11.5px] font-semibold text-text-muted bg-bg-tint px-2.5 py-0.5 rounded-full">
                          {cat}
                        </span>
                      )}
                    </div>
                    {/* AN INTERNAL TRANSFER HAS NO DIRECTION in profit or loss — moving your
                      own money between your own accounts is neither income nor an expense, and
                      colouring it green or red says it is. It takes `--c-transfer`, the one colour
                      that means "this is a move". The desktop row has branched this way for months;
                      the phone shell copied the data and not the rule (#463). */}
                    <Amount
                      className={`text-[17px] shrink-0 ${
                        tx.is_internal_transfer
                          ? "text-transfer"
                          : tx.amount > 0
                            ? "text-income"
                            : "text-expense"
                      }`}
                    >
                      {tx.is_internal_transfer ? "" : tx.amount > 0 ? "+" : "−"}
                      {formatEur(Math.abs(tx.amount), "exact", tx.currency)}
                    </Amount>
                    <ChevronRight size={16} strokeWidth={2} className="text-text-subtle shrink-0" />
                  </button>
                );
              })}
            </Card>
          </div>
        ))
      )}

      {/* The next page, appended to the ones on screen. The button goes when the server says there
        is no next page; the "{count} shown" line above already says how many are here. */}
      {query.hasNextPage && (
        <button
          type="button"
          onClick={() => void query.fetchNextPage()}
          disabled={query.isFetchingNextPage}
          className="h-11 rounded-2xl border border-border bg-bg-surface text-text-secondary text-[13px] font-semibold disabled:opacity-[var(--disabled-opacity)]"
        >
          {query.isFetchingNextPage ? t("common.loading") : t("mobile.txLoadMore")}
        </button>
      )}

      {/* advanced filters sheet */}
      {/* Category B: a filter sheet is a selection built up tap by tap. The row menu and
          the other sheets stay category A — one tap and you are done. */}
      <BottomSheet
        open={filtersOpen}
        onClose={() => setFiltersOpen(false)}
        title={t("mobile.txFilters")}
        closeOnOutside={false}
      >
        <FilterSection label={t("mobile.txSort")}>
          <div className="flex gap-2 flex-wrap">
            <Chip active={sortBy === "booking_date"} onClick={() => setSortBy("booking_date")}>
              {t("mobile.txSortDate")}
            </Chip>
            <Chip active={sortBy === "amount"} onClick={() => setSortBy("amount")}>
              {t("mobile.txSortAmount")}
            </Chip>
            <Chip active={sortBy === "best_match"} onClick={() => setSortBy("best_match")}>
              {t("mobile.txSortBestMatch")}
            </Chip>
          </div>
          {sortBy !== "best_match" && (
            <div className="mt-2 flex gap-2 flex-wrap">
              <Chip active={sortDir === "desc"} onClick={() => setSortDir("desc")}>
                {t(sortBy === "amount" ? "mobile.txSortHighest" : "mobile.txSortNewest")}
              </Chip>
              <Chip active={sortDir === "asc"} onClick={() => setSortDir("asc")}>
                {t(sortBy === "amount" ? "mobile.txSortLowest" : "mobile.txSortOldest")}
              </Chip>
            </div>
          )}
        </FilterSection>
        <FilterSection label={t("mobile.txQuick")}>
          <div className="flex gap-2 flex-wrap">
            <Chip active={onlySubs} onClick={() => setOnlySubs((v) => !v)}>
              {t("mobile.subsTabSubs")}
            </Chip>
            <Chip active={onlyFixed} onClick={() => setOnlyFixed((v) => !v)}>
              {t("mobile.subsTabFixed")}
            </Chip>
            <Chip active={highValue} onClick={() => setHighValue((v) => !v)}>
              {t("transactions.filterHighValue")}
            </Chip>
          </div>
        </FilterSection>
        <FilterSection label={t("mobile.txAmountRange")}>
          <div className="flex items-start gap-2.5">
            <div className="flex-1 min-w-0">
              <input
                inputMode="decimal"
                value={minAmount}
                onChange={(e) => {
                  setMinAmount(e.target.value);
                  setAmountRefused((r) => ({ ...r, min: false }));
                }}
                onBlur={() => setAmountRefused((r) => ({ ...r, min: true }))}
                placeholder={t("mobile.txMin")}
                aria-invalid={minRefused || undefined}
                aria-describedby={minRefused ? `${refusalId}-min` : undefined}
                className={cn(
                  "w-full h-11 bg-bg-surface border border-border rounded-xl px-3 text-[17px]",
                  minRefused && REFUSED_RING,
                )}
              />
              {minRefused && (
                <FieldRefusal id={`${refusalId}-min`}>{t("common.amountUnreadable")}</FieldRefusal>
              )}
            </div>
            <ArrowDownUp size={14} className="mt-[15px] text-text-subtle shrink-0" />
            <div className="flex-1 min-w-0">
              <input
                inputMode="decimal"
                value={maxAmount}
                onChange={(e) => {
                  setMaxAmount(e.target.value);
                  setAmountRefused((r) => ({ ...r, max: false }));
                }}
                onBlur={() => setAmountRefused((r) => ({ ...r, max: true }))}
                placeholder={t("mobile.txMax")}
                aria-invalid={maxRefused || undefined}
                aria-describedby={maxRefused ? `${refusalId}-max` : undefined}
                className={cn(
                  "w-full h-11 bg-bg-surface border border-border rounded-xl px-3 text-[17px]",
                  maxRefused && REFUSED_RING,
                )}
              />
              {maxRefused && (
                <FieldRefusal id={`${refusalId}-max`}>{t("common.amountUnreadable")}</FieldRefusal>
              )}
            </div>
          </div>
        </FilterSection>
        {accounts.length > 1 && (
          <FilterSection label={t("mobile.txAccounts")}>
            <div className="flex gap-2 flex-wrap">
              {accounts
                .filter((a) => a.is_active)
                .map((a) => (
                  <Chip
                    key={a.id}
                    active={accountIds.includes(a.id)}
                    onClick={() => toggle(accountIds, setAccountIds, a.id)}
                  >
                    {a.name}
                  </Chip>
                ))}
            </div>
          </FilterSection>
        )}
        <FilterSection label={t("mobile.txCategories")}>
          <div className="flex gap-2 flex-wrap">
            {categories.map((c) => (
              <Chip
                key={c.id}
                active={categoryIds.includes(c.id)}
                onClick={() => toggle(categoryIds, setCategoryIds, c.id)}
              >
                {/* The row labels above already resolve by id; these chips never did (#912). */}
                {catName(c.id, c.name)}
              </Chip>
            ))}
          </div>
        </FilterSection>
        <div className="flex gap-2.5 mt-4 sticky bottom-0">
          <button
            type="button"
            onClick={() => {
              resetFilters();
            }}
            className="flex-1 h-12 rounded-2xl border border-border bg-bg-surface text-text-secondary text-[13px] font-semibold"
          >
            {t("mobile.txReset")}
          </button>
          <button
            type="button"
            onClick={() => setFiltersOpen(false)}
            className="flex-1 h-12 rounded-2xl bg-accent text-bg-surface text-[13px] font-semibold"
          >
            {t("mobile.txApply")}
          </button>
        </div>
      </BottomSheet>

      <TransactionDetailDrawer
        open={selected !== null}
        transaction={shown}
        accounts={accounts}
        onClose={() => setSelected(null)}
      />
      {adding && <ManualTransactionDialog onClose={() => setAdding(false)} />}
      <ImportTransactionsDialog open={importing} onClose={() => setImporting(false)} />

      {/* import / export actions */}
      {/* No visible title, so the name is given here: a dialog announced as "dialog" and
          nothing else tells a screen-reader user nothing about what just opened. The same
          name the button that opens it already carries. */}
      <BottomSheet
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        ariaLabel={t("mobile.moreActions")}
      >
        <button
          type="button"
          onClick={() => {
            setMenuOpen(false);
            setImporting(true);
          }}
          className="w-full flex items-center gap-3 h-[52px] px-1 text-left text-[17px] font-semibold border-b border-border-soft text-text-primary"
        >
          <Upload size={19} strokeWidth={1.9} className="text-text-muted" />
          {t("transactions.import")}
        </button>
        <button
          type="button"
          onClick={() => {
            setMenuOpen(false);
            api.transactions.exportCsv(filter);
          }}
          className="w-full flex items-center gap-3 h-[52px] px-1 text-left text-[17px] font-semibold text-text-primary"
        >
          <Download size={19} strokeWidth={1.9} className="text-text-muted" />
          {t("mobile.txExport")}
        </button>
      </BottomSheet>

      {/* floating add button */}
      <button
        type="button"
        aria-label={t("transactions.addManual")}
        onClick={() => setAdding(true)}
        className="fixed right-5 bottom-[calc(env(safe-area-inset-bottom)+74px)] z-30 w-14 h-14 rounded-full bg-accent text-bg-surface shadow-lg flex items-center justify-center transition-transform"
      >
        <Plus size={24} strokeWidth={2.2} />
      </button>
    </div>
  );
}

function FilterSection({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="mb-4">
      <div className="label-micro mb-2">{label}</div>
      {children}
    </div>
  );
}
