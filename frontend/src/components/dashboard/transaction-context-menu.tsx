"use client";

import { useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  Braces,
  Copy,
  EyeOff,
  Hash,
  MinusCircle,
  ListFilter,
  MoreHorizontal,
  Search,
  Store,
  Wand2,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useHideTransaction, usePatchTransaction } from "@/hooks/use-api";
import { isLoanInCredit } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { SYSTEM_CATEGORY_IDS } from "@/lib/category-labels";
import { descriptionRuleCandidate } from "./transaction-parsing";
import { DialogShell, DialogHead } from "@/components/ui/dialog-shell";
import { RulesSection } from "@/components/settings/rules-section";
import type { TransactionRead } from "@/lib/types";
import { useDismissable } from "@/lib/use-dismissable";
import { menuIn, menuUit } from "@/lib/motion";
import { stroke16 } from "@/lib/icon-stroke";
import { cn } from "@/lib/utils";

function RawDataModal({
  transaction,
  onClose,
}: {
  transaction: TransactionRead;
  onClose: () => void;
}) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const json = JSON.stringify(transaction.raw_payload, null, 2);
  const displayName = transaction.counterparty_name ?? transaction.description ?? transaction.id;

  const copyJson = () => {
    void copyText(json).then((ok) => {
      if (ok) {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      } else {
        setCopyFailed(true);
        setTimeout(() => setCopyFailed(false), 1800);
      }
    });
  };

  // No Escape listener here either: `DialogShell` below already has one, and a second copy only
  // adds a way for the two to disagree.

  return (
    <DialogShell onClose={onClose} ariaLabel={t("transactions.rawDataTitle")} size="wide">
      <DialogHead className="flex flex-shrink-0 items-center justify-between border-b border-border pb-[16px]">
        <div className="flex items-center gap-2">
          <Braces size={14} className="text-text-muted" />
          <span className="text-sm font-medium text-text-primary">
            {t("transactions.rawDataTitle")}
          </span>
          <span className="text-xs text-text-muted truncate max-w-[200px]">{displayName}</span>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={copyJson}
            className="flex items-center gap-1.5 px-2.5 py-1 text-xs rounded-input bg-bg-tint hover:bg-border transition-colors text-text-secondary"
          >
            <Copy size={11} />
            {copied
              ? t("transactions.ctxCopied")
              : copyFailed
                ? t("common.copyFailed")
                : t("common.copy")}
          </button>
          <button
            onClick={onClose}
            className="hidden h-7 w-7 items-center justify-center rounded-input text-text-subtle transition-colors hover:bg-bg-tint sm:flex"
            aria-label={t("common.close")}
          >
            <X size={14} />
          </button>
        </div>
      </DialogHead>
      <pre className="min-h-0 flex-1 overflow-auto px-[22px] pb-[20px] pt-[12px] font-mono text-xs leading-relaxed text-text-secondary">
        {json}
      </pre>

      <div className="border-t border-border px-4 py-3 sm:hidden">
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

/* THE GLYPH BOX AND THE LABEL, lifted out so the two menus cannot drift apart quietly. Both are
   `header.tsx`'s account-menu row, verbatim: a 15px mark at 1.3 inside a 16-square box, and a
   13px label on a 16px leading — which is where the row's 32px height actually comes from, since
   the padding is measured around the tallest child and the label is it. */
function MenuGlyph({ Icon }: { Icon: LucideIcon }) {
  return (
    <span className="grid h-4 w-4 flex-none place-items-center text-text-secondary">
      <Icon size={15} strokeWidth={stroke16(1.3)} aria-hidden />
    </span>
  );
}

function MenuLabel({ label }: { label: string }) {
  return <span className="min-w-0 flex-1 truncate text-[13px] leading-[16px]">{label}</span>;
}

/** A literal value on its way to a field the backend compiles as a regex. The same escape the
 *  assistant applies to the same value, so both surfaces store the same pattern. */
function escapeForRule(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function RowContextMenu({
  transaction,
  onShowAll,
  onFilterCategory,
}: {
  transaction: TransactionRead;
  onShowAll: (name: string) => void;
  onFilterCategory: (categoryId: string) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  // The trigger names the surface it opens — `aria-expanded` alone says THAT something
  // opened, never WHAT.
  const menuId = useId();
  const [rawOpen, setRawOpen] = useState(false);
  const [ruleOpen, setRuleOpen] = useState(false);
  const showUndo = useUndoToast();
  const [dropPos, setDropPos] = useState<{ top: number; left: number } | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [copyFailed, setCopyFailed] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLUListElement>(null);
  const confirm = useConfirm();
  const { hide, restore } = useHideTransaction();
  const patch = usePatchTransaction();

  /* LEFT OUT OF THE TOTALS, ONE BOOKING (#604, F13; her answer of 20 September 2026: "uitsluiten
     in het rijmenu"). The same words as the category switch, because it is the same rule for one
     row: out of income, spending and cashflow, still in its balance. No confirmation — nothing
     disappears — and an undo bar (R14), the way every write from this menu ends. */
  const leftOut = transaction.excluded_from_reports === true;
  const toggleLeftOut = () => {
    setOpen(false);
    const next = !leftOut;
    patch.mutate(
      { id: transaction.id, body: { excluded_from_reports: next } },
      {
        onSuccess: () =>
          showUndo({
            message: next ? t("transactions.leftOutDone") : t("transactions.countedAgainDone"),
            onUndo: () =>
              patch.mutate({ id: transaction.id, body: { excluded_from_reports: !next } }),
          }),
      },
    );
  };

  /* HIDE THIS ROW (#1234): the shape a merged duplicate has — it leaves every list and figure and
     the duplicates dialog's restore list gets it back — with the row as its own survivor. A
     confirmation, because the row disappears from under the pointer; then an undo bar (R14). */
  const askHide = async () => {
    setOpen(false);
    const ok = await confirm({
      title: t("transactions.hideRow"),
      message: t("transactions.hideRowWhat"),
      confirmLabel: t("transactions.hideRow"),
    });
    if (!ok) return;
    hide.mutate(transaction.id, {
      onSuccess: () =>
        showUndo({
          message: t("transactions.hideRowDone"),
          mergeKey: "hide-row",
          mergedMessage: (count) => t("transactions.hideRowDoneMany", { count }),
          /* The Undo reads its answer from `mutateAsync`, not from an `onError` handed to
             `mutate`: by the time it is pressed the hidden row has left the table, and this menu
             with it, and React Query calls a per-call callback only while the component that
             asked is mounted. A put-back the server refuses (#1574) says so on the bar. */
          onUndo: () =>
            void restore.mutateAsync(transaction.id).catch((error: unknown) =>
              showUndo({
                message: isLoanInCredit(error)
                  ? t("transactions.duplicatesRestoreLoanRefused")
                  : t("common.actionFailed"),
              }),
            ),
        }),
      /* A HIDE THE SERVER REFUSES SAYS SO (#1574): the row stays, and the bar that would have said
         it went says why it did not — a hand-kept loan its move would take above zero, or the
         generic sentence for any other failure. */
      onError: (error) =>
        showUndo({
          message: isLoanInCredit(error)
            ? t("transactions.hideRowLoanRefused")
            : t("common.actionFailed"),
        }),
    });
  };

  // The menu is portalled out of `ref`, so "inside" is the trigger AND the list.
  useDismissable({ open, onClose: () => setOpen(false), inside: [ref, menuRef] });

  /* A COPY THAT DID NOT HAPPEN KEEPS THE MENU OPEN and says so on its own row (#1379). Over plain
     http on the LAN the Clipboard API does not exist, and the menu closed on a click that had
     done nothing and said nothing. The menu is where the reader is looking; a copy that did
     happen closes it, as before. */
  const copy = (text: string, kind: string) => {
    void copyText(text).then((ok) => {
      if (!ok) {
        setCopyFailed(kind);
        setTimeout(() => setCopyFailed(null), 1800);
        return;
      }
      setCopied(kind);
      setTimeout(() => setCopied(null), 1500);
      setOpen(false);
    });
  };
  const copyLabel = (kind: string, idle: string) => {
    if (copied === kind) return t("transactions.ctxCopied");
    if (copyFailed === kind) return t("common.copyFailed");
    return idle;
  };

  const counterpartyName = transaction.counterparty_name ?? transaction.description ?? "";

  /* THE PREFILLED VALUE IS COMPILED AS A REGEX, and it used to be handed over raw. A counterparty
     is full of regex metacharacters — "Nld. Drogist. Service (DA/" does not compile at all, and
     "PayPal (Europe) S.a.r.l. e" compiles into something that misses its own transaction while its
     `.` wildcards claim 97 unrelated PayPal rows. Measured on a 12,828-row ledger: 162 distinct
     counterparties produced a rule that matches nothing, covering 338 transactions, plus 4 that
     could not be saved. The escape is the one the assistant already applies to the same value
     (`re.escape` in `assistant_agent.py`), so both surfaces now store the same pattern. */
  const rulePattern = escapeForRule(transaction.counterparty_name ?? transaction.description ?? "");
  /* AND THE CATEGORY HAS TO BE ONE THE FORM CAN SHOW. The rule editor deliberately drops
     `cat_internal` and `cat_uncategorized` from its picker; passing one of those prefilled a draft
     whose category the reader could neither see nor change — a third of the rows on that ledger
     carry one. */
  const ruleCategory =
    transaction.category_id &&
    !(SYSTEM_CATEGORY_IDS as readonly string[]).includes(transaction.category_id)
      ? transaction.category_id
      : "";
  /* AND THE OTHER CANDIDATE TRAVELS WITH IT. The counterparty is right for 98.5% of rows on a
     real ledger, so it stays the one that arrives selected — but the 1.5% is exactly where a
     person is the counterparty, and there the reader wants the description. Carrying both lets
     the rule editor show each one's real match count and let them see the difference, which is
     how the tester found his 182 in the first place. Nothing is auto-switched. */
  const altPattern =
    transaction.counterparty_name === null ? null : descriptionRuleCandidate(transaction);

  /* EVERY ROW CARRIES ITS OWN MARK, and until 12 September 2026 four of the six drew a `Copy`
     glyph while doing nothing of the kind — "show every transaction from this counterparty",
     "make a rule", "filter on this category" all wore the copy mark, so the column of icons said
     one word six times and carried no information at all. The account menu, which this surface is
     now measured against, gives each row the glyph of the thing it does. */
  const items = [
    counterpartyName
      ? {
          label: t("transactions.ctxShowAll", {
            name:
              counterpartyName.length > 20 ? counterpartyName.slice(0, 20) + "…" : counterpartyName,
          }),
          Icon: Search,
          action: () => {
            onShowAll(counterpartyName);
            setOpen(false);
          },
        }
      : null,
    /* THE PAGE PER COUNTERPARTY (#1082): the figures the row menu's "show all" could only list. On
       the stored name, never the description — the page matches what the rows carry. */
    transaction.counterparty_name
      ? {
          label: t("transactions.ctxCounterparty"),
          Icon: Store,
          href: `/counterparty/${encodeURIComponent(transaction.counterparty_name)}`,
        }
      : null,
    /* A RULE FROM THE ROW, WHERE THE ROW IS (#773 point 3, the owner's decision of 21 September
       2026): the rule form opens in a dialog over this screen, prefilled with the same five
       values the `/settings/rules?rule_*` address carried — that address was a full document
       load that lost the list's scroll, filters and page. The settings screen still reads the
       address, for a bookmark or an older link. */
    transaction.counterparty_name || transaction.description
      ? {
          label: t("transactions.ctxMakeRule"),
          Icon: Wand2,
          action: () => {
            setRuleOpen(true);
            setOpen(false);
          },
        }
      : null,
    transaction.category_id && transaction.category_id !== "cat_uncategorized"
      ? {
          label: t("transactions.ctxFilterCategory"),
          Icon: ListFilter,
          action: () => {
            onFilterCategory(transaction.category_id!);
            setOpen(false);
          },
        }
      : null,
    transaction.counterparty_iban
      ? {
          label: copyLabel("iban", t("transactions.ctxCopyIban")),
          Icon: Copy,
          /* THE BREAK GOES HERE, the way the account menu breaks between what a row DOES and what
             it hands you. Above: three actions on the ledger. Below: three things to take away
             from this one transaction. */
          breakBefore: true,
          action: () => copy(transaction.counterparty_iban!, "iban"),
        }
      : null,
    {
      label: copyLabel("id", t("transactions.ctxCopyId")),
      Icon: Hash,
      breakBefore: !transaction.counterparty_iban,
      action: () => copy(transaction.id, "id"),
    },
    transaction.raw_payload != null
      ? {
          label: t("transactions.ctxRawData"),
          Icon: Braces,
          action: () => {
            setRawOpen(true);
            setOpen(false);
          },
        }
      : null,
    /* Last and apart: the two rows that change the ledger's shape rather than reading it. */
    transaction.duplicate_of_id
      ? null
      : {
          label: leftOut ? t("transactions.ctxCountAgain") : t("transactions.ctxLeaveOut"),
          Icon: MinusCircle,
          breakBefore: true,
          action: toggleLeftOut,
        },
    transaction.duplicate_of_id
      ? null
      : {
          label: t("transactions.hideRow"),
          Icon: EyeOff,
          action: () => void askHide(),
        },
  ].filter(Boolean) as Array<{
    label: string;
    Icon: LucideIcon;
    action?: () => void;
    href?: string;
    breakBefore?: boolean;
  }>;

  /* THE ACCOUNT MENU'S OWN ROW, to the pixel — the owner's ruling of 12 September 2026: one
     attempt at making this menu as good as the one behind the avatar, with the same type size and
     the same everything else. So this string is not "similar to" `header.tsx`'s row class, it IS
     it: 10px gap, 9/8 padding, a full pill radius, `--ctl-bg-hover` on hover and a real focus
     ring. What this surface used to draw was a different design language on the same board —
     `px-3 py-1.5`, square corners, `text-caption`, `bg-bg-tint` on hover, an 11px glyph at half
     opacity — and none of those five numbers agreed with the menu one click away. */
  const rowClass = cn(
    "flex w-full items-center gap-[10px] rounded-pill px-[9px] py-[8px] text-left transition-colors",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
    "text-text-primary hover:bg-ctl-bg-hover",
  );

  return (
    <div ref={ref}>
      <button
        onClick={(e) => {
          e.stopPropagation();
          const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
          /* 252 and 32, hers, because the panel took the account menu's measurements: a row is
             8px of padding twice around a 16px label, and the panel's own padding is 5px each
             side. The old 220/34/14 were this menu's own numbers and are what made it land in a
             different place and a different size than the one it now matches. */
          const menuWidth = 252;
          const edge = 8;
          const estimatedHeight = Math.min(items.length * 32 + 10, 320);
          const left = Math.min(
            Math.max(rect.right - menuWidth, edge),
            window.innerWidth - menuWidth - edge,
          );
          const belowTop = rect.bottom + 4;
          const top =
            belowTop + estimatedHeight > window.innerHeight - edge
              ? Math.max(edge, rect.top - estimatedHeight - 4)
              : belowTop;
          setDropPos({ top, left });
          setOpen((o) => !o);
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={t("common.moreOptions")}
        className="w-7 h-7 flex items-center justify-center rounded-input transition-colors text-text-subtle hover:text-text-secondary hover:bg-bg-tint"
      >
        <MoreHorizontal size={13} />
      </button>
      {rawOpen && typeof document !== "undefined" && (
        <RawDataModal transaction={transaction} onClose={() => setRawOpen(false)} />
      )}
      {ruleOpen && typeof document !== "undefined" && (
        <RulesSection
          dialog={{
            prefill: {
              pattern: rulePattern,
              field: transaction.counterparty_name ? "counterparty_name" : "description",
              category: ruleCategory,
              altPattern: altPattern ? escapeForRule(altPattern) : null,
              altField: altPattern ? "description" : null,
            },
            onClose: (applied) => {
              setRuleOpen(false);
              // "N rows filed" — the answer the settings screen shows in its own card; here the
              // card is gone with the dialog, so the bar carries it (no undo: a rule is edited,
              // not taken back, and the settings screen is where that happens).
              if (applied) showUndo({ message: applied });
            },
          }}
        />
      )}
      {dropPos &&
        typeof document !== "undefined" &&
        createPortal(
          <AnimatePresence>
            {open && (
              <motion.ul
                key="ctx-menu"
                ref={menuRef}
                initial={{ opacity: 0, y: -4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4, transition: menuUit }}
                transition={menuIn}
                role="menu"
                id={menuId}
                style={{ position: "fixed", top: dropPos.top, left: dropPos.left, zIndex: 9999 }}
                className="op-overlay flex max-h-[75vh] w-[252px] max-w-[calc(100vw-1rem)] flex-col overflow-y-auto rounded-card border border-border bg-bg-overlay p-[5px] text-left shadow-overlay"
              >
                {items.map((item, i) => (
                  <li key={i} role="menuitem" className="contents">
                    {item.breakBefore && i > 0 && (
                      <div aria-hidden="true" className="mx-1 my-[5px] h-px bg-border-soft" />
                    )}
                    {item.href ? (
                      <a href={item.href} onClick={() => setOpen(false)} className={rowClass}>
                        <MenuGlyph Icon={item.Icon} />
                        <MenuLabel label={item.label} />
                      </a>
                    ) : (
                      <button type="button" onClick={item.action} className={rowClass}>
                        <MenuGlyph Icon={item.Icon} />
                        <MenuLabel label={item.label} />
                      </button>
                    )}
                  </li>
                ))}
              </motion.ul>
            )}
          </AnimatePresence>,
          document.body,
        )}
    </div>
  );
}
