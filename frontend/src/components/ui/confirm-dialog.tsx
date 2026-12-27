"use client";

import { createContext, useCallback, useContext, useRef, useState } from "react";
import { DialogShell, DialogHead, DialogBody, DialogFoot } from "./dialog-shell";
import { useT } from "@/lib/i18n/context";

export interface ConfirmOptions {
  title: string;
  /** The sentence under the title. Red when `tone` is "danger" — see the note below. Beside a
   *  `detail` without that tone it is the same line above the foot in the quiet ink.
   *  A node rather than a string so the counted clause can carry her bold. */
  message?: React.ReactNode;
  /** A neutral lead sentence ABOVE the message's line: what this is, before what it costs. */
  detail?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** "danger" means something really disappears — it turns the message into the red line. */
  tone?: "default" | "danger";
}

type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<ConfirmFn>(() => Promise.resolve(false));

/** Promise-based confirmation — drop-in replacement for window.confirm() that renders
 *  a design-language modal instead of a native browser popup. */
export function useConfirm(): ConfirmFn {
  return useContext(ConfirmContext);
}

/**
 * Her confirmation dialog. It was the one surface in the whole handoff with complete rules and no
 * drawing, and this is the drawing arriving: 420 wide, radius 16, the overlay ground under the
 * overlay shadow, head 20/22/0, body 12/22/0, foot 20/22/20 with a 9px gap. All eight of those
 * live on DialogShell now, so nothing in this file sets a width, a ground or a padding.
 *
 * THREE THINGS IT DOES DIFFERENTLY FROM WHAT WE HAD, each one hers:
 *
 * The primary button is INK, not red. Ours was the only hue-filled control in the product — an
 * exception granted in v4.0 on the argument that an irreversible delete earns one. She has now
 * withdrawn it, and her reason is better than the one she accepted: the danger belongs in what the
 * button SAYS, not in what it is painted. "Rekening verwijderen · 1.482 transacties" warns harder
 * than any fill, and it warns to someone who cannot see the fill at all.
 *
 * Red moves to a LINE above the foot, and only when something actually disappears. That is what
 * `tone: "danger"` now means, and it is why the message itself is the red line rather than a
 * second sentence beside it: at all fourteen call sites the message already IS "…will be removed.
 * This cannot be undone." A dialog that takes away access but no data — disconnecting a bank —
 * gets no red at all, because red that is always there has stopped being a warning.
 *
 * BOTH SENTENCES SIT ON 11.5, not 13. Her 12px is off the eight-rung ladder and G3 sends every
 * off-ladder size to the NEAREST rung: 12 is half a pixel from 11.5 and a full pixel from 13.
 * This file had 13 because the account dialog built earlier had read her 12 and her 12.5 as one
 * habit and sent both up — so the same 12 of hers landed on two different rungs in two dialogs,
 * which is the drift the ladder exists to stop, at half the size of the drift it usually catches.
 *
 * There is no close cross. Two ways to the same "no" is one too many, and Cancel says it in a
 * word. Focus lands on Cancel: it is the first focusable thing in the panel, which is the shell's
 * rule already, and it is the safe outcome — the right default for a dialog that opened by itself.
 */
export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const t = useT();
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<((value: boolean) => void) | null>(null);

  const confirm = useCallback<ConfirmFn>((opts) => {
    setOptions(opts);
    return new Promise<boolean>((resolve) => {
      resolver.current = resolve;
    });
  }, []);

  const settle = useCallback((result: boolean) => {
    resolver.current?.(result);
    resolver.current = null;
    setOptions(null);
  }, []);

  const danger = options?.tone === "danger";
  const lead = options?.detail ?? (danger ? undefined : options?.message);
  /* A message beside a lead keeps its line without the danger tone too: the archive dialog's
     balance line (#1257) was passed this way and dropped, on Settings and on the board (#2058). */
  const line = danger || options?.detail !== undefined ? options?.message : undefined;

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {options && (
        <DialogShell onClose={() => settle(false)} ariaLabel={options.title} size="confirm">
          <DialogHead className="flex flex-col gap-1.5">
            <h2 className="font-serif text-xl leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
              {options.title}
            </h2>
            {lead && <p className="text-xs leading-[1.55] text-text-secondary">{lead}</p>}
          </DialogHead>
          {line && (
            <DialogBody>
              <p
                className={`text-xs leading-[1.5] ${danger ? "text-[rgb(var(--c-danger-text))]" : "text-text-secondary"}`}
              >
                {line}
              </p>
            </DialogBody>
          )}
          <DialogFoot>
            <button type="button" onClick={() => settle(false)} className="btn-ghost">
              {options.cancelLabel ?? t("common.cancel")}
            </button>
            <button type="button" onClick={() => settle(true)} className="btn-primary">
              {options.confirmLabel ?? t("common.delete")}
            </button>
          </DialogFoot>
        </DialogShell>
      )}
    </ConfirmContext.Provider>
  );
}
