"use client";

import { useRef, useState } from "react";
import { EyeOff, SlidersHorizontal } from "lucide-react";

import { CardMenuButton } from "@/components/ui/card-menu-button";
import { useCardId } from "@/hooks/use-rest-mode";
import { isTopBand } from "@/hooks/use-dashboard-config";
import { useCardLabels } from "@/hooks/use-card-labels";
import { useCardActions } from "@/hooks/use-card-actions";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import { stroke16 } from "@/lib/icon-stroke";
import { useDismissable } from "@/lib/use-dismissable";

/**
 * The card menu — her A6, v4.11: **one menu, the same items on every card.**
 *
 * The question she answered was "what does the `⋯` open", and it had never been designed: her
 * ijkpunt draws four of them, her own `KaartKop` defaults `opties` to true, and none of her
 * buttons carries a handler — while R6 says a button with no handler is worse than no button.
 *
 * Her ruling, and the reasoning is the part worth keeping: **one direct action per card is worse
 * than a menu.** The same mark would then do something different on every card and the reader has
 * to guess which. With room at the top for one card-specific entry, the three cards that already
 * had an action keep it AND the mark means one thing everywhere.
 *
 *   1. (optional) the card's own action, first, under its own label
 *   2. Hide this card
 *   3. Customise cards…
 *
 * Hiding raises the undo bar (R14, widened to 18 actions in the same round), so the card that
 * disappears is one click from coming back — which is what makes a destructive-looking item in a
 * menu safe to offer without a dialog.
 */
function CardMenu({
  cardTitle,
  ownAction,
  onHide,
  onCustomise,
  className,
}: {
  cardTitle: string;
  /** The one card-specific entry, at the top. Omit and the menu has two items. */
  ownAction?: { label: string; onSelect: () => void; icon?: React.ReactNode };
  onHide: () => void;
  onCustomise: () => void;
  className?: string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Escape closes without choosing, and only if this menu is the thing in front.
  useDismissable({ open, onClose: () => setOpen(false), inside: [ref] });

  const items = [
    ...(ownAction
      ? [{ key: "own", label: ownAction.label, icon: ownAction.icon, run: ownAction.onSelect }]
      : []),
    {
      key: "hide",
      label: t("dashboard.customize.hideCard"),
      icon: <EyeOff size={13} strokeWidth={stroke16(1.3)} aria-hidden />,
      run: onHide,
    },
    {
      key: "customise",
      label: t("dashboard.customize.button"),
      icon: <SlidersHorizontal size={13} strokeWidth={stroke16(1.3)} aria-hidden />,
      run: onCustomise,
    },
  ];

  return (
    <div ref={ref} className={cn("relative", className)}>
      <CardMenuButton
        cardTitle={cardTitle}
        label={t("common.moreOptions")}
        active={open}
        onClick={() => setOpen((v) => !v)}
      />
      {open && (
        <div
          role="menu"
          /* An overlay, so it lifts off the card rather than pushing it — R10: a card may not
             resize because a menu opened on it. */
          /* Her one sanctioned two-kinds-at-once: `beweging.md` gives the card menu "opacity +
             4px omhoog" and names both. In on --t-vlak; out is 180ms, which is the same
             number x 0,6 arrives at. */
          className="absolute right-0 top-[calc(100%+6px)] z-30 min-w-[176px] animate-menu-in overflow-hidden rounded-[11px] border border-[color:rgb(var(--card-line))] bg-bg-overlay py-[5px] shadow-overlay"
        >
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                item.run();
              }}
              className="flex w-full items-center gap-[9px] px-[12px] py-[7px] text-left text-[13px] text-text-secondary transition-colors duration-[var(--t-vinger)] hover:bg-bg-tint hover:text-text-primary focus-visible:bg-bg-tint focus-visible:outline-none"
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * THE OWN-ACTION TABLE, AND IT IS CLOSED — `SPEC/kaartmenu.md`, 16 August.
 *
 * Her words: "Komt er een vierde bij, dan komt hij eerst hier te staan. Wie een actie in het menu
 * zet die niet in deze tabel staat, bouwt een ingang naar iets wat nog niet bestaat."
 *
 * Closed by TYPE and not by convention: `CardOwnAction` is `keyof typeof`, so a card that is not
 * in this object cannot be given one — `useCardOwnAction` will not type-check for it, and a
 * fourth entry has to be added here, where it is visible, before it can be used anywhere.
 *
 * TERUGKEREND IS DELIBERATELY ABSENT, and this is a finding rather than an omission. The table
 * names "Posten samenvoegen…" for it, but the build has no merge-recurring-items feature — there
 * is a design study for one and no code. Her own rule decides it: "De bovenste regel is er alleen
 * als de handeling AL BESTAAT. Een lege plek is beter dan een verzonnen ingang." So the row stays
 * empty until the handling exists, and putting it here would have built a door onto nothing.
 * Reported to her.
 */
const OWN_ACTION_LABEL = {
  /** Begrotingen → the budget-settings dialog the card already owns. */
  budget: "dashboard.cardMenu.setBudgets",
  /** Vermogen → the milestones dialog, which today is only reachable from inside its drawer. */
  net_worth: "dashboard.cardMenu.editMilestones",
} as const;

/**
 * The menu wired to the board — the form a card actually uses, and now the ONLY form.
 *
 * A card knows its own `CardId` through `CardIdProvider`, so it does not have to be told which
 * card it is in order to hide itself. That was the missing link the inventory recorded: the
 * mechanism to hide existed with exactly one caller, the customise modal, because no card could
 * name itself.
 *
 * `onOwnAction` is the HANDLER only; the label comes from the table above, keyed on the card's
 * own id. Splitting them is what makes the table closed — a card cannot name its own menu entry,
 * it can only supply the behaviour for an entry the table already sanctions. A card that is not
 * in the table gets a two-item menu no matter what it passes.
 */
export function BoardCardMenu({
  onOwnAction,
  ownActionIcon,
}: {
  onOwnAction?: () => void;
  ownActionIcon?: React.ReactNode;
}) {
  const id = useCardId();
  const labels = useCardLabels();
  const actions = useCardActions();
  const t = useT();
  // Off the board there is nothing to hide and no modal to open, so the mark does not appear —
  // R6 again: a button with no handler is worse than no button.
  if (!id || !actions) return null;
  /* THE TOP BAND CARRIES NO MENU, and the test lives HERE rather than in the five cards.
     Each of them omitting the mark would be five places to remember, and the sixth card to join
     that band would get one by default — which is the failure mode her "test on a class, not on
     names" is aimed at. One card asking "am I in the band" cannot drift from another. */
  if (isTopBand(id)) return null;
  const labelKey = (OWN_ACTION_LABEL as Record<string, string | undefined>)[id];
  return (
    <CardMenu
      cardTitle={labels[id] ?? ""}
      ownAction={
        labelKey && onOwnAction
          ? { label: t(labelKey), onSelect: onOwnAction, icon: ownActionIcon }
          : undefined
      }
      onHide={() => actions.hide(id)}
      onCustomise={actions.customise}
    />
  );
}
