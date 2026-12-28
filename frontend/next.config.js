// Security headers for the app pages that render financial data. The backend already hardens
// /api/* responses (see app/main.py); these cover the HTML/JS the Next server delivers. HSTS is
// production-only (ignored over HTTP).
//
// The app-document Content-Security-Policy is now NONCE-based and set PER-REQUEST in
// `src/proxy.ts` (built in `src/lib/csp.ts`) — that's what lets us drop `script-src
// 'unsafe-inline'`. This file only sets the *static* headers below, plus a dedicated
// CSP for the one exception: `/connected` (`public/connected.html`), a static OAuth-callback page
// whose two inline scripts run before paint and so can't take a nonce — it keeps `'unsafe-inline'`.
const isProd = process.env.NODE_ENV === "production";

/**
 * ONE build id, computed once, for every consumer that needs one.
 *
 * There used to be three, and they never met:
 *   - `generateBuildId` returned  `build-<Date.now()>`   -> Next's .next/BUILD_ID
 *   - `env.NEXT_BUILD_ID` returned `dev-<Date.now()>`    -> the query-cache buster
 *   - the service-worker registrar read `__NEXT_DATA__.buildId`, a PAGES-ROUTER global
 *     that App Router never sets, so it fell back to the literal string "dev"
 *
 * The third is what mattered: the SW registered at `/sw.js?v=dev` on every build
 * forever, so its bytes never changed, no new worker ever installed, `skipWaiting()`
 * never fired, and `activate`'s cleanup — which keeps only the caches whose names
 * contain the build id — had nothing to delete because the name never moved. sw.js's
 * own header comment describes that invalidation as working. It never ran once.
 *
 * For a self-hosted app that ships updates to machines the user administers, that is
 * not a review annoyance: a user who updates gets the previous shell until they think
 * to hard-refresh. Pinned via BALANCE_BUILD_ID for gate builds only (a fresh id busts
 * warm webpack-cache modules that inline it); a pinned build must never be served,
 * which the gate guarantees with an isolated NEXT_DIST_DIR.
 *
 * The id is pinned in the ENVIRONMENT by the `build` script rather than computed here,
 * and that is load-bearing: next.config is evaluated more than once per build, so a
 * `Date.now()` at this scope hands `generateBuildId` and `env` two values seconds
 * apart. Measured while fixing this — .next/BUILD_ID said `build-1785136920077` while
 * the client bundle had `build-1785136925398`. An env var is inherited by every
 * evaluation, so all consumers see one value. The fallback only fires if `next build`
 * is invoked directly, and is still unique per build.
 */
const BUILD_ID = process.env.BALANCE_BUILD_ID || `build-${Date.now()}`;

/* Every build directory this repository writes, and which one THIS build is writing.
 *
 * They all live inside `frontend/`, so each one is a candidate for the file tracer to copy into
 * the bundle — see `outputFileTracingExcludes` below for what that cost. The list is explicit
 * because the exclusion has to name the dists it is NOT writing: `.next` is the live one the
 * service serves, `.next-dev` is `npm run dev`, `.next-preflight` the gate, `.next-shots` /
 * `.next-window` / `.next-probe` the measurement instances. A dist dir that is missing from this
 * list is still excluded by nothing, so add it here when you add one — `tsconfig.json`'s
 * `include` list carries the same names for the same reason.
 */
const ALL_DIST_DIRS = [
  ".next",
  ".next-dev",
  ".next-preflight",
  ".next-shots",
  ".next-window",
  ".next-probe",
];
const DIST_DIR = process.env.NEXT_DIST_DIR || ".next";
const OTHER_DIST_DIRS = ALL_DIST_DIRS.filter((dir) => dir !== DIST_DIR);

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "no-referrer" },
  // G18: the backend's own policy, word for word (app/main.py), so a page and an /api answer agree;
  // WebAuthn is not listed and keeps its default, this origin only.
  { key: "Permissions-Policy", value: "geolocation=(), microphone=(), camera=()" },
  // G17, one decision per header (docs/rules/security.md, "Frontend headers"). The opener policy
  // lets the pages it opens stay with it: the bank link opens a tab, sets its address, and the
  // callback page in it closes itself. Embedder policy deliberately unset: map tiles and bank logos
  // load as cross-origin <img> without a resource policy of their own, and require-corp blocks them.
  { key: "Cross-Origin-Opener-Policy", value: "same-origin-allow-popups" },
  { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
  ...(isProd
    ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }]
    : []),
];

// Carve-out CSP for the static OAuth callback page only: its pre-paint inline scripts
// (BroadcastChannel + window.close) can't be nonced, so `script-src` keeps `'unsafe-inline'` HERE
// alone. The page makes no network calls, so `connect-src 'self'` still holds.
const connectedCsp = [
  "frame-ancestors 'none'",
  "base-uri 'none'",
  "object-src 'none'",
  "script-src 'self' 'unsafe-inline'",
  "connect-src 'self'",
  "worker-src 'self' blob:",
  "form-action 'self'",
].join("; ");
const connectedCspHeader = [{ key: "Content-Security-Policy", value: connectedCsp }];

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Standalone output for systemd deployment without node_modules in the root
  output: "standalone",

  // The recorded demo on GitHub Pages lives under a path of the landing (scripts/build_static_demo.sh).
  // Unset everywhere else, and the app stands at the root of its own server.
  basePath: process.env.BALANCE_BASE_PATH || undefined,

  /* A BUILD MUST NOT COPY THE PREVIOUS BUILDS INTO ITSELF.
   *
   * `output: "standalone"` traces the project directory and copies what it finds into
   * `<dist>/standalone/`. Every dist lives INSIDE `frontend/` — `.next` (live), `.next-shots`
   * (the review instance), `.next-preflight` (the gate) and `.next-dev` — so each build copied
   * the other three, standalone trees and all, and the next build copied THAT. The growth is
   * exponential and it is silent until the disk stops.
   *
   * Measured 30 Aug 2026, when it did: 29.389 nested `standalone` directories under
   * `.next-shots` alone, paths sixteen levels deep reading
   * `.next/standalone/.next-preflight/standalone/.next-shots/standalone/…`, and 23,4 GB of the
   * 30 GB of build output was that nesting. The build died on ENOSPC with the disk at 100%,
   * two hours after a full gate had passed 81 of 81 stages — the gate builds, but it never
   * looks at what the build leaves behind.
   *
   * The excludes are all build/test artefacts, never runtime dependencies: a deployment bundle
   * has no use for another build's output, for the design harness, for the Playwright specs or
   * for a coverage report.
   *
   * AND `.next/**` WAS TOO WIDE, WHICH COST THE WHOLE BUNDLE. It also matched the dist the build
   * is WRITING — its own server chunks — so `<dist>/standalone/` came out with 35 of 193 server
   * .js files and answered every request with a 500: `Cannot find module
   * '../chunks/ssr/[turbopack]_runtime.js'`. Nothing noticed for seventeen days because nothing
   * on this machine ever starts that bundle: not the systemd unit (it runs `node server.mjs`
   * against the dist), not the gate, not CI. `check-standalone-boots.mjs` now does, which is why
   * this is a measured fix rather than a second guess.
   *
   * So the rule is per-directory, not a wildcard: every dist EXCEPT the one being written is
   * excluded whole, and inside the current one only `cache/` and `standalone/` are — those two
   * are what recursed. Keeping the list explicit rather than globbing `.next*` is the point: a
   * glob cannot say "except the one I am writing".
   */
  outputFileTracingExcludes: {
    "*": [
      ...OTHER_DIST_DIRS.map((dir) => `${dir}/**`),
      `${DIST_DIR}/cache/**`,
      `${DIST_DIR}/standalone/**`,
      ".playwright-browsers/**",
      ".npm-cache/**",
      "harness/**",
      "e2e/**",
      "coverage/**",
      "test-results/**",
    ],
  },

  // Don't advertise the framework version.
  poweredByHeader: false,

  // NO `eslint` KEY. It said `ignoreDuringBuilds: true`, and Next 16 removed the option along with
  // the integrated `next lint` it switched off — an unrecognised key now, warned about on every
  // boot ("Invalid next.config.js options detected"). Nothing is lost: linting was already owned
  // by the standalone `npm run lint` gate (flat config in eslint.config.mjs; CI +
  // release_preflight + `make gate`), and the build no longer runs a pass of its own to skip.

  // Type-checking is likewise owned by the standalone `npm run type-check` gate, which runs
  // `next typegen` first so the generated .next/types (typed routes) are FRESH — the in-build
  // check this replaces validated them too, but the standalone tsc used to see a stale copy.
  // Enforced in CI + release_preflight + `make gate`; skipping the duplicate in-build pass
  // makes `next build` cheaper everywhere (gate builds and the ~1 GB prod hosts alike).
  typescript: { ignoreBuildErrors: true },

  // Gate builds (release_preflight.sh) run in an isolated dist dir so they never clobber the
  // .next the live systemd service is serving from. Unset (the default ".next") everywhere else;
  // never set this in a service environment — the runtime server re-evaluates this config.
  distDir: process.env.NEXT_DIST_DIR || ".next",

  // Keep `next build` within ~1GB RAM on small self-hosted hosts. By default Next spawns
  // one static-generation worker per CPU; on a multi-vCPU low-RAM box that multiplies peak
  // memory and gets OOM-killed ("build worker exited … signal: SIGKILL"). Serialize to a
  // single worker — runtime is unaffected (standalone `node server.mjs` serves the build).
  // NEXT_BUILD_CPUS lets the (12-core, 16 GB) gate build parallelize; the default stays 1.
  experimental: {
    // TWO THINGS THE BUILD DOES THAT AN INSTALL NEVER BENEFITS FROM. Measured 16 September 2026,
    // cold builds under cgroup accounting: 2376 MB before, ~1609 MB with both off — and the shipped
    // client bundle is identical at 8.4 MB, so nothing a user downloads changes.
    //
    // The filesystem cache exists to make a LATER build fast. An install box builds once and is
    // then finished, so it pays ~470 MB to construct something it will never read. It is off by
    // default and opted back IN where repeated production builds actually happen (the gate sets
    // BALANCE_BUILD_CACHE=1); `next dev` is untouched either way, because that is a separate
    // setting (turbopackFileSystemCacheForDev).
    ...(process.env.BALANCE_BUILD_CACHE === "1" ? {} : { turbopackFileSystemCacheForBuild: false }),
    // Server source maps cost ~410 MB and buy nothing measurable. Probed directly with a
    // deliberate server-side throw: the logged stack trace is byte-identical with and without them,
    // and stays identical with `--enable-source-maps` too — Next formats the frame itself. If
    // real server traces are ever wanted, that is separate work, not something these 410 MB are
    // already paying for.
    turbopackSourceMaps: false,
    cpus: Number(process.env.NEXT_BUILD_CPUS || 1),
    workerThreads: false,
    // Rewrite barrel imports of large named-export libs to per-symbol deep imports at build time,
    // so only the icons/components actually used land in the bundle. lucide-react (~115 icons used
    // app-wide) and framer-motion both benefit; recharts is already dynamic() on the dashboard.
    optimizePackageImports: ["lucide-react", "framer-motion", "recharts", "date-fns"],
  },

  // See BUILD_ID above.
  generateBuildId: async () => BUILD_ID,

  // REPORTS BECAME INSIGHTS (her brief of 25 September 2026, §2), and the old addresses live on
  // in bookmarks, pasted links and an installed PWA's shortcut — so they are permanent redirects,
  // which let each of them learn the new one. The builder's two come FIRST: the first rule that
  // matches wins, and a bare `/reports` would catch `?tab=builder` too. Next carries the query
  // across, so an old `?from=&to=` rides along to a page that ignores it.
  async redirects() {
    return [
      {
        source: "/reports",
        has: [{ type: "query", key: "tab", value: "builder" }],
        destination: "/insights/builder",
        permanent: true,
      },
      { source: "/reports/builder", destination: "/insights/builder", permanent: true },
      { source: "/reports", destination: "/insights", permanent: true },
    ];
  },

  // NO REWRITE TO THE BACKEND (#2019). `server.mjs` proxies `/api/*` itself, with the forwarding
  // rules of `lib/proxy-headers.mjs`. A rewrite here matched case-insensitively, so `/API/…`
  // passed server.mjs's test and reached the backend with the visitor's own X-Forwarded-For.
  async rewrites() {
    return [
      // Serve the lightweight OAuth callback page without the Next.js app shell
      {
        source: "/connected",
        destination: "/connected.html",
      },
      {
        source: "/connected/:path*",
        destination: "/connected.html",
      },
    ];
  },

  // Inlined into the client bundle at build time. Both names carry the SAME value as
  // .next/BUILD_ID — NEXT_PUBLIC_BUILD_ID is what the service-worker registrar reads,
  // NEXT_BUILD_ID is the existing query-persistence buster (providers.tsx).
  env: {
    NEXT_PUBLIC_BUILD_ID: BUILD_ID,
    NEXT_BUILD_ID: BUILD_ID,
    // For an address the app loads whole, past the router that knows the base path.
    BALANCE_BASE_PATH: process.env.BALANCE_BASE_PATH || "",
  },

  // Static security headers on every path Next answers: server.mjs proxies /api/* before Next sees
  // it, and an exclusion of `api/` here also excluded `/API/…`, which Next matches without regard
  // to case (#2113). The app-document CSP is set per-request in middleware.ts; /connected keeps its
  // own inline-script CSP here (middleware deliberately skips it).
  async headers() {
    return [
      { source: "/(.*)", headers: securityHeaders },
      { source: "/connected", headers: connectedCspHeader },
      { source: "/connected.html", headers: connectedCspHeader },
      { source: "/connected/:path*", headers: connectedCspHeader },
    ];
  },
};

module.exports = nextConfig;
