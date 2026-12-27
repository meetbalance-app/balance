/**
 * THE WELCOME LINK'S SETUP TOKEN (#2467). A hosted tenant answers at a hostname
 * anyone can guess from its first start, and whoever finished the setup wizard first owned it. The
 * hosting side now gives each tenant a setup token and hands it over once, in the welcome link:
 * `https://<host>/#setup=<token>`. A fragment, because a browser never sends it: no proxy, access
 * log or Referer sees it. While no account exists the backend opens setup only to a request that
 * carries it in `X-Setup-Token`.
 *
 * The token is taken out of the address bar at once (so it stays out of the history and a shared
 * screen), kept in this tab's session storage for a reload in the middle of setup, sent with the
 * setup calls only, and dropped when setup is done. It is never logged and never shown.
 *
 * "At once" is this module's first load (#2623): the strip below runs before the app renders or
 * asks the backend anything. Any `#setup=` fragment leaves the address bar, a token-shaped one
 * into this tab and a malformed one (a link cut short in a mail client) as a mark the setup screen
 * reads, so it can say the link does not work instead of asking for one.
 *
 * A spent `full` reset link's token (#2628) is kept differently: the server lets it open setup for
 * an hour from the spend, counted again from each `/setup` it lets through, so it lives in the
 * origin's local storage with that end beside it. Another tab, the installed app or the same
 * browser after the tab was closed finds it while the hour runs. It is dropped when the end
 * passes, when the server refuses it and when setup is finished, never by a garbled `#setup=`
 * link; what is left then is a mark with
 * no token, so the setup screen can say "request a new reset link" instead of asking for the
 * welcome link the owner never had.
 */

const STORAGE_KEY = "balance.setup-token";
const FRAGMENT = /^#setup=([A-Za-z0-9_-]{32,256})$/;
const SETUP_FRAGMENT = "#setup=";
const SETUP_TOKEN_HEADER = "X-Setup-Token";

const GRANT_KEY = "balance.setup-grant";
// As `password_reset_service.SETUP_GRANT_MINUTES`: the server's hour, never longer.
const GRANT_MS = 60 * 60 * 1000;
const TOKEN_SHAPE = /^[A-Za-z0-9_-]{32,256}$/;

// Where session storage refuses (a private window that has it off), the tab still holds it here.
let held: string | null = null;
// When `held` is a reset link's grant that local storage refused: its end, in epoch ms.
let heldUntil: number | null = null;
// The last welcome link this tab opened was cut short or garbled.
let malformed = false;
// The reset link's grant this page knew ended (run out or refused) and nothing replaced it.
let grantEnded = false;
// Counts the tokens this page took in, so a status read sent before one arrived does not drop it.
let generation = 0;

/**
 * What this tab holds for setup: a token, a link that was no token, a reset link's grant that
 * ended, or nothing.
 */
export type SetupTokenState = "held" | "malformed" | "ended" | "none";

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

function local(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** Write the grant; false when local storage refuses. */
function writeGrant(token: string, until: number): boolean {
  try {
    const store = local();
    if (!store) return false;
    store.setItem(GRANT_KEY, JSON.stringify({ token, until }));
    return true;
  } catch {
    return false;
  }
}

/** The grant ended: no token stays, only the mark that one was there. */
function endGrant(): void {
  held = heldUntil === null ? held : null;
  heldUntil = null;
  grantEnded = true;
  try {
    local()?.setItem(GRANT_KEY, JSON.stringify({ ended: true }));
  } catch {
    try {
      local()?.removeItem(GRANT_KEY);
    } catch {
      /* nothing kept */
    }
  }
}

function dropGrant(): void {
  heldUntil = null;
  grantEnded = false;
  try {
    local()?.removeItem(GRANT_KEY);
  } catch {
    /* nothing kept */
  }
}

/** The reset link's live grant in local storage, or null; an ended or run-out one marks `grantEnded`. */
function readGrant(): { token: string; until: number } | null {
  let raw: string | null;
  try {
    raw = local()?.getItem(GRANT_KEY) ?? null;
  } catch {
    return null;
  }
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    dropGrant();
    return null;
  }
  const grant = parsed as { token?: unknown; until?: unknown; ended?: unknown } | null;
  if (grant?.ended === true) {
    grantEnded = true;
    return null;
  }
  const { token, until } = grant ?? {};
  if (typeof token !== "string" || !TOKEN_SHAPE.test(token) || typeof until !== "number") {
    dropGrant();
    return null;
  }
  // Past its end, or further ahead than the server's hour (a clock set back since): ended.
  const now = Date.now();
  if (!(until > now) || until > now + GRANT_MS) {
    endGrant();
    return null;
  }
  return { token, until };
}

/** Move a token in the address bar's fragment into this tab, and take it out of the address bar. */
export function captureSetupToken(): void {
  if (typeof window === "undefined") return;
  const hash = window.location.hash;
  if (!hash.startsWith(SETUP_FRAGMENT)) return;
  const match = FRAGMENT.exec(hash);
  const token = match?.[1] ?? null;
  if (token !== null) {
    // The newest link decides: a token replaces whatever an earlier link left here.
    generation += 1;
    held = token;
    malformed = false;
    dropGrant();
  } else {
    // A link that is no token replaces an earlier welcome token, but never a reset link's grant
    // that still runs (#2628): a garbled `#setup=` link must not lock out the owner it was not for.
    const grantRuns =
      (held !== null && heldUntil !== null && heldUntil > Date.now()) || readGrant() !== null;
    if (!grantRuns) {
      held = null;
      malformed = true;
      dropGrant();
    }
  }
  try {
    if (token === null) storage()?.removeItem(STORAGE_KEY);
    else storage()?.setItem(STORAGE_KEY, token);
  } catch {
    /* storage full or refused: `held` keeps it for this page */
  }
  const { pathname, search } = window.location;
  window.history.replaceState(window.history.state, "", pathname + search);
}

function currentToken(): string | null {
  captureSetupToken();
  if (held !== null) {
    if (heldUntil === null || heldUntil > Date.now()) return held;
    endGrant();
  }
  const grant = readGrant();
  if (grant) return grant.token;
  try {
    return storage()?.getItem(STORAGE_KEY) || null;
  } catch {
    return null;
  }
}

/** Whether this tab can open setup: the setup screen asks this before it shows the wizard. */
export function setupTokenState(): SetupTokenState {
  if (currentToken() !== null) return "held";
  if (malformed) return "malformed";
  return grantEnded ? "ended" : "none";
}

/** The header the setup calls carry: the token when this tab has one, else none. */
export function setupTokenHeaders(): Record<string, string> {
  const token = currentToken();
  return token ? { [SETUP_TOKEN_HEADER]: token } : {};
}

/**
 * Hold a spent `full` reset link's token as the setup token (#2628). The link reset 2FA, so the
 * wizard runs again, and where setup asks a token the server lets that link's own token stand in
 * for it for an hour: no welcome link is mailed after a reset. Kept in local storage with its end,
 * so a closed tab or the installed app finds it; the newest link decides, so a welcome token this
 * tab held goes.
 */
export function holdSetupToken(token: string): void {
  if (!TOKEN_SHAPE.test(token)) return;
  generation += 1;
  malformed = false;
  grantEnded = false;
  held = null;
  heldUntil = null;
  try {
    storage()?.removeItem(STORAGE_KEY);
  } catch {
    /* nothing kept */
  }
  const until = Date.now() + GRANT_MS;
  if (!writeGrant(token, until)) {
    // Local storage refused: this page keeps it, with the same end.
    held = token;
    heldUntil = until;
  }
}

/**
 * A `/setup` the reset link's grant let through: the server counts its hour from now again
 * (`renew_setup_grant`), and so does this copy. A welcome token has no end here and is untouched.
 */
export function renewSetupGrant(): void {
  const until = Date.now() + GRANT_MS;
  if (held !== null && heldUntil !== null) {
    heldUntil = until;
    return;
  }
  if (held !== null) return;
  const grant = readGrant();
  if (grant) writeGrant(grant.token, until);
}

/**
 * The server refused the token this tab sent as `setup.token_required`. A reset link's grant is
 * then over (run out, a newer link, a revoke, a 2FA reset): its token is dropped, and the answer
 * says so, so the screen asks for a new reset link rather than the welcome link.
 */
export function setupTokenRefused(): boolean {
  if (held !== null && heldUntil === null) return false; // a welcome token
  if (held !== null || readGrant() !== null) {
    endGrant();
    return true;
  }
  if (grantEnded) return true;
  return false;
}

/**
 * Which tokens this page has taken in so far. A status read notes it when it is sent: an answer
 * saying setup is complete drops the token only when none arrived meanwhile (a reset link held
 * after the read went out, which reopened setup).
 */
export function setupTokenGeneration(): number {
  return generation;
}

/** Setup is done: the token opens nothing any more, so the browser keeps no copy. */
export function forgetSetupToken(): void {
  held = null;
  malformed = false;
  try {
    storage()?.removeItem(STORAGE_KEY);
  } catch {
    /* nothing kept */
  }
  dropGrant();
}

// Out of the address bar before the first render and before the first request (#2623).
captureSetupToken();
