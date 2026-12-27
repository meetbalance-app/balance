/* The landing calls the backend with RELATIVE paths on its own origin (meetbalance.app):
   a reverse proxy routes /api/v1/waitlist and /api/v1/founding to the backend, so the
   waitlist + founding forms are same-origin — no API host to configure, no CORS. In dev,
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
   ONE SURFACE reads it, the home page's `#waitlist` section (App.tsx), and it lives here and not
   inside the form because a flag inside WaitlistForm could only blank itself, leaving a heading
   that still asks for an email address above nothing. The founding page does not read it: it takes
   no payment and its doors are the live demo and the install (Founding.tsx, #2604).
   The privacy page comes first: its form links to that page, so the build refuses this switch
   while PRIVACY_ENABLED below is off (vite.config.ts, #487).
   Its pair on the backend is WAITLIST_MAIL_OLD_SIGNUPS in backend/.env (#2145): the daily job mails
   the signups from before the double opt-in only once that is on, so turn both on together. */
export const WAITLIST_ENABLED: boolean = false;

/* THE PRIVACY, TERMS AND IMPRINT PAGES ARE IN THE TREE BUT NOT PUBLISHED, and these two are the
   switches. Same shape as the waitlist above and for the same reason: the pages are written and
   reviewable in the repository, and simply not reachable. Their text (src/legal.ts) is English on
   every locale, with each detail still to come shown as a marked placeholder (`[FULL NAME]`).
   TWO SWITCHES, BECAUSE THE PAGES GO LIVE AT DIFFERENT TIMES (the owner's decision of 6 October
   2026, #487): the privacy page goes live for the waitlist, on the lawyer's text; the terms and the
   imprint wait for Balance Cloud, and come with it.
     - PRIVACY_ENABLED publishes /privacy/, /nl/privacy/ and /de/privacy/.
     - CLOUD_LEGAL_ENABLED publishes /terms/ and /impressum/ in the same three locales.
   Each is read by everything that builds or names its pages, and those have to move together or
   a reader finds a dead link:
     - the foot inside the closing band, which names a page beside the licence line only while its
       switch is on (`ClosingBand` in components/Shared.tsx), and the row of pages on a legal page
       (components/Legal.tsx);
     - the build itself: vite.config.ts adds a page's three entries only while its switch is on, and
       scripts/prerender.mjs renders what was built, so `dist/` otherwise carries no such page and
       none of its text (src/legal.ts hands the bundle only the documents that are on). Unlinked is
       not the same as unpublished: a URL that resolves is live whether or not anything points at it.
   scripts/check_legal_pages.mjs holds the built site to both values, and CI builds it once more
   with PRIVACY_ENABLED flipped, in its own checkout, to prove the page renders; it flips this
   exact line, so keep its shape. To read the pages before they go live: `npm run dev` in landing/
   serves every page in the tree, these included. Flipping a switch to `true` is what publishes. */
export const PRIVACY_ENABLED: boolean = false;
export const CLOUD_LEGAL_ENABLED: boolean = false;

/** THE REPOSITORY IS PRIVATE, AND THIS SAYS SO (#1991). Until it is public, GitHub's private
    vulnerability reporting form and the SECURITY.md on GitHub both answer 404, so
    public/.well-known/security.txt names the mail address alone and SECURITY.md names it first.
    The page reads it for two things: the header's and the footer's GitHub links stand only while it
    is `true` (launch audit L-addenda-github), and so does the imprint's sentence naming the
    repository (src/legal.ts, #2874). scripts/check_landing_claims.mjs reads it too, and refuses a
    GitHub address in security.txt and in any page's head (source or built) while it is `false`.
    Flip it to `true` the day the repository is public AND its private vulnerability reporting is
    on, put the form back first in both files with the Policy line, put the repository back in the
    six pages' JSON-LD (`sameAs`, and `softwareLicense` to its LICENSE) if wanted, and publish the
    landing (the owner's line in #1825).
    @public */
export const REPO_PUBLIC: boolean = false;
