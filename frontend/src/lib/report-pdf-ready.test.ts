/**
 * The renderer's readiness predicate, held against the DOM recharts actually produces.
 *
 * WHY THIS TEST EXISTS. The predicate was written for recharts 2, where a chart's wrapper sat
 * directly in its ResponsiveContainer, and it asked the wrapper to be within a pixel of its
 * PARENT. recharts 3 (#881, 6 September) puts a 0x0 sizing div between the two, so the wrapper
 * could never match its parent and every mailed report with a chart in it waited twelve seconds
 * and failed — found on the review stack a week later, by a measurement of something else
 * (`meet-zendroute`, 13 September). The render is mocked in every other test, which is why a
 * week could pass. This one builds both shapes and asks the predicate the same question the
 * headless page is asked.
 *
 * jsdom lays nothing out, so the boxes are stated: `clientWidth` and `offsetWidth` are defined on
 * the elements the way the browser would report them.
 */
import { afterEach, describe, expect, it } from "vitest";

import { previewIsReady } from "./report-pdf-finish";

function box(el: HTMLElement, width: number, height: number): HTMLElement {
  for (const [name, value] of [
    ["clientWidth", width],
    ["clientHeight", height],
    ["offsetWidth", width],
    ["offsetHeight", height],
  ] as const) {
    Object.defineProperty(el, name, { configurable: true, get: () => value });
  }
  return el;
}

function root(): HTMLElement {
  const el = box(document.createElement("div"), 688, 1147);
  el.id = "report-builder-print-target";
  document.body.appendChild(el);
  return el;
}

/** recharts 3: container > a 0x0 sizing div > the wrapper. */
function chartV3(parent: HTMLElement, wrapperWidth: number, containerWidth = 318) {
  const container = box(document.createElement("div"), containerWidth, 300);
  container.className = "recharts-responsive-container";
  const sizer = box(document.createElement("div"), 0, 0);
  const wrapper = box(document.createElement("div"), wrapperWidth, 300);
  wrapper.className = "recharts-wrapper";
  sizer.appendChild(wrapper);
  container.appendChild(sizer);
  parent.appendChild(container);
}

/** recharts 2: container > the wrapper. */
function chartV2(parent: HTMLElement, wrapperWidth: number, containerWidth = 318) {
  const container = box(document.createElement("div"), containerWidth, 300);
  container.className = "recharts-responsive-container";
  const wrapper = box(document.createElement("div"), wrapperWidth, 300);
  wrapper.className = "recharts-wrapper";
  container.appendChild(wrapper);
  parent.appendChild(container);
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("previewIsReady", () => {
  it("is not ready without the print target", () => {
    expect(previewIsReady(true)).toBe(false);
  });

  it("is ready when a recharts 3 chart fills its container, past the 0x0 sizing div", () => {
    chartV3(root(), 318);
    expect(previewIsReady(true)).toBe(true);
  });

  it("waits while a recharts 3 chart still carries a stale width", () => {
    chartV3(root(), 250);
    expect(previewIsReady(true)).toBe(false);
  });

  it("still reads the recharts 2 shape", () => {
    chartV2(root(), 318);
    expect(previewIsReady(true)).toBe(true);
    document.body.innerHTML = "";
    chartV2(root(), 250);
    expect(previewIsReady(true)).toBe(false);
  });

  it("does not wait for a reflow on the snapshot route, whatever the widths", () => {
    chartV3(root(), 250);
    expect(previewIsReady(false)).toBe(true);
  });
});
