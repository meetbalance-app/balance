/**
 * The sign-in screen's first download carries none of the signed-in app.
 *
 * Every visit to `/` that is not signed in shows the sign-in form, and that form could appear only
 * once the browser had downloaded and run all the JavaScript the route named: the root layout's,
 * which held the header, the phone shell with all five of its screens, the command palette and the
 * app lock, and the page's, which held the whole dashboard — 2.66 MB before gzip on a production
 * build, 1.12 MB once both sat behind `import()`. On a woken instance the form's first paint was
 * p95 1.0 s and its data came last at p95 1.65 s. This follows every static import from the root
 * layout and the page, the way the bundler gathers the route's first chunk, and fails when any of
 * them is back in it.
 */
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { SRC, walk } from "@/test/import-walk";

const at = (...parts: string[]) => join(SRC, ...parts);
const SIGNED_IN = [
  at("components", "layout", "authenticated-layout.tsx"),
  at("components", "dashboard", "dashboard-page.tsx"),
  at("components", "mobile", "mobile-shell.tsx"),
  at("components", "layout", "header.tsx"),
  at("components", "command-palette", "command-palette.tsx"),
  at("components", "auth", "app-lock-gate.tsx"),
];

describe("the sign-in screen's first bundle", () => {
  const { files, unresolved } = walk([at("app", "layout.tsx"), at("app", "page.tsx")]);

  it("is walked whole and reaches the forms it shows", () => {
    expect(unresolved).toEqual([]);
    // The instrument first: a walk that stopped at its entries would pass the next case on nothing.
    expect(files.has(at("components", "auth", "auth-gate.tsx"))).toBe(true);
    expect(files.has(at("components", "auth", "login-form.tsx"))).toBe(true);
    expect(files.has(at("components", "auth", "setup-form.tsx"))).toBe(true);
  });

  it("does not carry the signed-in layout or the dashboard", () => {
    expect(SIGNED_IN.filter((file) => files.has(file))).toEqual([]);
  });

  it("would see them: the signed-in layout reaches the phone shell and the palette statically", () => {
    const { files: layout } = walk([SIGNED_IN[0]!]);
    expect(layout.has(at("components", "mobile", "mobile-shell.tsx"))).toBe(true);
    expect(layout.has(at("components", "command-palette", "command-palette.tsx"))).toBe(true);
    expect(layout.has(at("components", "auth", "app-lock-gate.tsx"))).toBe(true);
  });
});
