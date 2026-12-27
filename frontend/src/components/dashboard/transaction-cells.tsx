"use client";

import { createElement } from "react";

import { FileText, Globe, Pencil, Tag } from "lucide-react";

import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import { getAccountIcon } from "@/lib/account-icons";
import { stroke16 } from "@/lib/icon-stroke";
import type { AccountRead, TransactionRead } from "@/lib/types";

/**
 * Icon + label KEY for a transaction's import source.
 *
 * It returned the label as English prose — "PSD2 sync", "PDF / statement import", "Manual entry" —
 * from a plain function with no translator in scope, while the four `transactions.source*` keys
 * have existed and been translated all along. The same card renders the translated twins in its
 * own source dropdown two hundred lines below, icon for icon: a Dutch reader picked "PDF / afschrift
 * importeren" from the list and got a chip reading "PDF / statement import" back.
 *
 * It hands out a KEY now, and every call site (each one holding `t`) translates it.
 *
 * IT LIVES HERE RATHER THAN IN THE TABLE since 12 September 2026, because the row no longer draws
 * provenance: the owner moved that icon to the transaction's detail panel, and the panel is
 * imported BY the table — so a helper the two share cannot sit in either of them.
 *
 * `legacy_sync` also stops borrowing the PSD2 label: it has its own key, and a sync from the old
 * path is not the same statement as a PSD2 one. And "psd2" reads "Bank sync" (#1932): a SimpleFIN
 * Bridge row is one too, and PSD2 is not the rule an American bank works under.
 */
export function importSourceMeta(source: TransactionRead["import_source"]) {
  switch (source) {
    case "psd2":
      return { icon: Globe, color: "text-accent", labelKey: "transactions.sourceBankSync" };
    case "legacy_sync":
      return { icon: Globe, color: "text-accent", labelKey: "transactions.sourceLegacySync" };
    case "statement_import":
      return {
        icon: FileText,
        color: "text-text-muted",
        labelKey: "transactions.sourceStatementImport",
      };
    case "manual":
      return { icon: Pencil, color: "text-text-subtle", labelKey: "transactions.sourceManual" };
  }
}

/**
 * One account's mark, at the CATEGORY icon's own size and stroke.
 *
 * 11 and `stroke16(1.3)` are not chosen here and must not drift from `transaction-category-cell`:
 * his ruling is that the two read as one family across the row, so the numbers are the category
 * cell's and this comment is the only place that says so.
 */
export function AccountMark({ account, tone }: { account: AccountRead | null; tone?: string }) {
  if (!account) return null;
  /* `createElement` RATHER THAN A CAPITALISED LOCAL, and it is not a style choice.
     `react-hooks/static-components` refuses `const Icon = getAccountIcon(account)` followed by
     `<Icon />` — its subject is a component BUILT during render, whose state resets on every
     pass. Nothing is built here: one of five module-level lucide components is SELECTED, and each
     is the same object on every render, so the defect the rule describes cannot occur. Rendering
     the chosen component directly says exactly that and leaves the rule switched on for the case
     it is actually for. (`transaction-category-cell.tsx` writes the variable form and is not
     flagged; reproduced in a throwaway probe, the same two lines in a fresh file ARE. Whatever
     spares that file is not something to rely on.)

     THE NAME RIDES ON THE WRAPPER. Passed to the icon as a `title` PROP it reaches the <svg> as
     an attribute, which svg does not honour — the hover said nothing. The span carries the
     tooltip and the accessible name; the glyph is decorative. */
  return (
    <span
      title={account.name}
      aria-label={account.name}
      role="img"
      className={cn("inline-flex flex-none items-center", tone ?? "text-text-subtle")}
    >
      {createElement(getAccountIcon(account), {
        size: 11,
        strokeWidth: stroke16(1.3),
        "aria-hidden": true,
      })}
    </span>
  );
}

/**
 * THE TAGS BECOME A FOOTNOTE MARK — his second ruling of the same sitting: *"de pills met income
 * en salary die je ziet moeten als superscript worden getoond als icons bij een beschrijving."*
 *
 * They were chips on a second line, which is the loudest shape a row has for the least urgent
 * thing on it: a tag is something you gave the row yourself, so you already know it is there. As a
 * raised mark it reads the way a footnote reads — present, countable, and skipped by anyone not
 * looking for it — and the second line it used to force disappears with it.
 *
 * THE COUNT RIDES WITH THE GLYPH when there is more than one, because one mark for three tags
 * would say "tagged" and hide how many. Every name is in the `title`, in order.
 */
export function TagMark({ tags }: { tags: string[] }) {
  if (!tags.length) return null;
  const names = tags.join(", ");
  /* THE TITLE SITS ON THE WRAPPER for the same reason `AccountMark`'s does: the hover target is
     then the mark AND its count rather than nine square pixels of glyph, and there is one place
     the name lives instead of two that can disagree. */
  return (
    <sup
      title={names}
      aria-label={names}
      role="img"
      className="ml-[3px] inline-flex flex-none items-center gap-[1px] align-super leading-none text-text-subtle"
    >
      <Tag size={9} strokeWidth={stroke16(1.3)} aria-hidden />
      {tags.length > 1 && <span className="text-[9px] leading-none">{tags.length}</span>}
    </sup>
  );
}

const APPLE_PAY_LABEL = "Apple Pay";

export function WalletBadge({ method }: { method: string }) {
  const t = useT();

  if (method.toLowerCase().includes("apple pay")) {
    return (
      <span className="flex-shrink-0 inline-flex items-center gap-0.5 text-[10.5px] font-medium px-[7px] py-0.5 rounded-[6px] bg-text-primary/5 text-text-muted leading-none">
        {/* Minimal apple silhouette */}
        <svg viewBox="0 0 12 14" className="w-2 h-2.5 fill-current" aria-hidden="true">
          <path d="M9.09 0C8.62.44 8.1 1.32 8.1 2.1c0 .05 0 .1.01.14.73-.05 1.52-.5 2-.96C10.64.8 11 .07 11 0c-.62.03-1.3.39-1.91 0zM9.54 2.65C8.35 2.65 7.38 3.3 6.8 3.3c-.61 0-1.46-.62-2.4-.61C3.14 2.7 1.84 3.52 1.13 4.81.35 6.1.5 8.6 1.6 10.6c.78 1.36 1.64 2.68 2.8 2.67.95-.01 1.38-.62 2.42-.62 1.05 0 1.43.62 2.41.6 1.17-.02 2.07-1.38 2.82-2.74.5-.87.68-1.32.68-1.32-.08-.03-2.23-.87-2.25-3.44-.02-2.13 1.72-3.1 1.8-3.14a3.42 3.42 0 0 0-2.74-1.36z" />
        </svg>
        {APPLE_PAY_LABEL}
      </span>
    );
  }
  if (method.toLowerCase().includes("google pay")) {
    return (
      <span className="flex-shrink-0 inline-flex items-center gap-0.5 text-[10.5px] font-medium px-[7px] py-0.5 rounded-[6px] bg-text-primary/5 text-text-muted leading-none">
        {t("transactions.walletGooglePay")}
      </span>
    );
  }
  if (method.toLowerCase().includes("samsung pay")) {
    return (
      <span className="flex-shrink-0 text-[10.5px] font-medium px-[7px] py-0.5 rounded-[6px] bg-text-primary/5 text-text-muted leading-none">
        {t("transactions.walletSamsungPay")}
      </span>
    );
  }
  return null;
}

const CAT_SOURCE_STYLES: Record<string, string> = {
  ml: "bg-text-primary/5 text-text-muted",
  rule: "bg-text-primary/5 text-text-muted",
  dictionary: "bg-text-primary/5 text-text-muted",
  memory: "bg-text-primary/5 text-text-muted",
  ob_hint: "bg-text-primary/5 text-text-muted",
  mcc: "bg-text-primary/5 text-text-muted",
};

/**
 * THE ENGINE HAS TEN STAGES; A READER HAS FIVE SOURCES.
 *
 * The badge printed `transactions.catSource.txn_code` — a path in our code, in the screen of
 * someone checking their groceries — because the key existed for nine of the ten values and `t()`
 * returns the key it could not find. Adding the tenth key would have fixed that one row and left
 * the shape: ten internal stage names, several of which say the same thing to a reader.
 *
 * So the stages are collapsed to the five words that name a SOURCE: the bank told us, a rule of
 * yours matched, the dictionary knew the name, you decided it, or the model guessed. `fallback`
 * maps to nothing on purpose — it means no stage claimed the row, and "no source" is not a source,
 * so the badge does not appear at all.
 */
const CAT_SOURCE_WORD: Record<string, "bank" | "rule" | "dictionary" | "manual" | "model"> = {
  // The bank's own hints, under one word: a reader does not distinguish an MCC from an
  // Open-Banking hint from a transaction code, and all three mean "it came in with the payment".
  ob_hint: "bank",
  mcc: "bank",
  txn_code: "bank",
  // A rule of yours, and the description sweep is one — it matches on text you can see.
  rule: "rule",
  description: "rule",
  dictionary: "dictionary",
  // You decided it, once. `memory` is that decision being remembered rather than a separate source.
  manual: "manual",
  memory: "manual",
  ml: "model",
};

export function CatSourceBadge({ source }: { source: string }) {
  const t = useT();
  const word = CAT_SOURCE_WORD[source];
  // No known source is not a source: nothing to report, so nothing is drawn.
  if (!word) return null;
  const style = CAT_SOURCE_STYLES[source] ?? "bg-text-primary/5 text-text-muted";
  return (
    <span
      className={`mt-0.5 inline-block text-[10.5px] font-medium px-[7px] py-0.5 rounded-[6px] ${style}`}
    >
      {t(`transactions.catSource.${word}` as Parameters<typeof t>[0])}
    </span>
  );
}
