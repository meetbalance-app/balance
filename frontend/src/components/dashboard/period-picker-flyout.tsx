"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react";
import { DateInput } from "@/components/ui/date-input";
import { ToggleTrack } from "@/components/ui/toggle";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { HEADER_PANEL_DROP } from "@/components/layout/header-portal";
import { cn } from "@/lib/utils";
import { stroke16 } from "@/lib/icon-stroke";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { SalaryPeriod } from "@/lib/types";
import { useDismissable } from "@/lib/use-dismissable";

export type PeriodMode = "month" | "range" | "salary";

/** Her stepper button: 28px round on the control plane, holding an 11px glyph. */
const STEP_BUTTON =
  "grid h-[28px] w-[28px] flex-none place-items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed";

export interface PeriodPickerFlyoutProps {
  // Active state
  periodMode: PeriodMode;
  selectedMonth: string;
  customFrom: string;
  customTo: string;
  selectedSalaryKey: string | null;
  activeLabel: string;
  // Derived
  canGoPrevMonth: boolean;
  canGoNextMonth: boolean;
  earliestMonth: string | null;
  currentMonth: string;
  earliestDate: string;
  today: string;
  salaryEnabled: boolean;
  salaryPeriods: SalaryPeriod[] | undefined;
  salaryIndex: number;
  // Callbacks
  setPeriodMode: (m: PeriodMode) => void;
  setSelectedMonth: (v: string | ((prev: string) => string)) => void;
  setCustomFrom: (v: string) => void;
  setCustomTo: (v: string) => void;
  setSelectedSalaryKey: (k: string) => void;
  applyCurrentMonth: () => void;
  applyPreviousMonth: () => void;
  applyLastMonths: (n: number) => void;
  applyThisWeek: () => void;
  formatMonthLabel: (v: string) => string;
  shiftMonthValue: (v: string, delta: number) => string;
  // Optional trigger styling override (the dashboard uses a calmer outline button;
  // the default keeps the filled `chip` look used by the reports builder).
  triggerClassName?: string;
  /** The day-count beside the label — her "· dag 25 van 31". Quieter ink, normal weight. */
  triggerMeta?: React.ReactNode;
  /**
   * `title` is her header v2 (R29): the period is the TITLE of the page, not a button among
   * buttons. It draws the month at 32px in the serif with a chevron beside it and the standing
   * underneath in micro-caps — no calendar glyph, no border, no fill at rest. `chip` is the pill
   * the reports page still uses, and it stays the default so that page is untouched.
   */
  triggerVariant?: "chip" | "title";
  /** HER BAND-2 BUTTON CARRIES NO CALENDAR (§2). Her period control is text and a chevron, the
   *  twin of the Filter button beside it; the calendar glyph belongs to the dashboard's chip,
   *  where the control stands alone on a header rather than in a row of four. Passed here rather
   *  than branched on a new variant so the four screens that mount this keep exactly what they
   *  have. */
  triggerIcon?: boolean;
  /**
   * The chip label's own size, for a caller whose bar states one.
   *
   * The label is `text-sm` whatever the trigger asks for, so the report builder's band 2 — which
   * passes `12.5px / 15px line` to make this control the twin of the filter button beside it —
   * printed its period at 13px in a 34px pill among four 29-31px ones. Measured on :3010 at 1800:
   * five controls on one centre line and this the only one a different height. A prop rather than
   * making the label inherit, because four other screens mount this picker with a trigger class of
   * their own and none of them asked for their label to change.
   */
  triggerLabelClassName?: string;
  // Optional Periode-mode stepper. When provided, range mode shows a «/‹/›/» row
  // that shifts the whole selected period through time (‹/› by the period's own
  // span, «/» by a year). Opt-in: the reports page passes it, the dashboard does
  // not — so the dashboard's picker is unchanged.
  rangeStepper?: {
    onStep: (unit: "period" | "year", dir: 1 | -1) => void;
    canStepBack: boolean;
    canStepForward: boolean;
  };
  /**
   * HER THIRD PART OF THE PANEL (report builder §9): the one switch "Vergelijk met vorige periode",
   * under a hairline at the foot. On means every block that knows a comparison shows its
   * t.o.v.-column; blocks that do not know one do not change. Opt-in, like the stepper above:
   * the builder passes it, the dashboard and the other screens that mount this picker do not.
   */
  compare?: {
    on: boolean;
    onToggle: () => void;
  };
}

/** Her quick-pick pill: 7px 13px, 11.5px on a 14px line, fully rounded. */
const PRESET_CHIP =
  "rounded-full border border-ctl-line bg-ctl-bg px-[13px] py-[7px] text-[11.5px] leading-[14px] " +
  "text-text-primary transition-colors hover:border-accent hover:text-accent " +
  // The two disabled utilities STEP_BUTTON already carries, and no third. A preset that
  // cannot go anywhere has to look like the arrow beside it that cannot either — inventing a
  // second disabled treatment for the same panel is a design decision, not a repair.
  "disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed disabled:hover:border-ctl-line disabled:hover:text-text-primary";

export function PeriodPickerFlyout({
  periodMode,
  selectedMonth,
  customFrom,
  customTo,
  selectedSalaryKey,
  activeLabel,
  canGoPrevMonth,
  canGoNextMonth,
  earliestMonth,
  currentMonth,
  earliestDate,
  today,
  salaryEnabled,
  salaryPeriods,
  salaryIndex,
  setPeriodMode,
  setSelectedMonth,
  setCustomFrom,
  setCustomTo,
  setSelectedSalaryKey,
  applyCurrentMonth,
  applyPreviousMonth,
  applyLastMonths,
  applyThisWeek,
  formatMonthLabel,
  shiftMonthValue,
  triggerClassName,
  triggerVariant = "chip",
  triggerIcon = true,
  triggerLabelClassName,
  triggerMeta,
  rangeStepper,
  compare,
}: PeriodPickerFlyoutProps) {
  const t = useT();

  /**
   * The span the current choice covers, as its own reading line.
   *
   * Repeated date parts are dropped, because the answer has ~184px in a 328px popover and
   * spelling both dates out in full simply truncated: same month keeps one month name, same
   * year keeps one year, and only a range crossing a year boundary carries two.
   */
  const spanLabel = (() => {
    let from: Date | null = null;
    let to: Date | null = null;
    if (periodMode === "month" && selectedMonth) {
      const [y, m] = selectedMonth.split("-").map(Number);
      if (y && m) {
        from = new Date(y, m - 1, 1);
        to = new Date(y, m, 0);
      }
    } else if (periodMode === "range" && customFrom && customTo) {
      from = new Date(`${customFrom}T00:00:00`);
      to = new Date(`${customTo}T00:00:00`);
    } else if (periodMode === "salary") {
      const sp = salaryPeriods?.[salaryIndex];
      if (sp?.from_date && sp?.to_date) {
        from = new Date(`${sp.from_date}T00:00:00`);
        to = new Date(`${sp.to_date}T00:00:00`);
      }
    }
    if (!from || !to || Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return "";
    const loc = getActiveBcp47();
    const day = (d: Date) => d.getDate();
    const mon = (d: Date) => new Intl.DateTimeFormat(loc, { month: "short" }).format(d);
    const yr = (d: Date) => d.getFullYear();
    const sameMonth = yr(from) === yr(to) && from.getMonth() === to.getMonth();
    const sameYear = yr(from) === yr(to);
    const range = sameMonth
      ? `${day(from)} – ${day(to)} ${mon(to)} ${yr(to)}`
      : sameYear
        ? `${day(from)} ${mon(from)} – ${day(to)} ${mon(to)} ${yr(to)}`
        : `${day(from)} ${mon(from)} ’${String(yr(from)).slice(2)} – ${day(to)} ${mon(to)} ’${String(yr(to)).slice(2)}`;
    const days = Math.round((to.getTime() - from.getTime()) / 86_400_000) + 1;
    return `${range} · ${t("period.dayCount", { count: days })}`;
  })();

  const [open, setOpen] = useState(false);
  // The trigger names the surface it opens — `aria-expanded` alone says THAT something
  // opened, never WHAT.
  const flyoutId = useId();

  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  /**
   * Closing hands focus BACK to the trigger — her line, and the one thing that decides whether
   * this popover is usable without a mouse. Escape used to drop focus on `document.body`, so the
   * next Tab started again at the top of the page instead of at the chip you just closed.
   */
  const close = useCallback(() => {
    setOpen(false);
    triggerRef.current?.focus();
  }, []);
  const panelRef = useRef<HTMLDivElement>(null);
  const [panelPos, setPanelPos] = useState<{
    top: number;
    left: number;
    width: number;
    mobile: boolean;
  } | null>(null);

  const updatePanelPosition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;

    const rect = trigger.getBoundingClientRect();
    const mobile = window.innerWidth < 640;
    const edge = 8;
    // 352px is her popover; the phone keeps its own clamp to the viewport.
    const width = mobile ? Math.max(280, Math.min(window.innerWidth - edge * 2, 390)) : 352;
    const estimatedHeight = mobile ? Math.min(window.innerHeight * 0.82, 560) : 470;

    // RIGHT-aligned under the trigger, which is her spec in both places (markup `right:0`,
    // INTERACTIES.md "rechts uitgelijnd, 8px onder de trigger"). It used to open from the left
    // edge, and that was correct while the trigger sat at the LEFT of a period row of its own —
    // right-alignment then put the panel beside the chip in the one direction there was no room
    // in. The trigger now lives at the right of the header, so the reason has moved with it.
    // The left fallback stays for a narrow window, where a right-aligned panel would run off.
    /* THE TITLE'S PANEL OPENS TO THE RIGHT OF ITS CHEVRON — the owner, 12 September 2026:
       *"kan je het datum menu rechts openen van de chevron op het dashboard? dan valt hij niet
       over het vermogen bedrag heen."* Right-alignment is her spec and it is still right for the
       CHIP, which sits at the right of a head and has no room to its right. The dashboard's
       trigger is the page TITLE, at the left, so the same rule dropped a 352px panel straight
       down over the Vermogen figure — the one number the screen exists to show. Hanging it off
       the trigger's right edge moves it clear of that card's answer instead of onto it.
       The clamp below still owns the edges: a narrow window pulls it back inside, which is the
       same fallback the chip has always had. */
    const preferred = mobile
      ? rect.left
      : triggerVariant === "title"
        ? rect.right
        : rect.right - width < edge
          ? rect.left
          : rect.right - width;
    const left = Math.min(Math.max(preferred, edge), window.innerWidth - width - edge);

    const belowTop = rect.bottom + HEADER_PANEL_DROP;
    const top =
      belowTop + estimatedHeight > window.innerHeight - edge
        ? Math.max(edge, rect.top - estimatedHeight - HEADER_PANEL_DROP)
        : belowTop;

    setPanelPos({ top, left, width, mobile });
  }, [triggerVariant]);

  // Close on outside click or Escape
  useEffect(() => {
    if (!open) return;

    return;
  }, [open, close]);

  /* `close()` rather than `setOpen(false)`: this flyout commits the picked range on the way out,
     so the two are not interchangeable. The panel is portalled, hence two "inside" elements. */
  useDismissable({ open, onClose: close, inside: [containerRef, panelRef] });

  useEffect(() => {
    if (!open) return;

    const reposition = () => updatePanelPosition();
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    const raf = window.requestAnimationFrame(reposition);

    return () => {
      window.cancelAnimationFrame(raf);
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", reposition, true);
    };
  }, [open, updatePanelPosition]);

  /**
   * "Vorige maand" WHEN THERE IS NO PREVIOUS MONTH — the button that stayed live while the two
   * arrows doing the same journey were disabled.
   *
   * `applyPreviousMonth` clamps its target up to `earliestMonth`, so on an install whose oldest
   * transaction sits in the current month it sets the month already selected: the popover shuts
   * and nothing else happens. Measured on the day-one instance (oldest booking 28 aug, today
   * 30 aug): `earliestMonth` and `currentMonth` are both "2026-08", the clamp fires, and the
   * chip is inert while `canGoPrevMonth` is already false beside it.
   *
   * IT IS NOT `canGoPrevMonth`, and reusing that would disable a button that works. That flag is
   * keyed on `selectedMonth` — "can the stepper step back from where you are" — while this chip
   * always aims at the month before TODAY. A reader sitting in the ledger's oldest month has
   * `canGoPrevMonth === false` and yet a previous month full of data to jump to.
   */
  const prevMonthOutsideLedger =
    earliestMonth !== null && shiftMonthValue(currentMonth, -1) < earliestMonth;

  const handle = (fn: () => void) => {
    fn();
    close();
  };

  return (
    <div ref={containerRef} className="relative">
      {/* Trigger chip */}
      <button
        ref={triggerRef}
        onClick={() => {
          if (!open) {
            updatePanelPosition();
            setOpen(true);
            return;
          }
          setOpen(false);
        }}
        className={cn(
          // R10b: no colour transition on the title — see the note in theme-switcher.tsx.
          //
          // INLINE-FLEX AS THE TITLE, and it is what makes four page heads the same height.
          // `PageHead` wraps its title in a block with `leading-[1.05]` — 35.7px on a 34px
          // serif — and a BLOCK-level child replaces that line box with its own content height.
          // Measured on the running board: the title box was 34 on the dashboard and 35.7 on
          // Help, Reports and Envelopes, so the dashboard's whole head was 1.7px short and its
          // first card could never sit on the same line as theirs. An inline-level child sits on
          // the baseline and the declared leading applies again.
          triggerVariant === "title"
            ? "inline-flex items-center gap-1.5"
            : "flex items-center gap-1.5",
          triggerClassName ?? "h-10 px-3 chip hover:border-accent hover:text-accent",
          open &&
            (triggerVariant === "title"
              ? /* R29: the title takes a ground ONLY while its drawer is open — her --card2,
                   which is our --c-bg-elevated to the byte (#F0ECE3 / #1C2229). No border and no
                   hover ground: a title that lightens under the pointer reads as a button, which
                   is the thing this stopped being. */
                "bg-bg-elevated"
              : triggerClassName
                ? "border-border-strong text-text-primary bg-bg-tint"
                : "border-accent text-accent bg-accent/5"),
        )}
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={flyoutId}
      >
        {/* THE SAME CALENDAR AS `DateInput` DRAWS — his ruling of 12 September 2026: the date
          picker on Reports and the month picker on Envelopes take *"hetzelfde calendar
          icoontje"*. This was `CalendarDays` at 14px against the month picker's `Calendar` at 13
          with a 2 stroke: two different marks for the same act, one navigation click apart. The
          shared component is the one that serves every date field in the app, so the mark moves
          to it rather than the other way round. */}
        {triggerVariant === "chip" && triggerIcon && (
          <Calendar size={13} strokeWidth={2} className="flex-shrink-0" aria-hidden="true" />
        )}
        <span
          className={cn(
            triggerVariant === "title"
              ? /* NO SIZE OF ITS OWN — her ruling of 11 September 2026, and it is a DELETION
                   rather than a new number. This span said 30 while `PageHead` says 34, so the
                   board was the only one of four page heads not sitting on `--fs-paginakop`. Her
                   words: *"Drie van de vier paginakoppen staan op 34; het bord is de uitzondering.
                   Dat is geen nuance maar een afwijking: het is een element met een taak op vier
                   schermen."*

                   R29 DOES NOT ARGUE AGAINST IT, which was the thing worth measuring rather than
                   assuming. That ruling chose 30 over 32 — *"32 staat niet op de ladder"* — and 34
                   was never beside it: two of her own decisions that had not met. Reading ours she
                   agreed, and added the argument from the token's own name: a board whose page
                   head is not at the page-head size is a token not living up to it.

                   WRITTEN AS A DELETION so the drift cannot return: the size arrives from
                   `PageHead`, the one place all four screens read it from. What stays is what
                   makes this a FIGURE rather than prose — `num` carries the Newsreader face and
                   the tabular numerals. */
                "num leading-none tracking-[var(--nt)] text-text-primary"
              : (triggerLabelClassName ?? "font-medium text-sm"),
          )}
        >
          {activeLabel}
        </span>
        {/* HER INK, not the caption grey. Measured against the ijkpunt's own chip: she sets the
          qualifier ("dag 25 van 31") in `--c-text-primary` at normal weight, so the chip reads as
          one sentence with the month emphasised by weight alone. Ours dropped it to
          `--c-text-muted`, which turns the second half into meta and makes the chip look like two
          things stuck together. */}
        {triggerMeta && triggerVariant === "chip" && (
          <span className="font-normal text-text-primary">{triggerMeta}</span>
        )}
        <ChevronDown
          strokeWidth={triggerVariant === "title" ? stroke16(1.45) : undefined}
          className={cn(
            "transition-transform duration-[var(--t-kaart)]",
            /* 18 IN A 32 REACH, up from 12 in a 22 — her second change of 11 September 2026,
               and the box still exceeds the glyph so the padding is the reach.

               HER RULE TRANSFERS; HER NUMBERS DO NOT, and four of her six "before" readings do
               not describe this tree. She writes: *"Hij staat nu op de maat van de icoonrij, maar
               hij hangt aan een titel van 34. Dat is precies de regel uit tokens.css §45: een
               teken dat bij een woord hoort, deelt de maat van dat woord. Als losstaand teken zou
               15 goed zijn; dit is er geen."* Measured on the running board before anything moved:
               the glyph was 12 and not the 15 she read, the stroke 1,3 (which she had right), the
               colour ALREADY --c-text-muted, the row ALREADY items-center rather than the
               baseline she describes, and the title 30 rather than 34.

               THE TITLE IS 34 SINCE HER SECOND ANSWER OF THE SAME DAY, so these are her numbers
               literally: an 18px glyph in a 32px reach, a visible gap of 9 (the row's own 2px plus
               this 7px of padding), and a 2px drop. They stood at 16 / 8 / 1.8 for one commit —
               her ratios against the 30px title the board carried while her two rulings had not
               met.

               THE RATIOS ARE WHAT THE TEST HOLDS, not these three numbers, and she asked for it
               that way: *"Jullie toets op de verhoudingen (0,529 / 0,265 / 0,06) blijft de juiste
               vorm — die vangt de volgende keer dat iemand aan de titel komt."* */
            triggerVariant === "title"
              ? /* AND 2px DOWN. Her paragraph "Hoe hij verticaal staat": centring alone sits
                   high, because the descender room under the baseline lifts a line's optical
                   middle — the same cause as the mark's, measured at 2.90px there. Her 2px is
                   given at a title of 34 and she says it scales, *"ongeveer 6% van de
                   titelmaat"*. Her other half — put the row on `baseline` and the glyph on
                   `align-self: center` — is a no-op here: the row is already centred, and both
                   middles measured at 139.00 before this offset existed. */
                "relative top-[2px] h-[32px] w-[32px] p-[7px] text-text-muted"
              : "w-3.5 h-3.5",
            open && "rotate-180",
          )}
        />
      </button>

      {/* Flyout panel */}
      {open &&
        panelPos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={panelRef}
            style={{
              position: "fixed",
              top: panelPos.top,
              left: panelPos.left,
              width: panelPos.width,
              zIndex: 10050,
            }}
            // NOT `.card`. A popover that paints itself as a card, on top of a card, reads as
            // having LANDED on the thing underneath rather than as floating above it — and this
            // one opens directly over the net-worth card, so that is exactly how it read. Her
            // component says what a floating surface is made of: --overlay for the ground,
            // --sh-overlay for the shadow, and in dark the `.op-overlay` scoped set, because
            // there the overlay ground is lighter than every card and control fills measured
            // against a card disappear on it (v3.5 besluiten §2 and §3).
            role="dialog"
            id={flyoutId}
            aria-modal="false"
            aria-label={activeLabel}
            className="op-overlay animate-drawer-in flex max-h-[82dvh] flex-col gap-[14px] overflow-y-auto rounded-[16px] border border-border bg-bg-overlay p-[16px] shadow-overlay"
          >
            {/* Mode tabs */}
            <div className="segmented w-full">
              <button
                onClick={() => setPeriodMode("month")}
                className={cn(
                  "segmented-item flex-1",
                  periodMode === "month" ? "segmented-item-on" : "segmented-item-inactive",
                )}
              >
                {t("period.month")}
              </button>
              <button
                onClick={() => setPeriodMode("range")}
                className={cn(
                  "segmented-item flex-1",
                  periodMode === "range" ? "segmented-item-on" : "segmented-item-inactive",
                )}
              >
                {t("period.range")}
              </button>
              {salaryEnabled && (
                <button
                  onClick={() => setPeriodMode("salary")}
                  className={cn(
                    "segmented-item flex-1 whitespace-nowrap",
                    periodMode === "salary" ? "segmented-item-on" : "segmented-item-inactive",
                  )}
                >
                  {t("period.salaryMonth")}
                </button>
              )}
            </div>

            {/* The stepper below IS the answer — the month name used to appear three times
              (trigger, this heading, the stepper field). What is left is the reading: the
              span the choice actually covers. For a salary month that line is the answer,
              because "25 May – 24 Jun · 31 days" is the whole thing that distinguishes it
              and it was visible nowhere. */}
            <p className="px-0.5 text-[11.5px] tabular text-text-muted">{spanLabel}</p>

            {/* Date navigation for active mode */}
            {periodMode === "salary" ? (
              <div className="flex items-center gap-1.5">
                <button
                  onClick={() => {
                    if (
                      salaryIndex >= 0 &&
                      salaryPeriods &&
                      salaryIndex < salaryPeriods.length - 1
                    ) {
                      // Safe: salaryIndex >= 0 and salaryIndex < length - 1 guarantee salaryIndex + 1 is in bounds.
                      setSelectedSalaryKey(salaryPeriods[salaryIndex + 1]!.key);
                    }
                  }}
                  disabled={
                    !salaryPeriods || salaryIndex < 0 || salaryIndex >= salaryPeriods.length - 1
                  }
                  aria-label={t("period.prevSalaryMonth")}
                  className={STEP_BUTTON}
                >
                  <ChevronLeft size={12} strokeWidth={stroke16(1.3)} />
                </button>
                <Select value={selectedSalaryKey ?? undefined} onValueChange={setSelectedSalaryKey}>
                  <SelectTrigger
                    aria-label={t("period.selectSalaryMonth")}
                    className="input-base flex-1 bg-bg-surface"
                  >
                    <SelectValue placeholder={t("period.selectSalaryMonth")} />
                  </SelectTrigger>
                  <SelectContent>
                    {salaryPeriods?.map((p) => (
                      <SelectItem key={p.key} value={p.key}>
                        {formatMonthLabel(p.key)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <button
                  onClick={() => {
                    const prevPeriod = salaryPeriods?.[salaryIndex - 1];
                    if (salaryIndex > 0 && prevPeriod) {
                      setSelectedSalaryKey(prevPeriod.key);
                    }
                  }}
                  disabled={salaryIndex <= 0}
                  aria-label={t("period.nextSalaryMonth")}
                  className={STEP_BUTTON}
                >
                  <ChevronRight size={12} strokeWidth={stroke16(1.3)} />
                </button>
              </div>
            ) : periodMode === "month" ? (
              <div className="flex items-center gap-[8px]">
                <button
                  onClick={() =>
                    setSelectedMonth((prev) => {
                      const shifted = shiftMonthValue(prev, -12);
                      return earliestMonth && shifted < earliestMonth ? earliestMonth : shifted;
                    })
                  }
                  disabled={!canGoPrevMonth}
                  aria-label={t("period.prevYear")}
                  className={STEP_BUTTON}
                >
                  <ChevronsLeft size={11} strokeWidth={stroke16(1.6)} />
                </button>
                <button
                  onClick={() => setSelectedMonth((prev) => shiftMonthValue(prev, -1))}
                  disabled={!canGoPrevMonth}
                  aria-label={t("period.prevMonth")}
                  className={STEP_BUTTON}
                >
                  <ChevronLeft size={11} strokeWidth={stroke16(1.6)} />
                </button>
                {/* THE STEPPER IS THE ANSWER (v3.5 componenten §2, intervention 1): the month
                    name between the arrows is both the value and the navigation target, so it
                    takes the answer's type — Newsreader 20px — rather than a 13px field label.
                    It stayed a bordered date field through the last round because nothing
                    measured it; the popover probe reads it now. DateInput remains the control
                    (project rule), restyled from outside through its own className, which is
                    the sanctioned way to change its appearance. */}
                <DateInput
                  mode="month"
                  value={selectedMonth}
                  min={earliestMonth ?? undefined}
                  max={currentMonth}
                  onChange={setSelectedMonth}
                  aria-label={t("period.selectMonth")}
                  className={cn(
                    // 28px, the height of the arrows beside it. Her stepper row is 28 tall and
                    // the month is a plain span in it; ours is a Button whose own padding made
                    // the row 40 — twelve of the seventeen pixels the popover still stood too
                    // tall.
                    "h-[28px] min-w-0 flex-1 justify-center border-0 bg-transparent px-0 py-0 shadow-none hover:bg-transparent",
                    // The arrows ARE the affordance here; a calendar glyph beside them is a
                    // third control competing with two that already say the same thing.
                    "[&>svg]:hidden",
                    /* 17px, and it STAYS 17 now that 19 is a rung — the reason is the task, not
                      the number. Her ijkpunt drew 19 here and her G3 ruled it to 17, because that
                      19 was a second size for a card ANSWER, and `tokens.css` says that one is
                      vervallen. The 19 added on 9 September is a different job: the one sentence
                      under a page head. Same number, other task, and her own words for it. A month
                      picker is neither, so it keeps the rung under it. */
                    "[&>span]:flex-none [&>span]:font-serif [&>span]:text-[17px] [&>span]:leading-[1.2]",
                    "[&>span]:tabular-nums [&>span]:[font-weight:var(--num-weight)]",
                    "[&>span]:[letter-spacing:var(--num-tracking)] [&>span]:text-text-primary",
                  )}
                />
                <button
                  onClick={() => setSelectedMonth((prev) => shiftMonthValue(prev, 1))}
                  disabled={!canGoNextMonth}
                  aria-label={t("period.nextMonth")}
                  className={STEP_BUTTON}
                >
                  <ChevronRight size={11} strokeWidth={stroke16(1.6)} />
                </button>
                <button
                  onClick={() =>
                    setSelectedMonth((prev) => {
                      const shifted = shiftMonthValue(prev, 12);
                      return shifted > currentMonth ? currentMonth : shifted;
                    })
                  }
                  disabled={!canGoNextMonth}
                  aria-label={t("period.nextYear")}
                  className={STEP_BUTTON}
                >
                  <ChevronsRight size={11} strokeWidth={stroke16(1.6)} />
                </button>
              </div>
            ) : (
              <div className="space-y-1.5">
                {rangeStepper && (
                  <div className="flex items-center gap-[3px]">
                    <button
                      onClick={() => rangeStepper.onStep("year", -1)}
                      disabled={!rangeStepper.canStepBack}
                      aria-label={t("period.prevYear")}
                      className={STEP_BUTTON}
                    >
                      <ChevronsLeft size={12} strokeWidth={stroke16(1.3)} />
                    </button>
                    <button
                      onClick={() => rangeStepper.onStep("period", -1)}
                      disabled={!rangeStepper.canStepBack}
                      aria-label={t("period.prevPeriod")}
                      className={STEP_BUTTON}
                    >
                      <ChevronLeft size={12} strokeWidth={stroke16(1.3)} />
                    </button>
                    <span className="flex-1 truncate text-center text-sm font-medium text-text-primary">
                      {activeLabel}
                    </span>
                    <button
                      onClick={() => rangeStepper.onStep("period", 1)}
                      disabled={!rangeStepper.canStepForward}
                      aria-label={t("period.nextPeriod")}
                      className={STEP_BUTTON}
                    >
                      <ChevronRight size={12} strokeWidth={stroke16(1.3)} />
                    </button>
                    <button
                      onClick={() => rangeStepper.onStep("year", 1)}
                      disabled={!rangeStepper.canStepForward}
                      aria-label={t("period.nextYear")}
                      className={STEP_BUTTON}
                    >
                      <ChevronsRight size={12} strokeWidth={stroke16(1.3)} />
                    </button>
                  </div>
                )}
                <div className="flex items-center gap-1.5">
                  <DateInput
                    value={customFrom}
                    min={earliestDate}
                    max={today}
                    onChange={setCustomFrom}
                    aria-label={t("period.rangeStart")}
                    className="flex-1"
                  />
                  <span className="text-caption text-text-muted">{t("period.to")}</span>
                  <DateInput
                    value={customTo}
                    min={customFrom || earliestDate}
                    max={today}
                    onChange={setCustomTo}
                    aria-label={t("period.rangeEnd")}
                    className="flex-1"
                  />
                </div>
              </div>
            )}

            {/* Quick-select shortcuts */}
            {/* Nine ragged pills became two NAMED groups. The split is her definition, and it
              is the one that makes the list readable: Quick pick POINTS AT a period, Look back
              covers a SPAN backwards from now. Nine chips in three uneven rows read as a pile
              of options; two headed groups read as a choice between two questions. */}
            <div className="flex flex-col gap-[14px] border-t border-border-soft pt-[13px]">
              <div className="flex flex-col gap-2">
                <p className="label-group">{t("period.groupQuick")}</p>
                <div className="flex flex-wrap gap-[7px]">
                  <button onClick={() => handle(applyThisWeek)} className={PRESET_CHIP}>
                    {t("period.thisWeek")}
                  </button>
                  <button onClick={() => handle(applyCurrentMonth)} className={PRESET_CHIP}>
                    {t("period.currentMonth")}
                  </button>
                  <button
                    onClick={() => handle(applyPreviousMonth)}
                    disabled={prevMonthOutsideLedger}
                    className={PRESET_CHIP}
                  >
                    {t("period.previousMonth")}
                  </button>
                  <button
                    onClick={() =>
                      handle(() => {
                        setPeriodMode("range");
                        setCustomFrom(`${today.slice(0, 4)}-01-01`);
                        setCustomTo(today);
                      })
                    }
                    className={PRESET_CHIP}
                  >
                    {t("period.thisYear")}
                  </button>
                </div>
              </div>
              <div className="flex flex-col gap-2">
                <p className="label-group">{t("period.groupLookback")}</p>
                <div className="flex flex-wrap gap-[7px]">
                  <button onClick={() => handle(() => applyLastMonths(3))} className={PRESET_CHIP}>
                    {t("period.lastNMonths", { count: 3 })}
                  </button>
                  <button onClick={() => handle(() => applyLastMonths(12))} className={PRESET_CHIP}>
                    {t("period.lastNMonths", { count: 12 })}
                  </button>
                  <button onClick={() => handle(() => applyLastMonths(36))} className={PRESET_CHIP}>
                    {t("period.lastNYears", { count: 3 })}
                  </button>
                  <button onClick={() => handle(() => applyLastMonths(60))} className={PRESET_CHIP}>
                    {t("period.lastNYears", { count: 5 })}
                  </button>
                  <button
                    onClick={() =>
                      handle(() => {
                        setPeriodMode("range");
                        setCustomFrom(earliestDate);
                        setCustomTo(today);
                      })
                    }
                    className={PRESET_CHIP}
                  >
                    {t("period.allTime")}
                  </button>
                </div>
              </div>
            </div>

            {/* HER SWITCH, drawn as she drew it: a whole row that is the button, the text left and
                the track right, on 7px/10px, a tint on hover, a hairline above. Her 12.5px is a
                rung of the builder's own ladder (A15), and this component is the dashboard's, so
                the text sits on the nearest shared rung, 13. The panel stays open — a switch is a
                setting, not a choice that ends the visit. */}
            {compare ? (
              <div className="border-t border-border-soft pt-[6px]">
                <button
                  type="button"
                  role="switch"
                  aria-checked={compare.on}
                  data-period-compare={compare.on ? "on" : "off"}
                  onClick={compare.onToggle}
                  className="flex w-full items-center justify-between gap-[10px] rounded-[6px] px-[10px] py-[7px] text-left text-[13px] text-text-primary transition-colors hover:bg-bg-tint"
                >
                  <span>{t("period.compareWithPrevious")}</span>
                  {/* Her 30×17 (M6d): the switch is the row's small thing, the sentence its big one. */}
                  <ToggleTrack checked={compare.on} size="xs" />
                </button>
              </div>
            ) : null}
          </div>,
          document.body,
        )}
    </div>
  );
}
