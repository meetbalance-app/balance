import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PullToRefresh, hardScrollReset } from "./pull-to-refresh";

/**
 * A PULL MEANS "GET ME FRESH NUMBERS", AND IT MEANT "THROW THIS SESSION AWAY".
 *
 * Two defects in one gesture, both reported by a tester as "the screen jumps away".
 *
 * The guard that decided whether a pull had started was `window.scrollY > 0` — and this app makes
 * `html` and `body` `overflow: hidden` (a deliberate iOS `position: fixed` workaround), so
 * `window.scrollY` is permanently 0 and the guard could never fire. A downward drag starting on
 * the header or the bottom tab bar therefore armed the pull, and ~91px of travel later the app
 * called `window.location.reload()` — discarding filters, search text and any open sheet.
 *
 * These pin both halves: the gesture only arms at the top of a real scrolling container, and
 * completing it refetches instead of reloading.
 */
const THRESHOLD_TRAVEL = 200; // comfortably past the ~91px the damping curve needs

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(qc, "invalidateQueries").mockResolvedValue(undefined);

  const chrome = document.createElement("header");
  const scroller = document.createElement("main");
  const row = document.createElement("div");
  scroller.appendChild(row);
  document.body.append(chrome, scroller);
  // jsdom computes no layout, so overflowY has to be stated for `getComputedStyle` to see it.
  scroller.style.overflowY = "auto";

  render(
    <QueryClientProvider client={qc}>
      <PullToRefresh />
    </QueryClientProvider>,
  );
  return { invalidate, chrome, scroller, row };
}

/* Dispatched ON the element, not on `document` with a `target` in the init: Testing Library
   treats an init `target` as "assign these properties to the element", so the handler would have
   seen `document` and found no scrolling ancestor — which made three of these four tests pass for
   the wrong reason. Touch events bubble, so the document-level listeners still receive them. */
function drag(target: Element, distance: number) {
  fireEvent.touchStart(target, { touches: [{ clientY: 0, clientX: 0 }] });
  fireEvent.touchMove(target, { touches: [{ clientY: distance, clientX: 0 }] });
  fireEvent.touchEnd(target, { touches: [] });
}

describe("PullToRefresh", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    vi.restoreAllMocks();
    // Installed BEFORE the gesture, or the 300ms timer it schedules is a real one and advancing
    // fake time afterwards controls nothing — which is how the first draft of this file passed
    // three tests and failed the one that mattered.
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  const settle = () => act(() => vi.advanceTimersByTime(400));

  it("refetches instead of reloading the document", () => {
    const { invalidate, row, scroller } = setup();
    scroller.scrollTop = 0;

    drag(row, THRESHOLD_TRAVEL);
    settle();

    expect(invalidate).toHaveBeenCalled();
  });

  it("does not arm on the chrome, where there is nothing to pull", () => {
    const { invalidate, chrome } = setup();

    drag(chrome, THRESHOLD_TRAVEL);
    settle();

    expect(invalidate).not.toHaveBeenCalled();
  });

  it("does not arm partway down a list — that pull belongs to the list", () => {
    const { invalidate, row, scroller } = setup();
    scroller.scrollTop = 240;

    drag(row, THRESHOLD_TRAVEL);
    settle();

    expect(invalidate).not.toHaveBeenCalled();
  });

  it("ignores a drag that never reaches the threshold", () => {
    const { invalidate, row, scroller } = setup();
    scroller.scrollTop = 0;

    drag(row, 20);
    settle();

    expect(invalidate).not.toHaveBeenCalled();
  });
});

/**
 * A BLUR THREW THE PAGE TO THE TOP, ON EVERY SCREEN WITH A FORM.
 *
 * The component keeps a document-wide `focusout` listener (and a `visibilitychange` one) that
 * scroll the window to 0 — an iOS fix for the offset the keyboard leaves behind, written when the
 * document could not scroll at any width. Since the ground change of 11 September 2026 the
 * document scrolls from 768px up, and the tester of 20 September 2026 met the result: "ik druk op
 * opslaan en zoef, de pagina zoeft naar boven". Measured: scrollY 495 → 0 on a click beside a
 * settings field.
 *
 * These pin the gate: the resets fire only while the phone shell's viewport lock is in force,
 * asked of the same media query the CSS lock uses.
 */
describe("the scroll reset on blur", () => {
  const scrollTo = () => window.scrollTo as unknown as ReturnType<typeof vi.fn>;

  function widthIsPhone(matches: boolean) {
    window.matchMedia = ((query: string) =>
      ({
        matches,
        media: query,
        onchange: null,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }) as unknown as MediaQueryList) as typeof window.matchMedia;
  }

  function blurAnInput() {
    const input = document.createElement("input");
    document.body.appendChild(input);
    fireEvent.focusOut(input);
    // The reset is a 100ms timer; the test owns the clock (see `beforeEach` above).
    act(() => vi.advanceTimersByTime(200));
  }

  beforeEach(() => {
    document.body.innerHTML = "";
    vi.useFakeTimers();
    scrollTo().mockClear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("leaves a desktop page where the reader scrolled it", () => {
    widthIsPhone(false);
    setup();

    blurAnInput();

    expect(scrollTo()).not.toHaveBeenCalled();
  });

  it("still resets the pinned document of the phone shell", () => {
    widthIsPhone(true);
    setup();

    blurAnInput();

    expect(scrollTo()).toHaveBeenCalledWith(expect.objectContaining({ top: 0 }));
  });

  function tabComesBack() {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    fireEvent(document, new Event("visibilitychange"));
    act(() => vi.advanceTimersByTime(200));
  }

  it("does not reset a desktop page when its tab comes back into view", () => {
    widthIsPhone(false);
    setup();

    tabComesBack();

    expect(scrollTo()).not.toHaveBeenCalled();
  });

  /* The other side of the previous test: without it, "not called" could not tell a gate that
     returned early from a listener that was never installed. */
  it("still resets the phone shell when its tab comes back into view", () => {
    widthIsPhone(true);
    setup();

    tabComesBack();

    expect(scrollTo()).toHaveBeenCalledWith(expect.objectContaining({ top: 0 }));
  });

  /* The gate lives in `hardScrollReset` itself, so a caller outside this file — the app-lock
     gate after a passkey unlock — is covered without being touched. */
  it("is decided by the reset, so every caller is covered", () => {
    widthIsPhone(false);

    hardScrollReset(0);
    act(() => vi.advanceTimersByTime(50));

    expect(scrollTo()).not.toHaveBeenCalled();
  });
});
