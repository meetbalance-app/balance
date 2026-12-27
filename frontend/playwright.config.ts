import { defineConfig, devices } from "@playwright/test";

const CI = !!process.env.CI;

/* The re-confirming specs, and since #1949 the bank link: it syncs a LINKED account, which every
   screen that counts linked accounts reads (Insights asserts there is none), so it too runs alone. */
const RECONFIRM = /(^|[\\/])(passkey|proxy-trust|enable-banking-roundtrip)\.spec\.ts$/;

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  // A sensible retry policy so one flaky browser/dev-server start never fails the build.
  retries: CI ? 2 : 0,
  /**
   * FOUR, BECAUSE THE STACK UNDER TEST IS ONE PROCESS.
   *
   * Playwright's default is half the machine's cores, and this box has twenty — so the gate drove
   * NINE browsers at a single uvicorn worker in front of a single SQLite file. Measured on 2
   * September, same tree, same specs, twice each:
   *
   *   9 workers → 28 passed · 2 failed · 3 flaky   (auth-2fa, dashboard, help, new-surfaces ×2)
   *   4 workers → 33 passed · 0 flaky
   *
   * Every failure was a timeout, on four unrelated screens, and `auth-2fa.spec.ts` passed alone in
   * 7.3s. So the number measured the machine rather than the app, and it measured a different
   * machine on every box the gate runs on. Four is a bound on the concurrency the stack under test
   * actually has, and it does not move when the box does.
   *
   * IT WAS `CI ? 4 : undefined` FOR A DAY, AND THAT MISSED THE CASE IT WAS WRITTEN FOR.
   * `scripts/release_preflight.sh` sets no `CI`, so the gate — the run that was red, on the box
   * this was measured on — went on taking half of twenty cores. The condition guarded the one
   * environment that was never the problem. Unconditional now; `PW_WORKERS` is the way out for
   * anyone who wants their own number, and it is an opt-in rather than a property of the hardware.
   *
   * Measured again on 28 September 2026, the gate's own isolated stack on the 20-core box, 58
   * tests: 4 workers 90 s, 8 workers 101 s, both green. More browsers only queue longer at the one
   * process, so this stays four while the rest of the gate follows the core count.
   */
  workers: Number(process.env.PW_WORKERS) || 4,
  // globalSetup provisions the single account (+ mandatory TOTP) and an authenticated
  // storageState that the session-requiring specs reuse.
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000",
    trace: "on-first-retry",
    // Authenticated by default; the auth/2FA spec opts back out to test the login itself.
    storageState: "./e2e/.auth/state.json",
  },
  projects: [
    {
      /* THE SPECS THAT RE-CONFIRM, LAST AND ONE AT A TIME (#1767). A passed re-confirmation revokes
         the session it ran in, and these run on the suite's session: after every other project, so
         no other test still holds the old cookie, and on one worker, so each hands the new cookie on
         through state.json to the next (`afterEach` in the two files); the bank link (#1949) starts
         from whatever state.json then holds. CI shards `chromium` and
         `phone` only and runs this project after shard 1's half with `--no-deps` (#2092): with the
         dependency in the split, Playwright put every spec in shard 1 and none in shard 2. */
      name: "reconfirm",
      use: { ...devices["Desktop Chrome"] },
      testMatch: RECONFIRM,
      dependencies: ["chromium", "phone"],
      workers: 1,
    },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
      // The phone's own specs run in the project below, and the re-confirming ones above.
      testIgnore: [/(^|[\\/])phone-[^\\/]*\.spec\.ts$/, RECONFIRM],
    },
    {
      /* A PHONE (#1595). Below 768 px the app mounts a shell of its own, which no desktop run
         reaches. A Pixel 7, because it is Chromium: the one browser CI installs. Only the files
         named `phone-*.spec.ts` run here, since every other spec drives the desktop layout. */
      name: "phone",
      use: { ...devices["Pixel 7"] },
      testMatch: /(^|[\\/])phone-[^\\/]*\.spec\.ts$/,
    },
  ],
  // Locally, start the Next.js dev server if one isn't already running. In CI (and when a
  // server is already up, e.g. an isolated port) the harness starts the stack itself.
  webServer: CI
    ? undefined
    : {
        command: "npm run dev",
        port: 3000,
        reuseExistingServer: true,
        timeout: 60_000,
      },
});
