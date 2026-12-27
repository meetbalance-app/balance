"use client";

/**
 * The two small controls her inspector is made of, shared by the per-type panels.
 *
 * They lived in `widget-properties-panel.tsx`; her sparkline (§30, 12 September 2026) got an
 * inspector of its own, and a sibling that imported them from the panel while the panel imported
 * the sibling would be a cycle for two components shorter than the import line.
 */

import { cn } from "@/lib/utils";

/**
 * ONE "ON" IN THE PANEL, WHICH IS HER SELECTED PAIR.
 *
 * There were three: the accent tint here, a filled near-black lozenge on the primary metric, and
 * `bg-selected` in `ChipRow` — so one 284px column said "chosen" three different ways, and the
 * loudest of the three sat on the question the reader answers first. Her inspector has exactly one
 * (`--c-selected-bg` / `--c-selected-text` at weight 600) and uses it for every chip in the panel.
 * The metric pills are gone entirely; this is what the dimension chips wear, and it is now the
 * same string `ChipRow` uses.
 */
// K4 (her stuk 3, 19 September 2026): a chosen chip is chrome, so 500 — the ground and the ink already carry the choice.
const SELECTED_CHIP = "border-transparent bg-selected font-medium text-selected-text";

/**
 * ONE ROW OF CHIPS — her form for a small closed set, and the reason the numeric box went.
 *
 * Her section 20 spells three of these out as a handful of words each: "Rijen (10 · 25 · 50 ·
 * alles)", "Segmenten (top 5 · 8 · alles)", "Waardeas (vanaf nul · automatisch)". What stood here
 * for the first two was a number field from 1 to 5000, which offers a reader 5000 answers to a
 * question with four, and lets them ask for 37 rows of a table that has 25.
 */
export function ChipRow({
  label,
  value,
  options,
  onPick,
}: {
  label: string;
  value: string | number;
  options: Array<{ value: string | number; label: string }>;
  onPick: (next: string | number) => void;
}) {
  return (
    <div className="space-y-1">
      <span className="panel-field-label">{label}</span>
      <div className="flex flex-wrap gap-1.5 pt-1">
        {options.map((option) => {
          const on = String(option.value) === String(value);
          return (
            <button
              key={String(option.value)}
              type="button"
              aria-pressed={on}
              onClick={() => onPick(option.value)}
              className={cn(
                "whitespace-nowrap rounded-full border px-2.5 py-[5px] text-[11.5px] leading-[14px] transition-colors",
                on
                  ? SELECTED_CHIP
                  : "border-border bg-bg-surface text-text-secondary hover:border-border-strong",
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * HER BOOLEAN, WHICH IS A ROW AND NOT A TICK IN THE MARGIN.
 *
 * Her inspector's `switchRow` is `justify-content:space-between` — the question on the left in the
 * reading ink at 12,5px, the control hard right on a 30x17 track with a 13px knob. Ours put a
 * 14px checkbox FIRST and the words after it, which is the one control in the panel that broke her
 * beat: every other group is a label on its own line with its control under it, and this one read
 * as a stray tick floating between two labelled groups.
 *
 * The track's "on" ground is `--c-text-primary`, hers — the same ink the question is written in,
 * so the switch belongs to its sentence rather than borrowing the accent every chip already uses.
 */
export function SwitchRow({
  label,
  checked,
  onToggle,
}: {
  label: string;
  checked: boolean;
  onToggle: (next: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onToggle(!checked)}
      className="flex w-full items-center justify-between gap-2.5 text-left text-[12.5px] leading-[16px] text-text-primary"
    >
      <span className="min-w-0">{label}</span>
      <span
        aria-hidden
        className={cn(
          "flex h-[17px] w-[30px] flex-none items-center rounded-full p-[2px] transition-colors",
          checked ? "justify-end bg-text-primary" : "justify-start bg-border-strong",
        )}
      >
        <span className="h-[13px] w-[13px] rounded-full bg-bg-surface" />
      </span>
    </button>
  );
}
