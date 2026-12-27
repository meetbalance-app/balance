import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDebouncedValue } from "./use-debounced-value";

/**
 * What a search sends waits for the typing to rest (#1389): one request per pause, not one per
 * letter. Fake timers, because the whole subject is when the value arrives.
 */
describe("useDebouncedValue", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("hands back the first value at once", () => {
    // A search that arrives with the screen — a link, the session's memory — is not held back.
    const { result } = renderHook(() => useDebouncedValue("albert", 250));
    expect(result.current).toBe("albert");
  });

  it("holds a changing value until it has rested, then hands back the last one", () => {
    const { result, rerender } = renderHook(({ value }) => useDebouncedValue(value, 250), {
      initialProps: { value: "" },
    });
    rerender({ value: "h" });
    act(() => void vi.advanceTimersByTime(100));
    rerender({ value: "he" });
    act(() => void vi.advanceTimersByTime(249));
    expect(result.current).toBe("");
    act(() => void vi.advanceTimersByTime(1));
    expect(result.current).toBe("he");
  });
});
