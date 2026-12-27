"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import {
  ArrowLeftRight,
  BookOpen,
  CornerDownLeft,
  CreditCard,
  Hammer,
  Landmark,
  LayoutDashboard,
  Eye,
  EyeOff,
  Moon,
  PiggyBank,
  Plus,
  RefreshCw,
  Search,
  Settings as SettingsIcon,
  Store,
  Tag,
  Target,
} from "lucide-react";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import { cn, formatDate, formatEur } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { areAmountsCovered, setAmountsCovered } from "@/lib/amount-mask";
import {
  useAccounts,
  useCategories,
  useCategoryName,
  useManualAssets,
  usePaletteTransactions,
  useSavingsGoals,
  useTriggerSync,
} from "@/hooks/use-api";
import { TransactionDetailDrawer } from "@/components/dashboard/transaction-detail-drawer";
import { parseTxnDisplay } from "@/components/dashboard/transaction-parsing";
import type { TransactionRead } from "@/lib/types";
import { HELP_CATALOGUE, selfHostOnlyPage } from "@/lib/help/catalogue";
import { useSystemConfig } from "@/hooks/queries/system";
import { rankHelp } from "@/lib/help/search";

type CommandItem = {
  id: string;
  label: string;
  /** Extra text matched by the filter but not necessarily shown. */
  keywords?: string;
  /** A figure at the row's right edge, in tabular digits, where a long label cannot cut it off. */
  figure?: string;
  icon: typeof Search;
  run: () => void;
};

type CommandGroup = {
  id: string;
  heading: string;
  items: CommandItem[];
};

/** How many rows each searched kind offers at most (#1077, F20): enough to choose from. */
const PER_KIND = 5;

/**
 * Case-insensitive subsequence (fuzzy) match with substring fallback.
 *
 * STILL RIGHT FOR SHORT LABELS, and wrong for prose — which is why the help group stopped using
 * it (#482). It answers true when the needle's letters appear IN ORDER anywhere in the haystack:
 * over "Dashboard", "Settings", an account name, that is a forgiving matcher a reader wants. Over
 * a help page's title plus summary plus keyword line it is nearly always true, so "settlement"
 * matched 25 of 28 pages and ranked none of them. The corpus is ranked by `rankHelp` now; these
 * groups of short names keep this.
 */
function fuzzyMatch(haystack: string, needle: string): boolean {
  if (!needle) return true;
  const h = haystack.toLowerCase();
  const n = needle.toLowerCase();
  if (h.includes(n)) return true;
  let i = 0;
  for (const ch of h) {
    if (ch === n[i]) i += 1;
    if (i === n.length) return true;
  }
  return i === n.length;
}

function CommandPaletteDialog({
  onClose,
  onOpenTransaction,
}: {
  onClose: () => void;
  onOpenTransaction: (row: TransactionRead) => void;
}) {
  const t = useT();
  const router = useRouter();
  const { setTheme, resolvedTheme } = useTheme();
  const { mutate: triggerSync } = useTriggerSync();
  const { data: accounts } = useAccounts();
  const { data: categories } = useCategories();
  const categoryName = useCategoryName();
  const { data: goals } = useSavingsGoals();
  const { data: assets } = useManualAssets();
  /* A hosted Balance's palette offers no self-hosting help page (#2874), as its help does not. */
  const cloud = useSystemConfig().data?.deployment === "cloud";

  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [syncError, setSyncError] = useState<string | null>(null);

  /* THE SERVER HALF OF THE SEARCH (#1077, F20): the rows, and the counterparties they carry, are
     asked for once the typing settles (the list's own 250ms) rather than on every keystroke. */
  const [settledQuery, setSettledQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSettledQuery(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const { data: foundRows } = usePaletteTransactions(settledQuery);

  const overlayRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const previouslyFocused = useRef<HTMLElement | null>(null);

  useBodyScrollLock(true);

  const navigate = useCallback(
    (href: string) => {
      onClose();
      router.push(href);
    },
    [onClose, router],
  );

  const groups = useMemo<CommandGroup[]>(() => {
    const pages: CommandItem[] = [
      {
        id: "page-dashboard",
        label: t("commandPalette.pageDashboard"),
        icon: LayoutDashboard,
        run: () => navigate("/"),
      },
      {
        id: "page-transactions",
        label: t("commandPalette.pageTransactions"),
        icon: ArrowLeftRight,
        run: () => navigate("/transactions"),
      },
      {
        id: "page-insights",
        // One screen, one word: the chrome row's link uses this key too.
        label: t("header.insights"),
        /* AND THE WORD IT USED TO WEAR, for the reason Envelopes keeps its old one below: Insights
           replaced Reports on 25 September 2026, and "reports" is still what a reader types. The
           old label becomes the synonym rather than a second name for the screen. */
        keywords: t("commandPalette.pageReports"),
        icon: LayoutDashboard,
        run: () => navigate("/insights"),
      },
      {
        id: "page-report-builder",
        label: t("commandPalette.pageReportBuilder"),
        icon: Hammer,
        run: () => navigate("/insights/builder"),
      },
      {
        id: "page-budgets",
        // One screen, one word: the chrome link and the page head use this key too.
        label: t("settingsEnvelopes.navTitle"),
        /* AND THE WORD IT USED TO WEAR, because the rename would otherwise lose the search.
           Until 10 September 2026 this screen was called Budgets — the same word as the dashboard
           card, which is exactly why it was renamed. But "budget" is what a reader types, and a
           screen that no longer carries the word would simply stop being findable here, which
           trades one confusion for a worse one. `budget.title` is the CARD's label, so this
           carries the card's word as a synonym without either of them claiming it. */
        keywords: t("budget.title"),
        icon: PiggyBank,
        run: () => navigate("/budgets"),
      },
      {
        id: "page-settings",
        label: t("commandPalette.pageSettings"),
        icon: SettingsIcon,
        run: () => navigate("/settings"),
      },
    ];

    const accountItems: CommandItem[] = (accounts ?? []).map((account) => ({
      id: `account-${account.id}`,
      label: account.name || account.iban,
      keywords: account.iban,
      icon: CreditCard,
      run: () => navigate(`/transactions?txn_accs=${encodeURIComponent(account.id)}`),
    }));

    const categoryItems: CommandItem[] = (categories ?? []).map((category) => ({
      id: `category-${category.id}`,
      label: categoryName(category.id, category.name),
      icon: Tag,
      run: () => navigate(`/transactions?txn_cats=${encodeURIComponent(category.id)}`),
    }));

    const actions: CommandItem[] = [
      {
        id: "action-add-transaction",
        label: t("commandPalette.actionAddTransaction"),
        icon: Plus,
        run: () => {
          // Pass the intent via the URL so the transactions page reads it on mount
          // (race-free) instead of relying on a timed window event that the listener
          // may miss on a cold navigation.
          navigate("/transactions?new=1");
        },
      },
      {
        id: "action-sync",
        label: t("commandPalette.actionSync"),
        icon: RefreshCw,
        run: () => {
          // Surface feedback when the rate-limited /sync/trigger endpoint rejects the
          // request (e.g. 429) instead of failing silently. Keep the palette open so
          // the inline message is visible; it closes itself once the sync is accepted.
          setSyncError(null);
          triggerSync(undefined, {
            onSuccess: () => onClose(),
            onError: () => setSyncError(t("commandPalette.syncError")),
          });
        },
      },
      {
        id: "action-toggle-theme",
        label: t("commandPalette.actionToggleTheme"),
        icon: Moon,
        run: () => {
          setTheme(resolvedTheme === "dark" ? "light" : "dark");
          onClose();
        },
      },
      /* COVER THE AMOUNTS (#1090): hers, "as a command in the palette, because that is where you
         find something without knowing where it stands". The same switch the eye in the chrome
         row is; the label says which way it goes. */
      {
        id: "action-cover-amounts",
        label: areAmountsCovered() ? t("header.showAmounts") : t("header.coverAmounts"),
        icon: areAmountsCovered() ? Eye : EyeOff,
        run: () => {
          setAmountsCovered(!areAmountsCovered());
          onClose();
        },
      },
      // The theme has THREE states and Toggle only ever writes two (#476). A reader on System —
      // the state that follows the OS at dusk — was moved off it silently by the toggle above,
      // was not told, and the palette had no way back; only Settings did. This entry is that way
      // back. It reuses the switcher's own label for the state rather than minting a new key,
      // which would have shipped as English in the twenty locales the translate script cannot
      // reach.
      {
        id: "action-theme-system",
        label: t("settings.theme.system"),
        icon: Moon,
        run: () => {
          setTheme("system");
          onClose();
        },
      },
      {
        id: "action-shortcuts",
        label: t("commandPalette.actionShortcuts"),
        icon: Search,
        run: () => {
          onClose();
          window.dispatchEvent(new CustomEvent("kb:showShortcuts"));
        },
      },
    ];

    const matches = (item: CommandItem) =>
      fuzzyMatch(`${item.label} ${item.keywords ?? ""}`, query);

    /* WHAT IS FOUND RATHER THAN LISTED (#1077, F20) waits for something typed: with an empty box
       these would add every goal, every asset and the newest rows to a list that already holds
       everything else the app has. Five of each at most. */
    const typed = query.trim();
    const rows = typed ? (foundRows ?? []) : [];

    /* A COUNTERPARTY IS THE NAME ITS ROWS CARRY. There is no list of them to search, so the ones
       offered are the stored names on the rows just found, once each whatever their case, and
       `matches` keeps those that match what was typed: a row found by its description does not
       make its payee a hit. A move between own accounts has no payee. The page is keyed on the
       stored name, as the row menu's way to it is (#1082). */
    const counterpartyNames = new Map<string, string>();
    for (const row of rows) {
      const name = row.counterparty_name;
      if (!name || row.is_internal_transfer || counterpartyNames.has(name.toLowerCase())) continue;
      counterpartyNames.set(name.toLowerCase(), name);
    }
    const counterpartyItems: CommandItem[] = [...counterpartyNames.values()].map((name) => ({
      id: `counterparty-${encodeURIComponent(name)}`,
      label: name,
      icon: Store,
      run: () => navigate(`/counterparty/${encodeURIComponent(name)}`),
    }));

    const goalItems: CommandItem[] = (typed ? (goals ?? []) : []).map((goal) => ({
      id: `goal-${goal.account_id}`,
      label: goal.name,
      icon: Target,
      /* A goal is set on its account card in the accounts panel (her answer A4 of 24 September).
         The header opens that panel on whatever screen it stands on, and takes the event to say
         so; where there is no header (the phone shell) the dashboard is the answer, as it is for
         the goals card's own button. */
      run: () => {
        const opened = !window.dispatchEvent(
          new CustomEvent("kb:openAccounts", { cancelable: true }),
        );
        if (opened) onClose();
        else navigate("/");
      },
    }));

    const assetItems: CommandItem[] = (typed ? (assets ?? []) : []).map((asset) => ({
      id: `asset-${asset.id}`,
      label: asset.name,
      icon: Landmark,
      run: () => navigate("/settings/assets"),
    }));

    /* A ROW OPENS IN THE LIST'S OWN DRAWER, over whatever screen the palette was opened on. Who
       and when share the line; the amount stands at the right edge in the sign the list gives it,
       where a long name cannot cut it off. */
    const transactionItems: CommandItem[] = rows.slice(0, PER_KIND).map((row) => {
      const name = row.counterparty_label || parseTxnDisplay(row).displayName;
      return {
        id: `transaction-${row.id}`,
        label: `${name} · ${formatDate(row.booking_date)}`,
        figure: formatEur(row.amount, "exact", row.currency, true),
        icon: ArrowLeftRight,
        run: () => onOpenTransaction(row),
      };
    });

    // THE HELP CORPUS IS SEARCHABLE FROM HERE, which is the only search box this app already
    // has. `keywords` carries each page's summary and its own keyword line, so a palette query
    // reaches the words a reader would actually type ("double counted", "settlement", "WOZ")
    // rather than only the seven page titles. The matcher is the palette's own `fuzzyMatch`; no
    // index, no dependency.
    // RANKED, NOT FILTERED, and capped at eight by the same function the help screen uses. The
    // catalogue carries no bodies — that is the whole point of the file — so `rankHelp` scores on
    // title, keywords and summary here and on the body too where a body exists.
    const helpItems: CommandItem[] = (
      query.trim()
        ? rankHelp(
            query,
            cloud ? HELP_CATALOGUE.filter((entry) => !selfHostOnlyPage(entry.id)) : HELP_CATALOGUE,
          ).pages
        : []
    ).map((page) => ({
      id: `help-${page.id}`,
      label: page.title,
      keywords: `${page.summary} ${page.keywords}`,
      icon: BookOpen,
      run: () => navigate(`/help?p=${page.id}`),
    }));

    return [
      { id: "pages", heading: t("commandPalette.groupPages"), items: pages.filter(matches) },
      // Already ranked and capped; filtering again with the subsequence matcher would undo it.
      { id: "help", heading: t("commandPalette.groupHelp"), items: helpItems },
      {
        id: "accounts",
        heading: t("commandPalette.groupAccounts"),
        items: accountItems.filter(matches),
      },
      {
        id: "categories",
        heading: t("commandPalette.groupCategories"),
        items: categoryItems.filter(matches),
      },
      {
        id: "counterparties",
        heading: t("commandPalette.groupCounterparties"),
        items: counterpartyItems.filter(matches).slice(0, PER_KIND),
      },
      {
        id: "goals",
        heading: t("savingsGoals.title"),
        items: goalItems.filter(matches).slice(0, PER_KIND),
      },
      {
        id: "assets",
        heading: t("settings.assets.title"),
        items: assetItems.filter(matches).slice(0, PER_KIND),
      },
      // Matched and ordered by the server — a figure's amount hits first, then newest first
      // (#1557): the subsequence matcher would drop every row that was found by its amount.
      { id: "transactions", heading: t("transactions.title"), items: transactionItems },
      { id: "actions", heading: t("commandPalette.groupActions"), items: actions.filter(matches) },
    ].filter((group) => group.items.length > 0);
  }, [
    t,
    navigate,
    accounts,
    categories,
    categoryName,
    goals,
    assets,
    foundRows,
    query,
    onClose,
    onOpenTransaction,
    triggerSync,
    setTheme,
    resolvedTheme,
    cloud,
  ]);

  // Flattened view for keyboard navigation.
  const flatItems = useMemo(() => groups.flatMap((group) => group.items), [groups]);

  // Keep the active index within bounds as the result set changes.
  useEffect(() => {
    setActiveIndex((prev) => (prev >= flatItems.length ? 0 : prev));
  }, [flatItems.length]);

  // Autofocus the input and restore focus on unmount.
  useEffect(() => {
    previouslyFocused.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    inputRef.current?.focus();
    return () => previouslyFocused.current?.focus();
  }, []);

  // Scroll the active option into view.
  useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`);
    node?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((prev) => (flatItems.length === 0 ? 0 : (prev + 1) % flatItems.length));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((prev) =>
        flatItems.length === 0 ? 0 : (prev - 1 + flatItems.length) % flatItems.length,
      );
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      flatItems[activeIndex]?.run();
      return;
    }
    if (event.key === "Tab") {
      // Keep focus inside the palette (input is the only focusable target).
      event.preventDefault();
      inputRef.current?.focus();
    }
  };

  let runningIndex = -1;

  return createPortal(
    <div
      ref={overlayRef}
      className="fixed inset-0 z-[var(--z-overlay)] flex items-start justify-center bg-[color:var(--scrim)] px-4 pt-[max(env(safe-area-inset-top),4rem)] pb-4"
      style={{ backdropFilter: "blur(8px)", WebkitBackdropFilter: "blur(8px)" }}
      onMouseDown={(event) => {
        if (event.target === overlayRef.current) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("commandPalette.ariaLabel")}
        className="op-overlay w-full max-w-xl overflow-hidden rounded-card border border-border bg-bg-overlay shadow-overlay outline-none"
        onKeyDown={handleKeyDown}
      >
        <div className="flex items-center gap-3 border-b border-border px-4">
          <Search size={18} className="shrink-0 text-text-muted" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            placeholder={t("commandPalette.placeholder")}
            aria-label={t("commandPalette.ariaLabel")}
            aria-controls="command-palette-list"
            aria-activedescendant={
              flatItems[activeIndex] ? `command-option-${flatItems[activeIndex].id}` : undefined
            }
            role="combobox"
            aria-expanded="true"
            autoComplete="off"
            spellCheck={false}
            className="w-full bg-transparent py-3.5 text-sm text-text-primary placeholder:text-text-muted focus:outline-none"
          />
        </div>

        <div
          ref={listRef}
          id="command-palette-list"
          role="listbox"
          aria-label={t("commandPalette.ariaLabel")}
          className="max-h-[min(60vh,24rem)] overflow-y-auto overscroll-contain p-2"
        >
          {flatItems.length === 0 ? (
            <p className="px-3 py-8 text-center text-sm text-text-muted">
              {t("commandPalette.empty")}
            </p>
          ) : (
            groups.map((group) => (
              <div key={group.id} className="mb-1 last:mb-0">
                <p className="px-3 pb-1 pt-2 label-micro">{group.heading}</p>
                {group.items.map((item) => {
                  runningIndex += 1;
                  const index = runningIndex;
                  const isActive = index === activeIndex;
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      id={`command-option-${item.id}`}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      data-index={index}
                      tabIndex={-1}
                      onMouseMove={() => setActiveIndex(index)}
                      onClick={() => item.run()}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-input px-3 py-2 text-left text-sm transition-colors",
                        isActive
                          ? "bg-accent/10 text-text-primary"
                          : "text-text-secondary hover:bg-bg-elevated",
                      )}
                    >
                      <Icon
                        size={16}
                        className={cn("shrink-0", isActive ? "text-accent" : "text-text-muted")}
                        aria-hidden="true"
                      />
                      <span className="truncate">{item.label}</span>
                      {item.figure && (
                        <span className="ml-auto shrink-0 pl-3 tabular-nums">{item.figure}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        {syncError && (
          <p
            role="alert"
            className="border-t border-border bg-danger-soft px-4 py-2 text-[11.5px] text-danger"
          >
            {syncError}
          </p>
        )}

        <div className="flex items-center gap-4 border-t border-border px-4 py-2 text-[11.5px] text-text-muted">
          <span className="flex items-center gap-1.5">
            <kbd className="rounded border border-border bg-bg-elevated px-1.5 py-0.5 font-mono">
              ↑↓
            </kbd>
            {t("commandPalette.hintNavigate")}
          </span>
          <span className="flex items-center gap-1.5">
            <kbd className="flex items-center rounded border border-border bg-bg-elevated px-1.5 py-0.5 font-mono">
              <CornerDownLeft size={11} aria-hidden="true" />
            </kbd>
            {t("commandPalette.hintSelect")}
          </span>
          <span className="flex items-center gap-1.5">
            <kbd className="rounded border border-border bg-bg-elevated px-1.5 py-0.5 font-mono">
              {t("commandPalette.hintKeyEsc")}
            </kbd>
            {t("commandPalette.hintClose")}
          </span>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/**
 * Global command palette. Mounted once in the app shell; opens on the
 * `kb:openPalette` window event (dispatched by useKeyboardShortcuts for ⌘K/Ctrl+K).
 */
export function CommandPalette() {
  const [open, setOpen] = useState(false);
  /* THE ROW PICKED HERE (#1077, F20) opens in the list's own drawer, over whatever screen the
     reader is on: the drawer the phone's list opens from the row it holds. It outlives the
     palette, which closes as the drawer opens. */
  const [pickedRow, setPickedRow] = useState<TransactionRead | null>(null);
  const { data: accounts } = useAccounts();

  useEffect(() => {
    const toggle = () => setOpen((prev) => !prev);
    const close = () => setOpen(false);
    window.addEventListener("kb:openPalette", toggle);
    window.addEventListener("kb:esc", close);
    return () => {
      window.removeEventListener("kb:openPalette", toggle);
      window.removeEventListener("kb:esc", close);
    };
  }, []);

  return (
    <>
      {open && (
        <CommandPaletteDialog
          onClose={() => setOpen(false)}
          onOpenTransaction={(row) => {
            setOpen(false);
            setPickedRow(row);
          }}
        />
      )}
      {pickedRow && (
        <TransactionDetailDrawer
          open
          transaction={pickedRow}
          accounts={accounts ?? []}
          onClose={() => setPickedRow(null)}
        />
      )}
    </>
  );
}
