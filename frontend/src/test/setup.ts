import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { assertNoUnmockedFetch, networkBrake } from "./network-brake";
import { stopFirstScreen } from "@/lib/first-screen";

// The first load's bundle (#2696) is off: a test reads its routes one by one, as every load but the
// first one of `/` does. `lib/first-screen.test.ts` arms it for its own tests.
stopFirstScreen();

// Force the source locale (EN) in tests: I18nProvider detects navigator.language
// and would otherwise pick whatever jsdom defaults to, making assertions
// on translated strings unpredictable.
Object.defineProperty(window.navigator, "language", {
  configurable: true,
  value: "en-US",
});

// IntersectionObserver is not available in jsdom. The mock reports the element
// as immediately in view so in-view-gated content (charts, budget bars) renders.
class MockIntersectionObserver {
  constructor(private cb: IntersectionObserverCallback) {}
  observe = (el: Element) => {
    this.cb(
      [{ isIntersecting: true, target: el } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    );
  };
  unobserve = vi.fn();
  disconnect = vi.fn();
}
Object.defineProperty(window, "IntersectionObserver", {
  writable: true,
  configurable: true,
  value: MockIntersectionObserver,
});

// scrollTo is not implemented in jsdom — silence the "Not implemented" noise.
Object.defineProperty(window, "scrollTo", {
  writable: true,
  configurable: true,
  value: vi.fn(),
});

// matchMedia is not implemented in jsdom (used for responsive breakpoints).
Object.defineProperty(window, "matchMedia", {
  writable: true,
  configurable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }),
});

// scrollIntoView is not implemented in jsdom. Any list that keeps its active row in view calls
// it — the category picker does on every arrow key — and an unimplemented method is a TypeError,
// not a no-op, so the component crashes rather than degrading.
Object.defineProperty(Element.prototype, "scrollIntoView", {
  writable: true,
  configurable: true,
  value: vi.fn(),
});

// The Pointer Capture API is not implemented in jsdom either, and Radix's Select reaches for it on
// the very first pointerdown — so opening a select threw a TypeError before any assertion could
// run, and the failure read as "the option does not exist" rather than "the list never opened".
// Same shape as scrollIntoView above: an unimplemented method is a crash, not a no-op.
for (const method of ["hasPointerCapture", "setPointerCapture", "releasePointerCapture"] as const) {
  Object.defineProperty(Element.prototype, method, {
    writable: true,
    configurable: true,
    value: vi.fn(() => false),
  });
}

// NO TEST REACHES A NETWORK (#1907): a fetch nobody mocked asked the live app on this box's :3000.
// The brake refuses it at once and the `afterEach` below fails the test that made it, by name and
// URL (`network-brake.ts`). A test's own `vi.stubGlobal` or `vi.spyOn` sits on top of it, and
// `vi.restoreAllMocks` puts the brake back.
Object.defineProperty(globalThis, "fetch", {
  writable: true,
  configurable: true,
  value: networkBrake(globalThis.fetch),
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
  assertNoUnmockedFetch();
});
