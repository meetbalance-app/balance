import type { Metadata, Viewport } from "next";
import { cookies, headers } from "next/headers";
// THE APP'S FOUR FACES are `./fonts.css`: served from this origin, fetched by nothing at build or
// at run time (#1961). It declares the variables Tailwind and globals.css read (`--font-instrument`,
// `--font-newsreader`, `--font-lora`, `--font-mono`). Which faces, and why:
//   Instrument Sans, the body face and the designer's (ADR-0018), at 400-700: its `wght` axis
//   stops at 700, and her board uses 400 and 600;
//   Newsreader with its optical-size axis and its italic: discrete weights froze it at opsz 16 and
//   set every serif figure ~2.4% wider than her drawing, and Insights sets three things in italic;
//   Lora at 600, the wordmark only (handoff v3.2), on its own `font-logo` utility;
//   JetBrains Mono at 400, what `font-mono` names: ids, paths, keys and every `code` span.
import "./fonts.css";
import "./globals.css";
import { Providers } from "@/components/providers";
import { GROUND_OFF_BY_DEFAULT_SINCE, STORAGE_KEY } from "@/lib/ground";
import { REST_STORAGE_KEY } from "@/lib/rest";
import { AuthGate } from "@/components/auth/auth-gate";
import { ServiceWorkerRegistrar } from "@/components/pwa/service-worker-registrar";
import { PullToRefresh } from "@/components/pwa/pull-to-refresh";
import { OfflineIndicator } from "@/components/pwa/offline-indicator";
import { NavigationProgress } from "@/components/layout/navigation-progress";
import { C } from "@/lib/colors";
import { AVAILABLE_LOCALES, MESSAGES } from "@/lib/i18n/messages";
import { SOURCE_LOCALE, languageTag, type Locale } from "@/lib/i18n/locales";
import { translate } from "@/lib/i18n/translate";
const DEFAULT_METADATA_BASE = "http://localhost:3000";

function resolveMetadataBase(): URL {
  const candidate = process.env.NEXT_PUBLIC_APP_URL ?? DEFAULT_METADATA_BASE;
  try {
    return new URL(candidate);
  } catch {
    return new URL(DEFAULT_METADATA_BASE);
  }
}

/** What Balance is, from the one source of the core sentences (#1821): the landing, the README, the
 *  manifest and the help say the same sentence, and `scripts/check_core_sentences.py` holds them to
 *  it. English, like the `lang` below. */
const WHAT_IT_IS = translate(SOURCE_LOCALE, "about.whatItIs");

export const metadata: Metadata = {
  metadataBase: resolveMetadataBase(),
  title: "Balance",
  description: WHAT_IT_IS,
  manifest: "/manifest.webmanifest",
  applicationName: "Balance",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "Balance",
  },
  openGraph: {
    title: "Balance",
    description: WHAT_IT_IS,
    type: "website",
    images: [{ url: "/og-image.png", width: 1200, height: 630 }],
  },
  twitter: {
    card: "summary_large_image",
    title: "Balance",
    description: WHAT_IT_IS,
    images: ["/og-image.png"],
  },
  robots: { index: false, follow: false },
  icons: {
    icon: [
      { url: "/favicon.svg", type: "image/svg+xml" },
      { url: "/favicon-16x16.png", sizes: "16x16", type: "image/png" },
      { url: "/favicon-32x32.png", sizes: "32x32", type: "image/png" },
      { url: "/android-chrome-512x512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
};

export const viewport: Viewport = {
  // The SSR default for the browser / PWA status bar. `ThemeColorMeta` re-reads
  // `--c-statusbar` after hydration, so this only has to be the same ROLE — but it
  // was `C.income`, a semantic accent rather than a surface. That was invisible while
  // income happened to be a muted green; the v3.2 palette made it a deep green and the
  // bar rendered green, then flashed to the real statusbar colour on hydration.
  // Keep this pointing at the statusbar surface so the two can only ever agree.
  themeColor: C.statusbar,
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
};

async function resolveNoScriptCopy(): Promise<{ title: string; body: string }> {
  // Next 15: cookies() is async.
  const cookieStore = await cookies();
  const localeCookie = cookieStore.get("balance.locale")?.value?.slice(0, 2).toLowerCase() as
    Locale | undefined;
  const locale = localeCookie && AVAILABLE_LOCALES.includes(localeCookie) ? localeCookie : "en";
  const dict = MESSAGES[locale] ?? MESSAGES.en;
  return {
    title: dict?.common.loadError ?? "Could not load data",
    body:
      dict?.common.loadErrorBody ??
      "Balance requires JavaScript to run. Please enable JavaScript in your browser.",
  };
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const noScriptCopy = await resolveNoScriptCopy();
  // Per-request CSP nonce set by proxy.ts; threaded to next-themes' inline no-flash script.
  const nonce = (await headers()).get("x-nonce") ?? undefined;

  return (
    <html lang={languageTag(SOURCE_LOCALE)} suppressHydrationWarning>
      <body className="min-h-dvh">
        {/* THE GROUND'S NO-FLASH SCRIPT, and it is inline for the same reason next-themes' is.
            The curve is a `body` background, so React can only switch it after mount — which for
            a reader who turned it on means the plain page once, on every single page load. This
            runs before the first paint, reads the same stored blob the dashboard's own dialog
            writes (`STORAGE_KEY`, imported rather than retyped), applies the hook's own rule —
            only a `true` stored at v8 or later counts, an older `true` is v7's default and not a
            choice — and never throws: a browser with storage blocked simply keeps the plain page,
            which is the default. */}
        <script
          nonce={nonce}
          dangerouslySetInnerHTML={{
            __html:
              `try{var c=JSON.parse(localStorage.getItem(${JSON.stringify(STORAGE_KEY)})||"{}");` +
              `if(c&&c.ground===true&&c.version>=${GROUND_OFF_BY_DEFAULT_SINCE}){document.body.dataset.grond="on"}}catch(e){}` +
              /* THE BOARD'S REST, same script, same reason. Zen is the default, and part of its
                 geometry — the chart heights, the card material, the orb going still — is CSS
                 keyed on `data-rest`, which the provider stamps only after mount. Stamped here
                 first, with the provider's own rule (`restFromStored`: only "0" is the full
                 board), so that part is right from the first frame for every reader. What this
                 cannot reach is React's own half: `CardDetail` seeds its collapse from the
                 provider's initial state, which is Zen, so the reader who chose "Everything" still
                 sees the detail open on the mount effect — the return path `deferred-issues.md`
                 records. */
              `var r=null;try{r=localStorage.getItem(${JSON.stringify(REST_STORAGE_KEY)})}catch(e){}` +
              `document.documentElement.dataset.rest=r==="0"?"off":"on"`,
          }}
        />
        <noscript>
          <div style={{ padding: "2rem", fontFamily: "sans-serif", textAlign: "center" }}>
            <p style={{ margin: 0, fontWeight: 600 }}>{noScriptCopy.title}</p>
            <p style={{ marginTop: "0.5rem", marginBottom: 0 }}>{noScriptCopy.body}</p>
          </div>
        </noscript>
        <Providers nonce={nonce}>
          <NavigationProgress />
          <AuthGate>{children}</AuthGate>
          <OfflineIndicator />
          {/* INSIDE the query client, because the pull now refetches data instead of reloading
            the document. Still outside `AuthGate`, so the gesture keeps working on the login
            screen exactly as before. */}
          <PullToRefresh />
        </Providers>
        <ServiceWorkerRegistrar />
      </body>
    </html>
  );
}
