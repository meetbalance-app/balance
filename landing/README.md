# Balance — Landing page

The static marketing site for [meetbalance.app](https://meetbalance.app): a Vite SPA,
prerendered per locale at build time. meetbalance.app itself is on GitHub Pages:
`.github/workflows/landing-page.yml` builds and publishes it on every push to `main` that changes
the landing. An installation serves it too, on port 3100, only when `LANDING_PAGE=true` (off by
default — see [docs/self-hosting/configuration.md](../docs/self-hosting/configuration.md)). The
waitlist's form needs a backend on the page's own origin, which GitHub Pages does not have: give it
one before `WAITLIST_ENABLED` goes on.

- Build: `npm ci && npm run build` (the installer/updater do this on every run; the
  prerender reuses the frontend's Playwright browser).
- Copy lives in `src/copy.ts` (EN/NL/DE — NL and DE are hand-written, never
  machine-translated). That includes every word the mockup cards show (`cards`) and the
  mockups' dates, which follow the page's language through `Intl`; a string typed into
  `App.tsx` appears in English on the Dutch and German pages, and
  `scripts/check_landing_untranslated.mjs` (repo root) fails the build on it — a text node on a
  built NL/DE page that is identical to the English page and absent from that locale's copy.
- The hero's head and subline, the share card, the founding subline and the three heads' title and
  description are the core sentences of `about` in `frontend/src/lib/i18n/messages/en.json` (Dutch
  from `nl.json`; German's source is this page's own hero). The founding subline is the benefit and
  then `about.tagline`, which also opens the founding page's meta description and its three heads'
  description, og and twitter tags (German's tagline is its founding subline after the benefit,
  with the hosting clause its short form may drop, #1858). `scripts/check_core_sentences.py` (repo root) fails when one of them says something else
  (#1821).
- The stories are one list (`storyList` in `src/App.tsx`: five since the calmer page of 11 October
  2026, Internal transfers first), and a story's side follows its place in it, never a flag on the
  story. `scripts/check_landing_render.mjs` (repo root) renders the pages in Node and proves it by
  taking each story above the last away in turn; it also holds the English pages to American English: no *euro*, no *categorisation*, no
  *Every dollar has a job*, no decimal comma.
- The Insights story's card is the app's own finding 01, *What stood out*, in the app's words
  (`insightsPage.findings` in the app's message files) — the report for the accountant is the
  story's short last sentence and nothing on the card (#1897). The card holds thirteen months of one
  category of a demo household (the American household's Shopping on the English page, the Dutch
  household's groceries on the others) and derives the normal and the figure from them by the
  server's rules. It draws what a finding in the app draws (#2063): the app's twelve-month line, the
  shown month and the eleven before it, with a gold dot on the month, and no band, normal line or
  month initials. `backend/tests/test_landing_insights_card.py` seeds both households and holds
  those months to what Insights answers for September 2026, the twelve drawn to the finding's own
  line; `scripts/check_landing_render.mjs` holds the rendered card to the app's words, its drawing
  and those rules. The figure is in the app's serif, as the app's findings set it.
- The currency follows the page's language (#1857): the English page is in dollars, the Dutch and
  German pages in euros (`currencyForPage` in `src/prices.ts`) — never the browser language, never
  a stored choice, never an IP address. The prerendered HTML carries the same, and the English
  head's JSON-LD offers are in dollars. The owner's round prices per currency and what follows from
  them are `src/prices.ts` (#1797). On the English page the switch € / $ / £ at the prices moves
  the prices and nothing else (#1877) — the hero's amount, the story cards and the board under the
  hero stay in dollars — and keeps nothing: no `localStorage`, no cookie, no URL parameter, so a
  reload or a language chosen again opens in dollars. The English page is American everywhere: its
  story cards name American shops and account labels with amounts the American demo household
  books, and write a day and a month as the en-US formatter does, "next Oct 9" (#2129), where the
  Dutch and German cards put the day first. The German page is German in the same way (#1903): its cards name German shops and
  services (REWE, Telekom, Aral, Vapiano) and show two documented German example
  IBANs, with amounts in euros that the Dutch demo household books in September
  (`backend/tests/test_landing_german_cards.py` holds them to it), written the German way, the
  sign after the figure with a no-break space ("−64,21 €", #2074), and so is the hero's amount,
  "1.842 €" (#2129). On every page the row Balance asks about is a person, never a shop it files
  itself (#2129): the Dutch household's babysitter S. de Boer, the same person as S. Bauer on the
  German page, and the American household's K. Brooks on the English page, the rows the demos ask
  about (`backend/tests/test_landing_says_how_balance_files.py`); the Dutch page keeps its Dutch
  examples and its own figures, and the Dutch and English cards keep the sign in front. It never changes the language, and Dutch and German carry no switch: they
  write their € prices out in `copy.ts`. The founding page takes no payment and names no amount:
  its founding checkout went in #2604, and the one-time amounts and the sponsorship with it (the
  owner's choice A); where the amounts stood, it offers the install and, while `DEMO_LINKED` in
  `src/config.ts` is on, the live demo. It is off since the launch: nothing on the page links the demo.
  `scripts/check_landing_render.mjs` holds each page's render to its currency, and
  `scripts/check_landing_currency.mjs` (both repo root) holds the rest in Chromium over the built
  pages.
- The payment line under the Cloud price follows the reader's payment route, never the currency
  (#1888, the owner's decision in #1802): in the EU *Payment by card, Apple Pay or Google Pay,
  through Stripe.*, outside it *Payment by card.*, in any currency. The route follows the reader's
  country, which the page does not know — no request leaves it and no IP address is read — so the
  page's language decides, as it does the currency: English by card, Dutch and German on the EU
  route (through Stripe, which the owner's decision of 25 October 2026 put in place of Mollie).
  `paymentRoute` in `src/prices.ts` takes a country (ISO 3166-1 alpha-2) as the seam a known one
  plugs into, and `App`'s `country` prop hands it there; nothing passes one yet. Once a country is
  known it wins over the language. `scripts/check_landing_render.mjs` holds both rules.
- Balance Cloud is not open yet (#2073, the owner's decision of 5 October 2026). Until it is, the
  Cloud price column carries a line saying so, with no date, across from the install caption
  (`pricing.cloudNotOpen`); `openSource.cloud` and `cta.sub` speak of it in the future; and the
  heads' structured data offer only self-hosting. At the launch all three go back: the line goes,
  the sentences return to the present, and the Cloud offer returns to the three heads.
  `scripts/check_landing_render.mjs` holds the state until then.
- The board under the hero is a capture of the live demo: `board-en-<currency>.webp` for the
  English page, `board-nl.webp` and `board-de.webp` (always euros) for the others, all in
  `public/screenshots/`, made by `npm run board:capture -- --demo <url> --household <nl|us>
  --currency <EUR|USD|GBP> [--locale nl|de]` (`scripts/capture-board.mjs`: 1248 CSS px at 2x, the
  five cards only, on a transparent ground). A dollar or pound board cannot be made honestly yet —
  the board's totals are in the base currency, EUR until #1851, and there is no household in pounds
  — so `BOARD_STAND_IN` in `src/prices.ts` lends both the euro board, and the capture refuses a
  board whose amounts carry another sign. `scripts/check_landing_render.mjs` fails the day a real
  `board-en-usd.webp` or `board-en-gbp.webp` lands while its stand-in is still there.
- "Your statement, untangled" (`src/components/Untangle.tsx`, the owner's concept A of 11 October
  2026) stands between the hero and the board, and the header's first link goes to it
  (`nav.untangled`). An example statement per language (an American export in dollars, a Dutch and a
  German one in euros, every name invented and every IBAN a documented example) untangles on
  scroll in the app's own steps and words, and ends on the hero's figure: the closing balance less
  the bills still due and the card balances due, as `safe_to_spend.py` reckons it. The data and the
  labels are `untangle` in `src/copy.ts`; the comment at the top of `Untangle.tsx` cites the backend
  for each step. The stage and the still pictures are their own chunk (`UntangleScenes.tsx`), built
  only when the reader comes near the section, or under reduced motion, where a still story (before,
  after, the number) takes the stage's place. The board under it keeps the demo household's own
  figures, and its caption carries the story's example label.
- The reader's language lives in the URL path only (`/`, `/nl/`, `/de/`, `/founding/…`), so a
  link between pages is the language handoff: build every cross-page `href` from
  `src/urls.ts` (`HOME_URLS[locale]`, `FOUNDING_URLS[locale]`), never a literal. The language
  switchers are the one cross-locale link: they stay in their own page family and declare the
  target with `hrefLang`. `scripts/check_landing_links.mjs` (repo root) fails on a literal path
  in `src/` and on any built page whose navigation target — in whatever URL form — lands in
  another locale; CI and the preflight run it right after the build.
- The legal pages (`/privacy/`, `/terms/`, `/impressum/`, in all three locales) are written and
  **not published**: two switches in `src/config.ts` keep them out of the build and their links out
  of the foot — `PRIVACY_ENABLED` the privacy page, which goes live for the waitlist, and
  `CLOUD_LEGAL_ENABLED` the terms and the imprint, which wait for Balance Cloud (#487). Their text
  is `src/legal.ts`, English on every locale for now, with each detail still to come shown as a
  marked placeholder (`[FULL NAME]`); a lawyer writes or reads it before a switch goes on.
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
