/**
 * COVER THE AMOUNTS — #1090 (F4), her answer of 20 September 2026.
 *
 * Her word first: not *hide*. In this app hiding takes something away — a card, an account, an
 * envelope, a duplicate. Nothing is taken away here; it is covered, and it is still there.
 *
 * WHAT A COVERED FIGURE LOOKS LIKE. Not dots that follow the digits — four of them or seven is
 * the difference between hundreds and tens of thousands, and they are not the width of the
 * number, so everything jumps when the state flips. Not a bar the width of the number either,
 * which gives the same away. Her rule:
 *
 *   the symbol or the unit stays, the digits become four dots — always four, whatever the
 *   amount:   € 12.480,15 → € ••••    2,1 mnd → •••• mnd    72/100 → ••••/100
 *
 * FOUR DOTS, NOT FOUR BLOCKS — her build letter of 21 September 2026. Four stays four and the
 * ink stays the ink of the figure; what had to go was the mass: a full block at digit height is
 * the heaviest thing that can stand there, so the amounts a reader wanted to put away shouted.
 * A dot is also the one sign that reads the same on every rung: a calm row at 40px, still a dot
 * and not a smear at 10.5px. The sign is `•` (U+2022); the formatters keep returning strings —
 * only the character changed — so everything that puts an amount in an attribute, a title, an
 * export or an aria text keeps working. A fixed count means the width does not depend on the
 * value, so nothing leaks and nothing moves. The symbol stays because it says what kind of number stood there, and because the
 * figure-source grip hangs off it: that keeps working, and the popover covers its own lines the
 * same way. The sign stays too: a plus or a minus says which way, not how much.
 *
 * WHERE IT LIVES. It is a MOMENT ("someone is looking over my shoulder"), not a setting: it
 * survives the tab — every screen you open in it — and not the reload; a board that comes back
 * covered the next morning reads as broken. So it is a module variable and nothing is stored,
 * not even in session storage, which would outlive a reload. The formatters in `utils.ts` read
 * the flag at the end of their work, so every figure that goes through them is covered at once —
 * the board, the lists, the charts' axes and tooltips where they use the shared formatters, the
 * popover — and a component that prints a number by itself is not, which is the stated boundary.
 * Charts keep their shapes: a curve without a scale shows a proportion, not an amount, and that
 * limit is said out loud so nobody thinks the state makes a screenshot wholly innocent.
 */

const DOTS = "••••";

let covered = false;
const listeners = new Set<() => void>();
let flipTimer: ReturnType<typeof setTimeout> | null = null;

export function areAmountsCovered(): boolean {
  return covered;
}

/* THE ONE PLACE AN AMOUNT MAY MOVE — her build letter of 21 September 2026 — and it is no
   exception to "figures never move": the figure does not move, it is covered. The digits go
   first (whoever covers has already decided, so leaving may be quicker than arriving:
   `--t-vinger`, 140ms, `--ease-weg`), then the dots come up (`--t-lade`, 240ms, `--ease`). No new
   durations: both are rungs of her ladder, read off the stylesheet. Her staggered version — dot after dot, 28ms apart — wants four elements per amount,
   and the amounts here are strings out of the formatters, not elements; so this is the fallback
   she named for exactly that case, the plain transition on the whole string: 140 out, 240 in.
   The CSS half reads `data-amounts-flip` on <html> (globals.css). Widths do not move: the amount
   column keeps its reserved width (A16). Under `prefers-reduced-motion` the sign changes at once,
   and so does a document with no `matchMedia` (a test runner) — the flip is the decision, the
   fade is the courtesy. */
const OUT_FALLBACK_MS = 140; // --t-vinger
const IN_FALLBACK_MS = 240; // --t-lade

/** A rung of her ladder, read off the stylesheet so the timer and the CSS never disagree. */
function rung(name: string, fallback: number): number {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const ms = /^(\d+)ms$/.exec(raw);
  return ms ? Number(ms[1]) : fallback;
}

function reducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function commit(next: boolean): void {
  covered = next;
  if (typeof document !== "undefined") {
    if (next) document.documentElement.setAttribute("data-amounts-covered", "on");
    else document.documentElement.removeAttribute("data-amounts-covered");
  }
  for (const fn of listeners) fn();
}

export function setAmountsCovered(next: boolean): void {
  if (covered === next && flipTimer === null) return;
  if (flipTimer !== null) {
    clearTimeout(flipTimer);
    flipTimer = null;
  }
  if (reducedMotion()) {
    if (typeof document !== "undefined")
      document.documentElement.removeAttribute("data-amounts-flip");
    if (covered !== next) commit(next);
    return;
  }
  const root = document.documentElement;
  root.setAttribute("data-amounts-flip", "out");
  flipTimer = setTimeout(
    () => {
      if (covered !== next) commit(next);
      root.setAttribute("data-amounts-flip", "in");
      flipTimer = setTimeout(
        () => {
          root.removeAttribute("data-amounts-flip");
          flipTimer = null;
        },
        rung("--t-lade", IN_FALLBACK_MS),
      );
    },
    rung("--t-vinger", OUT_FALLBACK_MS),
  );
}

export function subscribeAmountsCovered(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/* The digits of a formatted figure: the first run that starts and ends on a digit and holds only
   digits, grouping and decimal marks and whitespace (`\s` covers the narrow and non-breaking
   spaces some locales group with). Everything around it — a currency symbol, a code, a unit, a
   sign, a "/100" — stays. */
const DIGITS = /\d(?:[\d.,\s]*\d)?/;

/** Her rule applied to one formatted figure; a string with no digits comes back untouched.
 *  @internal Test seam (#1560): the test holds the mask to formatted strings directly. */
export function coverFigure(formatted: string): string {
  return formatted.replace(DIGITS, DOTS);
}

/** What the formatters call at the end: the figure, covered while the moment lasts. */
export function coverIfAmountsCovered(formatted: string): string {
  return covered ? coverFigure(formatted) : formatted;
}
