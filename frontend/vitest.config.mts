import { mkdirSync, readdirSync, rmSync, statSync } from "node:fs";
import { availableParallelism } from "node:os";
import path from "node:path";

import { configDefaults, coverageConfigDefaults, defineConfig } from "vitest/config";

/* THE TRANSFORM CACHE GOES TO DISK, NOT TO RAM — and it is swept, because it leaks.
 *
 * Vitest writes each run's SSR transforms to `os.tmpdir()/<id>/client/` (~50 MB a run) and removes
 * the directory in `close()` — which a killed run never reaches: a Stop-hook timeout, a `timeout`
 * wrapper, a gate the owner had to kill. On this box `/tmp` is a tmpfs, so every one of those runs
 * pinned 50 MB of RAM for good. MEASURED 14 September 2026, when the whole box thrashed: 700 such
 * directories, 19 GB of a 32 GB machine, swap full, MemAvailable 13 GB — and a suite that takes
 * 23 s on a quiet box took 22 minutes at 12.5 GB RSS while eslint, tsc and VS Code sat in D-state.
 * `os.tmpdir()` reads TMPDIR at call time and the project's tmp dir is made after this file loads,
 * so pointing it here is enough. Set only when nothing else set it; CI's /tmp is disk and needs
 * no help. The sweep removes what a killed run left behind after a day — a leak on disk is
 * still a leak. */
const VITEST_TMP = path.join(import.meta.dirname, ".vitest-tmp");
if (!process.env.TMPDIR) {
  mkdirSync(VITEST_TMP, { recursive: true });
  const dayAgo = Date.now() - 24 * 60 * 60 * 1000;
  for (const entry of readdirSync(VITEST_TMP)) {
    const full = path.join(VITEST_TMP, entry);
    try {
      if (statSync(full).mtimeMs < dayAgo) rmSync(full, { recursive: true, force: true });
    } catch {
      /* a run that is deleting its own directory right now */
    }
  }
  process.env.TMPDIR = VITEST_TMP;
}

export default defineConfig({
  // Next.js' tsconfig sets `jsx: "preserve"`, which leaks into the test bundler and leaves raw
  // JSX for the SSR transform to choke on. Pre-Vitest-4 this was the `esbuild.jsx` override;
  // rolldown-vite ignores esbuild options, so it moved to the oxc equivalent.
  oxc: {
    jsx: { runtime: "automatic" },
  },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "src"),
    },
  },
  test: {
    environment: "jsdom",
    /* ONE jsdom PER WORKER — UNDER COVERAGE TOO, since 14 September 2026; the history of the
     * exception is kept below because the measurement that closed it is the same shape.
     *
     * Vitest's own summary is what opened this: "jsdom was created 255 times · 381.82s total, 35%
     * of tracked time". `vmThreads` builds one environment per worker instead of one per file and
     * keeps per-file isolation — each file still gets its own module registry and its own globals.
     * (`isolate: false` would be faster still and is the wrong trade: it SHARES state between
     * files, and this repo has already been bitten by an assertion that was true per file and
     * false per suite.)
     *
     * MEASURED on main at 86b69a66, same box, no coverage: 61.10s against 21.51s, 255 files and
     * 1955 assertions passing on both sides. Environment construction falls from 36% to 8%.
     *
     * AND MEASURED AGAIN WHERE IT DOES NOT WORK. Under `--coverage` the pool loses a WORKER on the
     * CI runner — exit code 1 in `started` state, no assertion named, twice, and a 512MB
     * `memoryLimit` did not save it. v8 instrumentation on top of a long-lived VM context is
     * where `vmThreads` is documented to grow without bound. So the fast pool serves the two runs
     * that happen constantly and gate nothing on their own — the Stop hook and the push gate —
     * and the coverage run, which is the one that decides a merge, keeps the stable default.
     *
     * THE EXCEPTION CLOSED ON 14 SEPTEMBER 2026, measured on vitest 5 with the whole suite under
     * `--coverage` at four workers: forks 165 s (environment 35% + import 33% — a jsdom and a
     * module graph per FILE), vmThreads 70 s, coverage totals equal to the hundredth
     * (60.45/55.03/51.5/61.56 against 60.48/55.06/51.51/61.59). The worker loss on the CI runner
     * was memory: the whole suite in one long-lived context peaks at 7.9 GB at four workers, and
     * CI now runs the suite in four shards (`--shard`, ci.yml) of 2.9 GB each. This was 573–734 s
     * of a 13-minute CI run; the pool is the one line that halves it before the shards quarter
     * it. A CLI `--pool=forks` still wins over this for a run that needs the old shape. */
    pool: "vmThreads",
    /* THREE TENTHS OF THE CORES, NOT ONE PER CORE: six on the 20-core box. Measured 14 September
     * 2026 there, whole suite, no coverage, quiet machine: 4 workers 29 s / 7.1 GB peak, 6 workers
     * 23 s / 7.7 GB, 10 workers 25 s / 9.3 GB, 20 workers (the default) 27 s / 13.4 GB. Measured
     * again on 28 September 2026 with 506 files: 6 workers 42 s / 11 GB, 10 workers 42 s / 12 GB,
     * 20 workers 46 s / 15 GB. The workers past six buy no time and cost gigabytes — and a suite
     * that grows to 13 GB is what turned a shared box into a thrashing one the moment a type-check
     * ran beside it. The full gate's coverage run keeps this too: alone it scales further (77 s at
     * 12 workers against 157 s at 4), but twelve beside the backend suite timed tests out. */
    maxWorkers: Math.max(2, Math.round(availableParallelism() * 0.3)),
    /* A WORKER IS RECYCLED AT 512 MiB OF HEAP, NOT AT THE BOX'S MEMORY DIVIDED BY THE WORKERS (#2665).
     * A `vmThreads` worker keeps every test file's module world it has run (vitest says so in its
     * own source: node never collects such a context), and is only recycled at `vmMemoryLimit`.
     * Unset, that is the machine's memory divided by `maxWorkers`, so six workers on a 32 GB box
     * were each allowed 5.3 GB, and together the whole box: one full gate's run took 13.8 GB
     * on 4 November 2026. MEASURED on 8 November 2026, the 16-core box, whole suite (725 files),
     * coverage on, 6 workers: unset 14.65 / 14.20 GB peak RSS in 333 / 361 s; 1 GiB 5.33 GB in
     * 187 s; 512 MiB 3.35 GB in 190 s; 256 MiB 2.51 GB in 232 s. Without coverage, at this file's
     * own worker count: unset 11.24 GB in 126 s, 512 MiB 3.12 GB in 133 s. Same tests passed in
     * every run, and the coverage totals moved no more than two unset runs differ from each other. */
    vmMemoryLimit: "512MiB",
    setupFiles: ["./src/test/setup.ts"],
    clearMocks: true,
    // Component-integration tests drive real userEvent interactions (typing long filter
    // strings, multi-step dialogs) that re-render on every keystroke. Under v8 coverage
    // instrumentation + the forks pool on CPU-constrained CI runners, a single such test
    // can exceed Vitest's 5s default and time out — a flake with no functional cause
    // (proven: under CPU starvation the transaction-table suite reliably times out at ~9.7s
    // on a keystroke-heavy test; the assertions themselves never fail). Give them headroom.
    testTimeout: 20000,
    /* THE ARTEFACT CHECK IS NOT A UNIT TEST and does not belong in the fast loop. It launches a
       real browser and reads the built app stylesheets, so it needs a production build to exist —
       neither of which the fast gate provides or should wait for. It has its own CI step after the
       build (`Artefact check` in .github/workflows/ci.yml), which is where it runs and where its
       verdict blocks a merge.

       IT IS EXCLUDED, NOT DISABLED, and the difference matters: it currently FAILS, deliberately.
       The exported report is set in the wrong face for its headings and amounts (#660), and a
       green gate over a wrong artefact is worse than no gate. Excluding it here keeps the fast
       loop honest about what it measures; CI keeps the product honest about what it ships. */
    /* AND EVERY BUILD OUTPUT, which Next 16 made necessary. Its standalone bundle COPIES the
       source tree into `<distDir>/standalone/src`, tests and all, so a run after a build swept up
       292 duplicate files and reported 52 failures from copies that had no `node_modules` beside
       them to resolve against. Measured on this repo: 658 test files where there are 366.
       `configDefaults.exclude` covers a directory literally named `dist`, which is not what Next
       calls its output. All five dist dirs, matched the way this repo names them.
       (No glob is written in this comment on purpose: a `*` followed by a `/` inside a block
       comment ENDS it, and the first draft of this note closed the comment three lines early and
       took the config's syntax down with it.) */
    exclude: [
      ...configDefaults.exclude,
      "e2e/**",
      "e2e-tls/**",
      "src/lib/report-pdf-artefact.test.ts",
      "src/lib/report-pdf-egress.test.ts",
      "src/lib/report-pdf-words.test.tsx",
      "src/print-template/print-template-artefact.test.ts",
      ".next/**",
      ".next-dev/**",
      ".next-preflight/**",
      ".next-shots/**",
      ".next-window/**",
    ],
    coverage: {
      provider: "v8",
      // `json-summary` is the report CI's `frontend-tests` job hands scripts/check_coverage_floor.py:
      // the merged run's four totals, held against the thresholds below (#1593). Naming one
      // reporter replaces vitest's defaults, so the four defaults are named too.
      reporter: ["text", "html", "clover", "json", "json-summary"],
      // Only our own source counts toward the floor; tests, setup and type-only
      // files are not product code.
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        ...coverageConfigDefaults.exclude,
        "src/**/*.test.{ts,tsx}",
        "src/**/*.spec.{ts,tsx}",
        "src/**/*.d.ts",
        "src/test/**",
      ],
      // Ratchet floor set just below the measured baseline (ADR-0008):
      // it exists to catch regressions, not to force a
      // test-writing sprint. Raise it as coverage climbs; never lower it.
      // Re-baselined 2026-07-24 (owner-approved) for the Vitest 4 bump: AST-aware
      // v8 remapping measures branches/functions more strictly, so the same 121
      // green tests read 20.65/19.44 where the old meter said 48+/22+ — a
      // measurement change, not a coverage regression (ADR-0008 still holds:
      // these only move up from here). Keep in sync with check_coverage_floor.py.
      // Raised 2026-09-24 (#1368) to just under the merged measurement 64.64 / 59.78 /
      // 55.73 / 65.90: the floor had sat ~40 points under it because CI held it on each
      // quarter-shard, which measures 25-33 %. CI now holds it at the merge only.
      // Raised 2026-09-26 (#1593) to the whole number under the merged measurement, CI
      // 70.15 / 66.09 / 62.21 / 71.46 (the coverage-frontend artifact) and local 70.16 / 66.09 /
      // 62.20 / 71.48; CI now holds each within 2 points of its own run's figure
      // (scripts/check_coverage_floor.py). Branches raised 68 → 69 on 2026-09-30 (#1814): CI
      // measured 73.45 / 70.04 / 65.35 / 74.84, and 68 sat 2.04 under its figure. All four raised
      // on 2026-09-30 (#1799) to the whole number under CI's 73.70 / 70.25 / 65.48 / 75.11, where
      // lines 73 sat 2.11 under its figure. Statements, branches and functions raised on
      // 2026-10-02 (#1392) to the whole number under CI's 75.27 / 72.09 / 67.47 / 76.71: taking
      // scenario planning out removed code few tests reached, and three floors sat over 2 under.
      // Lines raised 75 → 77 on 2026-10-03 (#1850): CI measured 77.15 once the screens' own sums
      // moved to minor units and to the server, and 75 sat 2.15 under its figure. Statements,
      // branches and functions raised on 2026-10-05 (stop 12) to the whole number under CI's
      // 77.47 / 74.80 / 69.42: the stop's tests reached more, and three floors sat over 2 under.
      // Lines raised 77 → 79 on 2026-10-06 (stop 13): CI measured 79.16, and 77 sat 2.16 under.
      // Branches raised 74 → 76 on 2026-10-07 (stop 17): CI measured 76.02, and 74 sat 2.02 under.
      // Statements, functions and lines raised on 2026-11-22 to the whole number under the weekly
      // full run's 79.99 / 72.11 / 81.52 (run 45047468662), where all three sat over 2 under.
      thresholds: {
        statements: 79,
        branches: 76,
        functions: 72,
        lines: 81,
      },
    },
  },
});
