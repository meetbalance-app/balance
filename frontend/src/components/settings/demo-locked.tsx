"use client";

import { Shield } from "lucide-react";
import { useT } from "@/lib/i18n/context";

/**
 * A settings topic the demo instance does not offer: the section blurred, under the one line that
 * says so. What is behind it is out of reach of the keyboard and a screen reader too (`inert`): it
 * may hold a card that could not be read, since the demo refuses those reads. Its own module since
 * the phone's settings views wear it too (#1572): the phone shell is in every route's bundle, and
 * importing this from the desktop's topic page would carry that page along with it.
 */
export function DemoLocked({ children }: { children: React.ReactNode }) {
  const t = useT();
  return (
    <div className="relative">
      <div inert className="pointer-events-none select-none opacity-60 blur-[3px]">
        {children}
      </div>
      <div className="absolute inset-0 flex items-center justify-center rounded-card bg-bg-base/40 backdrop-blur-[1px]">
        <div className="flex items-center gap-2 rounded-card border border-border bg-[color:rgb(var(--c-card-bg)/0.9)] px-4 py-2 text-sm text-text-muted shadow-soft">
          <Shield size={14} className="shrink-0" />
          <span>{t("settings.demoLocked")}</span>
        </div>
      </div>
    </div>
  );
}
