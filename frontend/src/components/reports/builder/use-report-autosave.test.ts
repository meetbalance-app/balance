/**
 * THE VERSION CLOSES ON THE REPORT THAT WAS LEFT — her §19: a version closes "bij het verlaten van
 * het rapport, of als iemand anders het bewerken overneemt".
 *
 * Measured 13 September (status readers, §19 rows 9 and 10): the hook wrote its refs during the
 * render, so when the canvas switched from X to Y the leave cleanup ran with Y's closer and Y's
 * structure in hand — a version closed on the report that was OPENED, and a change younger than
 * the ninety seconds compared X's last structure to X's first and closed nothing. And a takeover
 * closed nothing at all; the comment in `reports.py` promised it did.
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useReportAutosave } from "./use-report-autosave";

function props(
  reportKey: string,
  structural: string,
  closeVersion: () => Promise<void>,
  lost = false,
) {
  return {
    reportKey,
    signature: structural,
    structural,
    enabled: true,
    initialSavedAt: null,
    save: async () => {},
    closeVersion,
    lost,
  };
}

describe("which report the version closes on", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("leaving report X closes X's version, never one on report Y", async () => {
    const closeX = vi.fn().mockResolvedValue(undefined);
    const closeY = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook((p: ReturnType<typeof props>) => useReportAutosave(p), {
      initialProps: props("X", "x-first", closeX),
    });
    // A structural change on X, younger than the ninety seconds of quiet.
    rerender(props("X", "x-changed", closeX));
    await act(async () => {
      await Promise.resolve();
    });
    expect(closeX, "nothing closes before the quiet or the leaving").not.toHaveBeenCalled();

    // The canvas switches to Y.
    rerender(props("Y", "y-first", closeY));
    await act(async () => {
      await Promise.resolve();
    });
    expect(closeX, "the report that was left closes its version").toHaveBeenCalledTimes(1);
    expect(closeY, "the report that was opened has nothing to close").not.toHaveBeenCalled();
  });

  it("a takeover closes the version this window was working on", async () => {
    const close = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook((p: ReturnType<typeof props>) => useReportAutosave(p), {
      initialProps: props("X", "x-first", close),
    });
    rerender(props("X", "x-changed", close));
    rerender(props("X", "x-changed", close, true));
    await act(async () => {
      await Promise.resolve();
    });
    expect(close, "the session ended, as leaving ends it").toHaveBeenCalledTimes(1);

    // The loss is one event: staying lost does not close again, and neither does the quiet.
    rerender(props("X", "x-changed", close, true));
    await act(async () => {
      vi.advanceTimersByTime(90_000);
      await Promise.resolve();
    });
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("a takeover with nothing structural changed closes nothing", async () => {
    const close = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook((p: ReturnType<typeof props>) => useReportAutosave(p), {
      initialProps: props("X", "x-first", close),
    });
    rerender(props("X", "x-first", close, true));
    await act(async () => {
      await Promise.resolve();
    });
    expect(close, "a text-only session is not a version (§19)").not.toHaveBeenCalled();
  });
});

describe("when the save is sent", () => {
  function typed(signature: string, save: () => Promise<void>) {
    // A new function on every render, as the builder passes it.
    return { ...props("X", "same-structure", vi.fn()), signature, save: () => save() };
  }

  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is 800ms after the change, no sooner and no later", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { rerender, result } = renderHook((p: ReturnType<typeof typed>) => useReportAutosave(p), {
      initialProps: typed("first", save),
    });
    rerender(typed("edited", save));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(799);
    });
    expect(save, "the debounce still runs").not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(save, "the debounce is over").toHaveBeenCalledTimes(1);
    expect(result.current.status.kind).toBe("saved");
  });

  it("starts over on another change, and a render that changed nothing does not put it off", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook((p: ReturnType<typeof typed>) => useReportAutosave(p), {
      initialProps: typed("first", save),
    });
    rerender(typed("edited", save));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    rerender(typed("edited again", save));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(799);
    });
    expect(save, "the second change restarted the 800ms").not.toHaveBeenCalled();

    // The same state rendered again, as a new block's render does: the timer stands.
    rerender(typed("edited again", save));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(save, "one save, for the last change").toHaveBeenCalledTimes(1);
  });
});
