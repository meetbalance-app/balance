/**
 * THE BUILDER'S CHROME STANDS UNDER THE BRAND BAR, NOT BEHIND IT.
 *
 * Since 11 September the document scrolls and the brand bar is sticky at 77px in the same flow.
 * Band 2 (filter · period · PDF · ··· · Bijwerken) was `sticky top-0` and the page-chip row
 * `sticky top-[52px]` — her bar's height, not ours — so on the first scroll the band slid behind
 * the bar (z-20 under z-50) and the row lost its top 25px. Measured on :3010 on 13 September.
 * Every offset now reads the document's own variables: `--brand-bar` from the stylesheet and
 * `--band-2`, which the band publishes from its measured height so a wrapped band pushes what
 * stands under it. jsdom lays nothing out, so what is asserted is the WIRING: the offsets are
 * the variables, and the band writes the one it owns.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { renderWithI18n } from "@/test/render";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  return mocked;
});

import { ReportBuilderStudio } from "./report-builder-studio";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/accounts": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
    "/api/v1/region": NO_ANSWER,
  }),
);

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

afterEach(() => {
  document.documentElement.style.removeProperty("--band-2");
});

describe("the builder's sticky bands offset from the brand bar", () => {
  it("band 2 sticks under the bar and publishes its height; the chip row and the rail read both", () => {
    const view = renderWithI18n(<ReportBuilderStudio />);
    const band = document.querySelector("section.sticky");
    expect(band?.className, "band 2 sticks at the bar's own height").toContain(
      "top-[var(--brand-bar)]",
    );
    expect(
      document.documentElement.style.getPropertyValue("--band-2"),
      "the band publishes its height for the surfaces under it",
    ).toMatch(/^\d+px$/);
    /* jsdom has no width, so the lanes stack and the rail is `under` — the side rail's offset
       is asserted where it is written, below, because the branch cannot be reached here. */
    const rail = document.querySelector<HTMLElement>("[data-builder-lane]");
    expect(rail?.getAttribute("data-builder-lane")).toBe("under");
    view.unmount();
    expect(
      document.documentElement.style.getPropertyValue("--band-2"),
      "and takes it away when it leaves",
    ).toBe("");
  });

  it("band 2 stands above the floating inspector, so its menu is never covered", () => {
    /* Measured by the e2e chain, 13 September: at z-20 under an inspector at z-30 the `···`
       menu's "Download Excel" resolved, visible, and the click landed on the inspector. */
    const pane = readFileSync(
      resolve(process.cwd(), "src/components/reports/builder/render-preview-pane.tsx"),
      "utf8",
    );
    const inspector = readFileSync(
      resolve(process.cwd(), "src/components/reports/builder/floating-inspector.tsx"),
      "utf8",
    );
    const band = /className="sticky top-\[var\(--brand-bar\)\] z-(\d+)/.exec(pane);
    const panel = /"z-(\d+) rounded-card border/.exec(inspector);
    expect(band && panel, "both z-indexes are where this test reads them").toBeTruthy();
    expect(
      Number(band![1]),
      "the toolbar above the panel that floats over the paper",
    ).toBeGreaterThan(Number(panel![1]));
    expect(Number(band![1]), "and under the brand bar (z-50)").toBeLessThan(50);
  });

  it("the stylesheet defines the bar's height once, and the side rail and chip row read it", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/globals.css"), "utf8");
    expect(css, "22 + 40 + 15, as the header builds it").toMatch(
      /--brand-bar:\s*calc\(77px \+ env\(safe-area-inset-top, 0px\)\)/,
    );
    const studio = readFileSync(
      resolve(process.cwd(), "src/components/reports/builder/report-builder-studio.tsx"),
      "utf8",
    );
    expect(studio).toContain('top: "calc(var(--brand-bar) + var(--band-2, 55px) + 8px)"');
    const canvas = readFileSync(
      resolve(process.cwd(), "src/components/reports/builder/layout-grid-canvas.tsx"),
      "utf8",
    );
    expect(canvas).toContain('top: "calc(var(--brand-bar) + var(--band-2, 55px))"');
    expect(canvas, "no offset of its own is left").not.toMatch(/sticky top-\[\d+px\]/);
    expect(studio).not.toMatch(/sticky top-\[\d+px\]/);
  });
});
