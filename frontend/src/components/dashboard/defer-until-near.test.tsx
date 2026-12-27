/**
 * A card below the fold mounts once it comes near AND the first screen has its figures (#2696):
 * its reads never queue in front of the figures on screen, and it is ready before it is scrolled to.
 */
import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { armFirstScreenForTest, stopFirstScreen } from "@/lib/first-screen";
import { DeferUntilNear, forgetCardsNear, NEAR_THE_FOLD } from "./defer-until-near";

const realObserver = window.IntersectionObserver;

/** An observer that reports nothing until `enter()` is called, and remembers its margin. */
function farAway() {
  const seen: { margin?: string; enter?: () => void } = {};
  class FarObserver {
    constructor(cb: IntersectionObserverCallback, options?: IntersectionObserverInit) {
      seen.margin = options?.rootMargin;
      seen.enter = () =>
        cb(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          this as unknown as IntersectionObserver,
        );
    }
    observe = vi.fn();
    unobserve = vi.fn();
    disconnect = vi.fn();
  }
  Object.defineProperty(window, "IntersectionObserver", {
    configurable: true,
    writable: true,
    value: FarObserver,
  });
  return seen;
}

afterEach(() => {
  stopFirstScreen();
  forgetCardsNear();
  Object.defineProperty(window, "IntersectionObserver", {
    configurable: true,
    writable: true,
    value: realObserver,
  });
});

describe("DeferUntilNear", () => {
  it("holds a card near the fold back until the first screen has its figures", () => {
    armFirstScreenForTest();
    render(
      <DeferUntilNear placeholderId="transactions">
        <p data-testid="the-card" />
      </DeferUntilNear>,
    );
    expect(screen.queryByTestId("the-card")).toBeNull();
    expect(document.getElementById("transactions")?.getAttribute("aria-busy")).toBe("true");
    act(() => stopFirstScreen());
    expect(screen.getByTestId("the-card")).toBeInTheDocument();
    expect(document.querySelector("[data-deferred-card]")).toBeNull();
  });

  it("holds a card far below the fold back until it comes within a viewport", () => {
    const observer = farAway();
    render(
      <DeferUntilNear>
        <p data-testid="the-card" />
      </DeferUntilNear>,
    );
    expect(observer.margin).toBe(NEAR_THE_FOLD);
    expect(screen.queryByTestId("the-card")).toBeNull();
    act(() => observer.enter?.());
    expect(screen.getByTestId("the-card")).toBeInTheDocument();
  });

  it("mounts a board card that came near once at once wherever it is drawn again", () => {
    const observer = farAway();
    const first = render(
      <DeferUntilNear card="forecast">
        <p data-testid="the-card" />
      </DeferUntilNear>,
    );
    act(() => observer.enter?.());
    first.unmount();
    render(
      <DeferUntilNear card="forecast">
        <p data-testid="the-card" />
      </DeferUntilNear>,
    );
    expect(screen.getByTestId("the-card")).toBeInTheDocument();
  });
});
