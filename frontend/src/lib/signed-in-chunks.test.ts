import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  heldSignedInAnswers,
  preloadWhenSignedIn,
  resetSignedInPreloadsForTest,
  startSignedInPreloads,
  startSignedInPreloadsWhenIdle,
} from "./signed-in-chunks";

beforeEach(() => {
  resetSignedInPreloadsForTest();
  window.localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the signed-in preloads", () => {
  it("wait for the start, then run each loader once, side by side", () => {
    const layout = vi.fn(() => Promise.resolve());
    const page = vi.fn(() => Promise.resolve());
    preloadWhenSignedIn(layout);
    preloadWhenSignedIn(page);
    expect(layout).not.toHaveBeenCalled();
    expect(page).not.toHaveBeenCalled();
    startSignedInPreloads();
    startSignedInPreloads();
    expect(layout).toHaveBeenCalledTimes(1);
    expect(page).toHaveBeenCalledTimes(1);
  });

  it("run a loader handed in after the start at once", () => {
    startSignedInPreloads();
    const late = vi.fn(() => Promise.resolve());
    preloadWhenSignedIn(late);
    expect(late).toHaveBeenCalledTimes(1);
  });

  it("swallow a failed fetch, which the boundary asks for again when it renders", async () => {
    const failed = vi.fn(() => Promise.reject(new Error("chunk")));
    preloadWhenSignedIn(failed);
    expect(() => startSignedInPreloads()).not.toThrow();
    await Promise.resolve();
    expect(failed).toHaveBeenCalledTimes(1);
  });

  it("on the sign-in screen, wait for the load and an idle moment, and can be cancelled", () => {
    vi.useFakeTimers();
    vi.stubGlobal("requestIdleCallback", undefined);
    const load = vi.fn(() => Promise.resolve());
    preloadWhenSignedIn(load);
    vi.spyOn(document, "readyState", "get").mockReturnValue("loading");
    const cancel = startSignedInPreloadsWhenIdle();
    vi.advanceTimersByTime(5000);
    expect(load).not.toHaveBeenCalled();
    window.dispatchEvent(new Event("load"));
    expect(load).not.toHaveBeenCalled();
    vi.advanceTimersByTime(200);
    expect(load).toHaveBeenCalledTimes(1);
    cancel();
  });

  it("start nothing once cancelled before the idle moment", () => {
    vi.useFakeTimers();
    vi.stubGlobal("requestIdleCallback", undefined);
    const load = vi.fn(() => Promise.resolve());
    preloadWhenSignedIn(load);
    vi.spyOn(document, "readyState", "get").mockReturnValue("complete");
    const cancel = startSignedInPreloadsWhenIdle();
    cancel();
    vi.advanceTimersByTime(5000);
    expect(load).not.toHaveBeenCalled();
  });
});

describe("whether this browser held a signed-in session's answers", () => {
  const store = (clientState: unknown) =>
    window.localStorage.setItem(
      "balance-rq-cache",
      JSON.stringify({ buster: "b", timestamp: 1, clientState }),
    );

  it("says no with no stored cache, and with the empty one a signed-out start leaves", () => {
    expect(heldSignedInAnswers()).toBe(false);
    store({ mutations: [], queries: [] });
    expect(heldSignedInAnswers()).toBe(false);
  });

  it("says yes when the stored cache holds a query", () => {
    store({ mutations: [], queries: [{ queryKey: ["accounts"] }] });
    expect(heldSignedInAnswers()).toBe(true);
  });

  it("says no to a stored value it cannot read, and when storage refuses", () => {
    window.localStorage.setItem("balance-rq-cache", "{not json");
    expect(heldSignedInAnswers()).toBe(false);
    window.localStorage.removeItem("balance-rq-cache");
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(heldSignedInAnswers()).toBe(false);
  });
});
