import type { Locator, Page } from "@playwright/test";

/**
 * WHAT A PHONE SCREEN'S DRAWING DOES WRONG, MEASURED IN THE BROWSER (#2655).
 *
 * The shell clips sideways overflow (`overflow-x: clip`), so a figure too wide for its column gives
 * no scrollbar and no error: it is cut, or lies across its neighbour. Each list below is a defect a
 * reader sees, and each entry says which text, so a red run names it. A name cut with an ellipsis
 * is no defect (a figure is): the row's layout chooses that, and `cutNames` only reports it.
 */
export interface FitReport {
  /** How many CSS pixels the page or the shell's scroller is wider than the screen. */
  sideways: number;
  /** Text past the edge of the screen. */
  offScreen: string[];
  /** Text past the edge of the box that paints behind it (a tile, a card). */
  outOfBox: string[];
  /** A figure cut off by a box around it. */
  cutFigures: string[];
  /** A name cut off by a box around it. Reported, not judged. */
  cutNames: string[];
  /** Two different texts drawn over each other. */
  overlaps: string[];
  /** A figure broken over two lines, its sign or symbol on one and its digits on the other. */
  brokenFigures: string[];
  /** Controls that do not answer a thumb over a `TARGET_PX` square centred on them. */
  smallTargets: string[];
  /** Text drawn below `MIN_TEXT_PX`, a chart's scaled labels included. */
  tinyText: string[];
  /** Text below 4.5:1 against what paints behind it (3:1 at a large size). */
  lowContrast: string[];
}

/** The lists a screen must have empty. `cutNames` is a report, and `sideways` a number. */
export const DEFECTS = [
  "offScreen",
  "outOfBox",
  "cutFigures",
  "overlaps",
  "brokenFigures",
  "smallTargets",
  "tinyText",
  "lowContrast",
] as const;

/** Apple's 44 pt, the width of a thumb; WCAG 2.5.5 names the same figure. */
const TARGET_PX = 44;
/** The design system's smallest step, `.label-micro`. */
const MIN_TEXT_PX = 10.5;

/** Walks the shell's scroller to the end and back, so every card has mounted and read. */
export async function settle(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const scroller =
      [...document.querySelectorAll<HTMLElement>("main, main *")].find(
        (el) =>
          el.scrollHeight > el.clientHeight + 4 && getComputedStyle(el).overflowY !== "visible",
      ) ?? document.scrollingElement!;
    const height = scroller.scrollHeight;
    for (let y = 0; y < height; y += 500) {
      scroller.scrollTo(0, y);
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 40));
    }
    scroller.scrollTo(0, 0);
    window.scrollTo(0, 0);
  });
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(350);
}

/** Measures what `scope` holds (a card, two cards), or with none the whole screen and its bars. */
export async function measureFit(page: Page, scope: Locator[] = []): Promise<FitReport> {
  const scopeRoots = (await Promise.all(scope.map((l) => l.elementHandles()))).flat();
  return page.evaluate(
    ({ targetPx, minTextPx, roots }) => {
      const inScope = (el: Element) =>
        roots.length === 0 || roots.some((root) => (root as Element).contains(el));
      const iw = window.innerWidth;
      const say = (s: string | null | undefined) =>
        (s ?? "").replace(/\s+/g, " ").trim().slice(0, 60);
      const shown = (el: Element) => {
        const s = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return s.visibility !== "hidden" && s.display !== "none" && r.width > 0 && r.height > 0;
      };
      const main = document.querySelector("main") ?? document.body;

      /* Any colour the browser reports, as rgba 0-1: a canvas normalises oklch and the like. */
      const canvas = document
        .createElement("canvas")
        .getContext("2d", { willReadFrequently: true })!;
      const rgba = (colour: string): [number, number, number, number] => {
        canvas.clearRect(0, 0, 1, 1);
        canvas.fillStyle = "#000";
        canvas.fillStyle = colour;
        canvas.fillRect(0, 0, 1, 1);
        const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
        return [r! / 255, g! / 255, b! / 255, a! / 255];
      };
      const over = (top: number[], bottom: number[]) =>
        [0, 1, 2].map((i) => top[i]! * top[3]! + bottom[i]! * (1 - top[3]!));
      const luminance = (c: number[]) => {
        const f = (v: number) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        return 0.2126 * f(c[0]!) + 0.7152 * f(c[1]!) + 0.0722 * f(c[2]!);
      };
      /* What paints behind an element, or null where a gradient or an image makes that a guess. */
      const behind = (el: Element): number[] | null => {
        const layers: number[][] = [];
        for (let at: Element | null = el; at; at = at.parentElement) {
          const s = getComputedStyle(at);
          if (s.backgroundImage !== "none") return null;
          const c = rgba(s.backgroundColor);
          if (c[3]! > 0) layers.push(c);
          if (c[3] === 1) break;
        }
        let colour = [1, 1, 1];
        for (const layer of layers.reverse()) colour = over(layer, [...colour, 1]);
        return colour;
      };
      const paintedBox = (el: Element): Element | null => {
        for (let at = el.parentElement; at && at !== main; at = at.parentElement) {
          const s = getComputedStyle(at);
          if (rgba(s.backgroundColor)[3]! > 0 || s.borderLeftWidth !== "0px") return at;
        }
        return null;
      };
      /* The nearest box that clips sideways, and whether the text sits in a sideways scroller. */
      const clipOf = (el: Element) => {
        let clip: Element | null = null;
        for (let at: Element | null = el; at && at !== main; at = at.parentElement) {
          const o = getComputedStyle(at).overflowX;
          if (o === "auto" || o === "scroll") return { clip, scrolls: true };
          if (o !== "visible" && !clip) clip = at;
        }
        return { clip, scrolls: false };
      };
      const hasDigit = (s: string) => /\d/.test(s);

      const report = {
        sideways: Math.max(0, document.documentElement.scrollWidth - iw, main.scrollWidth - iw),
        offScreen: [] as string[],
        outOfBox: [] as string[],
        cutFigures: [] as string[],
        cutNames: [] as string[],
        overlaps: [] as string[],
        brokenFigures: [] as string[],
        smallTargets: [] as string[],
        tinyText: [] as string[],
        lowContrast: [] as string[],
      };

      type Run = { el: Element; text: string; rects: DOMRect[] };
      const inMain: Run[] = [];
      const range = document.createRange();
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const text = say(n.textContent);
        const el = n.parentElement;
        if (!text || !el || !inScope(el) || !shown(el)) continue;
        if (el.closest("script, style, title, noscript")) continue;
        range.selectNodeContents(n);
        const raw = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0);
        if (raw.length === 0) continue;
        const s = getComputedStyle(el);

        const svg = el instanceof SVGGraphicsElement ? el : null;
        const drawn = parseFloat(s.fontSize) * (svg ? Math.abs(svg.getScreenCTM()?.a ?? 1) : 1);
        if (drawn < minTextPx - 0.01) report.tinyText.push(`${text} (${drawn.toFixed(1)}px)`);
        const under = behind(el);
        if (under) {
          const fg = over(rgba(svg ? s.fill : s.color), [...under, 1]);
          const [hi, lo] = [luminance(fg), luminance(under)].sort((a, b) => b - a) as [
            number,
            number,
          ];
          const ratio = (hi + 0.05) / (lo + 0.05);
          const large = drawn >= 24 || (drawn >= 18.66 && Number(s.fontWeight) >= 700);
          // Punctuation alone reads as no text: the brand's dot is a mark.
          if (ratio < (large ? 3 : 4.5) && /[\p{L}\p{N}]/u.test(text)) {
            report.lowContrast.push(`${text} (${ratio.toFixed(2)}:1)`);
          }
        }

        if (!main.contains(el)) continue;
        const left = Math.min(...raw.map((r) => r.left));
        const right = Math.max(...raw.map((r) => r.right));
        const { clip, scrolls } = clipOf(el);
        if (scrolls) continue;
        const span = `${Math.round(left)}..${Math.round(right)}`;
        const c = clip?.getBoundingClientRect();
        if (c && (right > c.right + 0.5 || left < c.left - 0.5)) {
          const line = `${text} (${span} in ${Math.round(c.left)}..${Math.round(c.right)})`;
          (hasDigit(text) ? report.cutFigures : report.cutNames).push(line);
        }
        const shownLeft = c ? Math.max(left, c.left) : left;
        const shownRight = c ? Math.min(right, c.right) : right;
        if (shownRight > iw + 0.5 || shownLeft < -0.5) {
          report.offScreen.push(`${text} (${span} of ${iw})`);
        }
        const box = paintedBox(el);
        if (box && !c) {
          const b = box.getBoundingClientRect();
          if (right > b.right + 0.5 || left < b.left - 0.5) {
            report.outOfBox.push(
              `${text} (${span} in ${Math.round(b.left)}..${Math.round(b.right)})`,
            );
          }
        }
        inMain.push({
          el,
          text,
          rects: raw
            .map((r) => new DOMRect(Math.max(r.left, c?.left ?? r.left), r.top, 0, r.height))
            .map((r, i) => {
              r.width = Math.min(raw[i]!.right, c?.right ?? raw[i]!.right) - r.left;
              return r;
            })
            .filter((r) => r.width > 0),
        });
      }

      for (let i = 0; i < inMain.length; i++) {
        for (let j = i + 1; j < inMain.length; j++) {
          const a = inMain[i]!;
          const b = inMain[j]!;
          if (a.el === b.el) continue;
          const hit = a.rects.some((p) =>
            b.rects.some((q) => {
              const w = Math.min(p.right, q.right) - Math.max(p.left, q.left);
              // A line box is taller than its glyphs: only past 30% of its height do they touch.
              const h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
              return w > 1 && h > 0.3 * Math.min(p.height, q.height);
            }),
          );
          if (hit) report.overlaps.push(`"${a.text}" over "${b.text}"`);
        }
      }

      /* A figure and its sign are often two text nodes of one element, so this reads the element. */
      for (const el of main.querySelectorAll("*")) {
        const own = say(
          [...el.childNodes]
            .filter((n) => n.nodeType === Node.TEXT_NODE)
            .map((n) => n.textContent)
            .join(""),
        );
        if (!own || own.length > 24 || !hasDigit(own) || !/[€$£¥]|[A-Z]{3}|^[−-]/.test(own)) {
          continue;
        }
        if (!inScope(el) || !shown(el)) continue;
        range.selectNodeContents(el);
        const tops = [...range.getClientRects()].filter((r) => r.width > 0).map((r) => r.top);
        if (Math.max(...tops) - Math.min(...tops) > 4) report.brokenFigures.push(own);
      }

      const CONTROLS =
        "button, a[href], input:not([type='hidden']), select, textarea, [role='button'], [role='tab'], [role='switch'], [role='link']";
      for (const el of document.body.querySelectorAll(CONTROLS)) {
        if (!inScope(el) || !shown(el)) continue;
        el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
        const r = el.getBoundingClientRect();
        const [cx, cy] = [r.left + r.width / 2, r.top + r.height / 2];
        const half = targetPx / 2 - 1;
        /* A cross and not the square's corners: a round 44 px button answers inside its circle. */
        const answers = [
          [0, 0],
          [-half, 0],
          [half, 0],
          [0, -half],
          [0, half],
        ].every(([dx, dy]) => {
          const [x, y] = [cx + dx!, cy + dy!];
          if (x < 0 || y < 0 || x >= iw || y >= window.innerHeight) return true;
          const at = document.elementFromPoint(x, y);
          return !!at && (el.contains(at) || at.closest(CONTROLS) === el);
        });
        if (!answers) {
          const name =
            el.getAttribute("aria-label") ?? (say(el.textContent) || el.tagName.toLowerCase());
          report.smallTargets.push(`${name} (${Math.round(r.width)}×${Math.round(r.height)})`);
        }
      }
      return report;
    },
    { targetPx: TARGET_PX, minTextPx: MIN_TEXT_PX, roots: scopeRoots },
  );
}
