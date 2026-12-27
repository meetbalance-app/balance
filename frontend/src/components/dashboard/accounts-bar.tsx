"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { useT } from "@/lib/i18n/context";
import { Home, CirclePlus, Check } from "lucide-react";
import { useAccounts } from "@/hooks/use-api";
import { countsToday } from "@/lib/account-counts";
import { formatEur, cn, measuredBalance } from "@/lib/utils";
import { stroke16 } from "@/lib/icon-stroke";
import type { AccountRead } from "@/lib/types";
import { copyText } from "@/lib/clipboard";
import { useRestMode } from "@/hooks/use-rest-mode";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The chip says ONE thing about the account: does the bank send it, or do you keep it yourself.
 *
 * It used to say four, in four hues. `accountColor()` returned `--c-sky` for a savings account,
 * `--c-violet` for a manual one, the bank's brand colour for a synced one and `--c-accent`
 * otherwise — and the delivered design has none of that: a house outline in `--c-text-muted` for
 * an account the bank syncs, a plus-in-a-circle in `--c-accent` for one you added yourself.
 *
 * Three things were wrong with the old function beyond not matching:
 *
 *  - `--c-sky` (H 257) and `--c-violet` (H 338) are two of the five hues the design system lists
 *    as GRANDFATHERED and explicitly not precedent — 75° and 55° from their nearest neighbours,
 *    outside the vocabulary. Nothing else in the tree used `--c-sky` at all.
 *  - the bank branch was DEAD. It looked for a hex in `BankMeta.bg`, which holds a Tailwind class
 *    name (`bg-bg-elevated`) since bank colours were neutralised — so the regex never matched and
 *    every synced account silently fell through to the accent.
 *  - in dark it returned one colour for everything, so the distinction it claimed to draw did
 *    not exist there in the first place.
 */
function isSynced(account: AccountRead): boolean {
  return !account.is_manual;
}

function AccountChip({ account }: { account: AccountRead }) {
  const t = useT();
  const isUuid = UUID_RE.test(account.iban);
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  const handleCopy = useCallback(async () => {
    if (isUuid) return;
    const ok = await copyText(account.iban);
    setState(ok ? "copied" : "failed");
    setTimeout(() => setState("idle"), 1800);
  }, [account.iban, isUuid]);

  const synced = isSynced(account);
  const TypeIcon = synced ? Home : CirclePlus;
  const copied = state === "copied";
  const failed = state === "failed";

  return (
    <button
      type="button"
      onClick={handleCopy}
      disabled={isUuid}
      className={cn(
        // Her chip: 6/12 in a full pill on the control plane, 12px in the secondary ink, gap 8.
        //
        // `items-baseline` AND `leading-[normal]`, because the two of them are one finding.
        //
        // The name is Instrument Sans and the balance beside it is Newsreader — `.num` carries the
        // serif — and `items-center` lines up their BOXES. Inside a box, a glyph sits where its own
        // font's ascent and descent put it, which for these two faces is 2px apart: measured on the
        // rail, every chip, both themes, the amount riding 2px above the name it stands next to.
        // Boxes cannot see that, which is why nothing here caught it.
        //
        // `leading-[16px]` was the other half. Her chip has no line-height at all, so Instrument
        // Sans's own `normal` (14px) sizes it and her pill measures 28; pinning 16 made ours 30 —
        // 2px taller than the design, silently, for as long as the class has been there. Dropping
        // to `normal` also happens to be what lets baseline alignment land on 28 rather than 32,
        // so the row keeps her height instead of trading one deviation for another.
        //
        // Measured after: baseline delta 0, chip 28px, her 6/12 padding untouched. The icon opts
        // out with `self-center` — an SVG has no baseline to align to and would hang off the bottom.
        "inline-flex flex-shrink-0 items-baseline gap-[8px] whitespace-nowrap rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[12px] py-[6px] text-[11.5px] leading-[normal] transition-colors",
        copied ? "border-income/40 text-income" : failed ? "text-warn" : "text-text-secondary",
        isUuid ? "cursor-default" : "hover:bg-ctl-bg-hover",
      )}
      title={isUuid ? account.name : account.iban}
      /* THE FEEDBACK IS ALSO A SENTENCE. The chip turning green is a confirmation only to a reader
        who can see it, and `aria-live` on a button that changes its own label is how the other
        half hears it. */
      aria-live="polite"
    >
      {copied ? (
        <Check
          size={11}
          strokeWidth={stroke16(1.3)}
          className="flex-shrink-0 self-center text-income"
        />
      ) : (
        <TypeIcon
          size={11}
          strokeWidth={stroke16(1.3)}
          className={cn(
            "flex-shrink-0 self-center",
            failed ? "text-warn" : synced ? "text-text-muted" : "text-accent",
          )}
        />
      )}

      {/* R8: exactly ONE element shrinks. The name has the cap and the ellipsis; the balance
        beside it is `whitespace-nowrap` and never gives ground — an amount that truncates is an
        amount you cannot read. Putting `flex:0 1 auto` on every chip instead would give all
        seven an ellipsis rather than the one that is actually too long. */}
      <span className={cn("min-w-0 max-w-[120px] truncate", copied && "text-income")}>
        {copied ? t("accounts.copied") : failed ? t("accounts.copyFailed") : account.name}
      </span>

      <span className={cn("text-text-muted", copied && "text-income/70")}>|</span>

      {/* The balance carries its SIGN in colour here, which is the one place in the row where a
          hue means something. Positive is income, negative is expense — her --pos / --neg. */}
      <span
        className={cn(
          "num tabular-nums whitespace-nowrap",
          copied ? "text-income" : measuredBalance(account) < 0 ? "text-expense" : "text-income",
        )}
      >
        {/* ITS OWN CURRENCY, and unabbreviated. This printed every balance with a euro sign:
            a GBP account read "€ 2.680" here and "£ 2.680,00" in the accounts panel — the same
            account, two currencies, one of them wrong. And "row" abbreviates above its floor, so
            one chip in the row said "€ 16,4K" between neighbours that did not. "sum" is the kind
            for a standing balance in a compact row: no cents, no abbreviation. */}
        {formatEur(measuredBalance(account), "sum", account.currency)}
      </span>
    </button>
  );
}

export function AccountsBar() {
  /* GONE IN ZEN. The rail is a row list of accounts with a balance each — the shape R17 sends
     away first, and it carries no answer of its own: every figure on it is a component of the
     net worth already standing at the top of the board. Rest removes detail, and a strip of
     seven balances between the shapes and the transactions is the densest detail on the page.
     Board-wide rather than per-card, because this is not a card: it has no id, no menu and no
     entry in the cards modal, so `useCardRest()` would read the board's state anyway. */
  const { rest } = useRestMode();
  const { data, isLoading } = useAccounts();
  const t = useT();
  const railRef = useRef<HTMLDivElement>(null);
  const [atEnd, setAtEnd] = useState(true);

  // Spendable first, reserves later, debt and parked money last. Card and broker were both
  // unlisted and fell through `?? 1` into the checking slot — a card sorting between payment
  // accounts is exactly the "annoying, not untrue" half of the #410 asymmetry.
  const TYPE_ORDER: Record<string, number> = {
    bank: 0,
    checking: 1,
    savings: 2,
    card: 3,
    broker: 4,
  };
  // A user-typed synced account sorts by its kind; an untyped synced account stays under "bank".
  const accountType = (a: AccountRead) =>
    a.manual_account_kind ?? (a.is_manual ? "checking" : "bank");
  // The parts of today's net worth only: not a closed account or one left out (#1078).
  const accounts = (data ?? [])
    .filter(countsToday)
    .sort((a, b) => (TYPE_ORDER[accountType(a)] ?? 1) - (TYPE_ORDER[accountType(b)] ?? 1));

  /**
   * THE FADE IS DRAWN ONLY WHILE THERE IS MORE TO SEE. A permanent gradient at the edge is
   * decoration; one that appears when the rail can scroll and goes when you reach the end is the
   * row telling you where it ends.
   */
  const measure = useCallback(() => {
    const el = railRef.current;
    if (!el) return;
    setAtEnd(el.scrollLeft + el.clientWidth >= el.scrollWidth - 2);
  }, []);

  useEffect(() => {
    measure();
    const el = railRef.current;
    if (!el) return;
    // The row's own length changes with the data and with the window, and neither fires `scroll`.
    // Feature-detected, not assumed: jsdom has no ResizeObserver, so constructing it unguarded
    // threw during render and took eight unrelated dashboard tests down with it. The window
    // listener alone still covers the case that matters on a real screen.
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [measure, accounts.length]);

  /**
   * A VERTICAL WHEEL SCROLLS THIS ROW SIDEWAYS. Without it the only ways through are a trackpad
   * swipe and dragging a scrollbar, and a mouse wheel over the row scrolls the PAGE instead —
   * which reads as the row being stuck. `preventDefault` only when the row can actually move, so
   * at either end the page takes the wheel back and nothing feels trapped.
   */
  const onWheel = useCallback((e: React.WheelEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (el.scrollWidth <= el.clientWidth) return;
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    const next = el.scrollLeft + e.deltaY;
    if (next <= 0 || next >= el.scrollWidth - el.clientWidth) return;
    e.preventDefault();
    el.scrollLeft = next;
  }, []);

  // Before the loading branch: a resting board shows no rail at all, not a skeleton of one.
  if (rest) return null;

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 overflow-hidden">
        {[0, 1, 2, 3].map((i) => (
          // 28, the height the chip actually resolves to. `h-8` was 32 and the row shrank by 4px
          // the moment the accounts arrived — a jump the loading state exists to prevent.
          <div
            key={i}
            className="skeleton h-[28px] rounded-xl flex-shrink-0"
            style={{ width: 160 }}
          />
        ))}
      </div>
    );
  }

  if (!accounts.length) return null;

  /**
   * IT SCROLLS NOW, WHERE HER ROW CUT OFF — owner's ruling of 8 August 2026, and it overrides her
   * `+N`.
   *
   * Her reasoning was good and worth writing down: a row that cuts off at six with a `+N` tells
   * you how many more there are BEFORE you decide whether to go looking, where an arrow makes you
   * push it to find out whether it was worth pushing. Her six was deliberately not a measurement
   * of the width, so that two readers with two window sizes get the same answer to "how many
   * accounts do I have".
   *
   * What that cost here: the `+N` went to a settings page, so the one thing you could not do from
   * the row was READ the accounts it was hiding — and with nine accounts the row stopped a third
   * of the way across a very wide card and left the rest of the line empty.
   *
   * So: every account is in the row, the row runs to the edge, and it scrolls. The fade at the
   * right edge is what her `+N` was for — it says there is more — and it disappears at the end.
   */
  return (
    <div className="relative">
      <div
        ref={railRef}
        onScroll={measure}
        onWheel={onWheel}
        className="flex items-center gap-2 overflow-x-auto overflow-y-hidden overscroll-x-contain px-[2px] pb-[2px] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        /* `group`, not `list`. A list wants listitems, and wrapping each chip in one would mean a
          `display:contents` span — which several screen readers drop from the accessibility tree
          entirely, taking the chip inside it along. A group with a name says the same thing and
          leaves the buttons where they are. */
        role="group"
        aria-label={t("accounts.title")}
        data-accounts-rail=""
      >
        {accounts.map((account) => (
          <AccountChip key={account.id} account={account} />
        ))}
      </div>
      {!atEnd && (
        <div
          aria-hidden
          className="pointer-events-none absolute inset-y-0 right-0 w-[36px] bg-gradient-to-l from-bg-surface to-transparent"
        />
      )}
    </div>
  );
}
