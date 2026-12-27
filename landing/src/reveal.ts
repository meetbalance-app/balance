/**
 * The landing page's reveal animations, on platform APIs.
 *
 * These were GSAP + ScrollTrigger. GSAP is not open source — GreenSock's "standard no charge"
 * licence is proprietary, the package ships no licence text at all (only a URL in its README), and
 * `landing/package.json` declares AGPL-3.0-only. We cannot sublicense what we do not have, so under
 * the owner's ruling of 16 August 2026 the landing stays AGPL and GSAP goes.
 *
 * What replaces it is two browser features that were already doing half the work here:
 *   - the Web Animations API for the movement (`element.animate`), which is what GSAP's tweens
 *     compile down to conceptually — a keyframe list, a duration and an easing curve
 *   - IntersectionObserver for "when it comes into view", which the file already used directly for
 *     the word-cycling stat
 *
 * The easings are the cubic-beziers GSAP's `power*.out` curves are defined as, so the motion is the
 * same rather than merely similar.
 */

/**
 * Does this reader ask for less motion?
 *
 * Read at call time rather than at module load, because the setting can change while the page is
 * open — a reader turning it on mid-visit gets the next reveal still, not the next reload.
 *
 * WHAT THIS SWITCHES OFF, and what it deliberately does not. Off: the reveals
 * and both kinds of smooth scroll (the stylesheet's `scroll-behavior` and the Lenis
 * wheel-smoothing in main.tsx). Those all happen TO a reader who is only scrolling. Left on: the
 * sub-200ms colour and lift under a pointer, which happens because the reader did something and
 * stops the moment they stop.
 *
 * And off means AT THE FINAL STATE, never a slower version of the same movement — the same ruling
 * the hero sign follows (components/HeroSign.tsx). A slow animation is still an animation.
 */
export const prefersReducedMotion = (): boolean =>
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** GSAP's `power2.out` / `power3.out` / `power4.out`, as the curves they actually are. */
export const EASE = {
  power2Out: "cubic-bezier(0.25, 0.46, 0.45, 0.94)",
  power3Out: "cubic-bezier(0.215, 0.61, 0.355, 1)",
  power4Out: "cubic-bezier(0.165, 0.84, 0.44, 1)",
} as const;

export interface RevealFrom {
  /** Pixels below the resting position to start from. */
  y?: number;
  /** Percent of the element's own height to start from — GSAP's `yPercent`. */
  yPercent?: number;
  /** Pixels to the side to start from. */
  x?: number;
  opacity?: number;
}

export interface RevealOptions {
  duration: number;
  ease: string;
  /** Seconds before the first element starts. */
  delay?: number;
  /** Seconds between successive elements. */
  stagger?: number;
  /** Stagger outward from the middle of the set rather than left to right. */
  staggerFromCentre?: boolean;
}

const transformOf = (from: RevealFrom): string => {
  const parts: string[] = [];
  if (from.x) parts.push(`translateX(${from.x}px)`);
  if (from.y) parts.push(`translateY(${from.y}px)`);
  if (from.yPercent) parts.push(`translateY(${from.yPercent}%)`);
  return parts.length > 0 ? parts.join(" ") : "none";
};

/**
 * Animate elements FROM the given offset to where they already are — GSAP's `.from()`.
 *
 * The elements are hidden here in JS rather than in the stylesheet, and that is deliberate: the
 * build-time prerenderer captures the DOM with animations skipped, so anything hidden by CSS would
 * be baked into the static HTML as invisible. Hiding at animation time keeps the no-JS and
 * prerendered states fully visible, which is also what GSAP did.
 */
export function revealFrom(
  elements: ArrayLike<Element>,
  from: RevealFrom,
  options: RevealOptions,
): Animation[] {
  const items = Array.from(elements) as HTMLElement[];
  if (items.length === 0) return [];
  // BEFORE a single style is written. This function hides its elements in JS and un-hides them by
  // animating; returning any later than this would leave them hidden at `opacity: 0` for good.
  if (prefersReducedMotion()) return [];

  const centre = (items.length - 1) / 2;
  const start = transformOf(from);
  const fromOpacity = from.opacity ?? 0;

  return items.map((el, index) => {
    const step = options.stagger ?? 0;
    const order = options.staggerFromCentre ? Math.abs(index - centre) : index;
    const delay = ((options.delay ?? 0) + order * step) * 1000;

    // Hold the start state until the animation begins, or the element flashes at its resting
    // position for the length of the delay — the exact artefact `immediateRender` exists for.
    el.style.transform = start;
    el.style.opacity = String(fromOpacity);
    el.style.willChange = "transform, opacity";

    const animation = el.animate(
      [
        { transform: start, opacity: fromOpacity },
        { transform: "none", opacity: 1 },
      ],
      { duration: options.duration * 1000, delay, easing: options.ease, fill: "both" },
    );
    animation.finished
      .then(() => {
        // Commit and get out of the way: a `fill: both` animation that stays attached keeps
        // overriding the element's own styles forever, including anything a hover rule sets.
        el.style.transform = "";
        el.style.opacity = "";
        el.style.willChange = "";
        animation.cancel();
      })
      .catch(() => {
        /* cancelled by revert() — nothing to commit */
      });
    return animation;
  });
}

/**
 * Run `action` once the trigger has scrolled to `startAtViewportFraction` of the viewport height.
 *
 * GSAP's `start: 'top 84%'` means "when the top of the trigger reaches 84% down the viewport". The
 * IntersectionObserver equivalent is a bottom root margin that pulls the observed area up by the
 * remaining 16%, which is what this converts.
 */
export function onScrollInto(
  trigger: Element,
  startAtViewportFraction: number,
  action: () => void,
): () => void {
  const cutoff = Math.round((1 - startAtViewportFraction) * 100);
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      action();
    },
    { rootMargin: `0px 0px -${cutoff}% 0px`, threshold: 0 },
  );
  observer.observe(trigger);
  return () => observer.disconnect();
}
