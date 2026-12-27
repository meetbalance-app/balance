/**
 * Zen is the board's default — the owner's decision of 13 September 2026 — and the three places
 * that read the stored value agree on what it means.
 *
 * THE KEY BEING ABSENT IS THE CASE THAT MATTERS. A fresh install has nothing stored, on either
 * side, and the old read (`=== "1"`) made that the full board. The rule is now one function,
 * `restFromStored`, and only an explicit "0" — what the pill's "Everything" half writes — is the
 * full board. The no-flash stamp in `app/layout.tsx` cannot import a function into an inline
 * script, so it types the same comparison, and the source assertion below keeps the two together.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: {
    preferences: {
      read: () => Promise.resolve({ items: {} }),
      write: () => Promise.resolve({ items: {} }),
    },
  },
}));

import { RestModeProvider, useRestMode } from "./use-rest-mode";
import { REST_STORAGE_KEY, restFromStored } from "@/lib/rest";
import { renderWithI18n } from "@/test/render";

describe("what a stored value means", () => {
  it("absent is Zen, and so is anything that is not the full board's own mark", () => {
    expect(restFromStored(null)).toBe(true);
    expect(restFromStored("1")).toBe(true);
    expect(restFromStored("")).toBe(true);
    expect(restFromStored("0")).toBe(false);
  });
});

describe("the provider", () => {
  it("rests on a fresh install, before and after it has read storage", async () => {
    const { result } = renderHook(() => useRestMode(), { wrapper: RestModeProvider });
    expect(result.current.rest, "the first frame is the default").toBe(true);
    await waitFor(() => expect(document.documentElement.dataset.rest).toBe("on"));
    expect(result.current.rest).toBe(true);
  });

  it("starts at Zen on the very first render, before any effect has run", () => {
    /* `renderHook` returns after the mount effect has been flushed, so `result.current` above is
       the corrected value and would read the same with `useState(false)`. What the first painted
       frame — and `CardDetail`'s collapse seed — take is the value of the FIRST render, so a probe
       records every value it is rendered with and the first one is the assertion. */
    const seen: boolean[] = [];
    function Probe() {
      seen.push(useRestMode().rest);
      return null;
    }
    const { unmount } = renderWithI18n(
      <RestModeProvider>
        <Probe />
      </RestModeProvider>,
    );
    expect(seen[0], "a fresh install's first frame is Zen, not a full board that collapses").toBe(
      true,
    );
    unmount();
  });

  it("honours the reader who chose Everything", async () => {
    window.localStorage.setItem(REST_STORAGE_KEY, "0");
    const { result } = renderHook(() => useRestMode(), { wrapper: RestModeProvider });
    await waitFor(() => expect(result.current.rest).toBe(false));
    expect(document.documentElement.dataset.rest).toBe("off");
  });

  it("writes the full board as an explicit mark, so the next load can tell it from nothing", async () => {
    const { result } = renderHook(() => useRestMode(), { wrapper: RestModeProvider });
    await waitFor(() => expect(document.documentElement.dataset.rest).toBe("on"));
    act(() => result.current.setRest(false));
    expect(window.localStorage.getItem(REST_STORAGE_KEY)).toBe("0");
    act(() => result.current.setRest(true));
    expect(window.localStorage.getItem(REST_STORAGE_KEY)).toBe("1");
  });
});

describe("the no-flash stamp reads the same key by the same rule", () => {
  const layout = readFileSync(join(process.cwd(), "src/app/layout.tsx"), "utf8");

  it("takes the key from a module with no client directive", () => {
    expect(layout).toMatch(/import \{ REST_STORAGE_KEY \} from "@\/lib\/rest";/);
    expect(readFileSync(join(process.cwd(), "src/lib/rest.ts"), "utf8")).not.toMatch(
      /^\s*["']use client["']/m,
    );
    expect(layout).toContain("localStorage.getItem(${JSON.stringify(REST_STORAGE_KEY)})");
    expect(REST_STORAGE_KEY).toBe("balance.dashboard.rest");
  });

  it('stamps "off" only for "0", and "on" for everything else including a blocked storage', () => {
    expect(layout).toContain('document.documentElement.dataset.rest=r==="0"?"off":"on"');
    // The read is inside its own try; the stamp is outside it, so a browser with storage blocked
    // still gets the default rather than no attribute at all.
    expect(layout).toMatch(/var r=null;try\{r=localStorage\.getItem\(.*?\)\}catch\(e\)\{\}/);
  });
});
