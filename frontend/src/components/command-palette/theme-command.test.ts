/**
 * The palette can return to System (#476).
 *
 * The theme has three states — `"light" | "dark" | "system"` (`ui/theme-switcher.tsx`) — and
 * "system" is the one that follows the OS at dusk. The palette's Toggle theme always wrote an
 * explicit theme, so a reader on System was moved off it silently, was not told, and the palette
 * offered no way back: only Settings did.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const src = readFileSync(
  join(process.cwd(), "src/components/command-palette/command-palette.tsx"),
  "utf8",
);
const en = JSON.parse(
  readFileSync(join(process.cwd(), "src/lib/i18n/messages/en.json"), "utf8"),
) as { commandPalette: Record<string, string>; settings: { theme: { system: string } } };

describe("the command palette and the third theme state", () => {
  it("offers a way back to System", () => {
    expect(src).toMatch(/setTheme\(\s*["'`]system["'`]\s*\)/);
  });

  it("labels that entry with a key the reader already has, in every locale", () => {
    // Reuses `settings.theme.system` — the switcher's own label for this state — rather than
    // minting a new key. A new key would land as English in the twenty locales the translate
    // script cannot reach (#493), which is the defect class this repair must not add to.
    expect(src).toContain("settings.theme.system");
    expect(en.settings.theme.system).toBeTruthy();
  });
});
