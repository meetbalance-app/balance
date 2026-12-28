/* The landing calls the backend with RELATIVE paths on its own origin (meetbalance.app):
   a reverse proxy routes /api/v1/waitlist to the backend, so the waitlist form is
   same-origin — no API host to configure, no CORS. In dev,
   vite proxies /api → http://localhost:8000 (see vite.config.ts). API_BASE stays '' so
   `${API_BASE}/api/v1/…` resolves to a relative /api/v1/… path everywhere. */
export const API_BASE = '';

/* THE WAITLIST IS OFF THE PAGE UNTIL THE LEGAL SIDE IS DONE.
   HIDDEN, NOT PAUSED, and that is the whole difference: a paragraph explaining an absence is
   itself a promise, and this one has no date behind it. So the section leaves rather than
   apologises.
   NOTHING IS DELETED. The form, its copy in three locales, the honeypot, the rate limit and the
   backend endpoint are all untouched — flipping this to `true` brings the section back exactly
   as it was, and a reader with an old tab open still gets a working form rather than an error.
   ONE SURFACE reads it, `#waitlist` under the Cloud's price (page/Ways.tsx), and it lives here and
   not inside the form because a flag inside WaitlistForm could only blank itself, leaving a line
   that still asks for an email address above nothing.
   The privacy page comes first: its form links to that page, so the build refuses this switch
   while PRIVACY_ENABLED below is off (vite.config.ts, #487).
   Its pair on the backend is WAITLIST_MAIL_OLD_SIGNUPS in backend/.env (#2145): the daily job mails
   the signups from before the double opt-in only once that is on, so turn both on together. */
export const WAITLIST_ENABLED: boolean = false;

/* THE PRIVACY PAGE IS PUBLISHED, THE TERMS AND THE IMPRINT ARE NOT, and these two are the
   switches. Same shape as the waitlist above and for the same reason: the pages are written and
   reviewable in the repository, and simply not reachable. Their text (src/legal.ts) is English on
   every locale, with each detail still to come shown as a marked placeholder (`[FULL NAME]`).
   TWO SWITCHES, BECAUSE THE PAGES GO LIVE AT DIFFERENT TIMES (the owner's decision of 6 October
   2026, #487): the privacy page is on since 28 December 2026, ahead of the waitlist, which links to it; the terms and the
   imprint wait for Balance Cloud, and come with it.
     - PRIVACY_ENABLED publishes /privacy/, /nl/privacy/ and /de/privacy/.
     - CLOUD_LEGAL_ENABLED publishes /terms/ and /impressum/ in the same three locales.
   Each is read by everything that builds or names its pages, and those have to move together or
   a reader finds a dead link:
     - the foot of the home page (page/End.tsx) and of a legal page (`Foot` in
       components/Shared.tsx), which name a page beside the licence line only while its switch is
       on, and the row of pages on a legal page (components/Legal.tsx);
     - the build itself: vite.config.ts adds a page's three entries only while its switch is on, and
       scripts/prerender.mjs renders what was built, so `dist/` otherwise carries no such page and
       none of its text (src/legal.ts hands the bundle only the documents that are on). Unlinked is
       not the same as unpublished: a URL that resolves is live whether or not anything points at it.
   scripts/check_legal_pages.mjs holds the built site to both values, and CI builds it once more
   with PRIVACY_ENABLED flipped, in its own checkout, to prove the page renders; it flips this
   exact line, so keep its shape. To read the pages before they go live: `npm run dev` in landing/
   serves every page in the tree, these included. Flipping a switch to `true` is what publishes. */
export const PRIVACY_ENABLED: boolean = true;
export const CLOUD_LEGAL_ENABLED: boolean = false;

/** WHETHER THE REPOSITORY IS PUBLIC (#1991). While it is not, GitHub's private vulnerability
    reporting form and the SECURITY.md on GitHub both answer 404, so nothing names them. The
    imprint's sentence naming the repository stands only while it is `true` (src/legal.ts, #2874).
    scripts/check_landing_claims.mjs reads it too, and refuses a GitHub address in security.txt and
    in any page's head (source or built) while it is `false`.
    @public */
export const REPO_PUBLIC: boolean = true;
