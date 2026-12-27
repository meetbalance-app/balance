"use client";

import { useCallback, useMemo, useState } from "react";

/**
 * A row you just added stays at the TOP of its list until you leave the page.
 *
 * THE OWNER, 18 SEPTEMBER 2026: *"die plaatsen het nieuwe item ONDER de al bestaande. dat is
 * bijzonder onhandig. dat moet gewoon bovenin komen."* — on Investments, Assets & liabilities and
 * Crypto wallets, all three.
 *
 * WHY IT IS NOT AN `ORDER BY` CHANGE, which is what the three endpoints look like they are asking
 * for. Two of them sort by `current_value DESC` (`investments.py`, `assets.py`) and the third by
 * `created_at` ascending (`crypto.py`); nothing between the query and the screen re-sorts, so the
 * bottom is exactly where a brand-new row belongs under each of those rules — it has no value yet,
 * and it is the newest. Flipping any of them to newest-first would answer the complaint by
 * throwing away the reading order the list has the rest of the time: largest holding first is
 * useful every day, and "the one I just typed" is useful for about a minute. The owner was asked
 * which he meant and chose the minute: the just-added row is hoisted, the order underneath it is
 * untouched, and one reload puts everything back where the backend says it goes.
 *
 * The designer's 34 panels never state a rule for list order or for where a new item lands, so
 * this is the owner's ruling and not hers — it is in the letter to her as such.
 *
 * `Array.prototype.sort` is stable, so everything that is not fresh keeps the server's order
 * exactly; only the remembered ids move, newest first among themselves.
 */
export function useNewFirst<T extends { id: string }>(list: T[]) {
  const [fresh, setFresh] = useState<string[]>([]);

  const remember = useCallback((id: string | undefined) => {
    if (!id) return;
    setFresh((ids) => (ids.includes(id) ? ids : [id, ...ids]));
  }, []);

  const ordered = useMemo(() => {
    if (fresh.length === 0) return list;
    const rank = new Map(fresh.map((id, index) => [id, index]));
    const at = (item: T) => rank.get(item.id) ?? Number.MAX_SAFE_INTEGER;
    return [...list].sort((a, b) => at(a) - at(b));
  }, [list, fresh]);

  return { list: ordered, remember };
}
