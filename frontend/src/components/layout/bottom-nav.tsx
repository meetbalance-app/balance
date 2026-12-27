"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart2, LayoutDashboard, Settings } from "lucide-react";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";

const NAV_ITEMS = [
  { href: "/", labelKey: "bottomNav.dashboard", icon: LayoutDashboard },
  { href: "/transactions", labelKey: "bottomNav.transactions", icon: BarChart2 },
  { href: "/settings", labelKey: "bottomNav.settings", icon: Settings },
] as const;

export function BottomNav() {
  const pathname = usePathname();
  const t = useT();

  return (
    <nav
      className="flex-shrink-0 flex border-t border-border bg-bg-surface pb-safe md:hidden"
      aria-label={t("bottomNav.dashboard")}
    >
      {NAV_ITEMS.map(({ href, labelKey, icon: Icon }) => {
        const isActive = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className={cn(
              "flex flex-1 flex-col items-center justify-center gap-0.5 py-2 text-[10.5px] font-medium transition duration-[var(--t-tik)] active:bg-bg-elevated",
              isActive ? "text-accent" : "text-text-muted hover:text-text-secondary",
            )}
            aria-current={isActive ? "page" : undefined}
          >
            <Icon size={20} strokeWidth={isActive ? 2.5 : 1.75} />
            <span>{t(labelKey)}</span>
          </Link>
        );
      })}
    </nav>
  );
}
