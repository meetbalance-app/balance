"use client";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";

/**
 * THE DIVISION BY KIND AS ONE BAR — her panel 35b of 19 September 2026, and the rule that made
 * her accept it after refusing it once: the bar tells the division, the groups only appear when
 * they group (more holdings than kinds), and one kind is no division at all.
 *
 * THE COLOUR IS THE ALLOCATION LADDER, not the categorical series: `--alloc-1` to `--alloc-4`
 * stand in tokens.css by name for Investments and rise in lightness, which is what a division
 * sorted by size does by itself. The four largest kinds take the four steps in order of amount.
 * A fifth kind takes `--c-neutral` and keeps its own name. From six kinds on, everything past
 * the fourth folds into one neutral segment "Overig" with the sum of those kinds — five neutral
 * segments cannot be told apart, and R2 in tokens.css says identity past four comes from the
 * name, not the tint.
 *
 * THE HAIRLINE ON EVERY SEGMENT AND EVERY SQUARE, hers: the lightest step does not reach the 3:1
 * floor and the hairline is prescribed for it. On the dark steps it is invisible and costs
 * nothing; keying it on the step would be a second rule for one line of CSS.
 *
 * The functions here know nothing about investments, assets or wallets — those three topics
 * have different kinds and the same rule (her step 4), so the rule lives once.
 *
 * WHAT IS OWED STANDS APART, her A12 of 5 October 2026: a debt read as one more thing owned, in the
 * same family between the assets. A caller that has debts names them, and they stand at the right
 * end, after the bar's gap, as ONE segment in clay (`--c-expense`, the tone a negative amount has
 * elsewhere) under the caller's word for them — two segments in one clay read as one, and the
 * list names the kinds. The ladder and the fold are the owned kinds' alone.
 */

export type AllocationTone = "alloc-1" | "alloc-2" | "alloc-3" | "alloc-4" | "neutral" | "owed";

export interface AllocationSegment {
  /** The kind this segment stands for, "rest" for the fold of everything past the fourth — not
   *  "other", which is a kind of its own on Investments — or "owed" for the debts together. */
  key: string;
  label: string;
  eur: number;
  /** Its part of the whole, 0–1. */
  share: number;
  tone: AllocationTone;
  /** True for the fold — the segment that is several kinds at once. */
  folded: boolean;
}

const STEPS: AllocationTone[] = ["alloc-1", "alloc-2", "alloc-3", "alloc-4"];

const TONE_CLASS: Record<AllocationTone, string> = {
  "alloc-1": "bg-alloc-1",
  "alloc-2": "bg-alloc-2",
  "alloc-3": "bg-alloc-3",
  "alloc-4": "bg-alloc-4",
  neutral: "bg-cat-neutral",
  owed: "bg-expense",
};

/** `inset 0 0 0 1px var(--ladder-hairline)` — hers, on segment and square alike. */
const HAIRLINE = { boxShadow: "inset 0 0 0 1px var(--ladder-hairline)" } as const;

/**
 * Fold a list into its segments: one per kind, largest first, the ladder on the first four.
 * Returns an empty list when the whole is not a finite positive number (a missing rate made the
 * sum NaN — no bar rather than a wrong one) or when there is only one kind (a bar of 100% says
 * nothing). Amounts are already in euros: converting is the caller's, with the caller's rates.
 */
export function allocationSegments<T>(
  items: readonly T[],
  kindOf: (item: T) => string,
  eurOf: (item: T) => number,
  labelOf: (kind: string) => string,
  otherLabel: string,
  owed?: { isOwed: (kind: string) => boolean; label: string },
): AllocationSegment[] {
  const byKind = new Map<string, number>();
  for (const item of items) {
    const kind = kindOf(item);
    byKind.set(kind, (byKind.get(kind) ?? 0) + eurOf(item));
  }
  /* A kind with nothing in it has no share: a 0% segment is invisible in the bar and a word in
     the legend for a thing that is not there. (A wallet that has not synced yet reads 0.) */
  for (const [kind, eur] of Array.from(byKind.entries())) if (eur === 0) byKind.delete(kind);
  const total = Array.from(byKind.values()).reduce((sum, eur) => sum + eur, 0);
  if (byKind.size < 2 || !Number.isFinite(total) || total <= 0) return [];
  const ranked = Array.from(byKind.entries()).sort((a, b) => b[1] - a[1]);
  const segment = (
    key: string,
    label: string,
    eur: number,
    tone: AllocationTone,
    folded: boolean,
  ): AllocationSegment => ({ key, label, eur, share: eur / total, tone, folded });
  const sum = (entries: [string, number][]) => entries.reduce((acc, [, eur]) => acc + eur, 0);
  const owedKinds = ranked.filter(([kind]) => owed?.isOwed(kind));
  const owned = ranked.filter(([kind]) => !owed?.isOwed(kind));
  const head = owned
    .slice(0, STEPS.length)
    .map(([kind, eur], i) => segment(kind, labelOf(kind), eur, STEPS[i]!, false));
  const tail = owned.slice(STEPS.length);
  const rest =
    tail.length === 1
      ? [segment(tail[0]![0], labelOf(tail[0]![0]), tail[0]![1], "neutral", false)]
      : tail.length > 1
        ? [segment("rest", otherLabel, sum(tail), "neutral", true)]
        : [];
  const debts =
    owed && owedKinds.length > 0
      ? [segment("owed", owed.label, sum(owedKinds), "owed", owedKinds.length > 1)]
      : [];
  // Debts of two kinds and nothing owned are one segment, and a bar of one segment says nothing.
  const segments = [...head, ...rest, ...debts];
  return segments.length < 2 ? [] : segments;
}

/** The one word the fold carries — "Restant", hers on 19 September once "Overig" ran into the
 *  kind called "Overige" on the review data ("Other 6% · Other 4%", which no reader can tell
 *  apart — R2: past four, identity comes from the name). Not "Rest": that reads as what is left
 *  after the good part is taken out, and the segment is the sum of everything past the fourth.
 *  Read here so the key has a reader whatever topic uses the bar. */
export function useAllocationOtherLabel(): string {
  const t = useT();
  return t("settings.allocationOther");
}

/** The 8px square that names a segment wherever the segment's name is written. */
function AllocationSquare({ tone }: { tone: AllocationTone }) {
  return (
    <span
      aria-hidden="true"
      className={cn("inline-block h-2 w-2 flex-none rounded-[2px]", TONE_CLASS[tone])}
      style={HAIRLINE}
    />
  );
}

/**
 * The band under the head: one stacked bar, 10px high, radius 3, 2px between the segments, and
 * under it a wrap row with the square, the name and the percentage in bold. Whole percentages
 * (house rule D) — five kinds can add up to 101, and that is the price of whole numbers.
 */
export function AllocationBar({ segments }: { segments: AllocationSegment[] }) {
  if (segments.length < 2) return null;
  return (
    <div data-allocation-bar className="flex flex-col gap-[11px]">
      <span className="flex h-[10px] gap-[2px] overflow-hidden rounded-[3px]" aria-hidden="true">
        {segments.map((segment) => (
          <span
            key={segment.key}
            data-allocation-segment={segment.key}
            className={cn("block", TONE_CLASS[segment.tone])}
            /* Two decimals for a CSS width: 0.57 × 100 is 56.99999999999999 in floating point, and
               that string is what the style attribute would carry. Display only — no money is
               rounded here. */
            style={{ ...HAIRLINE, width: `${(segment.share * 100).toFixed(2)}%` }}
          />
        ))}
      </span>
      <span className="flex flex-wrap gap-x-5 gap-y-2 text-[11.5px] text-text-secondary">
        {segments.map((segment) => (
          <span
            key={segment.key}
            data-allocation-legend={segment.key}
            className="flex items-center gap-[7px]"
          >
            <AllocationSquare tone={segment.tone} />
            {segment.label}{" "}
            <b className="tabular font-semibold text-text-primary">
              {Math.round(segment.share * 100)}%
            </b>
          </span>
        ))}
      </span>
    </div>
  );
}

/**
 * A group head between the rows — not a row: a micro-label in capitals with the square before
 * it, and the group's total on the right. No line under it, no ground. The percentage is in the
 * legend already; the head carries only the amount, so nothing stands twice.
 */
export function AllocationGroupHead({
  label,
  tone,
  amount,
}: {
  label: string;
  tone: AllocationTone;
  amount: React.ReactNode;
}) {
  return (
    <div
      data-allocation-group={label}
      className="flex items-baseline justify-between gap-4 pb-[7px] pt-[17px]"
    >
      <span className="label-micro flex items-center gap-[9px]">
        <AllocationSquare tone={tone} />
        {label}
      </span>
      <span className="num tabular text-[11.5px] text-text-muted">{amount}</span>
    </div>
  );
}
