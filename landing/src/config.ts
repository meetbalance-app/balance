/* THE WAITLIST. On since 28 December 2026, after the privacy page: its form links to that page, so
   the build refuses this switch while PRIVACY_ENABLED below is off (vite.config.ts, #487). The form
   opens the reader's own mail program and posts nothing (components/WaitlistForm.tsx).
   Two surfaces read it: the card in page/Ways.tsx with the button that opens it, and the waitlist's
   row on the privacy page (legal.ts). */
export const WAITLIST_ENABLED: boolean = true;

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
   scripts/check_legal_pages.mjs holds the built site to both values. To read the pages before they go live: `npm run dev` in landing/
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
