"use client";

import { useEffect, useState } from "react";
import { resolveChartColors, withAlpha } from "@/lib/colors";
import { AlertTriangle, Home, RefreshCcw, RotateCcw } from "lucide-react";
import { reportFrontendError } from "@/lib/telemetry";

type GlobalErrorProps = {
  error: Error & { digest?: string };
  reset: () => void;
};

export default function GlobalError({ error, reset }: GlobalErrorProps) {
  const [isDark, setIsDark] = useState(false);

  // The error's own text goes to the console only (#1786). This boundary renders outside the i18n
  // provider, so its sentences below are English.
  useEffect(() => {
    reportFrontendError(error, {
      source: "NextGlobalErrorBoundary",
    });
  }, [error]);

  /**
   * THE STORED CHOICE DECIDES, and the system preference only fills a gap.
   *
   * This read used to be `fromClass || fromMedia`, which is the one shape a theme check must never
   * have: an OR cannot express "light, deliberately". A reader who picked light on a machine set to
   * dark got a dark crash page, because `fromMedia` was true and the OR did not care that a choice
   * had been made.
   *
   * Reading the class instead would not fix it here. This boundary renders its OWN `<html>` (below,
   * as Next requires of a global error), so next-themes' class is not on the element by the time
   * this runs — the class check is blind on this page by construction, which is presumably why the
   * media query was ORed in to begin with.
   *
   * `localStorage` is the source next-themes itself reads, it survives the boundary, and its three
   * values are exactly the three modes: an explicit "light"/"dark" wins, and only "system" — or no
   * choice yet — consults the machine.
   */
  useEffect(() => {
    let stored: string | null = null;
    try {
      stored = typeof window !== "undefined" ? window.localStorage.getItem("balance-theme") : null;
    } catch {
      // Private mode, or storage disabled. Fall through to the system preference.
    }
    if (stored === "dark" || stored === "light") {
      setIsDark(stored === "dark");
      return;
    }
    setIsDark(
      typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches,
    );
  }, []);

  // Resolved from the palette module, NOT inlined. This boundary renders outside the
  // app's CSS layer, so it cannot use custom properties — but colors.ts is plain JS and
  // has no such dependency. The values used to be hand-copied approximations that had
  // drifted (bodyBg #2a251f against the shipped #140f09), so the error page was the one
  // surface no palette change ever reached. Alphas stay literal: they are compositing
  // ratios, not colours.
  const p = resolveChartColors(isDark).C;
  const colors = {
    bodyBg: p.bgBase,
    bodyFg: p.textPrimary,
    cardBg: p.surface,
    cardBorder: withAlpha(p.border, isDark ? 0.9 : 0.7),
    cardShadow: isDark ? "0 16px 38px rgba(0,0,0,0.45)" : "0 12px 34px rgba(60,50,35,0.08)",
    iconBorder: withAlpha(p.danger, isDark ? 0.35 : 0.28),
    iconBg: withAlpha(p.borderSoft, isDark ? 0.65 : 0.9),
    iconFg: p.danger,
    bodyMuted: p.muted,
    detailsLabel: p.muted,
    primaryBorder: isDark ? p.textPrimary : p.accent,
    primaryBg: isDark ? p.textPrimary : p.accent,
    primaryFg: isDark ? p.bgBase : p.surface,
    secondaryBorder: withAlpha(p.borderStrong, 0.95),
    secondaryBg: p.surface,
    secondaryFg: p.muted,
  };

  return (
    <html lang="en-US" suppressHydrationWarning>
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          /* SYSTEM FIRST, AND DELIBERATELY NOT ONE OF THE APP'S FOUR FACES. This screen replaces
             the root layout when the root layout itself has failed, so none of `layout.tsx`'s
             fonts (`fonts.css`) are on the page and no `var(--font-...)` resolves to
             anything. A system stack is the only thing that can be relied on here.
             It used to start with `Inter`, which is neither loaded by this app nor present on
             most machines, so the first entry delivered nothing and the second one — the actual
             system face — did all the work. Saying so is the whole change. */
          fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
          background: colors.bodyBg,
          color: colors.bodyFg,
          display: "grid",
          placeItems: "center",
          padding: "1.5rem",
        }}
      >
        <main
          style={{
            width: "100%",
            maxWidth: "760px",
            border: `1px solid ${colors.cardBorder}`,
            background: colors.cardBg,
            borderRadius: "20px",
            boxShadow: colors.cardShadow,
            overflow: "hidden",
          }}
        >
          <div style={{ padding: "1.75rem" }}>
            <div
              style={{
                display: "inline-flex",
                width: "44px",
                height: "44px",
                alignItems: "center",
                justifyContent: "center",
                borderRadius: "12px",
                border: `1px solid ${colors.iconBorder}`,
                background: colors.iconBg,
                color: colors.iconFg,
              }}
            >
              <AlertTriangle size={20} />
            </div>

            <h1 style={{ margin: "1rem 0 0.5rem", fontSize: "1.5rem", lineHeight: 1.25 }}>
              Something went wrong
            </h1>
            <p style={{ margin: 0, color: colors.bodyMuted }}>
              The app hit an unexpected error. You can try again or reload the page.
            </p>

            <div style={{ marginTop: "1.1rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={reset}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.4rem",
                  padding: "0.55rem 0.8rem",
                  borderRadius: "10px",
                  border: `1px solid ${colors.primaryBorder}`,
                  background: colors.primaryBg,
                  color: colors.primaryFg,
                  cursor: "pointer",
                  fontWeight: 600,
                }}
              >
                <RotateCcw size={14} />
                Try again
              </button>

              <button
                type="button"
                onClick={() => window.location.reload()}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.4rem",
                  padding: "0.55rem 0.8rem",
                  borderRadius: "10px",
                  border: `1px solid ${colors.secondaryBorder}`,
                  background: colors.secondaryBg,
                  color: colors.secondaryFg,
                  cursor: "pointer",
                  fontWeight: 600,
                }}
              >
                <RefreshCcw size={14} />
                Reload page
              </button>

              {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- global-error replaces the root layout; next/link's router context is unavailable here, so a full-reload anchor is required. */}
              <a
                href="/"
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.4rem",
                  padding: "0.55rem 0.8rem",
                  borderRadius: "10px",
                  border: `1px solid ${colors.secondaryBorder}`,
                  background: colors.secondaryBg,
                  color: colors.secondaryFg,
                  textDecoration: "none",
                  fontWeight: 600,
                }}
              >
                <Home size={14} />
                Back to dashboard
              </a>
            </div>

            <p style={{ margin: "1rem 0 0", fontSize: "0.8rem", color: colors.detailsLabel }}>
              If this keeps happening, check app logs and restart services.
            </p>
          </div>
        </main>
      </body>
    </html>
  );
}
