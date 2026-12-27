/**
 * The old report addresses land (her brief of 25 September 2026, §2).
 *
 * Reports became Insights and the builder got an address of its own, while a bookmark, an installed
 * PWA's shortcut or a pasted link still says `/reports`. The rules live in `next.config.js`, where
 * only a real request would ever exercise them — and their ORDER is part of what they mean: Next
 * takes the first rule that matches, so a bare `/reports` rule listed first would send the
 * builder's old `?tab=builder` links to Insights.
 */
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

type Redirect = {
  source: string;
  destination: string;
  permanent: boolean;
  has?: { type: string; key: string; value?: string }[];
};

async function rules(): Promise<Redirect[]> {
  // next.config.js is CommonJS at the repo root.
  const mod = (await import("../../next.config.js")) as {
    default: { redirects: () => Promise<Redirect[]> };
  };
  return mod.default.redirects();
}

/** The first rule a path and its query match, as Next picks one. Sources and values are literal. */
function landing(all: Redirect[], path: string, query: Record<string, string> = {}) {
  const hit = all.find(
    (rule) =>
      rule.source === path &&
      (rule.has ?? []).every((h) => h.type === "query" && query[h.key] === h.value),
  );
  return hit ? { to: hit.destination, permanent: hit.permanent } : null;
}

describe("the old report addresses", () => {
  it("send both of the builder's old addresses to /insights/builder, permanently", async () => {
    const all = await rules();
    const builder = { to: "/insights/builder", permanent: true };
    expect(landing(all, "/reports", { tab: "builder" })).toEqual(builder);
    expect(landing(all, "/reports/builder")).toEqual(builder);
  });

  it("send /reports and every other tab to /insights, permanently", async () => {
    const all = await rules();
    const insights = { to: "/insights", permanent: true };
    expect(landing(all, "/reports")).toEqual(insights);
    expect(landing(all, "/reports", { tab: "networth", from: "2026-01-01" })).toEqual(insights);
  });

  it("leave nothing under /reports to render, so the redirects are all that answers", () => {
    // A page file, not the folder: git keeps no empty folder, and a working tree may.
    for (const page of ["src/app/reports/page.tsx", "src/app/reports/builder/page.tsx"]) {
      expect(existsSync(join(process.cwd(), page)), page).toBe(false);
    }
  });

  /* AND NOTHING ROUTES THERE ANY MORE (#1560). A link to `/reports` takes the redirect on every
     tap, and a shell's branch for it can never match: the redirect answers before any page draws. */
  it("are named by no navigation and no shell", () => {
    for (const file of [
      "src/components/layout/bottom-nav.tsx",
      "src/components/mobile/mobile-shell.tsx",
      "src/components/auth/auth-gate.tsx",
      "src/components/layout/authenticated-layout.tsx",
    ]) {
      const source = readFileSync(join(process.cwd(), file), "utf8");
      expect(source, file).not.toMatch(/"\/reports(?:\/[^"]*)?"/);
    }
  });
});
