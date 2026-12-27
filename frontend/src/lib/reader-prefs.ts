/**
 * A CHOICE BELONGS TO THE READER, NOT TO THE BROWSER.
 *
 * Measured 30 August 2026: this install held THIRTY server-side rows saying "I dismissed that" —
 * dashboard alerts, recurring-tab overrides, rule suggestions — and ZERO bytes saying "this is my
 * board". Every dismissal already travelled to another device and no choice did, a split nobody
 * chose; it fell out of where each feature happened to be built.
 * `backend/app/models/recurring_tab_override.py` had even written the principle down ("stored here
 * so it survives page reloads and device changes") without it ever reaching the layout.
 *
 * THE SERVER IS THE TRUTH, `localStorage` IS THE MIRROR — and the mirror is not an afterthought.
 * The theme and the locale are read while the first frame is being painted; waiting for a request
 * there would trade a board that resets for a board that flashes. So: paint from the mirror, ask
 * the server, reconcile. A reader on one device never sees the difference; a reader on a second
 * device gets their own board instead of the default.
 *
 * WHAT STAYS ON THE DEVICE, and both are about meaning rather than size — the same two the backend
 * allowlist excludes:
 *   · the four WebAuthn app-lock keys: a credential registered here is not a credential there;
 *   · `balance.offline.last-live-read-at`: its whole content is "when did THIS browser last reach
 *     the API", so sharing it would tell a phone that has been dark for a day that its data is two
 *     minutes old.
 */

import { api } from "@/lib/api";

/** Preference key → the `localStorage` key that mirrors it. Mirrors the backend allowlist.
 *  @internal Test seam (#1560): tests seed storage under the real keys rather than retype them. */
export const READER_PREFS = {
  "dashboard.config": "balance.dashboard.config",
  "dashboard.rest": "balance.dashboard.rest",
  locale: "balance.locale",
  theme: "balance-theme",
  "categorize.recent": "balance.categorize.recent",
  "investments.first-value-notice": "balance.investments.first-value-notice.v1",
  "app-lock-onboarding": "balance.app-lock-onboarding.v1",
  "txn.presets": "balance.txn.presets.v1",
  "welcome-card": "balance.welcome-card.v1",
  "insights.row": "balance.insights.row.v1",
} as const;

export type ReaderPrefKey = keyof typeof READER_PREFS;

/* Module-local: the list is how `syncReaderPrefs` walks the set, not a second public name for
   `READER_PREFS`. Exported it was dead weight the dead-code gate rightly flagged. */
const READER_PREF_KEYS = Object.keys(READER_PREFS) as ReaderPrefKey[];

/* Live consumers. The board, Zen, the locale and the theme each hold their value in React state,
   so a reconcile that only rewrote the mirror would sit there unread until the next reload — which
   is the very thing this removes. They subscribe; everything else (the two dismissals, the recent
   categories, the saved filters) is read at the moment it is needed and the mirror is enough. */
type Listener = (key: ReaderPrefKey, value: string | null) => void;
const listeners = new Set<Listener>();

export function onReaderPrefChange(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function announce(key: ReaderPrefKey, value: string | null): void {
  for (const fn of listeners) {
    try {
      fn(key, value);
    } catch {
      // One bad subscriber must not stop the others from hearing about it.
    }
  }
}

export function readLocal(key: ReaderPrefKey): string | null {
  try {
    return window.localStorage.getItem(READER_PREFS[key]);
  } catch {
    return null; // private window, or site data blocked
  }
}

/* Module-local for the same reason: every caller outside this file wants `writePreference`,
   which writes BOTH sides. A public mirror-only write would be a way to store a choice that
   never reaches the reader's other devices — the defect this module exists to remove. The one
   exception is `rewriteMirror` below, and its docstring says why it is not that. */
function writeLocal(key: ReaderPrefKey, value: string): boolean {
  try {
    window.localStorage.setItem(READER_PREFS[key], value);
    return true;
  } catch {
    return false; // quota, private mode, blocked — the caller says so
  }
}

/**
 * Re-encode what THIS BROWSER already holds, in the mirror only — for a migration, never for a
 * choice.
 *
 * A migration is a pure function of the stored blob: every reader applies it on every read, so
 * the server's copy needs no rewriting for the board to be right anywhere. What it must NOT do is
 * travel. The dashboard's config migration used to go through `writePreference`, which was
 * harmless while it only ever ran before the server existed; the first version bump after it
 * (v8, 13 September 2026) made every browser with an old mirror PUT that mirror — as it stood
 * before the reconcile — over whatever the reader had chosen since on another device: the phone
 * opened in the evening reverted the curve the laptop had turned on that morning. A migration
 * that stays in the mirror cannot do that: the reconcile then brings the server's newer board in
 * over it, and the reader's next choice writes the current version to both sides.
 */
export function rewriteMirror(key: ReaderPrefKey, value: string): boolean {
  return writeLocal(key, value);
}

/**
 * Store a choice: the mirror now, the server as well.
 *
 * Resolves to whether the change will SURVIVE — true when either side took it. Before the server
 * existed this could only ever be the mirror's answer, and a private window then got an Undo bar
 * confirming something the next load erased. Now a blocked `localStorage` costs a slower first
 * paint and nothing else, which is why the two are ORed rather than ANDed.
 */
export async function writePreference(key: ReaderPrefKey, value: string): Promise<boolean> {
  const mirrored = writeLocal(key, value);
  try {
    await api.preferences.write(key, value);
    return true;
  } catch {
    return mirrored;
  }
}

/**
 * Reconcile this browser with the reader's own choices.
 *
 * Three cases, and the third is what makes an upgrade safe:
 *   · the server has it and the mirror disagrees → the server wins, the mirror is rewritten and
 *     the live consumers hear about it;
 *   · the server has it and they agree → nothing happens, which is every load after the first;
 *   · the server does NOT have it and the mirror does → this browser's existing choice is pushed
 *     up. That is the migration. There is nothing for the backend to migrate — it cannot see
 *     `localStorage` — so the first browser to run this hands the reader's current board over,
 *     and an upgrade loses nothing.
 *
 * Never throws: a reader whose server is briefly unreachable keeps the board in front of them.
 *
 * RETURNS HOW MANY ADOPTIONS FAILED, because the first version returned nothing and swallowed
 * them. Measured on the running app: the three adoption writes came back 403 (the CSRF token was
 * not set yet) and vanished into a bare `.catch()`. An existing reader would have kept their board
 * in this browser and met the default on their next device, with nothing anywhere saying why. The
 * caller waits for auth now, and it can see a failure if one happens anyway.
 */
export async function syncReaderPrefs(): Promise<{ adopted: number; failed: number }> {
  let stored: Record<string, string>;
  try {
    stored = (await api.preferences.read()).items ?? {};
  } catch {
    return { adopted: 0, failed: 0 };
  }

  const adopt: Promise<boolean>[] = [];
  for (const key of READER_PREF_KEYS) {
    const remote = stored[key];
    const local = readLocal(key);
    if (remote !== undefined) {
      if (remote !== local) {
        writeLocal(key, remote);
        announce(key, remote);
      }
      continue;
    }
    if (local !== null) {
      adopt.push(
        api.preferences
          .write(key, local)
          .then(() => true)
          .catch(() => false),
      );
    }
  }
  const results = await Promise.all(adopt);
  return {
    adopted: results.filter(Boolean).length,
    failed: results.filter((ok) => !ok).length,
  };
}
