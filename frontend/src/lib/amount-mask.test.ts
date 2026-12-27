/**
 * COVER THE AMOUNTS — #1090 (F4), her answer of 20 September 2026: the symbol or the unit stays,
 * the digits become four dots, always four; the moment survives the tab and not
 * the reload; the formatters do it centrally so every figure that goes through them is covered.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  areAmountsCovered,
  coverFigure,
  setAmountsCovered,
  subscribeAmountsCovered,
} from "./amount-mask";
import {
  formatAxisLabel,
  formatDecimal,
  formatEur,
  formatMoney,
  formatWholeCurrency,
} from "./utils";

/* The two-step fade is a courtesy the module skips under reduced motion; these tests measure the
   decision, so they ask for it — the fade has its own test at the end. */
const reduced = (query: string) =>
  ({ matches: query.includes("reduce"), media: query }) as MediaQueryList;

beforeEach(() => {
  vi.spyOn(window, "matchMedia").mockImplementation(reduced);
  setAmountsCovered(false);
});

afterEach(() => {
  setAmountsCovered(false);
});

describe("her three examples, and the ones around them", () => {
  it("keeps the symbol or the unit and replaces the digits with four dots, whatever the amount", () => {
    expect(coverFigure("€ 12.480,15")).toBe("€ ••••");
    expect(coverFigure("€ 5")).toBe("€ ••••");
    expect(coverFigure("2,1 mnd")).toBe("•••• mnd");
    expect(coverFigure("72/100")).toBe("••••/100");
    expect(coverFigure("1,2K")).toBe("••••K");
    expect(coverFigure("US$ 1,234.56")).toBe("US$ ••••");
  });

  it("keeps the sign — which way, not how much — and leaves a figure without digits alone", () => {
    expect(coverFigure("−€ 1.234,56")).toBe("−€ ••••");
    expect(coverFigure("+€ 214")).toBe("+€ ••••");
    expect(coverFigure("—")).toBe("—");
  });
});

describe("the moment", () => {
  it("is a module flag the document carries as an attribute, and nothing is stored", () => {
    setAmountsCovered(true);
    expect(areAmountsCovered()).toBe(true);
    expect(document.documentElement.getAttribute("data-amounts-covered")).toBe("on");
    expect(window.sessionStorage.length).toBe(0);
    expect(window.localStorage.length).toBe(0);
    setAmountsCovered(false);
    expect(document.documentElement.hasAttribute("data-amounts-covered")).toBe(false);
  });

  it("tells its listeners once per change", () => {
    let calls = 0;
    const off = subscribeAmountsCovered(() => {
      calls += 1;
    });
    setAmountsCovered(true);
    setAmountsCovered(true);
    setAmountsCovered(false);
    off();
    setAmountsCovered(true);
    expect(calls).toBe(2);
  });
});

describe("the formatters cover centrally", () => {
  it("every money and figure formatter answers covered while the moment lasts, and plainly after", () => {
    // In the test's English locale the symbol sits against the digits ("€12,480.15"); what is
    // measured is that the digits went and nothing else did.
    setAmountsCovered(true);
    expect(formatEur(12480.15)).toBe("€••••");
    expect(formatEur(-1234.56, "row")).toBe("−€••••");
    expect(formatEur(214, "row", "EUR", true)).toBe("+€••••");
    expect(formatWholeCurrency(999)).toBe("€••••");
    expect(formatMoney(12.5)).toBe("€••••");
    expect(formatDecimal(2.1)).toBe("••••");
    expect(formatAxisLabel(12000)).toBe("••••K");
    expect(formatEur(null)).toBe("—");
    setAmountsCovered(false);
    expect(formatEur(12480.15)).toBe("€12,480.15");
  });
});

describe("the flip, where motion is allowed — her build letter of 21 September 2026", () => {
  it("lets the digits go first and brings the dots up after, on the two rungs of her ladder", () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) => ({ matches: false, media: query }) as MediaQueryList,
    );
    vi.useFakeTimers();
    try {
      const root = document.documentElement;
      setAmountsCovered(true);
      // The digits are on their way out; the decision has not landed yet.
      expect(root.getAttribute("data-amounts-flip")).toBe("out");
      expect(areAmountsCovered()).toBe(false);
      vi.advanceTimersByTime(140);
      // The sign changed, the dots are coming up.
      expect(areAmountsCovered()).toBe(true);
      expect(root.getAttribute("data-amounts-flip")).toBe("in");
      expect(root.getAttribute("data-amounts-covered")).toBe("on");
      vi.advanceTimersByTime(240);
      expect(root.hasAttribute("data-amounts-flip")).toBe(false);
      // Back, the same two steps.
      setAmountsCovered(false);
      expect(areAmountsCovered()).toBe(true);
      vi.advanceTimersByTime(140);
      expect(areAmountsCovered()).toBe(false);
      vi.advanceTimersByTime(240);
      expect(root.hasAttribute("data-amounts-flip")).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });
});
