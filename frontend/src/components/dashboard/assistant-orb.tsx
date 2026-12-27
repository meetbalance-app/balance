"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { AnimatePresence } from "framer-motion";

import { useT } from "@/lib/i18n/context";
import {
  useDashboardInsights,
  useDashboardSummary,
  useSafeToSpend,
} from "@/hooks/queries/dashboard";
import { formatEur } from "@/lib/utils";

import { orbLevel } from "./month-room";
import { BalanceOrb, type OrbState } from "./orb/balance-orb";

// The chat panel is a heavy, recharts-bearing component that only mounts when
// the user opens the assistant. Lazy-load it so recharts + the panel code stay
// out of the dashboard's initial bundle.
const AssistantChatPanel = dynamic(
  () => import("./assistant-chat-panel").then((m) => m.AssistantChatPanel),
  { ssr: false },
);

/**
 * HER ORB, replacing the particle sphere — the owner's decision of 1 August 2026.
 *
 * The difference is not styling. Hers carries DATA: the gold standing in the bore is how much is
 * still safe to spend this month, and it moves only when that amount moves. What was here was a
 * sphere of ~1400 particles that said nothing — the same slot, a different object.
 *
 * WHAT THE LEVEL DIVIDES BY — settled by her, and it is not a seventh field.
 *
 *     level = safe_now / (safe_now + spent_this_month) x 100
 *
 * The denominator is the month's ROOM: what is still safe plus what has already gone. Both halves
 * are on the board already — safe-to-spend, and the month-to-date total Uitgavenpatroon sums — so
 * nothing new is stored and no history is needed.
 *
 * It reconstructs her own board exactly: 3.401,07 / (3.401,07 + 1.902) = 64, which is where her
 * orb stands. So this is the definition she was using and never wrote down.
 *
 * TWO EARLIER ATTEMPTS, both wrong and both instructive. The BUFFER gave 1.00 by construction —
 * safe = buffer minus bills, so with no bills due the fraction is full — and it barely moved,
 * because spending lowers both halves at once. MONTHLY_BURN moved correctly but measures a
 * different thing: a runway, "how many normal months can I still spend", which already has its
 * own place in the card's footer. This denominator is fixed for the month in the sense that
 * matters — every euro spent moves OUT of the numerator and stays IN the sum, so the gold sinks
 * by exactly what was spent.
 */
export function AssistantOrb() {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { data: sts } = useSafeToSpend();
  const { data: summary } = useDashboardSummary();
  const { data: insights } = useDashboardInsights();

  /* A METER MAY NOT REPORT A LEVEL IT CANNOT KNOW — her own words for this surface, and a
     withheld figure is the strongest case of it. `?? 0` would put the bore at zero, which is a
     MEASUREMENT ("you have spent your room") rather than an absence. So an unconvertible amount
     goes to `gedimd`, the state that already exists for exactly this. */
  const safe = sts?.safe_to_spend ?? null;
  const level = orbLevel(safe ?? 0, summary?.total_expenses_month ?? undefined);

  /* Her states, and only the ones this surface can actually be in. `denkt` belongs to the panel
     (it owns the request) and `gedimd` to whatever opens a scrim over the page; neither is
     reachable from here yet, so neither is faked — an orb that never thinks is honest, an orb
     that pretends to is not. */
  /* `gedimd` when there is nothing to stand on. Without it a fresh install — or simply the
     moment before the two queries land — drew gold at whatever `room > 0 ? … : 0` produced, which
     is a meter reporting a level it cannot know. Her state exists for exactly this and the CSS
     branch was already there. */
  /**
   * Her rule, in her words: "HEBBEN WE EEN ANTWOORD IS NIET HEBBEN WE EEN GETAL."
   *
   * This tested whether the two responses had arrived. A backend that answers correctly with two
   * zeroes — a fresh install, an account with nothing on it yet — passed that test, so the orb
   * went to `rest` and `balance-orb.tsx` clamped its level up to `MIN_LEVEL 6`: gold in a bore
   * that measured nothing. Her cell is about the VALUES: `gedimd` when both amounts are zero.
   *
   * The other half of her cell, and the reason this is not simply `safe === 0`: a `veilig_nu` of
   * zero or below WITH spending is a measurement — level 0, not dimmed. The reader has spent
   * their room; that is a fact about their month and the orb must show it.
   *
   * Tolerance, not `=== 0`: amounts are Float by design (ADR-0003) and an exact comparison on a
   * money path is the thing that rule exists to prevent.
   */
  const spent = summary?.total_expenses_month;
  const nothingMeasured =
    !sts ||
    !summary ||
    // Withheld, not zero: neither figure can be converted, so there is no level to show.
    safe === null ||
    spent == null ||
    (Math.abs(safe) < 0.005 && Math.abs(spent) < 0.005);
  const noData = nothingMeasured;
  const state: OrbState = noData ? "gedimd" : (insights?.length ?? 0) > 0 ? "inzicht" : "rust";

  return (
    <>
      <AnimatePresence>
        {open && <AssistantChatPanel key="panel" onClose={() => setOpen(false)} />}
      </AnimatePresence>

      {!open && (
        <div className="fixed right-5 bottom-[calc(env(safe-area-inset-bottom,0px)+9rem)] z-30 sm:bottom-6 sm:right-14">
          <BalanceOrb
            level={level}
            state={state}
            expanded={open}
            label={t("assistant.orbLabel", { amount: formatEur(safe, "sum") })}
            onClick={() => setOpen(true)}
          />
        </div>
      )}
    </>
  );
}
