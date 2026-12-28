"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { Loader2 } from "lucide-react";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { ThemeSwitcher } from "@/components/ui/theme-switcher";
import { LoginForm } from "@/components/auth/login-form";
import { SetupForm } from "@/components/auth/setup-form";
import { SetupTokenGate } from "@/components/auth/setup-token-gate";
import { BrandMark } from "@/components/ui/brand-mark";
import { useAuth } from "@/lib/auth/context";
import { setupTokenState } from "@/lib/auth/setup-token";
import { useT } from "@/lib/i18n/context";
import {
  heldSignedInAnswers,
  preloadWhenSignedIn,
  startSignedInPreloads,
  startSignedInPreloadsWhenIdle,
} from "@/lib/signed-in-chunks";

function AuthShell({
  children,
  awaitingStatus = false,
}: {
  children: React.ReactNode;
  awaitingStatus?: boolean;
}) {
  const t = useT();

  /* ON A PHONE THIS SHELL IS ITS OWN SCROLL CONTAINER (owner, 28 October 2026: the setup form ran
     past the bottom of an iPhone and the page would not scroll). Below 768 `globals.css` pins
     `html` and `body` to the viewport for `MobileAppShell`, which scrolls its own `main` — and this
     shell renders outside it, so nothing scrolled and setup could not be finished. `max-md:` is the
     same breakpoint as that lock. `justify-start` with `my-auto` on the column centres a short form
     and starts a tall one at the top: `justify-center` on an overflowing column pushes its head out
     of reach above the scroll origin. `relative` lets the theme and language chips scroll with the
     page instead of floating over the form. The paddings add the safe-area insets, which read zero
     until the viewport opts in with `viewport-fit=cover` (layout.tsx does not yet); the 2.5rem and
     1rem floors are what keep the form off the screen's edges today. The desktop keeps its classes
     and the document scroll. */
  return (
    <div
      data-auth-shell
      // Whether the status has answered (#2824): the sign-in form no longer tells (#2822), and a
      // test that means "the gate kept me out" waits for "answered".
      data-auth-status={awaitingStatus ? "pending" : "answered"}
      className="min-h-dvh flex flex-col items-center justify-center bg-bg-base px-4 py-10 max-md:relative max-md:h-dvh max-md:justify-start max-md:overflow-y-auto max-md:overscroll-y-contain max-md:pt-[calc(env(safe-area-inset-top,0px)+2.5rem)] max-md:pb-[calc(env(safe-area-inset-bottom,0px)+2.5rem)] max-md:pl-[max(1rem,env(safe-area-inset-left,0px))] max-md:pr-[max(1rem,env(safe-area-inset-right,0px))]"
    >
      {/* THE THEME BELONGS HERE TOO, and the reason is that this screen is the only one that can
        be wrong with no way to correct it: the switcher lives in the header, the header only
        exists once you are past this gate, and this page paints in whatever the stored choice —
        or the machine, on `system` — resolves to. Someone arriving at a dark login screen had
        nothing to press.

        The same control the header carries, deliberately: one button that shows the state it is
        IN and cycles light -> dark -> auto on each press (owner's ruling of 4 August 2026). A
        second KIND of theme control, here and nowhere else, would be a design decision; this is a
        placement. Left of the language chip, which is the order the chrome row uses. */}
      <div className="absolute z-20 top-[calc(env(safe-area-inset-top)+1rem)] right-[calc(env(safe-area-inset-right)+1rem)] sm:top-4 sm:right-4 flex items-center gap-2">
        <ThemeSwitcher
          labels={{
            light: t("settings.theme.light"),
            dark: t("settings.theme.dark"),
            system: t("settings.theme.system"),
          }}
          ariaLabel={t("settings.theme.aria")}
        />
        <LanguageSwitcher />
      </div>
      <div className="w-full max-w-sm max-md:my-auto">
        {/* Brand — stacked Tegenwicht mark + wordmark, centered */}
        <div className="flex flex-col items-center gap-3 mb-8">
          <BrandMark className="h-[46px] w-auto text-brand-ink dark:text-brand-cream" />
          <div className="text-center leading-none">
            <span className="font-display text-[23px] font-semibold tracking-[-0.01em] lowercase text-brand-ink dark:text-brand-cream">
              <span>{t("common.brandName")}</span>
              <span className="text-brand-dot-text">.</span>
            </span>
          </div>
        </div>
        <div className="card p-7">{children}</div>
      </div>
    </div>
  );
}

function LoadingScreen({ slow = false }: { slow?: boolean }) {
  const t = useT();
  return (
    <div className="min-h-dvh flex flex-col items-center justify-center gap-4 bg-bg-base px-4 pt-safe pb-safe">
      <BrandMark className="h-[52px] w-auto text-brand-ink dark:text-brand-cream" />
      <div className="inline-flex items-center gap-2 text-caption text-text-muted">
        <Loader2 size={16} className="animate-spin text-accent" />
        <span>{t("auth.loading")}</span>
      </div>
      {slow && (
        <p className="max-w-[280px] text-center text-caption leading-[1.5] text-text-muted">
          {t("auth.stillStarting")}
        </p>
      )}
    </div>
  );
}

/* THE SIGNED-IN APP IS ITS OWN CHUNK, so the sign-in screen does not wait for it. Imported
   statically, the header, the phone shell with all five of its screens, the command palette and
   the app lock sat in the root layout's JavaScript, and every page that opened on the sign-in
   form downloaded, parsed and ran all of it before the form could appear (measured on a woken
   instance: first paint p95 1.0 s, the form's data last at p95 1.65 s). Behind this boundary the
   pages themselves are still only ever rendered inside the app lock: until the chunk is in, the
   reader sees a loading screen, never the children. When the chunk is fetched is
   `lib/signed-in-chunks.ts`. */
const loadAuthenticatedLayout = () =>
  import("@/components/layout/authenticated-layout").then((m) => m.AuthenticatedLayout);
const AuthenticatedLayout = dynamic(loadAuthenticatedLayout, {
  loading: () => <LoadingScreen />,
});
preloadWhenSignedIn(loadAuthenticatedLayout);
// A returning reader's chunks start as this module runs, before the first render, side by side
// with the auth answer rather than after it.
if (typeof window !== "undefined" && heldSignedInAnswers()) startSignedInPreloads();

const noSubscription = () => () => {};

export function AuthGate({ children }: { children: React.ReactNode }) {
  const t = useT();
  const { status, loading } = useAuth();
  const pathname = usePathname();

  /* THE WAIT GETS A SENTENCE AFTER EIGHT SECONDS — the missing error path, measured before built.
     The auth bootstrap already RETRIES itself (context.tsx backs off to a 4s cap, forever) and
     already RECOVERS by itself the moment the backend answers, so there is no mechanism to add.
     What was missing is the reader being told: on a fresh install the first-run merchant seed can
     hold the SQLite writer for a minute, every /auth/status carrying a session stalls ~30s on the
     idle-touch UPDATE, and this screen showed a bare spinner for all of it — a hang and a wait
     look identical, and the reader's first minute with the app is exactly when they cannot tell.

     TIME-based, not attempt-based, deliberately: during that stall the FIRST attempt itself hangs
     ~31s, so a counter of failed attempts would stay at zero for the whole silence it exists to
     break. Eight seconds is past any healthy bootstrap (measured ~0.5s under a six-request burst)
     and well inside the stall. The spinner stays — retrying is true — and nothing is offered as a
     control, because the loop already does the only thing a button would do. Since #2822 the
     sentence stands under the sign-in form where that form no longer waits for the status. */
  const awaitingStatus = loading || status === null;
  /* A START THAT HOLDS A SIGNED-IN SESSION'S ANSWERS waits for the status as before (#2822): its
     first "signed out" empties those answers off the device before the sign-in screen appears
     (#1763, `context.tsx`), and a sign-in before that answer would open the app on them. The
     server renders the wait too, so hydration matches; read only while the status is out. So does
     a start that holds a setup link (onboarding audit ONB-6): it is a first start by construction,
     and a sign-in form there asks for an account that does not exist yet. */
  const heldAnswers = useSyncExternalStore(
    noSubscription,
    () => awaitingStatus && (heldSignedInAnswers() || setupTokenState() !== "none"),
    () => true,
  );
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!awaitingStatus) {
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), 8000);
    return () => window.clearTimeout(timer);
  }, [awaitingStatus]);

  // Internal headless render routes (/render/*) have no user session — the bundled Chromium
  // renders a report for the PDF pipeline. They are protected by the machine API_TOKEN +
  // a single-use render-session id, not this gate. Render them bare (no auth shell / app nav).
  const signedIn = status?.authenticated;
  useEffect(() => {
    if (signedIn === undefined) return;
    if (signedIn) {
      startSignedInPreloads();
      return;
    }
    return startSignedInPreloadsWhenIdle();
  }, [signedIn]);

  if (pathname?.startsWith("/render")) {
    return <>{children}</>;
  }

  // The reset link's page (`/reset-password#token=...`) opens signed out, before the status is in:
  // it needs no session and decides nothing the gate decides. It lives in the sign-in shell.
  if (pathname === "/reset-password") {
    return <AuthShell awaitingStatus={awaitingStatus}>{children}</AuthShell>;
  }

  /* THE FORM DOES NOT WAIT FOR THE STATUS (#2822). Right after the app wakes, `/auth/status` was
     what held the sign-in form back, behind the loading screen. Where the device holds no
     signed-in answers the form shows at once now, and the answer changes the screen only when it
     says something else: setup is not complete, or a session is already valid. Both branches
     return the same tree, so what the reader typed before a signed-out answer stays. A sign-in
     that finishes before the answer is `context.tsx`'s. */
  const signIn = (
    <AuthShell awaitingStatus={awaitingStatus}>
      <LoginForm />
      {awaitingStatus && slow && (
        <p className="mt-4 text-center text-caption leading-[1.5] text-text-muted">
          {t("auth.stillStarting")}
        </p>
      )}
    </AuthShell>
  );

  if (awaitingStatus) {
    return heldAnswers ? <LoadingScreen slow={slow} /> : signIn;
  }

  if (!status.setup_complete) {
    // A hosted Balance shows the wizard only to its activation link's token (#2623).
    return (
      <AuthShell>{status.setup_token_required ? <SetupTokenGate /> : <SetupForm />}</AuthShell>
    );
  }

  if (!status.authenticated) {
    return signIn;
  }

  return <AuthenticatedLayout>{children}</AuthenticatedLayout>;
}
