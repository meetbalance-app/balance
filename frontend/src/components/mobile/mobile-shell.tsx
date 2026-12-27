"use client";

import type { ReactNode } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { LayoutGrid, BarChart3, Settings } from "lucide-react";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useRefreshOnSyncComplete } from "@/hooks/use-api";
import { useBankLinkReturn } from "@/hooks/use-bank-link-return";
import { MobileHeader } from "@/components/mobile/mobile-header";
import { AppLockInvitation } from "@/components/auth/app-lock-invitation";
import { MobileDashboard } from "@/components/mobile/screens/mobile-dashboard";
import { MobileTransactions } from "@/components/mobile/screens/mobile-transactions";
import { MobileReports } from "@/components/mobile/screens/mobile-reports";
import { MobileSettings } from "@/components/mobile/screens/mobile-settings";
import { MobileBudgets } from "@/components/mobile/screens/mobile-budgets";
import { findSettingsTopic } from "@/components/settings/registry";
import { ReceiptQuickScan } from "@/components/dashboard/receipt-quick-scan";

/* NO REPORTS TAB. The owner's decision of 13 September (#644): reports are not a phone surface
   before launch — no second report engine, no phone design of their own. The route keeps its
   phone screen so a pasted link never lands in the desktop builder; the tab and the menu row that
   invited a reader there are gone. Post-launch direction: read-only on the desktop blocks. */
const TABS = [
  { id: "dashboard", href: "/", label: "bottomNav.dashboard", icon: LayoutGrid },
  { id: "transactions", href: "/transactions", label: "bottomNav.transactions", icon: BarChart3 },
  { id: "settings", href: "/settings", label: "bottomNav.settings", icon: Settings },
] as const;

function TabBar() {
  const t = useT();
  const pathname = usePathname();
  const router = useRouter();
  const activeId =
    pathname === "/"
      ? "dashboard"
      : pathname.startsWith("/transactions")
        ? "transactions"
        : pathname.startsWith("/settings")
          ? "settings"
          : /* `/insights` lights no tab: the screen exists, the tab does not (#644). */
            null;
  return (
    <nav className="shrink-0 bg-bg-tint border-t border-border-soft px-2 pt-2 pb-[max(6px,env(safe-area-inset-bottom))] z-20">
      <div className="flex items-start justify-around">
        {TABS.map((tab) => {
          const on = activeId === tab.id;
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => router.push(tab.href)}
              className={cn(
                "flex flex-col items-center gap-1 min-w-[56px] py-1",
                /* `text-subtle` is the decorative ink (R3), 3.2:1 here: this is the screen's way out. */
                on ? "text-accent" : "text-text-muted",
              )}
            >
              <Icon size={21} strokeWidth={on ? 2.1 : 1.8} />
              <span className="text-[11.5px] font-semibold">{t(tab.label)}</span>
            </button>
          );
        })}
      </div>
      {/* iOS-style home indicator */}
      <div className="mx-auto mt-1.5 h-1 w-[120px] rounded-full bg-border-strong/60" />
    </nav>
  );
}

/** The mobile app shell — replaces the desktop Header + BottomNav on mobile widths.
 *  Built screens render their own content; routes not yet ported show the existing page
 *  (`children`) under the same shell so nothing regresses during the rollout. */
export function MobileAppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const mainRef = useRef<HTMLElement>(null);
  // Native status-bar-tap behaviour: tapping the top bar returns the active
  // scroll container to the top (respecting a reduced-motion preference).
  const scrollToTop = () => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    mainRef.current?.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
  };
  // Refresh dashboard/account data when a background sync finishes (mirrors the desktop header).
  useRefreshOnSyncComplete();
  /* A FINISHED BANK LINK (#2825, MOB-9): the return page tells the reader the app will notice the
     new connection, and only the desktop dashboard listened, a page this shell never renders. The
     same listener here refreshes the accounts and bank links and says what the desktop says. */
  const [connectedMessage, setConnectedMessage] = useState<string | null>(null);
  const showConnected = useCallback((message: string) => {
    setConnectedMessage(message);
    window.setTimeout(() => setConnectedMessage(null), 4000);
  }, []);
  useBankLinkReturn(showConnected);
  /* THE SCREEN THAT ARRIVES ALREADY SCROLLED. `<main>` below is the phone's only scroll container
     — `html` and `body` are `overflow:hidden` so the document itself never scrolls — and it is NOT
     remounted on a route change: the four tab screens swap inside it while its `scrollTop` stays
     exactly where the previous screen left it. Next's own scroll handling cannot compensate,
     because on those four routes the shell renders its own screen and throws `children` away. So
     opening Transactions from halfway down the dashboard landed the reader halfway down the list,
     which is the "screen jumps away" a tester reported. One line, on every navigation. */
  useEffect(() => {
    mainRef.current?.scrollTo({ top: 0, behavior: "auto" });
  }, [pathname]);
  /* THE WORKBENCH'S OLD DEEP-LINK (/transactions?cleanup=1) goes to the question screen on a phone
     too (#1377). The desktop page answers it before its table mounts, but this shell draws its own
     list for `/transactions` and never renders that page — so a bookmark or an old notification
     landed on the phone's list instead of on Questions. The list is not drawn while it leaves. */
  const toQuestions = pathname === "/transactions" && searchParams.get("cleanup") === "1";
  useEffect(() => {
    if (toQuestions) router.replace("/questions");
  }, [toQuestions, router]);
  const topicId = pathname.startsWith("/settings/") ? pathname.slice("/settings/".length) : "";
  const phoneSettingsTopic = !topicId.includes("/") && findSettingsTopic(topicId) !== undefined;
  const screen =
    pathname === "/" ? (
      <>
        {/* THE PASSKEY INVITATION ON THE PHONE (#765 §2, the owner's decision of 20 September
            2026). It stood only on the desktop page, behind a ≤1024px test that this shell — which
            mounts INSTEAD of that page below 768px — never let it reach. Here, on the dashboard
            route only, above the board: the same card the tablet range shows. */}
        <div className="mb-3 empty:hidden">
          <AppLockInvitation />
        </div>
        <MobileDashboard />
      </>
    ) : pathname === "/transactions" ? (
      toQuestions ? null : (
        <MobileTransactions />
      )
    ) : // Prefix, not equality (#481): the builder below `/insights` would otherwise fall through
    // to `children` — the full desktop report builder, drawn inside the phone chrome at a width
    // its multi-pane layout was never designed for. Insights replaced Reports on the desktop only;
    // the phone keeps its Reports screen here until its own design arrives (her brief of 25
    // September 2026, §2). The old `/reports` addresses need no branch: next.config.js redirects
    // them before anything renders (#1560).
    pathname === "/insights" || pathname.startsWith("/insights/") ? (
      <MobileReports />
    ) : // Every registered `/settings/<topic>` opens the phone Settings (#2067), sessions its devices
    // view (#1377); an unknown or retired topic falls through to the route's not-found or redirect.
    pathname === "/settings" || phoneSettingsTopic ? (
      <MobileSettings />
    ) : pathname === "/budgets" ? (
      <MobileBudgets />
    ) : (
      children
    );
  return (
    <div className="flex h-dvh flex-col bg-bg-base">
      <MobileHeader onTitleTap={scrollToTop} />
      <main
        ref={mainRef}
        className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-4 pt-3.5 pb-5"
        style={{ WebkitOverflowScrolling: "touch" } as React.CSSProperties}
      >
        {connectedMessage && (
          <div
            role="status"
            className="card mb-3 !p-2.5 flex items-center gap-2 border-income/30 bg-income-soft/60 text-income"
          >
            <span className="w-2 h-2 rounded-full bg-income animate-pulse" />
            <p className="text-body font-medium">{connectedMessage}</p>
          </div>
        )}
        {screen}
      </main>
      {/* PHOTOGRAPH A RECEIPT — a phone control, and this is the phone shell (#513). It lives HERE
          rather than inside `MobileDashboard` for the same reason the tab bar does: it is fixed
          furniture, not content, and a `position: fixed` element inside a scrolling column is
          owned by neither. The shell already decides which surface you are on, so it is also the
          thing that can say "the dashboard, and no other screen" without a breakpoint — which is
          the rule #480 broke by answering that question with `sm:hidden`. */}
      {pathname === "/" && <ReceiptQuickScan />}
      <TabBar />
    </div>
  );
}
