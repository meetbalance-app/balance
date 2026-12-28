"use client";

/**
 * Mobile design-system primitives — a faithful port of the design handoff, mapped onto
 * Balance's theme tokens so light matches the design and dark themes for free. Used ONLY
 * by the mobile app shell (md-); the desktop layout is untouched.
 *
 * Amounts use Newsreader serif in BOTH themes here (the mobile design's choice), via an
 * inline font-family — desktop keeps serif-in-dark-only.
 */
import { useCallback, useEffect, useId, useRef, type ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { AnimatePresence, motion } from "framer-motion";
import { Toggle as SharedToggle } from "@/components/ui/toggle";
import { ErrorState } from "@/components/dashboard/error-state";
import { cn } from "@/lib/utils";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import { useOverlaySurfaceRef } from "@/components/ui/overlay-surface";
import { useFocusTrap } from "@/components/ui/use-focus-trap";
import { panelIn, panelUit } from "@/lib/motion";

/**
 * The phone's amount face. Deliberately its own primitive rather than the desktop `.num` class
 * — the shell keeps its own vocabulary (v3.5 confirms that) — but it must not DIVERGE from it
 * by accident, which is what the designer asked us to establish.
 *
 * Checked against `.num` in globals.css: the family and the numeric variants matched, the
 * TRACKING did not. Phone amounts were set in the right face with the right figures at a
 * different letter-spacing from every other amount in the app. That is a repair, not a
 * deviation, so it takes --num-tracking from the same token the desktop reads.
 */
const SERIF: React.CSSProperties = {
  fontFamily: 'var(--font-newsreader), "Newsreader", Georgia, serif',
  fontVariantNumeric: "tabular-nums lining-nums",
  letterSpacing: "var(--num-tracking)",
  /* And the WEIGHT, which was the one thing still missing when she asked the question a second
     time — "haalt .num de telefoon niet omdat het zo bedoeld is, of omdat de leiding er niet
     ligt?" It was the second: family, figures and tracking all came across and the weight did
     not, so every amount on the phone rendered at the inherited 400 while every amount on the
     desktop reads --num-weight at 500. A repair, not a deviation. */
  fontWeight: "var(--num-weight)" as React.CSSProperties["fontWeight"],
};

export function Card({ className = "", children, ...rest }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("bg-bg-surface border border-border rounded-[22px] shadow-soft", className)}
      {...rest}
    >
      {children}
    </div>
  );
}

/**
 * A read that failed, in a card of its own (#1788): the desktop cards' `ErrorState`, its sentence
 * and its retry, where a phone screen would otherwise draw a first-run line or a zero for figures
 * that never arrived.
 */
export function LoadErrorCard({ onRetry }: { onRetry: () => void }) {
  return (
    <Card className="p-5">
      <ErrorState onRetry={onRetry} />
    </Card>
  );
}

export function Label({ className = "", children }: { className?: string; children: ReactNode }) {
  return <div className={cn("label-micro", className)}>{children}</div>;
}

/**
 * A ROW OF FIGURE TILES THAT WRAPS RATHER THAN CUTS (#2655). Equal columns as long as every tile
 * fits its share, which is the grid these replace; a figure or a word wider than its share takes
 * its tile to the next line, where it has the width. A grid's fixed columns left that figure lying
 * across the tile's edge: at 360 px the Dutch "PLUSMAANDEN" stood 5 px out of its tile.
 */
export const TILES = {
  2: "flex flex-wrap gap-2.5 [&>*]:min-w-min [&>*]:grow [&>*]:basis-[calc(50%-5px)]",
  3: "flex flex-wrap gap-2.5 [&>*]:min-w-min [&>*]:grow [&>*]:basis-[calc((100%-20px)/3)]",
};

/**
 * A thumb's 44 px over a control drawn lower (#2655): the height it answers to, not the height it
 * shows, so her 32-36 px pills keep their measure. The control needs the room above and below it.
 */
export const THUMB_HEIGHT = "relative after:absolute after:inset-x-0 after:-inset-y-1.5";
/** The same to every side, for a small control that is an icon alone. */
export const THUMB_AREA = "relative after:absolute after:-inset-2";

/**
 * Monetary / display figure in Newsreader serif, tabular. It never breaks: "−€329" went over two
 * lines at the minus beside a long name (#2655).
 */
export function Amount({ className = "", children }: { className?: string; children: ReactNode }) {
  return (
    <span className={cn("whitespace-nowrap", className)} style={SERIF}>
      {children}
    </span>
  );
}

type Tone = "sage" | "income" | "expense" | "neutral" | "warn" | "bud-ok" | "bud-near" | "bud-over";

const PILL_TONES: Record<Tone, string> = {
  // The three budget tones are BAR-only; a pill never carries a budget status, so they
  // borrow the nearest existing treatment rather than inventing three more.
  "bud-ok": "bg-accent-soft text-accent",
  "bud-near": "bg-warn-soft text-warn",
  "bud-over": "bg-expense-soft text-expense",
  sage: "bg-accent-soft text-accent",
  income: "bg-income-soft text-income",
  expense: "bg-expense-soft text-expense",
  warn: "bg-warn-soft text-warn",
  neutral: "bg-bg-elevated text-text-secondary",
};
export function Pill({
  tone = "neutral",
  className = "",
  children,
}: {
  tone?: Tone;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold whitespace-nowrap",
        PILL_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

const CHIP_TONE: Record<string, string> = {
  sage: "text-accent",
  muted: "text-text-muted",
  income: "text-income",
  expense: "text-expense",
};
export function IconChip({
  icon: Icon,
  size = 38,
  tone = "sage",
  className = "",
}: {
  icon: LucideIcon;
  size?: number;
  tone?: string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "shrink-0 rounded-[11px] bg-bg-elevated flex items-center justify-center",
        CHIP_TONE[tone],
        className,
      )}
      style={{ width: size, height: size }}
    >
      <Icon size={Math.round(size * 0.46)} strokeWidth={1.8} />
    </span>
  );
}

const BAR_TONES: Record<Tone, string> = {
  sage: "bg-accent",
  income: "bg-income",
  expense: "bg-expense",
  warn: "bg-warn",
  // A BAR is a meter, so its neutral is the meter token — never a text colour. Same defect the
  // designer caught on the desktop: one token was carrying both a decorative-text role and a
  // graphic that has to clear 3:1, and those two do not share a floor.
  neutral: "bg-[color:rgb(var(--c-meter-neutral))]",
  // Budget status. "On track" is NOT the accent: the handoff measured every mid-green and
  // only --bud-ok keeps its distance from the over-budget red under protanopia (13.7 against
  // the accent's 4.6), because there the difference is carried by lightness, not hue.
  "bud-ok": "bg-bud-ok",
  "bud-near": "bg-bud-near",
  "bud-over": "bg-expense",
};
export function Bar({ pct, tone = "sage" }: { pct: number; tone?: Tone }) {
  return (
    /* 4px, not a full pill: her radius rule gives 999px only BELOW 5px of height, and this bar
       is 8. A fully-rounded 8px bar loses its first and last 4px to the curve, so a meter at 3%
       and a meter at 0% draw the same shape. */
    <div className="h-2 rounded-[4px] bg-bg-elevated overflow-hidden">
      <div
        className={cn("h-full rounded-[4px]", BAR_TONES[tone])}
        style={{ width: `${Math.min(Math.max(pct, 0), 100)}%` }}
      />
    </div>
  );
}

type Opt<T extends string> = { value: T; label: string };
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  className = "",
}: {
  options: Opt<T>[];
  value: T;
  onChange: (v: T) => void;
  className?: string;
}) {
  return (
    <div className={cn("inline-flex items-center p-1 rounded-full bg-bg-segment", className)}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          className={cn(
            "h-8 px-4 rounded-full text-[11.5px] font-semibold transition-colors",
            THUMB_HEIGHT,
            value === o.value ? "bg-text-primary text-bg-base" : "text-text-muted",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/**
 * The phone's switch — now the SHARED one, and the reason is a measurement.
 *
 * This was a second Toggle written by hand: `bg-accent` / `bg-border-strong` for the track and
 * `bg-bg-surface` for the knob, with no ring and no toggle token. Measured knob-against-track in
 * both themes:
 *
 *     licht    AAN 15,83:1     UIT 1,55:1
 *     donker   AAN 12,28:1     UIT 1,54:1
 *
 * The ON state is fine. In the OFF state the knob and its track are within a hair of each other,
 * so the control that tells you a setting is off is the one you cannot read. `ui/toggle.tsx`
 * carries her knob ring — kept in v4.9 with exactly this kind of measurement beside it — which is
 * what closes that gap, in both themes at once and for every future caller.
 *
 * The wrapper keeps this file's `on` / `onChange()` shape so the two call sites do not have to
 * change, and adds the accessible name the shared component requires.
 */
export function Toggle({
  on,
  onChange,
  label,
  disabled,
}: {
  on: boolean;
  onChange: () => void;
  label?: string;
  disabled?: boolean;
}) {
  return (
    <SharedToggle
      checked={on}
      onChange={() => onChange()}
      label={label ?? ""}
      size="md"
      disabled={disabled}
      className="relative after:absolute after:inset-x-0 after:-inset-y-2.5"
    />
  );
}

export function Chip({
  active,
  children,
  onClick,
}: {
  active?: boolean;
  children: ReactNode;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        THUMB_HEIGHT,
        "inline-flex items-center gap-1.5 h-9 px-4 max-[379px]:px-3.5 rounded-full text-[13px] font-semibold whitespace-nowrap border transition-colors",
        active
          ? "bg-text-primary text-bg-base border-text-primary"
          : "bg-bg-surface text-text-secondary border-border",
      )}
    >
      {children}
    </button>
  );
}

export function PrimaryButton({
  icon: Icon,
  children,
  className = "",
  ...rest
}: { icon?: LucideIcon; children: ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 h-[52px] px-5 rounded-2xl bg-accent text-bg-surface text-[17px] font-semibold",
        className,
      )}
      {...rest}
    >
      {Icon && <Icon size={17} strokeWidth={1.9} />}
      {children}
    </button>
  );
}

export function GhostButton({
  icon: Icon,
  children,
  className = "",
  ...rest
}: { icon?: LucideIcon; children: ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 h-[50px] px-5 rounded-2xl bg-bg-surface border border-border text-text-secondary text-[13px] font-semibold",
        className,
      )}
      {...rest}
    >
      {Icon && <Icon size={16} strokeWidth={1.8} />}
      {children}
    </button>
  );
}

export function SectionHeader({
  icon,
  title,
  sub,
  right,
  className = "",
}: {
  icon: LucideIcon;
  title: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
  className?: string;
}) {
  return (
    /* `min-w-min`, and a line of its own for the figure when the two do not fit: a title is one long
       word in most languages, and lay under the figure on a narrow phone. */
    <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-1", className)}>
      <IconChip icon={icon} />
      <div className="flex-1 min-w-min">
        <div className="text-[17px] font-bold tracking-[-0.01em] leading-tight">{title}</div>
        {sub && <div className="text-[11.5px] text-text-muted">{sub}</div>}
      </div>
      {right && <div className="ml-auto">{right}</div>}
    </div>
  );
}

/**
 * Bottom sheet (modal) — the mobile pattern for menus, pickers and detail views.
 *
 * It dismissed differently from both desktop shells and could not be told not to. Two faults came
 * out of that: it had NO Escape at all (the only shell in the app without one), and it closed on
 * `onClick` on its wrapper, guarded by `stopPropagation` on the content. A click is dispatched on
 * the nearest common ancestor of press and release, so a drag that starts inside the sheet and
 * ends over the scrim dispatches on the wrapper — the `stopPropagation` is not in that path, and
 * the sheet closed under the reader's own finger.
 *
 * AND IT WAS NOT A DIALOG. No `role`, no `aria-modal`, no accessible name, no focus management —
 * for a screen reader it was a stack of divs with the whole page still available behind it, and
 * Tab walked straight out of it. It now carries the same semantics the two desktop shells do.
 */
export function BottomSheet({
  open,
  onClose,
  title,
  ariaLabel,
  children,
  closeOnOutside = true,
}: {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  /** The accessible name for a sheet with no visible title. One of `title`/`ariaLabel` is needed:
   *  a dialog without a name is announced as "dialog" and nothing else. */
  ariaLabel?: string;
  children: ReactNode;
  /** Does a tap beside the sheet close it? Default yes; `false` for a sheet holding a form or a
   *  selection. Escape is not governed by this — it always closes. */
  closeOnOutside?: boolean;
}) {
  useBodyScrollLock(open);
  // The sheet itself is the surface a confirmation belongs on, not the scrim around it.
  const surface = useOverlaySurfaceRef<HTMLDivElement>();
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  /* One ref, two jobs: the overlay stack needs a callback ref (state there is a render loop — see
     overlay-surface.ts), and the focus trap needs an object it can read inside an effect. */
  const setSheet = useCallback(
    (element: HTMLDivElement | null) => {
      sheetRef.current = element;
      surface.ref(element);
    },
    [surface],
  );

  useFocusTrap({ ref: sheetRef, active: open, isTopmost: surface.isTopmost });

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      // Only the overlay in front answers; anything opened on top of this sheet goes first.
      if (event.key !== "Escape" || !surface.isTopmost()) return;
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose, surface]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-[var(--z-overlay)] flex flex-col justify-end"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
        >
          {/* The handler sits on the SCRIM, not on the wrapper: the scrim is an `inset-0` sibling
              covering everything beside the sheet, so a press outside always lands on it and never
              on the wrapper. Put on the wrapper, the target check could never be true. */}
          <div
            className="absolute inset-0 bg-[color:var(--scrim)]"
            onPointerDown={closeOnOutside ? onClose : undefined}
          />
          <motion.div
            ref={setSheet}
            role="dialog"
            aria-modal="true"
            {...(title ? { "aria-labelledby": titleId } : { "aria-label": ariaLabel ?? "" })}
            tabIndex={-1}
            className="relative bg-bg-tint rounded-t-[24px] px-5 pt-3 pb-[max(20px,env(safe-area-inset-bottom))] shadow-lifted max-h-[85vh] overflow-y-auto overscroll-contain outline-none"
            initial={{ y: "100%" }}
            animate={{ y: 0 }}
            exit={{ y: "100%", transition: panelUit }}
            transition={panelIn}
          >
            <div className="w-10 h-1 rounded-full bg-border-strong mx-auto mb-3.5" />
            {title && (
              <div id={titleId} className="text-[17px] font-bold tracking-[-0.01em] mb-3 px-0.5">
                {title}
              </div>
            )}
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
