/**
 * THE HOSTED PRINT TEMPLATE'S BUILD (#2250, part 2): `npm run build:print-template`.
 *
 * A static page — `src/print-template/` with `ReportTemplatePrint` and the app's stylesheet — that
 * the shared renderer of a hosted installation loads and feeds a scheduled report's data. Output in
 * `print-template/` (ignored by git): the page, its assets, and `template.json`, whose `id` is the
 * SHA-256 of every file the page is made of. The id is what pins a tenant to its template: the
 * tenant's backend sends it with the data, and the renderer, which holds templates by id, refuses a
 * job whose template it does not hold. The same source and lockfile build the same id.
 *
 * The app's own faces travel as files of the package (`fonts.css`, as the in-process page loads
 * them from `/_next/static/media/`): the charts measure their labels in them before the finish
 * swaps in the faces the report is printed in. `index.html` carries `data-rest="on"`, which the
 * root layout stamps on a browser with nothing stored — what the in-process page had.
 */
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import { defineConfig } from "vitest/config";

const OUT = path.resolve(import.meta.dirname, "print-template");

/** Every file under `dir`, as paths relative to it, in one order on every machine. */
function filesUnder(dir: string, prefix = ""): string[] {
  return readdirSync(path.join(dir, prefix), { withFileTypes: true })
    .flatMap((entry) => {
      const relative = path.posix.join(prefix, entry.name);
      return entry.isDirectory() ? filesUnder(dir, relative) : [relative];
    })
    .sort();
}

export default defineConfig({
  root: path.resolve(import.meta.dirname, "src/print-template"),
  base: "./",
  publicDir: false,
  oxc: { jsx: { runtime: "automatic" } },
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  css: { postcss: import.meta.dirname },
  build: {
    outDir: OUT,
    emptyOutDir: true,
    reportCompressedSize: false,
    /* `lib/report-pdf-finish.ts` holds the in-process launcher too, which imports Playwright when it
       runs; the template never runs it, so the import is left as it stands and never resolved. */
    rolldownOptions: { external: ["playwright"] },
  },
  plugins: [
    {
      name: "balance-print-template-id",
      closeBundle() {
        const hash = createHash("sha256");
        for (const file of filesUnder(OUT).filter((name) => name !== "template.json")) {
          hash.update(`${file}\0`);
          hash.update(readFileSync(path.join(OUT, file)));
          hash.update("\0");
        }
        writeFileSync(
          path.join(OUT, "template.json"),
          `${JSON.stringify({ id: hash.digest("hex"), entry: "index.html", contract: 1 }, null, 2)}\n`,
        );
      },
    },
  ],
});
