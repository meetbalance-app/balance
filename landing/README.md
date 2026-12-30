# Balance — Landing page

The static marketing site for [meetbalance.app](https://meetbalance.app): a Vite SPA,
prerendered per locale at build time. meetbalance.app itself is on GitHub Pages:
`.github/workflows/landing-page.yml` builds and publishes it on every push to `main` that changes
the landing. An installation serves it too, on port 3100, only when `LANDING_PAGE=true` (off by
default — see [docs/self-hosting/configuration.md](../docs/self-hosting/configuration.md)). The
waitlist's form posts to no server: it opens the reader's own mail program with a message to
info@meetbalance.app, so the list is that mailbox, kept by hand (`src/components/WaitlistForm.tsx`).

- Build: `npm ci && npm run build` (the installer/updater do this on every run; the
  prerender reuses the frontend's Playwright browser).
- The page tells one story: a month as a hanging mobile, from the statement a bank gives to the
  amount that is left. `src/App.tsx` sets the order of its parts, `src/page/` holds them, and
  `src/mobile/` draws the mobile on a canvas: each part names a scene (`data-scene`), and the scroll
  turns one scene into the next. In a tall window the mobile is as large as the room above the words
  (`unitOf`), and a window under 440 px high, a phone on its side, has none: there the parts stand
  under each other. A reader who asked for less motion gets every scene still, and the
  prerendered HTML holds every word, so the page reads without JavaScript too.
- The words live in `src/story.ts` (the page's own sentences) and `src/copy.ts` (what it shares with
  the app, the legal pages and the checks), in EN/NL/DE; NL and DE are hand-written, never
  machine-translated. A string typed into a component appears in English on the Dutch and German
  pages, and `scripts/check_landing_untranslated.mjs` (repo root) fails the build on it.
- The hero's head and subline, the share card and the three heads' title and description are the core
  sentences of `about` in `frontend/src/lib/i18n/messages/en.json` (Dutch from `nl.json`; German's
  source is this page's own hero). `scripts/check_core_sentences.py` (repo root) fails when one of
  them says something else (#1821).
- The example month (`untangle` in `src/copy.ts`) is invented: an American statement in dollars, a
  Dutch and a German one in euros, every IBAN a documented example. Its categories and the lines
  under the free amount are the app's own words, the free amount is the closing balance less the
  bills still due and the card balances due, as `safe_to_spend.py` reckons it, and the row Balance
  asks about is a person the demo household asks about
  (`backend/tests/test_landing_says_how_balance_files.py`).
- The currency follows the page's language (#1857): the English page is in dollars, the Dutch and
  German pages in euros (`currencyForPage` in `src/prices.ts`), never the browser language, a stored
  choice or an IP address. On the English page the switch € / $ / £ beside the prices moves the
  prices and nothing else (#1877) and keeps nothing, so a reload opens in dollars. The owner's round
  prices per currency are in `src/prices.ts` (#1797).
- Balance Cloud is not open yet (#2073, the owner's decision of 5 October 2026). Until it is, the
  page says so with no date (`pricing.cloudNotOpen`), its sentences about the Cloud speak of later,
  and the heads' structured data offers only self-hosting. At the launch all three go back.
- The two pictures of the app are `public/screenshots/app-<locale>-{light,dark}.webp`, the demo with
  an invented household.
- The demo at `/demo/` is not in this folder: `scripts/static_demo/build.sh` (repo root) records the app
  into `dist/demo` after the build, so `npm run dev` has none. Link it with `demoUrl` in `src/urls.ts`.
- The bank finder (`src/page/BankFinder.tsx`) knows only the names in `src/banks.ts`, each looked up
  by hand in Enable Banking's own list on the day in `CHECKED`; its terms forbid collecting that list
  with a program. Look a name up again before changing it, and move the day with it.
- "Who makes Balance?" (`maker` in `src/story.ts`) is the owner's own voice: change it with their words.
- `scripts/check_landing_render.mjs` (repo root) renders the page in Node and holds all of the above
  in the three languages; `scripts/check_landing_currency.mjs` drives the built pages in Chromium.
- The founding page left the site in December 2026. `public/founding/` keeps its three addresses,
  each forwarding to the home page of its language.
- The reader's language lives in the URL path only (`/`, `/nl/`, `/de/`), so a
  link between pages is the language handoff: build every cross-page `href` from
  `src/urls.ts` (`HOME_URLS[locale]` and its siblings), never a literal. The language
  switchers are the one cross-locale link: they stay in their own page family and declare the
  target with `hrefLang`. `scripts/check_landing_links.mjs` (repo root) fails on a literal path
  in `src/` and on any built page whose navigation target — in whatever URL form — lands in
  another locale; CI and the preflight run it right after the build.
- The legal pages (`/privacy/`, `/terms/`, `/impressum/`, in all three locales) hang on
  two switches in `src/config.ts`, which put them in the build and their links in the foot:
  `PRIVACY_ENABLED` the privacy page, **published** since 28 December 2026, and
  `CLOUD_LEGAL_ENABLED` the terms and the imprint, which wait for Balance Cloud (#487). Their text
  is `src/legal.ts`, English on every locale for now, with each detail still to come shown as a
  marked placeholder (`[FULL NAME]`); a lawyer writes or reads the terms and the imprint before
  their switch goes on.
  `scripts/check_legal_pages.mjs` (repo root) holds the built site to both switches both ways.
- Analytics are optional and OFF: `src/umami.ts` adds the Umami tag only when `VITE_UMAMI_SRC`
  and `VITE_UMAMI_ID` are both set at build time (`.env.example`; real values go in the gitignored
  `.env.local`), and never under the prerender's browser, so the tag is never baked into the HTML
  and a build without them carries no trace of it. The primary buttons carry `data-umami-event`
  names, listed in `.env.example`.
- Every built page names the commit it was built from: `scripts/build-id.mjs`, wired into
  `vite.config.ts`, stamps `<meta name="balance-build" content="<commit>">` into its head at build
  time. The installer and the updater name the commit in `BALANCE_LANDING_COMMIT` (the installer: the commit of root's anchor, or
  root's own HEAD on a first install; the updater: its HEAD), since an update builds as a user whose
  git refuses root's tree (#2284); only a full
  commit id counts there, and without one the build asks git. Where neither names the commit, the
  build warns and stamps nothing.
  `scripts/smoke_public.sh` (repo root) reads it from every served page and is red when `landing/`
  differs between that commit and HEAD — a box still serving an older build. The CI `landing` job
  holds each built page to the stamp.
- The served installer (`meetbalance.app/install.sh`) is `public/install.sh`, a tracked
  symlink to the repo root `install.sh`, kept in lockstep by the release preflight.
- `public/.well-known/security.txt` (RFC 9116) names the routes `SECURITY.md` names for a
  security report, and expires a year after it was written: renew its `Expires` line before then.
  `backend/tests/test_landing_security_txt.py` holds it to `SECURITY.md` and to the type it is
  served as. While `REPO_PUBLIC` in `src/config.ts` is off (the repository is private), it names
  the mail address alone: `scripts/check_landing_claims.mjs` refuses a GitHub address in it (#1991).
- Dead code: `npm run knip:landing` in `frontend/` runs the frontend's knip over this directory
  (`knip.jsonc` names the page entries); the preflight and CI's `landing` job run it.
- Contributing: [CONTRIBUTING.md](../CONTRIBUTING.md)
