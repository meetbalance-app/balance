"use client";

import { useEffect, useState } from "react";
import { useRouter, usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { Header } from "@/components/layout/header";
import { BottomNav } from "@/components/layout/bottom-nav";
import { MobileAppShell } from "@/components/mobile/mobile-shell";
import { useIsMobile } from "@/hooks/use-is-mobile";
import { AppLockGate } from "@/components/auth/app-lock-gate";
import { KeyboardShortcutsOverlay } from "@/components/ui/keyboard-shortcuts-overlay";
import { CommandPalette } from "@/components/command-palette/command-palette";
import { useKeyboardShortcuts } from "@/hooks/use-keyboard-shortcuts";
import { useTriggerSync } from "@/hooks/use-api";

/**
 * Routes that render a `PageHead`, which brings its own 28px above the eyebrow. Every settings
 * topic does too (ADR-0022), and every counterparty page (#1082); those are many paths rather
 * than one, so they are matched by prefix below rather than listed here.
 *
 * A route that joins this set late sits 36px too low until it does — measured on 21 September
 * 2026: the head stood at 113 on /transactions (a `PageHead` since #1072) and on /counterparty,
 * at 77 everywhere else.
 */
const PAGES_WITH_OWN_HEAD = new Set([
  "/",
  "/insights",
  // No `PageHead`, and here all the same: the builder stood under `/reports`, and this keeps its
  // sheet where it stood.
  "/insights/builder",
  "/help",
  "/budgets",
  "/transactions",
  "/questions",
  "/tester",
  "/waitlist",
]);

/* The command palette and the global shortcuts, mounted by the app lock only while it is open
   (#2765): under the lock no key has a listener and the palette reads nothing. */
function PaletteAndShortcuts() {
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const { mutate: triggerSync } = useTriggerSync();
  const router = useRouter();

  useKeyboardShortcuts({
    onSync: () => triggerSync(),
    onShowOverlay: () => setShortcutsOpen(true),
    onNavigateSettings: () => router.push("/settings"),
  });

  // The command palette can request the shortcuts overlay via this event.
  useEffect(() => {
    const open = () => setShortcutsOpen(true);
    window.addEventListener("kb:showShortcuts", open);
    return () => window.removeEventListener("kb:showShortcuts", open);
  }, []);

  return (
    <>
      <CommandPalette />
      <KeyboardShortcutsOverlay open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
    </>
  );
}

export function AuthenticatedLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isMobile = useIsMobile();

  // Mobile (md-) gets the dedicated mobile app shell; the desktop layout below is
  // rendered untouched at md+ (this branch returns before it).
  if (isMobile) {
    return (
      <AppLockGate onlyWhileUnlocked={<PaletteAndShortcuts />}>
        <MobileAppShell>{children}</MobileAppShell>
      </AppLockGate>
    );
  }

  return (
    /* `min-h-dvh`, NOT `h-dvh`: the document is the scroller since her ground change, so this
       element has to be free to grow past the window. A fixed height here would put the overflow
       back inside it and there would be nothing for the page to scroll. The ground itself is on
       `body` — she took the passe-partout out entirely, so there is no wrapper to paint. */
    <div className="flex min-h-dvh flex-col">
      <AppLockGate onlyWhileUnlocked={<PaletteAndShortcuts />}>
        <Header />
        {/* NO LONGER THE SCROLLER — her ground change of 11 September 2026 gives the scrolling
            back to the document, and everything that made this element one goes with it.
            `overflow-y-auto` was the inner scroller, and `scrollbar-gutter: stable both-edges`
            existed only because the brand bar stood OUTSIDE it while the same 1300px column ran
            inside it, which a classic scrollbar made 15-17px narrower — two columns, two widths,
            and the page sliding left under a bar that did not move. The window's own bar now takes
            its width off the whole page, so the two cannot disagree. The long note this replaces is
            in the history; the defect it described went with the element that caused it. */}
        <main className="flex-1">
          {/* WHO OWNS THE SPACE UNDER THE BRAND BAR, and it is no longer the same answer on
              every route. Since deel 1 the three pages that carry a `PageHead` bring their own
              28px above the eyebrow, so the wrapper must not add a second helping — the head
              would sit 28 + 36 down and the eyebrow would drift away from the mark above it.
              Settings has no head and still opens straight into a card, so it keeps the padding.

              This used to read "the dashboard is the exception because it opens with a sticky
              KPI zone". That was true of one page; it is now true of three, for a different
              reason — they open with a head rather than with content. The KPI zone still must
              not drop below the head, which is why the dashboard is in the same list and not a
              special case any more.

              Deliberately expressed as padding on the wrapper rather than a negative
              margin on the sticky child: a negative margin there shifts both the flow
              position AND how much content ends up under the pinned bar, which reads as
              the cards being cut off. */}
          <div
            className={cn(
              // HER BOARD IS 1300px WIDE with 26px of page padding — 1248 of content. Ours ran 1344,
              // and 96px of extra width is not a neutral difference: every card gets wider, every
              // reading line gets longer, and the masonry columns drift away from the measures she
              // set them at. Measured on her page, not guessed.
              // `clip`, NOT `hidden`, and the difference is not cosmetic. Both clip the same
              // pixels — MEASURED: with the clip removed, the dashboard's KPI row sticks out up
              // to 208px and Settings' form rows up to 129 elements below 1024px, so this is
              // load-bearing and stays. But `overflow-x: hidden` forces the OTHER axis to
              // `auto`, which made this div a scroll container that never scrolls: any
              // `position: sticky` descendant resolved against it and silently did nothing.
              // `overflow-x: clip` clips without creating a scrollport, so the nearest scrollport
              // stays `main` — the element that actually scrolls — and sticky works again.
              "max-w-[1300px] mx-auto overflow-x-clip px-3 sm:px-6 lg:px-[26px]",
              PAGES_WITH_OWN_HEAD.has(pathname) ||
                pathname.startsWith("/settings/") ||
                pathname.startsWith("/counterparty/")
                ? "pt-0 pb-5 sm:pb-9"
                : "py-5 sm:py-9",
            )}
          >
            <div className="pb-16 md:pb-0">{children}</div>
          </div>
        </main>
      </AppLockGate>
      <BottomNav />
    </div>
  );
}
