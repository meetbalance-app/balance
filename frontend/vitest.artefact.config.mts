import path from "node:path";

import { defineConfig } from "vitest/config";

/**
 * The artefact check, and nothing else.
 *
 * It lives in its own config because it is not a unit test: it launches a real browser and reads
 * the built app stylesheets, so it needs a production build to exist. The main config excludes it
 * for exactly that reason, and the fast loop stays fast.
 *
 * A SEPARATE CONFIG RATHER THAN A FLAG, because the flag did not work and failed in the direction
 * that hides things. `vitest run --exclude '' <file>` does not clear the base config's exclusion:
 * it matched nothing, printed "No test files found" and exited 1. CI would have gone red for the
 * absence of a test rather than for the state of the product — a gate failing for the wrong reason
 * is a gate whose message you learn to ignore.
 */
export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: [
      "src/lib/report-pdf-artefact.test.ts",
      "src/lib/report-pdf-egress.test.ts",
      "src/lib/report-pdf-words.test.tsx",
      "src/print-template/print-template-artefact.test.ts",
    ],
    testTimeout: 180_000,
  },
});
