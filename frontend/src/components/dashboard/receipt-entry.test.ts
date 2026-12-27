/**
 * The receipt control lives on the phone, and only there (#513).
 *
 * #480 FIXED HALF OF THIS AND THE OTHER HALF IS WHY THIS FILE CHANGED. That issue said two
 * things: the button carried `sm:hidden` while `dashboard-page.tsx` only ever renders from 768px
 * up — so it was hidden at every width it was drawn at — and the phone shell had no equivalent.
 * Removing `sm:hidden` answered the first and put a camera button on the desktop, which is the
 * one surface that cannot open a camera: `capture="environment"` is a no-op there, so it degrades
 * to a file picker that reaches the Receipt inbox worse than Settings already does.
 *
 * SO THE RULE IS A PLACE, NOT A BREAKPOINT. The shell decides where this draws — `auth-gate.tsx`
 * hands to the phone shell below 768px and to the desktop above it — and a responsive-hidden
 * class inside the control would be a second, contradicting answer to the same question. That is
 * exactly how #480 happened, so it is asserted rather than described.
 *
 * SOURCE-READ, LIKE THE ONE IT REPLACES: rendering the phone dashboard needs the whole app shell
 * and every query behind it. Comments are stripped before matching, so a note explaining why a
 * class is absent cannot read as the class being present.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

// A MISSING FILE READS AS EMPTY rather than throwing. An import-time crash fails the run without
// saying which rule broke — "no tests" and "four assertions failed" look the same in CI and mean
// very different things. Empty content fails each assertion with its own sentence.
const src = (rel: string) => {
  try {
    return readFileSync(join(process.cwd(), "src", rel), "utf8")
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/^\s*\/\/.*$/gm, "");
  } catch {
    return "";
  }
};

const desktop = src("components/dashboard/dashboard-page.tsx");
const phone = src("components/mobile/mobile-shell.tsx");
const control = src("components/dashboard/receipt-quick-scan.tsx");
const mobileHook = src("hooks/use-is-mobile.ts");

describe("the quick-scan Receipt control", () => {
  it("is nowhere on the desktop dashboard", () => {
    // The aria key is the control's fingerprint: it names the button, and nothing else uses it.
    expect(
      desktop.includes("quickScanReceiptAria"),
      "the desktop dashboard draws no receipt control",
    ).toBe(false);
    // Its plumbing must go with it, or the next reader restores the button to match the imports.
    for (const leftover of ["compressReceiptImageIfNeeded", "MAX_RECEIPT_UPLOAD_BYTES"]) {
      expect(desktop.includes(leftover), `${leftover} left behind on the desktop page`).toBe(false);
    }
  });

  it("is rendered by the phone shell on the dashboard screen, from one module", () => {
    // THE SHELL, NOT THE SCREEN, and the reason is recorded in #513: `mobile/screens/*` is a
    // guarded money-arithmetic path, and the shell turned out to be the better host anyway —
    // fixed furniture belongs beside the tab bar, not inside a scrolling column.
    expect(phone, "the phone shell renders the control").toMatch(/<ReceiptQuickScan\s*\/>/);
    expect(phone, "on the dashboard screen only").toMatch(/pathname === "\/" && <ReceiptQuickScan/);
    expect(control, "the control's markup lives in its own module").toContain(
      "quickScanReceiptAria",
    );
  });

  it("lets the shell decide where it draws, not a breakpoint", () => {
    const hidden = [...control.matchAll(/\b(sm|md|lg|xl):hidden\b/g)].map((m) => m[0]);
    expect(hidden, "no responsive-hidden class inside the control").toEqual([]);
  });

  it("still assumes the phone shell takes over below 768px", () => {
    expect(mobileHook).toContain("(max-width: 767px)");
  });
});
