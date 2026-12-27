import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { NextRequest } from "next/server";

import { buildContentSecurityPolicy } from "./csp";
import { config as proxyConfig, proxy } from "../proxy";

type HeaderRule = { source: string; headers: { key: string; value: string }[] };

describe("frontend security headers (S2)", () => {
  it("applies static hardening headers to every path Next answers", async () => {
    // next.config.js is CommonJS at the repo root.
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]>; poweredByHeader?: boolean };
    };
    const config = mod.default;

    expect(config.poweredByHeader).toBe(false);

    const rules = await config.headers();
    const shared = rules.find((r) => r.source === "/(.*)");
    expect(shared).toBeDefined();
    const byKey = Object.fromEntries(shared!.headers.map((h) => [h.key, h.value]));
    expect(byKey["X-Frame-Options"]).toBe("DENY");
    expect(byKey["X-Content-Type-Options"]).toBe("nosniff");
    expect(byKey["Referrer-Policy"]).toBe("no-referrer");
    // The app-document CSP moved to proxy.ts (nonce-based) — the shared rule no longer sets it.
    expect(byKey["Content-Security-Policy"]).toBeUndefined();
  });

  it("#2113: the static headers reach every path Next answers, /API/… in capitals too", async () => {
    // Next matches a header's source without regard to case (its router's `getPathMatch`, strict
    // and not case-sensitive), so a rule that left out `api/` left out `/API/…` too, which
    // server.mjs does not proxy: Next's not-found page went out without these headers.
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]> };
    };
    const { getPathMatch } = await import("next/dist/shared/lib/router/utils/path-match");
    const shared = (await mod.default.headers()).find((r) =>
      r.headers.some((h) => h.key === "X-Frame-Options"),
    );
    const match = getPathMatch(shared!.source, {
      strict: true,
      removeUnnamedParams: true,
      sensitive: false,
    });
    for (const path of [
      "/",
      "/transactions",
      "/API/v1/x",
      "/Api/docs",
      "/api",
      "/_next/static/chunks/a.js",
      "/connected",
      "/settings/",
    ]) {
      expect(match(path), path).not.toBe(false);
    }
  });

  it("keeps an inline-script CSP carve-out for the static /connected OAuth callback page", async () => {
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]> };
    };
    const rules = await mod.default.headers();
    const connected = rules.find((r) => r.source === "/connected");
    expect(connected).toBeDefined();
    const csp = Object.fromEntries(connected!.headers.map((h) => [h.key, h.value]))[
      "Content-Security-Policy"
    ];
    // Its pre-paint inline scripts can't be nonced, so 'unsafe-inline' is retained HERE only.
    expect(csp).toContain("script-src 'self' 'unsafe-inline'");
    expect(csp).toContain("connect-src 'self'");
    expect(csp).toContain("object-src 'none'");
  });
});

describe("app-document CSP (nonce-based)", () => {
  it("is nonce'd with strict-dynamic and no unsafe-inline in production", () => {
    const csp = buildContentSecurityPolicy("TESTNONCE", false);
    expect(csp).toContain("script-src 'self' 'nonce-TESTNONCE' 'strict-dynamic'");
    expect(csp).not.toContain("'unsafe-inline'");
    expect(csp).not.toContain("'unsafe-eval'");
    // Explicit connect-src: all client calls are same-origin via /api.
    expect(csp).toContain("connect-src 'self'");
    // Regression guards for the two directives that must survive the migration.
    expect(csp).toContain("worker-src 'self' blob:");
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it("relaxes only for dev tooling (unsafe-eval + ws:) without unsafe-inline", () => {
    const csp = buildContentSecurityPolicy("N", true);
    expect(csp).toContain("'unsafe-eval'"); // React Fast Refresh
    expect(csp).toContain("connect-src 'self' ws:"); // HMR socket
    expect(csp).not.toContain("'unsafe-inline'");
    expect(csp).toContain("'nonce-N'");
  });
});

describe("the gaps the ZAP baseline found (G15-G18)", () => {
  /** The proxy's matcher as the regular expression Next compiles it to: anchored, whole path. */
  const matcher = new RegExp(`^${proxyConfig.matcher[0]}$`);

  it("G15: a path with a dot that is no file in public/ is a document, and gets the CSP", () => {
    for (const path of ["/robots.txt", "/sitemap.xml", "/x.y", "/backup.zip", "/transactions"]) {
      expect(matcher.test(path), path).toBe(true);
    }
    for (const path of ["/api/v1/x", "/_next/static/a.js", "/connected", "/connected.html"]) {
      expect(matcher.test(path), path).toBe(false);
    }
  });

  it("G15: every file public/ serves stays outside the matcher, so none of them gets a document CSP", () => {
    const publicDir = join(process.cwd(), "public");
    const files = readdirSync(publicDir, { withFileTypes: true }).flatMap((entry) =>
      entry.isDirectory()
        ? readdirSync(join(publicDir, entry.name)).map((name) => `/${entry.name}/${name}`)
        : [`/${entry.name}`],
    );
    expect(files.length).toBeGreaterThan(5);
    expect(files.filter((path) => matcher.test(path))).toEqual([]);
  });

  it("G16: no form posts anywhere but this origin, on the app and on the callback page", async () => {
    expect(buildContentSecurityPolicy("N", false)).toContain("form-action 'self'");
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]> };
    };
    const connected = (await mod.default.headers()).find((r) => r.source === "/connected");
    const csp = connected!.headers.find((h) => h.key === "Content-Security-Policy")!.value;
    expect(csp).toContain("form-action 'self'");
  });

  it("#2031: a page answer allows no <base> element and no form posting elsewhere", () => {
    const csp = proxy(new NextRequest("http://localhost/transactions")).headers.get(
      "content-security-policy",
    );
    expect(csp?.split("; ")).toEqual(
      expect.arrayContaining(["base-uri 'none'", "form-action 'self'"]),
    );
    expect(csp).not.toContain("base-uri 'self'");
  });

  it("#2031: the callback page's own policy says the same", async () => {
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]> };
    };
    const connected = (await mod.default.headers()).find((r) => r.source === "/connected");
    const csp = connected!.headers.find((h) => h.key === "Content-Security-Policy")!.value;
    expect(csp.split("; ")).toEqual(
      expect.arrayContaining(["base-uri 'none'", "form-action 'self'"]),
    );
  });

  it("G17 and G18: the cross-origin and permissions headers, as decided", async () => {
    const mod = (await import("../../next.config.js")) as {
      default: { headers: () => Promise<HeaderRule[]> };
    };
    const shared = (await mod.default.headers()).find((r) => r.source === "/(.*)");
    const byKey = Object.fromEntries(shared!.headers.map((h) => [h.key, h.value]));
    expect(byKey["Cross-Origin-Opener-Policy"]).toBe("same-origin-allow-popups");
    expect(byKey["Cross-Origin-Resource-Policy"]).toBe("same-origin");
    // Deliberately unset: cross-origin <img> (map tiles, bank logos) carry no resource policy.
    expect(byKey["Cross-Origin-Embedder-Policy"]).toBeUndefined();
    // The backend's own policy, read from app/main.py, so the two cannot drift apart.
    const backend = readFileSync(join(process.cwd(), "..", "backend", "app", "main.py"), "utf8");
    const policy = backend.match(/"Permissions-Policy", "([^"]+)"/)?.[1];
    expect(policy).toBeTruthy();
    expect(byKey["Permissions-Policy"]).toBe(policy);
  });
});

describe("#2019 — the proxy's edges", () => {
  /**
   * The matcher compiled by Next's own parser — the step `getMiddlewareMatchers` takes at build
   * time — and tested as Next tests it on a request: `new RegExp(regexp)`, case-sensitive.
   */
  const compiled = async () => {
    const { tryToParsePath } = await import("next/dist/lib/try-to-parse-path");
    const [source = ""] = proxyConfig.matcher;
    const { regexStr } = tryToParsePath(source);
    expect(regexStr).toBeTruthy();
    return new RegExp(regexStr!);
  };

  it("a page that only starts like an excluded name is a document, and gets the CSP", async () => {
    const matcher = await compiled();
    for (const path of [
      "/apiary",
      "/api",
      "/connectedness",
      "/connected-x",
      "/favicon-foo",
      "/favicon.ico",
      "/android-chrome-x",
      "/android-chrome-192x192.png.html",
    ]) {
      expect(matcher.test(path), path).toBe(true);
    }
    for (const path of [
      "/api/v1/x",
      "/connected",
      "/connected/",
      "/connected/bank",
      "/connected.html",
      "/favicon.svg",
      "/favicon-32x32.png",
      "/android-chrome-512x512-maskable.png",
    ]) {
      expect(matcher.test(path), path).toBe(false);
    }
  });

  it("no rewrite sends a request to the backend: /api/* goes through server.mjs's proxy alone", async () => {
    // Next matches a rewrite's source case-insensitively, so `/API/…` passed server.mjs's
    // `/api/` test and reached the backend through Next's own proxy, with the visitor's
    // X-Forwarded-For untouched; and `/api` without a slash went the same way.
    const mod = (await import("../../next.config.js")) as {
      default: { rewrites: () => Promise<{ source: string; destination: string }[]> };
    };
    const rules = await mod.default.rewrites();
    expect(rules.filter((rule) => !rule.destination.startsWith("/"))).toEqual([]);
  });
});
