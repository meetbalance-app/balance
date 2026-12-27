/**
 * Which demo household a visitor sees (#1822).
 *
 * The demo has one frontend (:3001, this server started by `server.mjs`) and two backends: the
 * Dutch household on :8100, for Dutch and every other visitor who does not read English, and the
 * American household in dollars on :8101, for every English reader (`main.DEMO_BACKENDS`). This
 * frontend sends a visitor's `/api/*` to one of them:
 *
 *   1. `?household=us|nl` on the address decides when it is there (a link that names a household);
 *   2. otherwise the household cookie, so a visitor stays where the first visit put them, with the
 *      session that household's backend gave them;
 *   3. otherwise that first visit's `Accept-Language`: English as the language the browser prefers
 *      most → "us", anything else, or no header → "nl".
 *
 * Whatever decided, the answer goes into the cookie whenever it differs from it. One public
 * address, one frontend, and no setting the operator has to make.
 */

/** The cookie that remembers a visitor's household. Not a secret: which demo they are looking at. */
export const DEMO_HOUSEHOLD_COOKIE = "balance_demo_household";

/** The households, as `demo_data.DEMO_HOUSEHOLDS` names them. The first is the default. */
const DEMO_HOUSEHOLDS = Object.freeze(["nl", "us"]);

const ONE_YEAR_SECONDS = 365 * 24 * 60 * 60;

/** @param {unknown} value @returns {"nl" | "us" | null} */
function known(value) {
  return typeof value === "string" && DEMO_HOUSEHOLDS.includes(value)
    ? /** @type {"nl" | "us"} */ (value)
    : null;
}

/**
 * The household a link names, from `?household=` on the request's path.
 *
 * @param {string} rawUrl the request's path and query, as Node hands it over
 * @returns {"nl" | "us" | null}
 */
function householdFromQuery(rawUrl) {
  try {
    return known(new URL(rawUrl, "http://demo.invalid").searchParams.get("household"));
  } catch {
    return null;
  }
}

/**
 * The household the cookie remembers.
 *
 * @param {string | undefined} cookieHeader the request's `Cookie` header
 * @returns {"nl" | "us" | null}
 */
function householdFromCookie(cookieHeader) {
  for (const part of (cookieHeader ?? "").split(";")) {
    const eq = part.indexOf("=");
    if (eq < 0) continue;
    if (part.slice(0, eq).trim() === DEMO_HOUSEHOLD_COOKIE) return known(part.slice(eq + 1).trim());
  }
  return null;
}

/**
 * The household of a first visit: "us" when English is the language the browser prefers most,
 * "nl" for any other language and for no header at all. The most preferred is the highest `q`
 * (1 when absent), the first of equals; a language with `q=0` is one the browser refuses.
 *
 * @param {string | undefined} header the request's `Accept-Language` header
 * @returns {"nl" | "us"}
 */
export function householdFromAcceptLanguage(header) {
  let best = null;
  let bestQ = 0;
  for (const entry of (header ?? "").split(",")) {
    const [tag, ...params] = entry.trim().split(";");
    if (!tag) continue;
    let q = 1;
    for (const param of params) {
      const [key, value] = param.trim().split("=");
      if (key === "q") q = Number.parseFloat(value ?? "");
    }
    if (!Number.isFinite(q) || q <= 0) continue;
    if (q > bestQ) {
      best = tag.trim().toLowerCase();
      bestQ = q;
    }
  }
  return best !== null && best.split("-")[0] === "en" ? "us" : "nl";
}

/**
 * The household a request is for, and whether the cookie has to be (re)written to say so.
 *
 * @param {{ url: string, cookie: string | undefined, acceptLanguage: string | undefined }} request
 * @returns {{ household: "nl" | "us", remember: boolean }}
 */
export function demoHousehold({ url, cookie, acceptLanguage }) {
  const remembered = householdFromCookie(cookie);
  const household =
    householdFromQuery(url) ?? remembered ?? householdFromAcceptLanguage(acceptLanguage);
  return { household, remember: household !== remembered };
}

/**
 * The `Set-Cookie` value that remembers `household` for a year. `HttpOnly`, because no script of
 * the app reads it; `Secure` when the request came over this server's own TLS.
 *
 * @param {"nl" | "us"} household
 * @param {{ secure: boolean }} options
 * @returns {string}
 */
export function householdCookie(household, { secure }) {
  return (
    `${DEMO_HOUSEHOLD_COOKIE}=${household}; Path=/; Max-Age=${ONE_YEAR_SECONDS}; SameSite=Lax; ` +
    `HttpOnly${secure ? "; Secure" : ""}`
  );
}

/**
 * The backend that serves `household`: `BACKEND_URL_US` for the American one when this server was
 * given it (only the demo frontend is, `lib/demo-env.mjs`), `BACKEND_URL` for everything else.
 *
 * @param {"nl" | "us"} household
 * @param {Record<string, string | undefined>} env
 * @returns {string}
 */
export function demoBackendFor(household, env) {
  if (household === "us" && env.BACKEND_URL_US) return env.BACKEND_URL_US;
  return env.BACKEND_URL ?? env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
}
