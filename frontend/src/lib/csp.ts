// Content-Security-Policy for the app's HTML documents, built per-request with a nonce so we can
// drop `script-src 'unsafe-inline'`. `proxy.ts` mints the nonce, sets this CSP on
// both the request headers (so Next injects the nonce into its own framework/RSC <script> tags) and
// the response, and `layout.tsx` threads the nonce into the one third-party inline script
// (next-themes' no-flash setter).
//
// Kept as a pure function so `security-headers.test.ts` can assert its shape without a live request.
//
// - `'strict-dynamic'` lets the nonce'd bootstrap load Next's chunk scripts while CSP3 browsers
//   ignore `'self'`/host allowlists for scripts; old browsers fall back to `'self'`.
// - `connect-src 'self'`: every client network call is same-origin via the `/api/*` proxy — there is
//   NO external fetch/XHR/WS/SSE target. (Map tiles + bank logos are <img>, governed by img-src.)
// - `style-src` is intentionally left unset (no `default-src`): inline `style={{…}}` is pervasive.
// - `worker-src 'self' blob:` keeps the same-origin SW + the blob worker browser-image-compression
//   spawns for receipt uploads.
// - `base-uri 'none'` (#2031): no page sets a <base>, so an injected one cannot re-point the
//   relative URLs the page's scripts and links resolve against.
// - `form-action 'self'` (G16): no form in the app posts anywhere but its own origin — sign-in, 2FA
//   and passkeys post through `/api`, and the bank link is a navigation, not a form — so an
//   injected form cannot post elsewhere either.
// - dev adds `'unsafe-eval'` (React Fast Refresh) and `ws:` (the HMR socket).
export function buildContentSecurityPolicy(nonce: string, isDev: boolean): string {
  const scriptSrc = isDev
    ? `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'unsafe-eval'`
    : `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'`;
  const connectSrc = isDev ? "connect-src 'self' ws:" : "connect-src 'self'";
  return [
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "object-src 'none'",
    scriptSrc,
    connectSrc,
    "worker-src 'self' blob:",
    "form-action 'self'",
  ].join("; ");
}
