import { NextResponse, type NextRequest } from "next/server";

import { buildContentSecurityPolicy } from "@/lib/csp";

// Per-request nonce CSP for app HTML documents. Setting the CSP on the *request*
// headers is what makes Next inject the nonce into its own framework/RSC <script> tags; we also set
// it on the response so the browser enforces it. `layout.tsx` reads `x-nonce` to nonce the one
// third-party inline script (next-themes). Everything else is same-origin, so `connect-src 'self'`
// holds and no `'unsafe-inline'` is needed.
//
// Excluded from the matcher below (handled elsewhere): `/api/*` (hardened by the backend),
// `/_next/*` and static files (no document CSP needed), and `/connected` + `/connected.html` — a
// static OAuth-callback page whose two inline scripts can't be nonced, so it keeps its own
// `'unsafe-inline'` CSP via next.config.js.
// RENAMED FROM `middleware.ts` FOR NEXT 16, which deprecated that convention in favour of
// `proxy`: it prints the warning on every boot and points at a codemod. The rename is the whole
// change — Next matches on the FILE name and on an export called `proxy` (or aliased to it), and
// the body, the matcher and the CSP are untouched.
export function proxy(request: NextRequest): NextResponse {
  const nonce = btoa(crypto.randomUUID());
  const isDev = process.env.NODE_ENV !== "production";
  const csp = buildContentSecurityPolicy(nonce, isDev);

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  // Next reads the nonce from the request's CSP header and stamps it onto the scripts it renders.
  requestHeaders.set("content-security-policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("content-security-policy", csp);
  return response;
}

export const config = {
  // Match document routes only: skip api, Next internals, the files in `public/` by name, and the
  // /connected OAuth callback. ANY OTHER PATH WITH A DOT IS A DOCUMENT TOO (G15): it is the
  // not-found page, and with every dotted path skipped, `/robots.txt` or `/x.y` answered without a
  // CSP. `security-headers.test.ts` holds this list to the files `public/` has. Each name is
  // anchored (#2019): `api`, `connected` and `favicon` skipped `/apiary` and `/connectedness` too.
  matcher: [
    "/((?!api/|_next/static/|_next/image$|connected(?:/|\\.html$|$)|fonts/|sw\\.js$|manifest\\.webmanifest$|favicon(?:\\.svg|-16x16\\.png|-32x32\\.png)$|android-chrome-(?:192x192|512x512|512x512-maskable)\\.png$|apple-touch-icon\\.png$|logo-mark\\.svg$|og-image\\.png$).*)",
  ],
};
