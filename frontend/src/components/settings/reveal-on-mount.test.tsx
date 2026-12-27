import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RevealOnMount } from "./reveal-on-mount";

/**
 * THE OWNER, 19 SEPTEMBER 2026: a form that opens out of view has not opened. The marker scrolls
 * its parent into view on mount — only when the parent is not wholly inside the viewport.
 */

function host(rect: { top: number; bottom: number }) {
  const scrollIntoView = vi.fn();
  const Host = () => (
    <section
      ref={(el) => {
        if (!el) return;
        el.getBoundingClientRect = () => ({
          ...rect,
          left: 0,
          right: 0,
          width: 0,
          height: 0,
          x: 0,
          y: 0,
          toJSON: () => ({}),
        });
        el.scrollIntoView = scrollIntoView;
      }}
    >
      <RevealOnMount />
    </section>
  );
  return { Host, scrollIntoView };
}

afterEach(() => {
  Object.defineProperty(window, "innerHeight", { value: 768, configurable: true });
});

describe("a card that opens out of view is brought into it", () => {
  it("scrolls the parent when it lies below the fold", () => {
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
    const { Host, scrollIntoView } = host({ top: 1200, bottom: 1500 });
    render(<Host />);
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "nearest" });
  });

  it("leaves a parent that is already wholly visible where it is", () => {
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
    const { Host, scrollIntoView } = host({ top: 100, bottom: 400 });
    render(<Host />);
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it("scrolls when the parent's foot is cut off, even if its head is on screen", () => {
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
    const { Host, scrollIntoView } = host({ top: 600, bottom: 950 });
    render(<Host />);
    expect(scrollIntoView).toHaveBeenCalled();
  });
});
