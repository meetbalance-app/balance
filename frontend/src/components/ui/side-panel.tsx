"use client";

import { useCallback, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";
import { useOverlaySurfaceRef } from "@/components/ui/overlay-surface";
import { useFocusTrap } from "@/components/ui/use-focus-trap";
import { panelIn, panelUit, vlak } from "@/lib/motion";

/**
 * ONE anatomy for every right-hand panel — v3.5 besluiten §4, componenten §1.
 *
 * The four delivered panels had four different heads, three different footers (one with the
 * primary button on the LEFT), and save buttons that were sometimes in the footer and sometimes
 * halfway down a section. None of that is visible while you are looking at one panel; it only
 * shows when you put them side by side, which is what the delivery did.
 *
 *   HEAD   eyebrow? · title + answer? · exactly ONE action slot · close · meta?
 *   BODY   the only thing that scrolls. Blocks --sg 16px apart.
 *   FOOT   only when the panel EDITS. [delete] ←left · gap · [secondary] [primary] →right
 *
 * Measured against the delivered markup (light): 460px wide on --c-bg-base with no radius and a
 * 1px left border; head 15/18/14 and foot 12/18 on --c-bg-surface with a 1px --c-border; body
 * padding 16 and gap 16; title Newsreader 20px; close 27px round; primary 8/17 at 12px/600 on
 * --c-accent. The wide variant is 640px, for the one case with a three-column field grid.
 *
 * THE MOUNT TRAP (componenten §1, BOUWER §3). The panel is `height:100%` inside a flex column.
 * Every layer between the fixed-height container and the panel root has to pass that height on.
 * If one does not, `height:100%` falls back to content height, the body never gets a scroll
 * boundary, and the footer — the one place the primary action lives — is pushed off screen.
 * That is why the root here is `fixed inset-y-0` rather than `h-full`: there is no chain to get
 * wrong. Anything nested inside still has to keep `min-h-0` on the scroller, which it does.
 */

export interface SidePanelProps {
  open: boolean;
  onClose: () => void;
  /** 10.5px uppercase line above the title. Names the KIND of thing, never repeats the title. */
  eyebrow?: string;
  title: string;
  /**
   * The figure this panel is about, set beside the title at the same 20px in the serif. Only
   * for a panel whose subject IS an amount — a second figure in a head competes with the body.
   */
  answer?: React.ReactNode;
  /* "transfer" is the fourth tone because an internal transfer is not a loss — the money is
     still yours, it moved. The transaction TABLE already says so (`text-transfer`, a warm grey);
     the panel you reach by clicking that same row said "expense" in clay, so one amount had two
     meanings depending on where you read it. Her formatters.tsx carries the same three-plus-one
     split (`kleur?: 'auto' | 'inkt' | 'transfer'`). */
  answerTone?: "expense" | "income" | "neutral" | "transfer";
  /**
   * The head's ONE action slot, beside the close button. One, deliberately: the same rule the
   * dashboard's card head follows, so the eye can skip the row.
   */
  action?: React.ReactNode;
  /** One line under the head — the consequence, the period, the cadence. Never a figure. */
  meta?: React.ReactNode;
  /** 640px instead of 460px. For a three-column field grid, which does not fit 460. */
  wide?: boolean;
  /** Present only when the panel EDITS. Reading panels have no footer. */
  footer?: React.ReactNode;
  /**
   * What could not be saved, shown ABOVE the buttons after an attempt — `PanelAttemptSummary`.
   *
   * Above, and her correction is worth keeping in one line: you read downward toward the button
   * and press it, so a message placed under that button stands behind your own hand and arrives
   * after the decision. We had it below on the reasoning that a strip appearing after an attempt
   * must not push the button out from under the cursor — but the strip only ever appears when
   * the press did NOT go through, so there is no second press to protect.
   *
   * Her rule is that Save is never disabled: do it, or say what is in the way. A grey button that
   * does not say why is more hostile than one that tells you and puts the cursor there. This is
   * the half that makes the other half possible.
   */
  summary?: React.ReactNode;
  children: React.ReactNode;
  /** Closing while a save is in flight would lose the write. */
  closeDisabled?: boolean;
  /**
   * Does a click beside the panel close it? Default yes.
   *
   * The house rule, per the owner's ruling of 16 August 2026, is decided by what the surface HOLDS
   * and not by what has been typed into it so far: a surface with a form or a selection closes only
   * through Cancel or the cross, and a surface you are only reading closes when you click beside
   * it. Runtime "is it dirty yet" was considered and rejected — the same dialog behaving differently
   * depending on what you typed is a rule nobody can learn.
   *
   * Escape is NOT governed by this. It always closes; see the key handler below.
   */
  closeOnOutside?: boolean;
  className?: string;
}

export function SidePanel({
  open,
  onClose,
  eyebrow,
  title,
  answer,
  answerTone = "expense",
  action,
  meta,
  wide,
  footer,
  summary,
  children,
  closeDisabled,
  closeOnOutside = true,
  className,
}: SidePanelProps) {
  const t = useT();
  const panelRef = useRef<HTMLElement>(null);
  // The panel a confirmation belongs on while this one is open — see overlay-surface.ts.
  const surface = useOverlaySurfaceRef<HTMLElement>();
  /* `useCallback`, not an inline arrow: an inline ref callback is a NEW function every render, so
     React detaches the old one with `null` and attaches the new one on every pass. */
  const setPanel = useCallback(
    (el: HTMLElement | null) => {
      panelRef.current = el;
      surface.ref(el);
    },
    [surface],
  );

  /* IT SAID `aria-modal="true"` AND MEANT NONE OF IT. `panelRef` was assigned and then never read:
     no focus trap, no initial focus, no restore — so Tab walked straight out of an open panel into
     the page behind it, which for a screen reader is the opposite of what the attribute promises.
     Five panels ran on this, one of them the change-password panel. */
  useFocusTrap({ ref: panelRef, active: open, isTopmost: surface.isTopmost });

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Only the overlay in front answers — a confirm dialog opened from in here is on top of us.
      if (!surface.isTopmost()) return;
      if (closeDisabled) return;
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose, closeDisabled, surface]);

  if (typeof document === "undefined") return null;

  return createPortal(
    <AnimatePresence>
      {open && (
        <>
          {/* A panel DIMS the page, a popover does not (besluiten §3): it takes the page over,
              and you have to deal with it before you can carry on. Blur 7px, her value. */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={vlak}
            className="fixed inset-0 z-[var(--z-panel)] bg-[color:var(--scrim)]"
            style={{ backdropFilter: "blur(7px)", WebkitBackdropFilter: "blur(7px)" }}
            /* `onPointerDown` with a target check, not `onClick`: a click is dispatched on the
               nearest common ancestor of press and release, so a text selection that STARTS in the
               panel and ends over the scrim dispatches its click on the scrim and closed the panel
               under the reader's own drag. Pressing down on the scrim itself is unambiguous. */
            onPointerDown={
              closeOnOutside && !closeDisabled
                ? (event) => {
                    if (event.target === event.currentTarget) onClose();
                  }
                : undefined
            }
          />

          <motion.aside
            ref={setPanel}
            role="dialog"
            aria-modal="true"
            aria-label={title}
            // The fallback target for the trap: a panel whose body is still loading has nothing
            // else to hold the focus, and focus outside a modal is the bug this is fixing.
            tabIndex={-1}
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%", transition: panelUit }}
            transition={panelIn}
            className={cn(
              "fixed inset-y-0 right-0 z-[var(--z-panel-raised)] flex w-full flex-col border-l border-border bg-bg-base shadow-panel",
              wide ? "sm:w-[640px]" : "sm:w-[460px]",
              className,
            )}
          >
            {/* A real <header>, and therefore `select-text`: the global chrome rule marks
                header/button/nav non-selectable, and the amount lives in here. Losing the ability
                to copy the figure out of a money panel is not a detail. */}
            <header className="flex flex-none select-text flex-col gap-[4px] border-b border-border bg-bg-surface px-[18px] pb-[14px] pt-[max(env(safe-area-inset-top),15px)]">
              {eyebrow && <span className="label-micro">{eyebrow}</span>}
              <div className="flex items-center gap-3">
                {/* 20px, hers. Measured on seven of her eight off-dashboard surfaces — every panel head, the
                  modal and the period picker sit at 20px where ours sat at 23. The tracking
                  followed automatically: both are --num-tracking at -0.01em, so ours only read as
                  -0.23px because the size was three pixels larger. One value, fourteen findings. */}
                <h2 className="min-w-0 flex-1 truncate font-serif text-[19px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
                  {title}
                </h2>
                {answer != null && (
                  <span
                    className={cn(
                      // Her panel ANSWER matches its title at 20px, on the same head row.
                      "num tabular flex-none text-[19px] leading-[1.2]",
                      answerTone === "expense"
                        ? "text-expense"
                        : answerTone === "income"
                          ? "text-income"
                          : answerTone === "transfer"
                            ? "text-transfer"
                            : "text-text-primary",
                    )}
                  >
                    {answer}
                  </span>
                )}
                {action}
                <button
                  type="button"
                  onClick={onClose}
                  disabled={closeDisabled}
                  title={t("common.close")}
                  aria-label={t("common.close")}
                  className="grid h-[27px] w-[27px] flex-none place-items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))] disabled:opacity-[var(--disabled-opacity)]"
                >
                  <X size={13} strokeWidth={stroke16(1.3)} />
                </button>
              </div>
              {meta && (
                <p className="truncate text-[11.5px] leading-[1.5] text-text-secondary">{meta}</p>
              )}
            </header>

            {/* The only scroller. `min-h-0` is what gives it a boundary inside the flex column;
                without it the body grows and takes the footer with it.

                `[&>*]:shrink-0` is the other half of that, and it is not decorative. A flex
                column with a definite height shrinks its children to fit rather than letting
                them overflow, so a block whose content exceeds the remaining room collapses
                instead of extending the scroll. Measured: the accounts panel's "add account"
                form rendered at 427x417 inside a wrapper the flex had squashed to 427x0 — the
                form was in the DOM, complete, and 0px tall. All you saw was the gap appear. */}
            <div className="flex min-h-0 flex-1 flex-col gap-[16px] overflow-y-auto overscroll-contain p-[16px] [&>*]:shrink-0">
              {children}
            </div>

            {(footer || summary) && (
              /* TWO ROWS, not one. Her `paneel.bijPoging` puts the summary of what failed UNDER
                 the buttons — under, because it appears only after an attempt, and above it would
                 push the button out from under the cursor that just pressed it (R10). The footer
                 was a single flex ROW and the last child of the panel, so there was nowhere for
                 that strip to go and no panel could say why it was refusing. */
              <div className="flex flex-none flex-col gap-[10px] border-t border-border bg-bg-surface px-[18px] py-[12px] pb-[max(env(safe-area-inset-bottom),12px)]">
                {summary}
                <div className="flex items-center gap-2">{footer}</div>
              </div>
            )}
          </motion.aside>
        </>
      )}
    </AnimatePresence>,
    document.body,
  );
}

/**
 * A block in the panel body: --c-bg-surface, --card-line, radius --r, padding 15/16.
 *
 * `label` is the micro-label that heads it; `action` is the block's own single control, which
 * is NOT a save — a panel with a footer saves in the footer and nowhere else (besluiten §4).
 */
export function PanelSection({
  label,
  action,
  children,
  className,
  plain,
}: {
  label?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /**
   * A SECTION THAT HOLDS CARDS IS NOT ITSELF A CARD — her ruling of 11 August: label and cards, no
   * border and no second ground.
   *
   * It was measured into existence. The account name truncated inside its own card, and the cause
   * was not the name, the caption or the panel: the cards sat in a section that was a card, so the
   * panel padded 16 and the section padded 16 again and 32px went to nothing. Two borders around
   * each other, and the card 393 wide where the panel had 427 to give — enough, exactly, for the
   * name to stand whole.
   *
   * A section that holds a TABLE keeps its chrome: there the ground and the border are what make
   * it a surface. This variant is for the ones whose children already are surfaces.
   */
  plain?: boolean;
}) {
  return (
    <section
      className={cn(
        "flex flex-col gap-[14px]",
        /* 15 vertical, 16 horizontal — her matentabel for the panel, which is the checklist for
          this work and disagrees with the 16-all-round that stood here. Seven of these stack in
          one panel, so two pixels a card is fourteen pixels of scroll. */
        !plain &&
          "rounded-card border border-border-card bg-[color:rgb(var(--c-card-bg))] px-[16px] py-[15px]",
        className,
      )}
    >
      {(label || action) && (
        <div className="flex items-center justify-between gap-3">
          {label && <span className="label-micro">{label}</span>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

/**
 * The body's first block when the panel has a total: icon tile, micro-label, the 30px answer,
 * and ONE reading line. Same answer size as a dashboard card, on --c-bg-elevated with no border.
 */
export function PanelSummary({
  icon,
  label,
  value,
  note,
}: {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  note?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-[7px] rounded-card bg-bg-elevated px-[18px] py-[16px]">
      <div className="flex items-center gap-[9px]">
        <span className="grid h-[27px] w-[27px] flex-none place-items-center rounded-pill bg-bg-surface text-text-secondary">
          {icon}
        </span>
        <span className="label-micro">{label}</span>
      </div>
      <span className="num tabular text-[30px] leading-none text-text-primary">{value}</span>
      {note && <span className="text-[11.5px] leading-[1.5] text-text-secondary">{note}</span>}
    </div>
  );
}

/**
 * The footer's three slots, in her order: destructive left, gap, secondary, primary right.
 *
 * A component rather than a convention, because "the primary button stands right" is exactly the
 * kind of rule that holds in three panels and quietly breaks in the fourth.
 */
export function PanelFooter({
  destructive,
  secondary,
  primary,
}: {
  destructive?: React.ReactNode;
  secondary?: React.ReactNode;
  primary: React.ReactNode;
}) {
  return (
    <>
      {destructive}
      <span className="flex-1" />
      {secondary}
      {primary}
    </>
  );
}

/**
 * The strip her `paneel.bijPoging` puts under the buttons — one line saying how many fields
 * cannot be saved, then those fields' own sentences.
 *
 * `--c-danger` and not bronze: bronze is for a card the world would not answer, and this is the
 * user's own input. `role="alert"` so it is spoken when it appears, and it appears only after an
 * attempt — never while someone is still typing, which is the same "slow to arrive" rule the
 * field itself follows.
 */
export function PanelAttemptSummary({ failures }: { failures: string[] }) {
  if (failures.length === 0) return null;
  return (
    <div
      role="alert"
      className="rounded-[9px] bg-danger-soft px-[11px] py-[8px] text-[11.5px] leading-[1.5] text-danger"
    >
      <ul className="flex flex-col gap-[2px]">
        {failures.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}

const BUTTON_BASE =
  "inline-flex items-center gap-[7px] rounded-full font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))] disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed";

/** Primary: 8/17, 12px/600, --c-accent + --on-accent. */
export function PanelPrimaryButton({
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        BUTTON_BASE,
        // 12px, hers: her panel's primary action is a step up from body text, not level with it.
        "bg-accent px-[17px] py-[8px] text-[11.5px] font-semibold text-on-accent hover:brightness-110",
        className,
      )}
    />
  );
}

/** Secondary: 8/16, 12px/500, on --ctl-bg with the control hairline. */
export function PanelSecondaryButton({
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        BUTTON_BASE,
        "border border-[color:var(--ctl-line)] bg-ctl-bg px-[16px] py-[8px] text-[11.5px] text-text-secondary hover:bg-ctl-bg-hover hover:text-text-primary",
        className,
      )}
    />
  );
}

/** Destructive: 8/14, the clay ink on no ground until hover. Never a fill in a footer. */
export function PanelDestructiveButton({
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        BUTTON_BASE,
        "border border-transparent px-[14px] py-[8px] text-[11.5px] text-expense hover:bg-expense-soft",
        className,
      )}
    />
  );
}
