"use client";

import { useCallback, useMemo, useState } from "react";

import { useT } from "@/lib/i18n/context";

/**
 * Choosing several rows and doing one thing to all of them — written once, for the two lists that
 * need it.
 *
 * WHY IT IS SHARED RATHER THAN WRITTEN TWICE. The owner asked for bulk delete on the archive
 * (2 September, item 7) and, in the same message, for the shelf to stop holding reports he never
 * meant to keep — which is the same gesture on a different list. Two implementations of "tick some
 * rows and press delete" is exactly the "twee manieren om hetzelfde te zeggen" his second rule
 * forbids, and it is how two lists come to disagree about what shift-click does.
 *
 * IT IS OFF UNTIL IT IS ASKED FOR. A checkbox in front of every row all the time turns a list you
 * READ into a form you FILL IN, and the shelf's whole job is reading. `Selecteren` turns it on,
 * `Klaar` turns it off, and while it is off the list is exactly what it was.
 */
export function useBulkSelection<T extends string>(ids: readonly T[]) {
  const [active, setActive] = useState(false);
  const [chosen, setChosen] = useState<Set<T>>(() => new Set());

  /* A ROW THAT LEAVES THE LIST LEAVES THE SELECTION. Without this, deleting four of five rows
     leaves four ids selected that no longer exist, and the count above the list says 4 over a list
     of one — the same class of lie as a page indicator driven by hover. */
  const present = useMemo(() => new Set(ids), [ids]);
  const selected = useMemo(
    () => new Set([...chosen].filter((id) => present.has(id))),
    [chosen, present],
  );

  const toggle = useCallback((id: T) => {
    setChosen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const clear = useCallback(() => setChosen(new Set()), []);

  const stop = useCallback(() => {
    setActive(false);
    setChosen(new Set());
  }, []);

  const all = useCallback(() => setChosen(new Set(ids)), [ids]);

  return { active, setActive, selected, toggle, clear, stop, all };
}

/**
 * The line above a selectable list: what is chosen, and the one thing you can do to it.
 *
 * NOT A FLOATING BAR. It stands in the list's own flow, above the rows, so it pushes nothing over
 * the paper and needs no z-index — and on the shelf, which is a 272px rail, a floating bar would
 * have nowhere to float that is not the report.
 */
export function BulkSelectBar({
  active,
  count,
  total,
  onStart,
  onStop,
  onAll,
  onDelete,
  busy,
}: {
  active: boolean;
  count: number;
  total: number;
  onStart: () => void;
  onStop: () => void;
  onAll: () => void;
  onDelete: () => void;
  busy?: boolean;
}) {
  const t = useT();

  if (!active) {
    return (
      <button
        type="button"
        data-bulk-start
        onClick={onStart}
        disabled={total === 0}
        className="text-[10.5px] text-text-muted underline decoration-text-muted/40 underline-offset-2 hover:text-text-primary disabled:no-underline disabled:opacity-40"
      >
        {t("reports.builderUi.bulk.start")}
      </button>
    );
  }

  return (
    /* FULL WIDTH so `Klaar` can sit at the far end of the line rather than against the button
       before it — the bar is the whole line while a selection is running. */
    <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px]">
      <span data-bulk-count className="text-text-secondary">
        {t("reports.builderUi.bulk.chosen", { count })}
      </span>
      <button
        type="button"
        data-bulk-all
        onClick={onAll}
        className="text-text-muted underline decoration-text-muted/40 underline-offset-2 hover:text-text-primary"
      >
        {t("reports.builderUi.bulk.all")}
      </button>
      <button
        type="button"
        data-bulk-delete
        onClick={onDelete}
        disabled={count === 0 || busy}
        className="text-expense underline decoration-expense/40 underline-offset-2 hover:decoration-expense disabled:no-underline disabled:opacity-40"
      >
        {t("common.delete")}
      </button>
      <button
        type="button"
        data-bulk-stop
        onClick={onStop}
        className="ml-auto text-text-muted underline decoration-text-muted/40 underline-offset-2 hover:text-text-primary"
      >
        {t("reports.builderUi.bulk.done")}
      </button>
    </div>
  );
}

/** The tick in front of a row while a selection is running. Nothing at all while it is not. */
export function BulkTick({
  on,
  onToggle,
  label,
}: {
  on: boolean;
  onToggle: () => void;
  label: string;
}) {
  return (
    <input
      type="checkbox"
      checked={on}
      onChange={onToggle}
      aria-label={label}
      onClick={(event) => event.stopPropagation()}
      className="h-3.5 w-3.5 flex-none cursor-pointer accent-[rgb(var(--c-accent))]"
    />
  );
}
