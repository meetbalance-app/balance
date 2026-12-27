/**
 * THE DOTS COVER THE AMOUNTS, AND THE SCREEN REDRAWS — #1090 (F4), her answer of 20 September
 * 2026 and her placement beside the theme, kept on the 21st; the sign is four dots and the
 * glyph is a slide over the amount since her build letter of that evening.
 *
 * Measured: a figure written through `formatEur` inside the I18n provider is covered the moment
 * the eye is pressed and shown again on the second press — the redraw rides the provider's own
 * route, so a component that only reads `t` still gets its figures rewritten; the glyph is the
 * state and the name is the action.
 */
import { renderWithI18n, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAmountsCovered } from "@/lib/amount-mask";
import { useT } from "@/lib/i18n/context";
import { formatEur } from "@/lib/utils";
import { CoverAmountsSwitch } from "./cover-amounts-switch";

function Figure() {
  // Reads `t` and nothing about the covered state: the redraw must reach it anyway.
  const t = useT();
  return <p data-figure="">{`${t("common.cancel")} ${formatEur(12480.15)}`}</p>;
}

beforeEach(() => {
  // Reduced motion: the sign changes at once, which is what these tests measure; the two-step
  // fade is measured in `amount-mask.test.ts`.
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) => ({ matches: query.includes("reduce"), media: query }) as MediaQueryList,
  );
});

afterEach(() => {
  setAmountsCovered(false);
});

describe("the slide in the chrome row", () => {
  it("covers every figure on the screen on one press, and shows them on the next", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <>
        <CoverAmountsSwitch />
        <Figure />
      </>,
    );
    const figure = () => document.querySelector("[data-figure]")!.textContent;
    expect(figure()).toContain("€12,480.15");

    const dots = screen.getByRole("button", { name: "Cover amounts" });
    expect(dots.getAttribute("aria-pressed")).toBe("false");
    // The plate parked left while the figures show; no eye anywhere in the button.
    const plate = () => dots.querySelectorAll("rect")[1]!;
    expect(dots.querySelectorAll("rect")).toHaveLength(2);
    expect(plate().getAttribute("width")).toBe("2.6");
    await user.click(dots);
    expect(figure()).toContain("€••••");
    expect(figure()).not.toContain("12,480");

    const filled = screen.getByRole("button", { name: "Show amounts" });
    expect(filled.getAttribute("aria-pressed")).toBe("true");
    // Slid across: the plate covers the plane, and the plane is still there.
    expect(plate().getAttribute("width")).toBe("9");
    expect(filled.querySelectorAll("rect")).toHaveLength(2);
    expect(document.documentElement.getAttribute("data-amounts-covered")).toBe("on");
    await user.click(filled);
    expect(figure()).toContain("€12,480.15");
  });

  it("changes the sign at once where motion is reduced, and never leaves a flip attribute", async () => {
    // Under reduced motion the decision lands at once and the two-step fade — 140 out, 240 in —
    // is the courtesy that is skipped: no flip attribute is ever set.
    const user = userEvent.setup();
    renderWithI18n(<CoverAmountsSwitch />);
    await user.click(screen.getByRole("button", { name: "Cover amounts" }));
    expect(document.documentElement.getAttribute("data-amounts-covered")).toBe("on");
    expect(document.documentElement.hasAttribute("data-amounts-flip")).toBe(false);
  });
});
