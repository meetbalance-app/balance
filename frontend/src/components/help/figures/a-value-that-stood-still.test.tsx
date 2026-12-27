import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ageLabel } from "@/components/settings/sections/assets";
import { translate } from "@/lib/i18n/translate";

import { AValueThatStoodStill } from "./a-value-that-stood-still";

/**
 * The drawing quotes one thing the app shows: the pill in the entry's Value history. It is held
 * to the app's own words for a value 36 months old, so a reworded pill fails here rather than
 * leaving the help drawing a mark the reader will never find.
 */
describe("the drawing of a value that stood still", () => {
  const t: Parameters<typeof ageLabel>[1] = (key, vars) => translate("en", key, vars);

  it("shows the pill the app shows for a mortgage entered three years ago", () => {
    const pill = ageLabel(36, t);
    const { container } = render(<AValueThatStoodStill />);
    const texts = Array.from(container.querySelectorAll("text")).map((el) => el.textContent);

    expect(texts).toContain(pill);
    expect(container.querySelector("desc")?.textContent).toContain(pill);
  });
});

/**
 * HER CORRECTION OF 5 OCTOBER 2026 (#2130): the gap is no blue, which appears nowhere else in
 * Balance and reads as a new kind. It is debt standing too high, so it takes clay, the tone of a
 * debt in the bar, at low opacity: about 14% in light and 22% in dark. Its label is in the first
 * ink, the line under it in the second.
 */
describe("the gap the entry leaves", () => {
  const drawn = () => render(<AValueThatStoodStill />).container;
  const textOf = (container: HTMLElement, words: string) =>
    Array.from(container.querySelectorAll("text")).find((el) => el.textContent === words);

  it("is filled in clay at a low opacity, lighter in light than in dark", () => {
    const gap = Array.from(drawn().querySelectorAll("path")).find((el) =>
      (el.getAttribute("d") ?? "").endsWith("Z"),
    );
    expect(gap, "the gap is the one closed path").toBeTruthy();
    const style = gap!.getAttribute("style") ?? "";
    expect(style).toContain("--c-expense");
    expect(style).not.toContain("fig-worth");
    expect(gap!.getAttribute("fill-opacity")).toBe("0.14");
    expect(gap!.getAttribute("class") ?? "").toContain("dark:[fill-opacity:0.22]");
  });

  it("names the gap in the first ink and explains it in the second", () => {
    const container = drawn();
    const label = textOf(container, "What your net worth gets wrong");
    const line = textOf(container, "paid off, but still counted as debt");
    expect(label?.getAttribute("style") ?? "").toContain("--c-text-primary");
    expect(line?.getAttribute("style") ?? "").toContain("--c-text-secondary");
  });
});
