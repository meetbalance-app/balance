/**
 * The demo frontend's environment (#1636).
 *
 * It used to start with `...process.env`, and the unit filled that from `backend/.env`: the second
 * Next server, the one that serves every visitor of the public demo, held the operator's
 * `SECRET_KEY`, the bank key and every assistant key, although it reads none of them. The demo
 * backend was scrubbed the same way (`main.demo_subprocess_env`); this is its frontend half. It
 * keeps what a Node process needs to run and where this server binds, and the demo's own values.
 * `TRUSTED_PROXY_IPS` stays: the demo frontend is an edge too, and reads it from the environment or
 * from the file `BALANCE_FRONTEND_ENV_FILE` or `BALANCE_ENV_FILE` names, as the operator's does.
 *
 * So do the paths of the dashboard's certificate (#1764), and the demo answers HTTPS on :3001 the
 * way the operator's frontend does on :3000. A browser that received the app's HSTS header for the
 * box's name keeps that name to HTTPS on EVERY port — HSTS is per host, and `includeSubDomains`
 * only widens it to other names — so a plain-HTTP demo on the same name would stop opening once
 * the dashboard had been visited. Loopback keeps plain HTTP here too, for the demo's own renderer.
 */

/** The names of the operator's environment the demo frontend keeps. Anything else stays behind. */
export const DEMO_FRONTEND_KEEPS = Object.freeze([
  "PATH",
  "HOME",
  "TMPDIR",
  "LANG",
  "LC_ALL",
  "TZ",
  "NODE_ENV",
  "NODE_OPTIONS",
  "NEXT_DIST_DIR",
  "EXPOSE_HOST",
  "HOSTNAME_OVERRIDE",
  "HOSTNAME",
  "TRUSTED_PROXY_IPS",
  "BALANCE_ENV_FILE",
  "BALANCE_FRONTEND_ENV_FILE",
  "TLS_CERT_FILE",
  "TLS_KEY_FILE",
  "TLS_CA_FILE",
]);

/**
 * The environment of the demo frontend: the kept names from `env`, plus the demo's own values.
 *
 * @param {Record<string, string | undefined>} env the operator's frontend environment
 * @param {string} demoToken the demo backend's machine token (an HMAC of the operator's)
 * @returns {Record<string, string>}
 */
export function demoFrontendEnv(env, demoToken) {
  const kept = {};
  for (const name of DEMO_FRONTEND_KEEPS) {
    if (env[name] !== undefined) kept[name] = env[name];
  }
  return {
    ...kept,
    BALANCE_DEMO_SUBPROCESS: "true",
    API_TOKEN: demoToken,
    DASHBOARD_PORT: "3001",
    NEXT_PUBLIC_API_URL: "http://localhost:8100",
    // Point the server-side API proxy at the demo backend: the Dutch household's, and the American
    // household's beside it (#1822), for the visitors `lib/demo-household.mjs` sends there.
    BACKEND_URL: "http://localhost:8100",
    BACKEND_URL_US: "http://localhost:8101",
    // Template renders open the render page on THIS frontend (#1360): the page fetches its payload
    // from BACKEND_URL (BACKEND_URL_US for a render the American backend asked for), and only the
    // demo backend holds the demo's render session. The default (:3000) is the operator's
    // frontend, which asks the operator's backend.
    RENDER_SELF_ORIGIN: "http://127.0.0.1:3001",
  };
}
