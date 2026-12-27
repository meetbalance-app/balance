"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import { useT } from "@/lib/i18n/context";
import { DialogPortalContainerContext } from "@/components/ui/dialog-portal-context";
import { useOverlaySurfaceRef } from "@/components/ui/overlay-surface";
import { useFocusTrap } from "@/components/ui/use-focus-trap";

/**
 * The shell's own width. A dialog that needs a different one gets a NAME here — never a class
 * passed in from the call site.
 *
 * The seven callers used to carry seven widths between them (26rem, 404, max-w-md, max-w-xl, 480,
 * 760, 1080), four grounds, two radii and four shadows, because the shell had behaviour but no
 * appearance. Every new dialog was therefore an eighth width waiting to happen. `confirm` is the
 * designer's 420; the other three are the sizes this app actually needed, rounded onto it.
 *
 * `review` is her 596, and it arrived WITH the header that has to fit in it rather than before it.
 * A width is downstream of what the row carries: ours held a count the rows already answer, and
 * with that off the header is one element shorter than the arrangement that collided. A name
 * without its shape is how the next stray width gets in.
 *
 * Measured at 596 over 22 groups: no row overflows, and 10 counterparty names truncate — the
 * longest by 76px. So 596 is a width that FITS, not one that shows everything; 672 would be the
 * second. The 92px that made the difference came from her two button labels, not from the panel.
 */
type DialogSize = "confirm" | "form" | "review" | "wide" | "cards" | "broad";

const SIZE_CLASS: Record<DialogSize, string> = {
  confirm: "sm:w-[420px]",
  form: "sm:w-[480px]",
  // Her review dialog, and it arrives with the header that has to fit in it.
  review: "sm:w-[596px]",
  wide: "sm:w-[760px]",
  // Her cards modal, and her own number: 55% of a 1300px canvas.
  cards: "sm:w-[720px]",
  broad: "sm:w-[min(96vw,1080px)]",
};

interface DialogShellProps {
  onClose: () => void;
  children: React.ReactNode;
  ariaLabel?: string;
  labelledById?: string;
  size?: DialogSize;
  closeOnBackdrop?: boolean;
  /** Test seam only — the shell owns every visual property a dialog has. */
  panelClassName?: string;
}

export function DialogShell({
  onClose,
  children,
  ariaLabel,
  labelledById,
  size = "confirm",
  closeOnBackdrop = true,
  panelClassName,
}: DialogShellProps) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  // Expose the panel element so popovers inside the dialog (e.g. the category Select) can portal
  // their content into it instead of document.body — see DialogPortalContainerContext.
  const [panelEl, setPanelEl] = useState<HTMLDivElement | null>(null);
  // The panel a confirmation belongs on while this dialog is open — see overlay-surface.ts.
  const surface = useOverlaySurfaceRef<HTMLDivElement>();
  const setPanel = useCallback(
    (el: HTMLDivElement | null) => {
      panelRef.current = el;
      setPanelEl(el);
      surface.ref(el);
    },
    [surface],
  );
  const t = useT();

  const canRender = typeof document !== "undefined";

  const ariaProps = useMemo(() => {
    if (labelledById) {
      return { "aria-labelledby": labelledById };
    }
    return { "aria-label": ariaLabel ?? "Dialog" };
  }, [ariaLabel, labelledById]);

  // Initial focus, focus restore and the Tab cycle — shared with the other two shells.
  useFocusTrap({ ref: panelRef, active: true, isTopmost: surface.isTopmost });

  useBodyScrollLock(true);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!panelRef.current) {
        return;
      }

      /* ONLY THE OVERLAY IN FRONT ANSWERS. Every dismiss handler in this app listened on
         `document` with no notion of depth, so a confirm dialog opened from inside a panel took
         BOTH down on one press — and this shell's Tab-trap fought the trap underneath it for the
         focus. `useConfirm()` is called from four overlays, so that was not a corner case. */
      if (!surface.isTopmost()) {
        return;
      }

      /* ESCAPE ALWAYS CLOSES, including a dialog that refuses a click beside it. A key is a
         deliberate act where a stray click is not, and a modal with no keyboard way out strands a
         reader who cannot reach the Cancel button — WAI-ARIA requires the escape. `closeOnBackdrop`
         governs the POINTER only. */
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose, surface]);

  if (!canRender) {
    return null;
  }

  return createPortal(
    <div
      ref={overlayRef}
      /* HOW A DIALOG ARRIVES, and it is one behaviour for all of them (her v4.28). Scrim and
         panel fade up TOGETHER over 120ms and nothing moves: a dialog does not come from
         somewhere, it interrupts, and a movement would promise an origin it does not have —
         while making the first frames a window in which you can click a button that is still
         sliding. The fade sits on the overlay, so the panel inside it comes up with it rather
         than on its own timeline. Closing is 0ms: the component unmounts, there is no exit
         animation, and whoever says no does not wait for one. `motion-safe:` is the whole of the
         reduced-motion rule — with the preference set there is no fade at all. */
      className="fixed inset-0 z-[var(--z-overlay)] flex items-end justify-center bg-[color:var(--scrim)] px-0 pt-[max(env(safe-area-inset-top),1rem)] pb-[env(safe-area-inset-bottom)] motion-safe:animate-dialog-in sm:items-center sm:p-4"
      style={{ backdropFilter: "blur(8px)", WebkitBackdropFilter: "blur(8px)" }}
      onMouseDown={(event) => {
        if (!closeOnBackdrop) {
          return;
        }
        if (event.target === overlayRef.current) {
          onClose();
        }
      }}
    >
      <div
        ref={setPanel}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        {...ariaProps}
        className={cn(
          // `flex flex-col` so a dialog that wants a fixed head and foot around a scrolling body
          // can say so with `flex-1 min-h-0 overflow-y-auto` on the body and nothing else.
          "outline-none flex w-full max-h-[calc(100dvh-2rem)] flex-col overflow-y-auto sm:max-h-[calc(100dvh-3rem)]",
          // The shell's own appearance — her eight values, in one place. A dialog FLOATS, so its
          // ground is the overlay ground and its shadow the overlay shadow; the two always come
          // from the same set (R26). `op-overlay` is the dark-theme correction that goes with it.
          "op-overlay border border-border bg-bg-overlay shadow-overlay rounded-card",
          SIZE_CLASS[size],
          "sm:max-w-[calc(100vw-3rem)]",
          // Mobile: present as a bottom sheet (flush, rounded top only, slides up).
          // These max-sm overrides win over per-dialog rounding/width via media query.
          "max-sm:w-full max-sm:rounded-b-none max-sm:rounded-t-2xl max-sm:animate-sheet-up",
          panelClassName,
        )}
      >
        {/* Mobile-only drag grabber affordance — signals the bottom sheet is dismissable.
            tabIndex=-1 / aria-hidden keep it out of the focus trap (it's a redundant
            pointer affordance; Escape, backdrop and the bottom Close already dismiss). */}
        <button
          type="button"
          tabIndex={-1}
          aria-hidden="true"
          onClick={onClose}
          className="sticky top-0 z-10 hidden w-full justify-center bg-transparent pt-2 pb-1 max-sm:flex"
        >
          <span className="h-1.5 w-10 rounded-full bg-border-strong/70" />
        </button>
        <DialogPortalContainerContext.Provider value={panelEl}>
          {children}
        </DialogPortalContainerContext.Provider>
        {/* Mobile-only reachable close affordance at the bottom of the sheet.
            tabIndex=-1 keeps the existing focus trap (which cycles the dialog's own
            content) intact while remaining a large, one-handed tap target. */}
        <div className="hidden px-4 pb-[max(env(safe-area-inset-bottom),1rem)] pt-1 max-sm:block">
          <button
            type="button"
            tabIndex={-1}
            onClick={onClose}
            className="btn-ghost w-full justify-center"
          >
            {t("common.close")}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/* ── The three paddings, which are the shell's too ────────────────────────────────────────────
 *
 * Head `20 22 0`, body `12 22 0`, foot `20 22 20` with a 9px gap. They are hers, and they are on
 * the shell rather than in the call sites for the same reason the width is: p-3 / p-4 / p-5 / p-6
 * across seven dialogs is four answers to one question.
 *
 * The foot is: space, secondary, primary right. A panel foot puts "delete" on the left; a dialog
 * foot has no left slot, because on the one dialog that deletes, the deleting IS the dialog. */

export function DialogHead({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return <div className={cn("px-[22px] pt-[20px]", className)}>{children}</div>;
}

export function DialogBody({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return <div className={cn("px-[22px] pt-[12px]", className)}>{children}</div>;
}

export function DialogFoot({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    /* IT WRAPS, and that is a guard rather than a shape. Her primary carries the action AND the
       count -- "Account ontkoppelen · 4288 transacties" -- and at her 420 that button plus
       Annuleren plus the 9px gap comes to 395 against 374 of room. Without a wrap the two run
       straight through the 22px side padding and out to the panel edge, which is what they were
       doing on today's data. A count with two more digits makes it worse, never better. */
    <div
      className={cn(
        "flex flex-wrap items-center justify-end gap-[9px] px-[22px] pb-[20px] pt-[20px]",
        className,
      )}
    >
      {children}
    </div>
  );
}
